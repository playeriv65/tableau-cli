# /// script
# requires-python = ">=3.11"
# dependencies = ["frida==17.26.2"]
# ///
"""Export the active point of a Tableau storyboard to native SVG or PNG."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

import frida

from export_tableau_worksheet_svg import (
    tableau_instance_slot, verify_svg, wait_for_workbook_open, workbook_copy,
)
from tableau_api_bridge import GO_TO_SHEET, TableauSession, find_session, request_native
from tableau_svg_pane_fix import attach_process, attach_svg_pane_fix
from windows_desktop_process import launch_on_private_desktop


MODULE_HASHES = {
    "tableau.exe": "ffa205b26807b809c620193c9139006bb77a8fe19121cc8d9dfeb3df7f9f3909",
    "tabui.dll": "2af2cfabad7fb937ce78a7218f72ed99abf712f1f1663fec0ab8d67bd6802f50",
    "tabdesktopui.dll": "c517ac01bd116d21d6c53c98df0762208f0364af246c62ace3f5f1702981794d",
    "Qt6Widgets.dll": "9940cdcc3914a058c99b1523b9ce2c6eea2f40a3ed91aac69ab02145976f9234",
    "Qt6Core.dll": "85ce0225ebd19ae8b37db7c90b77e2eb4705a64a1544779f49ddf5ed533bad5b",
}

SCRIPT = r"""
const widgets = Process.getModuleByName('Qt6Widgets.dll');
const core = Process.getModuleByName('Qt6Core.dll');
const desktop = Process.getModuleByName('tabdesktopui.dll');
const saveDialog = widgets.getExportByName('?getSaveFileName@QFileDialog@@SA?AVQString@@PEAVQWidget@@AEBV2@11PEAV2@V?$QFlags@W4Option@QFileDialog@@@@@Z');
const expectedReturn = desktop.base.add(0x1f54a);
const signature = ['pointer','pointer','pointer','pointer','pointer','pointer','uint32'];
const original = new NativeFunction(saveDialog, 'pointer', signature);
const make = new NativeFunction(core.getExportByName('?fromUtf16@QString@@SA?AV1@PEBG_J@Z'), 'pointer', ['pointer','pointer','int64']);
const utf16 = new NativeFunction(core.getExportByName('?utf16@QString@@QEBAPEBGXZ'), 'pointer', ['pointer']);
const assign = new NativeFunction(core.getExportByName('??4QString@@QEAAAEAV0@AEBV0@@Z'), 'pointer', ['pointer','pointer']);
const destroy = new NativeFunction(core.getExportByName('??1QString@@QEAA@XZ'), 'void', ['pointer']);
let armed = null;
const output = [];
function construct(destination, text) {
    return make(destination, Memory.allocUtf16String(text), text.length);
}

Interceptor.replace(saveDialog, new NativeCallback(function(ret, parent, title, dir, filters, selected, options) {
    if (!armed || !this.returnAddress.equals(expectedReturn)) {
        return original(ret, parent, title, dir, filters, selected, options);
    }
    const request = armed;
    armed = null;
    const offered = utf16(filters).readUtf16String().split(';;');
    const extension = new RegExp('\\*\\.' + request.extension + '(?=[\\s);]|$)', 'i');
    const selectedFilter = offered.find(filter => extension.test(filter));
    output.push({offered, selectedFilter: selectedFilter || null});
    if (!selectedFilter) return construct(ret, '');
    if (!selected.isNull()) {
        const temp = Memory.alloc(24);
        construct(temp, selectedFilter);
        try { assign(selected, temp); } finally { destroy(temp); }
    }
    return construct(ret, request.path);
}, 'pointer', signature));
Interceptor.flush();

rpc.exports.arm = (path, extension) => { armed = {path, extension}; };
rpc.exports.take = () => { armed = null; return output.splice(0); };
"""


def verify_png(path):
    with path.open("rb") as stream:
        head = stream.read(24)
        stream.seek(-12, os.SEEK_END)
        end = stream.read(12)
    if (len(head) != 24 or head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR"
            or end != b"\x00\x00\x00\x00IEND\xaeB`\x82"):
        raise ValueError("Tableau did not write a complete PNG image.")
    if min(struct.unpack(">II", head[16:24])) <= 1:
        raise ValueError("Tableau wrote a blank one-pixel image.")


def open_session(process):
    for delay in (2, 3, 4, 6, 8, 8):
        time.sleep(delay)
        if process.poll() is not None:
            raise RuntimeError("Tableau exited while opening the storyboard workbook.")
        try:
            find_session(process.pid)
        except ValueError:
            continue
        return TableauSession(process.pid)
    raise RuntimeError("Tableau did not publish its External Client API discovery record.")


def activate_storyboard(session, name):
    status, _, body = session.request("GET", "/v0/workbook/storyboards")
    if status != 200:
        raise RuntimeError(f"Tableau storyboard inventory returned HTTP {status}.")
    matches = [entry for entry in json.loads(body)["storyboards"] if entry["name"] == name]
    if len(matches) != 1:
        raise ValueError(f"Expected one storyboard named {name!r}, found {len(matches)}.")
    identifier = matches[0]["id"]
    status, _, body = session.dispatch("POST", GO_TO_SHEET, json.dumps({"id": identifier}).encode())
    if status != 200 or json.loads(body).get("state") != "SUCCEEDED":
        raise RuntimeError(f"Tableau could not activate storyboard {name!r}: HTTP {status}.")


def story_navigation(session, storyboard):
    """Return Tableau's live story navigator state for the storyboard."""
    status, _, body = session.invoke("get-flipboard-nav", {"storyboard": storyboard})
    operation = json.loads(body) if status == 200 else {}
    navigation = (operation.get("result") or {}).get("flipboardNav")
    if operation.get("state") != "SUCCEEDED" or not isinstance(navigation, dict):
        raise RuntimeError(f"Tableau did not return the story navigator for {storyboard!r}: HTTP {status}.")
    return navigation


def select_story_point(session, storyboard, point):
    """Activate a story point by its 1-based navigator position and confirm the live selection."""
    items = story_navigation(session, storyboard)["storypointNavItems"]
    if not 1 <= point <= len(items):
        raise ValueError(f"Storyboard {storyboard!r} has {len(items)} points.")
    item = items[point - 1]
    if item.get("storyPointIsEmpty"):
        raise ValueError(f"Story point {point} of {storyboard!r} is empty.")
    payload = json.dumps({"namespace": "tabdoc", "command": "set-active-story-point", "parameters": {
        "storyboard": storyboard, "story-point-id": item["storyPointId"],
        "should-auto-capture": False, "should-auto-revert": False,
    }}).encode()
    try:
        status, _, body = request_native(session.discovery, session.port, "POST", "/v0/app:invokeCommand",
                                         payload, timeout=45)
    except TimeoutError as error:
        raise RuntimeError(f"Tableau timed out activating story point {point}.") from error
    if status != 200 or json.loads(body).get("state") != "SUCCEEDED":
        raise RuntimeError(f"Tableau could not activate story point {point}: HTTP {status}.")
    for delay in (0.5, 1, 2, 3):
        time.sleep(delay)
        if story_navigation(session, storyboard).get("currentStorypointIndex") == point - 1:
            return item
    raise RuntimeError(f"Tableau did not confirm selection of story point {point}.")


def export_storyboard(tableau, workbook, name, pending, point=None):
    process = launch_on_private_desktop([tableau, workbook])
    local = Path(os.environ["LOCALAPPDATA"]) / "Tableau"
    discovery = [folder / "ExternalApi" / f"{process.pid}.json" for folder in (local / "Tableau", local)]
    step = "opening the workbook"
    try:
        session = open_session(process)
        wait_for_workbook_open(process, session)
        attached = attach_process(process.pid)
        pane_fix = attach_svg_pane_fix(tableau, process.pid, attached)
        step = "activating the storyboard"
        activate_storyboard(session, name)
        time.sleep(4)
        selected = None
        if point is not None:
            step = f"selecting story point {point}"
            selected = select_story_point(session, name, point)
            time.sleep(4)
        pane_fix.take()
        step = "exporting the story image"
        script = attached.create_script(SCRIPT)
        script.load()
        extension = pending.suffix.lower()[1:]
        script.exports_sync.arm(str(pending), extension)
        payload = json.dumps({"namespace": "tabui", "command": "export-story-image-ui",
                              "parameters": {"storyboard": name}}).encode()
        # Same deadline as the bridge's image routes; map tiles can take longer than ordinary commands.
        status, _, body = request_native(session.discovery, session.port, "POST", "/v0/app:invokeCommand",
                                         payload, timeout=45)
        dialogs = script.exports_sync.take()
        if len(dialogs) != 1 or not dialogs[0]["selectedFilter"]:
            raise RuntimeError(f"Tableau did not offer the requested {extension.upper()} storyboard export.")
        if status != 200 or json.loads(body).get("state") != "SUCCEEDED" or not pending.is_file():
            raise RuntimeError(f"Tableau could not export storyboard {name!r}: HTTP {status}.")
        return selected, pane_fix.take()
    except TimeoutError as error:
        raise RuntimeError(f"Tableau timed out while {step}.") from error
    finally:
        # Terminate the owned job before letting Frida release the session.
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=8)
        for path in discovery:
            path.unlink(missing_ok=True)
        workbook.with_name(f"~{workbook.stem}__{process.pid}.twbr").unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbook", type=Path, help="Local .twb or .twbx workbook.")
    parser.add_argument("storyboard", help="Exact name of the storyboard to export.")
    parser.add_argument("output", type=Path, help="New .svg or .png destination.")
    parser.add_argument("--tableau", type=Path, default=Path(r"D:\software\Tableau\bin\tableau.exe"))
    parser.add_argument("--point", type=int, help="Story point number, starting at 1.")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("This exporter targets Tableau Desktop 2026.3.0 on Windows.")
    if args.workbook.suffix.lower() not in (".twb", ".twbx") or args.output.suffix.lower() not in (".svg", ".png"):
        parser.error("Expected a .twb or .twbx input and a .svg or .png output.")
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("The output must be a new file in an existing directory.")
    try:
        tableau = args.tableau.resolve(strict=True)
        workbook = args.workbook.resolve(strict=True)
        output = args.output.resolve()
        for name, expected in MODULE_HASHES.items():
            path = tableau if name == "tableau.exe" else tableau.parent / name
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                    raise RuntimeError(f"Unexpected Tableau module hash: {name}")
        with tableau_instance_slot(), tempfile.TemporaryDirectory(prefix="tableau-storyboard-", dir=output.parent) as directory:
            pending = Path(directory) / output.name
            with workbook_copy(workbook) as owned:
                selected, corrections = export_storyboard(tableau, owned, args.storyboard, pending, args.point)
            (verify_svg if output.suffix.lower() == ".svg" else verify_png)(pending)
            pending.rename(output)
            if selected:
                print(f"Story point {args.point}: id {selected['storyPointId']}, "
                      f"{selected['storyPointCaption']!r}", file=sys.stderr)
            if corrections:
                print(f"Corrected {len(corrections)} empty SVG pane viewport(s).", file=sys.stderr)
    except (OSError, ValueError, RuntimeError, ET.ParseError, subprocess.SubprocessError,
            frida.InvalidOperationError, frida.PermissionDeniedError, frida.ProcessNotFoundError,
            frida.ProcessNotRespondingError, frida.RPCException, frida.TimedOutError, frida.TransportError) as error:
        sys.exit(f"Storyboard export failed: {error}")
    print(output)


if __name__ == "__main__":
    main()
