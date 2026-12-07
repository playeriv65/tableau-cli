# /// script
# requires-python = ">=3.11"
# dependencies = ["frida==17.26.2"]
# ///
"""Open a workbook copy in Tableau on a private desktop with the bridge, and keep both running.

Usage: session.py <session-dir> <workbook> [--tableau <tableau.exe>] [--viewport W H]
                  [--hours N] [--extension rserve|tabpy] [--language en_US]
A <session-dir> that is a bare name (no path separator) is made under the work root's Sessions folder
(see TABLEAU_WORK_ROOT). Set TABLEAU_EXE if you omit --tableau.
Writes <session-dir>/ready.json when the bridge is up. Create <session-dir>/stop to end the session;
the owned Tableau process tree and the bridge are always terminated.
--extension runs Rserve or TabPy on loopback and enables SCRIPT_* calculations. Use only trusted workbooks.
--language runs this Tableau process in another UI language (Tableau's LanguageCode setting, read from the
registry, is answered for this process only and never written), so the names Tableau generates while
authoring (new sheets, clusters, groups) are those of an answer authored in that language. The workbook's locale
is set to the same language (File > Workbook Locale) unless the workbook has one, so date parts read Q1, not 1季度.
"""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from urllib.request import Request, urlopen

PROBE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROBE))
import frida  # noqa: E402

from analytics_extensions import analytics_extension  # noqa: E402
from tableau_work_root import sessions_root  # noqa: E402
from export_tableau_storyboard_image import open_session  # noqa: E402
from export_tableau_worksheet_svg import tableau_instance_slot, verify_tableau_modules, wait_for_workbook_open  # noqa: E402
from tableau_api_bridge import MCP_SPEC, discovery_dirs  # noqa: E402
from tableau_catalogue import CATALOGUE_PATH  # noqa: E402
from windows_desktop_process import launch_on_private_desktop  # noqa: E402

# Tableau reads its UI language from the LanguageCode value of its registry settings (RegQueryValueExW,
# through advapi32 or kernelbase). Answer that read with `language` and drop any write of it.
LANGUAGE_OVERRIDE = r"""
const hooked = new Set();
const signature = ['pointer', 'pointer', 'pointer', 'pointer', 'pointer', 'pointer'];
const writeSignature = ['pointer', 'pointer', 'uint32', 'uint32', 'pointer', 'uint32'];
const isLanguage = name => !name.isNull() && name.readUtf16String() === 'LanguageCode';

function install() {
    for (const moduleName of ['kernelbase.dll', 'advapi32.dll']) {
        const module = Process.findModuleByName(moduleName);
        if (module === null) continue;
        const query = module.findExportByName('RegQueryValueExW');
        if (query !== null && !hooked.has(query.toString())) {
            hooked.add(query.toString());
            const original = new NativeFunction(query, 'long', signature);
            Interceptor.replace(query, new NativeCallback((key, name, reserved, type, data, size) => {
                if (!isLanguage(name)) return original(key, name, reserved, type, data, size);
                const bytes = (language.length + 1) * 2;
                let status = 0;
                if (!type.isNull()) type.writeU32(1);  // REG_SZ
                if (!data.isNull()) {
                    if (size.isNull() || size.readU32() < bytes) status = 234;  // ERROR_MORE_DATA
                    else data.writeUtf16String(language);
                }
                if (!size.isNull()) size.writeU32(bytes);
                return status;
            }, 'long', signature));
        }
        const write = module.findExportByName('RegSetValueExW');
        if (write !== null && !hooked.has(write.toString())) {
            hooked.add(write.toString());
            const original = new NativeFunction(write, 'long', writeSignature);
            Interceptor.replace(write, new NativeCallback((key, name, reserved, type, data, size) => {
                if (!isLanguage(name)) return original(key, name, reserved, type, data, size);
                return 0;
            }, 'long', writeSignature));
        }
    }
}

install();
Process.attachModuleObserver({onAdded: install});
"""


def language_hook(language, stack):
    """A before-resume hook that runs a Tableau process in `language`; detached when `stack` closes."""
    def override_language(pid):
        attachment = frida.attach(pid)
        stack.callback(detach, attachment)
        attachment.create_script(f"const language = {json.dumps(language)};\n" + LANGUAGE_OVERRIDE).load()
    return override_language


def detach(attachment):
    try:
        attachment.detach()
    except frida.InvalidOperationError:
        pass


def set_workbook_locale(entry, locale):
    """File > Workbook Locale: the bridge's workbook-locale operation, unless the workbook has a locale already.
    Date-part members (a quarter) and formats then follow `locale`, not the Windows region."""
    bridge = json.loads(entry.read_text(encoding="utf-8-sig"))
    request = Request(bridge["baseUrl"] + "/v0/bridge/workbook:locale", method="POST", headers={
        "Authorization": f"Bearer {bridge['token']}", "Content-Type": "application/json"},
        data=json.dumps({"locale": locale, "keepExisting": True}).encode())
    with urlopen(request, timeout=120) as response:
        outcome = json.loads(response.read())
    if outcome.get("state") != "SUCCEEDED":
        raise RuntimeError(f"Could not set the workbook locale to {locale}: {outcome.get('error')}")


def copy_session_workbook(workbook, session_dir):
    """The session's own copy of `workbook`, under the original file name.

    Tableau names the extract folder ("<name>.twb Files") and the saved workbook after the file it has open, and a
    workbook made by hand never carries a tool's name."""
    source = Path(workbook).resolve(strict=True)
    owned = Path(session_dir) / source.name
    if owned != source:
        shutil.copyfile(source, owned)
    return owned


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("session", type=Path)
    parser.add_argument("workbook", type=Path)
    parser.add_argument("--viewport", type=int, nargs=2, metavar=("W", "H"), default=(1600, 1000))
    parser.add_argument("--hours", type=float, default=4)
    parser.add_argument("--tableau", type=Path, default=os.environ.get("TABLEAU_EXE"),
                        help="path to tableau.exe (default: TABLEAU_EXE)")
    parser.add_argument("--extension", choices=("rserve", "tabpy"))
    parser.add_argument("--language", help="UI language for this Tableau process, e.g. en_US")
    args = parser.parse_args()
    if args.tableau is None:
        parser.error("Pass --tableau with the path to tableau.exe or set TABLEAU_EXE.")
    if not CATALOGUE_PATH.is_file():
        parser.error(f"Missing {CATALOGUE_PATH.name}. Generate it using the setup steps in README.md.")
    if not MCP_SPEC.is_file():
        parser.error(f"Missing the Tableau External API schema at {MCP_SPEC}. Set TABLEAU_MCP_ROOT as described in README.md.")
    tableau = args.tableau.resolve(strict=True)
    verify_tableau_modules(tableau)
    session_dir = (sessions_root() / args.session if len(args.session.parts) == 1 else args.session).resolve()
    session_dir.mkdir(parents=True, exist_ok=True)
    discovery = session_dir / "discovery"
    discovery.mkdir(exist_ok=True)
    for marker in ("stop", "ready.json"):
        (session_dir / marker).unlink(missing_ok=True)
    owned = copy_session_workbook(args.workbook, session_dir)
    deadline = time.monotonic() + args.hours * 3600
    with tableau_instance_slot(), ExitStack() as stack:
        hooks = []
        if args.extension:
            service = session_dir / "extension"
            shutil.rmtree(service, ignore_errors=True)
            service.mkdir()
            hooks.append(stack.enter_context(analytics_extension(args.extension, service))[1])
        if args.language:
            hooks.append(language_hook(args.language, stack))

        def before_resume(pid):
            for hook in hooks:
                hook(pid)

        process = launch_on_private_desktop([tableau, owned], before_resume=before_resume if hooks else None)
        bridge = None
        try:
            native = open_session(process)
            wait_for_workbook_open(process, native)
            process.resize_main_window(*args.viewport)
            with (session_dir / "bridge.log").open("w", encoding="utf-8") as log:
                bridge = subprocess.Popen(
                    ["uv", "run", "--no-project", "--script", str(PROBE / "tableau_api_bridge.py"),
                     str(process.pid), str(discovery), "--svg-pane-fix"],
                    stdout=log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
                entry = discovery / f"{process.pid}.json"
                while not entry.is_file():
                    if bridge.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError("The bridge did not start; see bridge.log.")
                    time.sleep(0.5)
                if args.language:
                    set_workbook_locale(entry, args.language)
                (session_dir / "ready.json").write_text(json.dumps({
                    "pid": process.pid, "workbook": str(owned), "discovery": str(discovery),
                    "viewport": list(args.viewport)}), encoding="utf-8")
                print(f"ready: Tableau PID {process.pid}", flush=True)
                while (time.monotonic() < deadline and not (session_dir / "stop").exists()
                       and process.poll() is None and bridge.poll() is None):
                    time.sleep(1)
        finally:
            if bridge is not None and bridge.poll() is None:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(bridge.pid)], capture_output=True)
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=15)
            for folder in (*discovery_dirs(), discovery):
                (folder / f"{process.pid}.json").unlink(missing_ok=True)
            (session_dir / "ready.json").unlink(missing_ok=True)
            print("stopped", flush=True)


if __name__ == "__main__":
    main()
