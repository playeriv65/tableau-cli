"""Formatters and local reads of `tableau_cli.py read`.

The reads table in tableau_cli_rules.json names a formatter (key `format`) or a local read (key `local`) from here.
A formatter takes (value, args, spec): the bridge's answer, the parsed CLI arguments and the table entry, and returns
the text to print. A local read takes (bridge, args) and returns the text; it needs no Tableau route of its own.
"""

import json
import os
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from tableau_errors import EXIT_FAILED, CliError

# Newest built-in sample folders are named after the release, for example "2026.3".
VERSION_FOLDER = re.compile(r"^(\d{4})\.(\d+)$")
SAVED_DATASOURCE_DEPTH = 4
FIELD_REFERENCE = re.compile(r"\[[^\]]+\]\.\[[^\]]+\]")
# Where a worksheet's pills live in its XML: (shelf name, element path under <table>), then the encodings.
SHELF_PATHS = (("rows", "rows"), ("columns", "cols"))
ET.register_namespace("user", "http://www.tableausoftware.com/xml/user")  # print ui-* attributes as user:ui-*


def cells(*items):
    return "\t".join("" if item is None else str(item) for item in items)


# Fields ---------------------------------------------------------------------------------------------------------


def schema_fields(container):
    """The column dicts inside a schema viewer container (containers such as folders and hierarchies nest)."""
    if isinstance(container, list):
        return [field for item in container for field in schema_fields(item)]
    if not isinstance(container, dict):
        return []
    found = [container] if container.get("fn") and container.get("type") == "column" else []
    return found + [field for key, item in container.items() if isinstance(item, (list, dict))
                    for field in schema_fields(item)]


def datasource_fields(source):
    """Every field of one schema viewer data source: dimensions, measures, sets and parameters, each once."""
    seen, fields = set(), []
    for key in ("topLevelFields", "setsFieldList", "parametersFieldList"):
        for field in schema_fields(source.get(key)):
            if field["fn"] not in seen:
                seen.add(field["fn"])
                fields.append(field)
    return fields


def field_matches(field, text, exact):
    names = [field.get("name", ""), field.get("fieldCaption", "")]
    if exact:
        return text.lower() in (name.lower() for name in names) or text.lower() == field["fn"].lower()
    return any(text.lower() in name.lower() for name in names)


def field_line(source, field):
    notes = []
    if not field.get("shouldDisplay", True):
        notes.append("hidden")
    if field.get("formula"):
        notes.append("calc: " + field["formula"].replace("\n", " "))
    return cells(source.get("datasourceCaption") or source["datasource"], field["fieldCaption"], field.get("fieldRole"),
                 field.get("fieldType"), field.get("dataType"), field["fn"], "; ".join(notes))


def fields_text(value, args, spec):
    """One line per field: datasource, caption, role, type, data type, column ref (fn), notes.

    --datasource limits it to one data source (name or caption); --search keeps fields whose name or caption contains
    the text. With spec.exact the text must be the whole name, caption or column ref, and exactly one field must match.
    """
    sources = value["schemaViewer"]["schemaViewerDataSources"].values()
    if args.datasource:
        sources = [source for source in sources if args.datasource in (source["datasource"], source["datasourceCaption"])]
        if not sources:
            raise CliError(f"No datasource named or captioned {args.datasource!r}.", EXIT_FAILED)
    wanted = args.search or ""
    if spec.get("exact") and not wanted:
        raise CliError("read field needs --search <field name>.")
    found = [(source, field) for source in sources for field in datasource_fields(source)
             if not wanted or field_matches(field, wanted, spec.get("exact"))]
    if spec.get("exact"):
        if not found:
            raise CliError(f"No field named {wanted!r}; read fields --search lists the candidates.", EXIT_FAILED)
        if len(found) > 1:
            lines = "\n".join(field_line(source, field) for source, field in found)
            return f"ambiguous: {len(found)} fields match {wanted!r}; pass --datasource\n{lines}"
    return "\n".join(field_line(source, field) for source, field in found)


def uses_text(value, args, spec):
    """Where a field is placed: one line per sheet, shelf and column reference that contains --search.

    Reads the workbook document: Rows and Columns text, the Marks card encodings and the filters of each worksheet.
    """
    wanted = (args.search or "").lower()
    if not wanted:
        raise CliError("read field-uses needs --search <field name>.")
    lines = []
    for sheet in ET.fromstring(value).findall("worksheets/worksheet"):
        name = sheet.get("name")
        table = sheet.find("table")
        if table is None:
            continue
        for shelf, tag in SHELF_PATHS:
            for reference in FIELD_REFERENCE.findall(table.findtext(tag) or ""):
                if wanted in reference.lower():
                    lines.append(cells(name, shelf, reference))
        for pane in table.findall("panes/pane"):
            for encoding in pane.findall("encodings/*"):
                if wanted in (encoding.get("column") or "").lower():
                    lines.append(cells(name, f"marks {encoding.tag} (pane {pane.get('id', 0)})", encoding.get("column")))
        for filter_ in table.findall("view/filter"):
            if wanted in (filter_.get("column") or "").lower():
                lines.append(cells(name, "filters", filter_.get("column")))
    return "\n".join(lines)


# Dashboards, stories, XML ---------------------------------------------------------------------------------------


def zones_text(value, args, spec):
    """The dashboard's zone tree, one indented line per zone: id, type, name, x y w h in dashboard pixels."""
    items = value["dashboardZoneHierarchy"]["zoneCommonListItems"]
    ids = {item["zoneId"] for item in items}
    children = {}
    for item in items:
        children.setdefault(item.get("parentZoneId") if item.get("parentZoneId") in ids else None, []).append(item)
    lines = []

    def walk(parent, depth):
        for item in children.get(parent, []):
            lines.append("  " * depth + cells(item["zoneId"], item["zoneType"], item.get("name", ""),
                                               f"x={item['x']} y={item['y']} w={item['w']} h={item['h']}"))
            walk(item["zoneId"], depth + 1)

    walk(None, 0)
    return "\n".join(lines)


def story_points_text(value, args, spec):
    """The story's points in order: id, caption, empty or not; * marks the point shown."""
    lines = []
    for pair in value["storyboardPm"]["storyPairs"]:
        nav = pair["flipboardNav"]
        for index, item in enumerate(nav["storypointNavItems"]):
            lines.append(cells("*" if index == nav["currentStorypointIndex"] else " ", item["storyPointId"],
                               item["storyPointCaption"], "empty" if item["storyPointIsEmpty"] else "filled"))
    return "\n".join(lines)


def xpath_text(value, args, spec):
    """The elements of the XML document that match spec.xpath, each printed as XML (the sheet's filters, the actions)."""
    return "\n".join(ET.tostring(element, encoding="unicode").strip()
                     for element in ET.fromstring(value).findall(spec["xpath"]))


# Data -----------------------------------------------------------------------------------------------------------


def table_text(value, args, spec):
    """A data answer as tab-separated text: column names, then the rows; other answers stay JSON."""
    if isinstance(value, dict) and "columns" in value and "rows" in value:
        names = [column["name"] for column in value["columns"]]
        return "\n".join([cells(*names)] + [cells(*row) for row in value["rows"]])
    return json.dumps(value, ensure_ascii=False)


def show_me_text(value, args, spec):
    """Show Me types for the sheet: type, applicable, viz has the required fields, data source has them."""
    return "\n".join(cells(option["showMeType"], option["isApplicable"], option["vizHasRequiredFields"],
                           option["dataSourceHasRequiredFields"]) for option in value["options"])


FORMATS = {
    "fields": fields_text,
    "uses": uses_text,
    "zones": zones_text,
    "story-points": story_points_text,
    "xpath": xpath_text,
    "table": table_text,
    "show-me": show_me_text,
}


# Local reads ----------------------------------------------------------------------------------------------------


def instances(bridge, args):
    """The Tableau instances of the session's discovery directory: pid, bridge URL, instance id, workbook.

    The directory holds one file per Tableau process the session launched; the token in it is never printed.
    """
    ready = json.loads((bridge.session / "ready.json").read_text(encoding="utf-8"))
    lines = []
    for path in sorted(Path(ready["discovery"]).glob("*.json")):
        entry = json.loads(path.read_text(encoding="utf-8-sig"))
        lines.append(cells(entry["pid"], entry["baseUrl"], entry["instanceId"], ready.get("workbook")))
    return "\n".join(lines)


def saved_datasource_files(root):
    """[(name, path, file type, built-in sample, (year, release), locale folder)] below root, to SAVED_DATASOURCE_DEPTH."""
    found = []
    for folder, directories, files in os.walk(root):
        parts = Path(folder).relative_to(root).parts
        if len(parts) >= SAVED_DATASOURCE_DEPTH:
            directories.clear()
        for file in files:
            suffix = Path(file).suffix.lower()
            if suffix in (".tds", ".tdsx"):
                match = VERSION_FOLDER.match(parts[0]) if parts else None
                found.append((Path(file).stem, str(Path(folder) / file), suffix[1:], match is not None,
                              (int(match[1]), int(match[2])) if match else None, parts[1] if len(parts) > 1 else None))
    return found


def saved_datasources(bridge, args):
    """Tableau's Saved Data Sources in the repository (the user's, then the newest built-in samples).

    The repository is /v0/app repositoryLocation; its Datasources folder is localized, so when it is missing the first
    folder that holds data sources is used. --search keeps names that contain the text.
    """
    status, app = bridge.call("GET", "/v0/app")
    if status != 200:
        raise CliError(f"HTTP {status}: {app}", EXIT_FAILED)
    repository = Path(app.get("repositoryLocation") or os.environ.get("TABLEAU_REPOSITORY_DIR") or "")
    roots = [repository / "Datasources"] if (repository / "Datasources").is_dir() else (
        sorted(path for path in repository.iterdir() if path.is_dir()) if repository.is_dir() else [])
    found = next((files for files in map(saved_datasource_files, roots) if files), [])
    user = sorted((item for item in found if not item[3]), key=lambda item: item[0].lower())
    samples = [item for item in found if item[3]]
    if samples:
        newest = max(item[4] for item in samples)
        samples = [item for item in samples if item[4] == newest]
        locale = (app.get("locale") or "").replace("-", "_").lower()
        in_locale = [item for item in samples if locale and (item[5] or "").lower().startswith(locale)]
        samples = in_locale or list({item[0]: item for item in samples}.values())
    wanted = (args.search or "").lower()
    return "\n".join(cells(name, kind, "sample" if sample else "user", path)
                     for name, path, kind, sample, _, _ in user + sorted(samples, key=lambda item: item[0].lower())
                     if wanted in name.lower())


def palettes(bridge, args):
    """The categorical color palettes Tableau offers a discrete field on Color (Edit Colors > Select Palette): one line
    per palette, its id (what `mark palette` takes; empty is Automatic), name and number of colors. The field is
    read through the dialog's component, which is released again."""
    if not args.field or len(args.field) != 1:
        raise CliError("read palettes <worksheet> --field '[ds].[instance]': one discrete field that is on Color.")
    encoding = bridge.run_command("tabdoc", "get-categorical-color-encoding",
                                  {"worksheet": args.sheet, "field-vector": args.field}, show=args.sheet)
    model = encoding.get("categoricalColorEncoding") or {}
    if model.get("componentId") is None:
        raise CliError(f"{args.field[0]} has no categorical color encoding on {args.sheet}; put it on Color first.")
    bridge.run_command("tabdoc", "release-component", {"component-id": model["componentId"]})
    return "\n".join(cells(item["colorPaletteId"] or "(automatic)", item["colorPaletteName"], len(item["colors"]))
                     for item in model["colorPalettes"])


def traces(bridge, args):
    """Every file path the open workbook (or the saved file --file) names, with the reasons it carries a trace of a tool.

    The open workbook is read from the bridge as Tableau holds it now; an extract's path in the saved file is read
    with --file after a save-as. Exit 1 when a path is flagged, so a script can gate on it."""
    import tableau_data_files
    if args.file:
        items = tableau_data_files.file_traces(args.file)
    else:
        status, document = bridge.call("GET", "/v0/workbook/document")
        if status != 200:
            raise CliError(f"HTTP {status}: {document if isinstance(document, dict) else document[:300]}", EXIT_FAILED)
        items = tableau_data_files.traces(ET.fromstring(document))
    text = tableau_data_files.traces_text(items)
    if any(item["flags"] for item in items):
        raise CliError(text, EXIT_FAILED)
    return text


def pixel(bridge, args):
    """Read a PNG pixel using Windows' native image decoder."""
    import ctypes as ct

    if os.name != "nt":
        raise CliError("read pixel uses Windows GDI+.")
    path = Path(args.file).resolve()
    try:
        with path.open("rb") as stream:
            if stream.read(8) != b"\x89PNG\r\n\x1a\n":
                raise CliError(f"Expected a PNG: {path}.")
    except OSError as error:
        raise CliError(f"Cannot open {path}: {error}", EXIT_FAILED) from error

    class StartupInput(ct.Structure):
        _fields_ = [("version", ct.c_uint32), ("debug_callback", ct.c_void_p),
                    ("suppress_background_thread", ct.c_int), ("suppress_external_codecs", ct.c_int)]

    gdi = ct.WinDLL("gdiplus.dll")
    gdi.GdiplusStartup.argtypes = [ct.POINTER(ct.c_size_t), ct.POINTER(StartupInput), ct.c_void_p]
    gdi.GdiplusShutdown.argtypes = [ct.c_size_t]
    gdi.GdiplusShutdown.restype = None
    gdi.GdipCreateBitmapFromFile.argtypes = [ct.c_wchar_p, ct.POINTER(ct.c_void_p)]
    gdi.GdipDisposeImage.argtypes = [ct.c_void_p]
    gdi.GdipGetImageWidth.argtypes = gdi.GdipGetImageHeight.argtypes = [ct.c_void_p, ct.POINTER(ct.c_uint)]
    gdi.GdipBitmapGetPixel.argtypes = [ct.c_void_p, ct.c_int, ct.c_int, ct.POINTER(ct.c_uint32)]

    def check(status):
        if status:
            raise CliError(f"Windows could not read {path} (GDI+ status {status}).", EXIT_FAILED)

    token, image = ct.c_size_t(), ct.c_void_p()
    check(gdi.GdiplusStartup(ct.byref(token), ct.byref(StartupInput(version=1)), None))
    try:
        check(gdi.GdipCreateBitmapFromFile(str(path), ct.byref(image)))
        width, height, argb = ct.c_uint(), ct.c_uint(), ct.c_uint32()
        check(gdi.GdipGetImageWidth(image, ct.byref(width)))
        check(gdi.GdipGetImageHeight(image, ct.byref(height)))
        x, y = args.point
        if not (0 <= x < width.value and 0 <= y < height.value):
            raise CliError(f"Pixel ({x}, {y}) is outside the {width.value} × {height.value} image.")
        check(gdi.GdipBitmapGetPixel(image, x, y, ct.byref(argb)))
        return json.dumps({"x": x, "y": y, "color": f"#{argb.value & 0xffffff:06X}"})
    finally:
        if image:
            gdi.GdipDisposeImage(image)
        gdi.GdiplusShutdown(token)


LOCAL = {"instances": instances, "saved-datasources": saved_datasources, "palettes": palettes, "traces": traces,
         "pixel": pixel}
