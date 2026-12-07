# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Look up and run Tableau commands against a running session, like gh or git.

Run it as `tableau-cli` (tableau-cli.cmd or the tableau-cli bash shim: a prepared Python, no per-call uv work) or as
`uv run --no-project --script tableau_cli.py`. `tableau-cli --help` lists everything.

  1. <group> <verb> <json|@file> [--sheet S | --datasource D]    common tasks (field add, mark type, filter range, ...)
  2. run <namespace:command> <json|@file>                         one native command, with the checks (advanced)
  3. search <words> | help <namespace:command>                    the raw command catalogue (advanced)
     read <what> [sheet]  batch <file|->  shared start|stop|restart|status|cleanup

Commands that touch Tableau use a private session when --session <session-dir> or the env var TABLEAU_SESSION names
one (replica/session.py), and otherwise the shared session (Shared/current.json under the work root). In the shared session every
call takes --owner <batch> (or TABLEAU_OWNER), writes only to sheets named <owner>-..., and refuses commands that
change global state (tableau_cli_rules.json, section shared). search and help need no session. Every call is logged
to <session-dir>/cli-calls.jsonl (shared: Shared/cli-calls.jsonl under the work root, with the owner).
Exit codes: 0 ok, 1 Tableau failed the call, 2 usage or session problem, 3 refused before sending.
"""

import argparse
from collections import namedtuple
import contextlib
from fnmatch import fnmatchcase
import io
import json
import os
from pathlib import Path
import shlex
import sys
import time

import tableau_catalogue
import tableau_work_root
from tableau_errors import EXIT_FAILED, EXIT_REFUSED, EXIT_USAGE, CliError

HERE = Path(__file__).resolve().parent
NOTES_DIR = HERE / "command_notes"
RULES_PATH = HERE / "tableau_cli_rules.json"
SHEET_KINDS = ("worksheets", "dashboards", "storyboards")
NAMESPACES = ("tabdoc", "tabui")
SHAPE_DEPTH = 3
PROGRAM = "tableau-cli"
MODE_COMMAND = "change-workbook-ui-mode"
CONNECT_COMMANDS = ("data-catalog-connect-to-file",)
CONNECTION_OPERATIONS = ("connect-datasource", "repoint-datasource")  # operations that leave Tableau on the Data Source page
Target = namedtuple("Target", "session owner log")  # owner is set only in the shared session

# Heavy modules are imported where they are used (a call of search or help needs none of them).


def native_ops():
    import tableau_native_ops
    return tableau_native_ops


def shared_module():
    import tableau_shared
    return tableau_shared


# Catalogue, notes and rules -----------------------------------------------------------------------------------

_rules = None


def rules():
    global _rules
    if _rules is None:
        _rules = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    return _rules


def split_command(text):
    namespace, _, command = text.partition(":")
    if namespace not in NAMESPACES or not command:
        raise CliError(f"A command is <namespace>:<command> with namespace tabdoc or tabui, not {text!r}.")
    return namespace, command


def notes_path(namespace, command, notes_dir=None):
    return (notes_dir or NOTES_DIR) / f"{namespace}__{command}.md"


def load_notes(namespace, command, notes_dir=None):
    path = notes_path(namespace, command, notes_dir)
    return path.read_text(encoding="utf-8") if path.is_file() else None


def notes_commands(notes_dir=None):
    """{(namespace, command)} with a notes file."""
    folder = notes_dir or NOTES_DIR
    names = [path.stem.split("__", 1) for path in folder.glob("*__*.md")] if folder.is_dir() else []
    return {(namespace, command) for namespace, command in names}


def unregistered_commands():
    """Names of the commands run by registry id (tableau_data_pane.UNREGISTERED_COMMANDS)."""
    return tableau_catalogue.unregistered_commands()


def ui_commands():
    """Names of the menu actions run by triggering them (tableau_desktop_ui.UI_COMMANDS), all tabui."""
    return tableau_catalogue.ui_commands()


def without_catalogue(namespace, command):
    return ((namespace == "tabdoc" and command in unregistered_commands())
            or (namespace == "tabui" and command in ui_commands()))


def known_command(namespace, command):
    return tableau_catalogue.entry(namespace, command) is not None or without_catalogue(namespace, command)


def close_names(namespace, command):
    from difflib import get_close_matches
    return get_close_matches(command, tableau_catalogue.names(namespace), 3)


def denied(namespace, command, entries=None, *, parameters=None):
    """The refusal reason, or None. A rule may require exact parameter values."""
    parameters = parameters or {}
    for entry in entries if entries is not None else rules()["denylist"]:
        if (entry["namespace"] in (namespace, "*") and fnmatchcase(command, entry["command"])
                and all(parameters.get(key) == value for key, value in entry.get("parameters", {}).items())):
            return entry["reason"]
    return None


# Grouped commands: <group> <verb> --------------------------------------------------------------------------------


def command_table():
    """{group: {verb: item}} of tableau_cli_rules.json "commands", plus an `other` group holding every operation
    (a NATIVE_OPERATIONS or FILE_OPERATIONS entry) the table does not name yet, as <other> <op key>. item has op,
    summary and example."""
    table = {group: dict(verbs) for group, verbs in rules()["commands"].items()}
    named = {item["op"] for verbs in table.values() for item in verbs.values()}
    for key in tableau_catalogue.operation_kinds_cached():
        if key not in named:
            table.setdefault("other", {})[key] = {
                "op": key, "summary": "(no description yet: add it to tableau_cli_rules.json, commands)",
                "example": {"body": {}}}
    return table


def op_names():
    """{op key: "<group> <verb>"}."""
    return {item["op"]: f"{group} {verb}" for group, verbs in command_table().items() for verb, item in verbs.items()}


def example_line(group, verb, item):
    example = item["example"]
    body = json.dumps(example["body"], separators=(",", ":"), ensure_ascii=False)
    return " ".join([PROGRAM, group, verb, f"'{body}'", *([example["flags"]] if example.get("flags") else [])])


def prefer_map():
    """{command or fnmatch pattern: [op key]}: the main command of every operation (read from NATIVE_OPERATIONS and
    FILE_OPERATIONS) and the commands rules "uses" lists."""
    found = {}
    for key, kind in tableau_catalogue.operation_kinds_cached().items():
        found.setdefault(kind, []).append(key)
    for pattern, keys in rules()["uses"].items():
        if pattern != "comment":
            found.setdefault(pattern, []).extend(keys)
    return found


def prefer_hint(namespace, command):
    """"Prefer: tableau-cli field add ..." for a command a grouped command wraps, or None."""
    full, keys = f"{namespace}:{command}", []
    for pattern, ops in prefer_map().items():
        if fnmatchcase(full, pattern):
            keys += [key for key in ops if key not in keys]
    names = op_names()
    labels = [names[key] for key in keys if key in names]
    if not labels:
        return None
    return (f"Prefer: {' or '.join(f'{PROGRAM} {label}' for label in labels)}  "
            f"(it builds the arguments for you; `{PROGRAM} {labels[0]} --help` shows its body)")


# search -------------------------------------------------------------------------------------------------------


def synonyms(words):
    """[command]: the commands (raw `namespace:name`, or a grouped `group verb`) whose synonym phrases in the rules
    ("searchSynonyms") contain every word, for words the command names do not say (activate sheet, grand totals)."""
    found = []
    for entry in rules().get("searchSynonyms", []):
        if any(all(word in phrase for word in words) for phrase in entry["phrases"]):
            found += [command for command in entry["commands"] if command not in found]
    return found


def search_commands(words):
    """One line per grouped command whose group, verb, operation key, summary or body keys contain every word, or
    that a synonym names."""
    words = [word.lower() for word in words]
    named = [command for command in synonyms(words) if ":" not in command]
    lines = []
    for group, verbs in command_table().items():
        for verb, item in verbs.items():
            text = " ".join([group, verb, item["op"], item["summary"], *item["example"]["body"]]).lower()
            if all(word in text for word in words) or f"{group} {verb}" in named:
                lines.append(f"  {group} {verb:<14}{item['summary']}")
    return lines


def notes_texts(notes_dir=None):
    """{(namespace, command): the lowercase text of its notes file}."""
    return {key: load_notes(*key, notes_dir).lower() for key in notes_commands(notes_dir)}


def search(words, limit=30, notes_dir=None):
    """(total, lines): one line per raw command whose name, a parameter name, a synonym or its notes text contains
    every word. Order: the name says all words, then a synonym names it, then parameter names, then the notes."""
    words = [word.lower() for word in words]
    notes = notes_texts(notes_dir)
    named = {tuple(command.split(":", 1)) for command in synonyms(words) if ":" in command}
    hits = []
    listed = {(namespace, command) for namespace, command, _, _ in tableau_catalogue.rows()}
    candidates = [(namespace, command, spec, params) for namespace, command, spec, params in tableau_catalogue.rows()]
    candidates += [(namespace, command, None, []) for namespace, command in
                   ({("tabdoc", command) for command in unregistered_commands()}
                    | {("tabui", command) for command in ui_commands()} | set(notes)) - listed]
    for namespace, command, spec, params in candidates:
        full = f"{namespace}:{command}"
        text = notes.get((namespace, command), "")
        if (namespace, command) in named:
            rank = 1
        elif all(word in full for word in words):
            rank = 0
        elif all(any(word in part for part in (full, *params)) for word in words):
            rank = 2
        elif all(any(word in part for part in (full, *params, text)) for word in words):
            rank = 3
        else:
            continue
        description = f"{full}  {spec}" if spec is not None else (
            f"{full}  (no catalogue entry; runs by registry id or as a menu action)")
        hits.append((rank, full, description + ("  [notes]" if (namespace, command) in notes else "")))
    hits.sort()
    return len(hits), [line for _, _, line in hits[:limit]]


# help ---------------------------------------------------------------------------------------------------------

def type_text(parameter):
    """One-line type of a parameter or struct field."""
    category, type_name = parameter["category"], parameter.get("type", "")
    if category == 1:
        return f"enum {{{'|'.join(parameter['values'])}}}" if parameter.get("values") else "string"
    if category == 2:
        return f"number ({type_name})"
    if category == 3:
        return "bool"
    if category in (4, 7):
        return f"list of {type_name}"
    if category == 6:
        return type_name
    return f"{parameter.get('container', 'value').lower()} {type_name}".strip()


def shape_lines(parameter, name_key, indent, depth, table, seen=()):
    """Lines describing a parameter and, for a structure, its fields (keys are jsonName), to depth."""
    lines = [f"{'  ' * indent}{parameter[name_key]}: {type_text(parameter)}"]
    type_name = parameter.get("type", "")
    if parameter["category"] in (6, 7) and type_name in table and type_name not in seen:
        if depth <= 0:
            lines[0] += " {...}"
        else:
            for field in table[type_name] or []:
                lines += shape_lines(field, "jsonName", indent + 1, depth - 1, table, (*seen, type_name))
    return lines


def render_help(namespace, command, notes_dir=None):
    """The help text of a command: the Prefer hint, the catalogue, then its notes verbatim. None when there is
    nothing to show."""
    entry = tableau_catalogue.entry(namespace, command)
    notes = load_notes(namespace, command, notes_dir)
    full = f"{namespace}:{command}"
    if entry is None and notes is None and not without_catalogue(namespace, command):
        return None
    lines = []
    hint = prefer_hint(namespace, command)
    if hint:
        lines += [hint, ""]
    if entry is None:
        lines.append(f"{full}  (no catalogue entry: it runs by registry id or as a menu action; Tableau checks its parameters)")
    else:
        lines.append(f"{full}  {entry['inputSpec']['text']}")
        lines.append("  Top-level names are the ones run takes; keys inside a structure are its jsonName. "
                     "[x] optional, (a | b) exactly one of.")
        table = tableau_catalogue.structures()
        declared = entry["input"] + entry.get("otherInputs", [])
        lines.append("parameters:")
        for parameter in declared:
            lines += shape_lines(parameter, "name", 1, SHAPE_DEPTH, table)
        if entry["output"]:
            lines.append("result:")
            for parameter in entry["output"]:
                lines += shape_lines(parameter, "name", 1, 1, table)
        for group in entry["inputSpec"]["atMostOneOf"]:
            lines.append(f"at most one of: {', '.join(group)}")
    if notes is not None:
        body = notes.rstrip().splitlines()
        if body and body[0].startswith("Prefer:") and hint:  # the generated hint above says the same
            body = body[1:]
        lines += ["", "--- notes", "\n".join(body).strip("\n")]
    return "\n".join(lines)


# run: checks before anything is sent ---------------------------------------------------------------------------


def sheet_problem(value, names, keys, path=""):
    """The first argument that names a sheet absent from `names`, as text, or None. A value is checked when its key
    is one of `keys` (a string, a list of strings, or inside a structure under that key)."""
    def walk(node, key, where):
        if isinstance(node, dict):
            for child_key, child in node.items():
                found = walk(child, child_key if child_key in keys else key, f"{where}.{child_key}" if where else child_key)
                if found:
                    return found
        elif isinstance(node, list):
            for index, child in enumerate(node):
                found = walk(child, key, f"{where}[{index}]")
                if found:
                    return found
        elif isinstance(node, str) and key in keys and node and node not in names:
            return (f"{where} names the sheet {node!r}, which does not exist; the sheets are {sorted(names)}. "
                    "Commands such as duplicate-sheet hang on an unknown sheet name.")
        return None
    return walk(value, None, path)


def command_checks(namespace, command, parameters):
    """The reason to refuse before contacting Tableau (and its kind), or None."""
    reason = denied(namespace, command, parameters=parameters)
    if reason:
        return "denylist", f"{namespace}:{command} is refused. {reason}"
    if not known_command(namespace, command):
        close = close_names(namespace, command)
        return "unknown command", (f"{namespace}:{command} is not in the catalogue"
                                   + (f"; close names: {close}" if close else "") + ". Try: search <words>.")
    problem = tableau_catalogue.command_problem(command, parameters, namespace)
    if problem:
        return "catalogue", problem + f" See: help {namespace}:{command}."
    return None


def load_json_argument(text):
    """A JSON object from the argument text, or from the file named @path."""
    raw = Path(text[1:]).read_text(encoding="utf-8-sig") if text.startswith("@") else text
    try:
        value = json.loads(raw)
    except ValueError as error:
        raise CliError(f"The argument is not valid JSON ({error}); pass @file to avoid shell quoting.")
    if not isinstance(value, dict):
        raise CliError("The argument must be a JSON object.")
    return value


# Bridge --------------------------------------------------------------------------------------------------------


class Bridge:
    """The session's bridge, found as replica/tool.mjs finds the relay: <session>/ready.json names the discovery
    directory and Tableau PID, whose entry holds the bridge's baseUrl and token."""

    def __init__(self, session, shared=False):
        self.shared = shared
        self.session = session
        try:
            ready = json.loads((session / "ready.json").read_text(encoding="utf-8"))
            entry = json.loads((Path(ready["discovery"]) / f"{ready['pid']}.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, KeyError) as error:
            raise CliError(shared_module().DOWN_HINT if shared else
                           f"No running session in {session} ({error}); start one with replica/session.py.")
        self.base, self.token = entry["baseUrl"], entry["token"]

    def call(self, method, path, body=None, timeout=60):
        """(status, parsed body or bytes) of one request."""
        from urllib.error import HTTPError, URLError
        from urllib.request import Request, urlopen
        request = Request(self.base + path, method=method, headers={"Authorization": f"Bearer {self.token}"},
                          data=json.dumps(body).encode() if body is not None else None)
        if body is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with urlopen(request, timeout=timeout) as response:
                status, data = response.status, response.read()
        except HTTPError as error:
            status, data = error.code, error.read()
        except (URLError, OSError) as error:
            raise CliError(f"The bridge did not answer ({error}); " + (
                shared_module().DOWN_HINT if self.shared else "is the session still running?"), EXIT_FAILED)
        try:
            return status, json.loads(data)
        except ValueError:
            return status, data

    def sheets(self):
        """[(kind, name, id, active)] of every sheet."""
        found = []
        for kind in SHEET_KINDS:
            status, body = self.call("GET", f"/v0/workbook/{kind}")
            if status != 200:
                raise CliError(f"The bridge could not list {kind}: HTTP {status} {body}", EXIT_FAILED)
            found += [(kind, item["name"], item["id"], bool(item.get("isActiveSheet"))) for item in body[kind]]
        return found

    def datasource_name(self, wanted):
        """The internal name (the route id) of the datasource whose name or caption is `wanted`."""
        status, body = self.call("GET", "/v0/workbook/datasources")
        if status != 200:
            raise CliError(f"The bridge could not list datasources: HTTP {status} {body}", EXIT_FAILED)
        found = [item["name"] for item in body["datasources"] if wanted in (item["name"], item.get("caption"))]
        if len(found) != 1:
            listed = [f"{item['name']} ({item.get('caption')})" for item in body["datasources"]]
            raise CliError(f"No datasource named or captioned {wanted!r}; the datasources are {listed}.", EXIT_REFUSED)
        return found[0]

    def ensure_document_mode(self, sheet=None):
        """Leave the Data Source page for `sheet` (default: the active or first worksheet). Tableau stays on that page
        after a data connection, and there worksheet commands fail, reads come back empty or 502 and goto-sheet does
        nothing."""
        status, answer = self.call("GET", "/v0/bridge/uiMode")
        if status != 200:
            raise CliError(f"The bridge could not tell whether Tableau shows the Data Source page: HTTP {status} {answer}",
                           EXIT_FAILED)
        if answer["uiMode"] != "data-source":
            return False
        sheets = self.sheets()
        name = sheet or next((n for _, n, _, active in sheets if active), None) or next(
            (n for kind, n, _, _ in sheets if kind == "worksheets"), None) or sheets[0][1]
        self.run_command("tabdoc", "change-workbook-ui-mode", {"ui-mode": "document", "sheet-name": name})
        return True

    def run_command(self, namespace, command, parameters, show=None, timeout=30):
        body = {"namespace": namespace, "command": command, "parameters": parameters, "timeout": timeout}
        if show:
            body["show"] = show
        status, answer = self.call("POST", "/v0/bridge/commands:run", body, timeout=timeout + 60)
        return operation_result(status, answer)


def operation_result(status, answer):
    """The result of a SUCCEEDED operation; CliError (exit 1) with Tableau's answer otherwise."""
    if status == 200 and isinstance(answer, dict) and answer.get("state") == "SUCCEEDED":
        return answer.get("result") or {}
    if isinstance(answer, dict):
        text = (answer.get("error") or {}).get("message") or answer.get("detail") or json.dumps(answer)
    else:
        text = answer.decode("utf-8", errors="replace")
    raise CliError(text, EXIT_FAILED)


def find_sheet(bridge, name, kinds=SHEET_KINDS):
    for kind, sheet_name, sheet_id, _ in bridge.sheets():
        if sheet_name == name and kind in kinds:
            return kind, sheet_id
    names = sorted(sheet_name for kind, sheet_name, _, _ in bridge.sheets() if kind in kinds)
    raise CliError(f"No {'/'.join(kinds)[:-1]} named {name!r}; the sheets are {names}.", EXIT_REFUSED)


# Session, log and commands -------------------------------------------------------------------------------------

_batch_bridges = None  # set to a dict while a batch runs: one Bridge per session, found once


def open_bridge(session, shared=False):
    if _batch_bridges is None:
        return Bridge(session, shared)
    if (session, shared) not in _batch_bridges:
        _batch_bridges[(session, shared)] = Bridge(session, shared)
    return _batch_bridges[(session, shared)]


def target(args):
    """The session this call uses, and in the shared session its owner."""
    tableau_shared = shared_module()
    session, is_shared = tableau_shared.choose_session(args.session, os.environ.get("TABLEAU_SESSION"), rules())
    if not is_shared:
        return Target(session, None, session / "cli-calls.jsonl")
    owner = tableau_shared.check_owner(args.owner or os.environ.get("TABLEAU_OWNER"))
    return Target(session, owner, tableau_shared.shared_dir(rules()) / "cli-calls.jsonl")


def log_call(log, record):
    with log.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%S"), **record}, ensure_ascii=False) + "\n")


def logged(where, record, action):
    """Run action(), log the call (with its owner in the shared session) and its outcome, and return the value."""
    started = time.monotonic()
    if where.owner:
        record = {"owner": where.owner, **record}
    try:
        value = action()
    except CliError as error:
        outcome = "refused" if error.exit_code == EXIT_REFUSED else "failed"
        log_call(where.log, {**record, "outcome": outcome, "error": str(error),
                             "seconds": round(time.monotonic() - started, 2)})
        raise
    log_call(where.log, {**record, "outcome": "ok", "seconds": round(time.monotonic() - started, 2)})
    return value


def cmd_search(args):
    lines = search_commands(args.words)
    if lines:
        print(f"Commands (use these first; `{PROGRAM} <group> <verb> --help` shows the body):")
        print("\n".join(lines))
    total, raw = search(args.words, args.limit)
    print("Raw commands (run <namespace:command>; advanced):" if lines else "Raw commands (run <namespace:command>):")
    print("\n".join(f"  {line}" for line in raw) if raw else "  No command matches.")
    if total > len(raw):
        print(f"  ... {total - len(raw)} more; add words or raise --limit.")


def cmd_help(args):
    namespace, command = split_command(args.command)
    text = render_help(namespace, command)
    if text is None:
        close = close_names(namespace, command)
        raise CliError(f"{args.command} is unknown" + (f"; close names: {close}" if close else "") + ".")
    print(text)


def cmd_run(args):
    where = target(args)
    namespace, command = split_command(args.command)
    parameters = load_json_argument(args.json)
    hint = prefer_hint(namespace, command)
    if hint:
        print(hint, file=sys.stderr)

    def action():
        refusal = command_checks(namespace, command, parameters)
        if not refusal and where.owner:
            refusal = shared_module().command_refusal(namespace, command, parameters, where.owner, rules(),
                                                      shown=args.show)
        if refusal:
            raise CliError(f"refused ({refusal[0]}): {refusal[1]}", EXIT_REFUSED)
        bridge = open_bridge(where.session, bool(where.owner))
        names = {name for _, name, _, _ in bridge.sheets()}
        problem = sheet_problem(parameters, names, set(rules()["sheetNameKeys"]))
        if problem:
            raise CliError(f"refused (sheet): {problem}", EXIT_REFUSED)
        taken = [parameters[key] for key in rules()["newSheetNameKeys"] if parameters.get(key) in names]
        if taken:
            raise CliError(f"refused (sheet): the name {taken[0]!r} is already a sheet; Tableau answers success and "
                           "leaves the sheet as it was.", EXIT_REFUSED)
        if args.show and args.show not in names:
            raise CliError(f"refused (sheet): --show {args.show!r} is not an existing sheet.", EXIT_REFUSED)
        if args.show and where.owner:
            problem = shared_module().prefix_problem([("--show", args.show)], where.owner)
            if problem:
                raise CliError(f"refused (owner): {problem}", EXIT_REFUSED)
        # A command naming a sheet runs with that sheet shown (--show names another), and the active sheet comes back.
        show = args.show or shared_module().shown_sheet(command, parameters, rules())
        named = shared_module().named_sheets(parameters, set(rules()["sheetNameKeys"]))
        if command != MODE_COMMAND and (show or named):
            bridge.ensure_document_mode(show or named[0][1])
        before = next((name for _, name, _, active in bridge.sheets() if active), None) if command in CONNECT_COMMANDS else None
        result = bridge.run_command(namespace, command, parameters, show=show, timeout=args.timeout)
        if command in CONNECT_COMMANDS:  # Tableau now shows the new data source's page: back to the sheets
            bridge.ensure_document_mode(before)
        return result

    print(json.dumps(logged(where, {"cmd": "run", "command": f"{namespace}:{command}", "args": parameters}, action),
                     ensure_ascii=False))


# Grouped commands: the operations behind them ------------------------------------------------------------------


def all_operations():
    """Every operation: the bridge's native operations and the File menu ones (save, save-as, export)."""
    module = native_ops()
    return {**module.NATIVE_OPERATIONS, **module.FILE_OPERATIONS}


def arg_text(key, arg):
    kind = {"enum": f"one of {'|'.join(map(str, arg.values))}", "int": f"whole number >= {arg.minimum}",
            "texts": "list of nonblank strings", "field": "'[datasource].[instance]'", "text": "nonblank text",
            "string": "string", "number": "number", "bool": "true|false", "bracket": "'[Name]'",
            "object": "object", "list": "list"}[arg.kind]
    return f"{key}{'*' if arg.required else ''}: {kind}{' or null' if arg.nullable else ''}"


SCOPE_FLAGS = {"worksheet": "--sheet <worksheet>", "sheet": "--sheet <worksheet, dashboard or story>",
               "datasource": "--datasource <name or caption>", "workbook": ""}


def operation_help(group, verb):
    """The full help of one grouped command: usage, body arguments, what it runs, an example."""
    item = command_table()[group][verb]
    op = all_operations()[item["op"]]
    flags = SCOPE_FLAGS[op.scope]
    lines = [f"{PROGRAM} {group} {verb} <json|@file>{' ' + flags if flags else ''}", f"  {item['summary']}",
             f"  runs {op.kind}; scope {op.scope}", "body (* required):"]
    if op.args is None:
        lines.append("  as described below")
    else:
        lines += [f"  {arg_text(name, arg)}" for name, arg in op.args.items()] or ["  {}"]
    lines += [f"result: {op.response}", "", op.description, "", "example:", f"  {example_line(group, verb, item)}"]
    return "\n".join(lines)


def qualify_field(bridge, body):
    """body with its "field" '[caption].[instance]' written with the data source's internal name: the commands
    behind the grouped ones refuse a caption (Tableau: "bad value: fn"). Anything else is returned as it is."""
    from tableau_native_ops import parse_field
    parsed = parse_field(body.get("field"))
    if parsed is None:
        return body
    status, answer = bridge.call("GET", "/v0/workbook/datasources")
    if status != 200:
        raise CliError(f"The bridge could not list datasources: HTTP {status} {answer}", EXIT_FAILED)
    sources = answer["datasources"]
    if any(item["name"] == parsed[0] for item in sources):
        return body
    named = [item["name"] for item in sources if item.get("caption") == parsed[0]]
    if len(named) != 1:
        return body
    escaped = parsed[1].replace("]", "]]")
    return {**body, "field": f"[{named[0]}].[{escaped}]"}


def cmd_operation(args):
    group, verb = args.group, args.verb
    if args.show_help or args.json is None:
        text = operation_help(group, verb)
        if args.show_help:
            print(text)
            return
        raise CliError(text)
    where = target(args)
    session = where.session
    key = command_table()[group][verb]["op"]
    operations = all_operations()
    op = operations[key]
    body = load_json_argument(args.json)
    module = native_ops()

    def guarded(call):
        """call, after the shared session's checks (owner prefix, denied operations, the name of a duplicate)."""
        def action():
            if where.owner:
                refusal = shared_module().operation_refusal(key, op.scope, args.sheet, body, where.owner,
                                                            args.copy_as, rules())
                if refusal:
                    raise CliError(f"refused ({refusal[0]}): {refusal[1]}", EXIT_REFUSED)
            return call()
        return action

    label = f"{group} {verb}"
    if key in module.FILE_OPERATIONS:
        record = {"cmd": "op", "op": key, "command": label, "sheet": None, "args": body}
        print(json.dumps(logged(where, record, guarded(lambda: file_operation(session, key, body, args.timeout))),
                         ensure_ascii=False))
        return

    def action():
        problem = op.problem(body)
        if problem:
            raise CliError(f"refused (body): {problem} See: {PROGRAM} {label} --help.", EXIT_REFUSED)
        bridge = open_bridge(session, bool(where.owner))
        qualified = qualify_field(bridge, body)
        path = op.path
        from urllib.parse import quote
        if op.scope == "datasource":
            if not args.datasource:
                raise CliError(f"{label} runs on a datasource: add --datasource <name>.", EXIT_REFUSED)
            path = path.replace("{id}", quote(bridge.datasource_name(args.datasource), safe=""))
        elif op.scope != "workbook":
            if not args.sheet:
                raise CliError(f"{label} runs on a {op.scope}: add --sheet <name>.", EXIT_REFUSED)
            _, sheet_id = find_sheet(bridge, args.sheet, ("worksheets",) if op.scope == "worksheet" else SHEET_KINDS)
            bridge.ensure_document_mode(args.sheet)
            path = path.replace("{id}", quote(sheet_id, safe=""))
        before = (next((name for _, name, _, active in bridge.sheets() if active), None)
                  if key in CONNECTION_OPERATIONS else None)
        status, answer = bridge.call("POST", path, qualified, timeout=args.timeout)
        result = operation_result(status, answer)
        if key in CONNECTION_OPERATIONS:  # Tableau now shows the data source's page: back to the sheets
            bridge.ensure_document_mode(before)
        if where.owner and key == "duplicate-sheet":  # Tableau names the copy "X (2)": give it the owner's name
            if args.copy_as in {name for _, name, _, _ in bridge.sheets()}:
                raise CliError(f"The copy was made as {result['sheet']!r}, but {args.copy_as!r} already exists; "
                               "rename it with run tabdoc:rename-sheet.", EXIT_FAILED)
            bridge.run_command("tabdoc", "rename-sheet", {"sheet": result["sheet"], "new-sheet": args.copy_as})
            result = {**result, "sheet": args.copy_as}
        return result

    record = {"cmd": "op", "op": key, "command": label, "sheet": args.sheet, "args": body}
    print(json.dumps(logged(where, record, guarded(action)), ensure_ascii=False))


# File menu operations: save, save-as, export ------------------------------------------------------------------


def session_files(session):
    """(workbook, written): the session's own workbook file now (ready.json's copy, or the last file a save-as of
    this session wrote) and every file a File command of this session wrote, from cli-calls.jsonl."""
    workbook = json.loads((session / "ready.json").read_text(encoding="utf-8"))["workbook"]
    written, log = [], session / "cli-calls.jsonl"
    for line in log.read_text(encoding="utf-8").splitlines() if log.is_file() else []:
        record = json.loads(line)
        if (record.get("cmd") == "op" and record.get("op") in ("save-as", "export")
                and record.get("outcome") == "ok"):
            written.append(record["args"]["filePath"])
            if record["op"] == "save-as":
                workbook = record["args"]["filePath"]
    return workbook, written


def settled(bridge, status, answer, timeout):
    """The operation a File route answered, waited for when it is still RUNNING (HTTP 202)."""
    from urllib.parse import quote
    deadline = time.monotonic() + timeout
    while status == 202 and isinstance(answer, dict) and answer.get("state") == "RUNNING":
        if time.monotonic() > deadline:
            raise CliError(f"Tableau was still working after {timeout} s; a dialog may be waiting.", EXIT_FAILED)
        time.sleep(1)
        status, answer = bridge.call("GET", f"/v0/operations/{quote(answer['id'], safe='')}")
    return status, answer


def file_operation(session, key, body, timeout):
    """One File menu operation: check the body and the destination, run the bridge's UI route, report the file."""
    module = native_ops()
    op = module.FILE_OPERATIONS[key]
    problem = op.problem(body)
    if problem:
        raise CliError(f"refused (body): {problem}", EXIT_REFUSED)
    workbook, written = session_files(session)
    folders = [{"session": session.resolve(), "work": tableau_work_root.work_root().resolve()}[name] for name in op.roots]
    target = body.get("filePath", workbook)
    problem = module.destination_problem(target, folders, [workbook, *written],
                                         op.extensions(body) if op.extensions else None)
    if problem:
        raise CliError(f"refused (destination): {problem}", EXIT_REFUSED)
    bridge = open_bridge(session)
    status, answer = bridge.call("POST", op.path, body, timeout=timeout)
    status, answer = settled(bridge, status, answer, timeout)
    if isinstance(answer, dict) and answer.get("state") == "CANCELLED":
        raise CliError("Tableau cancelled the operation (a dialog was dismissed).", EXIT_FAILED)
    result = operation_result(status, answer)
    path = Path(target)
    if not path.is_file() or path.stat().st_size == 0:
        raise CliError(f"Tableau reported success but {path} is missing or empty.", EXIT_FAILED)
    return {**result, "path": str(path), "bytes": path.stat().st_size}


# read ----------------------------------------------------------------------------------------------------------


def shelves_text(result):
    lines = []
    for shelf in result["shelves"]["shelfList"]:
        pills = [f"{item['fn']}" + (f" ({item['encodingTypePresModel']['encodingType']})"
                 if shelf["shelfType"] == "encoding-shelf" else "") for item in shelf.get("shelfItems", [])]
        lines.append(f"{shelf['shelfType']}: " + (", ".join(pills) if pills else "-"))
    return "\n".join(lines)


def sheets_text(sheets):
    return "\n".join(f"{kind[:-1]}\t{name}\t{sheet_id}" + ("\tactive" if active else "")
                     for kind, name, sheet_id, active in sheets)


def window_text(value, sheet):
    """The <window> element of a worksheet (cards, viewpoint zoom) cut from the workbook document."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(value)
    window = next((w for w in root.findall("windows/window") if w.get("name") == sheet), None)
    if window is None:
        raise CliError(f"The workbook document has no window of sheet {sheet}.", EXIT_FAILED)
    return ET.tostring(window, encoding="unicode")


# Formats that also need the sheet name.
SHEET_FORMATS = {"window": window_text}

# How a read's answer is printed (rules.json "reads" names one; default json).
FORMATS = {
    "json": lambda value: json.dumps(value, ensure_ascii=False),
    "text": lambda value: value.decode("utf-8") if isinstance(value, bytes) else json.dumps(value),
    "shelves": shelves_text,
    "sheets": sheets_text,
}


def fill(template, values):
    """template with {placeholders} filled, through nested dicts and lists."""
    if isinstance(template, str):
        return template.format(**values)
    if isinstance(template, dict):
        return {key: fill(item, values) for key, item in template.items()}
    if isinstance(template, list):
        return [fill(item, values) for item in template]
    return template


def read_values(args):
    """The placeholders a reads-table entry may use, from the CLI arguments (sheet and datasource ids come later)."""
    from urllib.parse import quote

    def flag(value):
        return "true" if value else ""

    return {"sheet": args.sheet or "", "out": args.out or "", "kind": "", "id": "", "ds": "",
            "mime": "image/svg+xml" if (args.out or "").lower().endswith(".svg") else "image/png",
            "table": quote(args.table or "", safe=""), "operation": quote(args.id or "", safe=""),
            "formula": args.formula or "", "max_rows": str(args.max_rows or ""),
            "ignore_aliases": flag(args.ignore_aliases), "ignore_selection": flag(args.ignore_selection),
            "all_columns": flag(args.all_columns), "selection": "explicit" if args.field else ""}


def read_query(spec, values, args):
    """The ?query of a get entry: its `query` templates (empty values dropped) and the repeated --field values."""
    from urllib.parse import quote
    pairs = [(key, fill(item, values)) for key, item in spec.get("query", {}).items()]
    pairs = [(key, text) for key, text in pairs if text != ""]
    for key, source in spec.get("repeat", {}).items():
        pairs += [(key, item) for item in getattr(args, source) or []]
    return "&".join(f"{key}={quote(text, safe='')}" for key, text in pairs)


def run_read(bridge, spec, args):
    """The printable answer of one reads-table entry for the args (sheet, datasource, out, timeout, ...)."""
    import tableau_reads
    from urllib.parse import quote
    values = read_values(args)
    for need in spec.get("needs", []):
        if not getattr(args, need, None):
            raise CliError(f"read {args.what} needs --{need}.")
    if "out" in spec.get("needs", []) and not Path(args.out).is_absolute():
        raise CliError("--out must be an absolute file path.")
    if spec["sheet"] is not None:
        if not args.sheet:
            raise CliError(f"read {args.what} needs a sheet name.")
        kind, sheet_id = find_sheet(bridge, args.sheet, tuple(spec["sheet"]))
        bridge.ensure_document_mode(args.sheet)
        values.update(kind=kind, id=quote(sheet_id, safe=""))
    if spec.get("datasource") and args.datasource:
        values["ds"] = quote(bridge.datasource_name(args.datasource), safe="")
    if spec.get("list"):
        value = bridge.sheets()
    elif "local" in spec:
        return tableau_reads.LOCAL[spec["local"]](bridge, args)
    elif "get" in spec or "post" in spec:
        query = read_query(spec, values, args)
        if "post" in spec:
            body = {key: text for key, text in fill(spec["body"], values).items() if text != ""}
            status, value = bridge.call("POST", fill(spec["post"], values), body, timeout=args.timeout)
        else:
            status, value = bridge.call("GET", fill(spec["get"], values) + (f"?{query}" if query else ""),
                                        timeout=args.timeout)
        if status != 200:
            raise CliError(f"HTTP {status}: {value if isinstance(value, dict) else value[:300]}", EXIT_FAILED)
    else:
        commands = spec["command"] if isinstance(spec["command"], list) else [spec["command"]]
        answers = {}
        for text in commands:
            namespace, command = split_command(text)
            answers[text] = bridge.run_command(namespace, command, fill(spec.get("parameters", {}), values),
                                               show=args.sheet if spec.get("show") else None)
        value = answers[commands[0]] if len(commands) == 1 else answers
    if spec.get("format") in SHEET_FORMATS:
        return SHEET_FORMATS[spec["format"]](value, args.sheet)
    if spec.get("format") in tableau_reads.FORMATS:
        return tableau_reads.FORMATS[spec["format"]](value, args, spec)
    return FORMATS[spec.get("format", "json")](value)


def cmd_read(args):
    spec = rules()["reads"][args.what]
    if spec.get("local") == "pixel" or (spec.get("local") == "traces" and args.file):
        print(run_read(None, spec, args))
        return
    where = target(args)
    print(logged(where, {"cmd": "read", "what": args.what, "sheet": args.sheet},
                 lambda: run_read(open_bridge(where.session, bool(where.owner)), spec, args)))


# batch: many commands, one process ----------------------------------------------------------------------------


def batch_argv(line):
    """The argument list of one batch line: a JSON array of strings, or shell-style words (a JSON object or array
    may be written bare or in quotes). None for a blank or # line."""
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    if line.startswith("["):
        try:
            words = json.loads(line)
        except ValueError as error:
            raise CliError(f"the line starts with [ but is not a JSON array ({error})")
        if not isinstance(words, list) or not all(isinstance(word, str) for word in words):
            raise CliError("a JSON line must be an array of strings")
        return words
    return split_words(line)


def json_token_end(line, start):
    """Index just past the JSON object or array that starts at line[start], matching brackets outside JSON strings."""
    closers, in_string, index = [], False, start
    while index < len(line):
        char = line[index]
        if in_string:
            if char == "\\":
                index += 1
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in "{[":
            closers.append("}" if char == "{" else "]")
        elif char in "}]":
            if not closers or closers.pop() != char:
                raise CliError(f"unbalanced {char!r} at column {index + 1} of the line")
            if not closers:
                return index + 1
        index += 1
    if in_string:
        raise CliError(f"unterminated string in the JSON argument that starts at column {start + 1}")
    raise CliError(f"unbalanced JSON argument that starts at column {start + 1}: missing {closers[-1]!r}")


def split_words(line):
    """Shell-style words, except that a word starting with { or [ is one raw JSON value up to its matching bracket."""
    words, index = [], 0
    while index < len(line):
        if line[index].isspace():
            index += 1
        elif line[index] in "{[":
            end = json_token_end(line, index)
            if end < len(line) and not line[end].isspace():
                raise CliError(f"unexpected {line[end]!r} right after the JSON argument ending at column {end}")
            words.append(line[index:end])
            index = end
        else:
            end = index
            quote = None
            while end < len(line) and (quote or not line[end].isspace()):
                if quote == '"' and line[end] == "\\":
                    end += 1
                elif quote:
                    quote = None if line[end] == quote else quote
                elif line[end] in "'\"":
                    quote = line[end]
                elif line[end] == "\\":
                    end += 1
                end += 1
            try:
                words.extend(shlex.split(line[index:end]))
            except ValueError as error:
                raise CliError(f"cannot split the line into words ({error})")
            index = end
    return words


def run_line(parser, argv, inherited):
    """(exit code, stdout, stderr) of one command run in this process; session and owner default to `inherited`."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            args = parser.parse_args(argv)
            if args.subcommand is None:
                raise CliError("empty command")
            if args.subcommand == "batch":
                raise CliError("batch cannot run batch.")
            args.session = getattr(args, "session", None) or inherited.session
            args.owner = getattr(args, "owner", None) or inherited.owner
            args.handler(args)
            code = 0
        except CliError as error:
            code = error.exit_code
            if str(error):
                print(str(error), file=sys.stderr)
        except SystemExit as error:  # argparse: usage error (2) or --help (0)
            code = error.code if isinstance(error.code, int) else EXIT_USAGE
    return code, out.getvalue(), err.getvalue()


def batch_record(number, text, code, out, err):
    record = {"line": number, "command": text, "ok": code == 0, "exit": code}
    out = out.strip()
    if out:
        try:
            record["result"] = json.loads(out)
        except ValueError:
            record["result"] = out
    if err.strip():
        record["error" if code else "note"] = err.strip()
    return record


def cmd_batch(args):
    global _batch_bridges
    if args.file == "-":
        sys.stdin.reconfigure(encoding="utf-8")
    stream = sys.stdin if args.file == "-" else open(args.file, encoding="utf-8-sig")
    parser, failed = build_parser(), 0
    _batch_bridges = {}
    try:
        with stream:
            for number, line in enumerate(stream, 1):
                try:
                    argv = batch_argv(line)
                except CliError as error:
                    code, out, err = error.exit_code, "", str(error)
                    argv = []
                else:
                    if argv is None:
                        continue
                    code, out, err = run_line(parser, argv, args)
                print(json.dumps(batch_record(number, line.strip(), code, out, err), ensure_ascii=False), flush=True)
                if code and not failed:
                    failed = code
                if code and not args.keep_going:
                    break
    finally:
        _batch_bridges = None
    if failed:
        raise CliError("", failed)


# dialog: the modal Qt dialog on top ------------------------------------------------------------------------------


def dialog_action(bridge, args):
    """list: the open dialogs; press: click a button of the top one. Native Qt dialogs only (no web pages)."""
    if args.action == "list":
        status, answer = bridge.call("GET", "/v0/bridge/dialogs", timeout=args.timeout)
        if status != 200:
            raise CliError(f"HTTP {status}: {answer}", EXIT_FAILED)
        return answer["dialogs"]
    if not args.button:
        raise CliError("dialog press <button>: name a button of the open dialog (see: dialog list).", EXIT_USAGE)
    status, answer = bridge.call("POST", "/v0/bridge/dialogs:press", {"button": args.button}, timeout=args.timeout)
    return operation_result(status, answer)


def cmd_dialog(args):
    where = target(args)
    record = {"cmd": "dialog", "action": args.action, "button": args.button}
    print(json.dumps(logged(where, record, lambda: dialog_action(open_bridge(where.session, bool(where.owner)), args)),
                     ensure_ascii=False))


# shared: the always-on session ------------------------------------------------------------------------------------


def probe_bridge(base, token):
    """The number of sheets the bridge lists, within 10 s; OSError when it does not answer."""
    from urllib.request import Request, urlopen
    request = Request(base + "/v0/workbook/worksheets", headers={"Authorization": f"Bearer {token}"})
    with urlopen(request, timeout=10) as response:
        return len(json.loads(response.read())["worksheets"])


def cleanup_owner(owner):
    """Delete every sheet named <owner>-...: dashboards and stories first (they hold worksheets)."""
    tableau_shared = shared_module()
    tableau_shared.check_owner(owner)
    current = tableau_shared.read_current(rules())
    if current is None or not (Path(current["session"]) / "ready.json").is_file():
        raise CliError(tableau_shared.DOWN_HINT)
    session = Path(current["session"])
    where = Target(session, owner, tableau_shared.shared_dir(rules()) / "cli-calls.jsonl")

    def action():
        bridge = Bridge(session, True)
        mine = [(kind, name) for kind, name, _, _ in bridge.sheets() if name.startswith(owner + "-")]
        mine.sort(key=lambda item: SHEET_KINDS.index(item[0]), reverse=True)
        for _, name in mine:
            bridge.run_command("tabdoc", "delete-sheet", {"sheet": name})
        return {"deleted": [name for _, name in mine]}
    return logged(where, {"cmd": "shared", "action": "cleanup"}, action)


def cmd_shared(args):
    tableau_shared = shared_module()
    action, config = args.action, rules()
    if action == "start":
        print(json.dumps(tableau_shared.start(config, args.workbook, args.language, args.hours, args.wait)))
    elif action == "restart":
        print(json.dumps(tableau_shared.restart(config, args.workbook, args.language, args.hours, args.wait)))
    elif action == "stop":
        print(tableau_shared.stop(config))
    elif action == "status":
        healthy, text = tableau_shared.status(config, probe_bridge)
        print(text)
        if not healthy:
            raise CliError("", EXIT_FAILED)
    else:
        print(json.dumps(cleanup_owner(args.owner or os.environ.get("TABLEAU_OWNER") or ""), ensure_ascii=False))


# Entry ---------------------------------------------------------------------------------------------------------


def top_help():
    """The text of `tableau-cli --help`: the grouped commands by task, then the advanced commands."""
    table = command_table()
    lines = [f"{PROGRAM}: look up and run Tableau commands against a running session.", "",
             "COMMON TASKS: use these first. Each takes a JSON body (or @file) and --sheet or --datasource;",
             f"`{PROGRAM} <group> --help` lists a group with examples, `{PROGRAM} <group> <verb> --help` the body."]
    sections = [*rules()["commandSections"], ["Other", ["other"]]]
    for title, groups in sections:
        groups = [group for group in groups if group in table]
        if not groups:
            continue
        lines += ["", f"  {title}"]
        for group in groups:
            for verb, item in table[group].items():
                lines.append(f"    {group + ' ' + verb:<24}{item['summary']}")
    lines += ["", "SINGLE NATIVE COMMANDS (advanced):",
              "    run <namespace:command> <json|@file>   check, then run one native command (a Prefer: hint names the",
              "                                           grouped command when there is one)",
              "", "CATALOGUE AND STATE:",
              "    search <words>                         grouped commands first, then raw commands",
              "    help <namespace:command>               parameters, types, enum values, then notes",
              "    read <what> [sheet]                    read back state (read --help lists every <what>)",
              "    batch <file|->                         one command per line, one process, one JSON line each",
              "    shared start|stop|restart|status|cleanup   the shared session",
              "", "Session: --session <dir> or env TABLEAU_SESSION (private), else the shared session with --owner <batch>.",
              "Exit codes: 0 ok, 1 Tableau failed it, 2 usage or session problem, 3 refused before sending."]
    return "\n".join(lines)


def group_help(group, verbs):
    lines = [f"{PROGRAM} {group} <verb> <json|@file> [--sheet S | --datasource D]", ""]
    for verb, item in verbs.items():
        lines += [f"  {verb:<14}{item['summary']}", f"                {example_line(group, verb, item)}"]
    return "\n".join(lines)


class TopHelp(argparse.Action):
    """-h / --help of the program: the grouped commands by task, not argparse's generated list."""

    def __init__(self, option_strings, dest, **kwargs):
        super().__init__(option_strings, dest, nargs=0, default=argparse.SUPPRESS, help="show this help")

    def __call__(self, parser, namespace, values, option_string=None):
        print(top_help())
        parser.exit()


def build_parser():
    parser = argparse.ArgumentParser(prog=PROGRAM, usage=argparse.SUPPRESS, add_help=False)
    parser.add_argument("-h", "--help", action=TopHelp)
    parser.add_argument("--session", help="private session directory (default: env TABLEAU_SESSION, then the shared session)")
    parser.add_argument("--owner", help="shared session: your batch name, the prefix of your sheets (env TABLEAU_OWNER)")
    commands = parser.add_subparsers(dest="subcommand", metavar="<group> | run | search | help | read | batch | dialog | shared")

    def add(name, **kwargs):
        sub = commands.add_parser(name, **kwargs)
        sub.add_argument("--session", default=argparse.SUPPRESS, help="private session directory")
        sub.add_argument("--owner", default=argparse.SUPPRESS, help="shared session: your batch name")
        return sub

    for group, verbs in command_table().items():
        group_parser = add(group, help=f"{', '.join(verbs)}", description=group_help(group, verbs), usage=argparse.SUPPRESS,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
        group_commands = group_parser.add_subparsers(dest="verb", required=True, metavar="<verb>")
        for verb, item in verbs.items():
            sub = group_commands.add_parser(verb, help=item["summary"], add_help=False)
            sub.add_argument("--session", default=argparse.SUPPRESS, help="private session directory")
            sub.add_argument("--owner", default=argparse.SUPPRESS, help="shared session: your batch name")
            sub.add_argument("json", nargs="?", help="body as a JSON object or @file")
            sub.add_argument("--sheet", help="the sheet the command runs on")
            sub.add_argument("--datasource", help="the datasource (name or caption) a Data pane command runs on")
            sub.add_argument("--as", dest="copy_as", help="shared session, sheet duplicate: the copy's name (<owner>-...)")
            sub.add_argument("--timeout", type=int, default=120)
            sub.add_argument("-h", "--help", dest="show_help", action="store_true", help="body, example and what it runs")
            sub.set_defaults(handler=cmd_operation, group=group)

    sub = add("search", help="grouped commands, then raw commands, by words")
    sub.add_argument("words", nargs="+")
    sub.add_argument("--limit", type=int, default=30)
    sub.set_defaults(handler=cmd_search)
    sub = add("help", help="parameters, types and notes of a raw command")
    sub.add_argument("command", help="namespace:command")
    sub.set_defaults(handler=cmd_help)
    sub = add("run", help="run one raw command after the checks (advanced)")
    sub.add_argument("command", help="namespace:command")
    sub.add_argument("json", help="parameters as a JSON object, or @file")
    sub.add_argument("--timeout", type=int, default=30, help="seconds Tableau may take (default 30)")
    sub.add_argument("--show", help="show this sheet while the command runs; the active sheet is restored after")
    sub.set_defaults(handler=cmd_run)
    reads = {key: spec for key, spec in rules()["reads"].items() if key != "comment"}
    sub = add("read", help="read back state: read <what> [sheet] [options]; --help lists every <what>",
              description="read <what> [sheet] [options]. <what> is one of:\n" + "\n".join(
                  f"  {key:22}{spec['help']}" for key, spec in reads.items()),
              formatter_class=argparse.RawDescriptionHelpFormatter)
    sub.add_argument("what", choices=sorted(reads), metavar="what")
    sub.add_argument("sheet", nargs="?", help="the worksheet, dashboard or story the read is about")
    sub.add_argument("--out", help="image file to write (.png or .svg), or for screenshot a directory; absolute")
    sub.add_argument("--datasource", help="a data source, by name or caption")
    sub.add_argument("--file", help="read traces: a saved .twb or .twbx; read pixel: a captured PNG")
    sub.add_argument("--point", nargs=2, type=int, metavar=("X", "Y"),
                     help="read pixel: zero-based coordinates from the PNG's top-left corner")
    sub.add_argument("--table", help="a logical table id (read tables lists them)")
    sub.add_argument("--id", help="an operation id")
    sub.add_argument("--field", action="append", help="a field name; repeat it for several")
    sub.add_argument("--search", help="text a field or data source name contains")
    sub.add_argument("--formula", help="a calculated field's formula")
    sub.add_argument("--max-rows", type=int, help="most rows of a data read")
    sub.add_argument("--all-columns", action="store_true", help="underlying data: every column of the table")
    sub.add_argument("--ignore-aliases", action="store_true", help="data reads: field values, not their aliases")
    sub.add_argument("--ignore-selection", action="store_true", help="data reads: all marks, not the selected ones")
    sub.add_argument("--timeout", type=int, default=120)
    sub.set_defaults(handler=cmd_read)
    sub = add("batch", help="run one command per line in one process, one JSON line of output each",
              description="batch <file|->: each line is a command as typed after tableau-cli (a JSON object or array "
                          "argument can be written as is, or in quotes), or a JSON array of words. Blank lines and # lines are skipped. The output is one "
                          "JSON line per command: line, command, ok, exit, result, error. The run stops at the first "
                          "error unless --keep-going is given; --session and --owner apply to every line.")
    sub.add_argument("file", help="a file of commands, or - for stdin")
    sub.add_argument("--keep-going", action="store_true", help="run the remaining lines after an error")
    sub.set_defaults(handler=cmd_batch)
    sub = add("dialog", help="dialog list | press <button>: the modal Qt dialog that blocks Tableau",
              description="dialog list: the modal Qt dialog on top (title, text, buttons) and a native file dialog. "
                          "dialog press <button>: click that button of the top dialog (its label, case ignored). "
                          "Answers while a modal dialog blocks every other command. Web dialogs are not listed.")
    sub.add_argument("action", choices=("list", "press"))
    sub.add_argument("button", nargs="?", help="press: the button label")
    sub.add_argument("--timeout", type=int, default=30)
    sub.set_defaults(handler=cmd_dialog)
    sub = add("shared", help="the shared session: start | stop | restart | status | cleanup --owner <batch>")
    sub.add_argument("action", choices=("start", "stop", "restart", "status", "cleanup"))
    sub.add_argument("--workbook", type=Path, help="workbook to copy (required for start; restart reuses the previous source)")
    sub.add_argument("--language", help="start: UI language (default: rules shared.language)")
    sub.add_argument("--hours", type=float, help="start: session lifetime in hours")
    sub.add_argument("--wait", type=int, default=600, help="start: seconds to wait for the session to be ready")
    sub.set_defaults(handler=cmd_shared)
    return parser


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    if args.subcommand is None:
        print(top_help(), file=sys.stderr)
        return EXIT_USAGE
    args.session = getattr(args, "session", None)
    args.owner = getattr(args, "owner", None)
    try:
        args.handler(args)
    except CliError as error:
        if str(error):
            print(str(error), file=sys.stderr)
        return error.exit_code
    return 0


if __name__ == "__main__":
    sys.exit(main())
