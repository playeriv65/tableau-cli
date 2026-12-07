"""Native operations of the bridge, declared as data.

An operation is one bridge route that runs Tableau's own commands (what its menus, drags and dialogs run). Adding
one is a table entry in NATIVE_OPERATIONS: the route and its description, the body's arguments, and a generator
of the commands to run for a body. The bridge's native_operation handler does the rest, the same for every entry:

- the body is checked against the declared arguments;
- the sheet is resolved by id (worksheet, any sheet, or none for the workbook), shown first when the entry asks;
- every command is checked against tableau_command_descriptions.json (parameter names, required and one-of
  groups, simple value types and enum values) before Tableau runs it, so a wrong parameter fails here and not
  as a hung or silent command;
- commands run under the UI guard, in order; a dialog Tableau shows fails the operation.

A step a generator yields is (command, parameters).
"""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import html
import json
import math
import os
from pathlib import Path
import re
from urllib.parse import quote
from xml.sax.saxutils import escape as xml_escape

from tableau_catalogue import CATALOGUE_PATH, command_problem, value_problem  # noqa: F401  (re-exported)
from tableau_data_files import neutral_file

# Rows, Columns and the Marks card, and Marks card encodings, by Tableau's ShelfType and EncodingType names
# (the Path button is the sort encoding, Angle the wedge size encoding).
SHELF_TYPES = {"rows": "rows-shelf", "columns": "columns-shelf", "encoding": "encoding-shelf"}
ENCODING_TYPES = {
    "color": "color-encoding", "size": "size-encoding", "text": "text-encoding", "detail": "level-of-detail-encoding",
    "tooltip": "tooltip-encoding", "shape": "shape-encoding", "path": "sort-encoding", "angle": "wedge-size-encoding",
    "geometry": "geometry-encoding",
}
# PrimitiveType names of the Marks card's mark type list (an unknown name is the enum's default, Automatic).
MARK_TYPES = ("automatic", "bar", "line", "area", "square", "circle", "shape", "text", "pie", "gantt", "polygon",
              "multipolygon", "heatmap")
NO_SHELF = {"shelfType": "none-shelf", "shelfPosIndex": 0,
            "encodingTypePresModel": {"encodingType": "invalid-encoding"}, "isOverride": False}

FIELD = re.compile(r"\[((?:[^\]]|\]\])+)\]\.\[((?:[^\]]|\]\])+)\]")
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?")


def parse_field(value):
    """Split [datasource].[field] into its unescaped parts, or return None."""
    match = FIELD.fullmatch(value) if isinstance(value, str) else None
    return (match[1].replace("]]", "]"), match[2].replace("]]", "]")) if match else None


def escape_bracket(value):
    return value.replace("]", "]]")


def is_text(value, empty=True):
    return isinstance(value, str) and (empty or value.strip() != "")


def parse_bracketed(value):
    """'[Name]' -> Name (with ]] unescaped), else None."""
    match = re.fullmatch(r"\[((?:[^\]]|\]\])+)\]", value if isinstance(value, str) else "")
    return match.group(1).replace("]]", "]") if match else None


# Body arguments ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Arg:
    """One key of a route body. kind: text (nonblank string), string, int (at least minimum), number, bool, enum (one of
    values), texts (nonempty list of nonblank strings), field ('[datasource].[instance]'), bracket ('[Name]'),
    object (a JSON object, its keys checked by the operation's check), list (a JSON list, likewise). null allowed
    when nullable; the key may be left out unless required."""
    kind: str
    required: bool = False
    values: tuple = ()
    minimum: int = 0
    nullable: bool = False
    hint: str = ""

    def problem(self, key, value):
        if value is None:
            return None if self.nullable else f"{key} must not be null."
        kind = self.kind
        if kind == "text" and not (isinstance(value, str) and value.strip()):
            return f"{key} must be nonblank text."
        if kind == "string" and not isinstance(value, str):
            return f"{key} must be a string."
        if kind == "int" and (type(value) is not int or value < self.minimum):
            return f"{key} must be a whole number of at least {self.minimum}."
        if kind == "number" and (isinstance(value, bool) or not isinstance(value, (int, float))):
            return f"{key} must be a number."
        if kind == "bool" and not isinstance(value, bool):
            return f"{key} must be true or false."
        if kind == "enum" and value not in self.values:
            return f"{key} must be one of {list(self.values)}."
        if kind == "texts" and not (isinstance(value, list) and value
                                    and all(isinstance(item, str) and item.strip() for item in value)):
            return f"{key} must list nonblank strings."
        if kind == "field" and parse_field(value) is None:
            return f"{key} must be '[datasource].[instance]'."
        if kind == "bracket" and parse_bracketed(value) is None:
            return f"{key} must be '[Name]'."
        if kind == "object" and not isinstance(value, dict):
            return f"{key} must be an object."
        if kind == "list" and not isinstance(value, list):
            return f"{key} must be a list."
        return None


def body_problem(args, body):
    """What is wrong with a body against its declared args, or None."""
    unknown = sorted(set(body) - set(args))
    if unknown:
        return f"Unknown keys {unknown}; the body takes {sorted(args)}."
    for key, arg in args.items():
        if key not in body:
            if arg.required:
                return f"{key} is required."
            continue
        problem_text = arg.problem(key, body[key])
        if problem_text:
            return problem_text
    return None


# Tableau's command catalogue --------------------------------------------------------------------------------

_catalogue = None


def command_catalogue():
    """{(namespace, command): description} from tableau_command_descriptions.json, read once."""
    global _catalogue
    if _catalogue is None:
        entries = json.loads(CATALOGUE_PATH.read_text(encoding="utf-8"))["commands"]
        _catalogue = {(entry["namespace"], entry["name"]): entry for entry in entries}
    return _catalogue


# Operations -------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Op:
    """One native operation. scope: worksheet (the route id names a worksheet), sheet (any sheet), datasource (the
    route id is a datasource's name) or workbook (no id). kind: the operation's kind. args: the body's Args;
    check(body) adds the rules across keys (or checks a body args cannot describe; args None skips the key
    check). commands(session, name, body): generator of steps for the sheet `name`. result(session, name, body,
    outputs): the operation's result from the commands' outputs. settle: wait until Tableau has rendered the sheet
    before the steps run (a manual sort reads the members from the render). shown(body): run with the worksheet shown (and
    the active sheet restored after). undo_signature(session, name, body): capture read-only state to verify native
    undo after a failed operation. handler: the name of a bridge method that runs the operation itself (a
    flow that needs more than a list of commands: a dialog's controller, a model read between steps); the route
    then skips native_operation and commands stays None."""
    path: str
    operation_id: str
    kind: str
    description: str
    response: str
    scope: str
    args: dict
    commands: object = None
    check: object = None
    result: object = None
    shown: object = None
    handler: str = None
    settle: bool = False  # wait for the shown sheet's render first (the steps read its domain)
    undo_signature: object = None  # when provided, undo a failed operation and verify this read-back

    def problem(self, body):
        if body is None:
            return "Expected a JSON object."
        return (body_problem(self.args, body) if self.args is not None else None) or (
            self.check(body) if self.check else None)

    def spec(self):
        operation = {"operationId": self.operation_id, "description": self.description,
                     "responses": {"200": {"description": self.response}}}
        if self.scope != "workbook":
            operation["parameters"] = [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}]
        return {"post": operation}


def shelf_position(shelf, index, encoding=None, pane=None):
    """A ShelfDropPosition: a slot of a shelf; on the Marks card, a slot of an encoding's button on a pane's card."""
    position = {"shelfType": shelf, "shelfPosIndex": index,
                "encodingTypePresModel": {"encodingType": ENCODING_TYPES[encoding] if encoding else "invalid-encoding"},
                "isOverride": encoding is not None}
    if encoding is not None:
        position["paneSpec"] = pane
    return position


def drag_parameters(name, field, encoding, source, target, right=False):
    """drop-on-shelf parameters of a drag of one field from the Data pane (source NO_SHELF) onto target."""
    return {
        "visual-id-pres-model": {"worksheet": name}, "drag-source": "drag-drop-schema", "drop-target": "drag-drop-shelf",
        "field-encodings": [{"fn": field, "encodingTypePresModel": {
            "encodingType": ENCODING_TYPES[encoding] if encoding else "invalid-encoding"}}],
        "shelf-drag-source-position": source, "shelf-drop-target-position": target, "drag-description": "",
        "is-dead-drop": False, "shelf-drop-context": "none", "is-copy": False, "is-right-drag": right,
    }


def instance_column(instance):
    """The column of a field instance: sum:Sales:qk -> Sales; a name without a derivation is the column itself."""
    parts = instance.split(":")
    return ":".join(parts[1:-1]) if len(parts) >= 3 else instance


def pill_args(*extra):
    """The body keys of a pill on Rows, Columns or a Marks card encoding."""
    return {"shelf": Arg("enum", True, tuple(SHELF_TYPES)), "encoding": Arg("enum", False, tuple(ENCODING_TYPES)),
            "pane": Arg("int"), **dict(extra)}


def pill_check(body, pane_required=True):
    if (body["shelf"] == "encoding") != ("encoding" in body):
        return f"encoding is one of {sorted(ENCODING_TYPES)} for shelf encoding, and only for it."
    if "pane" in body and body["shelf"] != "encoding":
        return "pane is a pane id (0 = All) of shelf encoding."
    if pane_required and body["shelf"] == "encoding" and "pane" not in body:
        return "pane is required for shelf encoding (0 = All)."
    return None


def pill_index(items, field, encoding):
    """The index among a shelf's items of the pill `field` (on the encoding's button), or None."""
    return next((index for index, item in enumerate(items) if item["fn"] == field and (
        not encoding or item["encodingTypePresModel"]["encodingType"] == ENCODING_TYPES[encoding])), None)


HTML_TAG = re.compile(r"<\s*/?[A-Za-z][^<>]*>")


def rich_html(content):
    """The rich text editor's HTML for `content`: HTML passes as is; plain text becomes one <p> per line with
    &, < and > escaped (the editor saves an empty text for a body without elements)."""
    if HTML_TAG.search(content):
        return content
    return "".join(f"<p>{html.escape(line, quote=False)}</p>" for line in content.split("\n"))


def plain_words(content):
    """The visible words of rich text HTML (or plain text), whitespace collapsed."""
    return " ".join(html.unescape(HTML_TAG.sub(" ", content)).split())


def node_words(nodes):
    """The words of the text under the XML `nodes`, whitespace collapsed."""
    def texts(node):
        return node.data if node.nodeType == node.TEXT_NODE else "".join(texts(child) for child in node.childNodes)
    return " ".join("".join(texts(node) for node in nodes).split())


def check_saved_text(nodes, content, what):
    """Fail when the text Tableau saved in `nodes` does not hold the visible words of the requested `content`."""
    wanted = plain_words(content)
    if wanted and wanted not in node_words(nodes):
        raise ValueError(f"Tableau saved {what} {node_words(nodes)!r}, not the requested {wanted!r}.")


# Edit Title and Edit Caption: the rich text editor's command, its reset and Show.
def rich_text_op(card, path, operation_id, noun):
    rich, reset, show = (f"set-worksheet-{card}-rich-text", f"reset-{card}", f"show-{card}")

    def commands(session, name, body):
        if "content" in body:
            yield ((reset, {"worksheet": name}) if body["content"] is None else
                   (rich, {"worksheet": name, "rich-text-content": rich_html(body["content"])}))
        if "show" in body:
            yield show, {"worksheet": name, "show-" + card: body["show"]}

    def result(session, name, body, outputs):
        if body.get("content"):
            check_saved_text(worksheet_node(session, name).getElementsByTagName(card), body["content"], card)
        return {"worksheet": name}

    return Op(
        path, operation_id, f"tabdoc:{rich}",
        f"Worksheet > Edit {noun.title()}: body {{content, show}}: content is the rich text editor's HTML "
        f"(<p style='text-align:...'><span style='font-family; font-size: Npt; color; font-weight: bold; "
        f"font-style: italic; text-decoration: underline'>text</span></p>; tabdoc {rich}), null resets it "
        f"({reset}); show runs Worksheet > Show {noun.title()} ({show}). Either key may be omitted.",
        f"Operation; read the {noun} back from the worksheet.", "worksheet",
        {"content": Arg("text", nullable=True), "show": Arg("bool")}, commands,
        check=lambda body: None if body else "Expected {content: rich text HTML | null, show: boolean}, at least one.",
        result=result)


# Edit Title text and Worksheet > Show Title. The menu item runs tabui:view-title-card, a toggle without
# arguments (recorded from the UI), so it runs only when the title's visibility differs from the wanted one.
def title_commands(session, name, body):
    if "content" in body:
        yield ((("reset-title", {"worksheet": name}) if body["content"] is None else
                ("set-worksheet-title-rich-text", {"worksheet": name, "rich-text-content": rich_html(body["content"])})))
    if "show" in body and session.title_shown(name) != body["show"]:
        yield "view-title-card", {}


def title_result(session, name, body, outputs):
    if body.get("content"):
        check_saved_text(worksheet_node(session, name).getElementsByTagName("title"), body["content"], "title")
    return {"worksheet": name}


# Worksheet > Show Cards: each item is a toggle menu action (tabui view-<card>-shelf / -card, no arguments), so one
# runs only when the card's presence in the worksheet window differs from the wanted one.
SHOW_CARDS = {
    "marks": "view-marks-shelf", "filters": "view-filters-shelf", "pages": "view-pages-shelf",
    "rows": "view-rows-shelf", "columns": "view-columns-shelf", "caption": "view-caption-card",
}


LEGEND_CARDS = ("color", "shape", "size", "map")


def card_commands(session, name, body):
    present = session.window_card_list(name)
    kinds = {card for card, _ in present}
    for card, command in SHOW_CARDS.items():
        if card in body and (card in kinds) != body[card]:
            yield command, {}
    if body.get("legends") is False:  # Hide Card on every legend of the sheet; the bridge keeps them hidden
        for card, param in present:
            if card in LEGEND_CARDS and param:
                yield "show-hide-legend", {"worksheet": name, "legend-type": card, "legend-names": [param],
                                           "show-legend": False}


def worksheet_legend_result(session, name, body, outputs):
    legend = (body["kind"], body["field"])
    visible = legend in session.window_card_list(name)
    if visible != body["show"]:
        # Tableau can finish the command before updating the window's card list.
        session.settle_render()
        visible = legend in session.window_card_list(name)
    if visible != body["show"]:
        raise ValueError(f"Tableau did not set visibility for the {body['kind']} legend of {body['field']}.")
    return {"worksheet": name, "visible": visible}


# Tableau's change-aggregation values of a pill's right-click menu and the derivation each puts in the field
# instance name ([ds].[<derivation>:Column:<ok|qk|nk>]).
AGGREGATIONS = {
    "sum": "sum", "average": "avg", "median": "med", "count": "cnt", "count-d": "ctd", "min": "min", "max": "max",
    "std-dev": "stdev", "std-dev-p": "stdevp", "var": "var", "var-p": "varp", "attr": "attr", "none": "none",
    "year": "yr", "qtr": "qr", "month": "mn", "day": "dy", "week": "wk", "weekday": "wd", "month-year": "my",
    "mdy": "mdy", "trunc-year": "tyr", "trunc-qtr": "tqr", "trunc-month": "tmn", "trunc-week": "twk",
    "trunc-day": "tdy",
}
FIELD_TYPES = {"ordinal": "ok", "quantitative": "qk"}


def pill_selection(shelf, encoding, pane, index):
    """A ShelfSelectionPresModel of one pill, as the pill's context menu items carry it."""
    selection = {"shelfType": shelf, "shelfPosIndices": [index]}
    if encoding:
        selection["paneSpec"] = pane
    return selection


def change_pill_commands(session, name, body):
    """Right-click menu of a pill on Rows, Columns or a Marks card: change-aggregation (a measure's aggregation,
    a date's level) and change-field-type (Discrete / Continuous); the pill is a shelf item of get-shelves."""
    shelf, encoding, pane = SHELF_TYPES[body["shelf"]], body.get("encoding"), body.get("pane")
    if encoding:
        yield "set-active-layer", {"worksheet": name, "pane-spec": pane}
    items = session.shelf_items(name, shelf)
    index = pill_index(items, body["field"], encoding)
    if index is None:
        raise ValueError(f"{body['field']} is not on that shelf; it holds {[item['fn'] for item in items]}.")
    selection = pill_selection(shelf, encoding, pane, index)
    steps = []
    if "aggregation" in body:
        steps.append(("change-aggregation", {"aggregation": body["aggregation"], "shelf-selection-model": selection}))
    if "fieldType" in body:
        steps.append(("change-field-type", {"field-type": body["fieldType"], "shelf-selection-model": selection}))
    for command, parameters in steps:
        yield command, parameters
        after = session.shelf_items(name, shelf)
        if len(after) != len(items) or after[index]["fn"] == items[index]["fn"]:
            raise ValueError(f"Tableau did not apply {command} to {items[index]['fn']} "
                             f"(the pill is now {after[index]['fn'] if index < len(after) else 'gone'}); "
                             "the pill's menu may not offer that value.")
        items = after


# Table calculation dialog of one pill (Edit Table Calculation...): tabdoc table-calc-edit opens the dialog on a
# pill, the table-calc-* commands change the calculation of the pill (calc-nesting-level primary or secondary),
# table-calc-close commits it. Only that pill changes; the same field on other shelves keeps its calculation.
CALC_TYPES = ("cumulative", "window", "diff", "pct-diff", "pct-value", "pct-total", "rank", "pct-rank")
# The Compute Using choices of the dialog, by Tableau's ordering-type value: Table (across) rows, Table (down)
# columns, Table (across then down) table, Table (down then across) table-column-precedence, Pane (across)
# row-in-pane, Pane (down) column-in-pane, Pane (across then down) pane, Pane (down then across)
# pane-column-precedence, Cell cell-in-pane, Specific Dimensions field.
ORDERING_TYPES = ("rows", "columns", "table", "table-column-precedence", "row-in-pane", "column-in-pane", "pane",
                  "pane-column-precedence", "cell-in-pane", "field")
RANK_TYPES = {"competition": "rank-type-competition", "modified-competition": "rank-type-modified-competition",
              "dense": "rank-type-dense", "unique": "rank-type-unique"}
TABLE_CALC_KEYS = {
    "calculation": Arg("enum", False, CALC_TYPES + ("none",)),
    "level": Arg("enum", False, ("primary", "secondary")),
    "computeUsing": Arg("enum", False, ORDERING_TYPES),
    "dimensions": Arg("texts"),
    "atTheLevel": Arg("string"),
    "restartEvery": Arg("string"),
    "aggregation": Arg("string"),
    "previous": Arg("int"),
    "next": Arg("int"),
    "includeCurrent": Arg("bool"),
    "nullIfIncomplete": Arg("bool"),
    "rankType": Arg("enum", False, tuple(RANK_TYPES)),
    "sortOrder": Arg("enum", False, ("asc", "desc")),
    "includeAllPages": Arg("bool"),
}


def table_calc_problem(body):
    problem_text = pill_check(body)
    if problem_text:
        return problem_text
    if body.get("computeUsing") == "field" and "dimensions" not in body:
        return "computeUsing field (Specific Dimensions) needs dimensions: the fields to compute along."
    if "dimensions" in body and body.get("computeUsing") not in (None, "field"):
        return "dimensions only goes with computeUsing field."
    if body.get("calculation") == "none" and body.get("level") != "secondary":
        return "calculation none removes the secondary calculation; give level secondary (remove a primary one with a quick calculation's pill menu or by dropping the pill)."
    return None


def table_calc_commands(session, name, body):
    shelf, encoding, pane = SHELF_TYPES[body["shelf"]], body.get("encoding"), body.get("pane")
    if encoding:
        yield "set-active-layer", {"worksheet": name, "pane-spec": pane}
    items = session.shelf_items(name, shelf)
    index = pill_index(items, body["field"], encoding)
    if index is None:
        raise ValueError(f"{body['field']} is not on that shelf; it holds {[item['fn'] for item in items]}.")
    selection = pill_selection(shelf, encoding, pane, index)
    parameters = {"worksheet": name, "shelf-selection-model": selection, "pane-spec": pane or 0}
    yield "table-calc-edit", parameters
    level = body.get("level", "primary")
    nesting = {"calc-nesting-level": level}
    calc = body.get("calculation")
    if level == "secondary":
        compound = session.command_result("table-calc-get-compound-pres-model", {"worksheet": name})
        models = compound["compoundTableCalculationPresModel"]["tableCalculationPresModels"]
        if calc == "none":
            yield "table-calc-toggle-secondary-calc", {"worksheet": name, "use-secondary-calc": False}
            yield "table-calc-close", {"worksheet": name}
            return
        if len(models) < 2:
            yield "table-calc-toggle-secondary-calc", {"worksheet": name, "use-secondary-calc": True}
    if calc:
        yield "table-calc-change-type", {"worksheet": name, "table-calc-type": calc, **nesting}
    sheet = {"worksheet": name, **nesting}
    if "computeUsing" in body:
        yield "table-calc-set-ordering-type", {**sheet, "ordering-type": body["computeUsing"]}
    if "dimensions" in body:
        yield "table-calc-set-addressing-fields", {**sheet, "field-vector": body["dimensions"]}
    if "atTheLevel" in body:
        yield "table-calc-set-at-the-level-field", {**sheet, "field-name-allow-empty": body["atTheLevel"]}
    if "restartEvery" in body:
        yield "table-calc-set-restart-every-field", {**sheet, "field-name-allow-empty": body["restartEvery"]}
    window = ("previous", "next", "includeCurrent", "nullIfIncomplete")
    if calc == "window" or any(key in body for key in window):
        yield "table-calc-set-window-options", {
            **sheet, "aggregation": body.get("aggregation", "sum"), "include-current": body.get("includeCurrent", True),
            "null-if-incomplete": body.get("nullIfIncomplete", False), "number-of-prev-values": body.get("previous", 2),
            "number-of-next-values": body.get("next", 0)}
    elif "aggregation" in body:
        yield "table-calc-set-cumulative-options", {**sheet, "aggregation": body["aggregation"]}
    if "rankType" in body:
        yield "table-calc-set-rank-type", {**sheet, "rank-type": RANK_TYPES[body["rankType"]]}
    if "sortOrder" in body:
        yield "table-calc-set-rank-sort-direction", {**sheet, "sort-order": body["sortOrder"]}
    if "includeAllPages" in body:
        yield "table-calc-set-percent-total-options", {**sheet, "include-all-pages": body["includeAllPages"]}
    yield "table-calc-close", {"worksheet": name}


def pill_result(session, name, body, outputs):
    shelf, encoding = SHELF_TYPES[body["shelf"]], body.get("encoding")
    items = session.shelf_items(name, shelf)
    new = [item["fn"] for item in items if not encoding
           or item["encodingTypePresModel"]["encodingType"] == ENCODING_TYPES[encoding]]
    return {"worksheet": name, "shelf": shelf, "fields": new}


def sheet_order_plan(tabs, wanted):
    """The reorder-sheets moves that turn the tab order `tabs` ([(name, hidden)] in tab order) into `wanted`
    (every visible sheet once, in the new order; hidden sheets keep their slots): [(tab index, insert index)]."""
    visible = iter(wanted)
    target = [name if hidden else next(visible) for name, hidden in tabs]
    current = [name for name, _ in tabs]
    moves = []
    for slot, name in enumerate(target):
        at = current.index(name)
        if at != slot:
            moves.append((at, slot))
            current.insert(slot, current.pop(at))
    return moves


def sheet_order_problem(body):
    sheets = body["sheets"]
    return "sheets must name each sheet once." if len(set(sheets)) != len(sheets) else None


def datasource_name(session, wanted):
    """The internal name of the datasource given by its internal name or its caption."""
    names = session.datasource_names()
    if wanted in names:
        return wanted
    found = [internal for internal, caption in names.items() if caption == wanted]
    if len(found) != 1:
        raise ValueError(f"No single datasource is named {wanted!r}; they are {names}.")
    return found[0]


# The caption the formula check uses: the check reports an existing caption as an error, and an edit reuses one.
CALC_CHECK_CAPTION = "Formula check"


def calculated_field_commands(session, name, body):
    """Create or update a calculated field (the calculation dialog's OK): the formula is validated first, because
    apply-calculation-for-create-or-update saves a formula with a syntax error as a broken field. An existing field
    with the caption gets the new formula."""
    datasource = datasource_name(session, body["datasource"])
    details = session.command_result("get-calc-details-pres-model-for-formula", {
        "calculation-formula": body["formula"], "calculation-caption": CALC_CHECK_CAPTION})["userCalculationDetails"]
    if details.get("errorMsgs"):
        raise ValueError(f"The formula is invalid: {'; '.join(details['errorMsgs'])}")
    yield "apply-calculation-for-create-or-update", {
        "datasource": datasource, "calculation-formula": body["formula"], "calculation-caption": body["caption"],
        "aa-side-pane-notification-type": "none"}


def calculated_field_result(session, name, body, outputs):
    datasource = datasource_name(session, body["datasource"])
    document, _ = session.workbook_document()
    with document:
        for source in document.getElementsByTagName("datasource"):
            if source.getAttribute("name") != datasource:
                continue
            for column in source.getElementsByTagName("column"):
                formulas = column.getElementsByTagName("calculation")
                if column.getAttribute("caption") == body["caption"] and formulas:
                    return {"datasource": datasource, "name": column.getAttribute("name"),
                            "caption": body["caption"], "formula": formulas[0].getAttribute("formula"),
                            "role": column.getAttribute("role"), "datatype": column.getAttribute("datatype")}
    raise ValueError(f"The datasource has no calculated field {body['caption']!r} afterwards.")


def set_commands(session, name, body):
    """A set on a dimension: create-set makes the empty set ('<Field> Set', Tableau's default name); with members
    the worksheet's marks of those members are selected (select-by-value) and create-fixed-set turns that
    selection into a set; the selection is cleared again."""
    datasource, instance = parse_field(body["field"])
    field = instance.split(":")[1] if instance.count(":") >= 2 else instance
    if "members" not in body:
        yield "create-set", {"fn": f"[{escape_bracket(datasource)}].[{escape_bracket(field)}]"}
        return
    caption = session.datasource_names().get(datasource, datasource)
    visual = {"visual-id-pres-model": {"worksheet": name}}
    yield "select-by-value", {**visual, "selection-update-type": "select-replace", "dimension-value-selection-models": [
        {"qualified-field-caption": f"[{escape_bracket(caption)}].[{escape_bracket(field)}]",
         "select-values": body["members"]}]}
    yield "create-fixed-set", {}
    yield "clear-selected-marks", visual


def sheet_order_commands(session, name, body):
    tabs = session.sheet_tabs()
    visible = [tab for tab, hidden in tabs if not hidden]
    if sorted(visible) != sorted(body["sheets"]):
        raise ValueError(f"sheets must name every visible sheet once; they are {visible}.")
    for at, slot in sheet_order_plan(tabs, body["sheets"]):
        yield "reorder-sheets", {"sheet-tab-positions": [at], "position-to-insert-tabs-at": slot}
    final = [tab for tab, hidden in session.sheet_tabs() if not hidden]
    if final != body["sheets"]:
        raise ValueError(f"Tableau's tab order is {final}, not {body['sheets']}.")


def workbook_locale_commands(session, name, body):
    """File > Workbook Locale > <locale>: set-workbook-locale takes the locale code of get-locale-options (en_US).
    keepExisting leaves a workbook that already has a locale as it is."""
    if body.get("keepExisting") and session.workbook_locale():
        return
    known = session.command_result("get-locale-options", {}).get("localeOptions", [])
    if body["locale"] not in known:
        raise ValueError(f"{body['locale']} is not a workbook locale; get-locale-options lists {len(known)} codes "
                         f"such as {known[:3]}.")
    yield "set-workbook-locale", {"locale": body["locale"]}


def drop_field_commands(session, name, body):
    """A field dragged from the Data pane onto a shelf or a Marks card button as a right-drag choosing the
    instance. index counts the shelf's pills, or the pills of that encoding on the pane's card (set-active-layer);
    omitted, the field goes last."""
    field, shelf, encoding = body["field"], SHELF_TYPES[body["shelf"]], body.get("encoding")
    if encoding:
        yield "set-active-layer", {"worksheet": name, "pane-spec": body["pane"]}
    items = session.shelf_items(name, shelf)
    slots = [slot for slot, item in enumerate(items) if not encoding
             or item["encodingTypePresModel"]["encodingType"] == ENCODING_TYPES[encoding]]
    index = body.get("index", len(slots))
    if index > len(slots):
        raise ValueError(f"index must be at most {len(slots)}, the number of those pills.")
    datasource, instance = parse_field(field)
    # A field with instances to choose from (aggregations, date levels) lists them; a field without
    # (Measure Names, generated Latitude/Longitude) lists none and is dragged as it is.
    choice = session.command_result("get-drop-field-aggregations", {
        "fn": f"[{escape_bracket(datasource)}].[{escape_bracket(instance_column(instance))}]",
        "shelf-type": shelf}).get("filterSelectMeasure")
    offered = [item["fn"] for item in choice["fieldDisplayList"]] if choice else []
    if choice and field not in offered:
        raise ValueError(f"Tableau does not offer {field} for this drop; it offers {offered}.")
    target = shelf_position(shelf, slots[index] if index < len(slots) else len(items), encoding, body.get("pane"))
    yield "drop-on-shelf", drag_parameters(name, field, encoding, NO_SHELF, target, right=bool(choice))


def remove_field_commands(session, name, body):
    """A pill dragged off its shelf: the pill is the shelf item get-shelves lists for the shown worksheet."""
    shelf, encoding, pane = SHELF_TYPES[body["shelf"]], body.get("encoding"), body.get("pane")
    if encoding:
        yield "set-active-layer", {"worksheet": name, "pane-spec": pane}
    items = session.shelf_items(name, shelf)
    index = pill_index(items, body["field"], encoding)
    if index is None:
        raise ValueError(f"{body['field']} is not on that shelf; it holds {[item['fn'] for item in items]}.")
    source = shelf_position(shelf, index, encoding, pane if encoding else None)
    yield "drop-nowhere", {
        **drag_parameters(name, body["field"], encoding, source, NO_SHELF), "drop-target": "drag-drop-none",
        "drag-source": "drag-drop-shelf", "is-dead-drop": True, "shelf-selection": [items[index]["shelfItemId"]]}


def move_field_commands(session, name, body):
    """A pill dragged to another slot of Rows or Columns."""
    items = session.shelf_items(name, SHELF_TYPES[body["shelf"]])
    if body["from"] >= len(items):
        raise ValueError(f"The shelf holds {len(items)} pills; from must be below that.")
    item = items[body["from"]]
    yield "drop-on-shelf", {
        **drag_parameters(name, item["fn"], None, shelf_position(SHELF_TYPES[body["shelf"]], body["from"]),
                          shelf_position(SHELF_TYPES[body["toShelf"]], body["to"])),
        "drag-source": "drag-drop-shelf", "shelf-selection": [item["shelfItemId"]]}


# Format pane style contexts (tabpreslayer StyleElement / FormatScope / DataClass enums) and the value key of
# each set-sheet-style-* command.
STYLE_ELEMENTS = {
    "elementAxis", "elementAxisTitle", "elementCell", "elementDatalabel", "elementHeader", "elementFieldLabel",
    "elementFieldLabelDecoration", "elementFieldLabelSpanner", "elementLabel", "elementMark", "elementPane",
    "elementTable", "elementWorksheet", "elementCaption", "elementDropline", "elementRefline", "elementGridline",
    "elementZeroline", "elementTableDiv", "elementHeaderDiv", "elementTitle", "elementLegendTitle",
    "elementAnnotation", "elementQuickFilterTitle", "elementParameterCtrlTitle", "elementPageCardTitle",
    "elementTooltip", "elementTrendline",
}
STYLE_VALUE_KEYS = {"color": "color", "int": "value-int", "string": "value-string", "enum": "value-string",
                    "bool": "bool"}
FIELD_REFERENCE = re.compile(r"\[(?:[^\]]|\]\])+\]\.\[(?:[^\]]|\]\])+\]")


def style_problem(body):
    """What is wrong with a Format pane body, or None."""
    formats = body.get("formats")
    if set(body) != {"formats"} or not isinstance(formats, list) or not formats:
        return "Expected {formats: [{contexts, attribute, type, value}]}."
    for item in formats:
        if not isinstance(item, dict) or set(item) != {"contexts", "attribute", "type", "value"}:
            return "Each format is {contexts, attribute, type, value}."
        contexts, value = item["contexts"], item["value"]
        if not isinstance(contexts, list) or not contexts:
            return "contexts must list at least one style context."
        for context in contexts:
            if (not isinstance(context, dict) or set(context) - {"element", "scope", "dataClass", "fields"}
                    or context.get("element") not in STYLE_ELEMENTS
                    or context.get("scope", "fsNone") not in ("fsNone", "fsRows", "fsColumns")
                    or context.get("dataClass", "dcNormal") not in ("dcNormal", "dcSubtotal", "dcTotal")
                    or not isinstance(context.get("fields", []), list)
                    or not all(isinstance(field, str) and FIELD_REFERENCE.fullmatch(field)
                               for field in context.get("fields", []))):
                return (f"A context is {{element: one of {sorted(STYLE_ELEMENTS)}, scope fsNone|fsRows|fsColumns, "
                        "dataClass dcNormal|dcSubtotal|dcTotal, fields ['[ds].[instance]']}.")
        if not (isinstance(item["attribute"], str) and re.fullmatch(r"sa[A-Z][A-Za-z]+", item["attribute"])):
            return "attribute is a style attribute such as saFontSize."
        if item["type"] not in STYLE_VALUE_KEYS:
            return f"type must be one of {sorted(STYLE_VALUE_KEYS)}."
        if value is None:
            continue
        if item["type"] == "color" and not (isinstance(value, str) and HEX_COLOR.fullmatch(value)):
            return "A color value is #rrggbb or #rrggbbaa."
        if item["type"] == "int" and (not isinstance(value, int) or isinstance(value, bool)):
            return "An int value is a whole number."
        if item["type"] == "string" and not (isinstance(value, str) and value.strip()):
            return "A string value is nonblank text."
        if item["type"] == "bool" and not isinstance(value, bool):
            return "A bool value is true or false."
        if item["type"] == "enum" and not (isinstance(value, str) and re.fullmatch(r"[a-z][a-z-]*", value)):
            return "An enum value is a lowercase keyword such as bold."
    return None


def style_commands(session, name, body):
    for item in body["formats"]:
        contexts = [{"element-instance-id": "", "field-vector": context.get("fields", []),
                     "style-element": context["element"], "style-scope": context.get("scope", "fsNone"),
                     "style-class": context.get("dataClass", "dcNormal")} for context in item["contexts"]]
        if item["value"] is None:
            yield "clear-sheet-style-attributes", {"worksheet": name, "style-contexts": contexts,
                                                   "style-attributes": [item["attribute"]]}
            continue
        key = STYLE_VALUE_KEYS[item["type"]]
        yield f"set-sheet-style-{item['type']}", {"sheet": name, "style-contexts": contexts,
                                                 "style-attribute": item["attribute"], key: item["value"]}


MENU_PARAMETER = re.compile(r'([a-z][a-z0-9-]*)=')


def menu_entries(items):
    """The command items of a menu pres model's commandItems, submenus flattened, in menu order."""
    for item in items:
        if item.get("commandsType") == "item":
            yield item
        elif item.get("commandsType") == "subcommands":
            yield from menu_entries(item["commands"]["commandItems"])


def menu_path_entries(items, prefix=()):
    """(label path, item) of every command item of a menu pres model, in the order tableau_data_pane.menu_items
    lists them, so the nth entry here is the nth menu item that function returns."""
    for item in items:
        if item.get("commandsType") == "item":
            yield prefix + (item.get("name", ""),), item
        elif item.get("commandsType") == "subcommands":
            yield from menu_path_entries(item["commands"]["commandItems"], prefix + (item.get("name", ""),))


def parse_menu_command(text):
    """('tabdoc', name, parameters) of a menu item's command text: tabdoc:name key="text" key=["a"] key={...}.
    A quoted number is passed as the number (the menu prints typed parameters as text)."""
    head, _, rest = text.partition(" ")
    namespace, _, name = head.partition(":")
    decoder, parameters, position = json.JSONDecoder(), {}, 0
    while True:
        match = MENU_PARAMETER.search(rest, position)
        if match is None:
            return namespace, name, parameters
        value, position = decoder.raw_decode(rest, match.end())
        parameters[match[1]] = int(value) if isinstance(value, str) and value.isdigit() else value


def pill_menu_commands(session, name, body):
    """A pill's context menu item (Show Header, ...): build the menu of the pill on Rows or Columns of the
    shown worksheet, find the item by its label, and run its command with the parameters the menu gives it, by
    the registry id the menu item carries when the API does not register the command. checked: the state a
    checkable item must end in; an item already in it runs nothing."""
    shelf, encoding, pane = SHELF_TYPES[body["shelf"]], body.get("encoding"), body.get("pane", 0)
    if encoding:
        yield "set-active-layer", {"worksheet": name, "pane-spec": pane}
    items = session.shelf_items(name, shelf)
    index = pill_index(items, body["field"], encoding)
    if index is None:
        raise ValueError(f"{body['field']} is not on that shelf; it holds {[item['fn'] for item in items]}.")
    built = {}
    listed = session.data_pane_runner().menu(lambda: built.setdefault("menu", session.command_result(
        "build-shelf-item-context-menu",
        {"shelf-item-id": items[index]["shelfItemId"], "shelf-type": shelf, "pane-spec": pane})))
    yield from menu_item_commands(built, listed, body, "The pill's menu")


def menu_item_commands(built, listed, body, what):
    """The steps that run the item named body['item'] of a menu Tableau built (built: the menu command's result;
    listed: [(label, command, id)] from DataPane.menu): the item's own command, by the registry id of the menu
    item when invokeCommand does not know it. checked: the state a checkable item must end in; an item already
    in it runs nothing."""
    entries = list(menu_entries(built["menu"]["commands"]["commandItems"]))
    entry = next((item for item in entries if item.get("name", "").lower() == body["item"].lower()), None)
    if entry is None:
        raise ValueError(f"{what} has no item {body['item']}; it offers {[item.get('name') for item in entries]}.")
    # Tableau leaves isChecked out of an unchecked item.
    if "checked" in body and entry.get("isChecked", False) == body["checked"]:
        return
    command_id = next((found for label, command, found in listed
                       if label == entry["name"] and command == entry["command"]), None)
    namespace, command, parameters = parse_menu_command(entry["command"])
    if namespace != "tabdoc":
        raise ValueError(f"{entry['command']} is not a tabdoc command.")
    if ("tabdoc", command) in command_catalogue():
        yield command, parameters
    elif command_id is None:
        raise ValueError(f"Tableau gave the menu item {entry['name']} no command id.")
    else:
        yield "menu-item", {"id": command_id, "parameters": parameters}


def parameter_card_commands(session, name, body):
    """An item of a parameter card's menu (Single Value (slider), Type In, Show readout, ...): build the menu of
    the parameter control (tabdoc get-parameter-control-menu) and run the item's own command (the registry id
    of the menu item: set-parameter-ctrl-display-mode and toggle-parameter-ctrl-display-flag are not in the API)."""
    built = {}
    listed = session.data_pane_runner().menu(lambda: built.setdefault("menu", session.command_result(
        "get-parameter-control-menu", {"global-field-name": body["parameter"], "sheet": name})))
    yield from menu_item_commands(built, listed, body, "The parameter card's menu")


# Manual sort: the Sort dialog's Manual list, or dragging a member in a header or the color legend. Tableau keeps
# the order as a <manual-sort> dictionary of the field in the worksheet; tabdoc:sort sort-by manual starts it
# (with sort-range-list, in the domain's order) and manual-sort-reorder-legend-item moves one member to a place
# before or after another, by position in that order (it works for any field of the view, not only a legend).
def bucket_member(text):
    """A member as the data holds it: stored in double quotes, `%` and backslash escaped by a backslash."""
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] == '"':
        text = text[1:-1]
    return re.sub(r"\\(.)", r"\1", text, flags=re.DOTALL)


def manual_order(session, name, field):
    """The members of the field's manual sort in the worksheet, in order, or None when it has no manual sort."""
    document, _ = session.workbook_document()
    with document:
        for sheet in document.getElementsByTagName("worksheet"):
            if sheet.getAttribute("name") != name:
                continue
            for sort in sheet.getElementsByTagName("manual-sort"):
                if sort.getAttribute("column") == field:
                    return [bucket_member("".join(node.data for node in bucket.childNodes if node.nodeType == node.TEXT_NODE))
                            for bucket in sort.getElementsByTagName("bucket")]
    return None


def worksheet_sort_signature(session, name, _body):
    """Capture the worksheet's sort rules, including the manual member dictionaries."""
    document, _ = session.workbook_document()
    with document:
        for sheet in document.getElementsByTagName("worksheet"):
            if sheet.getAttribute("name") == name:
                return tuple(node.toxml() for tag in (
                    "alphabetic-sort", "computed-sort", "manual-sort", "natural-sort", "shelf-sort-v2")
                    for node in sheet.getElementsByTagName(tag))
    raise ValueError(f"No worksheet named {name!r} in the workbook document.")


def manual_sort_problem(body):
    return None if len(set(body["members"])) == len(body["members"]) else "members must be distinct."


def manual_sort_commands(session, name, body):
    field, members = body["field"], body["members"]
    order = manual_order(session, name, field)
    if order is None:
        yield "sort", {"global-field-name": field, "worksheet": name, "sort-by": "manual", "sort-order": "asc",
                       "sort-range-list": [{"sortRangeValueStart": 0, "sortRangeValueEnd": 0}]}
        session.settle_render()
        order = manual_order(session, name, field)
    if order is None:
        raise ValueError(f"Tableau did not start a manual sort of {field}; is it a dimension of this worksheet?")
    unknown = [member for member in members if member not in order]
    if unknown:
        raise ValueError(f"Members {unknown} are not in the manual sort domain of {field}: {order}.")
    wanted = members + [member for member in order if member not in members]
    for position, member in enumerate(wanted):
        if member not in order:
            raise ValueError(f"The domain of {field} changed during the manual sort: {order}.")
        current = order.index(member)
        if current != position:
            yield "manual-sort-reorder-legend-item", {
                "worksheet": name, "global-field-name": field, "sort-range-value-start": current,
                "sort-range-value-end": position, "insert-after": False}
            session.settle_render()
            order = manual_order(session, name, field)
            if order is None or order[:position + 1] != wanted[:position + 1]:
                raise ValueError(f"Tableau returned manual order {order} after moving {member!r} to {position}; "
                                 f"expected order {wanted}.")
    if order != wanted:
        raise ValueError(f"The manual order is {order}, expected {wanted}.")


# Edit Axis > Range > Fixed. Tableau stores the range as <encoding attr="space" min max range-type="fixed"> of the axis
# style rule; one set-axis-range-* call can leave the other end at its old value (the end must go first, and a
# second call often fixed what the first left), so both ends are set and read back until they match.
AXIS_SCOPES = {"rows": "o-vert", "columns": "o-horiz"}
AXIS_STYLE_SCOPES = {"rows": "rows", "columns": "cols"}  # the scope the axis style rule stores
AXIS_RANGE_ATTEMPTS = 3
MAJOR_TICK_STATES = {"automatic": "ticks-automatic", "fixed": "ticks-manual", "none": "ticks-None"}
SORT_ELEMENTS = {"alpha": "alphabetic-sort", "data-source-order": "natural-sort", "field": "computed-sort"}


def worksheet_attributes(session, name, tags):
    """Read attributes for the requested tags in one worksheet."""
    document, _ = session.workbook_document()
    with document:
        for worksheet in document.getElementsByTagName("worksheet"):
            if worksheet.getAttribute("name") == name:
                return [(tag, dict(node.attributes.items()))
                        for tag in tags for node in worksheet.getElementsByTagName(tag)]
    raise ValueError(f"No worksheet named {name!r} in the workbook document.")


def axis_attributes(session, name, body, tag, attribute):
    scope = AXIS_STYLE_SCOPES[body.get("axis", "rows")]
    return next((values for _, values in worksheet_attributes(session, name, (tag,))
                 if values.get("attr") == attribute and values.get("field") == body["field"]
                 and values.get("scope") == scope and values.get("class") == "0"), {})


def axis_target(session, name, body):
    scope = body.get("axis", "rows")
    field = body["field"]
    if not any(item.get("fn") == field for item in session.shelf_items(name, SHELF_TYPES[scope])):
        raise ValueError(f"{field} is not on {scope} in {name!r}.")
    return {"worksheet": name, "fn": field, "axis-orientation": AXIS_SCOPES[scope], "duplicate-index": 0}


def axis_marks_order(session, name):
    attributes = worksheet_attributes(session, name, ("encoding", "format"))
    folds = [values.get("scope") for tag, values in attributes
             if tag == "encoding" and values.get("attr") == "space" and values.get("fold") == "true"]
    reversed_order = any(tag == "format" and values.get("attr") == "render-fold-reversed"
                         and values.get("value") == "true" for tag, values in attributes)
    return folds, reversed_order


def axis_marks_to_front_commands(session, name, body):
    axis = body.get("axis", "rows")
    field = body["field"]
    folds, reversed_order = axis_marks_order(session, name)
    if folds != [AXIS_STYLE_SCOPES[axis]]:
        raise ValueError(f"Move Marks to Front requires one dual axis in {name!r}, on {axis}.")
    items = session.shelf_items(name, SHELF_TYPES[axis])
    matching = [item for item in items if item.get("fn") == field]
    if len(matching) != 1 or matching[0].get("itemDrawStyle") not in ("opened", "closed"):
        raise ValueError(f"{field} must identify one field of the dual axis on {axis} in {name!r}.")
    primary = matching[0]["itemDrawStyle"] == "opened"
    if reversed_order != primary:
        yield "reorder-folded-axes", {
            "visual-id-pres-model": {"worksheet": name, "dashboard": ""},
            "selection": {"selectionType": "oriented-nodes", "orientedNodeReferences": [{
                "nodeReference": {"fn": field, "duplicateIndex": 0},
                "pageReference": {}, "axisOrientation": AXIS_SCOPES[axis]}]},
        }
        if axis_marks_order(session, name) != (folds, primary):
            raise ValueError(f"Tableau did not move the marks of {field} to the front in {name!r}.")


def axis_title_commands(session, name, body):
    yield "set-axis-title", {**axis_target(session, name, body), "axis-title": body["title"]}
    title = axis_attributes(session, name, body, "format", "title").get("value")
    if title != body["title"]:
        raise ValueError(f"Tableau stored axis title {title!r}, expected {body['title']!r}.")


def axis_ticks_problem(body):
    if body["mode"] != "fixed":
        return "spacing is only used with mode fixed." if "spacing" in body else None
    spacing = body.get("spacing")
    try:
        valid = spacing is not None and math.isfinite(spacing) and spacing > 0
    except OverflowError:
        valid = False
    return None if valid else "mode fixed requires a positive, finite spacing."


def axis_ticks_commands(session, name, body):
    target = axis_target(session, name, body)
    mode = body["mode"]
    yield "set-major-tick-mark-state", {**target, "tick-mark-state": MAJOR_TICK_STATES[mode]}
    if mode == "fixed":
        yield "set-major-tick-mark-spacing", {
            **target, "tick-mark-spacing-data-value": axis_range_text(body["spacing"])}
    ticks = axis_attributes(session, name, body, "encoding", "space")
    hidden = ticks.get("major-show") == "false"
    spacing = axis_range_number(ticks.get("major-spacing", ""))
    if (hidden != (mode == "none")
            or (mode == "automatic" and spacing is not None)
            or (mode == "fixed" and (spacing is None or not math.isclose(spacing, body["spacing"])))):
        raise ValueError(f"Tableau stored major ticks with hidden={hidden} and spacing={spacing}, "
                         f"expected mode {mode} and spacing {body.get('spacing')}.")


def field_sort_problem(body):
    if body["sortBy"] == "field":
        if "sortField" not in body or "aggregation" not in body:
            return "sortBy field requires sortField and aggregation."
    elif "sortField" in body or "aggregation" in body:
        return "sortField and aggregation are only used with sortBy field."
    return None


def field_sort_commands(session, name, body):
    field, sort_by, direction = body["field"], body["sortBy"], body.get("direction", "asc")
    parameters = {"worksheet": name, "global-field-name": field, "sort-by": sort_by, "sort-order": direction}
    if sort_by == "field":
        parameters.update({"sort-measure-name": body["sortField"], "aggregation": body["aggregation"]})
    yield "sort", parameters
    sorts = [attributes for _, attributes in worksheet_attributes(session, name, (SORT_ELEMENTS[sort_by],))
             if attributes.get("column") == field and attributes.get("direction") == direction.upper()]
    if sort_by == "field":
        datasource, measure = parse_field(body["sortField"])
        derivation = AGGREGATIONS[body["aggregation"]]
        prefix = f"{derivation}:{measure}:"
        sorts = [attributes for attributes in sorts
                 if (using := parse_field(attributes.get("using"))) is not None
                 and using[0] == datasource and using[1].startswith(prefix)]
    if not sorts:
        raise ValueError(f"Tableau did not store the requested {direction} {sort_by} sort for {field}.")


def axis_range_number(text):
    """An end of the stored range as a float; None for an end left automatic (empty or the %null% marker)."""
    try:
        return float(text)
    except ValueError:
        return None


def axis_range(session, name, field, scope):
    """(min, max) of the fixed range of the worksheet's axis of `field` (a float, or None for an end left automatic)."""
    document, _ = session.workbook_document()
    with document:
        for sheet in document.getElementsByTagName("worksheet"):
            if sheet.getAttribute("name") != name:
                continue
            for node in sheet.getElementsByTagName("encoding"):
                if (node.getAttribute("attr") == "space" and node.getAttribute("field") == field
                        and node.getAttribute("scope") == scope and node.getAttribute("range-type") == "fixed"):
                    return tuple(axis_range_number(node.getAttribute(end)) for end in ("min", "max"))
    return None, None


def axis_range_text(value):
    return repr(float(value)).removesuffix(".0") if float(value) == int(float(value)) else repr(float(value))


def axis_range_commands(session, name, body):
    datasource, instance = parse_field(body["field"])
    field = f"[{datasource}].[{instance}]"
    scope = body.get("axis", "rows")
    base = {"fn": field, "axis-orientation": AXIS_SCOPES[scope], "duplicate-index": body.get("duplicate", 0),
            "worksheet": name}
    wanted = (float(body["min"]) if "min" in body else None, float(body["max"]) if "max" in body else None)
    for _ in range(AXIS_RANGE_ATTEMPTS):
        if wanted[1] is not None:
            yield "set-axis-range-end", {**base, "max-value": axis_range_text(wanted[1])}
        if wanted[0] is not None:
            yield "set-axis-range-start", {**base, "min-value": axis_range_text(wanted[0])}
        found = axis_range(session, name, field, AXIS_STYLE_SCOPES[scope])
        if all(want is None or (have is not None and abs(have - want) < 1e-9) for want, have in zip(wanted, found)):
            return
    raise ValueError(f"The axis range of {field} is {found}, not {wanted} after {AXIS_RANGE_ATTEMPTS} tries.")


# Marks card > Label > Show mark labels. The labels of a view with several panes (two measures side by side, a
# dual axis) are set per pane: a call for pane 0 reaches the default pane only, so "Allow labels to overlap other
# marks" stayed off in the real panes and Tableau culled the labels that touch a mark or each other.
LABEL_MODES = {"all": "mlm-default", "selected": "mlm-selection", "highlighted": "mlm-highlight",
               "line-ends": "mlm-line-ends", "min-max": "mlm-range"}


def pane_ids(session, name):
    """The pane ids of the worksheet's table (0, then the id of each pane Tableau lists)."""
    document, _ = session.workbook_document()
    with document:
        for sheet in document.getElementsByTagName("worksheet"):
            if sheet.getAttribute("name") == name:
                ids = [int(pane.getAttribute("id") or 0) for panes in sheet.getElementsByTagName("panes")
                       for pane in panes.getElementsByTagName("pane")]
                return sorted(set(ids) | {0})
    raise ValueError(f"No worksheet {name}.")


def mark_label_commands(session, name, body):
    visible = body.get("show", True)
    specification = {"markLabelsVisibility": "mlv-visible" if visible else "mlv-hidden",
                     "markLabelsVisibilityChanged": True, "markLabelsMode": LABEL_MODES[body.get("mode", "all")],
                     "cullLabels": not body.get("overlap", True)}
    if body.get("mode") == "line-ends":
        specification.update(labelLineEndFirst=body.get("first", True), labelLineEndLast=body.get("last", True))
    if body.get("mode") == "min-max":
        specification.update(labelMarkMin=True, labelMarkMax=True)
    panes = [body["pane"]] if "pane" in body else pane_ids(session, name)
    for pane in panes:
        yield "update-mark-labels-settings", {"worksheet": name, "pane-spec": pane,
                                              "mark-labels-specification": specification}


def remove_filter_commands(session, name, body):
    """A filter pill dragged off the Filters shelf (drop-nowhere from the filter shelf; Tableau removes the filter)."""
    items = session.shelf_items(name, "filter-shelf")
    index = pill_index(items, body["field"], None)
    if index is None:
        raise ValueError(f"{body['field']} is not on the Filters shelf; it holds {[item['fn'] for item in items]}.")
    yield "drop-nowhere", {
        **drag_parameters(name, body["field"], None, shelf_position("filter-shelf", index), NO_SHELF),
        "drop-target": "drag-drop-none", "drag-source": "drag-drop-shelf", "is-dead-drop": True,
        "shelf-selection": [items[index]["shelfItemId"]]}


# The Filter dialog's General and Top tabs both use categorical-filter. Top changes only the limit;
# filter-all would also reset the selected members, so preserve an existing selection with an empty delta.
FILTER_AGGREGATIONS = {"sum": "SUM", "average": "AVG", "min": "MIN", "max": "MAX", "count": "COUNT",
                       "count-d": "COUNTD", "median": "MEDIAN"}


def worksheet_filter(session, name, field):
    """Read one filter's attributes and its group filters from the Tableau-generated worksheet."""
    document, _ = session.workbook_document()
    with document:
        for sheet in document.getElementsByTagName("worksheet"):
            if sheet.getAttribute("name") == name:
                for node in sheet.getElementsByTagName("filter"):
                    if node.getAttribute("column") == field:
                        return (dict(node.attributes.items()),
                                [dict(group.attributes.items()) for group in node.getElementsByTagName("groupfilter")])
    return {}, []


def categorical_filter_groups(session, name, field):
    attributes, groups = worksheet_filter(session, name, field)
    return groups if attributes.get("class") == "categorical" else []


def categorical_filter_parameters(name, field, **parameters):
    return {"worksheet": name, "global-field-name": field, "membership-target": "filter", **parameters}


def check_categorical_filter_result(output, field):
    error = output.get("parameterError")
    if error:
        detail = output.get("invalidValues") or output.get("invalidFieldName")
        raise ValueError(f"Tableau rejected filter {field}: {error}" + (f" ({detail})." if detail else "."))
    if output.get("fn") != field:
        raise ValueError(f"Tableau did not apply a categorical filter to {field}.")


def categorical_members_problem(body):
    members = body.get("members")
    if members is None and body.get("exclude", False):
        return "exclude requires a members list."
    if members is not None and (not all(isinstance(member, str) for member in members)
                                or len(set(members)) != len(members)):
        return "members must list distinct string values."
    return None


def categorical_members_commands(session, name, body):
    field, members, exclude = body["field"], body.get("members"), body.get("exclude", False)
    parameters = categorical_filter_parameters(name, field, **{
        "filter-update-type": "filter-all" if members is None else "filter-replace", "exclude": exclude})
    if members is not None:
        parameters["filter-values"] = members
    if members:
        # Tableau can commit the valid subset while reporting an invalid member. Check with auto-commit off first.
        preview = session.command_result("categorical-filter", {**parameters, "auto-commit": False})
        check_categorical_filter_result(preview, field)
    yield "categorical-filter", parameters


def member_captions(session, field):
    """Map a member's caption (its alias, else the raw value) to the raw value, for the field's column."""
    datasource, instance = parse_field(field)
    column = re.fullmatch(r"(?:\w+:)?(.+?)(?::\w+)?", instance).group(1)
    document, _ = session.workbook_document()
    captions = {}
    with document:
        for node in document.getElementsByTagName("datasource"):
            if node.getAttribute("name") != datasource:
                continue
            for aliased in node.getElementsByTagName("column"):
                if aliased.getAttribute("name") == f"[{column}]":
                    for alias in aliased.getElementsByTagName("alias"):
                        captions[alias.getAttribute("value")] = bucket_member(alias.getAttribute("key"))
    return captions


def categorical_members_result(session, name, body, outputs):
    field, members = body["field"], body.get("members")
    check_categorical_filter_result(outputs[0], field)
    groups = categorical_filter_groups(session, name, field)
    enumeration = next((group for group in groups if group.get("user:ui-marker") == "enumerate"), {})
    mode = "all" if members is None else "exclusive" if body.get("exclude") else "inclusive"
    actual = {bucket_member(group["member"]) for group in groups if group.get("function") == "member"}
    # filter-values take captions: an aliased member is matched by its alias, any other by its raw value.
    captions = member_captions(session, field) if members else {}
    expected = {captions.get(member, member) for member in members or []}
    if enumeration.get("user:ui-enumeration") != mode or actual != expected:
        raise ValueError(f"Tableau stored selection {enumeration.get('user:ui-enumeration')} {sorted(actual)} "
                         f"for {field}; expected {mode} {members or []}.")
    return {"worksheet": name, "field": field, "selection": mode, "members": sorted(actual)}


def top_filter_problem(body):
    if body["count"] is None and set(body) & {"measure", "aggregation", "direction"}:
        return "count: null clears the limit and takes only field."
    if body["count"] is not None and "measure" not in body:
        return "measure is required when count is set."
    return None


def categorical_tab_parameters(name, field, groups):
    parameters = categorical_filter_parameters(name, field)
    if groups and not any(group.get("user:ui-enumeration") == "all" for group in groups):
        parameters.update({"filter-update-type": "filter-delta", "filter-add": [], "filter-remove": []})
    else:
        parameters.update({"filter-update-type": "filter-all", "exclude": False})
    return parameters


def check_filter_measure(session, field, measure, aggregation, numeric=False):
    datasource, _ = parse_field(field)
    details = session.command_result("get-filter-field-aggregations", {"fn": f"[{escape_bracket(datasource)}].{measure}"})
    info = details.get("filterFieldInfo", {})
    needs_quantitative = aggregation in ("sum", "average", "median") or (
        numeric and aggregation not in ("count", "count-d"))
    if not info or (needs_quantitative and not info.get("isQuantitative")):
        raise ValueError(f"Tableau cannot aggregate {measure} with {aggregation} for this filter.")


def top_filter_commands(session, name, body):
    field, count = body["field"], body["count"]
    groups = categorical_filter_groups(session, name, field)
    if count is None and not any(group.get("function") == "end" for group in groups):
        return
    parameters = categorical_tab_parameters(name, field, groups)
    limit = {"filterLimitType": "none"}
    if count is not None:
        measure, aggregation = body["measure"], body.get("aggregation", "sum")
        check_filter_measure(session, field, measure, aggregation)
        limit = {"filterLimitType": "by-field", "sortEnd": body.get("direction", "top"),
                 "limitCountExpression": str(count), "columnName": measure, "aggregation": aggregation}
    yield "categorical-filter", {**parameters, "categorical-filter-limit-update": limit}


def top_filter_result(session, name, body, outputs):
    field, count = body["field"], body["count"]
    if outputs:
        check_categorical_filter_result(outputs[0], field)
    groups = categorical_filter_groups(session, name, field)
    limit = next((group for group in groups if group.get("function") == "end"), {})
    result = {"worksheet": name, "field": field, "count": count}
    if count is None:
        if limit:
            raise ValueError(f"Tableau did not clear the Top filter on {field}.")
        return result
    direction, aggregation = body.get("direction", "top"), body.get("aggregation", "sum")
    expression = f"{FILTER_AGGREGATIONS[aggregation]}({body['measure']})"
    order = next((group for group in groups if group.get("function") == "order"), {})
    if (limit.get("count"), limit.get("end"), order.get("expression")) != (str(count), direction, expression):
        raise ValueError(f"Tableau did not store {direction} {count} by {expression} for {field}.")
    return {**result, "direction": direction, "measure": body["measure"], "aggregation": aggregation}


FILTER_COMPARISONS = {"=": "op-equals", "<>": "op-nequal", ">": "op-greater", ">=": "op-gequal",
                      "<": "op-less", "<=": "op-lequal"}


def condition_filter_problem(body):
    value = body["value"]
    if value is None:
        return "value: null clears the condition and takes only field." if len(body) != 2 else None
    if not {"measure", "comparison"} <= body.keys():
        return "measure and comparison are required when value is set."
    try:
        if math.isfinite(value):
            return None
    except OverflowError:
        pass
    return "value must be a finite number."


def condition_filter_commands(session, name, body):
    field, value = body["field"], body["value"]
    groups = categorical_filter_groups(session, name, field)
    if value is None and not any(group.get("user:ui-marker") == "filter-by" for group in groups):
        return
    model = {"filterConditionType": "none"}
    if value is not None:
        measure, aggregation = body["measure"], body.get("aggregation", "sum")
        check_filter_measure(session, field, measure, aggregation, numeric=True)
        model = {"filterConditionType": "by-field", "fn": measure, "aggregation": aggregation,
                 "expressionOp": FILTER_COMPARISONS[body["comparison"]], "dataValue": f"r:4:0:{value}"}
    yield "categorical-filter", {**categorical_tab_parameters(name, field, groups),
                                 "categorical-filter-condition-update": model}


def condition_filter_result(session, name, body, outputs):
    field, value = body["field"], body["value"]
    if outputs:
        check_categorical_filter_result(outputs[0], field)
    group = next((group for group in categorical_filter_groups(session, name, field)
                  if group.get("user:ui-marker") == "filter-by"), {})
    expression = group.get("expression")
    if value is None:
        if group:
            raise ValueError(f"Tableau did not clear the Condition filter on {field}.")
    else:
        aggregation = FILTER_AGGREGATIONS[body.get("aggregation", "sum")]
        prefix = f"{aggregation}({body['measure']}) {body['comparison']} "
        if (group.get("user:ui-filter-by-field") != "true" or not expression or not expression.startswith(prefix)
                or not filter_threshold_matches(expression[len(prefix):], value)):
            raise ValueError(f"Tableau stored {expression!r} for {field}; expected {prefix}{value}.")
    return {"worksheet": name, "field": field, "expression": expression}


def filter_threshold_matches(text, value):
    try:
        return float(text) == float(value)
    except ValueError:
        return False


WILDCARD_MATCHES = ("contains", "starts-with", "ends-with", "exact-match")


def wildcard_filter_problem(body):
    if body["pattern"] is None and set(body) & {"match", "exclude"}:
        return "pattern: null clears the wildcard and takes only field."
    return None


def wildcard_filter_commands(session, name, body):
    field, pattern = body["field"], body["pattern"]
    groups = categorical_filter_groups(session, name, field)
    current = next((group for group in groups if "user:ui-pattern_type" in group), {})
    match, exclude = body.get("match", "contains"), body.get("exclude", False)
    if (pattern is None and not current) or (current.get("user:ui-pattern_text") == pattern
            and current.get("user:ui-pattern_type") == match
            and (current.get("user:ui-enumeration") == "exclusive") == exclude):
        return
    if any(group.get("function") == "end" or group.get("user:ui-marker") == "filter-by" for group in groups):
        raise ValueError(f"Clear the Top and Condition settings on {field} before changing its wildcard. "
                         "Tableau resets those settings when applying a wildcard.")
    if not groups:
        yield "categorical-filter", categorical_tab_parameters(name, field, groups)
    yield "set-categorical-filter", {"worksheet": name, "fn": field, "categorical-filter-pattern-update": {
        "filterPatternType": match, "isPatternExclusive": exclude, "useAllWhenPatternEmpty": pattern is None,
        "patternFilterString": pattern or ""}}


def wildcard_filter_result(session, name, body, outputs):
    field, pattern = body["field"], body["pattern"]
    current = next((group for group in categorical_filter_groups(session, name, field)
                    if "user:ui-pattern_type" in group), {})
    actual = (current.get("user:ui-pattern_text"), current.get("user:ui-pattern_type"),
              current.get("user:ui-enumeration"))
    match, exclude = body.get("match", "contains"), body.get("exclude", False)
    if (pattern is None and current) or (pattern is not None
            and actual != (pattern, match, "exclusive" if exclude else "inclusive")):
        raise ValueError(f"Tableau did not store the requested wildcard on {field}; it stored {actual}.")
    return {"worksheet": name, "field": field, "pattern": pattern, "match": match, "exclude": exclude}


def filter_context_commands(session, name, body):
    field, enabled = body["field"], body["enabled"]
    attributes, _ = worksheet_filter(session, name, field)
    if not attributes:
        raise ValueError(f"{field} is not a filter on {name}.")
    if (attributes.get("context") == "true") == enabled:
        return
    items = session.shelf_items(name, "filter-shelf")
    index = pill_index(items, field, None)
    if index is None:
        raise ValueError(f"{field} is not on the Filters shelf.")
    built = {}
    listed = session.data_pane_runner().menu(lambda: built.setdefault("menu", session.command_result(
        "build-shelf-item-context-menu",
        {"shelf-item-id": items[index]["shelfItemId"], "shelf-type": "filter-shelf", "pane-spec": 0})))
    menu_item = "Add to Context" if enabled else "Remove from Context"
    yield from menu_item_commands(built, listed, {"item": menu_item}, "The filter pill's menu")


def filter_context_result(session, name, body, outputs):
    field = body["field"]
    attributes, _ = worksheet_filter(session, name, field)
    enabled = attributes.get("context") == "true"
    if not attributes or enabled != body["enabled"]:
        raise ValueError(f"Tableau did not set context to {body['enabled']} for {field}.")
    return {"worksheet": name, "field": field, "enabled": enabled}


# Range and relative date filters. The dialog's commands work on a filter that exists with an instance in the
# worksheet (create-quantitative-filter-store rejects an instance the worksheet lacks), so a missing filter is
# first made as Show Filter makes it (show-quickfilter-doc, which also shows a filter card; hide-quickfilter-doc
# takes the card away again unless showCard is true). Then the store (create-quantitative-filter-store), its
# load (load-quantitative-filter-range) and the apply of the dialog the field's kind uses.
RELATIVE_RANGES = ("curr", "todate", "last", "next", "lastn", "nextn")
DATE_PERIODS = ("year", "quarter", "month", "week", "day", "hour", "minute", "second")


def in_worksheet(session, name, field):
    """Whether the worksheet's datasource-dependencies hold the field instance."""
    datasource, instance = parse_field(field)
    document, _ = session.workbook_document()
    with document:
        return any(
            sheet.getAttribute("name") == name and any(
                node.getAttribute("name") == f"[{instance}]"
                for node in sheet.getElementsByTagName("column-instance"))
            for sheet in document.getElementsByTagName("worksheet"))


def quantitative_filter_steps(session, name, body, apply):
    field = body["field"]
    on_shelf = pill_index(session.shelf_items(name, "filter-shelf"), field, None) is not None
    card = {"worksheet": name, "global-field-name": field, "membership-target": "filter"}
    if not on_shelf:
        if not in_worksheet(session, name, field):
            # Dragging the field onto Detail and off again leaves its instance in the worksheet.
            detail = {"field": field, "shelf": "encoding", "encoding": "detail", "pane": 0}
            yield from drop_field_commands(session, name, detail)
            yield from remove_field_commands(session, name, detail)
        yield "show-quickfilter-doc", card
    store = session.command_result("create-quantitative-filter-store", {"global-field-name": field, "worksheet": name})
    session.command_result("load-quantitative-filter-range", {"quantitative-filter": store["quantitativeFilter"]})
    yield from apply(store)
    if not on_shelf and not body.get("showCard", False):
        yield "hide-quickfilter-doc", card


def range_filter_problem(body):
    low, high = body.get("min"), body.get("max")
    if low is not None and high is not None and low > high:
        return "min must not be above max."
    return None


def range_filter_commands(session, name, body):
    """Range of values of a continuous field: min and max (null or left out = open on that side)."""
    low, high = body.get("min"), body.get("max")

    def apply(store):
        yield "apply-quantitative-filter-dialog", {
            "quantitative-filter": store["quantitativeFilter"],
            "quantitative-filter-dialog-range": {
                "isMinOpen": low is None, "isMaxOpen": high is None,
                "minValue": "" if low is None else str(low), "maxValue": "" if high is None else str(high),
                "included": "include-range" if low is not None or high is not None else "include-all"}}

    return quantitative_filter_steps(session, name, body, apply)


def relative_date_problem(body):
    if body["range"] in ("lastn", "nextn") and "count" not in body:
        return "count is required for range lastn and nextn."
    return None


def relative_date_commands(session, name, body):
    """Relative date filter of a date field: range (curr, todate, last, next, lastn, nextn), period, count."""
    def apply(store):
        model = {**store["relativeDateFilter"], "dateRangeType": body["range"], "datePeriodType": body["period"]}
        if "count" in body:
            model["rangeN"] = body["count"]
        if "includeNulls" in body:
            model["areNullsIncluded"] = body["includeNulls"]
        yield "apply-relative-date-filter", {"relative-date-filter": model, "commit-edits": True}

    return quantitative_filter_steps(session, name, body, apply)


QUANTITATIVE_COLOR_KEYS = ("palette", "startColor", "endColor", "steps", "reversed", "fullRange", "includeTotals",
                           "start", "end", "center")


def quantitative_color_problem(body):
    """What is wrong with an Edit Colors body, or None."""
    if set(body) - {"field", *QUANTITATIVE_COLOR_KEYS} or not (
            isinstance(body.get("field"), str) and FIELD_REFERENCE.fullmatch(body["field"])):
        return f"Expected {{field: '[ds].[instance]', and any of {list(QUANTITATIVE_COLOR_KEYS)}}}."
    if "palette" in body and not (isinstance(body["palette"], str) and body["palette"].strip()):
        return "palette is a palette id, automatic, custom-sequential or custom-diverging."
    for key in ("startColor", "endColor"):
        if key in body and not (isinstance(body[key], str) and HEX_COLOR.fullmatch(body[key])):
            return f"{key} is #rrggbb."
        if key in body and body.get("palette") not in ("custom-sequential", "custom-diverging"):
            return f"{key} needs palette custom-sequential or custom-diverging."
    if "steps" in body and (not isinstance(body["steps"], int) or isinstance(body["steps"], bool) or body["steps"] < 2):
        return "steps is a whole number of at least 2."
    for key in ("reversed", "fullRange", "includeTotals"):
        if key in body and not isinstance(body[key], bool):
            return f"{key} must be true or false."
    for key in ("start", "end", "center"):
        if key in body and (not isinstance(body[key], (int, float)) or isinstance(body[key], bool)):
            return f"{key} must be a number."
    return None


def number_text(value):
    """A number as the text Tableau's TString parameters take: 0 for 0.0, 2.5 for 2.5, no exponent for whole numbers."""
    return str(int(value)) if float(value).is_integer() else repr(float(value))


def quantitative_color_changes(body):
    """set-quantitative-color parameters per Edit Colors option, in the order the dialog sends them (one option
    per command: a command naming a custom palette and its colors together keeps only the palette's defaults)."""
    palette = body.get("palette", "automatic")
    if palette in ("custom-sequential", "custom-diverging"):
        # The dialog passes its list item's label as the id; an empty id raises an internal error (live).
        yield {"color-palette-id": palette.replace("-", " ").title(), "special-palette-type": palette}
    elif palette != "automatic":
        yield {"color-palette-id": palette, "special-palette-type": "none"}
    if "startColor" in body:
        yield {"color1": body["startColor"]}
    if "endColor" in body:
        yield {"color2": body["endColor"]}
    if "steps" in body:
        yield {"steps": body["steps"]}
    if "reversed" in body:
        yield {"is-reversed": body["reversed"]}
    if "fullRange" in body:
        yield {"use-full-color-range": body["fullRange"]}
    if "includeTotals" in body:
        yield {"totals-inclusion-value": "include-totals" if body["includeTotals"] else "exclude-totals"}
    for key in ("start", "end", "center"):
        if key in body:
            # The command's start-value, end-value and center-value are TString: Tableau refuses a number.
            yield {f"use-{key}-value": True, f"{key}-value": number_text(body[key])}


def quantitative_color_commands(session, name, body):
    # send-notifications true (what the open dialog sends) launches the Edit Colors dialog (live).
    target = {"visual-id-pres-model": {"worksheet": name}, "encoding-field-vector": [body["field"]],
              "send-notifications": False}
    yield "reset-quantitative-color", target
    for change in quantitative_color_changes(body):
        yield "set-quantitative-color", {**target, **change}


def categorical_palette_commands(session, name, body):
    """Edit Colors > Assign Palette of a discrete field on Color: the dialog's component (get-categorical-color-
    encoding allocates one and returns its id), assign-categorical-color-palette on it, then release-component."""
    encoding = session.command_result("get-categorical-color-encoding", {"worksheet": name, "field-vector": [body["field"]]})
    component = encoding.get("categoricalColorEncoding", {}).get("componentId")
    if component is None:
        raise ValueError(f"{body['field']} has no categorical color encoding on {name}; put it on Color first.")
    offered = {palette["colorPaletteId"] for palette in encoding["categoricalColorEncoding"]["colorPalettes"]}
    if body["palette"] not in offered:
        raise ValueError(f"Tableau offers the palette ids {sorted(offered)}; {body['palette']!r} is not one.")
    try:
        yield "assign-categorical-color-palette", {
            "worksheet": name, "component-id": component, "color-palette-id": body["palette"],
            "reverse-palette-order": body.get("reversed", False), "apply-colors": True}
    finally:
        session.command_result("release-component", {"component-id": component})


ANNOTATION_KINDS = ("mark", "point", "area")


ANNOTATION_FORMATS = (("fill", "saFillColor", "color", None), ("borderColor", "saBorderColor", "color", None),
                      ("borderWidth", "saBorderWidth", "int", None), ("borderStyle", "saBorderStyle", "enum", None))


def annotation_commands(session, name, body):
    """Annotate > Mark / Point / Area at a view pixel: Tableau needs a selection (selection-list), so one mark is
    selected by value first; the text is then set as rich text (create-annotation keeps HTML tags literally)."""
    session.command_result("select-by-value", {
        "worksheet": name, "selection-update-type": "select-replace",
        "dimension-value-selection-models": [{"qualified-field-caption": body["markField"],
                                              "select-values": [body["markValue"]]}]})
    selected = [item for item in session.command_result("get-selection-info", {"worksheet": name})["selectionList"]
                if item["selectionType"] == "tuples"]
    if not selected or not selected[0]["objectIds"]:
        raise ValueError(f"No mark has {body['markField']} = {body['markValue']!r}.")
    before = len(session.command_result("get-annotations", {"worksheet": name}).get("annotationList", []))
    yield "create-annotation", {
        "worksheet": name, "annotate-enum": body["kind"], "target-point": {"x": body["x"], "y": body["y"]},
        "rich-text-content": "x", "selection-list": [{"selectionType": "tuples", "objectIds": selected[0]["objectIds"][:1]}]}
    annotations = session.command_result("get-annotations", {"worksheet": name}).get("annotationList", [])
    if len(annotations) != before + 1:
        raise ValueError("Tableau did not create the annotation.")
    yield "set-annotation-rich-text-by-visual-id", {
        "worksheet": name, "object-ids": [annotations[-1]["annotationId"]], "rich-text-content": body["text"]}
    # The box format is the worksheet's annotation style (Format > Annotations), shared by every annotation.
    for key, attribute, kind, value in ANNOTATION_FORMATS:
        if key in body:
            context = [{"element-instance-id": "", "field-vector": [], "style-element": "elementAnnotation",
                        "style-scope": "fsNone", "style-class": "dcNormal"}]
            yield f"set-sheet-style-{kind}", {"sheet": name, "style-contexts": context, "style-attribute": attribute,
                                              STYLE_VALUE_KEYS[kind]: body[key]}
    yield "clear-selected-marks", {"worksheet": name}  # the mark selected for the annotation would dim the view

def annotation_area_commands(session, name, body):
    worksheet = {"worksheet": name}
    annotations = session.command_result("get-annotations", worksheet).get("annotationList", [])
    annotation = next((a for a in annotations if a["annotationId"] == body["id"]), None)
    if annotation is None or annotation.get("annotateEnum") != "area":
        raise ValueError(f"No area annotation {body['id']} on {name}.")
    yield "update-area-annotation", {
        "visual-id-pres-model": worksheet, "uid": body["id"], "page-number": annotation["pageNumber"],
        "region-rect": {key: body[key] for key in ("x", "y", "w", "h")},
    }
    yield "get-annotations", worksheet


def annotation_area_result(session, name, body, outputs):
    annotation = next((a for a in outputs[-1].get("annotationList", []) if a["annotationId"] == body["id"]), {})
    requested = {key: body[key] for key in ("x", "y", "w", "h")}
    area = annotation.get("areaRect")
    # Conversion through data coordinates can round a rectangle edge by one pixel.
    if not area or any(key not in area or abs(area[key] - value) > 1 for key, value in requested.items()):
        raise ValueError(f"Area annotation {body['id']} on {name} read back {area}; requested {requested}.")
    return {"worksheet": name, "id": body["id"], "area": area}


def member_colors_problem(body):
    """What is wrong with a member colors body, or None."""
    colors = body.get("colors")
    if set(body) - {"field", "colors", "reset"} or not (
            isinstance(body.get("field"), str) and FIELD_REFERENCE.fullmatch(body["field"])):
        return "Expected {field: '[ds].[instance]', colors: [{member | index, color}], reset: true|false}."
    if "reset" in body and not isinstance(body["reset"], bool):
        return "reset must be true or false."
    if not isinstance(colors, list) or not colors:
        return "colors must list at least one {member | index, color}."
    for item in colors:
        if (not isinstance(item, dict) or set(item) - {"member", "index", "color"}
                or ("member" in item) == ("index" in item)
                or not (isinstance(item.get("color"), str) and HEX_COLOR.fullmatch(item["color"]))):
            return "Each color is {member: legend item text, or index: legend position from 0, color: #rrggbb}."
        if "member" in item and not isinstance(item["member"], str):
            return "member is the text of a legend item."
        if "index" in item and (type(item["index"]) is not int or item["index"] < 0):
            return "index is a whole number from 0."
    return None


def member_colors_commands(session, name, body):
    """Edit Colors of a discrete field on Color: the legend's own commands. A legend item is chosen with
    set-selected-legend-items (set-categorical-legend-item-color colors the selected items; its item-index is
    ignored), then colored. Items are legend positions, so date parts and Measure Names work like any field."""
    field = body["field"]
    component = session.command_result("get-categorical-color-encoding", {
        "field-vector": [field], "worksheet": name})["categoricalColorEncoding"]["componentId"]
    legends = session.command_result("get-categorical-legends", {"worksheet": name}).get("categoricalLegends", [])
    legend = next((item for item in legends if field in item.get("legendNames", [])), None)
    if legend is None:
        raise ValueError(f"{field} is not on Color of {name}; its legends are "
                         f"{[item.get('legendNames') for item in legends]}.")
    items = [item["text"] for item in legend["colorLegendItems"]]
    if body.get("reset"):
        yield "reset-categorical-color-map", {"component-id": component, "apply-colors": True, "worksheet": name}
    for item in body["colors"]:
        index = item["index"] if "index" in item else next(
            (position for position, text in enumerate(items) if text == item["member"]), None)
        if index is None or index >= len(items):
            raise ValueError(f"{item.get('member', item.get('index'))!r} is not a legend item; the legend lists {items}.")
        yield "set-selected-legend-items", {"component-id": component, "item-indices": [index], "worksheet": name}
        yield "set-categorical-legend-item-color", {"component-id": component, "color": item["color"],
                                                    "worksheet": name}



# Data pane natives: field properties and defaults, hierarchies, groups, parameters ---------------------------------

PARAMETERS = "Parameters"  # the name of the workbook's parameter datasource
PARAMETER_DATA_TYPES = {"real": "real", "integer": "integer", "string": "cstring", "boolean": "boolean",
                        "date": "date", "datetime": "datetime"}
PARAMETER_DOMAINS = ("any", "list", "range")
FIELD_DATA_TYPES = {"string": "cstring", "integer": "integer", "real": "real", "boolean": "boolean", "date": "date",
                    "datetime": "datetime", "spatial": "spatial", "default": "unknown"}
NUMBER_FORMAT_CODES = {
    "automatic": "auto-format", "number": "custom-number", "currency": "custom-currency",
    "percentage": "custom-percentage", "scientific": "custom-scientific", "custom": "custom",
    "standard-number": "system-number", "standard-currency": "system-currency",
}
NUMBER_UNITS = {"none": "units-none", "thousands": "units-thousands", "millions": "units-millions",
                "billions-english": "units-billions-english", "billions-standard": "units-billions-standard"}
NEGATIVE_FORMATS = ("automatic", "parentheses", "outer-prefix", "outer-suffix", "inner-prefix", "inner-suffix")
# The symbol the Number Format dialog puts in Currency (Custom)'s prefix for a workbook locale (its LCID). The
# dialog's own web page fills it in; the command takes the prefix as typed, so a currency without one renders
# bare numbers.
CURRENCY_SYMBOLS = {1033: "$", 2057: "£", 1031: "€", 1036: "€", 1034: "€", 1040: "€",
                    1041: "¥", 2052: "¥"}
# Default Properties > Sort through tabdoc sort {set-default}. Manual order (sort-by manual) fails natively
# and clear-default-sort leaves the default sort in place, so neither is offered.
SORT_BY = ("alpha", "data-source-order", "field")
# The Data pane menu offers a conversion only away from the field's current state.
OPPOSITE_COMMANDS = {
    "convert-to-dimension": "convert-to-measure", "convert-to-measure": "convert-to-dimension",
    "convert-to-discrete": "convert-to-continuous", "convert-to-continuous": "convert-to-discrete",
    "hide-field": "unhide-field", "unhide-field": "hide-field",
}
# Default Properties > Aggregation, as the Data pane menu's set-default-aggregation items name them.
DEFAULT_AGGREGATIONS = ("sum", "average", "median", "count", "count-d", "min", "max", "std-dev", "std-dev-p",
                        "var", "var-p")
DEFAULT_LCID = 1033  # en_US, for a workbook without a locale attribute


def number_formatting_options(number, lcid):
    """The Number Format dialog's options (its NumberFormattingOptions pres model) for a typed format. A custom
    currency without a prefix gets the workbook locale's symbol, as the dialog does."""
    prefix = number.get("prefix")
    if prefix is None and number["type"] == "currency":
        prefix = CURRENCY_SYMBOLS.get(lcid)
        if prefix is None:
            raise ValueError(f"A currency format needs a prefix for the workbook locale {lcid}: "
                             "numberFormat.prefix is the currency symbol ('' for none).")
    return {
        "formatCode": NUMBER_FORMAT_CODES[number["type"]], "lcid": lcid, "decimalMark": ".",
        "separatorCharacters": ",", "decimalPlaces": number.get("decimals", 2),
        "showSeparator": number.get("thousandsSeparator", True), "formatString": number.get("code", ""),
        "unitsFormat": NUMBER_UNITS[number.get("units", "none")],
        "displayFormatPrefix": prefix or "", "displayFormatSuffix": number.get("suffix", ""),
        "negativeFormat": number.get("negative", "automatic"),
    }


def field_edit_problem(body):
    """What is wrong with a Data pane field edit body beyond its keys' own types, or None."""
    if len(body) < 2:
        return "Give at least one property besides field."
    number = body.get("numberFormat")
    if "numberFormat" in body and (
            set(number) - {"type", "decimals", "thousandsSeparator", "units", "prefix", "suffix", "negative", "code"}
            or number.get("type") not in NUMBER_FORMAT_CODES
            or ("decimals" in number and (not isinstance(number["decimals"], int) or isinstance(number["decimals"], bool)
                                          or not 0 <= number["decimals"] <= 10))
            or ("thousandsSeparator" in number and not isinstance(number["thousandsSeparator"], bool))
            or number.get("units", "none") not in NUMBER_UNITS
            or number.get("negative", "automatic") not in NEGATIVE_FORMATS
            or any(key in number and not is_text(number[key]) for key in ("prefix", "suffix", "code"))
            or (number["type"] == "custom") != ("code" in number)):
        return (f"numberFormat must be {{type {sorted(NUMBER_FORMAT_CODES)}, decimals 0-10, thousandsSeparator, "
                f"units {sorted(NUMBER_UNITS)}, prefix, suffix, negative {list(NEGATIVE_FORMATS)}}}, "
                "code only (and always) with type custom.")
    sort = body.get("defaultSort")
    if "defaultSort" in body and (
            set(sort) - {"sortBy", "direction", "sortField", "aggregation"}
            or sort.get("sortBy") not in SORT_BY or sort.get("direction", "asc") not in ("asc", "desc")
            or (sort.get("sortBy") == "field") != ("sortField" in sort)
            or ("sortField" in sort and parse_bracketed(sort["sortField"]) is None)
            or ("aggregation" in sort and not is_text(sort["aggregation"], False))):
        return ("defaultSort must be {sortBy alpha|data-source-order|field, direction asc|desc, "
                "sortField '[F]' (field only), aggregation}.")
    return None


def field_menu_problem(body):
    """What is wrong with a field menu body beyond its keys' own types, or None."""
    if "item" not in body and not body.get("list"):
        return "Give item (the menu labels, submenu first) or list: true."
    return None


def field_aliases_problem(body):
    """What is wrong with a field aliases body beyond its keys' own types, or None."""
    aliases = body["aliases"]
    if not aliases or not all(isinstance(key, str) and isinstance(value, str) for key, value in aliases.items()):
        return "aliases must map each member to its alias text ('' clears it), at least one."
    return None


def hierarchy_edit_problem(body):
    """What is wrong with a Hierarchy edit body beyond its keys' own types, or None."""
    levels = body.get("levels")
    if levels is not None and (any(parse_bracketed(level) is None for level in levels)
                               or len(set(levels)) != len(levels)):
        return "levels must list each field once as '[Field]', top first ([] removes the hierarchy)."
    if "levels" not in body and "rename" not in body:
        return "Give levels, rename or both."
    return None


def group_edit_problem(body):
    """What is wrong with an Edit Group body beyond its keys' own types, or None."""
    renames, moves = body.get("rename", []), body.get("move", [])
    if (not isinstance(renames, list) or not isinstance(moves, list) or not (renames or moves)
            or any(not isinstance(item, dict) or set(item) != {"from", "to"}
                   or not all(is_text(item[key], False) for key in item) for item in renames)
            or any(not isinstance(item, dict) or set(item) != {"members", "to"}
                   or not isinstance(item["members"], list) or not item["members"]
                   or not all(isinstance(member, str) for member in item["members"])
                   or not (item["to"] is None or is_text(item["to"], False)) for item in moves)):
        return "Expected rename: [{from, to}] and/or move: [{members: [value], to: group | null}], at least one."
    return None


def parameter_edit_problem(body):
    """What is wrong with an Edit Parameter body beyond its keys' own types, or None."""
    if len(body) < 2:
        return "Give at least one property besides parameter."
    return parameter_body_problem(body)


def parameter_create_problem(body):
    """A new parameter starts from a copy of the last parameter's settings."""
    data_type, domain = body["dataType"], body.get("domain")
    if data_type == "boolean":
        if domain is not None or "value" in body or body.get("valueIndex") not in (0, 1):
            return "For a boolean parameter, give only valueIndex (0 true, 1 false) for the domain and value."
        return None
    if domain is None:
        return "domain is required."
    issue = parameter_body_problem(body)
    if issue:
        return issue
    if "value" not in body and "valueIndex" not in body:
        return "Give the initial value."
    try:
        value = parameter_value(data_type, body["value"]) if "value" in body else None
        if domain["type"] == "list":
            members = [parameter_value(data_type, member["value"]) for member in domain.get("members", [])]
            if not members or len(set(members)) != len(members):
                return "A new list parameter needs distinct domain members."
            if "valueIndex" in body:
                return None if body["valueIndex"] < len(members) else "valueIndex is outside domain.members."
            if value not in members:
                return "The initial value must be a domain member."
        elif "valueIndex" in body:
            return "valueIndex is available for list and boolean parameters."
        elif domain["type"] == "range":
            if data_type == "string":
                return "A string parameter does not support a range."
            minimum, maximum = (parameter_value(data_type, domain[key]) if domain.get(key) is not None else None
                                for key in ("min", "max"))
            if (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
                return "The initial value is outside the requested range."
            step, period = domain.get("step"), domain.get("period")
            if data_type in ("date", "datetime"):
                if step is None and period is not None:
                    return "A range period applies only when a step is set."
                if step is not None and (not period or not re.fullmatch(r"[1-9]\d*", step)):
                    return "A date or datetime range step needs a positive whole number and period."
                if step is not None:
                    return command_problem("parameter-edit-step-range-value", {
                        "controller-id": 0, "value-int": int(step), "date-period-type": period})
            elif period is not None:
                return "A numeric range does not take a period."
            elif step is not None and parameter_value(data_type, step) <= 0:
                return "A range step must be positive."
    except (InvalidOperation, ValueError):
        return f"Use valid {data_type} values for the parameter and its domain."
    return None


def parameter_value(data_type, value):
    """Compare typed values rather than locale-independent formatting variants."""
    if data_type == "integer":
        return int(value)
    if data_type == "real":
        number = Decimal(value)
        if not number.is_finite():
            raise ValueError("Expected a finite number.")
        return number
    if data_type == "date":
        return date.fromisoformat(value.strip().strip("#"))
    if data_type == "datetime":
        parsed = datetime.fromisoformat(value.strip().strip("#"))
        if parsed.tzinfo is not None:
            raise ValueError("Expected a local date and time.")
        return parsed
    return value


def parameter_create_body(body):
    """Set defaults explicitly because Tableau copies the last parameter's settings."""
    edits = {"comment": None, "valueField": None, "format": "", **body}
    domain = body.get("domain", {})
    if domain.get("type") == "range":
        edits["domain"] = {"min": None, "max": None, "step": None, **domain}
    # A value string on a list leaves the dialog's old selection. Select the member by index instead.
    if domain.get("type") == "list" and "value" in body:
        data_type = body["dataType"]
        members = [parameter_value(data_type, member["value"]) for member in domain["members"]]
        edits["valueIndex"] = members.index(parameter_value(data_type, edits.pop("value")))
    return edits


def parameter_body_problem(body):
    if "value" in body and "valueIndex" in body:
        return "Pass value or valueIndex, not both."
    domain = body.get("domain")
    if "domain" in body:
        if set(domain) - {"type", "members", "min", "max", "step", "period"} or domain.get("type") not in PARAMETER_DOMAINS:
            return "domain must be {type any|list|range, members, min, max, step, period}."
        members = domain.get("members", [])
        if (not isinstance(members, list) or (members and domain["type"] != "list")
                or any(not isinstance(m, dict) or set(m) - {"value", "alias"} or not is_text(m.get("value"))
                       or not (m.get("alias") is None or is_text(m["alias"])) for m in members)):
            return "domain.members (list only) must be [{value, alias?}]."
        for key in ("min", "max", "step", "period"):
            if key in domain and (domain["type"] != "range" or not (domain[key] is None or is_text(domain[key]))):
                return f"domain.{key} applies to a range and must be a string or null."
    return None


def formatted_text(text):
    """A comment as the dialog's rich text writes it."""
    if not text:
        return "<formatted-text />"
    return "<formatted-text><run>" + xml_escape(text) + "</run></formatted-text>"


def parameter_edit_commands(body):
    """The Edit Parameter dialog's commands for a body, in the dialog's order (controller-id added later)."""
    commands = []
    if "caption" in body:
        commands.append(("parameter-edit-name", {"actual-parameter-display-name": body["caption"]}))
    if "dataType" in body:
        commands.append(("parameter-edit-data-type", {"data-type": PARAMETER_DATA_TYPES[body["dataType"]]}))
    domain = body.get("domain")
    if domain is not None:
        commands.append(("parameter-edit-domain", {"parameter-domain-type": domain["type"]}))
        if domain["type"] == "list" and "members" in domain:
            commands.append(("parameter-clear-list-values", {}))
            for member in domain["members"]:
                commands.append(("parameter-add-value-to-list", {"value-string": member["value"]}))
            for index, member in enumerate(domain["members"]):
                if member.get("alias"):
                    commands.append(("parameter-edit-alias-at-index", {"alias": member["alias"], "uindex": index}))
        for bound in ("min", "max"):
            if bound in domain:
                commands.append((f"parameter-edit-{bound}-range-state", {"is-checked": domain[bound] is not None}))
                if domain[bound] is not None:
                    commands.append((f"parameter-edit-{bound}-range-value", {"value-string": domain[bound]}))
        if "step" in domain:
            commands.append(("parameter-edit-step-range-state", {"is-checked": domain["step"] is not None}))
            if domain["step"] is not None:
                commands.append(("parameter-edit-step-range-value",
                                 {"value-int": int(float(domain["step"])), "date-period-type": domain["period"]}
                                 if domain.get("period") else {"value-string": domain["step"]}))
    if "value" in body:
        commands.append(("parameter-edit-value", {"value-string": body["value"]}))
    if "valueIndex" in body:
        commands.append(("parameter-edit-value-index", {"uindex": body["valueIndex"]}))
    if "format" in body:
        commands.append(("parameter-edit-format", {"format-string": body["format"]}))
    if "valueField" in body:
        commands.append(("parameter-edit-default-value",
                         {} if body["valueField"] is None else {"global-field-name": body["valueField"]}))
    if "comment" in body:
        commands.append(("parameter-edit-comment", {"formatted-text": formatted_text(body["comment"])}))
    return commands


def neutral_file_problem(body):
    """Connect and repoint take a file that exists directly in the configured data directory."""
    return neutral_file(body["file"])[1]


DATASOURCE = "/v0/bridge/datasources/{id}"

READBACK_SHELVES = "Operation; read the shelves back from the worksheet."
WORKSHEET = "/v0/bridge/worksheets/{id}"

PAGE_SETUP_CHECKS = {
    "showTitle": "checkTitle", "showView": "checkView", "showCaption": "checkCaption",
    "showColorLegend": "checkColorLegend", "showShapeLegend": "checkShapeLegend",
    "showSizeLegend": "checkSizeLegend", "showMapLegend": "checkMapLegend",
    "repeatHeadersLegends": "checkPerPageHeaders", "breakPageOnPane": "checkSmartBreaks",
    "centerHorizontally": "checkCenterH", "centerVertically": "checkCenterV",
}
PAGE_SETUP_CHOICES = {
    "pageOrientationOption": {"printer": "radioUsePrinter", "portrait": "radioPortrait", "landscape": "radioLandscape"},
    "pageLegendLayout": {"right-vertical": "radioLegendRV", "right-horizontal": "radioLegendRH",
                         "bottom-vertical": "radioLegendBV", "bottom-horizontal": "radioLegendBH"},
}


def page_setup_controls(body):
    return {PAGE_SETUP_CHECKS[key] if key in PAGE_SETUP_CHECKS else PAGE_SETUP_CHOICES[key][value]:
            value if key in PAGE_SETUP_CHECKS else True for key, value in body.items()}

def create_sheet_op(command, kind, noun):
    def commands(session, name, body):
        if any(item[0] == body["name"] for item in session.sheet_inventory()):
            raise ValueError(f"A sheet named {body['name']!r} already exists.")
        yield command, {"new-sheet": body["name"], "insert-at-end": body.get("atEnd", False)}

    def result(session, name, body, outputs):
        sheet = next((item for item in session.sheet_inventory() if item[0] == body["name"] and item[2] == kind), None)
        if sheet is None:
            raise ValueError(f"Tableau did not create the {noun} named {body['name']!r}.")
        return {"sheet": sheet[0], "id": str(sheet[1])}

    return Op(f"/v0/bridge/workbook:{command}", f"native-{command}", f"tabdoc:{command}",
              f"Create a named {noun}; atEnd places its tab last.", "Operation; result holds the tab name and id.",
              "workbook", {"name": Arg("text", True), "atEnd": Arg("bool")}, commands, result=result)


def rename_sheet_commands(session, name, body):
    new = body["name"]
    if new != name:
        if any(item[0] == new for item in session.sheet_inventory()):
            raise ValueError(f"A sheet named {new!r} already exists.")
        yield "rename-sheet", {"sheet": name, "new-sheet": new}


def rename_sheet_result(session, name, body, outputs):
    if not any(item[0] == body["name"] for item in session.sheet_inventory()):
        raise ValueError(f"Tableau did not rename {name!r} to {body['name']!r}.")
    return {"sheet": body["name"]}


def activate_sheet_result(session, name, body, outputs):
    if session.active_sheet() != name:
        raise ValueError(f"Tableau did not activate {name!r}.")
    return {"sheet": name}


def require_sheet_kind(session, name, *kinds):
    if not any(item[0] == name and item[2] in kinds for item in session.sheet_inventory()):
        raise ValueError(f"{name!r} is not an existing {' or '.join(kinds)} tab.")


def dashboard_sheet_commands(session, name, body):
    require_sheet_kind(session, name, "dashboards")
    require_sheet_kind(session, body["worksheet"], "worksheets")
    yield "add-sheet-to-dashboard", {
        "dashboard": name, "worksheet": body["worksheet"], "add-as-floating": body.get("floating", False),
    }


def dashboard_object_commands(session, name, body):
    require_sheet_kind(session, name, "dashboards")
    kind = body["kind"]
    yield "add-object-to-dashboard", {
        "dashboard": name, "zone-type": {"blank": "empty", "text": "text"}.get(kind, "layout-flow"),
        "is-horizontal": kind == "horizontal", "add-as-floating": body.get("floating", False),
    }


def dashboard_zone_result(session, name, body, outputs):
    zone = outputs[0].get("zoneId")
    if type(zone) is not int:
        raise ValueError("Tableau did not return the new dashboard zone ID.")
    return {"dashboard": name, "zoneId": zone}


def read_dashboard(session, name, *, story=False):
    document, _ = session.workbook_document()
    dashboard = next((node for node in document.getElementsByTagName("dashboard")
                      if node.getAttribute("name") == name and
                      (node.getAttribute("type") == "storyboard") == story), None)
    if dashboard is None:
        raise ValueError(f"No {'story' if story else 'dashboard'} named {name!r}.")
    return dashboard


BOARD_DIMENSIONS = {"width": "min-width", "height": "min-height",
                    "maxWidth": "max-width", "maxHeight": "max-height"}


def board_size_problem(body):
    mode = body.get("mode", "fixed")
    dimensions = set(body) & BOARD_DIMENSIONS.keys()
    required = {"automatic": set(), "fixed": {"width", "height"}, "range": set(BOARD_DIMENSIONS)}[mode]
    if dimensions != required:
        return f"{mode} sizing requires {', '.join(sorted(required)) or 'no dimensions'}."
    if any(not 0 < body[key] <= 2147483647 for key in dimensions):
        return "Dimensions must be positive 32-bit integers."
    if mode == "range" and (body["maxWidth"] < body["width"] or body["maxHeight"] < body["height"]):
        return "Maximum dimensions must be at least the minimum dimensions."
    return None


def board_size_parameters(body):
    mode = body.get("mode", "fixed")
    width, height = body.get("width", 0), body.get("height", 0)
    return mode, {"min-width": width, "min-height": height,
                  "max-width": body.get("maxWidth", width), "max-height": body.get("maxHeight", height)}


def board_size_op(*, story=False):
    name = "story" if story else "dashboard"
    command = "set-dashboard-sizing" if story else "set-dashboard-sizing-with-validation"
    args = {"width": Arg("int"), "height": Arg("int")}
    if not story:
        args.update(mode=Arg("enum", True, ("automatic", "fixed", "range")),
                    maxWidth=Arg("int"), maxHeight=Arg("int"))

    def commands(session, sheet, body):
        require_sheet_kind(session, sheet, "storyboards" if story else "dashboards")
        mode, dimensions = board_size_parameters(body)
        settings = {} if story else {"dashboard-sizing-mode": mode, "dashboard-sizing-dimension": {
            "automatic": "no", "fixed": "fixedwidth", "range": "mins",
        }[mode]}
        yield command, {"dashboard": sheet, **dimensions, **settings}

    def result(session, sheet, body, outputs):
        mode, dimensions = board_size_parameters(body)
        sizes = read_dashboard(session, sheet, story=story).getElementsByTagName("size")
        if not sizes:
            raise ValueError(f"Tableau did not save a size for {sheet!r}.")
        size = sizes[0]
        if (size.getAttribute("sizing-mode") or "fixed") != mode:
            raise ValueError(f"Tableau did not retain {mode} sizing for {sheet!r}.")
        verified = {key: int(size.getAttribute(attribute.replace("-", "")) or 0)
                    for key, attribute in BOARD_DIMENSIONS.items()}
        if mode != "automatic" and any(verified[key] != dimensions[attribute]
                                         for key, attribute in BOARD_DIMENSIONS.items()):
            raise ValueError(f"Tableau read back unexpected dimensions for {sheet!r}: {verified}.")
        return {name: sheet, "mode": mode, **(verified if mode != "automatic" else {})}

    return Op(
        f"/v0/bridge/sheets/{{id}}:{name}SizeNative", f"setNative{name.title()}Size", f"tabdoc:{command}",
        f"Set the {name}'s size in pixels.", "Operation and the verified size.", "sheet",
        args, commands, check=board_size_problem, result=result)


def dashboard_zone(session, name, zone_id):
    # The first zone tree is the default layout. Device layouts can reuse its IDs.
    zones = read_dashboard(session, name).getElementsByTagName("zones")[0]
    zone = next((node for node in zones.getElementsByTagName("zone")
                 if node.getAttribute("id") == str(zone_id)), None)
    if zone is None:
        raise ValueError(f"No zone {zone_id} on {name!r}.")
    return zone


def dashboard_text_commands(session, name, body):
    zone = dashboard_zone(session, name, body["id"])
    if zone.getAttribute("type-v2") not in ("text", "title"):
        raise ValueError(f"Dashboard zone {body['id']} is not a text object or title.")
    yield "set-zone-rich-text", {
        "dashboard": name, "zone-id": body["id"], "rich-text-content": rich_html(body["content"]),
    }


def dashboard_text_result(session, name, body, outputs):
    zone = dashboard_zone(session, name, body["id"])
    rich = (read_dashboard(session, name).getElementsByTagName("title") if zone.getAttribute("type-v2") == "title"
            else zone.getElementsByTagName("formatted-text"))
    if not rich:
        raise ValueError(f"Tableau did not save text for zone {body['id']}.")
    check_saved_text(rich, body["content"], f"text for zone {body['id']}")
    return {"dashboard": name, "zoneId": body["id"], "textXml": rich[0].toxml()}


def dashboard_move_commands(session, name, body):
    zone = dashboard_zone(session, name, body["id"])
    if zone.parentNode.tagName != "zones" or zone.getAttribute("type-v2") in (
            "layout-basic", "layout-flow", "layout-z-index"):
        raise ValueError("Only floating zones can be positioned in pixels. Tableau positions tiled zones itself.")
    yield "move-and-resize-zones", {"dashboard": name, "zone-position-and-size-update-list": [
        {"zoneId": body["id"], **{key: body[key] for key in ("x", "y", "w", "h")}},
    ]}


def dashboard_move_result(session, name, body, outputs):
    zone = dashboard_zone(session, name, body["id"])
    size = session.command_result("get-dashboard-sizing", {"dashboard": name})["dashboardSizePresModel"]
    bounds = {key: round(int(zone.getAttribute(key)) * size["w" if key in ("x", "w") else "h"] / 100000)
              for key in ("x", "y", "w", "h")}
    requested = {key: body[key] for key in bounds}
    if bounds != requested:
        raise ValueError(f"Dashboard zone {body['id']} read back {bounds}; requested {requested} pixels.")
    return {"dashboard": name, "zoneId": body["id"], "bounds": bounds}


def story_points(session, name):
    return {int(node.getAttribute("id")): node for node in
            read_dashboard(session, name, story=True).getElementsByTagName("story-point")}


def story_add_point_commands(session, name, body):
    before = story_points(session, name)
    yield "new-blank-story-point", {"storyboard": name}
    added = set(story_points(session, name)) - set(before)
    if len(added) != 1:
        raise ValueError("Tableau did not add exactly one story point.")


def story_add_point_result(session, name, body, outputs):
    point = read_dashboard(session, name, story=True).getElementsByTagName("flipboard")[0].getAttribute("active-id")
    return {"story": name, "id": int(point)}


def story_point_commands(session, name, body):
    if body["id"] not in story_points(session, name):
        raise ValueError(f"No story point {body['id']} on {name!r}.")
    if "sheet" in body:
        require_sheet_kind(session, body["sheet"], "worksheets", "dashboards")
    point = {"storyboard": name, "story-point-id": body["id"]}
    if "sheet" in body:
        yield "replace-story-point", {**point, "story-point-base": body["sheet"]}
    if "caption" in body:
        yield "edit-story-point-caption", {**point, "story-point-caption": body["caption"]}
    if body.get("activate"):
        yield "set-active-story-point", point


def story_point_result(session, name, body, outputs):
    point = story_points(session, name).get(body["id"])
    if point is None:
        raise ValueError(f"Story point {body['id']} was not found on readback.")
    for key, attribute in (("sheet", "captured-sheet"), ("caption", "caption")):
        if key in body and point.getAttribute(attribute) != body[key]:
            raise ValueError(f"Story point {body['id']} did not retain its requested {key}.")
    if body.get("activate") and point.parentNode.parentNode.getAttribute("active-id") != str(body["id"]):
        raise ValueError(f"Tableau did not activate story point {body['id']}.")
    return {"story": name, "id": body["id"]}


FIT_LEVELS = {"standard": 100, "fit-width": -2, "fit-height": -3, "entire-view": -1}
TREND_LINE_MODELS = ("linear", "polynomial", "log", "exp", "power")


def trend_line_result(session, name, body, outputs):
    lines = worksheet_node(session, name).getElementsByTagName("trendline")
    models = sorted({line.getAttribute("fit") for line in lines if line.getAttribute("enabled") != "false"})
    expected = [body.get("model", "linear")] if body.get("show", True) else []
    if models != expected:
        raise ValueError(f"Tableau returned active trend line models {models}; expected {expected}.")
    return {"worksheet": name, "show": bool(models), "model": models[0] if models else None}


def mark_text_op(command, suffix, description, tag, extra_args=None, options=None):
    def commands(session, name, body):
        yield command, {"worksheet": name, "pane-spec": body["pane"],
                        "rich-text-content": rich_html(body["content"]), **(options(body) if options else {})}

    def result(session, name, body, outputs):
        panes = worksheet_node(session, name).getElementsByTagName("pane")
        nodes = [text.toxml() for pane in panes
                 if not body["pane"] or pane.getAttribute("id") == str(body["pane"])
                 for text in pane.getElementsByTagName(tag)]
        if not nodes:
            raise ValueError(f"Tableau did not save {tag} on {name!r}.")
        check_saved_text(
            [text for pane in panes if not body["pane"] or pane.getAttribute("id") == str(body["pane"])
             for text in pane.getElementsByTagName(tag)], body["content"], tag)
        return {"worksheet": name, "pane": body["pane"], "textXml": nodes}

    return Op(WORKSHEET + ":" + suffix, "setNative" + suffix[0].upper() + suffix[1:], "tabdoc:" + command,
              description, "Operation; result.textXml is the text Tableau saved.", "worksheet",
              {"content": Arg("text", True), "pane": Arg("int", True), **(extra_args or {})},
              commands, result=result)


def tooltip_options(body):
    return {"tooltip-options": {"tooltipMode": body.get("mode", "sticky"),
                                "showButtons": body.get("showButtons", True),
                                "selectionRelaxation": ("selection-relaxation-allow" if body.get("allowSelection", True)
                                                        else "selection-relaxation-disallow")}}


def workbook_history_op(command):
    return Op(f"/v0/bridge/workbook:{command}Native", f"runNativeWorkbook{command.title()}", f"tabdoc:{command}",
              f"Workbook Edit > {command.title()}; optionally go to a specific undo position.",
              "Operation; result.position is the current undo position.", "workbook", {"position": Arg("int")},
              lambda session, name, body: iter([(command, {"undo-position": body["position"]}
                                                if "position" in body else {})]),
              result=lambda session, name, body, outputs: {
                  "position": session.command_result("get-undo-position", {})["undoPosition"],
              })


def presentation_mode(session):
    return session.command_result("get-is-presentation-mode", {}, namespace="tabui")["isPresentationMode"]


def presentation_commands(session, name, body):
    if presentation_mode(session) != body["enabled"]:
        yield "presentation-mode", {}


def presentation_result(session, name, body, outputs):
    enabled = presentation_mode(session)
    if enabled != body["enabled"]:
        raise ValueError(f"Tableau presentation mode remains {enabled}.")
    return {"enabled": enabled}


def worksheet_node(session, name):
    document, _ = session.workbook_document()
    sheet = next((node for node in document.getElementsByTagName("worksheet")
                  if node.getAttribute("name") == name), None)
    if sheet is None:
        raise ValueError(f"No worksheet {name!r} on readback.")
    return sheet


def forecast_enabled(sheet):
    return any(node.getAttribute("enabled") == "true"
               for node in sheet.getElementsByTagName("forecast-specification"))


def forecast_signature(session, name, body):
    sheet = worksheet_node(session, name)
    specification = tuple(node.toxml() for node in sheet.getElementsByTagName("forecast-specification"))
    columns = tuple(node.toxml() for node in sheet.getElementsByTagName("column-instance")
                    if node.hasAttribute("forecast-column-type"))
    return specification, columns


def forecast_commands(session, name, body):
    if forecast_enabled(worksheet_node(session, name)) != body["enabled"]:
        yield "forecast-toggle", {}


def forecast_result(session, name, body, outputs):
    if outputs:
        session.settle_render()
    sheet = worksheet_node(session, name)
    enabled = forecast_enabled(sheet)
    if enabled != body["enabled"]:
        raise ValueError(f"Tableau kept the forecast {'enabled' if enabled else 'disabled'} on {name!r}.")
    if enabled and not any(node.getAttribute("forecast-column-type") == "forecast-value"
                           for node in sheet.getElementsByTagName("column-instance")):
        raise ValueError(f"Tableau generated no forecast values on {name!r}. Check the worksheet's forecast eligibility.")
    return {"worksheet": name, "enabled": enabled}


TOTAL_AXES = {"row": ("rows", "show-row-totals"), "column": ("cols", "show-col-totals")}


def worksheet_totals(session, name):
    table = worksheet_node(session, name).getElementsByTagName("table")[0]
    return {key: any(node.getAttribute("total") == "true" for node in table.getElementsByTagName(xml_name))
            for key, (xml_name, _) in TOTAL_AXES.items()}


def worksheet_totals_commands(session, name, body):
    for key, (_, command) in TOTAL_AXES.items():
        if key in body and worksheet_totals(session, name)[key] != body[key]:
            yield command, {"worksheet": name}


def worksheet_totals_result(session, name, body, outputs):
    actual = worksheet_totals(session, name)
    if any(actual[key] != value for key, value in body.items()):
        raise ValueError(f"Tableau left grand totals at {actual}; requested {body}.")
    return {"worksheet": name, **actual}


def worksheet_aggregates(session, name):
    aggregation = worksheet_node(session, name).getElementsByTagName("aggregation")
    return not aggregation or aggregation[0].getAttribute("value") != "false"


def worksheet_aggregate_commands(session, name, body):
    if worksheet_aggregates(session, name) != body["enabled"]:
        yield "aggregate-measures", {}


def worksheet_aggregate_result(session, name, body, outputs):
    enabled = worksheet_aggregates(session, name)
    if enabled != body["enabled"]:
        raise ValueError(f"Tableau left Aggregate Measures set to {enabled}.")
    return {"worksheet": name, "enabled": enabled}


AUTO_UPDATE_LABEL = "Auto Update Worksheet"


def worksheet_updates_paused(session):
    from tableau_desktop_ui import AUTO_UPDATE_WORKSHEET
    # The same item in the Worksheet menu keeps stale state until that menu opens. Read the toolbar dropdown.
    return not session.desktop_ui().action_checked(AUTO_UPDATE_WORKSHEET, AUTO_UPDATE_LABEL, "")


def worksheet_updates_commands(session, name, body):
    from tableau_desktop_ui import AUTO_UPDATE_WORKSHEET, RUN_UPDATE_WORKSHEET
    if session.active_sheet() != name:
        raise ValueError(f"Activate {name!r} with sheet activate before changing its automatic updates.")
    paused = worksheet_updates_paused(session)
    action = body["action"]
    if action == "refresh":
        yield "menu-action", {"command": RUN_UPDATE_WORKSHEET, "menu": "Run Update", "label": "Update Worksheet"}
    else:
        wanted = action == "pause"
        if paused == wanted:
            return
        yield "menu-action", {"command": AUTO_UPDATE_WORKSHEET, "menu": "Auto Updates", "label": AUTO_UPDATE_LABEL}
        paused = wanted
    session.settle_render()
    if worksheet_updates_paused(session) != paused:
        raise ValueError(f"Tableau did not leave auto updates paused={paused} on {name!r}.")


def worksheet_updates_result(session, name, body, outputs):
    return {"worksheet": name, "paused": worksheet_updates_paused(session)}


def worksheet_mark_size_result(session, name, body, outputs):
    panes = worksheet_node(session, name).getElementsByTagName("pane")
    selected = [pane for pane in panes if not body["pane"] or pane.getAttribute("id") == str(body["pane"])]
    values = []
    for pane in selected:
        sizes = [node.getAttribute("value") for rule in pane.getElementsByTagName("style-rule")
                 if rule.getAttribute("element") == "mark" for node in rule.getElementsByTagName("format")
                 if node.getAttribute("attr") == "size"]
        values.append(float(sizes[-1]) if sizes else 1.0)
    if not values or any(abs(size - body["scale"]) > 0.000001 for size in values):
        raise ValueError(f"Tableau read back mark sizes {values}; requested {body['scale']}.")
    return {"worksheet": name, "scale": body["scale"], "pane": body["pane"]}


def mark_border_commands(session, name, body):
    value = body["color"]
    rgb = tuple(int(value[index:index + 2], 16) for index in (1, 3, 5)) if value else (255, 255, 255)
    yield "change-border", {"is-auto": False, "is-none": value is None, "color": "rgb(%d,%d,%d)" % rgb}


def mark_border_result(session, name, body, outputs):
    expected = body["color"]
    borders = [dict((node.getAttribute("attr"), node.getAttribute("value"))
                    for node in rule.getElementsByTagName("format"))
               for rule in worksheet_node(session, name).getElementsByTagName("style-rule")
               if rule.getAttribute("element") == "mark"]
    if not any(border.get("has-stroke") == ("true" if expected else "false") and
               (expected is None or border.get("stroke-color", "").lower() == expected.lower())
               for border in borders):
        raise ValueError("The active Marks card did not retain the requested border.")
    return {"worksheet": name, "color": expected}


def worksheet_fit_result(session, name, body, outputs):
    document, _ = session.workbook_document()
    window = next((node for node in document.getElementsByTagName("window")
                   if node.getAttribute("class") == "worksheet" and node.getAttribute("name") == name), None)
    if window is None:
        raise ValueError(f"No window for worksheet {name!r} on readback.")
    zoom = window.getElementsByTagName("zoom")
    fit = zoom[0].getAttribute("type") if zoom else "standard"
    if fit != body["mode"]:
        raise ValueError(f"Worksheet {name!r} read back fit {fit!r}; requested {body['mode']!r}.")
    return {"worksheet": name, "mode": fit}


CELL_SIZE_DIRECTIONS = ("bigger", "smaller", "wider", "narrower", "taller", "shorter")


def worksheet_cell_size_result(session, name, body, outputs):
    formats = worksheet_node(session, name).getElementsByTagName("format")
    sizes = {node.getAttribute("attr"): int(node.getAttribute("value")) for node in formats
             if node.getAttribute("attr") in ("cell-w", "cell-h")}
    return {"worksheet": name, "width": sizes.get("cell-w"), "height": sizes.get("cell-h")}

PARAMETER_PROPERTIES = {
    "domain": Arg("object"), "value": Arg("string"), "valueIndex": Arg("int"), "format": Arg("string"),
    "valueField": Arg("string", nullable=True), "comment": Arg("string", nullable=True),
}

DEFAULT_MAP_TOOLS = {"pan-map": "1", "rectangular-selection": "2", "radial-selection": "4",
                     "lasso-selection": "8", "area-zoom": "16"}

ACTION_ACTIVATIONS = {"select": "on-select", "hover": "on-hover", "menu": "explicitly"}
ACTION_PROPERTIES = {
    "kind": Arg("enum", True, ("go-to-sheet", "filter", "highlight")), "caption": Arg("text", True),
    "sourceSheet": Arg("text"), "sourceDashboard": Arg("text"), "excludeSourceSheets": Arg("texts"),
    "target": Arg("text", True), "activation": Arg("enum", False, tuple(ACTION_ACTIVATIONS)),
    "clearSelection": Arg("enum", False, ("show-all", "do-nothing", "exclude-all")), "singleSelect": Arg("bool"),
    "excludeTargetSheets": Arg("texts"), "fields": Arg("texts"), "datasource": Arg("text"),
    "sourceFieldsByName": Arg("bool"), "highlightBy": Arg("enum", False, ("all-fields", "dates-and-times")),
}
ACTION_COMMON_KEYS = {"id", "kind", "caption", "sourceSheet", "sourceDashboard", "excludeSourceSheets", "target",
                      "activation"}
ACTION_KIND_KEYS = {
    "go-to-sheet": {"singleSelect"},
    "filter": {"clearSelection", "singleSelect", "excludeTargetSheets", "fields", "datasource", "sourceFieldsByName"},
    "highlight": {"clearSelection", "excludeTargetSheets", "fields", "highlightBy"},
}


def action_problem(body):
    kind = body["kind"]
    extra = set(body) - ACTION_COMMON_KEYS - ACTION_KIND_KEYS[kind]
    if extra:
        return f"A {kind} action does not take {', '.join(sorted(extra))}."
    if "sourceSheet" not in body and "sourceDashboard" not in body:
        return "Give sourceSheet, sourceDashboard or both."
    if body.get("excludeSourceSheets") and "sourceDashboard" not in body:
        return "excludeSourceSheets applies to a dashboard source."
    if kind == "filter":
        if ("fields" in body) != ("datasource" in body) or ("sourceFieldsByName" in body and "fields" not in body):
            return "A filter by selected fields needs fields and their datasource."
        if "fields" in body and (not body["fields"] or any(parse_bracketed(field) is None for field in body["fields"])):
            return "Filter fields must list bracketed column names such as '[Region]'."
    if kind == "highlight" and body.get("clearSelection") == "exclude-all":
        return "A highlight action clears to show-all or do-nothing."
    if kind == "highlight" and "fields" in body and "highlightBy" in body:
        return "Choose highlight fields or highlightBy."
    return None


def action_list(values):
    """Comma-separated values of a Tableau script argument, with commas and backslashes escaped."""
    return ",".join(value.replace("\\", "\\\\").replace(",", "\\,") for value in values)


def filter_action_link(body):
    """Build Tableau's tsl field mapping for a selected-fields filter."""
    target = quote(body["target"], safe="")
    clauses = []
    for column in body["fields"]:
        locator = f"[{escape_bracket(body['datasource'])}].{column}"
        source = (column if body.get("sourceFieldsByName") else locator) + "~na"
        target_field = quote(locator + "~s0", safe="")
        clauses.append(f"{target_field}=<{source.replace('<', '<<').replace('>', '>>')}>")
    return {"caption": body["caption"], "urlString": f"tsl:{target}?{'&'.join(clauses)}", "delimiter": ",",
            "escapeString": "\\", "shouldUrlEscape": True, "allowMultiSelect": True, "allowNull": True,
            "urlActionTargetType": "default-zone-or-browser", "zoneId": 0}


def native_action_spec(body):
    """Compose ActionSpecificationPresModel for Tableau's add-action or update-action."""
    kind = body["kind"]
    clear = body.get("clearSelection", "show-all")
    spec = {
        "fn": body.get("id", ""), "caption": body["caption"],
        "activation": ACTION_ACTIVATIONS[body.get("activation", "select")],
        "isLink": kind == "filter" and "fields" in body,
        "isAutoClear": kind != "go-to-sheet" and clear != "do-nothing", "isEnabled": True,
        "actionSource": {"sourceType": "sheet", "datasource": "", "worksheet": body.get("sourceSheet", ""),
                         "dashboard": body.get("sourceDashboard", ""), "excludeSheets": body.get("excludeSourceSheets", [])},
        "runOnSingleSelectIsVisible": False, "runOnSingleSelectIsChecked": False,
    }
    if kind == "go-to-sheet":
        namespace, command = "tabdoc", "goto-sheet"
        lookup = {"sheet": body["target"]}
    else:
        namespace, command = "tsc", "tsl-filter" if kind == "filter" else "brush"
        lookup = {"target": body["target"]}
        if body.get("excludeTargetSheets"):
            join = ",".join if kind == "filter" else action_list
            lookup["exclude"] = join(body["excludeTargetSheets"])
        if kind == "filter":
            if clear == "exclude-all":
                lookup["on-empty"] = "none"
            if spec["isLink"]:
                spec["linkSpecification"] = filter_action_link(body)
            else:
                lookup["special-fields"] = "all"
        elif body.get("fields"):
            lookup["field-captions"] = action_list(body["fields"])
        else:
            lookup["special-fields"] = "date-time" if body.get("highlightBy") == "dates-and-times" else "all"
    if body.get("singleSelect"):
        lookup["single-select"] = ""
    spec["scriptDescription"] = {"commandNamespace": namespace, "commandName": command, "lookupTable": lookup}
    return spec


def delete_action_commands(session, name, body):
    if body["id"] not in session.action_names():
        raise ValueError(f"No action named {body['id']!r}.")
    yield "remove-actions", {"action-ids": [body["id"]]}
    yield "commit-action-changes", {}


def delete_action_result(session, name, body, outputs):
    if body["id"] in session.action_names():
        raise ValueError(f"Tableau still has action {body['id']!r} after deletion.")
    return {"id": body["id"]}

def mark_label_move_problem(body):
    for key in ("from", "to"):
        point = body[key]
        if set(point) != {"x", "y"} or any(type(point[axis]) is not int or point[axis] < 0 for axis in ("x", "y")):
            return f"{key} must be a scene point {{x, y}} with nonnegative integers."
    if body["from"] == body["to"]:
        return "The source and destination must differ."
    return None


NATIVE_OPERATIONS = {
    "move-mark-label": Op(
        WORKSHEET + ":moveMarkLabel", "moveNativeMarkLabel", "qt:move-mark-label",
        "Move a rendered label from one worksheet scene point to another. Points are scene pixels. "
        "An optional tupleId must match the label at the source. Use a private session.",
        "Operation with the verified label tuple and bounds.", "worksheet",
        {"from": Arg("object", True), "to": Arg("object", True), "tupleId": Arg("int")},
        check=mark_label_move_problem, handler="move_mark_label",
        undo_signature=lambda session, name, body: session.mark_label_signature(name)),
    "forecast": Op(
        WORKSHEET + ":forecastNative", "setNativeWorksheetForecast", "tabdoc:forecast-toggle",
        "Enable or disable Analysis > Forecast > Show Forecast on an eligible worksheet.",
        "Operation; result.enabled is the verified forecast state.", "worksheet",
        {"enabled": Arg("bool", True)}, forecast_commands, result=forecast_result, shown=lambda body: True,
        settle=True, undo_signature=forecast_signature),
    "map-default-tool": Op(
        WORKSHEET + ":defaultMapTool", "setNativeDefaultMapTool", "tableau:set-default-map-tool",
        "Set the default selection tool on a map worksheet or its dashboard viewpoint.",
        "Operation with the verified selection tool.", "worksheet",
        {"tool": Arg("enum", True, tuple(DEFAULT_MAP_TOOLS)), "dashboard": Arg("text")},
        handler="worksheet_default_map_tool"),
    "workbook-presentation": Op(
        "/v0/bridge/workbook:presentationNative", "setNativeWorkbookPresentation", "tabui:presentation-mode",
        "Enter or leave Tableau Desktop presentation mode in a private session.",
        "Operation; result.enabled is the verified presentation mode.", "workbook", {"enabled": Arg("bool", True)},
        presentation_commands, result=presentation_result),
    "workbook-undo": workbook_history_op("undo"),
    "workbook-redo": workbook_history_op("redo"),
    "trend-line": Op(
        WORKSHEET + ":trendLineNative", "setNativeWorksheetTrendLine", "tabdoc:add-or-replace-trend-lines",
        "Show or hide a trend line for two continuous measures. Pass qualified x and y field instances.",
        "Operation; result reads back the active trend line model.", "worksheet",
        {"x": Arg("field", True), "y": Arg("field", True), "show": Arg("bool"),
         "model": Arg("enum", False, TREND_LINE_MODELS)},
        lambda session, name, body: iter([("add-or-replace-trend-lines", {
            "worksheet": name, "field-vector": [body["x"], body["y"]],
            "fit-type": body.get("model", "linear"), "state": body.get("show", True)})]),
        result=trend_line_result, shown=lambda body: True),
    "mark-label-text": mark_text_op(
        "set-mark-label-rich-text", "markLabelText", "Set the Marks card's label HTML; pane 0 means All.",
        "customized-label"),
    "mark-tooltip-text": mark_text_op(
        "set-custom-tooltip-rich-text", "markTooltipText",
        "Set the Marks card's tooltip HTML. Defaults to sticky with buttons and selection enabled.",
        "customized-tooltip", {"mode": Arg("enum", False, ("none", "sticky", "smooth")),
                               "showButtons": Arg("bool"), "allowSelection": Arg("bool")}, tooltip_options),
    "create-action": Op(
        "/v0/bridge/actions:create", "createNativeAction", "tabdoc:add-action",
        "Create a Go to Sheet, Filter or Highlight action with its source, target and settings.",
        "Operation with the new action's internal id and caption.", "workbook", ACTION_PROPERTIES,
        check=action_problem, handler="create_native_action"),
    "edit-action": Op(
        "/v0/bridge/actions:edit", "editNativeAction", "tabdoc:update-action",
        "Replace the settings of a Go to Sheet, Filter or Highlight action, keeping its internal id.",
        "Operation with the action's internal id and caption.", "workbook", {"id": Arg("text", True), **ACTION_PROPERTIES},
        check=action_problem, handler="edit_native_action"),
    "delete-action": Op(
        "/v0/bridge/actions:delete", "deleteNativeAction", "tabdoc:remove-actions", "Delete the action named by its id.",
        "Operation with the deleted id.", "workbook", {"id": Arg("text", True)},
        delete_action_commands, result=delete_action_result),
    "create-worksheet": create_sheet_op("new-worksheet", "worksheets", "worksheet"),
    "create-dashboard": create_sheet_op("new-dashboard", "dashboards", "dashboard"),
    "create-story": create_sheet_op("new-storyboard", "storyboards", "story"),
    "dashboard-size": board_size_op(),
    "story-size": board_size_op(story=True),
    "rename-sheet": Op(
        "/v0/bridge/sheets/{id}:renameNative", "renameNativeSheet", "tabdoc:rename-sheet",
        "Rename a worksheet, dashboard or story. Pass the existing tab with --sheet.",
        "Operation; result.sheet is the verified name.", "sheet", {"name": Arg("text", True)},
        rename_sheet_commands, result=rename_sheet_result),
    "activate-sheet": Op(
        "/v0/bridge/sheets/{id}:activateNative", "activateNativeSheet", "tabdoc:goto-sheet",
        "Activate a worksheet, dashboard or story by tab name.",
        "Operation; result.sheet is the active tab.", "sheet", {},
        lambda session, name, body: iter([("goto-sheet", {"sheet": name})]), result=activate_sheet_result),
    "worksheet-updates": Op(
        WORKSHEET + ":updates", "setNativeWorksheetUpdates", "tabdoc:auto-update",
        "Pause or resume automatic queries on a worksheet, or run its pending updates now. "
        "Body {action: pause|resume|refresh}. Reads Auto Update Worksheet and toggles only when needed. "
        "Refresh keeps the previous pause setting. The worksheet must be active in a private session "
        "with the English Tableau interface.",
        "Operation; result {worksheet, paused}.", "worksheet",
        {"action": Arg("enum", True, ("pause", "resume", "refresh"))},
        worksheet_updates_commands, result=worksheet_updates_result, settle=True),
    "worksheet-fit": Op(
        WORKSHEET + ":fitNative", "setNativeWorksheetFit", "tabdoc:zoom-level",
        "Set the worksheet toolbar's view fit.", "Operation; result.mode is the verified fit.",
        "worksheet", {"mode": Arg("enum", True, tuple(FIT_LEVELS))},
        lambda session, name, body: iter([("zoom-level", {"worksheet": name, "zoom-level": FIT_LEVELS[body["mode"]]})]),
        result=worksheet_fit_result, shown=lambda body: True),
    "worksheet-cell-size": Op(
        WORKSHEET + ":cellSizeNative", "resizeNativeWorksheetCells", "tabdoc:cell-size",
        "Run one step of Format > Cell Size on a worksheet.",
        "Operation; result.width and result.height report the stored sizes, or null when automatic.",
        "worksheet", {"direction": Arg("enum", True, CELL_SIZE_DIRECTIONS)},
        lambda session, name, body: iter([("cell-size", {"cell-size-change": body["direction"]})]),
        result=worksheet_cell_size_result, shown=lambda body: True),
    "worksheet-totals": Op(
        WORKSHEET + ":totalsNative", "setNativeWorksheetTotals", "tabdoc:show-row-totals",
        "Show or hide a bottom grand total row or a right-hand grand total column.",
        "Operation; result.row and result.column are the verified visible totals.",
        "worksheet", {key: Arg("bool") for key in TOTAL_AXES}, worksheet_totals_commands,
        check=lambda body: None if body else "Pass row or column.", result=worksheet_totals_result,
        shown=lambda body: True),
    "worksheet-aggregate": Op(
        WORKSHEET + ":aggregateNative", "setNativeWorksheetAggregation", "tabdoc:aggregate-measures",
        "Set Analysis > Aggregate Measures for a worksheet.",
        "Operation; result.enabled is the verified state.", "worksheet", {"enabled": Arg("bool", True)},
        worksheet_aggregate_commands, result=worksheet_aggregate_result, shown=lambda body: True),
    "mark-size": Op(
        WORKSHEET + ":markSizeNative", "setNativeWorksheetMarkSize", "tabdoc:set-mark-size",
        "Set the Marks card size scale (1 is the Tableau default) on a pane or 0 for All.",
        "Operation; result.scale is the verified scale.", "worksheet",
        {"scale": Arg("number", True), "pane": Arg("int", True)},
        lambda session, name, body: iter([("set-mark-size", {
            "worksheet": name, "mark-scale": body["scale"], "pane-spec": body["pane"]})]),
        check=lambda body: None if 0 < body["scale"] < float("inf") else "scale must be finite and positive.",
        result=worksheet_mark_size_result),
    "mark-border": Op(
        WORKSHEET + ":markBorderNative", "setNativeWorksheetMarkBorder", "tabdoc:change-border",
        "Set a hex border color, or null for None, on the active Marks card of the worksheet.",
        "Operation; result.color is the verified border color.", "worksheet",
        {"color": Arg("text", True, nullable=True)}, mark_border_commands, result=mark_border_result,
        check=lambda body: None if body["color"] is None or HEX_COLOR.fullmatch(body["color"])
        else "color must be #rrggbb or null.", shown=lambda body: True),
    "dashboard-add-sheet": Op(
        "/v0/bridge/sheets/{id}:dashboardAddSheet", "addNativeDashboardSheet", "tabdoc:add-sheet-to-dashboard",
        "Add a worksheet to a dashboard, tiled by default. Pass the dashboard as --sheet.",
        "Operation; result.zoneId is the new worksheet zone.", "sheet",
        {"worksheet": Arg("text", True), "floating": Arg("bool")}, dashboard_sheet_commands,
        result=dashboard_zone_result),
    "dashboard-add-object": Op(
        "/v0/bridge/sheets/{id}:dashboardAddObject", "addNativeDashboardObject", "tabdoc:add-object-to-dashboard",
        "Add text, a blank, or a horizontal or vertical container. Pass the dashboard as --sheet.",
        "Operation; result.zoneId is the new object zone.", "sheet",
        {"kind": Arg("enum", True, ("text", "blank", "horizontal", "vertical")), "floating": Arg("bool")},
        dashboard_object_commands, result=dashboard_zone_result),
    "dashboard-set-text": Op(
        "/v0/bridge/sheets/{id}:dashboardSetText", "setNativeDashboardText", "tabdoc:set-zone-rich-text",
        "Set rich text on a dashboard text object or title. Pass HTML as for sheet title.",
        "Operation; result.textXml is the saved rich text.", "sheet",
        {"id": Arg("int", True, minimum=1), "content": Arg("text", True)},
        dashboard_text_commands, result=dashboard_text_result),
    "dashboard-move-zone": Op(
        "/v0/bridge/sheets/{id}:dashboardMoveZone", "moveNativeDashboardZone", "tabdoc:move-and-resize-zones",
        "Move and resize a floating dashboard zone in dashboard pixels.",
        "Operation; result.bounds is the verified geometry in dashboard pixels.", "sheet",
        {"id": Arg("int", True, minimum=1), "x": Arg("int", True), "y": Arg("int", True),
         "w": Arg("int", True, minimum=1), "h": Arg("int", True, minimum=1)},
        dashboard_move_commands, result=dashboard_move_result),
    "story-add-point": Op(
        "/v0/bridge/sheets/{id}:storyAddPoint", "addNativeStoryPoint", "tabdoc:new-blank-story-point",
        "Append an empty story point and make it the current point.",
        "Operation; result.id is the new story point.", "sheet", {},
        story_add_point_commands, result=story_add_point_result),
    "story-set-point": Op(
        "/v0/bridge/sheets/{id}:storySetPoint", "setNativeStoryPoint", "tabdoc:replace-story-point",
        "Set an existing story point's sheet, caption or active state. Pass the story as --sheet.",
        "Operation; result.id is the verified story point ID.", "sheet",
        {"id": Arg("int", True, minimum=1), "sheet": Arg("text"), "caption": Arg("string"), "activate": Arg("bool")},
        story_point_commands, check=lambda body: None if {"sheet", "caption"} & body.keys() or body.get("activate")
        else "Pass sheet, caption or activate: true.", result=story_point_result),
    "worksheet-caption": rich_text_op("caption", WORKSHEET + ":caption", "setNativeWorksheetCaption", "caption"),
    "worksheet-title": Op(
        WORKSHEET + ":title", "setNativeWorksheetTitle", "tabdoc:set-worksheet-title-rich-text",
        "Worksheet title: body {content, show}, either key optional. content is plain text (wrapped in <p>, escaped) or the rich text editor's HTML "
        "(<p style='text-align:...'><span style='font-family; font-size: Npt; color; font-weight: bold; "
        "font-style: italic; text-decoration: underline'>text</span></p>; tabdoc set-worksheet-title-rich-text), "
        "null resets it (reset-title). show runs Worksheet > Show Title (tabui view-title-card, a toggle, run only "
        "when the visibility differs).",
        "Operation; read the title back from the worksheet.", "worksheet",
        {"content": Arg("text", nullable=True), "show": Arg("bool")},
        title_commands, check=lambda body: None if body else "Expected {content: HTML | null, show: boolean}, "
        "at least one.", result=title_result, shown=lambda body: "show" in body),
    "worksheet-cards": Op(
        WORKSHEET + ":cards", "setNativeWorksheetCards", "tabui:view-rows-shelf",
        "Worksheet > Show Cards: body {marks, filters, pages, rows, columns, caption}, each true (shown) or "
        "false (hidden), any subset. Each runs its menu toggle (tabui view-<card>-shelf / view-<card>-card) only when "
        "the card's presence in the worksheet window differs. The title card is worksheet-title's show. "
        "{legends: false} hides every legend card (color, shape, size, map) of the sheet with show-hide-legend; "
        "the bridge hides them again whenever Tableau puts them back on showing the sheet. Showing a legend again "
        "is run tabdoc:show-hide-legend with show-legend true.",
        "Operation; read the cards back with the worksheet's window.", "worksheet",
        {**{card: Arg("bool") for card in SHOW_CARDS}, "legends": Arg("bool")}, card_commands,
        check=lambda body: ("Expected at least one of " + ", ".join([*SHOW_CARDS, "legends"]) + " (booleans).") if not body
        else ("legends can only be false (hide); show a legend with run tabdoc:show-hide-legend." if body.get("legends") else None),
        shown=lambda body: True),
    "worksheet-legend": Op(
        WORKSHEET + ":legendNative", "setNativeWorksheetLegend", "tabdoc:show-hide-legend",
        "Show or hide the legend of a field on a worksheet.",
        "Operation; result.visible reports the legend card's visibility.", "worksheet",
        {"kind": Arg("enum", True, LEGEND_CARDS), "field": Arg("field", True), "show": Arg("bool", True)},
        lambda session, name, body: iter([("show-hide-legend", {
            "worksheet": name, "legend-type": body["kind"], "legend-names": [body["field"]],
            "show-legend": body["show"]})]), result=worksheet_legend_result, shown=lambda body: True, settle=True),
    "worksheet-page-setup": Op(
        WORKSHEET + ":pageSetup", "setNativeWorksheetPageSetup", "tabui:page-setup",
        "File > Page Setup: edit a worksheet's print visibility, repeated headers, page breaks, centering, "
        "orientation or legend layout. Pass any supported settings. The original active sheet is restored.",
        "The worksheet and its verified page setup.", "worksheet",
        {**{key: Arg("bool") for key in PAGE_SETUP_CHECKS},
         **{key: Arg("enum", values=tuple(choices)) for key, choices in PAGE_SETUP_CHOICES.items()}},
        check=lambda body: None if body else "Expected at least one Page Setup setting.",
        handler="worksheet_page_setup"),
    "duplicate-sheet": Op(
        "/v0/bridge/sheets/{id}:duplicate", "duplicateNativeSheet", "tabdoc:duplicate-sheet",
        "Duplicate a worksheet, dashboard or story as the sheet tab's Duplicate does (tabdoc duplicate-sheet); the "
        "copy sits right after the original and the active sheet stays. Body {}. Result {sheet: the copy's name}.",
        "Operation; result.sheet names the copy.", "sheet", {},
        lambda session, name, body: iter([("duplicate-sheet", {
            "sheet-pm": {"sheetName": name}, "activate-new": False})]),
        result=lambda session, name, body, outputs: {"sheet": outputs[0].get("newSheet")}),
    "delete-sheet": Op(
        "/v0/bridge/sheets/{id}:delete", "deleteNativeSheet", "tabdoc:delete-sheet",
        "Delete a worksheet, dashboard or story as the sheet tab's Delete does (tabdoc delete-sheet). Body {}. "
        "Deleting a worksheet that a dashboard shows makes Tableau remove it from the dashboard. Any sheet can go, "
        "the start sheet 'Sheet 1' too, as long as another sheet remains. Result {deleted}.",
        "Operation; result.deleted names the sheet.", "sheet", {},
        lambda session, name, body: iter([("delete-sheet", {"sheet": name})]),
        result=lambda session, name, body, outputs: {"deleted": name}),
    "sheet-order": Op(
        "/v0/bridge/workbook:sheetOrder", "setNativeSheetOrder", "tabdoc:reorder-sheets",
        "Reorder the sheet tabs as dragging a tab does (tabdoc reorder-sheets moves one tab per call). Body "
        "{sheets: every visible sheet name once, in the wanted tab order}; hidden sheets keep their slots. "
        "Result {sheets}.",
        "Operation; result.sheets is the new tab order.", "workbook",
        {"sheets": Arg("texts", True)}, sheet_order_commands, check=sheet_order_problem,
        result=lambda session, name, body, outputs: {"sheets": body["sheets"]}),
    "workbook-locale": Op(
        "/v0/bridge/workbook:locale", "setNativeWorkbookLocale", "tabdoc:set-workbook-locale",
        "File > Workbook Locale: the locale drives date and number formatting and the names of date parts (a quarter "
        "reads Q1 in en_US, 1季度 under a Chinese Windows region). Body {locale: a code of tabdoc get-locale-options, "
        "such as en_US, keepExisting: true to leave a workbook that already has a locale}. Runs set-workbook-locale "
        "(a menu command the API does not register, run by its registry id). Stored as <workbook locale='en_US'>. "
        "Result {locale}.",
        "Operation; result.locale is the workbook's locale afterwards.", "workbook",
        {"locale": Arg("text", True), "keepExisting": Arg("bool")}, workbook_locale_commands,
        result=lambda session, name, body, outputs: {"locale": session.workbook_locale()}),
    "change-pill": Op(
        WORKSHEET + ":changePill", "changeNativeWorksheetPill", "tabdoc:change-aggregation",
        "A pill's right-click menu on Rows, Columns or a Marks card: aggregation (measure: sum average median "
        "count count-d min max std-dev std-dev-p var var-p attr none; date: year qtr month day week weekday "
        "month-year mdy, continuous trunc-year trunc-qtr trunc-month trunc-week trunc-day, exact date none; "
        "tabdoc change-aggregation) and fieldType (ordinal = Discrete, quantitative = Continuous; change-field-type). "
        "Body {field: the pill's current '[ds].[instance]', shelf, encoding, pane, aggregation, fieldType}.",
        "Operation; result.fields lists the shelf's pills afterwards.", "worksheet",
        pill_args(("field", Arg("field", True)), ("aggregation", Arg("enum", False, tuple(AGGREGATIONS))),
                  ("fieldType", Arg("enum", False, tuple(FIELD_TYPES)))),
        change_pill_commands,
        check=lambda body: pill_check(body) or (None if "aggregation" in body or "fieldType" in body
                                                else "Give aggregation, fieldType or both."),
        result=pill_result, shown=lambda body: True),
    "table-calc": Op(
        WORKSHEET + ":tableCalc", "editNativeWorksheetTableCalc", "tabdoc:table-calc-edit",
        "Edit Table Calculation of ONE pill on Rows, Columns or a Marks card encoding (tabdoc table-calc-edit opens "
        "the dialog on that pill, the table-calc-* commands set it, table-calc-close commits); the same field on "
        "other shelves keeps its calculation. Body {field: the pill's current '[ds].[instance]', shelf, encoding, "
        "pane, level primary|secondary, calculation cumulative|window|diff|pct-diff|pct-value|pct-total|rank|"
        "pct-rank (none with level secondary removes the secondary calculation), computeUsing rows|columns|table|"
        "table-column-precedence|row-in-pane|column-in-pane|pane|pane-column-precedence|cell-in-pane|field, "
        "dimensions: fields for computeUsing field, atTheLevel, restartEvery, aggregation (cumulative or window), "
        "previous, next, includeCurrent, nullIfIncomplete (window), rankType competition|modified-competition|dense|"
        "unique, sortOrder asc|desc (rank), includeAllPages (pct-total)}. A quick table calculation is a pill menu "
        "item (pill-menu: Running Total, Percent of Total, ...).",
        "Operation; result.fields lists the shelf's pills afterwards.", "worksheet",
        pill_args(("field", Arg("field", True)), *TABLE_CALC_KEYS.items()), table_calc_commands,
        check=table_calc_problem, result=pill_result, shown=lambda body: True),
    "calculated-field": Op(
        "/v0/bridge/workbook:calculatedField", "setNativeCalculatedField",
        "tabdoc:apply-calculation-for-create-or-update",
        "Create or edit a calculated field as the Calculated Field dialog's OK does. Body {datasource: internal "
        "name or caption, caption, formula}. The formula is validated first (get-calc-details-pres-model-for-formula); "
        "a caption that exists gets the new formula. Role and data type follow from the formula. Rename with the "
        "field recipe.",
        "Operation; result {name, caption, formula, role, datatype} read from the datasource.", "workbook",
        {"datasource": Arg("text", True), "caption": Arg("text", True), "formula": Arg("text", True)},
        calculated_field_commands, result=calculated_field_result),
    "set": Op(
        WORKSHEET + ":set", "createNativeSet", "tabdoc:create-set",
        "Create a set on a dimension (Data pane Create > Set). Body {field: '[ds].[instance]' of the dimension, "
        "members: optional values}. Without members the set is empty (create-set); with members the worksheet "
        "must show the dimension: those marks are selected and create-fixed-set makes the set (a lasso group "
        "of the members). The set is named '<Field> Set'. Top N and condition sets have no command.",
        "Operation; read the set back from the datasource.", "worksheet",
        {"field": Arg("field", True), "members": Arg("texts")}, set_commands, shown=lambda body: "members" in body),
    "drop-field": Op(
        WORKSHEET + ":dropField", "dropNativeWorksheetField", "tabdoc:drop-on-shelf",
        "Drag a field from the Data pane onto Rows, Columns or a Marks card encoding, as a right-drag that picks "
        "the field instance (tabdoc get-drop-field-aggregations lists and declares the instances Tableau offers, "
        "then drop-on-shelf). Body {field: '[ds].[sum:Sales:qk]', shelf rows|columns|encoding, encoding "
        "color|size|text|detail|tooltip|shape|path|angle|geometry and pane (the pane id, 0 = All) for shelf "
        "encoding, index (among the shelf's pills, or that encoding's pills on the pane's card; omitted = last)}. "
        "Runs on the shown worksheet. Read the worksheet back for the result. The fields Tableau generates for a "
        "geographic role are '[ds].[Latitude (generated)]' and '[ds].[Longitude (generated)]' (measures: "
        "'[ds].[sum:Latitude (generated):qk]' after the drop picks the instance).",
        READBACK_SHELVES, "worksheet", pill_args(("field", Arg("field", True)), ("index", Arg("int"))),
        drop_field_commands, check=pill_check, shown=lambda body: True),
    "remove-field": Op(
        WORKSHEET + ":removeField", "removeNativeWorksheetField", "tabdoc:drop-nowhere",
        "Drag a pill off Rows, Columns or a Marks card (drop-nowhere on the pill's shelf item, from get-shelves on "
        "the shown worksheet; a Marks card pill on the card of pane (set-active-layer, 0 = All)). Body {field, "
        "shelf rows|columns|encoding, encoding, pane}.",
        READBACK_SHELVES, "worksheet", pill_args(("field", Arg("field", True))), remove_field_commands,
        check=pill_check, shown=lambda body: True),
    "move-field": Op(
        WORKSHEET + ":moveField", "moveNativeWorksheetField", "tabdoc:drop-on-shelf",
        "Drag a pill from one slot of Rows or Columns to a slot of Rows or Columns (drop-on-shelf from the shelf "
        "with the pill's shelf item as the selection). Body {shelf, from, toShelf, to}: from is the pill's index; "
        "to is the drop slot in toShelf counted before the pill leaves, so slot n is the gap in front of the pill "
        "that now has index n (the moving pill still counts): in [A, B, C] from 0 to 2 gives [B, A, C], to 1 leaves "
        "the order as it is, to 3 gives [B, C, A].",
        READBACK_SHELVES, "worksheet",
        {"shelf": Arg("enum", True, ("rows", "columns")), "from": Arg("int", True),
         "toShelf": Arg("enum", True, ("rows", "columns")), "to": Arg("int", True)},
        move_field_commands, shown=lambda body: True),
    "mark-type": Op(
        WORKSHEET + ":markType", "setNativeWorksheetMarkType", "tabdoc:set-primitive",
        "Marks card mark type list (tabdoc set-primitive) for the card of one pane (pane id; 0 = All). Body "
        "{markType automatic|bar|line|area|square|circle|shape|text|pie|gantt|polygon|multipolygon|heatmap, pane}.",
        "Operation; read the panes back from the worksheet.", "worksheet",
        {"markType": Arg("enum", True, MARK_TYPES), "pane": Arg("int", True)},
        lambda session, name, body: iter([("set-primitive", {
            "worksheet": name, "pane-spec": body["pane"], "primitive-type": body["markType"]})])),
    "worksheet-style": Op(
        WORKSHEET + ":style", "setNativeWorksheetStyle", "tabdoc:set-sheet-style",
        "Format pane commands on the worksheet (tabdoc set-sheet-style-color|int|string|enum, "
        "clear-sheet-style-attributes). Body {formats: [{contexts: [{element: elementPane, scope: "
        "fsNone|fsRows|fsColumns, dataClass: dcNormal|dcSubtotal|dcTotal, fields: ['[ds].[instance]']}], "
        "attribute: saFontSize, type: color|int|string|enum, value}]}, run in order; value null clears the "
        "attribute in those contexts (clear-sheet-style-attributes acts on the active sheet, so the worksheet is "
        "shown for it and the active sheet restored).",
        "Operation; read the style rules back from the worksheet.", "worksheet", None, style_commands,
        check=style_problem, shown=lambda body: any(item["value"] is None for item in body["formats"])),
    "pill-menu": Op(
        WORKSHEET + ":pillMenu", "runNativeWorksheetPillMenuItem", "tabdoc:build-shelf-item-context-menu",
        "Run an item of a pill's context menu (Show Header, Include in Tooltip, Quick Table Calculation items, "
        "...) on ONE pill. Body {shelf rows|columns|encoding, encoding and pane for shelf encoding, "
        "field: '[ds].[instance]', item: the menu label, checked: the state a checkable item must end in}. "
        "Builds the pill's menu (tabdoc build-shelf-item-context-menu on the shown worksheet), then runs the "
        "item's own command, by the registry id of the menu item when invokeCommand does not know it (show-header).",
        "Operation; read the worksheet back for the result.", "worksheet",
        pill_args(("field", Arg("field", True)), ("item", Arg("text", True)), ("checked", Arg("bool"))),
        pill_menu_commands, check=pill_check, shown=lambda body: True),
    "parameter-card": Op(
        WORKSHEET + ":parameterCard", "runNativeWorksheetParameterCardItem", "tabdoc:get-parameter-control-menu",
        "Run an item of a parameter card's menu (Single Value (slider), Type In, Show readout, Show slider, "
        "Show buttons, ...). Body {parameter: '[Parameters].[Parameter 1]', item: the menu label, checked: the "
        "state a checkable item must end in}. The route id is the sheet whose card it is: a dashboard changes the "
        "card zone of that dashboard, a worksheet the card in its own window.",
        "Operation; the card's zone in the dashboard (or the worksheet window's card) holds the mode.", "sheet",
        {"parameter": Arg("text", True), "item": Arg("text", True), "checked": Arg("bool")},
        parameter_card_commands, shown=lambda body: True),
    "manual-sort": Op(
        WORKSHEET + ":manualSort", "setNativeWorksheetManualSort", "tabdoc:manual-sort-reorder-legend-item",
        "Manual sort of a dimension, as the Sort dialog's Manual list or dragging members in a header or the color "
        "legend does it. Body {field: '[ds].[instance]', members: members in the wanted order, first; members "
        "left out keep their order after them}. Starts the manual sort when the field has none (tabdoc sort "
        "sort-by manual), then moves each member (manual-sort-reorder-legend-item) on the visible worksheet. "
        "Reads the live member order after each move and restores the original sort if an edit fails.",
        "Operation; the manual-sort dictionary of the worksheet holds the order.", "worksheet",
        {"field": Arg("field", True), "members": Arg("texts", True)}, manual_sort_commands,
        check=manual_sort_problem, shown=lambda body: True, settle=True, undo_signature=worksheet_sort_signature),
    "field-sort": Op(
        WORKSHEET + ":fieldSort", "setNativeWorksheetFieldSort", "tabdoc:sort",
        "Set a worksheet sort for a dimension pill. Body {field: '[ds].[instance]', "
        "sortBy: alpha|data-source-order|field, direction: asc|desc (default asc), sortField: '[ds].[Measure]' and "
        "aggregation when sorting by a measure}. For manual order use sort manual.",
        "Operation; read the sort back from the worksheet.", "worksheet",
        {"field": Arg("field", True), "sortBy": Arg("enum", True, tuple(SORT_ELEMENTS)),
         "direction": Arg("enum", False, ("asc", "desc")), "sortField": Arg("field"),
         "aggregation": Arg("enum", False, DEFAULT_AGGREGATIONS)}, field_sort_commands, check=field_sort_problem),
    "axis-range": Op(
        WORKSHEET + ":axisRange", "setNativeAxisRange", "tabdoc:set-axis-range-end",
        "Edit Axis > Range > Fixed: body {field: '[ds].[instance]' of a continuous pill, axis rows|columns (default "
        "rows: the vertical axis), min and/or max (numbers), duplicate (the axis's index with a dual axis, default 0)}. "
        "Sets the end, then the start (tabdoc set-axis-range-end / -start), reads the fixed range back from the "
        "worksheet and sets it again until both ends equal the wanted values.",
        "Operation; read the range back from the worksheet's axis style (encoding attr space).", "worksheet",
        {"field": Arg("field", True), "axis": Arg("enum", False, tuple(AXIS_SCOPES)), "min": Arg("number"),
         "max": Arg("number"), "duplicate": Arg("int")}, axis_range_commands,
        check=lambda body: None if "min" in body or "max" in body else "Expected min and/or max."),
    "axis-title": Op(
        WORKSHEET + ":axisTitle", "setNativeAxisTitle", "tabdoc:set-axis-title",
        "Edit Axis > Title: set the first axis for a continuous pill on Rows or Columns. Body "
        "{field: '[ds].[instance]', axis: rows|columns (default rows), title: text (empty hides the title)}.",
        "Operation; read the title back from the worksheet's axis format.", "worksheet",
        {"field": Arg("field", True), "axis": Arg("enum", False, tuple(AXIS_SCOPES)), "title": Arg("string", True)},
        axis_title_commands, shown=lambda body: True),
    "axis-ticks": Op(
        WORKSHEET + ":axisTicks", "setNativeMajorAxisTicks", "tabdoc:set-major-tick-mark-state",
        "Edit Axis > Tick Marks > Major Tick Marks for the first numeric axis of a continuous pill. Body "
        "{field: '[ds].[instance]', axis: rows|columns (default rows), mode: automatic|fixed|none, "
        "spacing: a positive number for fixed mode}. Sets the state first and verifies the stored spacing.",
        "Operation; read the major tick settings from the worksheet's axis encoding.", "worksheet",
        {"field": Arg("field", True), "axis": Arg("enum", False, tuple(AXIS_SCOPES)),
         "mode": Arg("enum", True, tuple(MAJOR_TICK_STATES)), "spacing": Arg("number")},
        axis_ticks_commands, check=axis_ticks_problem, shown=lambda body: True),
    "axis-marks-to-front": Op(
        WORKSHEET + ":axisMarksToFront", "moveNativeAxisMarksToFront", "tabdoc:reorder-folded-axes",
        "Move Marks to Front on a worksheet with one dual axis. Body {field: unique '[ds].[instance]', "
        "axis: rows|columns (default rows)}. Already-front marks are left in place.",
        "Operation; read the draw order back from the worksheet's axis style.", "worksheet",
        {"field": Arg("field", True), "axis": Arg("enum", False, tuple(AXIS_SCOPES))},
        axis_marks_to_front_commands, shown=lambda body: True, settle=True, undo_signature=(
            lambda session, name, body: axis_marks_order(session, name))),
    "mark-labels": Op(
        WORKSHEET + ":markLabels", "setNativeMarkLabels", "tabdoc:update-mark-labels-settings",
        "Marks card > Label > Show mark labels, in every pane of the view (pane 0 and each pane id the worksheet "
        "lists; a pane alone with pane). Body {show (default true), mode all|selected|highlighted|line-ends|min-max "
        "(default all), overlap (Allow labels to overlap other marks, default true: no label is culled), pane, "
        "first and last for line-ends (both default true)}. "
        "Runs tabdoc update-mark-labels-settings once per pane.",
        "Operation; read the labels back from the panes' mark-labels-* formats.", "worksheet",
        {"show": Arg("bool"), "mode": Arg("enum", False, tuple(LABEL_MODES)), "overlap": Arg("bool"),
         "pane": Arg("int"), "first": Arg("bool"), "last": Arg("bool")}, mark_label_commands,
        check=lambda body: ("first and last require mode line-ends."
                            if body.get("mode") != "line-ends" and {"first", "last"} & body.keys() else None)),
    "remove-filter": Op(
        WORKSHEET + ":removeFilter", "removeNativeWorksheetFilter", "tabdoc:drop-nowhere",
        "Remove a filter: drag its pill off the Filters shelf (drop-nowhere from the filter shelf item that "
        "get-shelves lists for the shown worksheet). Body {field: the filter pill's '[ds].[instance]'}.",
        READBACK_SHELVES, "worksheet", {"field": Arg("field", True)}, remove_filter_commands,
        shown=lambda body: True),
    "filter-categorical": Op(
        WORKSHEET + ":filterCategorical", "setNativeWorksheetCategoricalFilter", "tabdoc:categorical-filter",
        "Filter dialog > General: body {field: '[ds].[instance]', members: string values, exclude (default false)}. "
        "Leave members out to select all, or pass [] to select none. Replaces the member selection and preserves "
        "the Top limit. Checks member values before committing the selection.",
        "The worksheet and the verified member selection.", "worksheet",
        {"field": Arg("field", True), "members": Arg("list"), "exclude": Arg("bool")},
        categorical_members_commands, check=categorical_members_problem, result=categorical_members_result),
    "filter-top": Op(
        WORKSHEET + ":filterTop", "setNativeWorksheetTopFilter", "tabdoc:categorical-filter",
        "Filter dialog > Top > By field: body {field: '[ds].[instance]', count (a positive integer), "
        "measure: '[Column]' of the same datasource, aggregation (default sum), direction top|bottom (default top)}. "
        "count: null clears the limit. The existing member selection is preserved.",
        "The worksheet and the verified Top limit.", "worksheet",
        {"field": Arg("field", True), "count": Arg("int", True, minimum=1, nullable=True),
         "measure": Arg("bracket"), "aggregation": Arg("enum", False, tuple(FILTER_AGGREGATIONS)),
         "direction": Arg("enum", False, ("top", "bottom"))}, top_filter_commands, check=top_filter_problem,
        result=top_filter_result, shown=lambda body: True),
    "filter-condition": Op(
        WORKSHEET + ":filterCondition", "setNativeWorksheetConditionFilter", "tabdoc:categorical-filter",
        "Filter dialog > Condition > By field: body {field: '[ds].[instance]', measure: '[Column]' of the same "
        "datasource, aggregation (default sum), comparison (=, <>, >, >=, <, <=), value (number)}. "
        "value: null clears the condition. The existing member selection is preserved.",
        "The worksheet and the verified condition expression.", "worksheet",
        {"field": Arg("field", True), "measure": Arg("bracket"),
         "aggregation": Arg("enum", False, tuple(FILTER_AGGREGATIONS)),
         "comparison": Arg("enum", False, tuple(FILTER_COMPARISONS)), "value": Arg("number", True, nullable=True)},
        condition_filter_commands, check=condition_filter_problem, result=condition_filter_result, shown=lambda body: True),
    "filter-wildcard": Op(
        WORKSHEET + ":filterWildcard", "setNativeWorksheetWildcardFilter", "tabdoc:set-categorical-filter",
        "Filter dialog > Wildcard: body {field: '[ds].[instance]' of a categorical field, pattern, "
        "match contains|starts-with|ends-with|exact-match (default contains), exclude (default false)}. "
        "Replaces the current member selection with the pattern. Set the wildcard before adding a Top limit "
        "or Condition. pattern: null clears the wildcard.",
        "The worksheet and the verified wildcard settings.", "worksheet",
        {"field": Arg("field", True), "pattern": Arg("text", True, nullable=True),
         "match": Arg("enum", False, WILDCARD_MATCHES), "exclude": Arg("bool")},
        wildcard_filter_commands, check=wildcard_filter_problem, result=wildcard_filter_result),
    "filter-context": Op(
        WORKSHEET + ":filterContext", "setNativeWorksheetFilterContext", "tabdoc:build-shelf-item-context-menu",
        "Filters shelf > Add to Context / Remove from Context: body {field: '[ds].[instance]' of an existing "
        "filter, enabled}. Runs the pill's set-filter-context command and reads the filter back.",
        "The worksheet and whether the filter is in context.", "worksheet",
        {"field": Arg("field", True), "enabled": Arg("bool", True)}, filter_context_commands,
        result=filter_context_result, shown=lambda body: True),
    "filter-range": Op(
        WORKSHEET + ":filterRange", "setNativeWorksheetFilterRange", "tabdoc:apply-quantitative-filter-dialog",
        "Range filter of a continuous field, as the Filter dialog's range (apply-quantitative-filter-dialog). Body "
        "{field: '[ds].[instance]' (sum:Sales:qk filters the aggregate, none:Sales:qk the rows), min, max (null or "
        "left out = open on that side), showCard (keep the filter card the filter's creation shows, default "
        "false)}. A field not yet filtered is first added as Show Filter adds it.",
        "Operation; read the filter back from the worksheet.", "worksheet",
        {"field": Arg("field", True), "min": Arg("number", nullable=True), "max": Arg("number", nullable=True),
         "showCard": Arg("bool")}, range_filter_commands, check=range_filter_problem, shown=lambda body: True),
    "filter-relative-date": Op(
        WORKSHEET + ":filterRelativeDate", "setNativeWorksheetFilterRelativeDate", "tabdoc:apply-relative-date-filter",
        "Relative date filter of a date field, as the Filter dialog's Relative Date (apply-relative-date-filter). "
        "Body {field: '[ds].[none:Date:qk]', range curr|todate|last|next|lastn|nextn, period year|quarter|month|"
        "week|day|hour|minute|second, count (for lastn and nextn), includeNulls, showCard}. A field not yet "
        "filtered is first added as Show Filter adds it.",
        "Operation; read the filter back from the worksheet.", "worksheet",
        {"field": Arg("field", True), "range": Arg("enum", True, RELATIVE_RANGES),
         "period": Arg("enum", True, DATE_PERIODS), "count": Arg("int", minimum=1), "includeNulls": Arg("bool"),
         "showCard": Arg("bool")}, relative_date_commands, check=relative_date_problem, shown=lambda body: True),
    "quantitative-color": Op(
        WORKSHEET + ":quantitativeColor", "setNativeQuantitativeColor", "tabdoc:set-quantitative-color",
        "Edit Colors of a continuous field on Color, as the dialog runs it: reset-quantitative-color (the "
        "dialog's Reset), then one set-quantitative-color per option in the dialog's order. Body {field: "
        "'[ds].[instance]', palette (palette id, automatic, custom-sequential or custom-diverging), startColor, "
        "endColor (#rrggbb, custom palettes), steps, reversed, fullRange, includeTotals, start, end, center}; all "
        "but field optional. start, end and center are numbers (sent to Tableau as text). palette is a palette id "
        "of the Edit Colors dialog's list for a continuous field, for example automatic, custom-sequential or "
        "custom-diverging; the ids of a discrete field's palettes are for `mark palette` (`read palettes`).",
        "Operation; read the color encoding back from the worksheet.", "worksheet", None,
        quantitative_color_commands, check=quantitative_color_problem),
    "categorical-palette": Op(
        WORKSHEET + ":categoricalPalette", "setNativeCategoricalPalette", "tabdoc:assign-categorical-color-palette",
        "Edit Colors > Assign Palette of a discrete field on Color (tabdoc get-categorical-color-encoding for the "
        "dialog's component id, assign-categorical-color-palette, release-component). Body {field: "
        "'[ds].[instance]', palette: a palette id such as tableau10_10_0, tableau20_10_0, color_blind_10_0, "
        "seattle_grays_10_0, traffic_light_10_0, jewel_bright_10_0, blue_10_0, purple_10_0, orange_10_0, green_10_0 "
        "(`tableau-cli read palettes <worksheet> --field '[ds].[instance]'` lists all with their names), reversed}.",
        "Operation; read the palette back from the saved workbook (encoding attr='color' palette=).", "worksheet",
        {"field": Arg("field", True), "palette": Arg("text", True), "reversed": Arg("bool")},
        categorical_palette_commands),
    "annotation": Op(
        WORKSHEET + ":annotation", "createNativeAnnotation", "tabdoc:create-annotation",
        "Annotate > Mark, Point or Area on the shown worksheet. Tableau needs a selected mark, so one mark is "
        "selected by value first (select-by-value). Body {kind mark|point|area, x, y (view pixels), text (rich "
        "text HTML wrapped in <p>, text outside a tag is dropped; &lt;Field&gt; inserts a field value), markField: '[datasource caption].[field caption]', "
        "markValue}. Read the annotations back with get-annotations.",
        "Operation; read the annotations back from the worksheet.", "worksheet",
        {"kind": Arg("enum", True, ANNOTATION_KINDS), "x": Arg("int", True), "y": Arg("int", True),
         "text": Arg("text", True), "markField": Arg("text", True), "markValue": Arg("text", True),
         "fill": Arg("text"), "borderColor": Arg("text"), "borderWidth": Arg("int"),
         "borderStyle": Arg("enum", False, ("solid", "dashed", "dotted", "none"))},
        annotation_commands, shown=lambda body: True),
    "field": Op(
        DATASOURCE + ":editField", "editNativeField", "tabdoc:edit-field",
        "Data pane commands on a field of the datasource: body {field: '[Sales]', caption "
        "(null resets; validate-and-edit-schema-field-caption / reset-field-caption), dataType "
        "string|integer|real|boolean|date|datetime|spatial|default (change-data-type-menu-item), "
        "role dimension|measure, type discrete|continuous (convert-to-*), defaultAggregation "
        "(set-default-aggregation), hidden (hide-field / unhide-field): menu commands the API does "
        "not register, run by their Data pane menu item ids (tableau_data_pane), "
        "numberFormat {type automatic|number|currency|percentage|scientific|custom|"
        "standard-number|standard-currency, decimals, thousandsSeparator, units none|thousands|"
        "millions|billions-english|billions-standard, prefix, suffix, negative, code} "
        "(set-default-number-format; a currency without prefix gets the workbook locale's symbol, $ for "
        "en_US), dateFormat (set-default-date-time-format; '' automatic), "
        "defaultSort {sortBy alpha|data-source-order|field, direction asc|desc, sortField, "
        "aggregation} (sort with set-default)}. Every key but field is optional; they run in this order.",
        "Operation; read the field back from the datasource's document.", "datasource",
        {"field": Arg("bracket", True), "caption": Arg("text", nullable=True),
         "dataType": Arg("enum", False, tuple(FIELD_DATA_TYPES)), "role": Arg("enum", False, ("dimension", "measure")),
         "type": Arg("enum", False, ("discrete", "continuous")),
         "defaultAggregation": Arg("enum", False, DEFAULT_AGGREGATIONS), "hidden": Arg("bool"),
         "numberFormat": Arg("object"), "dateFormat": Arg("string"), "defaultSort": Arg("object")},
        check=field_edit_problem, handler="edit_field"),
    "field-menu": Op(
        DATASOURCE + ":fieldMenu", "runNativeFieldMenuItem", "tabdoc:build-data-schema-field-context-menu",
        "Run an item of a Data pane field's right-click menu: body {field: '[Country]', item: the menu labels from "
        "the top, e.g. ['Geographic Role', 'Country/Region'], "
        "list: true only lists the menu}. Builds the field's menu (tabdoc build-data-schema-field-context-menu), "
        "finds the item by its labels and runs its own command, by the registry id of the menu item when "
        "invokeCommand does not know it (change-semantic-role). A radio group's selected item is read back from "
        "a rebuilt menu.",
        "Operation; the result has the items of the item's submenu with the selected one.", "datasource",
        {"field": Arg("bracket", True), "item": Arg("texts"), "list": Arg("bool")},
        check=field_menu_problem, handler="run_field_menu"),
    "grid-menu": Op(
        DATASOURCE + ":gridMenu", "runNativeGridMenuItem", "tabdoc:build-data-preview-area-context-menu",
        "Run an item of the Data Source page grid's column menu on columns: body {fields: ['[Dislike]', ...], "
        "item: the menu labels, e.g. ['Pivot'], list: true only lists the menu}. Builds the menu "
        "(tabdoc build-data-preview-area-context-menu with the qualified field names) and runs the item's own "
        "command, by the registry id of the menu item when invokeCommand does not know it (connection-add-pivot, "
        "connection-remove-pivot). The result has the grid's columns after the command.",
        "Operation; the result has the data grid's columns.", "datasource",
        {"fields": Arg("texts", True), "item": Arg("texts"), "list": Arg("bool")},
        check=field_menu_problem, handler="run_grid_menu"),
    "close-datasource": Op(
        DATASOURCE + ":close", "closeNativeDatasource", "tabui:close-datasource-ui",
        "Data > <data source> > Close (also the data source's right-click Close in the Data pane): removes the "
        "data source from the workbook. Body {force: true to close a data source that worksheets or dashboards "
        "use; Tableau asks for confirmation, deletes the sheets that use it as primary data source, and OK is pressed}. Without force a data source in use is "
        "refused and the sheets are named. Runs tabui close-datasource-ui (it takes a workspace JSON cannot carry), "
        "so the data source's menu action in the Data menu is triggered. Result {closed, usedBy, datasources: the captions "
        "that remain}.",
        "Operation; result.datasources lists the data sources left.", "datasource",
        {"force": Arg("bool")}, handler="close_datasource"),
    "extract-datasource": Op(
        DATASOURCE + ":extract", "extractNativeDatasource", "tabdoc:extract",
        "Data > <data source> > Extract Data..., with the dialog's default settings (every row, no filters, no "
        "aggregation): runs tabdoc extract {datasource} (the command the dialog's Save Settings runs; not in the API "
        "catalogue, run by its registry id) and checks tabdoc get-extract-history for the new extract. The extract "
        "file is written when the workbook is saved (workbook save-as with createExtract true). Body {}.",
        "Operation; result.history is the extract's first history entry.", "datasource", {},
        handler="extract_datasource"),
    "rename-datasource": Op(
        DATASOURCE + ":rename", "renameNativeDatasource", "tabui:rename-datasource-ui",
        "Data > <data source> > Rename...: opens Tableau's own Rename Data Source dialog (the menu action), "
        "types the caption into its Name field and presses OK; the caption is read back. Body {caption}.",
        "Operation; result.caption is the new caption.", "datasource",
        {"caption": Arg("text", True)}, handler="rename_datasource"),
    "connect-datasource": Op(
        "/v0/bridge/datasources:connect", "connectNativeDatasource", "tabui:data-catalog-connect-to-file",
        "Data > New Data Source > Microsoft Excel / Text File. Body {file: a file name or full path in the "
        "configured data directory (TABLEAU_DATA_DIR, defaults to Downloads)}. The file must exist "
        "there and must not look renamed or copied; Tableau then packages it as Data/download/<name> and the "
        "workbook names no path of this environment. Runs tabui data-catalog-connect-to-file with the "
        "connection class of the suffix (excel-direct, textscan). Result {datasource, caption, path}.",
        "Operation; result.datasource is the new data source's name.", "workbook",
        {"file": Arg("text", True)}, check=neutral_file_problem, handler="connect_file"),
    "repoint-datasource": Op(
        DATASOURCE + ":repoint", "repointNativeDatasource", "tabdoc:desktop-edit-connection",
        "Data > <data source> > Edit Connection...: point a file data source at a file in the configured data "
        "directory (TABLEAU_DATA_DIR, defaults to Downloads). Body {file: a file name or full path there, "
        "connection: the named connection when the "
        "data source has several files}. Runs tabdoc desktop-edit-connection and answers Tableau's open-file "
        "dialog with the path. An extract is removed first and made again from the new file, so it carries no old "
        "path. Result {datasource, connection, path, extract}.",
        "Operation; result.path is the file the connection names now.", "datasource",
        {"file": Arg("text", True), "connection": Arg("text")}, check=neutral_file_problem,
        handler="repoint_datasource"),
    "field-aliases": Op(
        DATASOURCE + ":editAliases", "editNativeFieldAliases", "tabdoc:edit-aliases-dialog",
        "Aliases of a dimension's members, through the Edit Aliases dialog (Data pane menu Aliases...): body "
        "{field: '[Region]', aliases: {member: alias}}, an empty alias clears the member's. Opens the dialog "
        "(tabdoc edit-aliases-dialog), fills the alias column of its table and accepts it, which commits with "
        "tabdoc commit-alias-changes; the aliases of every member are read back from a second, cancelled open.",
        "Operation; the result has every member's alias.", "datasource",
        {"field": Arg("bracket", True), "aliases": Arg("object", True)},
        check=field_aliases_problem, handler="edit_field_aliases"),
    "hierarchy": Op(
        DATASOURCE + ":editHierarchy", "editNativeHierarchy", "tabdoc:edit-hierarchy",
        "Data pane Hierarchy menu commands (add-drill-path, add-to-drill-path, remove-from-drill-path; "
        "edit-schema-drill-path-name-without-validating to rename): body {name, levels ['[Field]'] top "
        "first ([] removes the hierarchy), rename}. A level leaves any other hierarchy first.",
        "Operation with the hierarchy's levels.", "datasource",
        {"name": Arg("text", True), "levels": Arg("list"), "rename": Arg("text")},
        check=hierarchy_edit_problem, handler="edit_hierarchy"),
    "group": Op(
        DATASOURCE + ":editGroup", "editNativeGroup", "tabdoc:categorical-bin-edit",
        "Edit Group dialog on a group field of the datasource (tabdoc categorical-bin-edit, "
        "categorical-bin-rename-bin, categorical-bin-move-items, categorical-bin-remove-items-from-bin): body "
        "{field, rename: [{from, to}], move: [{members, to}]} renames groups first, then moves members into "
        "the group named to (null: out of every group). Result field, groups {name: member count}, other (the "
        "Other group's name or null).",
        "Operation with the edited group.", "datasource",
        {"field": Arg("text", True), "rename": Arg("list"), "move": Arg("list")},
        check=group_edit_problem, handler="edit_group"),
    "parameter": Op(
        "/v0/bridge/parameters:edit", "editNativeParameter", "tabdoc:edit-existing-parameter",
        "Edit Parameter dialog on an existing parameter (tabdoc edit-existing-parameter, then the "
        "dialog's parameter-edit-* commands and parameter-close-dialog {commit-edits}). Body "
        "{parameter: '[Parameter 1]', caption, dataType real|integer|string|boolean|date|datetime, "
        "domain {type any|list|range, members [{value, alias}], min, max, step (null clears "
        "each), period}, value | valueIndex (a list member), format, valueField (null: current "
        "value), comment (null clears)}; every key but parameter is optional.",
        "Operation; read the parameter back from the workbook.", "workbook",
        {"parameter": Arg("text", True), "caption": Arg("text"), "dataType": Arg("enum", False, tuple(PARAMETER_DATA_TYPES)),
         **PARAMETER_PROPERTIES},
        check=parameter_edit_problem, handler="edit_parameter"),
    "create-parameter": Op(
        "/v0/bridge/parameters:create", "createNativeParameter", "tabdoc:create-new-parameter",
        "Create a parameter with a caption, dataType, domain and initial value. A list accepts valueIndex; "
        "boolean requires valueIndex (0 true, 1 false) and omits domain. Optional format, valueField and comment.",
        "Operation with the parameter's internal name and caption.", "workbook",
        {"caption": Arg("text", True), "dataType": Arg("enum", True, tuple(PARAMETER_DATA_TYPES)),
         **PARAMETER_PROPERTIES}, check=parameter_create_problem, handler="create_parameter"),
    "annotation-area": Op(
        WORKSHEET + ":annotationArea", "setNativeAnnotationArea", "tabdoc:update-area-annotation",
        "Move and resize an existing area annotation in view pixels. Find its id with get-annotations.",
        "Operation; result.area is the readback rectangle.", "worksheet",
        {"id": Arg("int", True), "x": Arg("int", True), "y": Arg("int", True),
         "w": Arg("int", True, minimum=1), "h": Arg("int", True, minimum=1)},
        annotation_area_commands, result=annotation_area_result, shown=lambda body: True, settle=True),
    "member-colors": Op(
        WORKSHEET + ":memberColors", "setNativeMemberColors", "tabdoc:set-categorical-legend-item-color",
        "Colors of the members of a discrete field on Color (the legend's Edit Colors): select the legend item "
        "(set-selected-legend-items), then set-categorical-legend-item-color; tabdoc get-categorical-color-encoding "
        "gives the legend's component id and get-categorical-legends its items. Body {field: "
        "'[ds].[instance]' on Color, colors: [{member: the legend item's text, or index: its legend position from 0, "
        "color: #rrggbb}], reset: true first runs reset-categorical-color-map}. Works for date parts and Measure "
        "Names; the colors are stored in the datasource's style. Date-part members are named in the workbook's "
        "locale: a session started with --language en_US sets it to en_US, so a quarter is 'Q1' (member 'Q1'); a "
        "workbook without a locale follows the Windows region ('1季度' on a Chinese Windows, then use index, Q1 is 0, "
        "or set the locale with the workbook-locale operation).",
        "Operation; read the legend back with tabdoc get-categorical-legends.", "worksheet", None,
        member_colors_commands, check=member_colors_problem, shown=lambda body: True, settle=True),
}


# File menu recipes ---------------------------------------------------------------------------------------------
# Save, Save As and Export run through the Desktop UI driver (bridge routes /v0/workbook:save and :exportAs, which
# answer the file dialogs), not through commands, so they are not NATIVE_OPERATIONS. The CLI posts the body to
# the route only after the body and the destination pass the checks below; `run` refuses the raw commands.

WORKBOOK_EXTENSIONS = (".twb", ".twbx")
# Saving a workbook whose data source has a pending extract shows a message box; this presses its button.
EXTRACT_PROMPT = {"you must either create the extract": "Create extract"}
# Closing a data source shows a message box when sheets use it ("Sheets that use the data source as the primary
# data source will be deleted", buttons Cancel and OK); force presses OK.
CLOSE_DATASOURCE_PROMPT = {"the following will happen": "OK"}
# A data source whose file is gone (a path of a closed session) asks "Could not find the referenced file ... Replace it
# with another file?" when its file is first read (the page, removing its extract); Yes opens Tableau's open-file dialog,
# the same one Edit Connection shows, and the file chosen there replaces the connection's file.
MISSING_FILE_PROMPT = {"Could not find the referenced file": "Yes"}
# Extract > Remove opens ExtractRemoveDialog (buttons: Cancel, OK, and the choices "Remove the extract and delete the
# extract file." / "Just remove the extract."); deleting the file lets the next extract reuse the plain file name.
REMOVE_EXTRACT_DIALOG = "ExtractRemoveDialog"
REMOVE_EXTRACT_CHOICE = "Remove the extract and delete the extract file."
EXPORT_EXTENSIONS = {"pdf": (".pdf",), "powerpoint": (".pptx",), "packaged-workbook": (".twbx",),
                     "prior-version": WORKBOOK_EXTENSIONS}


@dataclass(frozen=True)
class FileOp:
    """A File menu operation behind a bridge UI route. roots: where the destination may lie, by name (session: the
    session directory; work: the work root, where the deliverables go). extensions(body): the suffixes the destination may
    have, None for an in-place save. check(body) adds the rules across keys."""
    path: str
    operation_id: str
    description: str
    response: str
    args: dict
    roots: tuple
    extensions: object = None
    check: object = None
    scope: str = "workbook"

    @property
    def kind(self):
        return self.path.rsplit("/", 1)[-1]

    def problem(self, body):
        if body is None:
            return "Expected a JSON object."
        return body_problem(self.args, body) or (self.check(body) if self.check else None)


def same_or_inside(path, folder):
    """Whether path is folder or lies below it (case-insensitive on Windows, links resolved)."""
    path, folder = (os.path.normcase(os.path.realpath(item)) for item in (path, folder))
    return path == folder or path.startswith(folder.rstrip("\\/") + os.sep)


def destination_problem(target, folders, writable, extensions=None):
    """Why a File recipe may not write `target`, or None. folders: the directories allowed; writable: the existing
    files it may replace (the session's own workbook and the files an earlier recipe of this session wrote); any
    other existing file is an input and is never overwritten."""
    if not (isinstance(target, str) and Path(target).is_absolute()):
        return "filePath must be an absolute path."
    if extensions and Path(target).suffix.lower() not in extensions:
        return f"filePath must end in {' or '.join(extensions)}."
    if not any(same_or_inside(target, folder) for folder in folders):
        return f"{target} is outside the allowed directories {[str(folder) for folder in folders]}."
    if os.path.isdir(target):
        return f"{target} is a directory."
    if os.path.exists(target) and not any(same_or_inside(target, item) for item in writable):
        return (f"{target} already exists and is not a file of this session (an input file is never overwritten); "
                "choose a new name.")
    return None


def export_problem(body):
    if body.get("format") == "prior-version" and "targetVersion" not in body:
        return "targetVersion is required for format prior-version (a release such as 2024.1)."
    if body.get("format") != "prior-version" and "targetVersion" in body:
        return "targetVersion is only for format prior-version."
    return None


FILE_OPERATIONS = {
    "save": FileOp(
        "/v0/workbook:save", "saveNativeWorkbook",
        "File > Save: the workbook is written to the path it has now. Allowed only when that path is the session's "
        "own copy or lies in the session directory or the work root. Body {createExtract: true presses Create extract in the "
        "Pending Extract Creation prompt}.",
        "Operation; result {path, bytes} of the file written.", {"createExtract": Arg("bool")}, ("session", "work")),
    "save-as": FileOp(
        "/v0/workbook:save", "saveNativeWorkbookAs",
        "File > Save As: the workbook is written to filePath (.twb, or .twbx with its data packaged) and the session "
        "keeps working on that file. Body {filePath: absolute path in the session directory or the work root, not an existing "
        "file except one this session wrote, createExtract: true presses Create extract in the Pending Extract "
        "Creation prompt}.",
        "Operation; result {path, bytes} of the file written.",
        {"filePath": Arg("text", True), "createExtract": Arg("bool")},
        ("session", "work"), lambda body: WORKBOOK_EXTENSIONS),
    "export": FileOp(
        "/v0/workbook:exportAs", "exportNativeWorkbook",
        "File > Export As / Print to PDF / Export as Version: a copy of the workbook. Body {format pdf|powerpoint|"
        "packaged-workbook|prior-version, filePath: absolute path in the session directory (.pdf, .pptx, .twbx, "
        ".twb), targetVersion: release such as 2024.1, only for prior-version}. The session's own workbook stays "
        "as it is. Sheet pictures: `read image`.",
        "Operation; result {path, bytes} of the file written.",
        {"format": Arg("enum", True, tuple(EXPORT_EXTENSIONS)), "filePath": Arg("text", True),
         "targetVersion": Arg("text")},
        ("session",), lambda body: EXPORT_EXTENSIONS[body["format"]], export_problem),
}
