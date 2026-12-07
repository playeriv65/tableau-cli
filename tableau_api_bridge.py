# /// script
# requires-python = ">=3.11"
# dependencies = ["frida==17.26.2"]
# ///
"""Serve Tableau External Client API 0.2.34 on Tableau Desktop 2026.3.0 (native API 0.1.1).

Every route is either proxied to Desktop's native API (with its body brought to the 0.2.34 shape),
implemented with Desktop's native POST /v0/app:invokeCommand, implemented locally, or (save, close
and exportAs) implemented with Tableau's own File-menu actions through the Desktop UI driver
(tableau_desktop_ui.py, Frida, attached on first use). Routes of 0.2.34 with no faithful native
implementation answer like a Desktop build that lacks them: a 404 Problem with code not-found and
"No route matches the request path." /openapi.json lists only the operations this bridge serves.
"""

import argparse
import base64
import copy
from contextlib import nullcontext
import hmac
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from urllib.parse import parse_qs, quote, unquote, urlsplit
from uuid import UUID, uuid4
from xml.dom import minidom
from xml.parsers.expat import ExpatError
from xml.sax.saxutils import escape as xml_escape
import xml.etree.ElementTree as ET

from probe_paths import mcp_root
from tableau_native_ops import (
    CLOSE_DATASOURCE_PROMPT, DEFAULT_LCID, EXPORT_EXTENSIONS, EXTRACT_PROMPT, FIELD_DATA_TYPES, NATIVE_OPERATIONS, OPPOSITE_COMMANDS, PARAMETERS,
    DEFAULT_MAP_TOOLS, MISSING_FILE_PROMPT, REMOVE_EXTRACT_CHOICE, REMOVE_EXTRACT_DIALOG,
    WORKBOOK_EXTENSIONS, command_catalogue, command_problem, escape_bracket, is_text, number_formatting_options,
    menu_path_entries, native_action_spec, parameter_create_body, parameter_edit_commands, parameter_value, parse_field,
    parse_menu_command,
)

from tableau_data_files import data_rules, neutral_file

NATIVE_API_VERSION = "0.1.1"
GO_TO_SHEET = "/v0/workbook:goToSheet"
DATASOURCES = "/v0/workbook/datasources"
DOCUMENT = "/v0/workbook/document"
# Seconds an apply Tableau answered with a failure waits for the document to stop changing (settled_document).
SETTLE_TIMEOUT = 120
DATA_MODEL_VERSION = "1.0"
SHEET_LISTS = ("worksheets", "dashboards", "storyboards")
SHEET_TYPES = {"worksheets": "WORKSHEET", "dashboards": "DASHBOARD", "storyboards": "STORYBOARD"}
WORKBOOK_COMMANDS = {
    "/v0/workbook/worksheets:new": "new-worksheet",
    "/v0/workbook/dashboards:new": "new-dashboard",
    "/v0/workbook/storyboards:new": "new-storyboard",
    "/v0/workbook:undo": "undo",
    "/v0/workbook:redo": "redo",
}
CUBE_CONNECTIONS = {"msolap", "essbase", "sapbw"}
MIME_ALIASES = {alias: "image/jpeg" for alias in ("image/jpeg", "image/jpg", "jpeg", "jpg")} | {
    "image/png": "image/png", "png": "image/png"}
ROUTE_MISSING = "No route matches the request path."
# Seconds a save, close or export may run before the bridge answers 202 with a pollable operation.
SYNC_WINDOW = 10
OPERATION_RETENTION = 3600
# Releases Tableau 2026.3.0 can down-save to: the export-as-version table in tabui.dll, as Tableau's
# internal values (the customer release minus 2000; 10.x releases keep their number).
PRIOR_VERSIONS = (
    "10.2 10.3 10.4 10.5 18.1 18.2 18.3 19.1 19.2 19.3 19.4 20.1 20.2 20.3 20.4 21.1 21.2 21.3 21.4 "
    "22.1 22.2 22.3 22.4 23.1 23.2 23.3 24.1 24.2 24.3 25.1 25.2 25.3 26.1 26.2"
).split()
UNZIPPED_PACKAGE = "tableauunzippedpackagesrc:///"
# TABLEAU_MCP_ROOT selects the official MCP checkout (as in replica/relay.mjs); default is the one beside the main
# checkout of this repository, also from a worktree.
MCP_SPEC = mcp_root() / "src" / "desktop" / "externalApi" / "__fixtures__" / "externalClientApi-openapi.json"
BRIDGE_PATHS = {
    "/v0/bridge/commands:run": {"post": {
        "operationId": "runNativeCommand",
        "description": "Runs one Tableau command (tabdoc or tabui) as the tableau CLI sends it. Body {namespace, "
                       "command, parameters, show, timeout}: through invokeCommand, or by its registry id when the "
                       "API does not register the command (drop-on-shelf, drop-nowhere, set-primitive); described "
                       "commands are checked against the command catalogue first. With show, that sheet is shown "
                       "for the command (and the active sheet restored). Result: the command's result.",
        "responses": {"200": {"description": "Operation with the command's result, or FAILED with Tableau's answer."}},
    }},
    "/v0/bridge/uiMode": {"get": {
        "operationId": "getNativeUiMode",
        "description": "Whether Tableau shows the Data Source page (uiMode data-source: sheet commands fail there and "
                       "goto-sheet does nothing; run tabdoc:change-workbook-ui-mode) or a sheet (document).",
        "responses": {"200": {"description": "{uiMode}."}},
    }},
    "/v0/bridge/dialogs": {"get": {
        "operationId": "listNativeDialogs",
        "description": "The modal Qt dialog on top (objectName, title, className, messageText, buttons) and a native "
                       "file dialog being shown. Does not wait for the running operation, so it answers while a modal "
                       "dialog blocks every command. Native Qt dialogs only; web dialogs are not listed.",
        "responses": {"200": {"description": "{dialogs: []}."}},
    }},
    "/v0/bridge/dialogs:press": {"post": {
        "operationId": "pressNativeDialogButton",
        "description": "Clicks a button of the modal Qt dialog on top. Body {button}: its label, without the mnemonic "
                       "ampersand, ignoring case. Result: the dialog pressed and the dialogs still open.",
        "responses": {"200": {"description": "Operation with the pressed dialog and the remaining dialogs."}},
    }},
    "/v0/bridge/datasources/{id}/logicalTables/{logicalTableId}/data": {"get": {
        "operationId": "getNativeDatasourceTableData",
        "description": "Returns Tableau's native showDataTable JSON with serialized cells.",
        "parameters": [
            {"name": name, "in": "path", "required": True, "schema": {"type": "string"}}
            for name in ("id", "logicalTableId")
        ] + [{"name": "maxRows", "in": "query", "schema": {"type": "integer", "minimum": 1, "maximum": 10000}}],
        "responses": {"200": {"description": "Native showDataTable JSON."}},
    }},
    "/v0/bridge/storyboards/{id}:refreshPoints": {"post": {
        "operationId": "refreshNativeStoryPoints",
        "description": "Runs Tableau's native refresh-story-points command and returns its operation result.",
        "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}],
        "responses": {"200": {"description": "Native command operation."}},
    }},
    "/v0/bridge/worksheets/{id}:selectMarks": {"post": {
        "operationId": "selectNativeWorksheetMarks",
        "description": "Selects marks the way a click does (tabdoc select-by-value on the activated "
                       "worksheet). Body {marks: [{where: [{field, values}], pane}]}: a mark matches when "
                       "every where-field has one of its values and, with pane, lies in the pane of that "
                       "field; [] clears. With dashboard (a dashboard showing the worksheet) the marks are "
                       "selected in that dashboard, so its actions run as on a click. Result tupleIds.",
        "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}],
        "responses": {"200": {"description": "Operation with the selected tuple ids."}},
    }},
    "/v0/bridge/worksheets/{id}:cluster": {"post": {
        "operationId": "clusterNativeWorksheet",
        "description": "Analytics pane Cluster on the activated worksheet: body {clusters} adds a cluster of the "
                       "view's measures on Color (tabdoc create-adhoc-cluster; 0 = automatic count); "
                       "{clusters, field} sets the number of clusters of that cluster (set-number-of-clusters). "
                       "Result field, clusters.",
        "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}],
        "responses": {"200": {"description": "Operation with the cluster field."}},
    }},
    "/v0/bridge/worksheets/{id}:saveClusterGroup": {"post": {
        "operationId": "saveNativeClusterGroup",
        "description": "Drags a cluster of the activated worksheet to the Data pane (tabdoc "
                       "convert-adhoc-cluster): body {field}; result field, the new group.",
        "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}],
        "responses": {"200": {"description": "Operation with the group field."}},
    }},
    "/v0/bridge/dashboards/{id}:zoneBackground": {"post": {
        "operationId": "setNativeZoneBackground",
        "description": "Layout pane Background of a default-layout zone (tabdoc set-zone-style-background-color). "
                       "Body {zone, color}: color #rrggbb or #rrggbbaa, null = None (no fill of its own; a "
                       "document apply cannot take back the fill Tableau gives a new filter or parameter card). "
                       "Result zone, color as get-zone-style reads it.",
        "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}],
        "responses": {"200": {"description": "Operation with the zone's fill."}},
    }},
    "/v0/bridge/worksheets/{id}:cardStripSize": {"post": {
        "operationId": "resizeNativeCardStrip",
        "description": "Resize a worksheet card strip through its live CardManager. Body {card, size}.",
        "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}],
        "responses": {"200": {"description": "Native resize operation."}},
    }},
    "/v0/bridge/worksheets/{id}/dataSchema": {"get": {
        "operationId": "getNativeWorksheetDataSchema",
        "description": "Returns the worksheet's native data schema and blending fields.",
        "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}],
        "responses": {"200": {"description": "Native Tableau data schema."}},
    }},
    **{operation.path: operation.spec() for operation in NATIVE_OPERATIONS.values()},
}


def route_table():
    """(method, path template, handler name, fixed handler arguments) for every served route."""
    routes = [
        ("GET", "/openapi.json", "openapi", {}),
        ("GET", "/.well-known/oauth-protected-resource", "protected_resource", {}),
        ("GET", "/v0/", "root", {}),
        ("GET", "/v0/health", "native", {}),
        ("GET", "/v0/app", "app", {}),
        ("GET", "/v0/app/screenshot", "screenshot", {}),
        ("GET", "/v0/capabilities", "capabilities", {}),
        ("GET", "/v0/operations", "operations", {}),
        ("GET", "/v0/operations/{id}", "operation", {}),
        ("GET", "/v0/site", "native", {}),
        ("GET", "/v0/site/datasources", "native", {}),
        ("GET", "/v0/site/workbooks", "native", {}),
        ("GET", "/v0/workbook", "workbook", {}),
        ("POST", "/v0/workbook:save", "save_workbook", {}),
        ("POST", "/v0/workbook:close", "close_workbook", {}),
        ("POST", "/v0/workbook:exportAs", "export_workbook", {}),
        ("GET", DOCUMENT, "native", {}),
        ("POST", DOCUMENT + ":validate", "validate_document", {}),
        ("GET", "/v0/workbook/extensions", "workbook_extensions", {}),
        ("POST", GO_TO_SHEET, "go_to_sheet", {}),
        *[("POST", path, "workbook_command", {"command": command}) for path, command in WORKBOOK_COMMANDS.items()],
        ("GET", DATASOURCES, "datasource_list", {}),
        ("GET", DATASOURCES + "/{id}", "datasource_item", {}),
        ("GET", DATASOURCES + "/{id}/document", "datasource_document", {}),
        ("POST", DATASOURCES + "/{id}:validateCalculatedField", "validate_calculated_field", {}),
        ("GET", "/v0/workbook/worksheets/{id}/image", "worksheet_image", {}),
        ("GET", "/v0/workbook/dashboards/{id}/image", "dashboard_image", {}),
        ("GET", "/v0/workbook/storyboards/{id}/image", "storyboard_image", {}),
        ("GET", "/v0/workbook/worksheets/{id}/summaryData", "native", {}),
        ("GET", "/v0/workbook/worksheets/{id}/showMe", "show_me_options", {}),
        ("POST", "/v0/workbook/worksheets/{id}:showMe", "show_me", {}),
        ("POST", "/v0/workbook/worksheets/{id}:sort", "sort", {}),
        ("GET", "/v0/workbook/diagnostics", "workbook_diagnostics", {}),
        ("GET", "/v0/workbook/worksheets/{id}/diagnostics", "worksheet_diagnostics", {}),
        ("GET", "/v0/bridge/worksheets/{id}/dataSchema", "worksheet_schema", {}),
        ("POST", "/v0/bridge/storyboards/{id}:refreshPoints", "refresh_story_points", {}),
        ("POST", "/v0/bridge/worksheets/{id}:selectMarks", "select_marks", {}),
        ("POST", "/v0/bridge/worksheets/{id}:cluster", "cluster", {}),
        ("POST", "/v0/bridge/worksheets/{id}:saveClusterGroup", "save_cluster_group", {}),
        ("POST", "/v0/bridge/dashboards/{id}:zoneBackground", "zone_background", {}),
        *[("POST", operation.path, operation.handler or "native_operation",
           {} if operation.handler else {"operation": key})
          for key, operation in NATIVE_OPERATIONS.items()],
        ("POST", "/v0/bridge/commands:run", "run_raw_command", {}),
        ("GET", "/v0/bridge/uiMode", "ui_mode", {}),
        ("GET", "/v0/bridge/dialogs", "dialog_list", {}),
        ("POST", "/v0/bridge/dialogs:press", "dialog_press", {}),
        ("POST", "/v0/bridge/worksheets/{id}:cardStripSize", "worksheet_card_strip_size", {}),
        ("GET", "/v0/bridge/datasources/{id}/logicalTables/{logicalTableId}/data", "logical_data",
         {"category": "datasources", "native": True}),
    ]
    for kind in SHEET_LISTS:
        base = f"/v0/workbook/{kind}"
        routes += [
            ("GET", base, "sheet_list", {"kind": kind}),
            ("GET", base + "/{id}", "sheet_item", {"kind": kind}),
            ("GET", base + "/{id}/document", "sheet_document", {"kind": kind}),
            ("POST", base + "/{id}:delete", "edit_sheet", {"kind": kind, "action": "delete"}),
            ("POST", base + "/{id}:rename", "edit_sheet", {"kind": kind, "action": "rename"}),
        ]
    for kind in ("datasources", "worksheets"):
        base = f"/v0/workbook/{kind}/{{id}}/logicalTables"
        routes += [
            ("GET", base, "logical_tables", {"category": kind}),
            ("GET", base + "/{logicalTableId}/data", "logical_data", {"category": kind}),
        ]
    return routes


class Request:
    def __init__(self, method, path, body, content_type, user_agent, host):
        url = urlsplit(path)
        self.method = method
        self.path = path
        self.route = url.path
        self.query = parse_qs(url.query, keep_blank_values=True)
        self.body = body
        self.content_type = content_type
        self.user_agent = user_agent
        self.host = host


def discovery_dirs():
    root = Path(os.environ["LOCALAPPDATA"]) / "Tableau"
    return (root / "Tableau" / "ExternalApi", root / "ExternalApi")


def find_session(pid):
    for folder in discovery_dirs():
        path = folder / f"{pid}.json"
        if path.is_file():
            session = json.loads(path.read_text(encoding="utf-8-sig"))
            origin = urlsplit(session["baseUrl"])
            if (
                session["pid"] == pid and origin.scheme == "http" and origin.hostname == "127.0.0.1"
                and origin.port and not origin.username and not origin.password
                and origin.path in ("", "/") and not origin.query and not origin.fragment
            ):
                return session, origin.port
            break
    raise ValueError(f"No valid local Tableau discovery entry for PID {pid}.")


def list_sessions():
    pids = {
        int(path.stem) for folder in discovery_dirs() for path in folder.glob("*.json")
        if path.stem.isascii() and path.stem.isdecimal()
    }
    active = []
    for pid in sorted(pids):
        try:
            session, port = find_session(pid)
            status, _, _ = request_native(session, port, "GET", "/v0/health", timeout=1)
            if status == 200:
                active.append({
                    key: session[key] for key in ("pid", "applicationVersion", "apiVersion", "startedAt")
                    if key in session
                })
        except (OSError, HTTPException, ValueError, KeyError):
            continue
    return active


def request_native(session, port, method, path, body=None, content_type="application/json",
                   user_agent="tableau-api-bridge/1.0", timeout=15):
    headers = {"Authorization": f"Bearer {session['token']}", "User-Agent": user_agent}
    if body is not None:
        headers["Content-Type"] = content_type
    connection = HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        return response.status, dict(response.headers.items()), response.read()
    finally:
        connection.close()


RENDER_PENDING_ERROR = "8F2A4D91"
RENDER_SETTLE_TIMEOUT = 10
LEGEND_TRACKED_COMMANDS = {"show-hide-legend", "goto-sheet", "rename-sheet", "delete-sheet"}
TREND_MODEL_COMMAND = "get-trend-line-describe-pres-model"


class TableauSession:
    def __init__(self, pid):
        self.pid = pid
        self.discovery, self.port = find_session(pid)
        self.token = secrets.token_urlsafe(32)
        self.pane_fix = None
        self.exclusive = threading.Lock()
        self.attach_lock = threading.Lock()
        self.frida = None
        self.ui = None
        self.show_me_reader = None
        self.group_reader = None
        self.parameter_editor = None
        self.data_pane = None
        self.ui_busy = threading.Lock()
        self.registered = {}
        self.operations_lock = threading.Lock()
        self.saved_as = None
        self.hidden_legends = {}  # sheet -> {(legend type, legend names)} hidden through show-hide-legend
        self.restoring_legends = False
        status, _, body = self.request("GET", "/openapi.json")
        if status != 200:
            raise ValueError(f"Tableau OpenAPI request returned HTTP {status}.")
        native = json.loads(body)
        if native["info"]["version"] != NATIVE_API_VERSION:
            raise ValueError(f"This bridge targets Tableau External Client API {NATIVE_API_VERSION}.")
        published = json.loads(MCP_SPEC.read_text(encoding="utf-8"))
        self.api_version = published["info"]["version"]
        self.routes = []
        paths = {}
        for method, template, handler, arguments in route_table():
            # A path parameter never spans ':' so /{id}:action routes this bridge lacks stay unmatched.
            pattern = re.compile(re.sub(r"\\\{(\w+)\\\}", r"(?P<\1>[^/:]+)", re.escape(template)))
            self.routes.append((method, pattern, getattr(self, handler), arguments))
            source = BRIDGE_PATHS if template in BRIDGE_PATHS else (
                published["paths"] if template in published["paths"] else native["paths"])
            paths.setdefault(template, {})[method.lower()] = copy.deepcopy(source[template][method.lower()])
        for kind in SHEET_LISTS:
            for action in ("delete", "rename"):
                operation = paths[f"/v0/workbook/{kind}/{{id}}:{action}"]["post"]
                operation["description"] = (
                    "Renames a sheet by id. The name must be nonblank and unique." if action == "rename"
                    else "Deletes a sheet by id. The bridge rejects deletion of the last sheet."
                )
                operation["responses"]["409"] = {
                    "description": "The requested sheet change conflicts with the current workbook."
                }
        components = copy.deepcopy(published["components"])
        for group, definitions in native.get("components", {}).items():
            for name, definition in definitions.items():
                components.setdefault(group, {}).setdefault(name, definition)
        self.spec = {**published, "paths": paths, "components": components}
        self.capabilities = {
            operation["operationId"]: {"requiresServer": path.startswith("/v0/site")}
            for path, methods in paths.items() for operation in methods.values()
        }

    # Dispatch -------------------------------------------------------------------------------

    def dispatch(self, method, path, body=None, content_type="application/json",
                 user_agent="tableau-api-bridge/1.0", host=None):
        url = urlsplit(path)
        if not path.startswith("/") or url.netloc or url.scheme or url.fragment:
            return problem(400, "invalid-request-body", "Expected a local API path.")
        request = Request(method, path, body, content_type, user_agent, host)
        allowed = False
        for route_method, pattern, handler, arguments in self.routes:
            match = pattern.fullmatch(url.path)
            if match is None:
                continue
            if route_method != method:
                allowed = True
                continue
            parameters = {key: unquote(value) for key, value in match.groupdict().items()}
            response = handler(request, **parameters, **arguments)
            break
        else:
            response = (problem(405, "method-not-allowed", "The HTTP method is not allowed for this path.")
                        if allowed else route_missing())
        return complete_response(response, url.path)

    def request(self, method, path, body=None, content_type="application/json",
                user_agent="tableau-api-bridge/1.0", timeout=None):
        if timeout is None:
            route = urlsplit(path).path
            timeout = 45 if method == "GET" and route.startswith("/v0/workbook/") and route.endswith("/image") else 15
        return request_native(self.discovery, self.port, method, path, body, content_type, user_agent, timeout)

    def invoke(self, command, parameters, namespace="tabdoc", timeout=15):
        status, headers, data = self.request("POST", "/v0/app:invokeCommand", json.dumps({
            "namespace": namespace, "command": command, "parameters": parameters,
        }).encode(), timeout=timeout)
        if namespace == "tabdoc" and status == 200 and command in LEGEND_TRACKED_COMMANDS:
            self.track_legends(command, parameters, data)
        return status, headers, data

    def command_result(self, command, parameters, namespace="tabdoc", timeout=15):
        """Run a native command and return its result; raise ValueError when it does not succeed."""
        status, _, data = self.invoke(command, parameters, namespace, timeout)
        operation = json.loads(data) if status == 200 else {}
        if operation.get("state") != "SUCCEEDED":
            raise ValueError(f"Tableau command {namespace}:{command} did not succeed (HTTP {status}).")
        return operation.get("result") or {}

    def native(self, request, **_):
        return self.request(request.method, request.path, request.body, request.content_type, request.user_agent)

    def native_json(self, path):
        status, headers, data = self.request("GET", path)
        if status != 200:
            return None, (status, headers, data)
        return json.loads(data), None

    # Discovery and app ---------------------------------------------------------------------

    def openapi(self, request):
        return json_response(200, self.spec)

    def capabilities(self, request):
        return json_response(200, {"capabilities": self.capabilities})

    def protected_resource(self, request):
        body, failure = self.native_json(request.path)
        if failure:
            return failure
        return json_response(200, {"resource": f"http://{request.host}" if request.host else "", **body})

    def root(self, request):
        body, failure = self.native_json(request.path)
        if failure:
            return failure
        return json_response(200, {**body, "apiVersion": self.api_version})

    def app(self, request):
        body, failure = self.native_json(request.path)
        if failure:
            return failure
        mode = self.command_result("get-is-presentation-mode", {}, namespace="tabui")
        return json_response(200, {**body, "isPresentationMode": mode["isPresentationMode"]})

    def live_operations(self):
        """Registered operations, newest first, dropping those finished over an hour ago."""
        cutoff = datetime.now(timezone.utc).timestamp() - OPERATION_RETENTION
        with self.operations_lock:
            for identifier, operation in list(self.registered.items()):
                if "completedAt" in operation and datetime.fromisoformat(operation["completedAt"]).timestamp() < cutoff:
                    del self.registered[identifier]
            return [dict(operation) for operation in reversed(self.registered.values())]

    def operations(self, request):
        state, kind = (request.query.get(name, [None])[0] for name in ("state", "kind"))
        listed = [
            operation for operation in self.live_operations()
            if state in (None, operation["state"]) and kind in (None, operation["kind"])
        ]
        body = {"operations": [{key: value for key, value in item.items() if key != "result"} for item in listed]}
        if any(item["state"] == "RUNNING" for item in listed):
            available, blocking, progress = self.ui.snapshot()
            body.update(blockingWindows=blocking, progressWindows=progress, uiSnapshotAvailable=available)
        return json_response(200, body)

    def operation(self, request, id):
        operation = next((item for item in self.live_operations() if item["id"] == id), None)
        if operation is None:
            return problem(404, "operation-not-found", "No operation matched the requested id.")
        headers = {"X-Tableau-Operation-Id": id}
        if operation["state"] == "RUNNING":
            available, blocking, progress = self.ui.snapshot()
            operation["uiSnapshotAvailable"] = available
            operation.update({key: value for key, value in (("blockingWindows", blocking), ("progressWindows", progress)) if value})
            headers["Retry-After"] = "1"
        status, response_headers, data = json_response(200, operation)
        return status, {**response_headers, **headers}, data

    def screenshot(self, request):
        output_path = request.query.get("outputPath", [""])[0]
        output = Path(output_path)
        if (not output.is_absolute() or output_path.endswith(("/", "\\"))
                or any(part in {".", ".."} for part in re.split(r"[/\\]", output_path))):
            return problem(400, "invalid-query-parameter", "Expected an absolute outputPath directory.")
        if not output.is_dir():
            return problem(500, "operation-failed", "The screenshot output directory does not exist.")
        status, _, data = self.invoke("take-all-screenshots", {"HideMouse": True}, namespace="tabui")
        if status != 200:
            return problem(502, "capture-failed", f"Native screenshot returned HTTP {status}.")
        operation = json.loads(data)
        capture = operation.get("result", {}).get("tempFilePath")
        if operation.get("state") != "SUCCEEDED" or not isinstance(capture, str) or not Path(capture).is_absolute():
            return problem(502, "capture-failed", "Tableau did not return a screenshot directory.")
        directory = Path(capture).resolve()
        # Tableau writes it under its own TEMP: the system one, or the launched tree's folder in the
        # work root's Tableau TEMP folder (tableau_work_root).
        from tableau_work_root import temp_root as tableau_temp_root
        roots = {Path(tempfile.gettempdir()).resolve(), tableau_temp_root().resolve()}
        if (not directory.is_dir() or directory in roots
                or not any(directory.is_relative_to(root) for root in roots)):
            return problem(502, "capture-failed", "Tableau returned an unexpected screenshot directory.")
        files = sorted(
            path for path in directory.glob("ScreenShot_*.png")
            if re.fullmatch(r"ScreenShot_\d+\.png", path.name) and path.is_file() and not path.is_symlink()
        )
        written = []
        try:
            for path in files:
                destination = output / path.name
                shutil.copyfile(path, destination)
                written.append(str(destination))
        finally:
            for path in files:
                path.unlink(missing_ok=True)
            if not any(directory.iterdir()):
                directory.rmdir()
        return json_response(200, {"filePaths": written})

    # Sheets --------------------------------------------------------------------------------

    def sheet_inventory(self):
        names = []
        for kind in SHEET_LISTS:
            status, _, data = self.request("GET", f"/v0/workbook/{kind}")
            if status != 200:
                raise ValueError(f"Tableau could not list {kind}: HTTP {status}.")
            names.extend((item["name"], parse_id(item["id"]), kind) for item in json.loads(data)[kind])
        return names

    def sheet_name(self, sheet_id, kind=None):
        target = parse_id(sheet_id)
        return resolve_sheet(self.sheet_inventory(), target, kind) if target else None

    def active_sheet(self):
        return self.command_result("get-active-sheet", {})["sheet"]

    def sheet_tabs(self):
        """[(name, hidden)] of every sheet in tab order, from the native sheet lists' index and hidden."""
        tabs = []
        for kind in SHEET_LISTS:
            status, _, data = self.request("GET", f"/v0/workbook/{kind}")
            if status != 200:
                raise ValueError(f"Tableau could not list {kind}: HTTP {status}.")
            tabs += [(item["index"], item["name"], bool(item.get("hidden"))) for item in json.loads(data)[kind]]
        return [(name, hidden) for _, name, hidden in sorted(tabs)]

    def window_card_list(self, name):
        """[(type, param)] of the cards in the worksheet's window (marks, filters, pages, rows, columns, title,
        caption and the legends: color, shape, size, map), from the workbook document."""
        document, _ = self.workbook_document()
        with document:
            root = ET.fromstring(document.toxml())
        window = next((w for w in root.findall("windows/window")
                       if w.get("class") == "worksheet" and w.get("name") == name), None)
        if window is None:
            raise ValueError(f"No window of worksheet {name}.")
        return [(card.get("type"), card.get("param")) for card in window.iter("card")]

    def window_cards(self, name):
        """The card types in the worksheet's window."""
        return {card for card, _ in self.window_card_list(name)}

    def track_legends(self, command, parameters, data):
        """Remember which legends a successful show-hide-legend hid, and move or drop them with their sheet.

        Tableau puts a hidden legend card back whenever its sheet is shown again (goto-sheet): a hide that only lives
        in the window does not survive a sheet switch. restore_hidden_legends hides them again after each goto-sheet."""
        try:
            if json.loads(data).get("state") != "SUCCEEDED":
                return
        except (ValueError, AttributeError):
            return
        sheet = parameters.get("worksheet") or parameters.get("Sheet") or parameters.get("sheet")
        if command == "show-hide-legend" and isinstance(parameters.get("legend-names"), list):
            key = (parameters.get("legend-type"), tuple(parameters["legend-names"]))
            hidden = self.hidden_legends.setdefault(sheet, set())
            (hidden.discard if parameters.get("show-legend") else hidden.add)(key)
        elif command == "rename-sheet" and sheet in self.hidden_legends:
            self.hidden_legends[parameters.get("new-sheet")] = self.hidden_legends.pop(sheet)
        elif command == "delete-sheet":
            self.hidden_legends.pop(sheet, None)
        elif command == "goto-sheet":
            self.restore_hidden_legends(sheet)

    def restore_hidden_legends(self, sheet):
        """Hide again the legends of `sheet` that Tableau put back when it showed the sheet."""
        wanted = self.hidden_legends.get(sheet)
        if not wanted or self.restoring_legends:
            return
        self.restoring_legends = True
        try:
            shown = self.window_card_list(sheet)
            for kind, names in sorted(wanted, key=repr):
                if any(card == kind and param in names for card, param in shown):
                    self.command_result("show-hide-legend", {"worksheet": sheet, "legend-type": kind,
                                                             "legend-names": list(names), "show-legend": False})
        except ValueError:
            pass  # the sheet has no window yet (a dashboard or a story): nothing to hide
        finally:
            self.restoring_legends = False

    def title_shown(self, name):
        return "title" in self.window_cards(name)

    def complete_sheets(self, kind, items, active):
        for item in items:
            item["type"] = SHEET_TYPES[kind]
            item["isActiveSheet"] = item["name"] == active
            item.setdefault("index", None)
        return items

    def workbook(self, request):
        body, failure = self.native_json(request.path)
        if failure:
            return failure
        # After a Save As through this API the location is the saved path (native Desktop keeps the
        # extracted .twb of an opened packaged workbook) while Tableau still saves to that path.
        if self.saved_as is not None:
            if same_path(self.ui.state()["savePath"] or "", self.saved_as):
                body["location"] = self.saved_as
            else:
                self.saved_as = None
        active = self.active_sheet()
        for kind in SHEET_LISTS:
            self.complete_sheets(kind, body.setdefault(kind, []), active)
        return json_response(200, body)

    def sheet_list(self, request, kind):
        body, failure = self.native_json(request.path)
        if failure:
            return failure
        self.complete_sheets(kind, body[kind], self.active_sheet())
        return json_response(200, body)

    def sheet_item(self, request, kind, id):
        body, failure = self.native_json(request.path)
        if failure:
            return failure
        self.complete_sheets(kind, [body], self.active_sheet())
        return json_response(200, body)

    def go_to_sheet(self, request):
        try:
            sheet_id = json.loads(request.body)["id"]
        except (ValueError, TypeError, KeyError):
            return problem(400, "invalid-request-body", "Expected a sheet id.")
        name = self.sheet_name(sheet_id)
        if name is None:
            return problem(404, "sheet-not-found", "No sheet matched the requested id.")
        return self.invoke("goto-sheet", {"Sheet": name})

    def workbook_command(self, request, command):
        if command.startswith("new-") and "index" in request.query:
            return problem(501, "unsupported-parameter", "Sheet insertion by tab index is unavailable.")
        return self.invoke(command, {})

    def edit_sheet(self, request, kind, action, id):
        target = parse_id(id)
        inventory = self.sheet_inventory() if target else []
        name = resolve_sheet(inventory, target, kind)
        if name is None:
            return problem(404, "sheet-not-found", "No sheet matched the requested id.")
        if action == "delete":
            if len(inventory) == 1:
                return problem(409, "last-sheet", "The last sheet cannot be deleted through this bridge.")
            return self.invoke("delete-sheet", {"Sheet": name})
        try:
            new_name = json.loads(request.body)["name"]
            if not isinstance(new_name, str) or not new_name.strip():
                raise ValueError("Expected a nonblank name.")
        except (ValueError, TypeError, KeyError):
            return problem(400, "invalid-request-body", "Expected a nonblank sheet name.")
        if any(item == new_name and identifier != target for item, identifier, _ in inventory):
            return problem(409, "sheet-name-in-use", "A sheet already uses that name.")
        return self.invoke("rename-sheet", {"Sheet": name, "new-sheet": new_name})

    def refresh_story_points(self, request, id):
        name = self.sheet_name(id, "storyboards")
        if name is None:
            return problem(404, "sheet-not-found", "No storyboard matched the requested id.")
        return self.invoke("refresh-story-points", {"storyboard": name})

    # Selection -----------------------------------------------------------------------------

    def select_marks(self, request, id):
        kind = "tabdoc:select-by-value"
        try:
            body = json.loads(request.body)
            marks, dashboard = body["marks"], body.get("dashboard")
            if set(body) - {"marks", "dashboard"} or not (dashboard is None or isinstance(dashboard, str) and dashboard):
                raise ValueError
            if not isinstance(marks, list) or not all(
                    isinstance(group, dict) and set(group) <= {"where", "pane"}
                    and isinstance(group.get("where"), list) and group["where"]
                    and isinstance(group.get("pane", ""), str)
                    and all(isinstance(item, dict) and set(item) == {"field", "values"}
                            and isinstance(item["field"], str) and isinstance(item["values"], list)
                            and item["values"] and all(isinstance(value, str) for value in item["values"])
                            for item in group["where"])
                    for group in marks):
                raise ValueError
        except (ValueError, TypeError, KeyError):
            return problem(400, "invalid-request-body",
                           "Expected marks: [{where: [{field, values: [string]}], pane?}] ([] clears), dashboard?.")
        if parse_id(id) is None:
            return problem(404, "sheet-not-found", "The worksheet id is malformed.")
        name = self.sheet_name(id, "worksheets")
        if name is None:
            return failed_operation(kind, "No worksheet matched the requested id.")
        visual = {"visual-id-pres-model": {"worksheet": name, **({"dashboard": dashboard} if dashboard else {})}}
        if dashboard and dashboard not in {sheet for sheet, _, sheets in self.sheet_inventory() if sheets == "dashboards"}:
            return failed_operation(kind, f"No dashboard named {dashboard!r}.")
        with self.exclusive:
            captions, failure = self.field_captions(marks)
            if failure:
                return failed_operation(kind, failure)
            active = self.active_sheet()
            if dashboard:
                # In a dashboard the selection is the dashboard's: show it, select there, and its
                # actions run (filter targets get their action filter, as a click gives them).
                self.command_result("goto-sheet", {"Sheet": dashboard})
                name = dashboard
            else:
                # Desktop writes a sheet's selection into the workbook document from its live view. After
                # a whole-document apply the view of a sheet shown before it no longer writes there until
                # the sheet is shown, left and shown again (live: one goto-sheet was not enough).
                other = active if active != name else next(
                    (sheet for sheet, _, _ in self.sheet_inventory() if sheet != name), None)
                for sheet in (name, other, name) if other else (name,):
                    self.command_result("goto-sheet", {"Sheet": sheet})
            try:
                if not marks:
                    self.command_result("clear-selected-marks", visual)
                    selected = set()
                else:
                    selected = set()
                    for group in marks:
                        matched = None
                        for item in group["where"]:
                            ids, failure = self.tuples_with_values(visual, captions[item["field"]], item["values"],
                                                                   group.get("pane"))
                            if failure:
                                return failed_operation(kind, failure)
                            matched = ids if matched is None else matched & ids
                        selected |= matched
                    if not selected:
                        self.command_result("clear-selected-marks", visual)
                        return failed_operation(kind, "No mark matches the requested values.")
                    self.command_result("select-by-value", {**visual, "selection-update-type": "select-replace",
                                                            "selection": {"selectionType": "tuples",
                                                                          "objectIds": sorted(selected)}})
                live = self.command_result("get-selection-info", visual)["selectionList"]
                ids = {i for item in live if item["selectionType"] == "tuples" for i in item["objectIds"]}
                if ids != selected:
                    return failed_operation(kind, f"Tableau selected tuples {sorted(ids)}, not {sorted(selected)}.")
            finally:
                if active != name:
                    self.command_result("goto-sheet", {"Sheet": active})
        stamp = now()
        return operation_response(200, {
            "id": f"op_{uuid4()}", "kind": kind, "state": "SUCCEEDED", "createdAt": stamp, "updatedAt": stamp,
            "completedAt": stamp, "warnings": [], "result": {"tupleIds": sorted(selected)}})

    def scene_label_at(self, worksheet, point, tuple_id=None):
        elements = self.command_result("hit-test-scene", {
            "worksheet": worksheet, "pt1": point, "hit-test-style": "label-test",
        }).get("sceneElements", [])
        return next((element for element in elements if element.get("sceneModelDetailEnum") == "label-detail"
                     and element.get("sceneModelHitType") == "exact-hit" and type(element.get("tupleId")) is int
                     and (tuple_id is None or element["tupleId"] == tuple_id)), None)

    def move_mark_label(self, request, id):
        op = NATIVE_OPERATIONS["move-mark-label"]
        body = json_object(request.body)
        issue = op.problem(body)
        if issue:
            return problem(400, "invalid-request-body", issue)
        moved, failure, checkpoint = None, None, None
        with self.exclusive, self.ui_busy:
            name = self.sheet_name(id, "worksheets")
            if name is None:
                return problem(404, "sheet-not-found", "No worksheet matched the requested id.")
            actions = self.label_gesture_actions(name)
            if actions:
                return failed_operation(op.kind, f"Moving this label would trigger select or hover actions: {', '.join(actions)}.")
            ui = self.desktop_ui()
            active, selection = self.active_sheet(), None
            visual = {"worksheet": name}
            with ui.operation(guard=True) as report:
                try:
                    checkpoint = (self.command_result("get-undo-position", {})["undoPosition"],
                                  op.undo_signature(self, name, body))
                    if active != name:
                        self.command_result("goto-sheet", {"sheet": name})
                    self.settle_render()
                    source, target = body["from"], body["to"]
                    original = self.scene_label_at(name, source, body.get("tupleId"))
                    if original is None:
                        raise ValueError("The source point does not hit the requested mark label.")
                    tuple_id = original["tupleId"]
                    existing = self.scene_label_at(name, target)
                    if existing is not None and existing["tupleId"] != tuple_id:
                        raise ValueError("The destination point already hits another mark label.")
                    geometry = ui.call("markLabelGeometry", {"worksheetName": name}, timeout=10)
                    if any(point["x"] >= geometry["width"] or point["y"] >= geometry["height"]
                           for point in (source, target)):
                        raise ValueError("Both points must be inside the displayed worksheet scene.")
                    if original.get("markState") != "markStateSelected":
                        selected = self.command_result("get-selection-info", visual).get("selectionList", [])
                        if any(item.get("objectIds") and item.get("selectionType") != "tuples" for item in selected):
                            raise ValueError("The worksheet has an active selection of objects other than marks.")
                        selection = sorted({value for item in selected for value in item.get("objectIds", [])})
                        self.set_label_gesture_selection(visual, [tuple_id])
                        self.settle_render()
                        selected_label = self.scene_label_at(name, source, tuple_id)
                        if self.active_sheet() != name or (selected_label or {}).get("markState") != "markStateSelected":
                            raise ValueError("Tableau did not keep the source mark selected on this worksheet.")
                    self.drag_scene_label(ui, geometry, source, target)
                    self.settle_render()
                    moved = self.scene_label_at(name, target, tuple_id)
                    if (not moved or moved.get("paneId") != original.get("paneId")
                            or scene_label_bounds(moved) == scene_label_bounds(original)):
                        raise ValueError("Tableau did not move the same label to the destination.")
                except (KeyError, RuntimeError, TimeoutError, ValueError) as error:
                    failure = str(error)
                finally:
                    try:
                        try:
                            if selection is not None:
                                self.set_label_gesture_selection(visual, selection)
                        finally:
                            if self.active_sheet() != active:
                                self.command_result("goto-sheet", {"sheet": active})
                    except (RuntimeError, TimeoutError, ValueError) as error:
                        failure = f"{failure + ' ' if failure else ''}Could not restore the prior selection or sheet: {error}"
            failure = dialog_failure(report) or failure
            if failure and checkpoint is not None:
                try:
                    self.restore_native_operation(op, active, name, body, checkpoint)
                except (KeyError, RuntimeError, TimeoutError, ValueError) as error:
                    failure = f"{failure} Could not verify restoration of the original mark labels: {error}"
        if failure:
            return failed_operation(op.kind, failure)
        return succeeded_operation(op.kind, {"worksheet": name, "tupleId": moved["tupleId"],
                                            "bounds": scene_label_bounds(moved)})

    def mark_label_signature(self, worksheet):
        document, _ = self.workbook_document()
        with document:
            sheet = next((sheet for group in children(document.documentElement, "worksheets")
                          for sheet in children(group, "worksheet") if sheet.getAttribute("name") == worksheet), None)
            if sheet is None:
                raise ValueError(f"No worksheet named {worksheet!r} when checking mark label positions.")
            return tuple(xml_signature(labels) for labels in sheet.getElementsByTagName("mark-labels"))

    def label_gesture_actions(self, worksheet):
        """Find actions that can run while selecting or dragging a label on a standalone worksheet."""
        document, _ = self.workbook_document()
        matches = []
        with document:
            for container in children(document.documentElement, "actions"):
                for action in action_elements(container):
                    activation = next(children(action, "activation"), None)
                    if (action.getAttribute("enabled") == "false" or activation is None
                            or activation.getAttribute("type") not in ("on-select", "on-hover")):
                        continue
                    source = next(children(action, "source"), None)
                    if source is not None and (source.getAttribute("dashboard")
                            or source.getAttribute("worksheet") not in ("", worksheet)
                            or any(excluded.getAttribute("name") == worksheet
                                   for excluded in children(source, "exclude-sheet"))):
                        continue
                    matches.append(action.getAttribute("caption") or action.getAttribute("name"))
        return matches

    def set_label_gesture_selection(self, visual, tuples):
        if tuples:
            self.command_result("select-by-value", {**visual, "selection-update-type": "select-replace",
                                "selection": {"selectionType": "tuples", "objectIds": tuples}})
        else:
            self.command_result("clear-selected-marks", visual)

    @staticmethod
    def drag_scene_label(ui, geometry, source, target):
        def post(phase, point):
            return ui.call("postMarkLabelMouse", {"phase": phase, "geometry": geometry, **point}, timeout=10)

        post("hover", source)
        time.sleep(0.35)
        try:
            post("press", source)
            time.sleep(0.30)
            for step in range(1, 9):
                post("move", {axis: source[axis] + (target[axis] - source[axis]) * step / 8 for axis in ("x", "y")})
                time.sleep(0.10)
        finally:
            post("release", target)
        time.sleep(0.35)

    # Clusters ------------------------------------------------------------------------------

    def cluster(self, request, id):
        kind = "tabdoc:create-adhoc-cluster"
        body = json_object(request.body)
        if (body is None or set(body) - {"clusters", "field"} or not isinstance(body.get("clusters"), int)
                or isinstance(body.get("clusters"), bool) or body["clusters"] < 0
                or ("field" in body and (not isinstance(body["field"], str) or parse_field(body["field"]) is None))):
            return problem(400, "invalid-request-body",
                           "Expected {clusters: integer >= 0, field?: [datasource].[cluster field]}.")
        if "field" in body:
            kind = "tabdoc:set-number-of-clusters"

        def run(name):
            if "field" not in body:
                spec = self.command_result("create-adhoc-cluster", {
                    "worksheet": name, "visual-id-pres-model": {"worksheet": name}, "size": body["clusters"]})
                return spec["clusteringSpec"]["statsAnalyticSpec"]["fn"]
            self.command_result("set-number-of-clusters",
                                {"fn": body["field"], "size": body["clusters"], "worksheet": name})
            return body["field"]

        def check(name, field):
            spec = self.command_result("get-cluster-spec-pres-model", {"worksheet": name, "column-name": field})
            if spec.get("clusteringSpec", {}).get("size") != body["clusters"]:
                return f"Tableau reports {spec.get('clusteringSpec', {}).get('size')} clusters for {field}."
            return None

        return self.on_worksheet(kind, id, run, check, lambda field: {"field": field, "clusters": body["clusters"]})

    def save_cluster_group(self, request, id):
        kind = "tabdoc:convert-adhoc-cluster"
        body = json_object(request.body)
        if body is None or set(body) != {"field"} or not isinstance(body["field"], str) or parse_field(
                body["field"]) is None:
            return problem(400, "invalid-request-body", "Expected {field: [datasource].[cluster field]}.")

        def run(name):
            fields = self.command_result("convert-adhoc-cluster", {"worksheet": name, "field-names": [body["field"]]})
            return (fields.get("fieldNames") or [None])[0]

        def check(_, field):
            # Desktop answers the same name when it did not convert (e.g. a field that is no cluster).
            return f"Tableau did not save {body['field']} as a group." if field in (None, body["field"]) else None

        return self.on_worksheet(kind, id, run, check, lambda field: {"field": field})

    # Groups ----------------------------------------------------------------------------------

    def group_definition(self, datasource, field):
        """(fn, [(group name, [member])], Other group name or None) of a group field in the live document.

        field is the group column's name ([Customer ID (clusters)]) or caption; values are written as
        Tableau shows them (a string literal without its quotes).
        """
        status, _, raw = self.request("GET", DOCUMENT)
        if status != 200:
            raise ValueError(f"Tableau returned HTTP {status} for the workbook document.")
        root = ET.fromstring(raw)
        source = next((s for s in root.findall("./datasources/datasource") if s.get("name") == datasource), None)
        columns = [] if source is None else [
            column for column in source.findall("column")
            if field in (column.get("name"), column.get("name", "")[1:-1], column.get("caption"),
                         f"[{column.get('caption')}]")
            and column.find("calculation") is not None
            and column.find("calculation").get("class") == "categorical-bin"]
        if len(columns) != 1:
            return None
        calculation = columns[0].find("calculation")
        groups = [(literal_text(group.get("value")), [literal_text(value.text) for value in group.findall("value")])
                  for group in calculation.findall("bin")]
        other = calculation.get("default")
        return (f"[{datasource}].{columns[0].get('name')}", groups,
                literal_text(other) if other is not None else None)

    def group_items(self, fn):
        """Open the Edit Group model of fn and return its displayable items [(type, bin id, text)]."""
        session = self.frida_session()
        with self.attach_lock:
            if self.group_reader is None:
                from tableau_group_editor import attach_group_items
                self.group_reader = attach_group_items(process_image(self.pid), session)
        return self.group_reader.read(lambda: self.command_result("categorical-bin-edit", {"fn": fn}))

    def zone_background(self, request, id):
        """Layout pane Background of a dashboard zone; None (null) removes the zone's own fill."""
        kind = "tabdoc:set-zone-style-background-color"
        body = json_object(request.body)
        color = (body or {}).get("color")
        if (body is None or set(body) != {"zone", "color"} or not isinstance(body["zone"], int)
                or isinstance(body["zone"], bool)
                or not (color is None or isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", color))):
            return problem(400, "invalid-request-body", "Expected {zone: zone id, color: #rrggbb[aa] | null}.")
        if parse_id(id) is None:
            return problem(404, "sheet-not-found", "The dashboard id is malformed.")
        name = self.sheet_name(id, "dashboards")
        if name is None:
            return failed_operation(kind, "No dashboard matched the requested id.")
        with self.exclusive:
            try:
                self.command_result("set-zone-style-background-color", {
                    "color": color or "#00000000", "zone-id": body["zone"], "dashboard": name})
                box = self.command_result("get-zone-style", {"dashboard": name, "zone-id": body["zone"]})["styledBox"]
            except (ValueError, KeyError) as error:
                return failed_operation(kind, str(error))
        if box.get("hasFill") != (color is not None):
            return failed_operation(kind, f"Tableau reports the zone fill {box.get('fillColor')} (hasFill {box.get('hasFill')}).")
        stamp = now()
        return operation_response(200, {
            "id": f"op_{uuid4()}", "kind": kind, "state": "SUCCEEDED", "createdAt": stamp, "updatedAt": stamp,
            "completedAt": stamp, "warnings": [],
            "result": {"zone": body["zone"], "color": box.get("fillColor") if box.get("hasFill") else None}})

    def native_operation(self, request, operation, id=None):
        """Run a NATIVE_OPERATIONS entry (tableau_native_ops): check the body, resolve the sheet, then run the
        entry's commands in order under the UI guard; with op.shown true, with the worksheet shown (and the
        active sheet restored after)."""
        op = NATIVE_OPERATIONS[operation]
        body = json_object(request.body)
        problem_text = op.problem(body)
        if problem_text:
            return problem(400, "invalid-request-body", problem_text)
        name = None
        if op.scope != "workbook":
            noun = "worksheet" if op.scope == "worksheet" else "sheet"
            if parse_id(id) is None:
                return problem(404, "sheet-not-found", f"The {noun} id is malformed.")
            name = self.sheet_name(id, "worksheets" if op.scope == "worksheet" else None)
            if name is None:
                return failed_operation(op.kind, f"No {noun} matched the requested id.")
        failure, result, checkpoint, late_dialogs = None, None, None, set()
        with self.exclusive, self.ui_busy:
            ui = self.desktop_ui()
            with ui.operation(guard=True) as report:
                active = self.active_sheet() if op.shown and op.shown(body) else name
                try:
                    # Tableau records sheet activation in the undo history.
                    if op.undo_signature:
                        checkpoint = (self.command_result("get-undo-position", {})["undoPosition"],
                                      op.undo_signature(self, name, body))
                    if active != name:
                        self.command_result("goto-sheet", {"Sheet": name})
                    if op.settle:
                        self.settle_render()
                    outputs = []
                    for step in op.commands(self, name, body):
                        if late_dialog := LATE_DIALOG_COMMANDS.get(step[0]):
                            late_dialogs.add(late_dialog)
                        with ui.wait_for_dialog_close(late_dialog, LATE_DIALOG_WAIT) if late_dialog else nullcontext():
                            outputs.append(self.run_command(*step))
                    result = (op.result(self, name, body, outputs) if op.result
                              else {"worksheet": name} if op.scope == "worksheet" else {})
                except (ValueError, KeyError, RuntimeError) as error:
                    failure = str(error)
                finally:
                    if active != name:
                        try:
                            self.command_result("goto-sheet", {"Sheet": active})
                        except (ValueError, KeyError, RuntimeError) as error:
                            failure = f"{failure + ' ' if failure else ''}Could not restore sheet {active!r}: {error}"
            failure = dialog_failure(report, ignore=next(iter(late_dialogs), None)) or failure
            if failure and checkpoint is not None:
                try:
                    self.restore_native_operation(op, active, name, body, checkpoint)
                except (ValueError, KeyError, RuntimeError) as error:
                    failure = f"{failure} Rollback failed: {error}"
        if failure:
            return failed_operation(op.kind, failure)
        return succeeded_operation(op.kind, result)

    def restore_native_operation(self, op, active, name, body, checkpoint):
        """Undo only the failed operation while its exclusive session lock is still held."""
        position, signature = checkpoint
        with self.desktop_ui().operation(guard=True) as report:
            current = self.command_result("get-undo-position", {})["undoPosition"]
            if current > position:
                self.command_result("undo", {"undo-position": position})
                current = self.command_result("get-undo-position", {})["undoPosition"]
            if current != position:
                raise ValueError(f"Tableau did not return to undo position {position}.")
            if op.undo_signature(self, name, body) != signature:
                raise ValueError("Tableau did not restore the worksheet's original settings.")
            if self.active_sheet() != active:
                self.command_result("goto-sheet", {"Sheet": active})
        if failure := dialog_failure(report):
            raise ValueError(failure)

    def worksheet_page_setup(self, request, id):
        """Make the printed worksheet settings with File > Page Setup and verify the resulting model."""
        from tableau_desktop_ui import PAGE_SETUP
        from tableau_native_ops import page_setup_controls

        op = NATIVE_OPERATIONS["worksheet-page-setup"]
        body = json_object(request.body)
        problem_text = op.problem(body)
        if problem_text:
            return problem(400, "invalid-request-body", problem_text)
        name = self.sheet_name(id, "worksheets")
        if name is None:
            return problem(404, "sheet-not-found", "No worksheet matched the requested id.")
        failure, current = None, None
        with self.exclusive, self.ui_busy, self.desktop_ui().operation(guard=True, keep="PageSetupDialog") as report:
            try:
                current = self.command_result("get-page-setup-pres-model", {"sheet": name})["pageSetup"]
                changes = {key: value for key, value in body.items() if current.get(key) != value}
                if changes:
                    active = self.active_sheet()
                    try:
                        if active != name:
                            self.command_result("goto-sheet", {"Sheet": name})
                        ui = self.desktop_ui()
                        controls = page_setup_controls(changes)
                        ui.call("trigger", [PAGE_SETUP, "File"], timeout=5)
                        applied = False
                        try:
                            for _ in range(20):
                                applied = ui.call("applyPageSetup", controls, timeout=5)
                                if applied:
                                    break
                                time.sleep(0.25)
                        finally:
                            if not applied:
                                ui.call("closeStale", timeout=5)
                        if not applied:
                            raise ValueError("Tableau did not open the Page Setup dialog.")
                        current = self.command_result("get-page-setup-pres-model", {"sheet": name})["pageSetup"]
                    finally:
                        if active != name:
                            self.command_result("goto-sheet", {"Sheet": active})
                mismatches = {key: current.get(key) for key, value in body.items() if current.get(key) != value}
                if mismatches:
                    raise ValueError(f"Tableau's Page Setup kept these settings: {mismatches}.")
            except (ValueError, KeyError, RuntimeError, TimeoutError) as error:
                failure = str(error)
        failure = dialog_failure(report) or failure
        return (failed_operation(op.kind, failure) if failure else
                succeeded_operation(op.kind, {"worksheet": name, "pageSetup": current}))

    def run_command(self, command, parameters):
        """Run a tabdoc command: through invokeCommand, or by its registry id when the API does not register it.
        A described command's parameters are checked against its description first."""
        from tableau_data_pane import UNREGISTERED_COMMANDS
        if command == "menu-item":  # a menu item run by the id Tableau gave it: parameters {id, parameters}
            return self.run_menu_command(parameters["id"], parameters["parameters"])
        if command == "menu-action":  # trigger the action itself when its checked state matters
            return self.desktop_ui().run_command(**parameters) or {}
        from tableau_desktop_ui import UI_COMMANDS
        if command in UI_COMMANDS:
            return self.run_ui_command(command, parameters)
        if command in UNREGISTERED_COMMANDS:
            return self.run_menu_command(self.data_pane_runner().command_id(command), parameters)
        problem_text = command_problem(command, parameters)
        if problem_text:
            raise ValueError(problem_text)
        return self.command_result(command, parameters)

    def run_ui_command(self, command, parameters):
        """Trigger the menu action of a UI_COMMANDS command (no parameters)."""
        from tableau_desktop_ui import UI_COMMANDS
        if parameters:
            raise ValueError(f"{command} takes no parameters.")
        return self.desktop_ui().run_command(UI_COMMANDS[command]) or {}

    def run_raw_command(self, request):
        """Run one command of the body {namespace, command, parameters, show, timeout} under the UI guard (the
        tableau CLI's run): a registry-id command (UNREGISTERED_COMMANDS) by its id, any other through
        invokeCommand after the catalogue check. With show, that sheet is the shown one during the command."""
        from tableau_data_pane import UNREGISTERED_COMMANDS
        from tableau_desktop_ui import UI_COMMANDS
        body = json_object(request.body)
        if body is None or not is_text(body.get("command"), False) or body.get("namespace", "tabdoc") not in (
                "tabdoc", "tabui") or not isinstance(body.get("parameters", {}), dict) or not (
                body.get("show") is None or is_text(body["show"], False)) or type(body.get("timeout", 15)) is not int:
            return problem(400, "invalid-request-body",
                           "Expected {namespace: tabdoc|tabui, command, parameters: {}, show: sheet name, timeout: seconds}.")
        namespace, command = body.get("namespace", "tabdoc"), body["command"]
        parameters, shown, timeout = body.get("parameters", {}), body.get("show"), min(max(body.get("timeout", 15), 1), 600)
        kind = f"{namespace}:{command}"
        failure, result = None, None
        late_dialog = LATE_DIALOG_COMMANDS.get(command) if namespace == "tabdoc" else None
        with self.exclusive, self.ui_busy:
            with self.desktop_ui().operation(guard=True) as report:
                failure, result = self.run_raw_steps(namespace, command, parameters, shown, timeout)
            failure = dialog_failure(report, ignore=late_dialog) or failure
            if late_dialog and not failure:
                failure = self.close_late_dialog(late_dialog)
        return failed_operation(kind, failure) if failure else succeeded_operation(kind, result)

    def ui_mode(self, request):
        """data-source while the Data Source page shows, else document. No lock: it only looks."""
        return json_response(200, {"uiMode": self.desktop_ui().ui_mode()})

    def dialog_list(self, request):
        """The modal dialogs now open. No lock: a command waiting on a modal dialog holds `exclusive`."""
        return json_response(200, {"dialogs": self.desktop_ui().dialogs()})

    def dialog_press(self, request):
        """Press a button of the top modal Qt dialog, without `exclusive` (the dialog blocks the command holding it)."""
        kind = "tableau:press-dialog"
        body = json_object(request.body)
        if body is None or set(body) != {"button"} or not is_text(body["button"], False):
            return problem(400, "invalid-request-body", "Expected {button: the label of a button of the open dialog}.")
        ui = self.desktop_ui()
        try:
            outcome = ui.press_dialog(body["button"])
            time.sleep(DIALOG_CLOSE_WAIT)  # the click returns before the dialog's own loop has ended
            remaining = ui.dialogs()
        except (RuntimeError, TimeoutError) as error:
            return failed_operation(kind, str(error))
        if not outcome["pressed"]:
            window = outcome.get("window") or {}
            return failed_operation(kind, "No dialog is open." if outcome["reason"] == "no-dialog" else
                                    f"The dialog {window.get('title')!r} has no button {body['button']!r}; its buttons "
                                    f"are {window.get('buttons')}.")
        return succeeded_operation(kind, {"pressed": body["button"], "dialog": outcome["window"],
                                          "dialogs": remaining})

    def run_raw_steps(self, namespace, command, parameters, shown, timeout):
        """(failure, result) of one raw command with `shown` shown (and the active sheet restored after)."""
        from tableau_data_pane import UNREGISTERED_COMMANDS
        from tableau_desktop_ui import UI_COMMANDS
        kind, failure, result = f"{namespace}:{command}", None, None
        if True:
            active = self.active_sheet() if shown else None
            try:
                if shown and shown != active:
                    self.command_result("goto-sheet", {"Sheet": shown})
                if namespace == "tabui" and command in UI_COMMANDS:
                    result = self.run_ui_command(command, parameters)
                elif namespace == "tabdoc" and command in UNREGISTERED_COMMANDS:
                    result = self.run_menu_command(self.data_pane_runner().command_id(command), parameters)
                else:
                    problem_text = command_problem(command, parameters, namespace)
                    if problem_text:
                        raise ValueError(problem_text)
                    if shown and namespace == "tabdoc" and command == TREND_MODEL_COMMAND:
                        self.settle_render()
                    status, _, data = self.invoke(command, parameters, namespace, timeout)
                    operation = json.loads(data) if status == 200 else {}
                    if operation.get("state") != "SUCCEEDED":
                        raise ValueError(f"{kind} did not succeed (HTTP {status}): "
                                         f"{data.decode('utf-8', errors='replace')[:2000]}")
                    result = operation.get("result") or {}
            except OSError as error:
                failure = f"{kind} did not answer within {timeout} s ({error})."
            except (ValueError, KeyError, RuntimeError) as error:
                failure = str(error)
            finally:
                if shown and shown != active:
                    self.command_result("goto-sheet", {"Sheet": active})
        return failure, result

    def close_late_dialog(self, title):
        """Wait up to LATE_DIALOG_WAIT s for the dialog a command opens after it returned (its title starts with
        `title`) and close it as a person would; a failure message when another dialog shows, else None."""
        ui = self.desktop_ui()
        for _ in range(round(LATE_DIALOG_WAIT / DIALOG_CLOSE_WAIT)):
            with ui.operation(guard=True, stale=False) as closing:
                time.sleep(DIALOG_CLOSE_WAIT)
            windows = [event["window"] for event in closing.get("events", []) if event["kind"] == "dialog-closed"]
            other = [window for window in windows if not (window.get("title") or "").startswith(title)]
            if other:
                return dialog_failure({"events": [{"kind": "dialog-closed", "window": other[0]}]})
            if windows:
                return None
        return None

    def shelf_items(self, name, shelf):
        """The pills get-shelves lists on one shelf of the shown worksheet (the active Marks card for encodings)."""
        shelves = self.command_result("get-shelves", {"visual-id": {"worksheet": name, "dashboard": ""}})
        return next((entry["shelfItems"] for entry in shelves["shelves"]["shelfList"]
                     if entry["shelfType"] == shelf), [])

    def worksheet_card_strip_size(self, request, id):
        """Resize the existing live strip instead of importing stale window geometry."""
        body = json_object(request.body)
        if (body is None or set(body) != {"card", "size"} or not isinstance(body["card"], str)
                or type(body["size"]) is not int or body["size"] < 1):
            return problem(400, "invalid-request-body", "Expected {card: string, size: positive integer}.")
        kind = "tableau:resize-card-strip"
        with self.exclusive, self.ui_busy, self.desktop_ui().operation(guard=True) as report:
            failure = None
            try:
                document, _ = self.workbook_document()
                root = ET.fromstring(document.toxml())
                sheet = next((w for w in root.findall("windows/window") if w.get("class") == "worksheet"
                              and (w.get("name") == id or any(n.get("uuid", "").strip("{}") == id.strip("{}")
                                                            for n in w.findall("simple-id")))), None)
                if sheet is None:
                    return problem(404, "worksheet-not-found", "No worksheet matched the requested id.")
                matches = [(edge.get("name"), index) for edge in sheet.findall("cards/edge")
                           for index, strip in enumerate(edge.findall("strip"))
                           if any(card.get("type") == body["card"] for card in strip.findall("card"))]
                if len(matches) != 1:
                    raise ValueError("The card must identify exactly one visible strip.")
                self.command_result("goto-sheet", {"Sheet": sheet.get("name")})
                # The next native document read completes delivery of the sheet's layout state.
                self.workbook_document()
                edge, index = matches[0]
                geometry = self.desktop_ui().call("resizeCardStrip", {"edge": edge, "index": index,
                                                                       "size": body["size"],
                                                                       "worksheetName": sheet.get("name"),
                                                                       "card": body["card"], "active": True}, timeout=15)
            except (ValueError, RuntimeError) as error:
                failure = str(error)
        failure = dialog_failure(report) or failure
        return failed_operation(kind, failure) if failure else succeeded_operation(kind, geometry)

    def worksheet_default_map_tool(self, request, id):
        body = json_object(request.body)
        op = NATIVE_OPERATIONS["map-default-tool"]
        if validation := op.problem(body):
            return problem(400, "invalid-request-body", validation)
        tool, dashboard = body["tool"], body.get("dashboard")
        with self.exclusive, self.ui_busy:
            try:
                name = next((name for name, uuid, family in self.sheet_inventory()
                             if family == "worksheets" and (name == id or uuid == parse_id(id))), None)
                if name is None:
                    return problem(404, "worksheet-not-found", "No worksheet matched the requested id.")
                visual = {"worksheet": name, **({"dashboard": dashboard} if dashboard else {})}
                before = self.default_map_tool(name, dashboard)
                wanted = DEFAULT_MAP_TOOLS[tool]
                if before != wanted:
                    with self.desktop_ui().operation(guard=True) as report:
                        self.command_result("default-map-tool-selection", {
                            "default-map-tool-enum": tool, "visual-id-pres-model": visual})
                    if failure := dialog_failure(report):
                        raise ValueError(failure)
                actual = self.default_map_tool(name, dashboard)
                if actual != wanted:
                    raise ValueError(f"Tableau's saved map selection tool is {actual!r}; expected {wanted!r}.")
            except (ValueError, RuntimeError) as error:
                return failed_operation(op.kind, str(error))
        return succeeded_operation(op.kind, {"tool": tool, "changed": before != actual})

    def default_map_tool(self, name, dashboard):
        document, _ = self.workbook_document()
        root = ET.fromstring(document.toxml())
        if dashboard:
            board = next((node for node in root.findall("dashboards/dashboard") if node.get("name") == dashboard), None)
            if board is None or not any(zone.get("name") == name for zone in board.iter("zone")):
                raise ValueError(f"Dashboard {dashboard!r} does not contain worksheet {name!r}.")
        windows = [window for window in root.findall("windows/window")
                   if window.get("name") == (dashboard or name)
                   and window.get("class") == ("dashboard" if dashboard else "worksheet")]
        for window in windows:
            for viewpoint in window.iter("viewpoint"):
                if not dashboard or viewpoint.get("name") == name:
                    tool = viewpoint.find("default-map-tool-selection")
                    return tool.get("tool") if tool is not None else None
        return None

    def edit_group(self, request, id):
        """Edit Group: rename groups, then move members between groups or out of every group."""
        kind = "tabdoc:categorical-bin-edit"
        body = json_object(request.body)
        problem_text = NATIVE_OPERATIONS["group"].problem(body)
        if problem_text:
            return problem(400, "invalid-request-body", problem_text)
        renames, moves = body.get("rename", []), body.get("move", [])
        if id == PARAMETERS or id not in self.datasource_names():
            return problem(404, "datasource-not-found", "No datasource matched the requested id.")
        with self.exclusive, self.ui_busy, self.desktop_ui().operation(guard=True) as report:
            try:
                definition = self.group_definition(id, body["field"])
                if definition is None:
                    return failed_operation(kind, f"Datasource {id} has no group field {body['field']}.")
                fn, groups, other = definition
                # Each command writes the group back, and Tableau writes an Other group only while it
                # has members: members leave their groups first, so a group with an Other group keeps it
                # through the edit when the result has members outside every group (as the dialog's
                # single write at OK does).
                outward = [move for move in moves if move["to"] is None or move["to"] == other]
                steps = [lambda move=move: self.move_members(fn, move["members"], move["to"])
                         for move in outward]
                steps.append(lambda: self.rename_groups(fn, [(item["from"], item["to"]) for item in renames], groups))
                steps += [lambda move=move: self.move_members(fn, move["members"], move["to"])
                          for move in moves if move not in outward]
                failure = None
                for step in steps:
                    failure = step()
                    if failure:
                        break
                fn, groups, other = self.group_definition(id, body["field"])
            except (ValueError, KeyError, TypeError, RuntimeError) as error:
                failure = str(error)
        dialogs = [event["window"] for event in report.get("events", []) if event["kind"] == "dialog-closed"]
        if dialogs:
            failure = "Tableau showed a dialog: " + re.sub(
                r"<[^>]+>", "", dialogs[0].get("messageText") or dialogs[0].get("title") or "")
        if failure is None:
            members = {member: name for name, values in groups for member in values}
            names = {name for name, _ in groups}
            missing = [item["to"] for item in renames if item["to"] not in names]
            misplaced = [member for move in moves for member in move["members"]
                         if members.get(member) != (move["to"] if move["to"] != other else None)]
            if missing or misplaced:
                failure = (f"After the edit Tableau shows groups {sorted(names)}"
                           + (f"; members not where requested: {misplaced[:10]}" if misplaced else "") + ".")
        if failure:
            return failed_operation(kind, failure)
        stamp = now()
        return operation_response(200, {
            "id": f"op_{uuid4()}", "kind": kind, "state": "SUCCEEDED", "createdAt": stamp, "updatedAt": stamp,
            "completedAt": stamp, "warnings": [],
            "result": {"field": fn, "groups": {name: len(values) for name, values in groups}, "other": other}})

    def rename_groups(self, fn, renames, groups):
        """Rename groups (Edit Group > Rename); a name another group still holds goes through a temporary one."""
        from tableau_group_editor import GROUP
        names = [name for name, _ in groups]
        targets = [(old, new) for old, new in renames if old != new]
        if len({old for old, _ in targets}) != len(targets) or len({new for _, new in targets}) != len(targets):
            return "Each group may be renamed once and to a distinct name."
        unknown = [old for old, _ in targets if old not in names]
        if unknown:
            return f"No group named {unknown[0]!r}; groups: {names}."
        moved = {old for old, _ in targets}
        taken = [new for _, new in targets if new in names and new not in moved]
        if taken:
            return f"A group named {taken[0]!r} already exists."

        def rename(old, new):
            ids = [bin_id for kind, bin_id, text in self.group_items(fn) if kind == GROUP and text == old]
            if len(ids) != 1:
                raise ValueError(f"The Edit Group model has {len(ids)} groups named {old!r}.")
            self.command_result("categorical-bin-rename-bin", {"fn": fn, "target-bin-id": ids[0], "value-string": new})

        steps = [(old, new) for old, new in targets if new not in names]
        swaps = [(old, new) for old, new in targets if new in names]
        temporary = [(old, f"{old} ({uuid4().hex[:8]})", new) for old, new in swaps]
        for old, new in steps:
            rename(old, new)
        for old, temp, _ in temporary:
            rename(old, temp)
        for _, temp, new in temporary:
            rename(temp, new)
        return None

    def move_members(self, fn, members, target):
        """Drag members into the group named target, or out of every group (target None)."""
        from tableau_group_editor import GROUP, MEMBER, UNBINNED
        items = self.group_items(fn)
        place, indices, current = {}, {}, None
        groups = {}
        for index, (kind, bin_id, text) in enumerate(items):
            if kind == GROUP:
                current = bin_id
                groups[text] = bin_id
            elif kind in (MEMBER, UNBINNED):
                indices[text] = index
                place[text] = None if kind == UNBINNED or current == 0 else current
        if target is not None and groups.get(target) == 0:
            target = None  # the Other group: members in no group
        if target is not None and target not in groups:
            return f"No group named {target!r}; groups: {sorted(name for name, i in groups.items() if i)}."
        unknown = [member for member in members if member not in indices]
        if unknown:
            return f"{len(unknown)} member(s) are not in the field's domain, e.g. {unknown[:5]}."
        wanted = None if target is None else groups[target]
        chosen = sorted(indices[member] for member in set(members) if place[member] != wanted)
        if not chosen:
            return None
        if wanted is None:
            self.command_result("categorical-bin-remove-items-from-bin", {"fn": fn, "item-indices": chosen})
        else:
            self.command_result("categorical-bin-move-items",
                                {"fn": fn, "item-indices": chosen, "target-bin-id": wanted})
        return None

    def edit_parameter(self, request):
        """Edit Parameter dialog: open it on the parameter, run its edit commands, commit, close it."""
        kind = "tabdoc:edit-existing-parameter"
        body = json_object(request.body)
        problem_text = NATIVE_OPERATIONS["parameter"].problem(body)
        if problem_text:
            return problem(400, "invalid-request-body", problem_text)
        with self.exclusive, self.ui_busy:
            if body["parameter"] not in self.parameter_columns():
                return problem(404, "parameter-not-found", f"No parameter named {body['parameter']}.")
            failure, warnings = self.parameter_dialog(lambda: self.command_result(
                "edit-existing-parameter", {"fn": f"[{PARAMETERS}].{body['parameter']}"}), body)
        if failure:
            return failed_operation(kind, failure)
        return succeeded_operation(kind, {"parameter": body["parameter"]}, warnings)

    def create_parameter(self, request):
        """Create a parameter through Tableau's native parameter edit controller."""
        kind = "tabdoc:create-new-parameter"
        body = json_object(request.body)
        problem_text = NATIVE_OPERATIONS["create-parameter"].problem(body)
        if problem_text:
            return problem(400, "invalid-request-body", problem_text)
        with self.exclusive, self.ui_busy:
            before = self.parameter_columns()
            if any(column.getAttribute("caption") == body["caption"] for column in before.values()):
                return problem(400, "invalid-request-body", f"A parameter named {body['caption']!r} already exists.")
            value_field = body.get("valueField")
            if value_field is not None and not self.parameter_default_field_exists(value_field, body["dataType"]):
                return problem(400, "invalid-request-body",
                               "valueField must name a calculated field of the parameter's data type.")
            failure, warnings = self.parameter_dialog(lambda: self.command_result("create-new-parameter", {}),
                                                       parameter_create_body(body))
            if failure:
                return failed_operation(kind, failure)
            after = self.parameter_columns()
            added = after.keys() - before.keys()
            if len(added) != 1:
                return failed_operation(kind, f"Tableau did not create a parameter named {body['caption']!r}.")
            parameter = next(iter(added))
            problem_text = self.parameter_readback_problem(after[parameter], body)
            if problem_text:
                return failed_operation(kind, f"Tableau created {parameter}, but {problem_text}")
        return succeeded_operation(kind, {"parameter": parameter, "caption": body["caption"]}, warnings)

    @staticmethod
    def parameter_readback_problem(column, body):
        data_type = body["dataType"]
        domain = body.get("domain", {"type": "list"})
        attributes = {"caption": body["caption"], "datatype": data_type, "param-domain-type": domain["type"],
                      "default-format": body.get("format") or "", "default-value-field": body.get("valueField") or ""}
        for key, expected in attributes.items():
            if column.getAttribute(key) != expected:
                return f"saved {key} is {column.getAttribute(key)!r}, expected {expected!r}."
        if body.get("valueField"):
            # Tableau evaluates the dynamic default as soon as the parameter is created.
            return None
        expected_value = body.get("value")
        if "valueIndex" in body:
            index = body["valueIndex"]
            expected_value = (("true", "false")[index] if data_type == "boolean"
                              else domain["members"][index]["value"])
        actual = column.getAttribute("value")
        if data_type == "string":
            formula = next(children(column, "calculation"), None)
            if formula is not None:
                actual = formula.getAttribute("formula")[1:-1].replace('""', '"')
        try:
            if parameter_value(data_type, actual) == parameter_value(data_type, expected_value):
                return None
        except (ArithmeticError, ValueError):
            pass
        return f"saved value is {actual!r}, expected {expected_value!r}."

    def parameter_dialog(self, opener, body):
        failure = None
        ui = self.desktop_ui()
        with ui.operation(guard=True, keep=PARAMETERS_DIALOG) as report:
            try:
                controller = self.parameter_editor_reader().open(opener)
                for command, parameters in parameter_edit_commands(body):
                    self.command_result(command, {**parameters, "controller-id": controller})
                self.command_result("commit-parameter-edits", {"controller-id": controller})
            except (ValueError, KeyError, RuntimeError) as error:
                failure = str(error)
        failure = dialog_failure(report) or failure
        # The window may appear after the controller commits. Its close discards only uncommitted edits.
        shown = False
        for _ in range(DIALOG_CLOSE_ATTEMPTS):
            with ui.operation(guard=True, stale=False) as closing:
                time.sleep(DIALOG_CLOSE_WAIT)
            windows = [event["window"] for event in closing.get("events", []) if event["kind"] == "dialog-closed"]
            # The dialog's close callback can run after its controller was already released.
            stray = [window for window in windows if window.get("objectName") != PARAMETERS_DIALOG
                     and RELEASED_CONTROLLER_ERROR not in (window.get("messageText") or "")]
            if stray:
                failure = failure or dialog_failure({"events": [
                    {"kind": "dialog-closed", "window": window} for window in stray]})
            if any(window.get("objectName") == PARAMETERS_DIALOG for window in windows):
                shown = True
            elif shown:
                break
        warnings = [] if shown else [{"code": "dialog-not-shown",
                                      "message": "Tableau did not show the Parameter dialog; the edits are committed."}]
        return failure, warnings

    def parameter_default_field_exists(self, value_field, data_type):
        field = parse_field(value_field)
        if field is None:
            return False
        doc, _ = self.workbook_document()
        with doc:
            return any(column.getAttribute("name") == f"[{escape_bracket(field[1])}]"
                       and column.getAttribute("datatype") == data_type and next(children(column, "calculation"), None)
                       is not None for group in children(doc.documentElement, "datasources")
                       for source in children(group, "datasource") if source.getAttribute("name") == field[0]
                       for column in children(source, "column"))

    def parameter_columns(self):
        document, _ = self.workbook_document()
        with document:
            return {column.getAttribute("name"): column.cloneNode(deep=True)
                    for group in children(document.documentElement, "datasources")
                    for source in children(group, "datasource") if source.getAttribute("name") == PARAMETERS
                    for column in children(source, "column")}

    def parameter_editor_reader(self):
        session = self.frida_session()
        with self.attach_lock:
            if self.parameter_editor is None:
                from tableau_parameter_editor import attach_parameter_editor
                self.parameter_editor = attach_parameter_editor(process_image(self.pid), session)
            return self.parameter_editor

    def edit_field(self, request, id):
        """Data pane commands on one field: caption, data type, default number/date format, default sort."""
        kind = "tabdoc:edit-field"
        body = json_object(request.body)
        problem_text = NATIVE_OPERATIONS["field"].problem(body)
        if problem_text:
            return problem(400, "invalid-request-body", problem_text)
        if id == PARAMETERS or id not in self.datasource_names():
            return problem(404, "datasource-not-found", "No datasource matched the requested id.")
        fn = f"[{escape_bracket(id)}].{body['field']}"
        failure = None
        with self.exclusive, self.ui_busy, self.desktop_ui().operation(guard=True) as report:
            try:
                for command, parameters, menu in self.field_edit_commands(id, fn, body):
                    if menu is None:
                        result = self.command_result(command, parameters)
                    else:
                        command_id = self.menu_command_id(id, fn, command, menu)
                        if command_id is None:
                            continue  # already so: the menu offers only the opposite command
                        result = self.run_menu_command(command_id, parameters)
                    if result.get("isValid") is False:
                        raise ValueError(result.get("errorMessage") or f"Tableau refused {command}.")
            except (ValueError, KeyError, RuntimeError) as error:
                failure = str(error)
        failure = dialog_failure(report) or failure
        if failure:
            return failed_operation(kind, failure)
        return succeeded_operation(kind, {"field": fn})

    def field_edit_commands(self, datasource, fn, body):
        """The Data pane's commands for a field edit body, in order: (command, parameters, menu), where menu
        is None for a command the API registers, else the text the field's menu item must contain."""
        commands = []
        if "caption" in body:
            commands.append(("reset-field-caption", {"fn": fn}, None) if body["caption"] is None else
                            ("validate-and-edit-schema-field-caption",
                             {"unique-name": fn, "caption": body["caption"]}, None))
        if "dataType" in body:
            commands.append(("change-data-type-menu-item", {
                "datasource": datasource, "data-type": FIELD_DATA_TYPES[body["dataType"]], "field-names": [fn],
                "format-string": "", "is-checked": False, "is-radio-on": False}, None))
        if "role" in body:
            commands.append((f"convert-to-{body['role']}", {"field-vector": [fn]}, ""))
        if "type" in body:
            commands.append((f"convert-to-{body['type']}", {"field-vector": [fn]}, ""))
        if "defaultAggregation" in body:
            aggregation = body["defaultAggregation"]
            commands.append(("set-default-aggregation", {"aggregation": aggregation, "field-vector": [fn]},
                             f'aggregation="{aggregation}"'))
        if "hidden" in body:
            commands.append(("hide-field" if body["hidden"] else "unhide-field", {"field-vector": [fn]}, ""))
        if "numberFormat" in body:
            number = ("set-default-number-format", {
                "number-formatting-options": number_formatting_options(body["numberFormat"], self.workbook_lcid()),
                "field-vector": [fn]}, None)
            # Changing the format code (live: currency or number from another code) keeps Tableau's default
            # decimals (2) whatever decimalPlaces says; the same command again, now on a field already in that
            # code, applies them. The dialog does this in two steps (pick the format, then the decimals).
            commands += [number] if body["numberFormat"]["type"] == "automatic" else [number, number]
        if "dateFormat" in body:
            commands.append(("set-default-date-time-format",
                             {"value-string": body["dateFormat"], "field-vector": [fn]}, None))
        if "defaultSort" in body:
            sort = body["defaultSort"]
            # Default Properties > Sort runs from a worksheet's context; any worksheet serves.
            worksheets = [name for name, _, kind in self.sheet_inventory() if kind == "worksheets"]
            if not worksheets:
                raise ValueError("A default sort is set from a worksheet; the workbook has none.")
            parameters = {"global-field-name": fn, "worksheet": worksheets[0], "sort-by": sort["sortBy"],
                          "sort-order": sort.get("direction", "asc"), "set-default": True}
            if sort["sortBy"] == "field":
                parameters["sort-measure-name"] = f"[{escape_bracket(datasource)}].{sort['sortField']}"
                parameters["aggregation"] = sort.get("aggregation", "sum")
            commands.append(("sort", parameters, None))
        return commands

    def data_pane_runner(self):
        session = self.frida_session()
        with self.attach_lock:
            if self.data_pane is None:
                from tableau_data_pane import attach_data_pane
                self.data_pane = attach_data_pane(process_image(self.pid), session)
            return self.data_pane

    def menu_command_id(self, datasource, fn, command, match):
        """The id of the field's Data pane menu item that runs tabdoc:<command> (its text containing match)."""
        items = self.data_pane_runner().menu(lambda: self.command_result(
            "build-data-schema-field-context-menu", {"fn": fn, "field-names": [fn], "datasource": datasource}))
        for _, text, command_id in items:
            if text.split(" ", 1)[0] == f"tabdoc:{command}" and match in text and command_id:
                return command_id
        offered = sorted({text.split(" ", 1)[0].removeprefix("tabdoc:") for _, text, _ in items})
        if OPPOSITE_COMMANDS.get(command) in offered:
            return None
        raise ValueError(f"The Data pane menu of {fn} has no {command}" + (f" with {match}" if match else "")
                         + f"; it offers {offered}.")

    def run_menu_command(self, command_id, parameters):
        from tableau_data_pane import CARRIER
        return self.data_pane_runner().run(command_id, lambda: self.command_result(CARRIER, parameters))

    def field_menu(self, datasource, fn):
        """[(label path, menu item, command id)] of the field's Data pane menu, in menu order."""
        built = {}
        listed = self.data_pane_runner().menu(lambda: built.setdefault("menu", self.command_result(
            "build-data-schema-field-context-menu", {"fn": fn, "field-names": [fn], "datasource": datasource})))
        entries = list(menu_path_entries(built["menu"]["commands"]["commandItems"]))
        if len(entries) != len(listed):
            raise ValueError("Tableau's field menu and its command ids do not line up.")
        return [(path, item, found[2]) for (path, item), found in zip(entries, listed)]

    def preview_menu(self, datasource, fields):
        """[(label path, menu item, command id)] of the Data Source page grid's column menu for the fields
        (qualified '[datasource].[Field]' names), in menu order."""
        built = {}
        listed = self.data_pane_runner().menu(lambda: built.setdefault("menu", self.command_result(
            "build-data-preview-area-context-menu", {"field-names": fields, "datasource": datasource})))
        entries = [entry for entry in menu_path_entries(built["menu"]["commands"]["commandItems"])]
        if len(entries) != len(listed):
            raise ValueError("Tableau's grid menu and its command ids do not line up.")
        return [(path, item, found[2]) for (path, item), found in zip(entries, listed)]

    def grid_columns(self, datasource):
        """The column names (fn) of the datasource's data grid, as Tableau lists them."""
        data = self.command_result("get-datasource-data-pres-model", {"datasource": datasource, "cache-only": False})
        return [info["fn"] for info in data["dataSrcData"]["columnInfos"]]

    def run_grid_menu(self, request, id):
        """Run one item of the Data Source page grid's column menu (Pivot, Remove Pivot, Hide, ...) on fields."""
        kind = "tabdoc:build-data-preview-area-context-menu"
        body = json_object(request.body)
        problem_text = NATIVE_OPERATIONS["grid-menu"].problem(body)
        if problem_text:
            return problem(400, "invalid-request-body", problem_text)
        if id == PARAMETERS or id not in self.datasource_names():
            return problem(404, "datasource-not-found", "No datasource matched the requested id.")
        fields = [f"[{escape_bracket(id)}].{field}" for field in body["fields"]]
        failure, result = None, {}
        with self.exclusive, self.ui_busy, self.desktop_ui().operation(guard=True) as report:
            try:
                entries = self.preview_menu(id, fields)
                if body.get("list"):
                    result = {"items": [" > ".join(path) for path, _, _ in entries]}
                else:
                    wanted = [label.lower() for label in body["item"]]
                    path, item, command_id = next(
                        (entry for entry in entries if [label.lower() for label in entry[0]] == wanted),
                        (None, None, None))
                    if item is None:
                        raise ValueError(f"The grid menu has no {' > '.join(body['item'])}; it offers "
                                         f"{[' > '.join(entry[0]) for entry in entries]}.")
                    if item.get("isVisible") is False:
                        raise ValueError(f"{' > '.join(path)} is not available for these fields.")
                    namespace, command, parameters = parse_menu_command(item["command"])
                    if namespace != "tabdoc":
                        raise ValueError(f"{item['command']} is not a tabdoc command.")
                    if (namespace, command) in command_catalogue():
                        self.command_result(command, parameters)
                    elif command_id is None:
                        raise ValueError(f"Tableau gave the menu item {' > '.join(path)} no command id.")
                    else:
                        outcome = self.run_menu_command(command_id, parameters)
                        if outcome.get("isValid") is False:
                            raise ValueError(outcome.get("errorMessage") or f"Tableau refused {command}.")
                    result = {"columns": self.grid_columns(id)}
            except (ValueError, KeyError, RuntimeError) as error:
                failure = str(error)
        failure = dialog_failure(report) or failure
        if failure:
            return failed_operation(kind, failure)
        return succeeded_operation(kind, {"fields": fields, **result})

    def datasource_users(self, name):
        """The names of the worksheets and dashboards whose view lists the datasource `name`."""
        document, _ = self.workbook_document()
        users = []
        for tag in ("worksheet", "dashboard"):
            for sheet in document.getElementsByTagName(tag):
                if sheet.parentNode.tagName not in ("worksheets", "dashboards"):
                    continue
                listed = [item.getAttribute("name") for group in sheet.getElementsByTagName("datasources")
                          for item in group.getElementsByTagName("datasource")]
                if name in listed and sheet.getAttribute("name") not in users:
                    users.append(sheet.getAttribute("name"))
        return users

    def close_datasource(self, request, id):
        """Data > <data source> > Close (tabui close-datasource-ui, run by triggering the data source's own menu action)."""
        kind = "tabui:close-datasource-ui"
        body = json_object(request.body)
        problem_text = NATIVE_OPERATIONS["close-datasource"].problem(body)
        if problem_text:
            return problem(400, "invalid-request-body", problem_text)
        if id == PARAMETERS or id not in self.datasource_names():
            return problem(404, "datasource-not-found", "No datasource matched the requested id.")
        failure, result = None, {}
        press = CLOSE_DATASOURCE_PROMPT if body.get("force") else None
        with self.exclusive, self.ui_busy, self.desktop_ui().operation(guard=True, press=press) as report:
            try:
                users = self.datasource_users(id)
                if users and not body.get("force"):
                    raise ValueError(f"{id} is used by {users}; delete those sheets first, or give force: true.")
                from tableau_desktop_ui import CLOSE_DATASOURCE
                self.desktop_ui().run_command(CLOSE_DATASOURCE, menu=self.datasource_names()[id])
                remaining = self.datasource_names()
                if id in remaining:
                    raise ValueError(f"Tableau did not close {id}.")
                result = {"closed": id, "usedBy": users, "datasources": list(remaining.values())}
            except (ValueError, KeyError, RuntimeError) as error:
                failure = str(error)
        failure = dialog_failure(report) or failure
        if failure:
            return failed_operation(kind, failure)
        return succeeded_operation(kind, result)

    def extract_datasource(self, request, id):
        """Data > <data source> > Extract Data...: the menu action opens Tableau's Extract Data dialog, which is a web
        page with no Qt buttons; closing it runs tabdoc extract with the dialog's settings (every row, no filters),
        and the extract history is read back. The file is written at the next save."""
        kind = "tabdoc:extract"
        body = json_object(request.body)
        problem_text = NATIVE_OPERATIONS["extract-datasource"].problem(body)
        if problem_text:
            return problem(400, "invalid-request-body", problem_text)
        names = self.datasource_names()
        if id == PARAMETERS or id not in names:
            return problem(404, "datasource-not-found", "No datasource matched the requested id.")
        with self.exclusive, self.ui_busy:
            failure, history = self.make_extract(id, names[id])
        return failed_operation(kind, failure) if failure else succeeded_operation(
            kind, {"datasource": id, "history": history})

    def make_extract(self, id, caption):
        """(failure, history entry): the Extract Data dialog of the data source, accepted with its default settings.
        The caller holds the locks."""
        from concurrent.futures import ThreadPoolExecutor
        from tableau_desktop_ui import EXTRACT_DATASOURCE
        failure, history = None, None
        with self.desktop_ui().operation(guard=True, keep="@tableau/extract-settings-widgetry") as report:
            try:
                ui = self.desktop_ui()
                with ThreadPoolExecutor(max_workers=1) as pool:
                    future = pool.submit(ui.run_command, EXTRACT_DATASOURCE, 15, caption)
                    closed = False
                    for _ in range(40):
                        if any(item.get("objectName") == "@tableau/extract-settings-widgetry" for item in ui.dialogs()):
                            time.sleep(1)  # the dialog's page has to finish loading before it can be accepted
                            closed = ui.call("closeStale", timeout=10)["closed"]
                            break
                        time.sleep(0.25)
                    if not closed:
                        raise ValueError("The Extract Data dialog did not open.")
                    future.result(timeout=120)
                entries = self.command_result("get-extract-history", {"datasource": id}).get(
                    "extractHistoryPresModel", {}).get("extractHistoryList", [])
                if not entries:
                    raise ValueError(f"Tableau closed the Extract Data dialog but {id} has no extract history.")
                history = entries[0]
            except (ValueError, KeyError, RuntimeError, TimeoutError) as error:
                failure = str(error)
        return dialog_failure(report) or failure, history

    def rename_datasource(self, request, id):
        """Data > <data source> > Rename...: the native Rename Data Source dialog, filled and accepted."""
        from concurrent.futures import ThreadPoolExecutor
        from tableau_desktop_ui import RENAME_DATASOURCE
        kind = "tabui:rename-datasource-ui"
        body = json_object(request.body)
        problem_text = NATIVE_OPERATIONS["rename-datasource"].problem(body)
        if problem_text:
            return problem(400, "invalid-request-body", problem_text)
        names = self.datasource_names()
        if id == PARAMETERS or id not in names:
            return problem(404, "datasource-not-found", "No datasource matched the requested id.")
        failure, result = None, {}
        with self.exclusive, self.ui_busy, self.desktop_ui().operation(guard=True, keep="RenameDialog") as report:
            try:
                ui = self.desktop_ui()
                with ThreadPoolExecutor(max_workers=1) as pool:
                    future = pool.submit(ui.run_command, RENAME_DATASOURCE, 15, names[id])
                    typed = None
                    for _ in range(40):
                        typed = ui.type_dialog(body["caption"])
                        if typed["typed"] or typed["reason"] != "no-dialog":
                            break
                        time.sleep(0.25)
                    if not typed["typed"]:
                        ui.press_dialog("Cancel")
                        future.result(timeout=30)
                        raise ValueError(f"The Rename Data Source dialog did not take the text ({typed['reason']}).")
                    ui.press_dialog("OK")
                    future.result(timeout=30)
                caption = self.datasource_names().get(id)
                if caption != body["caption"]:
                    raise ValueError(f"Tableau kept the caption {caption!r} (a name another data source uses is refused).")
                result = {"datasource": id, "caption": caption}
            except (ValueError, KeyError, RuntimeError, TimeoutError) as error:
                failure = str(error)
        failure = dialog_failure(report) or failure
        return failed_operation(kind, failure) if failure else succeeded_operation(kind, result)

    def file_connections(self, id):
        """[{name, class, path}] of the file connections (named connections with a filename) of the datasource `id`."""
        document, _ = self.workbook_document()
        found = []
        for source in document.getElementsByTagName("datasource"):
            if source.getAttribute("name") != id or source.parentNode.tagName != "datasources":
                continue
            for named in source.getElementsByTagName("named-connection"):
                for connection in named.getElementsByTagName("connection"):
                    file = connection.getAttribute("filename")
                    if file:
                        folder = connection.getAttribute("directory")
                        found.append({"name": named.getAttribute("name"), "class": connection.getAttribute("class"),
                                      "path": f"{folder.rstrip('/')}/{file}" if folder else file})
        return found

    def connect_file(self, request):
        """Data > New Data Source > a file of the download folder (tabui data-catalog-connect-to-file)."""
        kind = "tabui:data-catalog-connect-to-file"
        body = json_object(request.body)
        problem_text = NATIVE_OPERATIONS["connect-datasource"].problem(body)
        if problem_text:
            return problem(400, "invalid-request-body", problem_text)
        path, _ = neutral_file(body["file"])
        connection_class = data_rules()["classes"][Path(path).suffix.lower()]
        failure, result = None, {}
        with self.exclusive, self.ui_busy, self.desktop_ui().operation(guard=True) as report:
            try:
                before = self.datasource_names()
                self.command_result("data-catalog-connect-to-file", {"dsclass": connection_class, "filepath": path},
                                    "tabui", timeout=60)
                added = {name: caption for name, caption in self.datasource_names().items() if name not in before}
                if len(added) != 1:
                    raise ValueError(f"Tableau connected {path} but the workbook has {len(added)} new data sources.")
                name, caption = next(iter(added.items()))
                result = {"datasource": name, "caption": caption, "path": path}
            except (ValueError, KeyError, RuntimeError) as error:
                failure = str(error)
        failure = dialog_failure(report) or failure
        return failed_operation(kind, failure) if failure else succeeded_operation(kind, result)

    def repoint_datasource(self, request, id):
        """Data > <data source> > Edit Connection...: tabdoc desktop-edit-connection opens Tableau's open-file dialog,
        which is answered with the course file's path (the driver's GetOpenFilePath hook)."""
        kind = "tabdoc:desktop-edit-connection"
        body = json_object(request.body)
        problem_text = NATIVE_OPERATIONS["repoint-datasource"].problem(body)
        if problem_text:
            return problem(400, "invalid-request-body", problem_text)
        names = self.datasource_names()
        if id == PARAMETERS or id not in names:
            return problem(404, "datasource-not-found", "No datasource matched the requested id.")
        path, _ = neutral_file(body["file"])
        failure, result = None, {}
        with self.exclusive, self.ui_busy:
            connections = self.file_connections(id)
            wanted = [item for item in connections if body.get("connection") in (None, item["name"])]
            if len(wanted) != 1:
                return problem(400, "invalid-request-body", f"{id} has file connections "
                               f"{[item['name'] for item in connections]}; name one with connection.")
            connection = wanted[0]
            had_extract, extract_on = self.extract_state(id)
            pivoted = [old for _, old, flag in self.text_tables(id, connection["name"]) if flag]
            if pivoted and connection["class"] == "textscan" and any(
                    old.lower() != self.table_of(path).lower() for old in pivoted):
                return problem(400, "invalid-request-body", f"The table {pivoted[0]} of {id} is pivoted; the table "
                               "cannot follow a file of another name. Remove the pivot (datasource grid-menu), "
                               "repoint, then pivot the columns again.")
            # desktop-edit-connection looks the connection up in the data source whose page Tableau shows, and
            # dereferences a null connection (00BF554A) when that is another data source, or when the connection's
            # file is gone or its data source uses an extract. A missing file is answered by Tableau's own prompt
            # (Replace it with another file? Yes), which opens the same open-file dialog as Edit Connection.
            failure = self.show_datasource_page(names[id], path)
            if failure:
                return failed_operation(kind, failure)
            if had_extract:
                failure = self.remove_extract(id, names[id], path)
                if failure:
                    return failed_operation(kind, failure)
            if not same_path(self.connection_path(id, connection["name"]), path):
                with self.desktop_ui().operation(guard=True, answer=path) as report:
                    try:
                        self.command_result("desktop-edit-connection", {"connection-name": connection["name"]}, timeout=60)
                    except (ValueError, KeyError, RuntimeError) as error:
                        failure = str(error)
                failure = dialog_failure(report) or failure
            if not failure:
                after = self.connection_path(id, connection["name"])
                if after is None or not same_path(after, path):
                    failure = f"Tableau kept the connection {connection['name']} at {after!r}, not {path}."
            if not failure and connection["class"] == "textscan":
                failure = self.retable_text_file(id, connection["name"], path)
            history = None
            if had_extract and extract_on and not failure:
                failure, history = self.make_extract(id, names[id])
                if not failure and not self.extract_state(id)[1]:
                    failure = self.use_extract(id, names[id])
            if not failure:
                result = {"datasource": id, "connection": connection["name"], "was": connection["path"], "path": path,
                          "extract": None if history is None else "made again"}
        return failed_operation(kind, failure) if failure else succeeded_operation(kind, result)

    def text_tables(self, id, connection):
        """[(object id, table, pivoted)] of the objects of the datasource `id` that read the text connection: a text
        file's table is named after its file (`[Likert Results#csv]`)."""
        document, _ = self.workbook_document()
        found = []
        for source in document.getElementsByTagName("datasource"):
            if source.getAttribute("name") != id or source.parentNode.tagName != "datasources":
                continue
            for item in source.getElementsByTagName("object"):
                for relation in item.getElementsByTagName("relation"):
                    if relation.getAttribute("connection") == connection and relation.getAttribute("type") == "table":
                        pivoted = any(parent.tagName == "relation" and parent.getAttribute("type") == "pivot"
                                      for parent in self.ancestors(relation, item))
                        found.append((item.getAttribute("id"), relation.getAttribute("table"), pivoted))
        return found

    @staticmethod
    def ancestors(node, stop):
        while node.parentNode is not None and node.parentNode is not stop:
            node = node.parentNode
            yield node

    @staticmethod
    def table_of(path):
        """The table a text file is read as: `[<name>#<suffix>]`."""
        return f"[{Path(path).stem}#{Path(path).suffix.lstrip('.')}]"

    def retable_text_file(self, id, connection, path):
        """Edit Connection changes the file of a text connection but not the table, which is named after the old
        file: Tableau then looks for the old name in the new folder (3834E250 unable to connect). The table is
        replaced by the new file's, in the object's own page (the add-object command with is-replacing-object).
        The failure message, or None. The caller holds the locks."""
        table = self.table_of(path)
        failure = None
        with self.desktop_ui().operation(guard=True) as report:
            try:
                for object_id, old, pivoted in self.text_tables(id, connection):
                    if old.lower() == table.lower():
                        continue
                    if pivoted:
                        raise ValueError(f"The table {old} of {id} is pivoted.")
                    self.command_result("add-object-and-setup-relationship", {
                        "data-object-model-object-id": object_id, "datasource": id, "is-replacing-object": True,
                        "in-sql-relation": {"sqlObjectTableName": table, "sqlObjectConnectionName": connection}})
                if any(old.lower() != table.lower() for _, old, _ in self.text_tables(id, connection)):
                    raise ValueError(f"Tableau kept a table of {id} other than {table}.")
            except (ValueError, KeyError, RuntimeError) as error:
                failure = str(error)
        return dialog_failure(report) or failure

    def connection_path(self, id, name):
        """The path of the file connection `name` of the datasource `id` now, or None."""
        return next((item["path"] for item in self.file_connections(id) if item["name"] == name), None)

    def show_datasource_page(self, caption, answer=None):
        """Data > <data source> > Edit Data Source...: Tableau shows the page of that data source. A prompt that its
        file is missing is answered Yes and its open-file dialog with `answer`. The failure message, or None. The
        caller holds the locks."""
        from tableau_desktop_ui import EDIT_DATASOURCE
        failure = None
        with self.desktop_ui().operation(guard=True, answer=answer, press=MISSING_FILE_PROMPT) as report:
            try:
                self.desktop_ui().run_command(EDIT_DATASOURCE, menu=caption)
            except (ValueError, KeyError, RuntimeError) as error:
                failure = str(error)
        return dialog_failure(report) or failure

    def extract_state(self, id):
        """(has an extract, the extract is in use) of the datasource `id`, from the workbook document."""
        document, _ = self.workbook_document()
        for source in document.getElementsByTagName("datasource"):
            if source.getAttribute("name") == id and source.parentNode.tagName == "datasources":
                extracts = source.getElementsByTagName("extract")
                return bool(extracts), bool(extracts) and extracts[0].getAttribute("enabled") == "true"
        return False, False

    def use_extract(self, id, caption):
        """Data > <data source> > Extract > Use Extract: the failure message, or None when the extract is in use
        afterwards (a new extract of a data source that Edit Connection switched to the live file is not).
        The caller holds the locks."""
        from tableau_desktop_ui import USE_EXTRACT
        failure = None
        with self.desktop_ui().operation(guard=True) as report:
            try:
                self.desktop_ui().run_command(USE_EXTRACT, menu=caption)
                if not self.extract_state(id)[1]:
                    raise ValueError(f"Tableau did not switch {id} to its extract.")
            except (ValueError, KeyError, RuntimeError) as error:
                failure = str(error)
        return dialog_failure(report) or failure

    def remove_extract(self, id, caption, answer=None):
        """Data > <data source> > Extract > Remove: the failure message, or None when the data source has no extract
        element afterwards. A prompt that the data source's file is missing is answered like show_datasource_page.
        The caller holds the locks."""
        from concurrent.futures import ThreadPoolExecutor
        from tableau_desktop_ui import REMOVE_EXTRACT
        failure = None
        with self.desktop_ui().operation(guard=True, keep=REMOVE_EXTRACT_DIALOG, answer=answer,
                                         press=MISSING_FILE_PROMPT) as report:
            try:
                ui = self.desktop_ui()
                with ThreadPoolExecutor(max_workers=1) as pool:
                    future = pool.submit(ui.run_command, REMOVE_EXTRACT, 15, caption)
                    for _ in range(40):
                        if any(item.get("objectName") == REMOVE_EXTRACT_DIALOG for item in ui.dialogs()):
                            break
                        time.sleep(0.25)
                    else:
                        raise ValueError("The Remove Extract dialog did not open.")
                    # The dialog's choice is a radio button, accepted with OK.
                    for button in (REMOVE_EXTRACT_CHOICE, "OK"):
                        if not ui.press_dialog(button)["pressed"]:
                            ui.press_dialog("Cancel")
                            future.result(timeout=30)
                            raise ValueError(f"The Remove Extract dialog has no button {button!r}.")
                    future.result(timeout=60)
                if self.extract_state(id)[0]:
                    raise ValueError(f"Tableau did not remove the extract of {id}.")
            except (ValueError, KeyError, RuntimeError, TimeoutError) as error:
                failure = str(error)
        return dialog_failure(report) or failure

    def run_field_menu(self, request, id):
        """Run one item of a Data pane field's context menu (Geographic Role > Country/Region, ...)."""
        kind = "tabdoc:build-data-schema-field-context-menu"
        body = json_object(request.body)
        problem_text = NATIVE_OPERATIONS["field-menu"].problem(body)
        if problem_text:
            return problem(400, "invalid-request-body", problem_text)
        if id == PARAMETERS or id not in self.datasource_names():
            return problem(404, "datasource-not-found", "No datasource matched the requested id.")
        fn = f"[{escape_bracket(id)}].{body['field']}"
        failure, result = None, {}
        with self.exclusive, self.ui_busy, self.desktop_ui().operation(guard=True) as report:
            try:
                entries = self.field_menu(id, fn)
                if body.get("list"):
                    result = {"items": [" > ".join(path) for path, _, _ in entries]}
                else:
                    wanted = [label.lower() for label in body["item"]]
                    path, item, command_id = next(
                        (entry for entry in entries if [label.lower() for label in entry[0]] == wanted),
                        (None, None, None))
                    if item is None:
                        raise ValueError(f"The menu of {fn} has no {' > '.join(body['item'])}; it offers "
                                         f"{[' > '.join(entry[0]) for entry in entries]}.")
                    namespace, command, parameters = parse_menu_command(item["command"])
                    if namespace != "tabdoc":
                        raise ValueError(f"{item['command']} is not a tabdoc command.")
                    if (namespace, command) in command_catalogue():
                        self.command_result(command, parameters)
                    elif command_id is None:
                        raise ValueError(f"Tableau gave the menu item {' > '.join(path)} no command id.")
                    else:
                        outcome = self.run_menu_command(command_id, parameters)
                        if outcome.get("isValid") is False:
                            raise ValueError(outcome.get("errorMessage") or f"Tableau refused {command}.")
                    # Read the radio group of the item back from a rebuilt menu.
                    group = [(entry_path[-1], entry_item) for entry_path, entry_item, _ in self.field_menu(id, fn)
                             if entry_path[:-1] == path[:-1]]
                    result = {"menu": " > ".join(path[:-1]), "selected": [
                        label for label, entry_item in group if 'is-radio-on="true"' in entry_item["command"]
                        or 'is-checked="true"' in entry_item["command"]]}
            except (ValueError, KeyError, RuntimeError) as error:
                failure = str(error)
        failure = dialog_failure(report) or failure
        if failure:
            return failed_operation(kind, failure)
        return succeeded_operation(kind, {"field": fn, **result})

    def alias_dialog(self, ui, fn, worksheet, aliases, accept):
        """Open the Edit Aliases dialog of the field (the command blocks until the dialog closes), run the
        setAliases UI job on it and return the job's result."""
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.invoke, "edit-aliases-dialog", {"fn": fn, "worksheet": worksheet}, "tabdoc", 60)
            outcome = None
            for _ in range(40):
                outcome = ui.call("setAliases", {"aliases": aliases, "accept": accept}, timeout=10)
                if outcome is not None:
                    break
                time.sleep(0.25)
            status, _, data = future.result(timeout=60)
        if outcome is None:
            raise ValueError("The Edit Aliases dialog did not open.")
        if status != 200 or json.loads(data).get("state") != "SUCCEEDED":
            raise ValueError(f"Tableau's edit-aliases-dialog did not succeed (HTTP {status}).")
        return outcome

    def edit_field_aliases(self, request, id):
        """Member aliases of a field through the Edit Aliases dialog."""
        kind = "tabdoc:edit-aliases-dialog"
        body = json_object(request.body)
        problem_text = NATIVE_OPERATIONS["field-aliases"].problem(body)
        if problem_text:
            return problem(400, "invalid-request-body", problem_text)
        if id == PARAMETERS or id not in self.datasource_names():
            return problem(404, "datasource-not-found", "No datasource matched the requested id.")
        fn = f"[{escape_bracket(id)}].{body['field']}"
        failure, result = None, {}
        with self.exclusive, self.ui_busy, self.desktop_ui().operation(guard=True, keep="EditAliasesDialog") as report:
            try:
                ui = self.desktop_ui()
                worksheets = [name for name, _, sheet_kind in self.sheet_inventory() if sheet_kind == "worksheets"]
                if not worksheets:
                    raise ValueError("The Edit Aliases dialog opens from a worksheet; the workbook has none.")
                done = self.alias_dialog(ui, fn, worksheets[0], body["aliases"], True)
                if done["missing"]:
                    raise ValueError(f"{fn} has no members {done['missing']}.")
                # The dialog shows a member without an alias under its own name.
                result = {"aliases": {member: alias for member, alias in
                                      self.alias_dialog(ui, fn, worksheets[0], {}, False)["aliases"].items()
                                      if alias != member}}
            except (ValueError, KeyError, RuntimeError, TimeoutError) as error:
                failure = str(error)
        failure = dialog_failure(report) or failure
        if failure:
            return failed_operation(kind, failure)
        return succeeded_operation(kind, {"field": fn, **result})

    def edit_hierarchy(self, request, id):
        """Data pane Hierarchy commands: (re)build a hierarchy's levels in order, rename it, or remove it."""
        kind = "tabdoc:edit-hierarchy"
        body = json_object(request.body)
        problem_text = NATIVE_OPERATIONS["hierarchy"].problem(body)
        if problem_text:
            return problem(400, "invalid-request-body", problem_text)
        if id == PARAMETERS or id not in self.datasource_names():
            return problem(404, "datasource-not-found", "No datasource matched the requested id.")
        name, final = body["name"], body.get("rename", body["name"])
        failure = None
        with self.exclusive, self.ui_busy, self.desktop_ui().operation(guard=True) as report:
            try:
                current = self.hierarchies(id)
                if final != name and final in current:
                    raise ValueError(f"A hierarchy named {final} already exists.")
                levels = body.get("levels")
                if levels is None:
                    if name not in current:
                        raise ValueError(f"No hierarchy named {name}; hierarchies: {sorted(current)}.")
                    self.command_result("edit-schema-drill-path-name-without-validating",
                                        {"drill-path-name": name, "proposed-name": final, "datasource": id})
                else:
                    # A field belongs to one hierarchy: take every level out first (the last one out removes
                    # the hierarchy), then add the levels in order, as dragging them does.
                    leaving = list(current.get(name, [])) + [
                        level for other, fields in current.items() if other != name for level in fields
                        if level in levels]
                    for level in leaving:
                        self.drill_path_command(id, level, "remove-from-drill-path", "", {})
                    for index, level in enumerate(levels):
                        if index == 0:
                            self.drill_path_command(id, level, "add-drill-path", "", {"new-drill-path": final})
                        else:
                            self.drill_path_command(id, level, "add-to-drill-path", f'drill-path-name="{final}"',
                                                    {"drill-path-name": final})
            except (ValueError, KeyError, RuntimeError) as error:
                failure = str(error)
        failure = dialog_failure(report) or failure
        if failure:
            return failed_operation(kind, failure)
        return succeeded_operation(kind, {"hierarchy": final, "levels": self.hierarchies(id).get(final, [])})

    def drill_path_command(self, datasource, level, command, match, parameters):
        fn = f"[{escape_bracket(datasource)}].{level}"
        self.run_menu_command(self.menu_command_id(datasource, fn, command, match),
                              {"datasource": datasource, "field-vector": [level], **parameters})

    def hierarchies(self, datasource):
        """{hierarchy name: [level column names]} of a datasource, from the workbook document."""
        document, _ = self.workbook_document()
        with document:
            return {path.getAttribute("name"): [field.firstChild.data if field.firstChild else ""
                                                for field in children(path, "field")]
                    for group in children(document.documentElement, "datasources")
                    for source in children(group, "datasource") if source.getAttribute("name") == datasource
                    for paths in children(source, "drill-paths") for path in children(paths, "drill-path")}

    def workbook_locale(self):
        """The workbook's locale attribute (a code such as en_US, or an id), '' when the workbook has none."""
        document, _ = self.workbook_document()
        with document:
            return document.documentElement.getAttribute("locale")

    def workbook_lcid(self):
        """The locale id number formats are written for: the workbook's locale, as the format dialog uses."""
        locale = self.workbook_locale()
        return int(locale) if locale.isdigit() else DEFAULT_LCID

    def on_worksheet(self, kind, id, run, check, result):
        """Run a native command on the activated worksheet `id`, then restore the active sheet.

        run(name) returns its value; check(name, value) a failure message or None. Analytics-pane
        commands on a sheet that is not shown block until timeout (live), and after a whole-document
        apply a sheet shown before it acts on a stale view (convert-adhoc-cluster answers no field)
        until it is shown, left and shown again, as select_marks does.
        """
        if parse_id(id) is None:
            return problem(404, "sheet-not-found", "The worksheet id is malformed.")
        name = self.sheet_name(id, "worksheets")
        if name is None:
            return failed_operation(kind, "No worksheet matched the requested id.")
        with self.exclusive:
            active = self.active_sheet()
            other = active if active != name else next(
                (sheet for sheet, _, _ in self.sheet_inventory() if sheet != name), None)
            for sheet in (name, other, name) if other else (name,):
                self.command_result("goto-sheet", {"Sheet": sheet})
            try:
                value = run(name)
                failure = check(name, value)
            except (ValueError, KeyError, TypeError) as error:
                failure = str(error)
            finally:
                if active != name:
                    self.command_result("goto-sheet", {"Sheet": active})
        if failure:
            return failed_operation(kind, failure)
        stamp = now()
        return operation_response(200, {
            "id": f"op_{uuid4()}", "kind": kind, "state": "SUCCEEDED", "createdAt": stamp, "updatedAt": stamp,
            "completedAt": stamp, "warnings": [], "result": result(value)})

    def field_captions(self, marks):
        """[datasource].[field or column instance] -> Tableau's qualified field caption, or a failure message."""
        names = self.datasource_names()
        document, _ = self.workbook_document()
        with document:
            columns = {
                source.getAttribute("name"): {
                    column.getAttribute("name"): column.getAttribute("caption") for column in children(source, "column")}
                for container in children(document.documentElement, "datasources")
                for source in children(container, "datasource")
            }
        captions = {}
        for field in {item["field"] for group in marks for item in group["where"]}:
            parsed = parse_field(field)
            if parsed is None:
                return None, f"{field!r} must have the form [datasource].[field]."
            by_caption = [internal for internal, caption in names.items() if caption == parsed[0]]
            datasource = parsed[0] if parsed[0] in names else by_caption[0] if len(by_caption) == 1 else None
            if datasource is None:
                return None, f"No single datasource is named or captioned {parsed[0]!r}."
            # A column instance (none:Region:nk, sum:Sales:qk, usr:Calc:qk:18) names its column second.
            parts = parsed[1].split(":")
            local = parts[1] if len(parts) >= 3 else parsed[1]
            caption = columns.get(datasource, {}).get(f"[{escape_bracket(local)}]") or local
            captions[field] = f"[{escape_bracket(names[datasource])}].[{escape_bracket(caption)}]"
        for group in marks:
            if group.get("pane"):
                parsed = parse_field(group["pane"])
                by_caption = [internal for internal, caption in names.items() if parsed and caption == parsed[0]]
                if parsed is None or (parsed[0] not in names and len(by_caption) != 1):
                    return None, f"pane {group['pane']!r} must be a column instance [datasource].[instance]."
                datasource = parsed[0] if parsed[0] in names else by_caption[0]
                group["pane"] = f"[{escape_bracket(datasource)}].[{escape_bracket(parsed[1])}]"
        return captions, None

    def tuples_with_values(self, visual, caption, values, pane):
        """Tuple ids of the marks whose field has one of the values, in the pane of `pane` when given."""
        # A sheet activated for the first time renders after goto-sheet returns; until then a
        # selection selects nothing, so an empty one is retried for a few seconds.
        deadline = time.monotonic() + 8
        while True:
            result = self.command_result("select-by-value", {
                **visual, "selection-update-type": "select-replace",
                "dimension-value-selection-models": [{"qualified-field-caption": caption, "select-values": values}]})
            if result.get("parameterError"):
                return None, (f"Tableau rejected the field {caption}: "
                              f"{result.get('invalidFields') or result['parameterError']}.")
            data = self.command_result("get-selection", visual)["selectionData"]["vizData"].get("paneColumnsData")
            if data or time.monotonic() > deadline:
                break
            time.sleep(0.5)
        if not data:
            return set(), None
        tuple_column = next(column for column in data["vizDataColumns"] if column["fn"] == "[system:visual].[tuple_id]")
        ids = set()
        for index, entry in enumerate(data["paneColumnsList"]):
            descriptor = entry["paneDescriptor"]
            if pane and pane not in descriptor["xFields"] + descriptor["yFields"]:
                continue
            if index in tuple_column["paneIndices"]:
                column = tuple_column["columnIndices"][tuple_column["paneIndices"].index(index)]
                ids.update(entry["vizPaneColumns"][column]["tupleIds"])
        return ids, None

    # Documents -----------------------------------------------------------------------------

    def settled_document(self, timeout=SETTLE_TIMEOUT):
        """The raw workbook document once two reads half a second apart agree, and whether they did.

        tabui is-work-happening stays false while Desktop renders and lays out after an apply, so the
        document itself tells when Desktop has stopped rewriting it.
        """
        start = time.monotonic()
        _, _, last = self.request("GET", DOCUMENT)
        while True:
            time.sleep(0.5)
            _, _, current = self.request("GET", DOCUMENT)
            if current == last or time.monotonic() - start > timeout:
                return current, current == last
            last = current

    def workbook_document(self):
        status, headers, raw = self.request("GET", DOCUMENT)
        if status != 200:
            raise ValueError(f"Tableau returned HTTP {status} for the workbook document.")
        document = minidom.parseString(raw)
        if document.documentElement.tagName != "workbook" or document.doctype is not None:
            raise ValueError("Unexpected Tableau workbook XML.")
        return document, headers

    def datasource_document(self, request, id):
        return self.document_element("datasources", "datasource", id) or problem(
            404, "datasource-not-found", "No datasource matched the requested id.")

    def sheet_document(self, request, kind, id):
        # Desktop's own per-sheet route builds an envelope that fails its XSD check and blocks on
        # a modal error dialog, so the element is cut from the whole workbook document instead.
        name = self.sheet_name(id, kind)
        group, tag = ("worksheets", "worksheet") if kind == "worksheets" else ("dashboards", "dashboard")
        return (name is not None and self.document_element(group, tag, name)) or problem(
            404, "sheet-not-found", f"No {kind[:-1]} matched the requested id.")

    def document_element(self, group, tag, name):
        """Serve one top-level workbook element as a standalone XML document, or None if absent."""
        document, headers = self.workbook_document()
        with document:
            workbook = document.documentElement
            matches = [
                (container, element) for container in children(workbook, group)
                for element in children(container, tag) if element.getAttribute("name") == name
            ]
            if len(matches) != 1:
                return None
            container, element = matches[0]
            for ancestor in (container, workbook):
                for key, value in ancestor.attributes.items():
                    if (key == "xmlns" or key.startswith("xmlns:")) and not element.hasAttribute(key):
                        element.setAttribute(key, value)
            response_headers = {key: value for key, value in headers.items() if key.lower().startswith("x-tableau-")}
            response_headers["Content-Type"] = "application/xml; charset=utf-8"
            return 200, response_headers, serialize_xml(element)

    def validate_document(self, request):
        response = self.native(request)
        status, headers, data = response
        if status != 200:
            return response
        body = json.loads(data)
        issues = [{"severity": "error", "message": message} for message in body.pop("validationIssues", [])]
        return json_response(200, {**body, "issues": issues})

    def apply_sheet_document(self, request, kind, id):
        payload = xml_payload(request)
        if not isinstance(payload, minidom.Document):
            return payload
        with payload:
            name = self.sheet_name(id, kind)
            if name is None:
                return problem(404, "sheet-not-found", f"No {kind[:-1]} matched the requested id.")
            tag, group = ("worksheet", "worksheets") if kind == "worksheets" else ("dashboard", "dashboards")
            root = payload.documentElement
            candidates = ([root] if root.tagName == tag else [
                element for container in children(root, group) for element in children(container, tag)
            ] if root.tagName == "workbook" else [])
            matches = [element for element in candidates if element.getAttribute("name") == name]
            if not matches:
                return problem(409, "operation-failed", f"The payload has no <{tag}> named {name!r}.")
            element = matches[0]
            if kind != "worksheets" and (element.getAttribute("type") == "storyboard") != (kind == "storyboards"):
                return problem(409, "operation-failed", f"The <{tag}> named {name!r} is the wrong sheet subtype.")
            if kind != "worksheets" and any(
                    zone.getAttribute("type-v2") == "worksheet" for zone in element.getElementsByTagName("zone")):
                return problem(422, "operation-failed", "A dashboard zone has type-v2='worksheet'.")
            return self.splice(request, element, group, tag, name)

    def apply_datasource_document(self, request, id):
        payload = xml_payload(request)
        if not isinstance(payload, minidom.Document):
            return payload
        with payload:
            status, _, data = self.request("GET", DATASOURCES)
            if status != 200:
                return problem(502, "upstream-error", f"Tableau could not list datasources: HTTP {status}.")
            if not any(item["name"] == id for item in json.loads(data)["datasources"]):
                return problem(404, "datasource-not-found", "No datasource matched the requested id.")
            root = payload.documentElement
            containers = {"datasource": [root], "datasources": [root]}.get(root.tagName) or (
                list(children(root, "datasources")) if root.tagName == "workbook" else [])
            candidates = [root] if root.tagName == "datasource" else [
                element for container in containers for element in children(container, "datasource")]
            matches = [element for element in candidates if element.getAttribute("name") == id]
            if len(matches) != 1:
                return problem(409, "operation-failed", f"The payload must contain exactly one datasource named {id!r}.")
            return self.splice(request, matches[0], "datasources", "datasource", id)

    def splice(self, request, element, group, tag, name):
        """Replace one top-level element of the live workbook and apply the whole document natively."""
        with self.exclusive:
            document, _ = self.workbook_document()
            with document:
                workbook = document.documentElement
                sources = {
                    source.getAttribute("name"): source for container in children(workbook, "datasources")
                    for source in children(container, "datasource")
                }
                if tag != "datasource":
                    references = {
                        source.getAttribute("name") for source in element.getElementsByTagName("datasource")
                        if source.parentNode.nodeName == "datasources"
                    }
                    if references - sources.keys():
                        return problem(409, "operation-failed",
                                       f"The payload references absent datasources: {sorted(references - sources.keys())}.")
                existing = [
                    node for container in children(workbook, group) for node in children(container, tag)
                    if node.getAttribute("name") == name
                ]
                if len(existing) != 1:
                    raise ValueError(f"The live workbook has {len(existing)} <{tag}> elements named {name!r}.")
                if xml_signature(element) == xml_signature(existing[0]):
                    # Nothing to apply (a sheet the native shelf commands already changed and read back). For a
                    # datasource the import would also normalize an unchanged local connection and add a new
                    # datasource when it no longer matches the live connection's representation.
                    return succeeded_operation(f"apply-{tag}-document", {"changed": False})
                if tag == "datasource":
                    signatures = {key: xml_signature(source) for key, source in sources.items()}
                    identities = set(self.datasource_names())
                    undo_position = self.command_result("get-undo-position", {})["undoPosition"]
                replacement = document.importNode(element, True)
                for key, value in list(replacement.attributes.items()):
                    if key.startswith("xmlns") and workbook.getAttribute(key) == value:
                        replacement.removeAttribute(key)
                restyled = tag == "datasource" and post_style_changes(replacement, style_entries(existing[0]))
                existing[0].parentNode.replaceChild(replacement, existing[0])
                # Desktop re-imports every posted <datasource> that has children: it compares it with
                # the live one (tabdata DataSourceDOMCompare::CompareDataSourceDOMs) and adds a renamed
                # copy ("<name> (复制)", caption "<caption> (2)") when they differ, which an unchanged
                # migrated legacy datasource does (6-2-Undersea-Cables). A childless <datasource> is a
                # reference that binds to the live datasource of that name, so only the applied one is
                # posted in full. The Parameters datasource is parsed separately and stays whole.
                for container in children(workbook, "datasources"):
                    for source in list(children(container, "datasource")):
                        if source is not replacement and source.getAttribute("name") != PARAMETERS:
                            for child in list(source.childNodes):
                                source.removeChild(child)
                # Desktop appends the posted <actions> to the ones it keeps, so posting them doubles
                # every action; without them the existing actions stay as they are.
                for actions in list(children(workbook, "actions")):
                    workbook.removeChild(actions)
                response = self.restyle(request, self.post_document(request, document), {name} if restyled else set())
                if tag == "datasource" and set(self.datasource_names()) != identities:
                    return self.undo_datasource_import(undo_position, identities, signatures)
                return response

    def undo_datasource_import(self, undo_position, identities, signatures):
        """Roll an in-place apply back to its own undo boundary when the native importer adds a copy."""
        kind = "apply-datasource-document"
        try:
            if self.command_result("get-undo-position", {})["undoPosition"] <= undo_position:
                raise ValueError("Tableau did not record an undo boundary for the datasource import.")
            with self.ui_busy, self.desktop_ui().operation(guard=True) as report:
                self.command_result("undo", {"undo-position": undo_position})
            if failure := dialog_failure(report):
                raise ValueError(failure)
            live, _ = self.workbook_document()
            with live:
                actual = {
                    source.getAttribute("name"): xml_signature(source)
                    for container in children(live.documentElement, "datasources")
                    for source in children(container, "datasource")
                }
            if (set(self.datasource_names()) != identities or actual != signatures
                    or self.command_result("get-undo-position", {})["undoPosition"] != undo_position):
                raise ValueError("Tableau's undo did not restore the original datasource definitions.")
        except (ValueError, KeyError, RuntimeError) as error:
            return failed_operation(kind, f"Tableau changed datasource identities; rollback failed: {error}")
        return failed_operation(kind, "Tableau could not replace this datasource in place. "
                                "The import was undone and the original datasource definitions were verified.")

    def apply_workbook_document(self, request):
        """POST the whole workbook document, re-posting only what changed.

        Desktop re-imports every posted <datasource> with children and adds a renamed copy when its
        compare finds a difference (an unchanged migrated legacy datasource, see splice), and it
        appends the posted <actions> to the ones it keeps. A datasource equal to the live one is
        therefore posted as a childless reference; changed ones go in full. Of the actions only the new
        or changed ones are posted; live actions the document no longer has (deleted, or replaced by
        an edit) are removed first with Tableau's own remove-actions (sync_actions).
        """
        payload = xml_payload(request)
        if not isinstance(payload, minidom.Document):
            return payload
        with payload, self.exclusive:
            workbook = payload.documentElement
            if workbook.tagName != "workbook":
                return self.native(request)
            live, _ = self.workbook_document()
            with live:
                live_workbook = live.documentElement
                live_sources = {
                    source.getAttribute("name"): (xml_signature(source), style_entries(source))
                    for container in children(live_workbook, "datasources")
                    for source in children(container, "datasource")
                }
                live_actions = {action.getAttribute("name"): xml_signature(action)
                                for container in children(live_workbook, "actions")
                                for action in action_elements(container)}
            restyled = set()
            for container in children(workbook, "datasources"):
                for source in children(container, "datasource"):
                    name = source.getAttribute("name")
                    if name == PARAMETERS or name not in live_sources:
                        continue
                    signature, style = live_sources[name]
                    if signature == xml_signature(source):
                        for child in list(source.childNodes):
                            source.removeChild(child)
                    elif post_style_changes(source, style):
                        restyled.add(name)
            pending = self.sync_actions(workbook, live_actions)
            if not isinstance(pending, list):
                return pending
            response = self.restyle(request, self.post_document(request, payload), restyled)
            status, _, data = response
            if not pending or status != 200 or json.loads(data).get("state") != "SUCCEEDED":
                return response
            return self.author_actions(response, pending)

    def sync_actions(self, workbook, live_actions):
        """Take the actions out of the posted document; return the ones to author natively.

        Desktop's document import appends every posted action under a new name (an unchanged one
        would be doubled, a changed one would come back as a new action). So the document is posted
        without <actions>; live actions it no longer has are removed with the Actions dialog's own
        commands (remove-actions, then commit-action-changes as its OK does), and new or changed
        actions are returned [(posted element, live name or None)] for author_actions. Returns a
        failed response instead when the removal fails.
        """
        posted = [action for container in children(workbook, "actions") for action in action_elements(container)]
        names = {action.getAttribute("name") for action in posted}
        changed = [action for action in posted if live_actions.get(action.getAttribute("name")) != xml_signature(action)]
        pending = [(action, action.getAttribute("name") if action.getAttribute("name") in live_actions else None)
                   for action in changed if action.tagName in NATIVE_ACTION_TAGS]
        imported = [action for action in changed if action.tagName not in NATIVE_ACTION_TAGS]
        stale = [name for name in live_actions if name not in names
                 or any(action.getAttribute("name") == name for action in imported)]
        for container in list(children(workbook, "actions")):
            for action in action_elements(container):
                if action not in imported:
                    container.removeChild(action)
            if not action_elements(container):
                workbook.removeChild(container)
        if stale:
            try:
                self.command_result("remove-actions", {"action-ids": stale})
                self.command_result("commit-action-changes", {})
            except ValueError as error:
                return problem(500, "internal-error", f"Tableau did not remove the actions {stale}: {error}")
            remaining, _ = self.workbook_document()
            with remaining:
                left = {action.getAttribute("name") for container in children(remaining.documentElement, "actions")
                        for action in action_elements(container)}
            if left & set(stale):
                return problem(500, "internal-error", f"Tableau kept the actions {sorted(left & set(stale))}.")
        return pending

    def author_actions(self, response, pending):
        """Create and edit actions the way the Actions dialog does, after the document apply.

        Filter, highlight, URL and go-to-sheet actions become Tableau's ActionSpecification
        (action_specification): a new one is added with add-action, a changed one is rewritten in place
        with update-action. Parameter and set actions are made in Tableau 2026's own Add/Edit Parameter
        Action and Set Action dialogs (create-new-/create-edit-*-action-dialog, update-*-action-dialog with
        the dialog's fields, accept-*-action-dialog; dialog_updates). commit-action-changes is the Actions
        dialog's OK. Tableau names a new action itself ([ActionN_<32 hex>]); an edited one keeps its name.
        Every action is then read back from the workbook document and must equal the posted element apart
        from its name; otherwise the new actions are removed again and the apply fails. The operation
        reports the names in result.actions {posted name: Tableau's name}.
        """
        created, names = [], {}
        try:
            with self.ui_busy, self.desktop_ui().operation(guard=True, keep=ACTIONS_DIALOG) as report:
                for element, live_name in pending:
                    if element.tagName in ("action", "nav-action"):
                        spec = action_specification(element, live_name or "")
                        if live_name:
                            self.command_result("update-action", {"action-specification": spec})
                        else:
                            live_name = self.command_result("add-action", {"action-specification": spec})["actionId"]
                            created.append(live_name)
                        self.command_result("commit-action-changes", {})
                    else:
                        before = self.action_names()
                        kind = "parameter" if element.tagName == "edit-parameter-action" else "set"
                        if live_name:
                            self.command_result(f"create-edit-{kind}-action-dialog", {"action-id": live_name})
                        else:
                            self.command_result(f"create-new-{kind}-action-dialog", {})
                        for update in dialog_updates(element):
                            self.command_result(f"update-{kind}-action-dialog", update)
                        self.command_result(f"accept-{kind}-action-dialog", {})
                        self.command_result("commit-action-changes", {})
                        if not live_name:
                            added = sorted(self.action_names() - before)
                            if len(added) != 1:
                                raise ValueError(f"the {kind} action dialog added {added or 'no action'}")
                            live_name = added[0]
                            created.append(live_name)
                    names[element.getAttribute("name")] = live_name
            dialogs = [event["window"] for event in report.get("events", []) if event["kind"] == "dialog-closed"]
            if dialogs:
                raise ValueError("Tableau showed " + "; ".join(
                    re.sub(r"<[^>]+>", "", window.get("messageText") or window.get("title") or "") for window in dialogs))
        except (ValueError, KeyError) as error:
            self.discard_actions(created)
            return problem(500, "internal-error", f"Tableau did not author the actions: {error}")
        document, _ = self.workbook_document()
        with document:
            live = {action.getAttribute("name"): action for container in children(document.documentElement, "actions")
                    for action in action_elements(container)}
            mismatches = [
                f"{posted}: posted {serialize_xml(element).decode()!r}, Tableau holds "
                f"{serialize_xml(live[names[posted]]).decode() if names[posted] in live else None!r}"
                for element, _ in pending for posted in [element.getAttribute("name")]
                if names[posted] not in live or action_content(live[names[posted]]) != action_content(element)]
        if mismatches:
            self.discard_actions(created)
            return problem(500, "internal-error", "Tableau's Actions dialog commands did not author the actions as "
                           "posted: " + "; ".join(mismatches))
        print(f"actions authored with the Actions dialog commands: {names}", flush=True)
        status, headers, data = response
        body = json.loads(data)
        body.setdefault("result", {})["actions"] = names
        return status, headers, json.dumps(body).encode()

    def action_names(self):
        document, _ = self.workbook_document()
        with document:
            return {action.getAttribute("name") for container in children(document.documentElement, "actions")
                    for action in action_elements(container)}

    def create_native_action(self, request):
        return self.write_native_action(request, "create-action")

    def edit_native_action(self, request):
        return self.write_native_action(request, "edit-action")

    def write_native_action(self, request, operation):
        op = NATIVE_OPERATIONS[operation]
        body = json_object(request.body)
        issue = op.problem(body)
        if issue:
            return problem(400, "invalid-request-body", issue)
        action_id = body.get("id", "")
        command = "update-action" if action_id else "add-action"
        requested = native_action_spec(body)
        with self.exclusive, self.ui_busy:
            try:
                self.validate_action_sheets(body)
                previous = self.native_action_readback(action_id) if action_id else None
                if action_id and previous is None:
                    return problem(404, "action-not-found", f"No action named {action_id!r}.")
                if previous is not None:
                    if (previous["scriptDescription"].get("commandNamespace"),
                        previous["scriptDescription"].get("commandName")) != (
                            requested["scriptDescription"]["commandNamespace"],
                            requested["scriptDescription"]["commandName"]):
                        raise ValueError("Editing an action keeps its kind.")
                    requested["isEnabled"] = previous["isEnabled"]
            except ValueError as error:
                return problem(400, "invalid-request-body", str(error))

            wrote = False
            ui = self.desktop_ui()
            try:
                with ui.operation(guard=True) as report:
                    result = self.run_command(command, {"action-specification": requested})
                    if not action_id:
                        action_id = result["actionId"]
                    wrote = True
                    self.run_command("commit-action-changes", {})
                failure = dialog_failure(report)
                if failure:
                    raise ValueError(failure)
                readback = self.native_action_readback(action_id)
                if readback != {**requested, "fn": action_id}:
                    raise ValueError(f"Action {action_id!r} read back {readback!r}; expected {requested!r}.")
            except (ValueError, KeyError, RuntimeError) as error:
                if wrote:
                    try:
                        with ui.operation(guard=True) as rollback:
                            if previous is None:
                                self.run_command("remove-actions", {"action-ids": [action_id]})
                            else:
                                self.run_command("update-action", {"action-specification": previous})
                            self.run_command("commit-action-changes", {})
                        failure = dialog_failure(rollback)
                        if failure or self.native_action_readback(action_id) != previous:
                            raise ValueError(failure or f"Action {action_id!r} did not return to its previous state.")
                    except (ValueError, KeyError, RuntimeError) as rollback_error:
                        return failed_operation(op.kind, f"{error} Rollback failed: {rollback_error}")
                return failed_operation(op.kind, str(error))
        return succeeded_operation(op.kind, {"id": action_id, "caption": body["caption"], "kind": body["kind"]})

    def validate_action_sheets(self, body):
        sheets = {name: kind for name, _, kind in self.sheet_inventory()}
        if "sourceSheet" in body and sheets.get(body["sourceSheet"]) != "worksheets":
            raise ValueError(f"No source worksheet named {body['sourceSheet']!r}.")
        if "sourceDashboard" in body and sheets.get(body["sourceDashboard"]) != "dashboards":
            raise ValueError(f"No source dashboard named {body['sourceDashboard']!r}.")
        if body["target"] not in sheets:
            raise ValueError(f"No target sheet named {body['target']!r}.")
        if "datasource" in body and body["datasource"] not in self.datasource_names():
            raise ValueError(f"No datasource named {body['datasource']!r}.")
        for key in ("excludeSourceSheets", "excludeTargetSheets"):
            missing = [name for name in body.get(key, []) if sheets.get(name) != "worksheets"]
            if missing:
                raise ValueError(f"No worksheets named {missing!r} for {key}.")

    def native_action_readback(self, action_id):
        document, _ = self.workbook_document()
        with document:
            action = next((action for container in children(document.documentElement, "actions")
                           for action in action_elements(container) if action.getAttribute("name") == action_id), None)
            return action_specification(action, action_id) if action is not None else None

    def discard_actions(self, names):
        try:
            if names:
                self.command_result("remove-actions", {"action-ids": names})
            self.command_result("commit-action-changes", {})
        except ValueError:
            pass

    def restyle(self, request, response, names):
        """After an apply that posted a changed style entry, apply once more without those styles.

        Desktop then keeps one entry per field, the one posted last (see post_style_changes).
        """
        status, _, data = response
        if not names or status != 200 or json.loads(data).get("state") != "SUCCEEDED":
            return response
        document, _ = self.workbook_document()
        with document:
            workbook = document.documentElement
            for container in children(workbook, "datasources"):
                for source in children(container, "datasource"):
                    if source.getAttribute("name") in names:
                        for style in list(children(source, "style")):
                            source.removeChild(style)
                    elif source.getAttribute("name") != PARAMETERS:
                        for child in list(source.childNodes):
                            source.removeChild(child)
            for actions in list(children(workbook, "actions")):
                workbook.removeChild(actions)
            again = self.post_document(request, document)
        return response if again[0] == 200 and json.loads(again[2]).get("state") == "SUCCEEDED" else again

    def post_document(self, request, document):
        """Apply a whole workbook document natively; keep hidden sheets hidden and the active sheet.

        A computation the apply runs can open a modal error dialog that blocks Desktop until someone
        closes it (a SCRIPT_REAL calculation evaluated before its Compute Using is set sends R one
        point per partition: "Unable to complete action", error code CDEAC1A9). The apply runs
        guarded: such a dialog is closed, as a person would, and reported as a warning. Nested flow
        containers Tableau's dashboard reader would fold are kept (keep_nested_flow_zones).
        """
        active = self.active_sheet()
        hidden = self.hidden_sheets()
        narrowed = keep_nested_flow_zones(document)
        payload = serialize_xml(document)
        _, _, before = self.request("GET", DOCUMENT)
        with self.ui_busy:
            with self.desktop_ui().operation(guard=True) as report:
                status, headers, data = self.request(
                    "POST", DOCUMENT, payload, "application/xml", request.user_agent, timeout=45)
        if status == 200 and json.loads(data).get("state") == "FAILED":
            data = self.verify_failed_apply(data, before)
        dialogs = [event["window"] for event in report.get("events", []) if event["kind"] == "dialog-closed"]
        if status == 200 and dialogs:
            body = json.loads(data)
            body.setdefault("warnings", []).extend(
                {"code": "tableau-dialog", "message": "Tableau showed a dialog while applying: "
                 + re.sub(r"<[^>]+>", "", window.get("messageText") or window.get("title") or "")}
                for window in dialogs)
            data = json.dumps(body).encode()
        if status == 200 and json.loads(data).get("state") == "SUCCEEDED":
            # A zone posted narrower keeps that width until Tableau lays its dashboard out, which it does
            # when it shows the dashboard (as it always is while a person adds zones to it).
            for dashboard in dict.fromkeys(name for name in narrowed.values() if name):
                self.command_result("goto-sheet", {"Sheet": dashboard})
                zones = [zone for zone, board in narrowed.items() if board == dashboard]
                deadline = time.monotonic() + 15
                while self.narrowed_zones(dashboard, zones) and time.monotonic() < deadline:
                    time.sleep(0.5)
                left = self.narrowed_zones(dashboard, zones)
                print(f"nested flow zones {zones} kept; showed {dashboard!r} to lay it out"
                      + (f", still narrower: {left}" if left else ""), flush=True)
            # Applying the whole document shows hidden sheets and activates another sheet.
            shown = sorted(hidden - self.hidden_sheets())
            if shown:
                self.command_result("set-sheets-hidden", {"sheets": shown, "is-hidden": True})
            if self.active_sheet() != active:
                self.command_result("goto-sheet", {"Sheet": active})
            try:
                warnings = self.restore_card_strip_sizes(document)
                if warnings:
                    body = json.loads(data)
                    body.setdefault('warnings', []).extend(warnings)
                    data = json.dumps(body).encode()
            except (ValueError, RuntimeError) as error:
                return failed_operation("apply-workbook-document", str(error))
        return status, headers, data

    def restore_card_strip_sizes(self, posted):
        """Import recreates shown card layouts using truncated DPI sizes. Restore explicit sizes
        through those widgets without activating sheets (which would change their selection).
        Automatic content heights and cards with no live resize boundary keep document semantics.
        """
        root = ET.fromstring(posted.toxml())
        wanted = explicit_card_strip_sizes(root)
        if not wanted:
            return []
        live, _ = self.workbook_document()
        actual = explicit_card_strip_sizes(ET.fromstring(live.toxml()))
        with self.ui_busy, self.desktop_ui().operation(guard=True) as report:
            restored = {}
            skipped = []
            for key, size in wanted.items():
                if key not in actual or actual[key] == size:
                    continue
                name, edge, index = key
                window = next(w for w in root.findall('windows/window') if w.get('name') == name)
                strip = next(e for e in window.findall('cards/edge') if e.get('name') == edge).findall('strip')[index]
                card = next(iter(strip.findall('card')), None)
                result = self.desktop_ui().call("resizeCardStrip", {"worksheetName": name, "edge": edge,
                                                                       "index": index, "size": size,
                                                                       "card": card.get('type') if card is not None else None}, timeout=15)
                if result.get("resized"):
                    restored[key] = size
                elif result.get('reason') in ('native-size-limit', 'layout-unavailable'):
                    skipped.append((key, size, result))
        if failure := dialog_failure(report):
            raise ValueError(failure)
        if restored or skipped:
            live, _ = self.workbook_document()
            actual = explicit_card_strip_sizes(ET.fromstring(live.toxml()))
            for key, size in restored.items():
                if actual.get(key) != size:
                    skipped.append((key, size, {'reason': 'readback-mismatch'}))
        warnings = []
        for (name, edge, index), size, result in skipped:
            if result['reason'] == 'native-size-limit':
                reason = f"native range is {result['minimum']}..{result['maximum']} workbook pixels"
                code = 'native-card-strip-size-limit'
            elif result['reason'] == 'layout-unavailable':
                reason = 'the hidden worksheet has no live resize boundary after delivery of its pending layout'
                code = 'native-card-strip-layout-unavailable'
            else:
                reason = 'the final native geometry readback differs from the requested size'
                code = 'native-card-strip-readback-mismatch'
            warnings.append({'code': code,
                             'message': f"Worksheet {name!r} {edge} strip {index}: requested {size} was not restored; "
                                        f"{reason}. Tableau's imported size is {actual.get((name, edge, index))}."})
        return warnings

    def narrowed_zones(self, dashboard, zones):
        """The zones of `zones` in the dashboard's live layout that are still smaller than their parent."""
        document, _ = self.workbook_document()
        with document:
            return [zone.getAttribute("id") for board in document.getElementsByTagName("dashboard")
                    if board.getAttribute("name") == dashboard for zone in board.getElementsByTagName("zone")
                    if zone.getAttribute("id") in zones and zone.parentNode.nodeName == "zone"
                    and any(zone.getAttribute(key) != zone.parentNode.getAttribute(key) for key in "xywh")]

    def verify_failed_apply(self, data, before):
        """Report what a document apply Tableau answered with a failure really did.

        Desktop can answer "Command execution failed" for an apply whose import ran (seen while it was
        still busy with the previous apply). Once the document stops changing it is compared with the
        one read just before the POST: a changed document means the apply took effect, so the operation
        is reported SUCCEEDED with Tableau's answer as a warning; an unchanged one keeps the failure.
        """
        after, settled = self.settled_document()
        body = json.loads(data)
        if after == before or not settled:
            return data
        message = (body.pop("error", None) or {}).get("message", "")
        body["state"] = "SUCCEEDED"
        body.setdefault("warnings", []).append(
            {"code": "tableau-reported-failure", "message": f"Tableau answered \"{message}\" but applied the document."})
        print(f"apply answered FAILED ({message}) but changed the document; reported SUCCEEDED", flush=True)
        return json.dumps(body).encode()

    def hidden_sheets(self):
        hidden = set()
        for kind in SHEET_LISTS:
            body, failure = self.native_json(f"/v0/workbook/{kind}")
            if failure:
                raise ValueError(f"Tableau could not list {kind}: HTTP {failure[0]}.")
            hidden.update(item["name"] for item in body[kind] if item["hidden"])
        return hidden

    # Datasources ---------------------------------------------------------------------------

    def datasource_items(self):
        status, _, data = self.request("GET", DATASOURCES)
        if status != 200:
            raise ValueError(f"Tableau could not list datasources: HTTP {status}.")
        items = json.loads(data)["datasources"]
        status, _, raw = self.request("GET", DOCUMENT)
        if status != 200:
            raise ValueError(f"Tableau returned HTTP {status} for the workbook document.")
        sources = {
            source.get("name"): source
            for source in ET.fromstring(raw).findall("./datasources/datasource")
        }
        for item in items:
            # Desktop lists a Parameters datasource even when the document has no parameters.
            source = sources.get(item["name"], ET.Element("datasource"))
            if item["name"] not in sources and item["name"] != PARAMETERS:
                raise ValueError(f"The workbook document has no datasource named {item['name']!r}.")
            connection = source.find("connection")
            connection_class = connection.get("class") if connection is not None else None
            item["luid"] = None
            item["type"] = (
                "parameters" if item["name"] == PARAMETERS else "federated" if connection_class == "federated"
                else "cube" if connection_class in CUBE_CONNECTIONS else "relational"
            )
            item["isExtract"] = any(extract.get("enabled") == "true" for extract in source.findall("extract"))
            item["hasDownloadFilePermission"] = None
        return items

    def datasource_list(self, request):
        return json_response(200, {"datasources": self.datasource_items()})

    def datasource_item(self, request, id):
        matches = [item for item in self.datasource_items() if item["name"] == id]
        if len(matches) != 1:
            return problem(404, "datasource-not-found", "No datasource matched the requested id.")
        return json_response(200, matches[0])

    def datasource_names(self):
        status, _, data = self.request("GET", DATASOURCES)
        if status != 200:
            raise ValueError(f"Tableau could not list datasources: HTTP {status}.")
        return {item["name"]: item["caption"] for item in json.loads(data)["datasources"]}

    def validate_calculated_field(self, request, id):
        try:
            body = json.loads(request.body)
            formula, caption, field = (body.get(key) for key in ("formula", "caption", "fieldName"))
            if (not isinstance(body, dict) or set(body) - {"formula", "caption", "fieldName"}
                    or not isinstance(formula, str) or not formula
                    or any(value is not None and (not isinstance(value, str) or not value) for value in (caption, field))):
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            return problem(400, "invalid-request-body", "Expected formula, and optional caption and fieldName strings.")
        if id == PARAMETERS or id not in self.datasource_names():
            return problem(404, "datasource-not-found", "No datasource matched the requested id.")
        calculation = {"datasource": id}
        if field is not None:
            parsed = parse_field(field)
            column = None
            if parsed and parsed[0] == id:
                document, _ = self.workbook_document()
                with document:
                    column = next((
                        column for container in children(document.documentElement, "datasources")
                        for source in children(container, "datasource") if source.getAttribute("name") == id
                        for column in children(source, "column")
                        if column.getAttribute("name") == f"[{parsed[1]}]" and any(children(column, "calculation"))
                    ), None)
                    caption = column.getAttribute("caption") if column is not None else None
            if column is None:
                return json_response(200, {"isValid": False, "errors": [{
                    "position": 0, "length": 0,
                    "message": f"{field} is not a calculated field in datasource {id}.",
                }]})
            calculation["fn"] = field
        result = self.command_result("validate-formula-read-only", {
            "calculation": calculation, "datasource": id,
            "updated-calculation-formula": formula, "updated-calculation-caption": caption or "",
            "validate-caption": caption is not None and field is None, "is-full-styling": False,
        })["calculationValidation"]
        errors = [
            {"position": error["startPositionForError"], "length": error["lengthOfCalcOfError"],
             "message": error["errorMessage"]}
            for error in result["errorInfoList"]
        ]
        if not errors and result.get("errorString"):
            errors = [{"position": 0, "length": 0, "message": result["errorString"]}]
        return json_response(200, {"isValid": not errors, "errors": errors})

    def logical_tables(self, request, category, id):
        if category == "datasources":
            if id not in self.datasource_names():
                return problem(404, "datasource-not-found", "No datasource matched the requested id.")
            command = "api-get-datasource-logical-table-ids"
            parameters = {"datasource": id}
        else:
            name = self.sheet_name(id, "worksheets")
            if name is None:
                return problem(404, "sheet-not-found", "No worksheet matched the requested id.")
            command = "api-get-worksheet-logical-table-ids"
            parameters = {"visual-id-pres-model": {"worksheet": name}}
        status, _, data = self.invoke(command, {**parameters, "version-name": DATA_MODEL_VERSION})
        if status != 200:
            return problem(502, "logical-table-list-failed", f"Tableau returned HTTP {status}.")
        operation = json.loads(data)
        tables = operation.get("result", {}).get("showDataTableIdWithCaptionList")
        if operation.get("state") != "SUCCEEDED" or not isinstance(tables, list):
            return problem(502, "logical-table-list-failed", "Tableau did not return logical tables.")
        return json_response(200, {"tables": [
            {"id": table["showDataTableId"], "caption": table["showDataTableCaption"]}
            for table in tables
        ]})

    def logical_data(self, request, category, id, logicalTableId, native=False):
        options = request.query
        try:
            rows = int(options.get("maxRows", ["1000" if native else "0"])[0])
            if rows < 0 or (native and not 1 <= rows <= 10000):
                raise ValueError
            rows = min(rows or 10000, 10000)
            booleans = {}
            for option, default in (("ignoreAliases", "true"), ("ignoreSelection", "false"), ("includeAllColumns", "true")):
                value = options.get(option, [default])[0]
                if value not in {"true", "false"}:
                    raise ValueError
                booleans[option] = value == "true"
        except ValueError:
            return problem(400, "invalid-query-parameter", "Invalid row limit or boolean option.")
        status, headers, data = self.logical_tables(request, category, id)
        if status != 200:
            return status, headers, data
        tables = json.loads(data)["tables"]
        table = logicalTableId
        if table == "single-table-id-sentinel":
            if len(tables) != 1:
                return problem(500, "operation-failed", "Expected exactly one logical table.")
            table = tables[0]["id"]
        if not any(item["id"] == table for item in tables):
            return problem(404, "logical-table-not-found", "No table matched the requested id.")
        parameters = {
            "version-name": DATA_MODEL_VERSION,
            "show-data-table-id": table, "max-rows": rows,
            "ignore-aliases": booleans["ignoreAliases"],
        }
        if category == "datasources":
            command = "api-get-datasource-logical-table-data"
            parameters["datasource"] = id
        else:
            command = "api-get-worksheet-underlying-logical-table-data"
            parameters.update({
                "visual-id-pres-model": {"worksheet": self.sheet_name(id, "worksheets")},
                "ignore-selection": booleans["ignoreSelection"],
                "include-all-columns": booleans["includeAllColumns"],
            })
        status, _, data = self.invoke(command, parameters)
        if status != 200:
            return problem(502, "logical-table-data-failed", f"Tableau returned HTTP {status}.")
        operation = json.loads(data)
        model = operation.get("result", {}).get("dataTablePresModel", {})
        raw = model.get("showDataTable")
        if operation.get("state") != "SUCCEEDED" or not isinstance(raw, str):
            return problem(502, "logical-table-data-failed", "Tableau did not return logical table data.")
        parsed = json.loads(raw)
        if native:
            return json_response(200, parsed)
        try:
            return json_response(200, typed_table(parsed["table"], model, options))
        except (KeyError, TypeError, ValueError, IndexError):
            return problem(502, "logical-table-data-failed", "Unexpected Tableau column metadata or cell format.")

    # Diagnostics ---------------------------------------------------------------------------

    def workbook_diagnostics(self, request):
        body, failure = self.native_json("/v0/workbook/worksheets")
        if failure:
            return failure
        return json_response(200, {"worksheets": [
            self.worksheet_diagnostics_entry(item["id"], item["name"]) for item in body["worksheets"]]})

    def worksheet_diagnostics(self, request, id):
        body, failure = self.native_json("/v0/workbook/worksheets")
        if failure:
            return failure
        target = parse_id(id)
        matches = [item for item in body["worksheets"] if target is not None and parse_id(item["id"]) == target]
        if len(matches) != 1:
            return problem(404, "sheet-not-found", "No worksheet matched the requested id.")
        return json_response(200, {"worksheets": [
            self.worksheet_diagnostics_entry(matches[0]["id"], matches[0]["name"])]})

    def worksheet_diagnostics_entry(self, worksheet_id, name):
        """Used-field diagnostics from Tableau's visual specification, whose field items carry the
        shelf validator's isInvalid flag and its reason (the red pill tooltip). Filters and the Pages
        shelf are not part of it and have no validity flag in their native models."""
        try:
            spec = self.command_result("get-visual-specification", {"worksheet": name})["visualSpecification"]
            visual = {"worksheet": name}
            filters = self.command_result("get-worksheet-filters", {"visual-id-pres-model": visual})["filtersInfo"]
            pages = self.command_result("get-page-fields", {"visual-id-pres-model": visual})["pageFields"]
        except (ValueError, KeyError, TypeError) as error:
            return {"worksheetId": worksheet_id, "status": "unavailable",
                    "message": f"Tableau did not return the worksheet's visual specification: {error}"}
        located = [(field, shelf, "", "") for shelf, key in (("rows", "rowFields"), ("columns", "columnFields"))
                   for field in spec.get(key, [])]
        located += [
            (pair["field"], "marks", str(index), pair["encodingTypePresModel"]["encodingType"])
            for index, marks in enumerate(spec.get("marksSpecifications", []))
            for pair in marks.get("fieldEncodingPairs", [])
        ]
        invalid = [invalid_field(*item) for item in located if item[0].get("isInvalid")]
        entry = {"worksheetId": worksheet_id, "status": "partial" if filters or pages else "complete",
                 "invalidFields": invalid}
        if filters or pages:
            entry["message"] = ("Rows, columns and marks encodings were checked; Tableau reports no field "
                                "validity for the worksheet's filters and Pages shelf.")
        return entry

    # Worksheet commands --------------------------------------------------------------------

    def worksheet_schema(self, request, id):
        name = self.sheet_name(id, "worksheets")
        if name is None:
            return problem(404, "sheet-not-found", "No worksheet matched the requested id.")
        status, _, data = self.invoke("api-get-data-schema-pres-model", {"worksheet": name})
        if status != 200:
            return problem(502, "worksheet-schema-failed", f"Tableau returned HTTP {status}.")
        operation = json.loads(data)
        schema = operation.get("result", {}).get("dataSchema")
        if operation.get("state") != "SUCCEEDED" or not isinstance(schema, dict):
            return problem(502, "worksheet-schema-failed", "Tableau did not return a worksheet data schema.")
        return json_response(200, schema)

    def show_me_options(self, request, id):
        """Tableau's native Show Me model for the worksheet and selected-field context."""
        query = request.query
        unknown = set(query) - {"dataSource", "fieldsSelectedInSchemaViewer", "selectionMode"}
        if unknown:
            return problem(400, "invalid-query-parameter", f"Unrecognized query parameter {sorted(unknown)[0]!r}.")
        data_source = query.get("dataSource")
        if data_source is not None and (len(data_source) != 1 or not data_source[0]):
            return problem(400, "invalid-query-parameter", "dataSource must be given once and not be empty.")
        data_source = data_source[0] if data_source else None
        mode = query.get("selectionMode")
        if mode is not None and (len(mode) != 1 or mode[0] not in ("ambient", "explicit")):
            return problem(400, "invalid-query-parameter", "selectionMode must be given once as ambient or explicit.")
        mode = mode[0] if mode else None
        fields = query.get("fieldsSelectedInSchemaViewer")
        if mode == "ambient" and fields:
            return problem(400, "invalid-query-parameter",
                           "selectionMode=ambient cannot be combined with fieldsSelectedInSchemaViewer.")
        name = self.sheet_name(id, "worksheets")
        if name is None:
            return problem(404, "sheet-not-found", "No worksheet matched the requested id.")
        names = self.datasource_names()
        captions = set(names.values()) - set(names)
        if data_source is not None and data_source not in names:
            if data_source in captions:
                return problem(400, "invalid-query-parameter",
                               f"dataSource {data_source!r} is a datasource caption; use its internal name.")
            return problem(404, "datasource-not-found", "No datasource matched the requested name.")
        known = self.datasource_fields()
        for index, field in enumerate(fields or []):
            parsed = parse_field(field)
            reason = (
                "is not a fully qualified [datasource].[field] name" if parsed is None
                else "uses a datasource caption; use its internal name" if parsed[0] in captions and parsed[0] not in names
                else "names an unknown datasource" if parsed[0] not in names
                else "names an unknown field" if parsed[1] not in known.get(parsed[0], set())
                else None
            )
            if reason:
                return problem(400, "invalid-query-parameter",
                               f"fieldsSelectedInSchemaViewer[{index}] {field!r} {reason}.")
        parameters = {"worksheet": name}
        if data_source is not None:
            parameters["datasource"] = data_source
        explicit = fields is not None or mode == "explicit"
        if explicit:
            parameters["field-vector"] = fields or []

        def invoke():
            status, _, data = self.invoke("get-show-me", parameters)
            if status != 200 or json.loads(data).get("state") != "SUCCEEDED":
                raise RuntimeError(f"Tableau get-show-me did not succeed (HTTP {status}).")

        try:
            model = self.show_me_model_reader().read(invoke, name, len(fields or []) if explicit else None)
        except RuntimeError as error:
            return problem(500, "show-me-failed", str(error))
        types = self.spec["components"]["schemas"]["ShowMeType"]["enum"]
        options = []
        for tile in model["tiles"]:
            if not 0 <= tile["type"] < len(types):
                return problem(500, "show-me-failed", f"Tableau returned an unknown Show Me type {tile['type']}.")
            options.append({
                "showMeType": types[tile["type"]], "isApplicable": tile["applicable"],
                "vizHasRequiredFields": tile["viz"], "dataSourceHasRequiredFields": tile["dataSource"],
                "helpUrl": tile["help"],
            })
        return json_response(200, {"worksheet": {"id": id, "name": name}, "options": options})

    def show_me_model_reader(self):
        session = self.frida_session()
        with self.attach_lock:
            if self.show_me_reader is None:
                from tableau_show_me import attach_show_me_reader
                self.show_me_reader = attach_show_me_reader(process_image(self.pid), session)
            return self.show_me_reader

    def datasource_fields(self):
        """Field names per internal datasource name: columns and declared column instances."""
        status, _, raw = self.request("GET", DOCUMENT)
        if status != 200:
            raise ValueError(f"Tableau returned HTTP {status} for the workbook document.")
        fields = {}
        root = ET.fromstring(raw)
        for source in root.findall("./datasources/datasource"):
            names = fields.setdefault(source.get("name"), {":Measure Names", "Multiple Values"})
            names.update(unbracket(column.get("name", "")) for column in source.iter("column"))
        for dependency in root.iter("datasource-dependencies"):
            names = fields.setdefault(dependency.get("datasource"), set())
            for tag in ("column", "column-instance"):
                names.update(unbracket(element.get("name", "")) for element in dependency.findall(tag))
        return fields

    def show_me(self, request, id):
        types = self.spec["components"]["schemas"]["ShowMeType"]["enum"]
        try:
            body = json.loads(request.body)
            data_source, fields = body.get("dataSource"), body.get("fieldsSelectedInSchemaViewer")
            if (set(body) - {"showMeType", "dataSource", "fieldsSelectedInSchemaViewer"}
                    or body.get("showMeType") not in types
                    or (data_source is not None and not isinstance(data_source, str))
                    or (fields is not None and not (isinstance(fields, list) and all(isinstance(f, str) for f in fields)))):
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            return problem(400, "invalid-request-body", "Expected a ShowMeType showMeType and optional dataSource and fields.")
        name = self.sheet_name(id, "worksheets")
        if name is None:
            return problem(404, "sheet-not-found", "No worksheet matched the requested id.")
        names = self.datasource_names()
        captions = set(names.values()) - set(names)
        if data_source is not None and data_source not in names:
            if data_source in captions:
                return problem(400, "invalid-request-body", f"{data_source!r} is a datasource caption; use its internal name.")
            return problem(404, "datasource-not-found", "No datasource matched the requested name.")
        for index, field in enumerate(fields or []):
            parsed = parse_field(field)
            if parsed is None or parsed[0] not in names or (data_source is not None and parsed[0] != data_source):
                return problem(400, "invalid-request-body",
                               f"fieldsSelectedInSchemaViewer[{index}] {field!r} is not a field of an internal datasource name.")
        parameters = {"worksheet": name, "show-me-command-type": body["showMeType"]}
        if data_source is not None:
            parameters["datasource"] = data_source
        if fields is not None:
            parameters["field-vector"] = fields
        # Desktop reports an inapplicable Show Me type as SUCCEEDED and leaves the sheet as it was;
        # the 0.2.34 contract answers that case with 409.
        before = self.document_element("worksheets", "worksheet", name)
        response = self.invoke("show-me", parameters)
        status, _, data = response
        if (status == 200 and json.loads(data).get("state") == "SUCCEEDED"
                and self.document_element("worksheets", "worksheet", name) == before):
            return problem(409, "show-me-not-applicable",
                           f"Tableau left {name!r} unchanged: {body['showMeType']} is not applicable here.")
        return response

    def sort(self, request, id):
        try:
            body = json.loads(request.body)
            field = body["fieldName"]
            direction = body.get("direction", "asc")
            sort_type = body.get("sortType", "data-source-order")
            clear = body.get("clearSort", False)
            if (not isinstance(field, str) or direction not in ("asc", "desc")
                    or sort_type not in ("data-source-order", "alpha") or not isinstance(clear, bool)):
                raise ValueError
        except (ValueError, TypeError, KeyError, AttributeError):
            return problem(400, "invalid-request-body", "Expected fieldName, and valid direction, sortType and clearSort.")
        if parse_id(id) is None:
            return problem(404, "sheet-not-found", "The worksheet id is malformed.")
        name = self.sheet_name(id, "worksheets")
        if name is None:
            return failed_operation("tabdoc:sort", "No worksheet matched the requested id.")
        parsed = parse_field(field)
        if parsed is None:
            return failed_operation("tabdoc:sort", "fieldName must have the form [Datasource Caption].[field-instance].")
        names = self.datasource_names()
        by_caption = [internal for internal, caption in names.items() if caption == parsed[0]]
        datasource = parsed[0] if parsed[0] in names else by_caption[0] if len(by_caption) == 1 else None
        if datasource is None:
            return failed_operation("tabdoc:sort", f"No single datasource is named or captioned {parsed[0]!r}.")
        parameters = {"global-field-name": f"[{escape_bracket(datasource)}].[{escape_bracket(parsed[1])}]", "worksheet": name}
        parameters.update({"clear-sort": True} if clear else {"sort-by": sort_type, "sort-order": direction})
        return self.invoke("sort", parameters)

    # Images --------------------------------------------------------------------------------

    def rendered(self, render, show=None):
        """Run one native render under the UI guard. A sheet Tableau cannot draw (for example one whose data
        source failed to connect) makes the export raise a modal error dialog and wait for a click; the guard
        closes it and the render fails with its text instead of timing out. `show` is the sheet shown for the render
        (an inactive sheet comes out blank or raises that dialog); the sheet that was shown comes back after it."""
        with self.exclusive, self.ui_busy:
            for attempt in range(2):
                with self.desktop_ui().operation(guard=True) as report:
                    if self.pane_fix:
                        self.pane_fix.take()
                    error, response = None, None
                    active = self.active_sheet() if show else None
                    try:
                        if show and show != active:
                            self.command_result("goto-sheet", {"Sheet": show})
                            self.settle_render()
                            # The new view can put its legend cards back during the render.
                            self.restore_hidden_legends(show)
                        response = render()
                    except (OSError, ValueError, RuntimeError) as raised:
                        error = raised
                    finally:
                        if show and show != active:
                            self.command_result("goto-sheet", {"Sheet": active})
                    if self.pane_fix:
                        corrections = self.pane_fix.take()
                        if corrections:
                            print(f"Corrected {len(corrections)} empty SVG pane viewport(s).", flush=True)
                failure = dialog_failure(report)
                # A sheet changed while another sheet was shown still has its render pending when it is shown again;
                # an export that meets it fails once with this error report, and the same export after it works.
                if not (failure and RENDER_PENDING_ERROR in failure and attempt == 0):
                    break
        if failure:
            raise RuntimeError(failure)
        if error:
            raise error
        return response

    def settle_render(self, timeout=RENDER_SETTLE_TIMEOUT):
        """Wait until Tableau's thread pool has been idle for two polls: showing a sheet returns before the sheet
        has rendered, and exporting meanwhile fails."""
        deadline, quiet = time.monotonic() + timeout, 0
        while time.monotonic() < deadline:
            info = self.command_result("get-running-thread-info", {}, "tabui")["runningThreadInfoPresModel"]
            quiet = quiet + 1 if info["threadPoolUseCount"] == 0 else 0
            if quiet >= 2:
                return
            time.sleep(0.15)

    def worksheet_image(self, request, id):
        sheet, failure = self.native_json(f"/v0/workbook/worksheets/{quote(id, safe='')}")
        if failure:
            return failure
        # Every image is rendered with its sheet shown: an inactive sheet comes out blank or makes Tableau raise an
        # error dialog. The image is Tableau's export-worksheet-image with layout options that follow the sheet's
        # cards (the native /image route always draws every legend and the caption).
        return self.file_image(request, lambda target, mime: export_layout_image(self, sheet["name"], target, mime),
                               sheet["name"])

    def dashboard_image(self, request, id):
        name = self.sheet_name(id, "dashboards")
        if name is None:
            return problem(404, "sheet-not-found", "No dashboard matched the requested id.")
        return self.native_image(request, name)

    def storyboard_image(self, request, id):
        target = parse_id(id)
        matches = [kind for _, identifier, kind in self.sheet_inventory() if target and identifier == target]
        if not matches:
            return problem(404, "sheet-not-found", "No sheet matched the requested id.")
        if matches[0] != "storyboards":
            return problem(409, "operation-failed", "The id does not resolve to a storyboard.")

        def export(path, mime):
            result = self.command_result("export-dashboard-image-to-file-or-bytes", {
                "sheetdoc-id": id, "file-path": str(path), "mime-type": mime}, timeout=45)
            if not path.is_file():
                raise ValueError(f"Tableau did not write the storyboard image: {result}")

        return self.file_image(request, export, self.sheet_name(id, "storyboards"))

    def native_image(self, request, show):
        response = self.rendered(lambda: self.native(request), show)
        status, headers, data = response
        if status != 200:
            return response
        body = json.loads(data)
        if "imageBase64" in body:
            head = base64.b64decode(body["imageBase64"][:64])
        else:
            with open(body["filePath"], "rb") as stream:
                head = stream.read(64)
        return json_response(200, {**body, "effectiveMimeType": sniff_mime(head)})

    def file_image(self, request, export, show):
        file_path = request.query.get("filePath", [None])[0]
        if file_path is not None and not valid_file_path(file_path):
            return problem(400, "invalid-query-parameter", "filePath must be an absolute file path.")
        requested = request.query.get("mimeType", ["image/png"])[0]
        mime = requested if requested == "image/svg+xml" else MIME_ALIASES.get(requested.lower(), "image/png")
        with tempfile.TemporaryDirectory(prefix="tableau-bridge-image-") as directory:
            target = Path(file_path) if file_path else Path(directory) / "image"
            self.rendered(lambda: export(target, mime), show)
            data = target.read_bytes()
        effective = sniff_mime(data[:64])
        width, height = image_size(data, effective)
        result = {"filePath": file_path} if file_path else {"imageBase64": base64.b64encode(data).decode()}
        return json_response(200, {**result, "effectiveMimeType": effective, "width": width, "height": height})

    # Extensions ----------------------------------------------------------------------------

    def workbook_extensions(self, request):
        status, _, raw = self.request("GET", DOCUMENT)
        if status != 200:
            raise ValueError(f"Tableau returned HTTP {status} for the workbook document.")
        workbook = ET.fromstring(raw)
        ids = {}
        for kind in ("worksheets", "dashboards"):
            body, failure = self.native_json(f"/v0/workbook/{kind}")
            if failure:
                raise ValueError(f"Tableau could not list {kind}: HTTP {failure[0]}.")
            ids.update({(kind[:-1], item["name"]): item["id"] for item in body[kind]})
        extensions = []
        for kind in ("worksheet", "dashboard"):
            for sheet in workbook.findall(f"./{kind}s/{kind}"):
                if sheet.get("type") == "storyboard":
                    continue
                for add_in in sheet.iter("add-in"):
                    url = add_in.get("extension-url", "")
                    extensions.append({
                        "instanceId": add_in.get("instance-id"),
                        "sheet": {"id": ids[(kind, sheet.get("name"))], "kind": kind},
                        "extension": {"id": add_in.get("add-in-id"), "version": add_in.get("extension-version"),
                                      "url": url},
                        "packagePath": (os.path.normpath(url[len(UNZIPPED_PACKAGE):])
                                        if url.startswith(UNZIPPED_PACKAGE) else None),
                    })
        return json_response(200, {"extensions": extensions})

    # Save, close and export (Desktop UI driver) ------------------------------------------------

    def frida_session(self):
        """One Frida session per Desktop process, shared by the SVG pane fix and the UI driver."""
        with self.attach_lock:
            if self.frida is None:
                import frida
                from tableau_svg_pane_fix import attach_process
                try:
                    self.frida = attach_process(self.pid)
                except (TimeoutError, frida.InvalidOperationError, frida.PermissionDeniedError,
                        frida.ProcessNotFoundError, frida.TransportError) as error:
                    raise RuntimeError(f"Could not attach to Tableau PID {self.pid}: {error}") from error
            return self.frida

    def desktop_ui(self):
        session = self.frida_session()
        with self.attach_lock:
            if self.ui is None:
                from tableau_desktop_ui import attach_desktop_ui
                self.ui = attach_desktop_ui(process_image(self.pid), session)
            return self.ui

    def ui_operation(self, kind, perform):
        """Run perform() -> (state, error) as an Operation.

        Answers 200 with the settled Operation when it finishes within SYNC_WINDOW, otherwise 202
        with the RUNNING operation, registered for GET /v0/operations until it settles (a prompt
        that waits for a person keeps it RUNNING).
        """
        if not self.ui_busy.acquire(blocking=False):
            return problem(503, "operation-pending", "Another save, close or export operation is still running.")
        stamp = now()
        operation = {"id": f"op_{uuid4()}", "kind": kind, "state": "RUNNING", "createdAt": stamp,
                     "updatedAt": stamp, "warnings": []}
        settled = threading.Event()

        def run():
            try:
                state, error = perform()
            except Exception as failure:  # The worker thread settles every failure as FAILED.
                state, error = "FAILED", {"code": "operation-failed", "message": str(failure)}
            with self.operations_lock:
                stamp = now()
                operation.update(state=state, updatedAt=stamp, completedAt=stamp)
                if error:
                    operation["error"] = error
            self.ui_busy.release()
            settled.set()

        threading.Thread(target=run, daemon=True).start()
        if settled.wait(SYNC_WINDOW):
            return operation_response(200, operation)
        with self.operations_lock:
            self.registered[operation["id"]] = operation
            body = dict(operation)
        status, headers, data = operation_response(202, body)
        return status, {**headers, "Location": f"/v0/operations/{body['id']}", "Retry-After": "1"}, data

    def save_workbook(self, request):
        body = json_object(request.body)
        if body is None:
            return problem(400, "invalid-request-body", "The request body must be a JSON object.")
        file_path = body.get("filePath")
        if not isinstance(file_path, str) or not file_path:
            file_path = None
        elif failure := output_path_problem(file_path, WORKBOOK_EXTENSIONS):
            return failure
        ui = self.desktop_ui()
        if not ui.state()["workspace"]:
            return settled_operation("save-workbook-file")
        # createExtract answers the "Pending Extract Creation" prompt of a workbook with a pending extract.
        press = EXTRACT_PROMPT if body.get("createExtract") is True else None
        if file_path is None:
            return self.ui_operation("save-workbook-file", lambda: self.save_in_place(ui, press))
        return self.ui_operation("save-workbook-file", lambda: self.save_as(ui, Path(file_path), press))

    def save_in_place(self, ui, press=None):
        from tableau_desktop_ui import SAVE_WORKBOOK
        before = ui.state()["savePath"]
        with ui.operation(press=press) as report:
            ui.run_command(SAVE_WORKBOOK)
        workbook, failure = self.native_json("/v0/workbook")
        if failure:
            raise ValueError(f"Tableau returned HTTP {failure[0]} for the workbook after saving.")
        # A Save As dialog a person answered re-points the document; a dismissed one leaves it.
        saved_to_new_path = ui.state()["savePath"] != before
        if not workbook["unsavedChanges"] and (saved_to_new_path or not report["fileDialogs"]):
            return "SUCCEEDED", None
        if report["seen"] or report["fileDialogs"]:
            return "CANCELLED", None
        return "FAILED", {"code": "operation-failed", "message": "Tableau did not save the workbook."}

    def save_as(self, ui, path, press=None):
        from tableau_desktop_ui import SAVE_AS_WORKBOOK
        if not path.parent.is_dir():
            return "FAILED", {"code": "file-not-found", "message": f"The folder {path.parent} does not exist."}
        before = file_stamp(path)
        with ui.operation(answer=str(path), press=press) as report:
            ui.run_command(SAVE_AS_WORKBOOK)
        if report["answered"] and file_stamp(path) not in (None, before) and same_path(ui.state()["savePath"], path):
            self.saved_as = str(path)
            return "SUCCEEDED", None
        if report["seen"]:
            return "CANCELLED", None
        return "FAILED", {"code": "operation-failed", "message": f"Tableau did not save the workbook as {path}."}

    def close_workbook(self, request):
        ui = self.desktop_ui()
        if not ui.state()["workspace"]:
            return settled_operation("close-workbook")
        return self.ui_operation("close-workbook", lambda: self.close(ui))

    def close(self, ui):
        from tableau_desktop_ui import CLOSE_WORKBOOK
        with ui.operation() as report:
            ui.run_command(CLOSE_WORKBOOK)
        if any(event["kind"] == "workbook-closed" for event in report["events"]):
            self.saved_as = None
            return "SUCCEEDED", None
        if report["seen"]:
            return "CANCELLED", None
        return "FAILED", {"code": "operation-failed", "message": "Tableau did not close the workbook."}

    def export_workbook(self, request):
        body = json_object(request.body)
        if body is None:
            return problem(400, "invalid-request-body", "The request body must be a JSON object.")
        export_format, file_path = body.get("format"), body.get("filePath")
        if export_format not in EXPORT_EXTENSIONS:
            return problem(400, "invalid-request-body", f"format must be one of {', '.join(EXPORT_EXTENSIONS)}.")
        if not isinstance(file_path, str) or not file_path:
            return problem(400, "invalid-request-body", "filePath is required.")
        if failure := output_path_problem(file_path, EXPORT_EXTENSIONS[export_format]):
            return failure
        version = None
        if export_format == "prior-version":
            release = body.get("targetVersion")
            if not isinstance(release, str) or not release:
                return problem(400, "invalid-request-body", "targetVersion is required for prior-version.")
            version = internal_version(release)
            if version is None:
                return problem(400, "unsupported-target-version", f"Tableau cannot export to release {release!r}.")
        ui = self.desktop_ui()
        if not ui.state()["workspace"]:
            return settled_operation("export-workbook-as", "FAILED", {
                "code": "operation-failed", "message": "No workbook is open."})
        return self.ui_operation("export-workbook-as", lambda: self.export(ui, export_format, Path(file_path), version))

    def export(self, ui, export_format, path, version):
        """Export with the dialogs answered: the file dialog with path, the PDF options with the whole
        workbook; any other dialog is closed and fails the export."""
        from tableau_desktop_ui import EXPORT_PACKAGED_WORKBOOK, PRINT_TO_PDF
        if not path.parent.is_dir():
            return "FAILED", {"code": "file-not-found", "message": f"The folder {path.parent} does not exist."}
        before = file_stamp(path)
        failure = None
        with ui.operation(answer=str(path), guard=True, pdf=export_format == "pdf") as report:
            if export_format == "packaged-workbook":
                ui.run_command(EXPORT_PACKAGED_WORKBOOK)
            elif export_format == "pdf":
                ui.run_command(PRINT_TO_PDF)
            else:
                command, parameters = (
                    ("export-power-point-ui", {"selected-sheet-ids": self.tab_sheets(), "export-origin-url": ""})
                    if export_format == "powerpoint" else ("export-as-version", {"target-version": version}))
                try:
                    self.command_result(command, parameters, namespace="tabui", timeout=600)
                except ValueError as error:
                    failure = str(error)
        dialogs = [event["window"] for event in report["events"] if event["kind"] == "dialog-closed"]
        if dialogs:
            messages = [re.sub(r"<[^>]+>", "", window.get("messageText") or window["title"]) for window in dialogs]
            error = {"code": "operation-failed", "message": "Tableau showed a dialog: " + " | ".join(messages)}
            codes = re.findall(r"\b[0-9A-F]{8}\b", " ".join(messages))
            if codes:
                error["tableauErrorCode"] = codes[0]
            return "FAILED", error
        if failure or not report["answered"] or file_stamp(path) in (None, before):
            return "FAILED", {"code": "operation-failed", "message": failure or f"Tableau did not write {path}."}
        return "SUCCEEDED", None

    def tab_sheets(self):
        """Names of the sheets shown as tabs, in tab order."""
        sheets = []
        for kind in SHEET_LISTS:
            body, failure = self.native_json(f"/v0/workbook/{kind}")
            if failure:
                raise ValueError(f"Tableau could not list {kind}: HTTP {failure[0]}.")
            sheets += [(item["index"], item["name"]) for item in body[kind] if not item["hidden"]]
        return [name for _, name in sorted(sheets)]


def card_image_options(session, worksheet):
    """The image layout options that follow the worksheet's cards: Tableau's defaults draw every legend, the caption
    and the title whatever the window shows, so a hidden card still came out in the image. {} when the worksheet
    has no window yet."""
    try:
        types = {card for card, _ in session.window_card_list(worksheet)}
    except ValueError:
        return {}
    return {"showTitle": "title" in types, "showCaption": "caption" in types,
            "showColorLegend": "color" in types, "showShapeLegend": "shape" in types,
            "showSizeLegend": "size" in types, "showMapLegend": "map" in types}


def export_layout_image(session, worksheet, pending, mime="image/svg+xml", limited=True):
    """Run Tableau's native export-worksheet-image with the worksheet's own layout options.

    With limited=True this produces the same image as the External API /image route.
    With limited=False rows and columns outside the visible viewport are included.
    """
    visual = {"worksheet": worksheet}
    status, _, response = session.invoke("get-export-image-layout-options", {"visual-id-pres-model": visual})
    if status != 200:
        raise RuntimeError(f"Tableau could not read the image layout for {worksheet!r}: HTTP {status}.")
    layout = json.loads(response)
    options = (layout.get("result") or {}).get("exportImageLayoutOptions")
    if layout.get("state") != "SUCCEEDED" or not isinstance(options, dict):
        raise RuntimeError(f"Tableau returned no image layout for {worksheet!r}: {layout.get('state')}.")
    options = {**options, "isLimited": limited, **card_image_options(session, worksheet)}
    status, _, response = session.invoke("export-worksheet-image", {
        "visual-id-pres-model": visual,
        "file-name": str(pending),
        "mime-type": mime,
        "export-image-layout-options": options,
    }, timeout=45)
    if status != 200:
        raise RuntimeError(f"Tableau could not export the worksheet {worksheet!r}: HTTP {status}.")
    operation = json.loads(response)
    if operation.get("state") != "SUCCEEDED" or not Path(pending).is_file():
        raise RuntimeError(f"Tableau did not write the worksheet {worksheet!r}: {operation.get('state')}.")


ATTRIBUTE_WHITESPACE = {"\r": b"&#13;", "\n": b"&#10;", "\t": b"&#9;"}


def serialize_xml(node):
    """Serialize a minidom node as UTF-8 with attribute whitespace kept as character references.

    minidom before Python 3.13 writes raw newlines in attribute values, which every XML parser
    then normalizes to spaces; Tableau formulas such as SCRIPT_REAL scripts would lose their lines.
    """
    markers = {character: chr(0xE000 + index) for index, character in enumerate(ATTRIBUTE_WHITESPACE)}
    elements = [node] if node.nodeType == node.ELEMENT_NODE else []
    elements += node.getElementsByTagName("*")
    attributes = [attribute for element in elements for attribute in element.attributes.values()]
    original = {}
    for attribute in attributes:
        if any(character in attribute.value for character in markers):
            original[attribute] = attribute.value
            attribute.value = attribute.value.translate(str.maketrans(markers))
    try:
        payload = node.toxml(encoding="utf-8")
    finally:
        for attribute, value in original.items():
            attribute.value = value
    if original:
        encoded = {character: marker.encode() for character, marker in markers.items()}
        if sum(payload.count(marker) for marker in encoded.values()) != sum(
                value.count(character) for value in original.values() for character in markers):
            raise ValueError("The document already contains the private-use characters used for serialization.")
        for character, marker in encoded.items():
            payload = payload.replace(marker, ATTRIBUTE_WHITESPACE[character])
    return payload


def scene_label_bounds(element):
    return {key: element[key] for key in ("floatLeft", "floatTop", "floatWidth", "floatHeight")}


def children(node, name):
    return (child for child in node.childNodes if child.nodeType == child.ELEMENT_NODE and child.tagName == name)


def explicit_card_strip_sizes(root):
    """Saved numeric strip dimensions, excluding Tableau's automatic content-height sentinel."""
    return {(window.get("name"), edge.get("name"), index): int(strip.get("size"))
            for window in root.findall("windows/window") if window.get("class") == "worksheet"
            for edge in window.findall("cards/edge") for index, strip in enumerate(edge.findall("strip"))
            if strip.get("size", "").isdigit() and 0 < int(strip.get("size")) < 2147483647}


def keep_nested_flow_zones(document):
    """Post every dashboard zone tree so that Tableau's dashboard reader keeps its nesting.

    Tableau's reader of dashboard zones (tabwbfileformat SetZonesFromDOM, run by file open and by the
    document import alike) replaces a layout-flow zone by its child when that zone has exactly one
    child zone and fills a layout-flow parent of the same orientation (same param and x/y/w/h). The
    Layout pane's own edits never do this (tabdoc move-zone-within-layout-tree keeps it), so building
    a nested container zone by zone through document applies lost it the moment it got its first
    child (Superstore Overview: zone 44 horz, only child of 26 horz). A zone with two or more children
    is kept. Such a zone is posted one layout unit narrower (shorter when it has no width), which the
    reader keeps; Tableau lays it out to its parent's size again when it next shows the dashboard (the
    apply alone keeps the narrower size, which a save then writes: post_document shows the dashboard).
    Returns {zone id: dashboard name} of the zones changed.
    """
    kept = {}
    for zone in document.getElementsByTagName("zone"):
        parent = zone.parentNode
        if parent.nodeName != "zone" or len(list(children(zone, "zone"))) != 1:
            continue
        flow = [(node.getAttribute("type-v2") or node.getAttribute("type")) == "layout-flow" for node in (zone, parent)]
        if not all(flow) or zone.getAttribute("param") != parent.getAttribute("param"):
            continue
        if any(zone.getAttribute(key) != parent.getAttribute(key) for key in "xywh"):
            continue
        for key in "wh":
            size = zone.getAttribute(key)
            if size.lstrip("-").isdigit() and int(size) > 0:
                zone.setAttribute(key, str(int(size) - 1))
                dashboard = zone.parentNode
                while dashboard is not None and getattr(dashboard, "tagName", None) != "dashboard":
                    dashboard = dashboard.parentNode
                kept[zone.getAttribute("id")] = dashboard.getAttribute("name") if dashboard is not None else ""
                break
    return kept


def action_elements(container):
    """The actions of an <actions> block (its datasource and dependency blocks are not actions)."""
    return [child for child in container.childNodes if child.nodeType == child.ELEMENT_NODE
            and child.tagName not in ("datasources", "datasource-dependencies")]


NATIVE_ACTION_TAGS = ("action", "nav-action", "edit-parameter-action", "edit-group-action")
ACTIONS_DIALOG = "@tableau/dashboard-actions-dialog"


PARAMETERS_DIALOG = "@tableau/parameters-dialog"
# A HybridUI dialog shows after its web view loads; the UI guard closes it on its 150 ms timer. The bridge
# watches for up to DIALOG_CLOSE_ATTEMPTS * DIALOG_CLOSE_WAIT seconds.
DIALOG_CLOSE_ATTEMPTS = 40
DIALOG_CLOSE_WAIT = 0.25
RELEASED_CONTROLLER_ERROR = "413B09CA"  # Tableau's error code for a command naming a released controller



# Commands that open an Edit dialog Tableau shows after the command returned (its web view loads first): the title
# starts with the value. The command waits for the dialog and closes it, so no later command meets it.
LATE_DIALOG_COMMANDS = {"set-axis-title": "Edit Axis", "set-axis-range-start": "Edit Axis", "set-axis-range-end": "Edit Axis"}
LATE_DIALOG_WAIT = 2.0


def dialog_failure(report, ignore=None):
    """The first dialog the UI guard had to close during an operation, as a failure message. A dialog whose title
    starts with `ignore` is the one the command is known to open."""
    dialogs = [event["window"] for event in report.get("events", []) if event["kind"] == "dialog-closed"
               and not (ignore and (event["window"].get("title") or "").startswith(ignore))]
    if not dialogs:
        return None
    buttons = dialogs[0].get("buttons") or []
    return "Tableau showed a dialog: " + re.sub(
        r"<[^>]+>", "", dialogs[0].get("messageText") or dialogs[0].get("title") or "") + (
        f" (buttons: {', '.join(buttons)})" if buttons else "")


def succeeded_operation(kind, result, warnings=()):
    stamp = now()
    return operation_response(200, {
        "id": f"op_{uuid4()}", "kind": kind, "state": "SUCCEEDED", "createdAt": stamp, "updatedAt": stamp,
        "completedAt": stamp, "warnings": list(warnings), "result": result})


def action_specification(element, fn):
    """Tableau's ActionSpecification (the Actions dialog's model) of a posted <action> element.

    <activation type> on-select | on-hover, none = run from the tooltip menu ("explicitly"), auto-clear;
    enabled; <source> type, datasource, worksheet, dashboard and <exclude-sheet> children; <link> (a URL
    action, or the field mapping of a filter action) as linkSpecification; <command> 'namespace:name' with
    its <param>s as scriptDescription. fn is the internal name ("" for a new action).
    """
    if element.tagName not in ("action", "nav-action"):
        raise ValueError(f"<{element.tagName}> is not authored through the Actions dialog commands")
    navigation = element.tagName == "nav-action"
    known = {"activation", "source"} | ({"params"} if navigation else {"link", "command"})
    unknown = [child.tagName for child in element.childNodes
               if child.nodeType == child.ELEMENT_NODE and child.tagName not in known]
    if unknown or set(element.attributes.keys()) - {"caption", "name", "enabled"}:
        raise ValueError(f"action {element.getAttribute('name')} has parts the Actions dialog model does not carry: "
                         f"{unknown or sorted(element.attributes.keys())}")
    activation = next(children(element, "activation"), None)
    source = next(children(element, "source"), None)
    link = next(children(element, "link"), None)
    command = next(children(element, "command"), None)
    attribute = lambda node, name: node.getAttribute(name) if node is not None else ""  # noqa: E731
    spec = {
        "fn": fn, "caption": element.getAttribute("caption"),
        "activation": attribute(activation, "type") or "explicitly",
        "isLink": link is not None, "isAutoClear": attribute(activation, "auto-clear") == "true",
        "isEnabled": element.getAttribute("enabled") != "false",
        "actionSource": {
            "sourceType": attribute(source, "type") or "sheet", "datasource": attribute(source, "datasource"),
            "worksheet": attribute(source, "worksheet"), "dashboard": attribute(source, "dashboard"),
            "excludeSheets": [sheet.getAttribute("name") for sheet in children(source, "exclude-sheet")]
            if source is not None else []},
        "runOnSingleSelectIsVisible": False, "runOnSingleSelectIsChecked": False,
    }
    if navigation:
        lookup = {param.getAttribute("name"): param.getAttribute("value")
                  for params in children(element, "params") for param in children(params, "param")}
        if not lookup.get("sheet") or set(lookup) - {"sheet", "single-select"}:
            raise ValueError("A go-to-sheet action needs a target sheet and optional single-select.")
        spec["scriptDescription"] = {"commandNamespace": "tabdoc", "commandName": "goto-sheet",
                                     "lookupTable": lookup}
    elif command is not None:
        namespace, _, name = command.getAttribute("command").partition(":")
        spec["scriptDescription"] = {"commandNamespace": namespace, "commandName": name, "lookupTable": {
            param.getAttribute("name"): param.getAttribute("value") for param in children(command, "param")}}
    else:
        spec["scriptDescription"] = {"commandNamespace": "", "commandName": ""}
    if link is not None:
        text = lambda name: "".join(  # noqa: E731
            node.data for child in children(link, name) for node in child.childNodes if node.nodeType == node.TEXT_NODE)
        spec["linkSpecification"] = {
            "caption": link.getAttribute("caption"), "urlString": link.getAttribute("expression"),
            "delimiter": link.getAttribute("delimiter"), "escapeString": link.getAttribute("escape"),
            "shouldUrlEscape": link.getAttribute("url-escape") == "true",
            "allowMultiSelect": link.getAttribute("multi-select") == "true",
            "allowNull": link.getAttribute("include-null") == "true",
            "urlActionTargetType": text("url-action-type") or "default-zone-or-browser",
            "zoneId": int(text("url-action-target") or 0)}
    return spec


def dialog_updates(element):
    """The update-parameter-action-dialog / update-set-action-dialog calls that set a posted action.

    The dialog lists source fields and target sets from its source sheet, so the source sheet goes
    first; a parameter action's aggregation applies to the chosen source field, so it comes after it.
    A fixed clear value is given as the dialog shows it (the typed prefix of the stored value dropped).
    """
    source = next(children(element, "source"), None)
    activation = next(children(element, "activation"), None)
    params = {param.getAttribute("name"): param.getAttribute("value")
              for container in children(element, "params") for param in children(container, "param")}
    if source is None or source.getAttribute("type") != "sheet" or not source.getAttribute("worksheet") \
            or source.getAttribute("dashboard"):
        raise ValueError(f"action {element.getAttribute('name')}: the dialog model takes one source worksheet")
    updates = [{"update-source-params-pres-model": {
        "sourceDestIcon": "worksheet", "sheetName": source.getAttribute("worksheet"), "includedSheetValues": []}}]
    common = {"caption": element.getAttribute("caption"),
              "activation": (activation.getAttribute("type") if activation is not None else "") or "explicitly"}
    known = {"activation", "source", "params"}
    if element.tagName == "edit-parameter-action":
        known |= {"agg-type", "clear-option"}
        updates.append({**common, "parameter-name": params.get("target-parameter", ""),
                        "field-name-allow-empty": params.get("source-field", "")})
        aggregation = next(children(element, "agg-type"), None)
        if aggregation is not None:
            updates.append({"aggregation": aggregation.getAttribute("type")})
        clear = next(children(element, "clear-option"), None)
        if clear is not None:
            updates.append({"parameter-action-clear-behavior": clear.getAttribute("type"),
                            "fixed-value-formatted": formatted_clear_value(clear.getAttribute("value"))})
        extra = set(params) - {"source-field", "target-parameter"}
    else:
        known |= {"add-or-remove-marks", "single-select"}
        marks = next(children(element, "add-or-remove-marks"), None)
        single = next(children(element, "single-select"), None)
        updates.append({**common, "target-set": params.get("target-group", ""),
                        "add-or-remove-marks": marks.getAttribute("value") if marks is not None else "assign",
                        "on-clear": params.get("selection-clear-set-option", "do-nothing"),
                        "run-on-single-select-is-checked": single is not None and single.getAttribute("value") == "true"})
        extra = set(params) - {"target-group", "selection-clear-set-option"}
    unknown = [child.tagName for child in element.childNodes
               if child.nodeType == child.ELEMENT_NODE and child.tagName not in known]
    if unknown or extra:
        raise ValueError(f"action {element.getAttribute('name')} has parts the dialog does not set: "
                         f"{unknown + sorted(extra)}")
    return updates


def formatted_clear_value(value):
    """A stored parameter value (s:LROOT:text, i:5, r:3:2:1.25, b:true, d:2020-01-31) as the dialog shows it."""
    for prefix, pattern in (("s:LROOT:", None), ("i:", None), ("b:", None), ("d:", None)):
        if value.startswith(prefix):
            return value[len(prefix):]
    match = re.fullmatch(r"r:\d+:\d+:(.*)", value)
    return match.group(1) if match else value


def action_content(element):
    """An action's content apart from its internal name; an empty <activation/> (menu) is no element."""
    signature = xml_signature(element)
    tag, attributes, text, nested = signature
    return (tag, tuple(item for item in attributes if item[0] != "name"), text,
            tuple(child for child in nested if child != ("activation", (), "", ())))


def xml_signature(element):
    """Element content ignoring attribute order, namespace declarations and whitespace-only text."""
    attributes = tuple(sorted(
        (key, value) for key, value in element.attributes.items()
        if key != "xmlns" and not key.startswith("xmlns:")))
    text = "".join(
        child.data for child in element.childNodes
        if child.nodeType in (child.TEXT_NODE, child.CDATA_SECTION_NODE)).strip()
    return (element.tagName, attributes, text, tuple(
        xml_signature(child) for child in element.childNodes if child.nodeType == child.ELEMENT_NODE))


def style_entries(datasource):
    """{(style-rule element, child signature)} and {(style-rule element, child identity)} of a datasource style.

    A child's identity is its tag and attributes without value: an encoding is identified by attr and
    field (its palette maps are its content), a format by attr, field and scope.
    """
    entries, keys = set(), set()
    for style in children(datasource, "style"):
        for rule in children(style, "style-rule"):
            for child in rule.childNodes:
                if child.nodeType == child.ELEMENT_NODE:
                    entries.add((rule.getAttribute("element"), xml_signature(child)))
                    keys.add((rule.getAttribute("element"), style_identity(child)))
    return entries, keys


def style_identity(child):
    return child.tagName, tuple(sorted((key, value) for key, value in child.attributes.items() if key != "value"))


def post_style_changes(datasource, live):
    """Keep only the new or changed style entries of a datasource posted in full; True when one replaces another.

    Desktop appends a posted datasource's style entries to the ones it keeps: each full post of the
    6-1 Orders datasource (a new calculation, a tooltip group) added another copy of its Category
    palette, and a posted palette for a field that already has one is kept beside the old one. On the
    next apply Desktop keeps one entry per field, the last (live, 7-2). So only new or changed entries
    are posted, and a change of an existing entry is followed by an apply without the style.
    """
    entries, keys = live
    replaced = False
    for style in list(children(datasource, "style")):
        for rule in list(children(style, "style-rule")):
            element = rule.getAttribute("element")
            for child in [node for node in rule.childNodes if node.nodeType == node.ELEMENT_NODE]:
                if (element, xml_signature(child)) in entries:
                    rule.removeChild(child)
                elif (element, style_identity(child)) in keys:
                    replaced = True
            if not any(node.nodeType == node.ELEMENT_NODE for node in rule.childNodes):
                style.removeChild(rule)
        if not any(node.nodeType == node.ELEMENT_NODE for node in style.childNodes):
            datasource.removeChild(style)
    return replaced


def xml_payload(request):
    """Parse an XML request body, or return the Problem response the spec defines for it."""
    media_type = (request.content_type or "").split(";")[0].strip().lower()
    if media_type not in ("application/xml", "text/xml"):
        return problem(415, "unsupported-content-type", "The request Content-Type must be application/xml or text/xml.")
    if not request.body or not request.body.strip():
        return problem(400, "invalid-request-body", "The request body is empty.")
    try:
        return minidom.parseString(request.body)
    except ExpatError as error:
        return problem(422, "operation-failed", f"The XML body is not well-formed: {error}.")


def invalid_field(field, shelf, marks_specification_id, encoding_type):
    """A WorksheetInvalidField from a native visual-specification field item flagged isInvalid."""
    tooltip = field.get("tooltip") or ""
    try:
        reason = "".join(ET.fromstring(tooltip).itertext()).strip() if tooltip.startswith("<") else tooltip.strip()
    except ET.ParseError:
        reason = tooltip.strip()
    item = {
        "fieldName": field["fn"], "shelf": shelf, "marksSpecificationId": marks_specification_id,
        "encodingType": encoding_type, "reason": reason or "Tableau marks the field as invalid.",
    }
    if field.get("fieldCaption"):
        item["fieldCaption"] = field["fieldCaption"]
    return item


def literal_text(value):
    """A group value as Tableau shows it: a string literal loses its quotes and doubled inner quotes."""
    if value is None:
        return ""
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return value[1:-1].replace('""', '"')
    return value


def unbracket(value):
    """[name]] part] -> name] part (the inverse of a bracketed, escaped field name)."""
    return value[1:-1].replace("]]", "]") if value.startswith("[") and value.endswith("]") else value


def parse_id(value):
    try:
        return UUID(value)
    except (TypeError, ValueError, AttributeError):
        return None


def valid_file_path(value):
    return (Path(value).is_absolute() and not value.endswith(("/", "\\"))
            and not any(part in {".", ".."} for part in re.split(r"[/\\]", value)))


def sniff_mime(head):
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.lstrip().startswith((b"<?xml", b"<svg")):
        return "image/svg+xml"
    raise ValueError("Tableau wrote an image of an unrecognized type.")


def image_size(data, mime):
    if mime == "image/png":
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if mime == "image/svg+xml":
        return -1, -1
    offset = 2
    while offset + 9 < len(data):  # JPEG: walk the segments to the start-of-frame marker.
        marker, length = data[offset + 1], int.from_bytes(data[offset + 2:offset + 4], "big")
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(data[offset + 7:offset + 9], "big"), int.from_bytes(data[offset + 5:offset + 7], "big")
        offset += 2 + length
    raise ValueError("Tableau wrote a JPEG image without a frame header.")


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def settled_operation(kind, state="SUCCEEDED", error=None):
    """An Operation the bridge settles itself without running a command."""
    stamp = now()
    operation = {"id": f"op_{uuid4()}", "kind": kind, "state": state, "createdAt": stamp, "updatedAt": stamp,
                 "completedAt": stamp, "warnings": []}
    return operation_response(200, {**operation, "error": error} if error else operation)


def failed_operation(kind, message):
    """For failures the spec reports as a FAILED operation."""
    return settled_operation(kind, "FAILED", {"code": "operation-failed", "message": message})


def operation_response(status, operation):
    status, headers, data = json_response(status, operation)
    return status, {**headers, "X-Tableau-Operation-Id": operation["id"]}, data


def json_object(body):
    """An optional JSON object request body ({} when empty), or None when the body is not one."""
    if not body or not body.strip():
        return {}
    try:
        value = json.loads(body)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def output_path_problem(value, extensions):
    """The 400 Problem for a filePath that is not an absolute file path with one of the extensions."""
    if not valid_file_path(value) or Path(value).is_dir():
        return problem(400, "invalid-request-body", "filePath must be an absolute path naming a file.")
    if Path(value).suffix.lower() not in extensions:
        return problem(400, "unsupported-file-type", f"filePath must end in {' or '.join(extensions)}.")
    return None


def internal_version(release):
    """Tableau's export-as-version value for a customer release string ("2024.1" -> "24.1"), or None."""
    match = re.fullmatch(r"(?:20(\d\d)|(10))\.(\d)", release)
    value = f"{match[1] or match[2]}.{match[3]}" if match else None
    return value if value in PRIOR_VERSIONS else None


def file_stamp(path):
    return (path.stat().st_size, path.stat().st_mtime_ns) if path.is_file() else None


def same_path(first, second):
    return bool(first) and os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(second))


def complete_response(response, path):
    """Add the members 0.2.34 requires that native 0.1.1 bodies omit: Problem.instance, Operation.updatedAt."""
    status, headers, body = response
    media_type = next((value for key, value in headers.items() if key.lower() == "content-type"), "")
    if not media_type.startswith(("application/json", "application/problem+json")):
        return response
    try:
        data = json.loads(body)
    except ValueError:
        return response
    if not isinstance(data, dict):
        return response
    if media_type.startswith("application/problem+json") and "instance" not in data:
        data["instance"] = path
    elif {"id", "kind", "state", "createdAt"} <= data.keys() and "updatedAt" not in data:
        data["updatedAt"] = data.get("completedAt", data["createdAt"])
        data.setdefault("warnings", [])
    else:
        return response
    return status, {**headers, "Content-Type": media_type}, json.dumps(data).encode()


def typed_table(table, model, options):
    metadata = {column["uniqueName"]: column for column in model["showDataTableColumnPresModels"]}
    schema = table["schema"]
    requested = set(options.get("columnsToIncludeByFieldName", []))
    indexes = [i for i, name in enumerate(schema) if name in requested] or list(range(len(schema)))
    columns = [
        {"name": metadata[schema[i]]["fieldCaption"], "dataType": metadata[schema[i]]["dataType"]}
        for i in indexes
    ]
    rows = [
        [typed_cell(row[i], column["dataType"]) for i, column in zip(indexes, columns, strict=True)]
        for row in table["tuples"]
    ]
    return {"columns": columns, "rows": rows}


def typed_cell(value, data_type):
    if value is None or value == "%null%":
        return None
    if data_type == "cstring":
        return value
    # Native showDataTable writes a missing number or date as the literal "null".
    if value in ("", "null") or (isinstance(value, str) and value.startswith("%") and value.endswith("%")):
        return None
    if data_type == "integer":
        return int(value)
    if data_type == "real":
        number = float(value)
        return number if math.isfinite(number) else None
    if data_type == "boolean":
        return {"true": True, "false": False, "1": True, "0": False}[str(value).lower()]
    if data_type in {"date", "datetime", "tuple", "spatial"}:
        return value
    return None


def resolve_sheet(inventory, target, category=None):
    matches = [name for name, identifier, kind in inventory if target == identifier and category in (None, kind)]
    if len(matches) != 1:
        return None
    name = matches[0]
    if sum(item_name == name for item_name, _, _ in inventory) != 1:
        raise ValueError("Tableau returned more than one sheet with that name.")
    return name


def json_response(status, data, media_type="application/json"):
    return status, {"Content-Type": media_type}, json.dumps(data).encode()


def problem(status, code, detail):
    return json_response(status, {"status": status, "code": code, "detail": detail}, "application/problem+json")


def route_missing():
    """The Problem a Desktop build returns for a route it does not serve (tableau-mcp isRouteMissing)."""
    return json_response(404, {"status": 404, "code": "not-found", "title": ROUTE_MISSING, "detail": ROUTE_MISSING},
                         "application/problem+json")


class BridgeHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.handle_route()

    def do_POST(self):
        self.handle_route()

    def handle_route(self):
        session = self.server.tableau_session
        if not hmac.compare_digest(
            self.headers.get("Authorization", "").encode(), f"Bearer {session.token}".encode()
        ):
            self.write_response(*complete_response(
                problem(401, "unauthenticated", "A valid bridge token is required."), urlsplit(self.path).path))
            return
        try:
            body = None
            if self.command == "POST":
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 <= length <= 64 * 1024 * 1024:
                    self.write_response(*problem(400, "invalid-request-body", "Invalid request length."))
                    return
                body = self.rfile.read(length)
            response = session.dispatch(
                self.command, self.path, body, self.headers.get("Content-Type", "application/json"),
                self.headers.get("User-Agent", "tableau-api-bridge/1.0"), self.headers.get("Host"),
            )
        except (OSError, HTTPException, ValueError, KeyError, RuntimeError) as error:
            response = complete_response(problem(502, "upstream-error", str(error)), urlsplit(self.path).path)
        self.write_response(*response)

    def write_response(self, status, headers, body):
        self.send_response(status)
        for name, value in headers.items():
            lower = name.lower()
            if lower in {"content-type", "location", "retry-after"} or lower.startswith("x-tableau-"):
                self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def process_image(pid):
    """Return the executable path of a process (used to verify the build the pane correction targets)."""
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        size = wintypes.DWORD(32768)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        return Path(buffer.value)
    finally:
        kernel.CloseHandle(handle)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pid", type=int, nargs="?", help="PID of the Tableau Desktop instance")
    parser.add_argument("discovery_dir", type=Path, nargs="?", help="Existing private directory for the MCP discovery entry")
    parser.add_argument("--stdio", action="store_true", help="Handle one JSON request from standard input")
    parser.add_argument("--list-sessions", action="store_true", help="List responding local Desktop sessions")
    parser.add_argument("--svg-pane-fix", action="store_true",
                        help="Inject the SVG pane correction (Frida) into the Desktop process")
    args = parser.parse_args()
    if args.list_sessions and args.pid is None and not args.stdio:
        print(json.dumps({"sessions": list_sessions()}))
        return
    if args.pid is None or args.list_sessions or args.stdio == (args.discovery_dir is not None):
        parser.error("Supply either a discovery directory or --stdio.")
    if args.svg_pane_fix and args.stdio:
        parser.error("--svg-pane-fix needs the server mode.")
    session = TableauSession(args.pid)
    if args.stdio:
        request = json.load(sys.stdin)
        body = request.get("body")
        media_type = "application/xml" if isinstance(body, str) else "application/json"
        payload = body.encode() if isinstance(body, str) else json.dumps(body).encode() if body is not None else None
        status, headers, response = session.dispatch(request["method"], request["path"], payload, media_type)
        try:
            content = json.loads(response)
        except (ValueError, UnicodeError):
            content = response.decode("utf-8", errors="replace")
        print(json.dumps({
            "status": status, "body": content,
            "headers": {
                name: value for name, value in headers.items()
                if name.lower() in {"content-type", "location", "retry-after"} or name.lower().startswith("x-tableau-")
            },
        }))
        return
    if args.svg_pane_fix:
        from tableau_svg_pane_fix import attach_svg_pane_fix
        session.pane_fix = attach_svg_pane_fix(process_image(args.pid), args.pid, session.frida_session())
    discovery_path = args.discovery_dir / f"{args.pid}.json"
    with ThreadingHTTPServer(("127.0.0.1", 0), BridgeHandler) as server:
        server.tableau_session = session
        discovery = {
            **session.discovery,
            "baseUrl": f"http://127.0.0.1:{server.server_port}",
            "token": session.token,
            "apiVersion": session.api_version,
        }
        with discovery_path.open("x", encoding="utf-8") as stream:
            json.dump(discovery, stream)
        try:
            print(f"Tableau API bridge {session.api_version} ready for PID {args.pid}", flush=True)
            server.serve_forever()
        finally:
            discovery_path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
