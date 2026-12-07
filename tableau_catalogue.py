"""Cheap, lazy access to the command catalogue for the CLI.

tableau_command_descriptions.json is 2.6 MB. The CLI needs the whole of it only to search; help and run need one
command's entry, and nothing needs the whole file parsed. The first call after the catalogue (or the two source
files the unregistered and menu command names come from) changes builds a cache directory
`.cli-cache/<fingerprint>/` next to this file (gitignored):

- index.json: every command's name, input spec text and parameter names, the names of the commands run by registry
  id and of the menu actions, and each entry's byte range in entries.jsonl;
- entries.jsonl: one catalogue entry per line;
- structures.json: the structure table.

A call then reads the index (small) and seeks to one entry. A stale or missing cache is rebuilt; a cache directory
that cannot be written is ignored and everything is served from memory. A running process that finds its cache
directory gone or unreadable resolves the current one again (reload). Another cache directory may belong to a
running process, so only one unused for PRUNE_DAYS days is deleted.
"""

import json
import os
from pathlib import Path
import shutil
import time
import zlib

HERE = Path(__file__).resolve().parent
CATALOGUE_PATH = HERE / "tableau_command_descriptions.json"
DATA_PANE_PATH = HERE / "tableau_data_pane.py"
DESKTOP_UI_PATH = HERE / "tableau_desktop_ui.py"
CACHE_ROOT = HERE / ".cli-cache"
OPERATIONS_PATH = HERE / "tableau_native_ops.py"
SOURCES = (CATALOGUE_PATH, DATA_PANE_PATH, DESKTOP_UI_PATH, OPERATIONS_PATH)

PRUNE_DAYS = 7
_loaded = None


def module_table(path, name):
    """A module-level dict assigned to `name`, read without importing the module (it needs frida)."""
    import ast
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(getattr(target, "id", "") == name for target in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError(f"{name} is not in {path.name}.")


def fingerprint(sources=SOURCES):
    stats = [f"{path.name}:{path.stat().st_mtime_ns}:{path.stat().st_size}" for path in sources]
    return f"{zlib.crc32(chr(124).join(stats).encode()):08x}"


def parameter_names(entry):
    return [item["name"] for item in entry["input"] + entry.get("otherInputs", [])]


def operation_kinds():
    """{op key: the main command of the operation (kind)} of NATIVE_OPERATIONS and FILE_OPERATIONS."""
    import tableau_native_ops
    return {key: op.kind for key, op in {**tableau_native_ops.NATIVE_OPERATIONS,
                                         **tableau_native_ops.FILE_OPERATIONS}.items()}


def build(directory):
    """Write the cache files into `directory`; return the index."""
    document = json.loads(CATALOGUE_PATH.read_text(encoding="utf-8"))
    rows, offset = [], 0
    with (directory / "entries.jsonl").open("wb") as stream:
        for entry in document["commands"]:
            line = json.dumps(entry, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            rows.append([entry["namespace"], entry["name"], offset, len(line), entry["inputSpec"]["text"],
                         parameter_names(entry)])
            stream.write(line + b"\n")
            offset += len(line) + 1
    index = {"commands": rows, "unregistered": sorted(module_table(DATA_PANE_PATH, "UNREGISTERED_COMMANDS")),
             "ui": sorted(module_table(DESKTOP_UI_PATH, "UI_COMMANDS")), "opKinds": operation_kinds()}
    (directory / "structures.json").write_text(json.dumps(document["structures"], ensure_ascii=False), encoding="utf-8")
    (directory / "index.json").write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    return index


def prune(current, now=None, days=PRUNE_DAYS):
    """Delete the cache directories (and leftover tmp- ones) of other fingerprints that nobody touched for `days`
    days; a younger one may be in use by a running process."""
    limit = (time.time() if now is None else now) - days * 86400
    for old in CACHE_ROOT.iterdir():
        if old.name == current.name:
            continue
        try:
            if old.stat().st_mtime < limit:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass


def open_cache():
    """(directory, index) of the current cache, built when missing; directory None when it cannot be written."""
    directory = CACHE_ROOT / fingerprint()
    try:
        return directory, json.loads((directory / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    temporary = CACHE_ROOT / f"tmp-{os.getpid()}"
    try:
        shutil.rmtree(temporary, ignore_errors=True)
        temporary.mkdir(parents=True)
        index = build(temporary)
        try:
            os.replace(temporary, directory)
        except OSError:  # another process published the same cache first
            shutil.rmtree(temporary, ignore_errors=True)
        prune(directory)
        return directory, index
    except OSError:
        shutil.rmtree(temporary, ignore_errors=True)
        return None, None


def loaded():
    global _loaded
    if _loaded is None:
        if not CATALOGUE_PATH.is_file():
            from tableau_errors import CliError, EXIT_USAGE
            raise CliError(f"Missing {CATALOGUE_PATH.name}. Generate it using the setup steps in README.md.", EXIT_USAGE)
        directory, index = open_cache()
        if index is None:
            document = json.loads(CATALOGUE_PATH.read_text(encoding="utf-8"))
            index = {"commands": [[e["namespace"], e["name"], None, None, e["inputSpec"]["text"], parameter_names(e)]
                                  for e in document["commands"]],
                     "unregistered": sorted(module_table(DATA_PANE_PATH, "UNREGISTERED_COMMANDS")),
                     "ui": sorted(module_table(DESKTOP_UI_PATH, "UI_COMMANDS")), "opKinds": operation_kinds()}
            _loaded = (None, index, {(e["namespace"], e["name"]): e for e in document["commands"]},
                       document["structures"])
        else:
            _loaded = (directory, index, None, None)
    return _loaded


def reload():
    """Forget the resolved cache so the next call resolves (and if need be rebuilds) the current one."""
    global _loaded
    _loaded = None


def rows():
    """[(namespace, command, input spec text, parameter names)] of every described command."""
    return [(ns, name, spec, params) for ns, name, _, _, spec, params in loaded()[1]["commands"]]


def names(namespace):
    return [name for ns, name, *_ in rows() if ns == namespace]


def entry(namespace, command):
    """The catalogue entry of a command, or None."""
    directory, index, memory, _ = loaded()
    if memory is not None:
        return memory.get((namespace, command))
    for ns, name, offset, length, *_ in index["commands"]:
        if ns == namespace and name == command:
            try:
                with (directory / "entries.jsonl").open("rb") as stream:
                    stream.seek(offset)
                    return json.loads(stream.read(length))
            except OSError:  # the cache directory was replaced under this process
                reload()
                return entry(namespace, command)
    return None


def structures():
    directory, _, memory, table = loaded()
    if memory is not None:
        return table
    try:
        return json.loads((directory / "structures.json").read_text(encoding="utf-8"))
    except OSError:
        reload()
        return structures()


def unregistered_commands():
    """Names of the commands run by registry id (tableau_data_pane.UNREGISTERED_COMMANDS)."""
    return set(loaded()[1]["unregistered"])


def operation_kinds_cached():
    if not CATALOGUE_PATH.is_file():
        return operation_kinds()
    return dict(loaded()[1]["opKinds"])


def ui_commands():
    """Names of the menu actions run by triggering them (tableau_desktop_ui.UI_COMMANDS), all tabui."""
    return set(loaded()[1]["ui"])


def value_problem(parameter, value):
    """What is wrong with a value for a described parameter, or None (structures are checked by Tableau)."""
    category = parameter["category"]
    if category == 3 and not isinstance(value, bool):
        return "a bool"
    if category == 2 and (isinstance(value, bool) or not isinstance(value, (int, float))
                          or parameter.get("type", "").startswith("unsigned") and value < 0):
        return "a " + ("non-negative " if parameter.get("type", "").startswith("unsigned") else "") + "number"
    if category == 1:
        if not isinstance(value, str):
            return "a string"
        if parameter.get("values") and value not in parameter["values"]:
            return f"one of {parameter['values']}"
    if category in (4, 7) and not isinstance(value, list):
        return "a list"
    if category in (5, 6, 8, 9) and not isinstance(value, dict):
        return "an object"
    return None


def command_problem(command, parameters, namespace="tabdoc"):
    """What is wrong with the parameters of a described command, or None; None too for a command without a
    description (the registry's undescribed commands are checked by their routes)."""
    described = entry(namespace, command)
    if described is None:
        return None
    declared = {item["name"]: item for item in described["input"] + described.get("otherInputs", [])}
    spec = described["inputSpec"]
    unknown = sorted(set(parameters) - set(declared))
    if unknown:
        return f"{namespace}:{command} has no parameter {unknown[0]}; it takes {sorted(declared)}."
    missing = [name for name in spec["required"] if name not in parameters]
    if missing:
        return f"{namespace}:{command} needs {missing[0]}."
    for group in spec["oneOf"]:
        if sum(name in parameters for name in group) != 1:
            return f"{namespace}:{command} needs exactly one of {group}."
    for group in spec["atMostOneOf"]:
        if sum(name in parameters for name in group) > 1:
            return f"{namespace}:{command} takes at most one of {group}."
    for name, value in parameters.items():
        expected = value_problem(declared[name], value)
        if expected:
            return f"{namespace}:{command} {name} must be {expected}."
    return None
