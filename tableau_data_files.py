"""Resolve local data files and inspect connection paths in saved workbooks.

The default data directory is Downloads. Set TABLEAU_DATA_DIR to choose a different directory.
"""

import json
import os
from pathlib import Path
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET

RULES_PATH = Path(__file__).with_name("tableau_cli_rules.json")
_rules = None


def data_rules():
    """Configured data directory, supported file types, and connection path markers."""
    global _rules
    if _rules is None:
        _rules = json.loads(RULES_PATH.read_text(encoding="utf-8"))["dataFiles"]
    folder = Path(os.environ.get("TABLEAU_DATA_DIR") or Path.home() / "Downloads").expanduser().absolute()
    return {**_rules, "folder": folder.as_posix()}


def slashes(text):
    return str(text).replace("\\", "/")


def same_text(left, right):
    return slashes(left).rstrip("/").lower() == slashes(right).rstrip("/").lower()


def is_absolute(text):
    return bool(re.match(r"^([A-Za-z]:)?/", slashes(text)))


def path_flags(path, rules=None):
    """Why a connection, extract or package member path carries a trace of a script or tool (a list of reasons;
    empty is clean): it contains one of the rules' markers (a run folder, the Tableau temp folder, "replica"...).
    Ordinary folder names and file names are not traces."""
    rules = rules or data_rules()
    text = slashes(path)
    return [f"contains {marker}" for marker in rules["markers"] if marker.lower() in text.lower()]


def connection_paths(root):
    """[(datasource, kind, path)] of every file a workbook XML element names: kind connection or extract.

    A text file connection keeps its folder in `directory` and its name in `filename`; Excel keeps both in
    `filename`; an extract's .hyper is the `dbname` of the connection inside <extract>.
    """
    found = []
    for source in root.iter("datasource"):
        label = source.get("caption") or source.get("name") or ""
        extract = list(source.iter("extract"))
        inside = {id(item) for part in extract for item in part.iter("connection")}
        for connection in source.iter("connection"):
            kind = "extract" if id(connection) in inside else "connection"
            name = connection.get("filename") or connection.get("dbname")
            if not name or connection.get("class") == "federated":
                continue
            folder = connection.get("directory")
            found.append((label, kind, f"{slashes(folder).rstrip('/')}/{name}" if folder else slashes(name)))
    return found


def traces(root, rules=None):
    """[{datasource, kind, path, flags}] for every file a workbook XML names; flags lists what carries a trace of a tool."""
    return [{"datasource": label, "kind": kind, "path": path, "flags": path_flags(path, rules)}
            for label, kind, path in connection_paths(root)]


def member_traces(names, rules=None):
    """Flags of the member names of a packaged workbook (a zip) that carry a trace of a tool."""
    found = []
    for name in names:
        flags = path_flags(name, rules)
        if flags:
            found.append({"datasource": "", "kind": "member", "path": name, "flags": flags})
    return found


def file_traces(path, rules=None):
    """traces() of a saved .twb or .twbx file, plus the member names of a .twbx."""
    path = Path(path)
    if path.suffix.lower() == ".twbx":
        with zipfile.ZipFile(path) as package:
            names = package.namelist()
            twb = next(name for name in names if name.lower().endswith(".twb") and "/" not in name)
            root = ET.fromstring(package.read(twb))
        return traces(root, rules) + member_traces(names, rules)
    return traces(ET.parse(path).getroot(), rules)


def traces_text(items):
    """One line per path: datasource, kind, path, flags (or ok), then a verdict line."""
    lines = ["\t".join((item["datasource"], item["kind"], item["path"], "; ".join(item["flags"]) or "ok"))
             for item in items]
    bad = sum(1 for item in items if item["flags"])
    lines.append("clean" if not bad else f"{bad} of {len(items)} paths carry a trace of a tool; connect from the "
                 "configured data directory (datasource connect) or fix with datasource repoint")
    return "\n".join(lines)


def neutral_file(file, rules=None):
    """(path, problem): the data file `file` (a name, or a path inside the configured data directory) as the path to connect.

    The file must have a supported extension and exist directly in the configured data directory."""
    rules = rules or data_rules()
    folder = slashes(rules["folder"]).rstrip("/")
    text = slashes(file)
    if is_absolute(text):
        if not same_text(posixpath.dirname(text), folder):
            return None, f"{file!r} is not directly in {folder}; use that directory or set TABLEAU_DATA_DIR."
        name = posixpath.basename(text)
    elif "/" in text:
        return None, f"{file!r}: give the file name, or its full path in {folder}."
    else:
        name = text
    suffix = Path(name).suffix.lower()
    if suffix not in rules["classes"]:
        return None, f"{name!r}: data files are {sorted(rules['classes'])}."
    path = f"{folder}/{name}"
    if not Path(path).is_file():
        return None, f"{path} does not exist; put the file in the data directory or set TABLEAU_DATA_DIR."
    return path, None
