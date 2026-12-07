# /// script
# requires-python = ">=3.11"
# dependencies = ["frida==17.26.2"]
# ///
"""Export a worksheet through Tableau Desktop's native SVG renderer."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from tableau_api_bridge import GO_TO_SHEET, TableauSession, export_layout_image, request_native
from tableau_svg_pane_fix import attach_svg_pane_fix
from windows_desktop_process import launch_on_private_desktop


MODULE_HASHES = {
    "tableau.exe": "ffa205b26807b809c620193c9139006bb77a8fe19121cc8d9dfeb3df7f9f3909",
    "tabdocexport.dll": "b38d0cbf074481880a8799981c38e193ca984c1457e92851cb0e6e2b654a354f",
    "tabworkbook.dll": "c35815b6d1a2bae1b1b8d4a8b828425bb2caffeca68f6685e1f81f1bda5516ab",
    "tabcoreplatform.dll": "a5d545a31dd282b6a53f590584b9a54ad714be20851c1857bb3f28b37d9b5f90",
}
API_AGENT = "tableau-worksheet-svg/1.0"
SVG_NAMESPACE = "{http://www.w3.org/2000/svg}"

MCP_CLIENT = r"""
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';
const request = JSON.parse(process.env.TABLEAU_SVG_REQUEST);
delete process.env.TABLEAU_SVG_REQUEST;
const client = new Client({name: 'tableau-worksheet-svg', version: '1.0.0'});
try {
    await client.connect(new StdioClientTransport({
        command: process.execPath,
        args: ['build/index.desktop.js'],
        stderr: 'ignore',
        env: {...process.env, TRANSPORT: 'stdio', PRODUCT_TELEMETRY_ENABLED: 'false'},
    }), {timeout: 8000});
    const result = await client.callTool({
        name: 'export-worksheet-image',
        arguments: request,
    }, undefined, {timeout: 23000});
    if (result.isError) throw new Error(result.content.find(x => x.type === 'text')?.text ?? 'MCP export failed');
} catch (error) {
    console.error(error.message);
    process.exitCode = 1;
} finally {
    await client.close();
}
"""


def verify_tableau_modules(tableau):
    for name, expected in MODULE_HASHES.items():
        with (tableau.parent / name).open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != expected:
            raise RuntimeError(f"Unsupported Tableau build: {name} did not match the patched 2026.3.0 build.")


@contextmanager
def tableau_instance_slot():
    """Hold one of TABLEAU_INSTANCE_SLOTS (default 2) machine-wide slots while an owned Tableau runs.

    Each owned Tableau runs on its own private desktop with its own discovery entry and Frida session,
    so instances do not interfere; the slot count only bounds memory use. Waits for a free slot.
    """
    import msvcrt

    slots = int(os.environ.get("TABLEAU_INSTANCE_SLOTS", "2"))
    wait_seconds = float(os.environ.get("TABLEAU_INSTANCE_SLOT_WAIT", "3600"))
    # Not under AppData: packaged (MSIX) parents redirect AppData writes per package, which would split the locks.
    folder = Path(os.environ.get("TABLEAU_INSTANCE_SLOT_DIR", Path.home() / ".tableau-instance-slots"))
    folder.mkdir(exist_ok=True)
    deadline = time.monotonic() + wait_seconds
    while True:
        for index in range(slots):
            lock = (folder / f"slot-{index}.lock").open("a+b")
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                lock.close()
                continue
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
                lock.close()
            return
        if time.monotonic() > deadline:
            raise RuntimeError(f"No free Tableau instance slot (of {slots}) within {wait_seconds:.0f} s.")
        time.sleep(5)


def wait_for_worksheet(process, discovery_paths, worksheet_name):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for delay in (2, 3, 4, 6, 8, 8):
        time.sleep(delay)
        if process.poll() is not None:
            raise RuntimeError("Tableau exited while opening the workbook.")
        discovery = next((path for path in discovery_paths if path.is_file()), None)
        if discovery is None:
            continue
        item = json.loads(discovery.read_text(encoding="utf-8-sig"))
        origin = urllib.parse.urlsplit(item["baseUrl"])
        if (
            item["pid"] != process.pid
            or origin.scheme != "http"
            or origin.hostname != "127.0.0.1"
            or not origin.port
            or origin.username
            or origin.password
        ):
            raise RuntimeError("Tableau's discovery file did not identify the isolated loopback instance.")
        request = urllib.request.Request(
            f"http://127.0.0.1:{origin.port}/v0/workbook/worksheets",
            headers={"Authorization": f"Bearer {item['token']}", "User-Agent": API_AGENT},
        )
        try:
            with opener.open(request, timeout=2) as response:
                worksheets = json.load(response)["worksheets"]
        except (urllib.error.URLError, TimeoutError):
            continue
        match = [sheet for sheet in worksheets if sheet["name"] == worksheet_name]
        if len(match) == 1:
            return match[0]["id"]
        if len(match) > 1:
            raise RuntimeError(f"Worksheet name is ambiguous: {worksheet_name}")
    raise RuntimeError(f"Worksheet did not become available: {worksheet_name}. Check that Tableau's External API is enabled.")


def wait_for_workbook_open(process, session):
    """Wait for Tableau's startup transaction to finish before sending a write command."""
    status, _, response = session.request("GET", "/v0/app")
    log_directory = Path(json.loads(response).get("logLocation", "")) if status == 200 else Path()
    if not log_directory.is_absolute() or not log_directory.is_dir():
        raise RuntimeError("Tableau did not report an accessible log directory for startup readiness.")
    pid_marker = f'"pid":{process.pid},'.encode()
    event_marker = b'"k":"end-workspace.open-workbook"'
    started = datetime.fromisoformat(session.discovery["startedAt"]) - timedelta(seconds=2)
    for delay in (0, 2, 3, 5, 8, 10, 12, 15):
        time.sleep(delay)
        if process.poll() is not None:
            raise RuntimeError("Tableau exited before the workbook finished opening.")
        files = sorted(log_directory.glob("log*.txt"), key=lambda path: path.stat().st_mtime, reverse=True)
        for path in files[:4]:
            try:
                with path.open("rb") as stream:
                    for line in stream:
                        if pid_marker in line and event_marker in line:
                            try:
                                event = json.loads(line)
                                event_time = datetime.fromisoformat(event["ts"]).astimezone()
                            except (KeyError, ValueError):
                                continue
                            if event_time >= started and event.get("a", {}).get("rk") == "ok":
                                return
            except FileNotFoundError:
                continue
    raise RuntimeError("Tableau did not finish opening the workbook before the startup deadline.")


def run_official_export(mcp_dir, session, worksheet, target):
    env = os.environ.copy()
    env["TABLEAU_SVG_REQUEST"] = json.dumps({
        "session": str(session),
        "worksheetName": worksheet,
        "mimeType": "image/svg+xml",
        "filePath": str(target),
    })
    command = ["node", "--input-type=module", "-"]
    result = subprocess.run(
        command, input=MCP_CLIENT, capture_output=True, encoding="utf-8",
        cwd=mcp_dir, env=env, timeout=37, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "Official Tableau MCP export failed.")


def verify_svg(path):
    root = ET.parse(path).getroot()
    vector_tags = {SVG_NAMESPACE + name for name in ("path", "rect", "line", "polyline", "polygon", "ellipse", "circle")}
    native = any("Rendered by Tableau" in (node.text or "") for node in root.iter(SVG_NAMESPACE + "desc"))
    if root.tag != SVG_NAMESPACE + "svg" or not native or not any(node.tag in vector_tags for node in root.iter()):
        raise RuntimeError("Tableau did not produce a valid native vector SVG.")
    for attribute in ("width", "height"):
        dimension = re.fullmatch(r"(\d+(?:\.\d+)?)(mm|cm|in|pt|pc|px)?", root.get(attribute, ""))
        if not dimension:
            raise RuntimeError(f"SVG has no usable {attribute}.")
        number, unit = dimension.groups()
        if float(number) * {None: 1, "px": 1, "mm": 96/25.4, "cm": 96/2.54, "in": 96, "pt": 96/72, "pc": 16}[unit] <= 1.01:
            raise RuntimeError("Tableau returned a blank one-pixel image.")


@contextmanager
def workbook_copy(workbook):
    # Keep the copy beside the source so relative data connections resolve identically.
    with tempfile.NamedTemporaryFile(
        prefix="tableau-export-", suffix=workbook.suffix, dir=workbook.parent, delete=False
    ) as handle:
        copy = Path(handle.name)
    try:
        shutil.copyfile(workbook, copy)
        yield copy
    finally:
        copy.unlink(missing_ok=True)


def worksheet_item(session, worksheet):
    status, _, response = session.request("GET", "/v0/workbook/worksheets")
    if status != 200:
        raise RuntimeError(f"Tableau could not list worksheets: HTTP {status}.")
    matches = [item for item in json.loads(response)["worksheets"] if item["name"] == worksheet]
    if len(matches) != 1:
        raise RuntimeError(f"Expected one worksheet named {worksheet!r}, found {len(matches)}.")
    return matches[0]


def export_worksheet_image(session, sheet, pending, mime="image/svg+xml", full_view=False, timeout=None):
    """Export a worksheet item from /v0/workbook/worksheets to a new image file."""
    if full_view or not sheet["datasources"]:
        # The /image route waits for a data render that never happens on a sheet without a datasource.
        export_layout_image(session, sheet["name"], pending, mime, limited=not full_view)
        return
    identifier = urllib.parse.quote(sheet["id"], safe="")
    query = urllib.parse.urlencode({"mimeType": mime, "filePath": str(pending)})
    path = f"/v0/workbook/worksheets/{identifier}/image?{query}"
    if timeout is None:
        status, _, response = session.dispatch("GET", path)
    else:
        status, _, response = request_native(session.discovery, session.port, "GET", path, timeout=timeout)
    if status != 200 or not pending.is_file():
        raise RuntimeError(f"Tableau could not export {sheet['name']!r}: HTTP {status} "
                           f"{response[:250].decode(errors='replace')}")


def export_worksheet(tableau, workbook, worksheet, pending, full_view=False):
    """Export the worksheet and return the SVG pane corrections applied by the renderer hook."""
    process = launch_on_private_desktop([tableau, workbook])
    local = Path(os.environ["LOCALAPPDATA"]) / "Tableau"
    paths = [folder / "ExternalApi" / f"{process.pid}.json" for folder in (local / "Tableau", local)]
    try:
        wait_for_worksheet(process, paths, worksheet)
        session = TableauSession(process.pid)
        wait_for_workbook_open(process, session)
        pane_fix = attach_svg_pane_fix(tableau, process.pid)
        sheet = worksheet_item(session, worksheet)
        status, _, response = session.dispatch(
            "POST", GO_TO_SHEET, json.dumps({"id": sheet["id"]}).encode()
        )
        if status != 200 or json.loads(response).get("state") != "SUCCEEDED":
            raise RuntimeError(f"Tableau could not activate {worksheet!r}: HTTP {status}.")
        # The worksheet list can be available before Tableau finishes its first render.
        time.sleep(4)
        export_worksheet_image(session, sheet, pending, full_view=full_view)
        return pane_fix.take()
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=5)
        for path in paths:
            path.unlink(missing_ok=True)
        recovery = workbook.with_name(f"~{workbook.stem}__{process.pid}.twbr")
        recovery.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbook", type=Path, help="Local Tableau workbook (.twb or .twbx).")
    parser.add_argument("worksheet", help="Exact name of the worksheet to export.")
    parser.add_argument("output", type=Path, help="New destination .svg file.")
    parser.add_argument("--full-view", action="store_true",
                        help="Include rows and columns outside Tableau's visible worksheet viewport.")
    parser.add_argument("--tableau", type=Path, default=Path(r"D:\software\Tableau\bin\tableau.exe"))
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("This launcher targets Tableau Desktop 2026.3.0 for Windows.")
    if args.workbook.suffix.lower() not in (".twb", ".twbx") or args.output.suffix.lower() != ".svg":
        parser.error("Expected a .twb or .twbx input and a .svg output.")
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("The output must be a new file in an existing directory.")
    try:
        tableau = args.tableau.resolve(strict=True)
        workbook = args.workbook.resolve(strict=True)
        output = args.output.resolve()
        verify_tableau_modules(tableau)
        with tableau_instance_slot(), tempfile.TemporaryDirectory(prefix="tableau-svg-", dir=output.parent) as directory:
            pending = Path(directory) / output.name
            with workbook_copy(workbook) as selected:
                corrections = export_worksheet(tableau, selected, args.worksheet, pending, full_view=args.full_view)
            verify_svg(pending)
            if corrections:
                print(f"Corrected {len(corrections)} empty SVG pane viewport(s).", file=sys.stderr)
            # On Windows, rename is atomic and fails if another process created the destination.
            pending.rename(output)
    except (OSError, RuntimeError, ValueError, ET.ParseError, subprocess.SubprocessError) as error:
        sys.exit(f"Worksheet SVG export failed: {error}")
    print(output)


if __name__ == "__main__":
    main()
