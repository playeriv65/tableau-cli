"""The always-on shared Tableau session: where it lives, how it starts and stops, and what a caller may do in it.

One session (replica/session.py) serves every builder through tableau_cli.py. Each caller is an owner
(--owner or TABLEAU_OWNER); the sheets an owner creates are named `<owner>-...` and an owner writes only to those.
The rules are data in tableau_cli_rules.json, section "shared". This module needs no Tableau and no frida.
"""

import ctypes
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from tableau_errors import EXIT_FAILED, EXIT_REFUSED, EXIT_USAGE, CliError  # noqa: F401  (re-exported)
from tableau_work_root import shared_root

OWNER_PATTERN = re.compile(r"[A-Za-z0-9_]+")  # no hyphen: `a-b-x` must not look like a sheet of owner `a`
PRIVATE_HINT = "use a private session (session.py) for this"
DOWN_HINT = ("No shared Tableau session is ready. Pass --session to use a private session, or run "
             "`tableau-cli shared start --workbook <path>` to start a shared session.")


def shared_rules(rules):
    return rules["shared"]


def shared_dir(rules):
    return Path(os.environ.get("TABLEAU_SHARED_DIR") or shared_root())


def current_path(rules):
    return shared_dir(rules) / "current.json"


def read_current(rules):
    """The contents of current.json, or None when no shared session was started (or it was stopped)."""
    try:
        return json.loads(current_path(rules).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def pid_alive(pid):
    """Whether a process with this id runs (Windows)."""
    if not pid:
        return False
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = ctypes.c_ulong()
    ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(handle)
    return bool(ok) and code.value == 259  # STILL_ACTIVE


# Which session a call uses ---------------------------------------------------------------------------------------


def choose_session(explicit, env, rules):
    """(session_dir, is_shared). An explicit --session or TABLEAU_SESSION is a private session; otherwise the shared
    session named by current.json, when its session directory is ready. Fails fast when there is none."""
    value = explicit or env
    if value:
        path = Path(value)
        if not path.is_dir():
            raise CliError(f"{path} is not a session directory.")
        return path, False
    current = read_current(rules)
    if current is None:
        raise CliError("No shared session is running and no private one was named (--session or TABLEAU_SESSION). "
                       + DOWN_HINT)
    path = Path(current["session"])
    if not (path / "ready.json").is_file() or not pid_alive(current.get("runner")):
        raise CliError(DOWN_HINT)
    return path, True


def check_owner(owner):
    if not owner:
        raise CliError("The shared session needs --owner <batch> (or the env var TABLEAU_OWNER): the name your sheets "
                       "start with, e.g. w4 for sheets named w4-sales.")
    if not OWNER_PATTERN.fullmatch(owner):
        raise CliError(f"The owner {owner!r} may have only letters, digits and underscore.")
    return owner


# What a caller may do ------------------------------------------------------------------------------------------


def matches(entries, namespace, command):
    """The first entry whose namespace and command pattern match, or None."""
    for entry in entries:
        if entry["namespace"] in (namespace, "*") and fnmatchcase(command, entry["command"]):
            return entry
    return None


def read_only(rules, command):
    """A getter that changes nothing; a dialog getter (get-button-config-dialog) opens a modal dialog, so it is not."""
    shared = shared_rules(rules)
    if any(fnmatchcase(command, pattern) for pattern in shared.get("notReadOnly", [])):
        return False
    return any(fnmatchcase(command, pattern) for pattern in shared["readOnly"])


def named_sheets(value, keys):
    """[(path, name)] of every nonblank string under a key in `keys` (a string, a list, or inside a structure)."""
    found = []

    def walk(node, key, where):
        if isinstance(node, dict):
            for child_key, child in node.items():
                walk(child, child_key if child_key in keys else key, f"{where}.{child_key}" if where else child_key)
        elif isinstance(node, list):
            for index, child in enumerate(node):
                walk(child, key, f"{where}[{index}]")
        elif isinstance(node, str) and key in keys and node:
            found.append((where, node))
    walk(value, None, "")
    return found


def prefix_problem(names, owner):
    """Text naming the first of `names` ([(where, name)]) that is not the owner's, or None."""
    for where, name in names:
        if not name.startswith(owner + "-"):
            return (f"{where} names the sheet {name!r}, which is not yours: in the shared session an owner writes only "
                    f"to sheets named {owner}-... Create your own with a name like {owner}-sales.")
    return None


def command_refusal(namespace, command, parameters, owner, rules, shown=None):
    """(kind, reason) for a run the shared session refuses, or None. Reads and read-only commands pass.
    shown: the --show sheet; it names the sheet for commands that take none (dashboard object commands)."""
    if read_only(rules, command):
        return None
    shared = shared_rules(rules)
    entry = matches(shared["deny"], namespace, command)
    if entry:
        return "shared", f"{namespace}:{command} is refused in the shared session. {entry['reason']}"
    names = named_sheets(parameters, set(rules["sheetNameKeys"])) + ([("--show", shown)] if shown else [])
    new_names = [(key, parameters[key]) for key in rules["newSheetNameKeys"] if isinstance(parameters.get(key), str)
                 and parameters[key]]
    if command in shared["createCommands"] and not new_names:
        return "owner", (f"{namespace}:{command} must name the sheet it creates: add "
                         f"\"new-sheet\": \"{owner}-<name>\" (Tableau would call it Sheet N, which is nobody's).")
    if not names and not new_names:
        return "owner", (f"{namespace}:{command} names no sheet, so the shared session cannot tell whose it changes. "
                         f"Pass your sheet ({owner}-...).")
    problem = prefix_problem(names + new_names, owner)
    return ("owner", problem) if problem else None


def operation_refusal(key, scope, sheet, body, owner, copy_name, rules):
    """(kind, reason) for a grouped command (op key `key`, of this scope) the shared session refuses, or None. copy_name: --as, the name of a duplicate."""
    reason = shared_rules(rules)["denyRecipes"].get(key) or shared_rules(rules)["denyRecipeScopes"].get(scope)
    if reason:
        return "shared", f"operation {key} is refused in the shared session. {reason} Shared mode refuses it: {PRIVATE_HINT}."
    names = ([("--sheet", sheet)] if sheet else []) + named_sheets(body, set(rules["sheetNameKeys"]))
    if key in ("create-worksheet", "create-dashboard", "create-story", "rename-sheet"):
        name = body.get("name")
        if not isinstance(name, str) or not name.strip():
            return "owner", f"{key} needs a name starting with {owner}-."
        names.append(("name", name))
    if key == "duplicate-sheet":
        if not copy_name:
            return "owner", f"duplicate-sheet needs --as {owner}-<name>: the copy is renamed to it."
        names.append(("--as", copy_name))
    problem = prefix_problem(names, owner)
    return ("owner", problem) if problem else None


def shown_sheet(command, parameters, rules):
    """The sheet a run is shown on (so its command acts on that sheet whatever was left active, and a read of its
    view is not empty), or None for commands that make, rename or remove sheets."""
    shared = shared_rules(rules)
    if command in shared["noShow"]:
        return None
    names = named_sheets(parameters, set(rules["sheetNameKeys"]))
    return names[0][1] if names else None


# Start, stop, status ---------------------------------------------------------------------------------------------


def session_script():
    return Path(__file__).resolve().parent / "replica" / "session.py"


def read_bridge(session):
    """(baseUrl, token) of the session's bridge, or None."""
    try:
        ready = json.loads((session / "ready.json").read_text(encoding="utf-8"))
        entry = json.loads((Path(ready["discovery"]) / f"{ready['pid']}.json").read_text(encoding="utf-8-sig"))
        return entry["baseUrl"], entry["token"], ready["pid"]
    except (OSError, ValueError, KeyError):
        return None


def shared_workbook(workbook):
    if not workbook:
        raise CliError("Pass --workbook with the path of the workbook to open.")
    source = Path(workbook).expanduser().resolve()
    if not source.is_file():
        raise CliError(f"The workbook {source} does not exist.")
    return source


def start(rules, workbook=None, language=None, hours=None, wait=600):
    """Start the shared session in the background and write current.json once it is ready."""
    shared = shared_rules(rules)
    folder = shared_dir(rules)
    current = read_current(rules)
    if current and pid_alive(current.get("runner")):
        raise CliError(f"The shared session already runs (runner {current['runner']}); `shared restart` restarts it.")
    source = shared_workbook(workbook)
    session = folder / "session"
    folder.mkdir(parents=True, exist_ok=True)
    current_path(rules).unlink(missing_ok=True)
    command = ["uv", "run", "--no-project", "--script", str(session_script()), str(session), str(source),
               "--language", language or shared["language"], "--hours", str(hours or shared["hours"])]
    with (folder / "session.log").open("w", encoding="utf-8") as log:
        runner = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                  creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
    deadline = time.monotonic() + wait
    while not (session / "ready.json").is_file():
        if runner.poll() is not None or time.monotonic() > deadline:
            if runner.poll() is None:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(runner.pid)], capture_output=True)
            raise CliError(f"The shared session did not start; see {folder / 'session.log'}.", EXIT_FAILED)
        time.sleep(1)
    bridge = read_bridge(session)
    record = {"session": str(session), "bridge": bridge[0] if bridge else None, "tableauPid": bridge[2] if bridge else None,
              "runner": runner.pid, "startedAt": time.strftime("%Y-%m-%dT%H:%M:%S"), "workbook": str(source)}
    current_path(rules).write_text(json.dumps(record, indent=2), encoding="utf-8")
    return record


def restart(rules, workbook=None, language=None, hours=None, wait=600):
    """Restart with the prior source workbook unless a new one is supplied."""
    current = read_current(rules) or {}
    source = shared_workbook(workbook or current.get("workbook"))
    stop(rules)
    return start(rules, source, language, hours, wait)


def stop(rules, wait=90):
    """End the shared session: ask session.py to stop, kill its process tree if it does not, remove current.json."""
    current = read_current(rules)
    if current is None:
        return "No shared session was started."
    session = Path(current["session"])
    (session / "stop").write_text("stop", encoding="utf-8")
    deadline = time.monotonic() + wait
    while pid_alive(current.get("runner")) and time.monotonic() < deadline:
        time.sleep(1)
    forced = []
    for pid in (current.get("runner"), current.get("tableauPid")):
        if pid_alive(pid):
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)
            forced.append(pid)
    current_path(rules).unlink(missing_ok=True)
    return "Stopped." + (f" Killed {forced} after {wait} s." if forced else "")


def status(rules, probe):
    """(healthy, text) of the shared session. probe(base, token) answers the bridge's sheet list or raises OSError."""
    current = read_current(rules)
    if current is None:
        return False, "down: no shared session is started (`shared start`)."
    head = f"started {current['startedAt']}, workbook {current['workbook']}"
    if not pid_alive(current.get("runner")):
        return False, f"down: the session runner {current.get('runner')} is gone ({head}). Run `shared restart`."
    bridge = read_bridge(Path(current["session"]))
    if bridge is None:
        return False, f"down: runner alive but the session is not ready (no ready.json) ({head})."
    if not pid_alive(bridge[2]):
        return False, f"down: Tableau (pid {bridge[2]}) is gone ({head}). Run `shared restart`."
    try:
        count = probe(bridge[0], bridge[1])
    except OSError as error:
        return False, (f"blocked: Tableau (pid {bridge[2]}) runs but the bridge did not answer ({error}); a modal dialog "
                       f"is probably open ({head}). Run `shared restart`.")
    return True, f"ok: Tableau pid {bridge[2]}, bridge {bridge[0]}, {count} sheets ({head})."


if __name__ == "__main__":
    sys.exit("tableau_shared.py is used through tableau_cli.py shared ...")
