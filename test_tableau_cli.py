"""Checks of the tableau CLI: catalogue validation, denylist, sheet preflight, notes, help, search, grouped commands, reads."""

import contextlib
from fnmatch import fnmatchcase
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
from unittest import TestCase, mock
from unittest.mock import Mock, patch
from uuid import UUID

import tableau_catalogue
import tableau_cli
import tableau_native_ops
import tableau_reads
from tableau_cli import (
    NOTES_DIR, CliError, command_checks, denied, fill, load_json_argument, load_notes, main, render_help, rules,
    search, sheet_problem, ui_commands, unregistered_commands,
)
from tableau_native_ops import NATIVE_OPERATIONS


class CommandChecksTest(TestCase):
    def test_unknown_missing_and_mistyped_parameters_are_refused_with_the_catalogue(self):
        kind, text = command_checks("tabdoc", "duplicate-sheet", {"display-name": "x"})
        self.assertEqual((kind, "needs sheet-pm" in text), ("catalogue", True))
        self.assertIn("has no parameter nope", command_checks("tabdoc", "duplicate-sheet", {"nope": 1})[1])
        self.assertIn("bool", command_checks("tabdoc", "duplicate-sheet", {"sheet-pm": {}, "activate-new": "yes"})[1])
        self.assertIn("exactly one of", command_checks("tabdoc", "show-title", {"show-title": True})[1])

    def test_enum_values_are_checked(self):
        kind, text = command_checks("tabdoc", "get-drop-field-aggregations", {"fn": "[a].[b]", "shelf-type": "up"})
        self.assertEqual(kind, "catalogue")
        self.assertIn("rows-shelf", text)

    def test_valid_and_registry_commands_pass(self):
        self.assertIsNone(command_checks("tabdoc", "show-title", {"worksheet": "S", "show-title": True}))
        self.assertIsNone(command_checks("tabdoc", "set-primitive", {"worksheet": "S", "pane-spec": 0}))

    def test_unknown_command_suggests_close_names(self):
        kind, text = command_checks("tabdoc", "duplicate-shee", {})
        self.assertEqual(kind, "unknown command")
        self.assertIn("duplicate-sheet", text)

    def test_registry_commands_are_read_without_importing_frida(self):
        self.assertTrue({"drop-on-shelf", "drop-nowhere", "set-primitive"} <= unregistered_commands())


class AnnotationAreaTest(TestCase):
    def test_selects_the_area_page_and_checks_the_native_readback(self):
        op = NATIVE_OPERATIONS["annotation-area"]
        body = {"id": 4, "x": 20, "y": 30, "w": 140, "h": 35}
        session = Mock()
        session.command_result.return_value = {"annotationList": [
            {"annotationId": 4, "annotateEnum": "area", "pageNumber": 2},
        ]}
        steps = list(op.commands(session, "Sales", body))
        self.assertEqual(steps, [
            ("update-area-annotation", {"visual-id-pres-model": {"worksheet": "Sales"}, "uid": 4,
                                        "page-number": 2, "region-rect": {"x": 20, "y": 30, "w": 140, "h": 35}}),
            ("get-annotations", {"worksheet": "Sales"}),
        ])
        area = {"x": 20, "y": 30, "w": 140, "h": 34}
        output = {"annotationList": [{"annotationId": 4, "areaRect": area}]}
        self.assertEqual(op.result(session, "Sales", body, [{}, output])["area"], area)
        area["h"] = 10
        with self.assertRaisesRegex(ValueError, "read back"):
            op.result(session, "Sales", body, [{}, output])
        self.assertIsNotNone(op.problem({**body, "w": 0}))


class WorksheetLegendTest(TestCase):
    FIELD = "[federated.1].[none:Region:nk]"

    def test_readback_waits_for_render_only_when_the_window_needs_to_update(self):
        op = NATIVE_OPERATIONS["worksheet-legend"]
        body = {"kind": "color", "field": self.FIELD, "show": False}
        session = Mock()
        session.window_card_list.return_value = []
        self.assertEqual(op.result(session, "Sales", body, [{}]), {"worksheet": "Sales", "visible": False})
        session.settle_render.assert_not_called()

        session.reset_mock()
        session.window_card_list.side_effect = [[("color", self.FIELD)], []]
        self.assertEqual(op.result(session, "Sales", body, [{}]), {"worksheet": "Sales", "visible": False})
        self.assertEqual(session.mock_calls, [
            mock.call.window_card_list("Sales"), mock.call.settle_render(), mock.call.window_card_list("Sales")])

        session.window_card_list.side_effect = None
        session.window_card_list.return_value = [("color", self.FIELD)]
        with self.assertRaisesRegex(ValueError, "did not set visibility"):
            op.result(session, "Sales", body, [{}])


class DenylistTest(TestCase):
    def test_save_close_open_quit_export_and_whole_document_commands_are_refused(self):
        for namespace, command in (
                ("tabdoc", "save"), ("tabdoc", "save-as"), ("tabui", "save-workbook"), ("tabui", "close-workbook"),
                ("tabui", "open-bookmark"), ("tabui", "new-workbook"), ("tabdoc", "export-worksheet-image"),
                ("tabui", "export-pdfui"), ("tabdoc", "web-export-png"), ("tabdoc", "set-workbook-xml"),
                ("tabdoc", "import-package"), ("tabui", "import-package-ui"), ("tabdoc", "revert"),
                ("tabui", "quit-tableau"), ("tabui", "execute-ui-web-view-action"), ("tabdoc", "edit-web-object-url")):
            self.assertTrue(denied(namespace, command), f"{namespace}:{command}")
            self.assertEqual(command_checks(namespace, command, {})[0], "denylist")

    def test_authoring_commands_are_not_refused(self):
        for command in ("show-title", "duplicate-sheet", "set-primitive", "get-shelves", "save-color-palette"):
            self.assertIsNone(denied("tabdoc", command), command)

    def test_dashboard_web_page_objects_are_refused_and_native_objects_pass(self):
        for command, key, web, native, options in (
                ("add-dashboard-object", "dashboard-object-identifer", "object.web", "object.image", {}),
                ("add-object-to-dashboard", "zone-type", "web", "text", {"is-horizontal": False})):
            with self.subTest(command=command):
                body = {"dashboard": "D", "add-as-floating": False, **options}
                self.assertEqual(command_checks("tabdoc", command, {**body, key: web})[0], "denylist")
                self.assertIsNone(command_checks("tabdoc", command, {**body, key: native}))

    def test_every_entry_explains_itself(self):
        for entry in rules()["denylist"]:
            self.assertTrue(entry["reason"].strip(), entry)
            self.assertIn(entry["namespace"], ("tabdoc", "tabui", "*"))


class SheetPreflightTest(TestCase):
    NAMES = {"Sheet 1", "Dash"}
    KEYS = set(rules()["sheetNameKeys"])

    def test_existing_names_pass_in_every_shape(self):
        self.assertIsNone(sheet_problem({"worksheet": "Sheet 1"}, self.NAMES, self.KEYS))
        self.assertIsNone(sheet_problem({"sheet-pm": {"sheetName": "Dash"}}, self.NAMES, self.KEYS))
        self.assertIsNone(sheet_problem({"visual-id": {"worksheet": "Sheet 1", "dashboard": ""}}, self.NAMES, self.KEYS))
        self.assertIsNone(sheet_problem({"sheets": ["Sheet 1", "Dash"]}, self.NAMES, self.KEYS))

    def test_unknown_names_are_found_with_their_path(self):
        self.assertIn("worksheet names the sheet 'Nope'", sheet_problem({"worksheet": "Nope"}, self.NAMES, self.KEYS))
        self.assertIn("sheet-pm.sheetName", sheet_problem({"sheet-pm": {"sheetName": "Nope"}}, self.NAMES, self.KEYS))
        self.assertIn("sheets[1]", sheet_problem({"sheets": ["Sheet 1", "Nope"]}, self.NAMES, self.KEYS))

    def test_other_strings_are_not_sheet_names(self):
        self.assertIsNone(sheet_problem({"display-name": "Anything", "rich-text-content": "x"}, self.NAMES, self.KEYS))


class NotesAndHelpTest(TestCase):
    def test_notes_are_loaded_verbatim_and_use_the_agreed_headings(self):
        for path in NOTES_DIR.glob("*__*.md"):
            text = path.read_text(encoding="utf-8")
            for heading in ("## Use", "## Arguments that worked", "## Preconditions", "## Traps", "## Example"):
                self.assertIn(heading, text, path.name)
        notes = load_notes("tabdoc", "set-primitive")
        self.assertEqual(notes, (NOTES_DIR / "tabdoc__set-primitive.md").read_text(encoding="utf-8"))
        self.assertIsNone(load_notes("tabdoc", "no-such-command"))

    def test_seed_notes_exist(self):
        for command in ("tabdoc:drop-on-shelf", "tabdoc:drop-nowhere", "tabdoc:set-primitive",
                        "tabdoc:get-drop-field-aggregations", "tabdoc:get-shelves", "tabdoc:set-active-layer",
                        "tabdoc:set-worksheet-title-rich-text", "tabdoc:reset-title", "tabdoc:show-title",
                        "tabui:view-title-card", "tabdoc:duplicate-sheet", "tabdoc:reorder-sheets",
                        "tabdoc:change-aggregation", "tabdoc:new-worksheet", "tabdoc:new-dashboard",
                        "tabdoc:new-storyboard", "tabdoc:rename-sheet", "tabdoc:delete-sheet", "tabdoc:goto-sheet",
                        "tabdoc:undo", "tabdoc:redo", "tabdoc:show-me", "tabdoc:sort", "tabdoc:save",
                        "tabdoc:save-as", "tabui:close-workbook", "tabui:data-catalog-connect-to-file"):
            namespace, name = command.split(":")
            self.assertIsNotNone(load_notes(namespace, name), command)

    def test_help_lists_parameters_structure_keys_enums_and_notes(self):
        text = render_help("tabdoc", "duplicate-sheet")
        self.assertIn("sheet-pm [activate-new] [display-name]", text)
        self.assertIn("sheetName: string", text)
        self.assertIn("activate-new: bool", text)
        self.assertIn("--- notes", text)
        self.assertIn("(a | b)", text)
        shelf = render_help("tabdoc", "get-drop-field-aggregations")
        self.assertIn("enum {none-shelf|columns-shelf|rows-shelf", shelf)
        self.assertIn("one of", render_help("tabdoc", "show-title"))

    def test_help_of_a_command_without_catalogue_entry_is_its_notes(self):
        text = render_help("tabdoc", "drop-on-shelf")
        self.assertIn("no catalogue entry", text)
        self.assertIn("is-right-drag", text)
        self.assertIsNone(render_help("tabdoc", "no-such-command"))


class SearchAndGroupedCommandsTest(TestCase):
    def test_create_worksheet_result_serializes_the_named_sheet_id(self):
        sheet_id = UUID("cfdedc1f-a999-49d6-9c38-1d469e58c6c2")
        session = SimpleNamespace(sheet_inventory=lambda: [("Sales", sheet_id, "worksheets")])
        result = NATIVE_OPERATIONS["create-worksheet"].result(session, None, {"name": "Sales"}, [])
        self.assertEqual(json.loads(json.dumps(result)), {"sheet": "Sales", "id": str(sheet_id)})

    def test_search_matches_names_and_parameters_and_marks_notes(self):
        total, lines = search(["duplicate", "sheet"])
        self.assertTrue(any(line.startswith("tabdoc:duplicate-sheet  sheet-pm") and line.endswith("[notes]")
                            for line in lines))
        _, by_parameter = search(["sheet-pm"], limit=500)
        self.assertTrue(any(line.startswith("tabdoc:duplicate-sheet") for line in by_parameter))

    def test_search_finds_menu_actions_and_registry_commands_of_the_marks_card(self):
        self.assertTrue({"view-rows-shelf", "reset-cards"} <= ui_commands())
        self.assertTrue({"change-markers", "change-alpha-level", "change-border", "change-halo", "cell-size",
                         "clear-layout"} <= unregistered_commands())
        _, lines = search(["view-rows-shelf"])
        self.assertTrue(lines[0].startswith("tabui:view-rows-shelf"))
        self.assertIn("no catalogue entry", lines[0])

    def test_search_finds_registry_commands(self):
        _, lines = search(["set-primitive"])
        self.assertEqual(lines[0].split("  ")[0], "tabdoc:set-primitive")
        self.assertIn("no catalogue entry", lines[0])

    def test_search_limit_reports_the_rest(self):
        total, lines = search(["sheet"], limit=3)
        self.assertEqual(len(lines), 3)
        self.assertGreater(total, 3)

    def test_every_grouped_command_names_an_operation_and_has_a_valid_example(self):
        operations = tableau_cli.all_operations()
        named = set()
        with tempfile.TemporaryDirectory() as directory, mock.patch.dict(
                os.environ, {"TABLEAU_DATA_DIR": directory}):
            (Path(directory) / "sales.csv").write_text("Region,Sales\nWest,1\n", encoding="utf-8")
            for group, verbs in rules()["commands"].items():
                for verb, item in verbs.items():
                    self.assertIn(item["op"], operations, f"{group} {verb}")
                    self.assertTrue(item["summary"])
                    named.add(item["op"])
                    op = operations[item["op"]]
                    if item["op"] not in tableau_native_ops.FILE_OPERATIONS:
                        body = json.loads(json.dumps(item["example"]["body"]).replace("<ds>", "ds"))
                        self.assertIsNone(op.problem(body), f"{group} {verb}")
        self.assertEqual(named, set(operations), "an operation has no group and verb in rules commands")
        sectioned = {group for _, groups in rules()["commandSections"] for group in groups}
        self.assertEqual(sectioned, set(rules()["commands"]))

    def test_an_operation_missing_from_the_table_still_appears_under_other(self):
        with mock.patch.object(tableau_catalogue, "operation_kinds_cached",
                               return_value={**tableau_catalogue.operation_kinds_cached(), "new-op": "tabdoc:new"}):
            self.assertIn("new-op", tableau_cli.command_table()["other"])
            self.assertEqual(tableau_cli.op_names()["new-op"], "other new-op")
            self.assertIn("other new-op", tableau_cli.top_help())

    def test_uses_names_real_commands_and_operations(self):
        for pattern, keys in rules()["uses"].items():
            if pattern == "comment":
                continue
            self.assertTrue(set(keys) <= set(tableau_cli.all_operations()), pattern)
            namespace, command = tableau_cli.split_command(pattern)
            if "*" not in command:
                self.assertTrue(tableau_cli.known_command(namespace, command)
                                or (namespace, command) in tableau_cli.notes_commands(), pattern)

    def test_prefer_hints_name_the_grouped_command(self):
        self.assertIn("tableau-cli field add", tableau_cli.prefer_hint("tabdoc", "drop-on-shelf"))
        self.assertIn("tableau-cli field move", tableau_cli.prefer_hint("tabdoc", "drop-on-shelf"))
        self.assertIn("tableau-cli field add", tableau_cli.prefer_hint("tabdoc", "get-drop-field-aggregations"))
        self.assertIn("tableau-cli pill table-calc", tableau_cli.prefer_hint("tabdoc", "table-calc-close"))
        self.assertIn("tableau-cli sheet cards", tableau_cli.prefer_hint("tabui", "view-rows-shelf"))
        self.assertIn("tableau-cli sheet style", tableau_cli.prefer_hint("tabdoc", "set-sheet-style-color"))
        self.assertIsNone(tableau_cli.prefer_hint("tabdoc", "show-title"))

    def test_help_starts_with_the_hint_once(self):
        text = render_help("tabdoc", "drop-on-shelf")
        self.assertTrue(text.startswith("Prefer: tableau-cli field add"))
        self.assertEqual(text.count("Prefer:"), 1)
        self.assertFalse(render_help("tabdoc", "show-title").startswith("Prefer:"))

    def test_every_note_of_a_wrapped_command_starts_with_the_prefer_line(self):
        for namespace, command in sorted(tableau_cli.notes_commands()):
            notes = load_notes(namespace, command)
            if tableau_cli.prefer_hint(namespace, command):
                self.assertTrue(notes.splitlines()[0].startswith("Prefer: tableau-cli "), f"{namespace}:{command}")
            self.assertNotIn("recipe", notes, f"{namespace}:{command}")

    def test_run_prints_the_hint_on_stderr_and_still_runs(self):
        err = io.StringIO()
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder, contextlib.redirect_stderr(err):
            code = main(["--session", folder, "run", "tabdoc:drop-on-shelf", "{}"])
        self.assertEqual(code, 2)  # no running session in the folder: the call went past the hint to the bridge
        self.assertIn("Prefer: tableau-cli field add", err.getvalue())

    def test_search_lists_grouped_commands_before_raw_commands(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["search", "drop", "shelf"])
        text = out.getvalue()
        self.assertLess(text.index("Commands (use these first"), text.index("Raw commands"))
        self.assertIn("field add", text.split("Raw commands")[0])
        self.assertIn("tabdoc:drop-on-shelf", text.split("Raw commands")[1])

    def test_top_help_lists_the_groups_by_task_then_run_search_help(self):
        text = tableau_cli.top_help()
        self.assertLess(text.index("field add"), text.index("SINGLE NATIVE COMMANDS"))
        self.assertLess(text.index("SINGLE NATIVE COMMANDS"), text.index("search <words>"))
        for heading in ("Fields and shelves", "Filters and sorts", "File"):
            self.assertIn(heading, text)
        self.assertNotIn("recipe", text)

    def test_every_read_is_a_complete_table_entry(self):
        for key, spec in rules()["reads"].items():
            if key == "comment":
                continue
            self.assertIn("help", spec)
            self.assertEqual(sum(name in spec for name in ("list", "get", "post", "command", "local")), 1, key)
            self.assertIn(spec.get("format", "json"),
                          {**tableau_cli.FORMATS, **tableau_cli.SHEET_FORMATS, **tableau_reads.FORMATS}, key)
            if "local" in spec:
                self.assertIn(spec["local"], tableau_reads.LOCAL, key)
            if "post" in spec:
                self.assertIn("body", spec, key)
            for command in spec["command"] if isinstance(spec.get("command"), list) else [spec.get("command")]:
                if command:
                    namespace, name = tableau_cli.split_command(command)
                    self.assertTrue(tableau_cli.known_command(namespace, name), key)
            for need in spec.get("needs", []):
                self.assertIn(need, {"out", "datasource", "table", "id", "formula", "search", "field", "file", "point"}, key)

    def test_the_37_read_only_mcp_tools_all_have_a_read(self):
        wanted = {"app", "capabilities", "operations", "operation", "state", "instances", "workbook", "workbook-info",
                  "sheets", "sheet", "xml", "workbook-extensions", "diagnostics", "sheet-diagnostics", "show-me",
                  "summary", "tables", "table-data", "datasource-tables", "datasource-table-data", "screenshot",
                  "image", "datasources", "datasource-info", "datasource", "calc-check", "saved-datasources",
                  "fields", "field", "field-uses", "zones", "story-points"}
        self.assertLessEqual(wanted, set(rules()["reads"]))

    def test_state_and_is_commands_are_read_only_in_the_shared_session(self):
        self.assertTrue(any(fnmatchcase("is-work-happening", pattern) for pattern in rules()["shared"]["readOnly"]))

    def test_read_query_drops_empty_values_and_repeats_fields(self):
        args = SimpleNamespace(field=["Region", "Sales"], max_rows=2, ignore_aliases=False, ignore_selection=True,
                               all_columns=False, formula=None, table="A B", id=None, out=None, sheet="S")
        spec = rules()["reads"]["summary"]
        self.assertEqual(tableau_cli.read_query(spec, tableau_cli.read_values(args), args),
                         "maxRows=2&ignoreSelection=true&columnsToIncludeByFieldName=Region"
                         "&columnsToIncludeByFieldName=Sales")
        self.assertEqual(tableau_cli.read_values(args)["table"], "A%20B")
        self.assertEqual(tableau_cli.read_values(args)["selection"], "explicit")

    def test_run_read_posts_a_post_entry_and_merges_command_lists(self):
        args = SimpleNamespace(what="calc-check", sheet=None, out=None, datasource="D", table=None, id=None, field=None,
                               formula="SUM([x])", max_rows=None, ignore_aliases=False, ignore_selection=False,
                               all_columns=False, search=None, timeout=5)
        bridge = Mock()
        bridge.datasource_name.return_value = "federated.1"
        bridge.call.return_value = (200, {"isValid": True, "errors": []})
        text = tableau_cli.run_read(bridge, rules()["reads"]["calc-check"], args)
        bridge.call.assert_called_once_with("POST", "/v0/workbook/datasources/federated.1:validateCalculatedField",
                                            {"formula": "SUM([x])"}, timeout=5)
        self.assertEqual(json.loads(text), {"isValid": True, "errors": []})
        with self.assertRaises(CliError):
            tableau_cli.run_read(bridge, rules()["reads"]["calc-check"], SimpleNamespace(**{**vars(args), "formula": None}))
        bridge.run_command.side_effect = [{"bool": False}, {"runningThreadInfoPresModel": {}}]
        state = SimpleNamespace(**{**vars(args), "what": "state"})
        self.assertEqual(json.loads(tableau_cli.run_read(bridge, rules()["reads"]["state"], state)),
                         {"tabui:is-work-happening": {"bool": False},
                          "tabui:get-running-thread-info": {"runningThreadInfoPresModel": {}}})


SCHEMA = {"schemaViewer": {"schemaViewerDataSources": {
    "ds.1": {"datasource": "ds.1", "datasourceCaption": "Orders", "topLevelFields": {
        "dimensionsFieldList": [{"type": "column", "fn": "[ds.1].[Region]", "fieldCaption": "Region", "name": "Region",
                                 "fieldRole": "dimension", "fieldType": "nominal", "dataType": "cstring"}],
        "measuresFieldList": [], "fieldContainerList": [{"type": "folder", "fields": [
            {"type": "column", "fn": "[ds.1].[Total]", "fieldCaption": "Sales Total", "name": "Total",
             "fieldRole": "measure", "fieldType": "quantitative", "dataType": "real", "formula": "[a]\n+1",
             "shouldDisplay": False}]}]}, "setsFieldList": [], "parametersFieldList": []},
    "ds.2": {"datasource": "ds.2", "datasourceCaption": "Likert", "topLevelFields": {
        "dimensionsFieldList": [{"type": "column", "fn": "[ds.2].[Region]", "fieldCaption": "Region", "name": "Region",
                                 "fieldRole": "dimension", "fieldType": "nominal", "dataType": "cstring"}]},
        "setsFieldList": [], "parametersFieldList": []}}}}


def read_args(**kwargs):
    return SimpleNamespace(**{"datasource": None, "search": None, **kwargs})


class ReadFormatTest(TestCase):
    def test_saved_trace_check_needs_no_tableau_session(self):
        with tempfile.TemporaryDirectory() as folder:
            workbook = Path(folder) / "Workbook.twb"
            workbook.write_text("<workbook />", encoding="utf-8")
            out = io.StringIO()
            with patch("tableau_cli.target") as target, contextlib.redirect_stdout(out):
                self.assertEqual(main(["read", "traces", "--file", str(workbook)]), 0)
            target.assert_not_called()
            self.assertEqual(out.getvalue().strip(), "clean")

    def test_fields_lists_nested_fields_with_calc_and_hidden_notes(self):
        lines = tableau_reads.fields_text(SCHEMA, read_args(), {}).split("\n")
        self.assertEqual(len(lines), 3)
        self.assertIn("calc: [a] +1", lines[1])
        self.assertTrue(lines[1].endswith("hidden; calc: [a] +1"))
        self.assertEqual(len(tableau_reads.fields_text(SCHEMA, read_args(datasource="Orders"), {}).split("\n")), 2)
        self.assertIn("Total", tableau_reads.fields_text(SCHEMA, read_args(search="sales"), {}))
        with self.assertRaises(CliError):
            tableau_reads.fields_text(SCHEMA, read_args(datasource="nope"), {})

    def test_field_resolves_one_match_and_reports_ambiguity_or_absence(self):
        spec = {"exact": True}
        self.assertEqual(tableau_reads.fields_text(SCHEMA, read_args(search="Total"), spec).count("\n"), 0)
        self.assertEqual(tableau_reads.fields_text(SCHEMA, read_args(search="[ds.2].[Region]"), spec).count("\n"), 0)
        self.assertTrue(tableau_reads.fields_text(SCHEMA, read_args(search="Region"), spec).startswith("ambiguous: 2"))
        self.assertEqual(tableau_reads.fields_text(SCHEMA, read_args(search="Region", datasource="Likert"),
                                                   spec).count("\n"), 0)
        for text in ("nope", None):
            with self.assertRaises(CliError):
                tableau_reads.fields_text(SCHEMA, read_args(search=text), spec)

    def test_uses_finds_rows_columns_marks_and_filters_of_each_worksheet(self):
        document = (b"<workbook><worksheets><worksheet name='A'><table><view><filter column='[d].[none:Region:nk]'/>"
                    b"</view><panes><pane id='1'><encodings><color column='[d].[none:Region:nk]'/></encodings></pane>"
                    b"</panes><rows>([d].[none:Region:nk] / [d].[sum:Total:qk])</rows><cols>[d].[sum:Total:qk]</cols>"
                    b"</table></worksheet><worksheet name='B'/></worksheets></workbook>")
        lines = tableau_reads.uses_text(document, read_args(search="region"), {}).split("\n")
        self.assertEqual([line.split("\t")[:2] for line in lines],
                         [["A", "rows"], ["A", "marks color (pane 1)"], ["A", "filters"]])
        self.assertEqual(tableau_reads.uses_text(document, read_args(search="total"), {}).count("\n"), 1)
        with self.assertRaises(CliError):
            tableau_reads.uses_text(document, read_args(), {})

    def test_zones_indents_children_under_their_parent(self):
        answer = {"dashboardZoneHierarchy": {"zoneCommonListItems": [
            {"zoneId": 4, "parentZoneId": 0, "zoneType": "layout-basic", "name": "Tiled", "x": 0, "y": 0, "w": 9, "h": 8},
            {"zoneId": 3, "parentZoneId": 4, "zoneType": "viz", "name": "Sheet", "x": 1, "y": 1, "w": 7, "h": 6}]}}
        lines = tableau_reads.zones_text(answer, None, {}).split("\n")
        self.assertTrue(lines[0].startswith("4\tlayout-basic"))
        self.assertTrue(lines[1].startswith("  3\tviz\tSheet\tx=1 y=1 w=7 h=6"))

    def test_story_points_mark_the_shown_point(self):
        answer = {"storyboardPm": {"storyPairs": [{"flipboardNav": {"currentStorypointIndex": 1, "storypointNavItems": [
            {"storyPointId": 7, "storyPointCaption": "a", "storyPointIsEmpty": True},
            {"storyPointId": 9, "storyPointCaption": "b", "storyPointIsEmpty": False}]}}]}}
        self.assertEqual(tableau_reads.story_points_text(answer, None, {}), " \t7\ta\tempty\n*\t9\tb\tfilled")

    def test_xpath_prints_matching_elements_and_nothing_for_none(self):
        document = b"<workbook><actions><action name='x'/></actions></workbook>"
        self.assertIn("<action", tableau_reads.xpath_text(document, None, {"xpath": "./actions/action"}))
        self.assertEqual(tableau_reads.xpath_text(document, None, {"xpath": ".//filter"}), "")

    def test_table_text_is_tab_separated_and_other_answers_stay_json(self):
        self.assertEqual(tableau_reads.table_text({"columns": [{"name": "A"}, {"name": "B"}], "rows": [["x", 1]]}, None, {}),
                         "A\tB\nx\t1")
        self.assertEqual(tableau_reads.table_text({"tables": []}, None, {}), '{"tables": []}')

    def test_show_me_lists_each_type(self):
        answer = {"options": [{"showMeType": "text", "isApplicable": True, "vizHasRequiredFields": True,
                               "dataSourceHasRequiredFields": False}]}
        self.assertEqual(tableau_reads.show_me_text(answer, None, {}), "text\tTrue\tTrue\tFalse")

    def test_saved_datasources_prefer_user_files_then_the_newest_sample_in_the_locale(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder)
            for relative in ("Mine.tds", "2025.1/en_US-US/Old.tds", "2026.3/en_US-US/World.tds",
                             "2026.3/zh_CN-China/Chinese.tdsx", "2026.3/zh_CN-China/skip.txt"):
                path = root / "Datasources" / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("x")
            bridge = Mock()
            bridge.call.return_value = (200, {"repositoryLocation": str(root), "locale": "zh-CN"})
            lines = tableau_reads.saved_datasources(bridge, SimpleNamespace(search=None)).split("\n")
            self.assertEqual([line.split("\t")[:3] for line in lines],
                             [["Mine", "tds", "user"], ["Chinese", "tdsx", "sample"]])
            only = tableau_reads.saved_datasources(bridge, SimpleNamespace(search="min"))
            self.assertEqual(only.count("\n"), 0)

    def test_instances_print_the_discovery_entries_without_the_token(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            root = Path(folder)
            (root / "discovery").mkdir()
            (root / "ready.json").write_text(json.dumps({"discovery": str(root / "discovery"), "workbook": "w.twbx"}))
            (root / "discovery" / "5.json").write_text(json.dumps(
                {"pid": 5, "baseUrl": "http://127.0.0.1:1", "instanceId": "td_x", "token": "secret"}))
            text = tableau_reads.instances(SimpleNamespace(session=root), None)
            self.assertEqual(text, "5\thttp://127.0.0.1:1\ttd_x\tw.twbx")
            self.assertNotIn("secret", text)

    def test_window_read_cuts_the_sheets_window_from_the_workbook(self):
        document = (b"<workbook><windows><window class='worksheet' name='A'><cards/></window>"
                    b"<window class='worksheet' name='B'><viewpoint/></window></windows></workbook>")
        self.assertIn("viewpoint", tableau_cli.window_text(document, "B"))
        self.assertNotIn("cards", tableau_cli.window_text(document, "B"))
        with self.assertRaises(tableau_cli.CliError):
            tableau_cli.window_text(document, "C")

    def test_fill_substitutes_placeholders_in_nested_templates(self):
        self.assertEqual(fill({"a": ["{sheet}", {"b": "x"}], "c": 1}, {"sheet": "S"}), {"a": ["S", {"b": "x"}], "c": 1})


class MainTest(TestCase):
    def run_main(self, *argv, session):
        return main(["--session", str(session), *argv])

    def test_refused_calls_exit_3_and_are_logged_without_a_bridge(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            session = Path(folder)
            self.assertEqual(self.run_main("run", "tabdoc:save", "{}", session=session), 3)
            self.assertEqual(self.run_main("run", "tabdoc:duplicate-sheet", '{"sheet-pm":1}', session=session), 3)
            self.assertEqual(self.run_main("run", "tabdoc:nope", "{}", session=session), 3)
            records = [json.loads(line) for line in (session / "cli-calls.jsonl").read_text().splitlines()]
            self.assertEqual([record["outcome"] for record in records], ["refused"] * 3)
            self.assertEqual(records[0]["command"], "tabdoc:save")

    def test_run_show_passes_the_sheet_and_refuses_an_unknown_one(self):
        from unittest import mock
        calls = []

        class FakeBridge:
            def __init__(self, session, shared=False):
                pass

            def sheets(self):
                return [("dashboard", "Dashboard 1", "{id}", True)]

            def ensure_document_mode(self, sheet=None):
                return False

            def run_command(self, namespace, command, parameters, show=None, timeout=30):
                calls.append((namespace, command, show))
                return {}

        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder, \
                mock.patch("tableau_cli.Bridge", FakeBridge):
            args = ["run", "tabdoc:hide-zone", '{"dashboard":"Dashboard 1","zone-id":3}']
            self.assertEqual(self.run_main(*args, "--show", "Dashboard 1", session=Path(folder)), 0)
            self.assertEqual(calls, [("tabdoc", "hide-zone", "Dashboard 1")])
            self.assertEqual(self.run_main(*args, "--show", "Nope", session=Path(folder)), 3)

    def test_a_missing_session_is_a_usage_error(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder, patch.dict(
                os.environ, {"TABLEAU_SHARED_DIR": folder, "TABLEAU_SESSION": ""}):
            self.assertEqual(main(["run", "tabdoc:save", "{}"]), 2)

    def test_json_argument_comes_from_text_or_file(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            path = Path(folder) / "args.json"
            path.write_text('{"a": 1}', encoding="utf-8")
            self.assertEqual(load_json_argument(f"@{path}"), {"a": 1})
        with self.assertRaises(CliError):
            load_json_argument("[1]")
        with self.assertRaises(CliError):
            load_json_argument("{bad")

    def test_grouped_command_body_problem_is_refused_before_contacting_tableau(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
            self.assertEqual(self.run_main("mark", "type", '{"markType":"bar"}', "--sheet", "S",
                                           session=Path(folder)), 3)

    def test_group_help_and_help_need_no_session(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["field", "add", "--help"]), 0)
            for argv in (["--help"], ["field", "--help"]):
                with self.assertRaises(SystemExit) as stopped:
                    main(argv)
                self.assertEqual(stopped.exception.code, 0)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["field", "add"]), 2)
            with self.assertRaises(SystemExit):
                main(["recipe", "list"])
        self.assertEqual(main(["help", "tabdoc:set-primitive"]), 0)
        self.assertEqual(main(["help", "tabdoc:nope"]), 2)


class RawCommandRouteTest(TestCase):
    """The bridge route behind `run`: registry-id commands by id, others through invokeCommand."""

    def route(self, body, answer=None):
        import threading
        from contextlib import contextmanager
        from tableau_api_bridge import Request, TableauSession
        session = object.__new__(TableauSession)
        session.exclusive, session.ui_busy = threading.Lock(), threading.Lock()
        ran = []

        class Ui:
            @contextmanager
            def operation(self, guard):
                yield {}

        class Runner:
            def command_id(self, name):
                return "id-" + name

        session.desktop_ui = Ui
        session.data_pane_runner = Runner
        session.active_sheet = lambda: "Other"
        session.command_result = lambda command, parameters: ran.append(("result", command, parameters)) or {}
        session.run_menu_command = lambda command_id, parameters: ran.append((command_id, parameters)) or {"by": "id"}
        session.settle_render = lambda: ran.append(("settle",))

        def invoke(command, parameters, namespace, timeout):
            ran.append((namespace, command, parameters, timeout))
            return 200, {}, json.dumps(answer or {"state": "SUCCEEDED", "result": {"ok": True}}).encode()

        session.invoke = invoke
        status, _, data = session.run_raw_command(Request("POST", "/", json.dumps(body).encode(), "application/json", "t", None))
        return status, json.loads(data), ran

    def test_registered_command_goes_through_invoke_command(self):
        status, operation, ran = self.route({"command": "show-title", "parameters": {"worksheet": "S", "show-title": True}})
        self.assertEqual((status, operation["state"], operation["result"]), (200, "SUCCEEDED", {"ok": True}))
        self.assertEqual(ran, [("tabdoc", "show-title", {"worksheet": "S", "show-title": True}, 15)])

    def test_unregistered_command_goes_by_registry_id(self):
        _, operation, ran = self.route({"command": "set-primitive", "parameters": {"worksheet": "S"}})
        self.assertEqual((operation["result"], ran), ({"by": "id"}, [("id-set-primitive", {"worksheet": "S"})]))

    def test_show_shows_the_sheet_and_restores_the_active_one(self):
        _, _, ran = self.route({"command": "get-shelves", "parameters": {"worksheet": "S"}, "show": "S"})
        self.assertEqual([step[2] for step in ran if step[0] == "result"], [{"Sheet": "S"}, {"Sheet": "Other"}])
        self.assertNotIn(("settle",), ran)

    def test_trend_model_read_waits_for_the_activated_sheet_to_render(self):
        command = "get-trend-line-describe-pres-model"
        _, operation, ran = self.route({"command": command, "parameters": {"worksheet": "S"}, "show": "S"})
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertEqual(ran, [
            ("result", "goto-sheet", {"Sheet": "S"}), ("settle",),
            ("tabdoc", command, {"worksheet": "S"}, 15), ("result", "goto-sheet", {"Sheet": "Other"})])

    def test_failure_carries_tableaus_answer_and_bad_bodies_are_400(self):
        _, operation, _ = self.route({"command": "show-title", "parameters": {"worksheet": "S", "show-title": True}},
                                     {"state": "FAILED", "error": "boom"})
        self.assertEqual(operation["state"], "FAILED")
        self.assertIn("boom", operation["error"]["message"])
        self.assertEqual(self.route({"command": "show-title", "parameters": {"nope": 1}})[1]["state"], "FAILED")
        self.assertEqual(self.route({"namespace": "x", "command": "a"})[0], 400)


class FileCommandTest(TestCase):
    """save, save-as and export: guards before the bridge is contacted, then the route's answer."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.run_dir = Path(self.folder.name)
        work_root = patch.dict(os.environ, {"TABLEAU_WORK_ROOT": str(self.run_dir)})
        work_root.start()
        self.addCleanup(work_root.stop)
        self.session = self.run_dir / "session"
        self.session.mkdir()
        self.copy = self.session / "replica.twbx"
        self.copy.write_bytes(b"x")
        (self.session / "ready.json").write_text(json.dumps({"workbook": str(self.copy)}), encoding="utf-8")
        self.input = self.run_dir / "start.twbx"
        self.input.write_bytes(b"input")
        self.calls = []

    def tearDown(self):
        self.folder.cleanup()

    def run_file_command(self, name, body, answers=None):
        """The exit code of the `workbook <name> body` command with the bridge replaced: it answers `answers` in order and writes
        the file the body names, as Tableau does."""
        answers = list(answers or [(200, {"state": "SUCCEEDED"})])

        class Fake:
            def __init__(inner, session, shared=False):
                pass

            def call(inner, method, path, payload=None, timeout=60):
                self.calls.append((method, path, payload))
                if method == "POST" and payload and payload.get("filePath"):
                    Path(payload["filePath"]).write_bytes(b"data")
                return answers.pop(0)

        original = tableau_cli.Bridge
        tableau_cli.Bridge = Fake
        try:
            return main(["--session", str(self.session), "workbook", name, json.dumps(body)])
        finally:
            tableau_cli.Bridge = original

    def test_save_as_inside_the_session_directory_or_the_work_root_goes_to_the_route(self):
        self.assertEqual(self.run_file_command("save-as", {"filePath": str(self.session / "out.twbx")}), 0)
        self.assertEqual(self.calls, [("POST", "/v0/workbook:save", {"filePath": str(self.session / "out.twbx")})])
        self.assertEqual(self.run_file_command("save-as", {"filePath": str(self.run_dir / "copy.twb")}), 0)

    def test_save_as_outside_or_over_an_input_file_is_refused_without_contacting_tableau(self):
        for target in (self.run_dir.parent / "elsewhere.twbx", self.input, self.session / "out.pdf",
                       self.session / "ready.json", self.session):
            self.assertEqual(self.run_file_command("save-as", {"filePath": str(target)}), 3, target)
        self.assertEqual(self.run_file_command("save-as", {"filePath": "relative.twbx"}), 3)
        self.assertEqual(self.calls, [])

    def test_a_file_this_session_wrote_may_be_written_again_and_becomes_the_workbook_to_save(self):
        target = str(self.session / "out.twbx")
        self.assertEqual(self.run_file_command("save-as", {"filePath": target}), 0)
        self.assertEqual(self.run_file_command("save-as", {"filePath": target}), 0)
        self.assertEqual(tableau_cli.session_files(self.session)[0], target)

    def test_save_in_place_needs_the_workbook_inside_the_allowed_directories(self):
        self.assertEqual(self.run_file_command("save", {}, [(200, {"state": "SUCCEEDED"})]), 0)
        (self.session / "ready.json").write_text(json.dumps({"workbook": str(self.input)}), encoding="utf-8")
        elsewhere = self.run_dir.parent / "elsewhere.twbx"
        (self.session / "ready.json").write_text(json.dumps({"workbook": str(elsewhere)}), encoding="utf-8")
        self.calls.clear()
        self.assertEqual(self.run_file_command("save", {}), 3)
        self.assertEqual(self.calls, [])

    def test_export_goes_only_into_the_session_directory(self):
        self.assertEqual(self.run_file_command("export", {"format": "pdf", "filePath": str(self.session / "a.pdf")}), 0)
        self.assertEqual(self.run_file_command("export", {"format": "pdf", "filePath": str(self.run_dir / "a.pdf")}), 3)
        self.assertEqual(self.run_file_command("export", {"format": "pdf", "filePath": str(self.session / "a.pptx")}), 3)
        self.assertEqual(self.run_file_command("export", {"format": "prior-version", "filePath": str(self.session / "o.twb")}), 3)
        self.assertEqual(self.run_file_command("export", {"format": "bogus", "filePath": str(self.session / "o.twb")}), 3)
        self.assertEqual(len(self.calls), 1)

    def test_a_running_operation_is_waited_for_and_a_cancel_or_failure_exits_1(self):
        running = {"state": "RUNNING", "id": "op_1"}
        self.assertEqual(self.run_file_command("save-as", {"filePath": str(self.session / "a.twbx")}, [
            (202, running), (200, {"state": "SUCCEEDED"})]), 0)
        self.assertEqual(self.run_file_command("save-as", {"filePath": str(self.session / "b.twbx")}, [
            (200, {"state": "CANCELLED"})]), 1)
        self.assertEqual(self.run_file_command("save-as", {"filePath": str(self.session / "c.twbx")}, [
            (200, {"state": "FAILED", "error": {"message": "boom"}})]), 1)

    def test_every_file_operation_is_a_workbook_command_and_the_raw_commands_stay_refused(self):
        operations = {item["op"] for item in rules()["commands"]["workbook"].values()}
        self.assertLessEqual(set(tableau_native_ops.FILE_OPERATIONS), operations)
        self.assertEqual(main(["--session", str(self.session), "run", "tabui:save-as-workbook", "{}"]), 3)


SCRIPT_DIR = Path(__file__).resolve().parent


class LazyLoadingTest(TestCase):
    """search, help and a refused run import none of the heavy modules and never open the 2.6 MB catalogue."""

    CHECK = """
import sys
opened = []
sys.addaudithook(lambda event, args: opened.append(str(args[0])) if event == 'open' else None)
import tableau_cli
{call}
heavy = [m for m in ('tableau_native_ops', 'tableau_shared', 'tableau_reads', 'urllib.request',
                     'xml.etree.ElementTree', 'frida') if m in sys.modules]
big = [name for name in opened if name.endswith('tableau_command_descriptions.json')]
print(heavy, big)
"""

    def modules_after(self, call):
        import subprocess
        import sys
        tableau_catalogue.loaded()  # warm the cache the subprocess reads
        code = f"import sys; sys.path.insert(0, {str(SCRIPT_DIR)!r})\n" + self.CHECK.format(call=call)
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=SCRIPT_DIR, check=True)
        return done.stdout.strip().splitlines()[-1]

    def test_help_and_search_load_nothing_heavy(self):
        for call in ("tableau_cli.main(['help', 'tabdoc:duplicate-sheet'])",
                     "tableau_cli.main(['search', 'drop', 'shelf'])",
                     "tableau_cli.main(['help', 'tabdoc:drop-on-shelf'])"):
            self.assertEqual(self.modules_after(call), "[] []", call)

    def test_a_refused_run_validates_from_one_cached_entry(self):
        with tempfile.TemporaryDirectory() as folder:
            call = f"tableau_cli.main(['--session', {folder!r}, 'run', 'tabdoc:duplicate-sheet', '{{\"nope\":1}}'])"
            self.assertEqual(self.modules_after(call), "['tableau_shared'] []")

    def test_the_cache_serves_the_same_entry_as_the_catalogue_file(self):
        document = json.loads(tableau_catalogue.CATALOGUE_PATH.read_text(encoding="utf-8"))
        for entry in document["commands"][::97]:
            self.assertEqual(tableau_catalogue.entry(entry["namespace"], entry["name"]), entry)
        self.assertEqual(tableau_catalogue.structures(), document["structures"])
        self.assertIsNone(tableau_catalogue.entry("tabdoc", "no-such-command"))

    def test_a_changed_source_gets_a_new_cache_directory(self):
        first = tableau_catalogue.fingerprint()
        self.assertNotEqual(tableau_catalogue.fingerprint((*tableau_catalogue.SOURCES, Path(__file__))), first)


class FakeBatchBridge:
    made = 0

    def __init__(self, session, shared=False):
        type(self).made += 1

    def sheets(self):
        return [("worksheets", "S", "id1", True)]

    def ensure_document_mode(self, sheet=None):
        return False

    def run_command(self, namespace, command, parameters, show=None, timeout=30):
        return {"ran": f"{namespace}:{command}"}


class BatchTest(TestCase):
    LINES = (
        "# a comment\n"
        "run tabdoc:set-primitive '{\"worksheet\":\"S\",\"pane-spec\":0}'\n"
        "\n"
        "run tabdoc:nope '{}'\n"
        + json.dumps(["run", "tabdoc:set-primitive", '{"worksheet":"S","pane-spec":1}']) + "\n"
        "search set-primitive\n"
    )

    def batch(self, *flags):
        FakeBatchBridge.made = 0
        out = io.StringIO()
        with tempfile.TemporaryDirectory(dir=SCRIPT_DIR) as folder:
            path = Path(folder) / "calls.txt"
            path.write_text(self.LINES, encoding="utf-8")
            with mock.patch("tableau_cli.Bridge", FakeBatchBridge), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(io.StringIO()):
                code = main(["--session", folder, "batch", str(path), *flags])
        return code, [json.loads(line) for line in out.getvalue().splitlines()]

    def test_it_stops_at_the_first_error_and_exits_with_its_code(self):
        code, records = self.batch()
        self.assertEqual(code, 3)
        self.assertEqual([record["ok"] for record in records], [True, False])
        self.assertEqual(records[0]["result"], {"ran": "tabdoc:set-primitive"})
        self.assertEqual(records[0]["line"], 2)
        self.assertEqual((records[1]["exit"], records[1]["line"]), (3, 4))
        self.assertIn("not in the catalogue", records[1]["error"])

    def test_keep_going_runs_every_line_and_json_array_lines_work(self):
        code, records = self.batch("--keep-going")
        self.assertEqual(code, 3)
        self.assertEqual([record["ok"] for record in records], [True, False, True, True])
        self.assertEqual(records[2]["result"], {"ran": "tabdoc:set-primitive"})
        self.assertIn("tabdoc:set-primitive", records[3]["result"])  # search output is text

    def test_one_bridge_serves_the_whole_batch(self):
        self.batch("--keep-going")
        self.assertEqual(FakeBatchBridge.made, 1)

    def test_document_imports_are_refused_and_workbook_xml_is_returned_by_get(self):
        commands = [
            ["run", "tabdoc:set-workbook-xml", '{"workbook-xml":"<workbook/>"}'],
            ["run", "tabdoc:import-package", '{"tpkg-file-path":"workbook.tpkg"}'],
            ["run", "tabui:import-package-ui", '{"file":"workbook.tpkg"}'],
            ["read", "workbook"],
        ]
        bridge = Mock()
        bridge.call.return_value = (200, "<workbook/>")
        out = io.StringIO()
        with tempfile.TemporaryDirectory(dir=SCRIPT_DIR) as folder:
            path = Path(folder) / "calls.txt"
            path.write_text("\n".join(json.dumps(command) for command in commands), encoding="utf-8")
            with mock.patch("tableau_cli.Bridge", return_value=bridge), contextlib.redirect_stdout(out):
                code = main(["--session", folder, "batch", str(path), "--keep-going"])
        self.assertEqual(code, 3)
        records = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual([record["exit"] for record in records], [3, 3, 3, 0])
        for record in records[:3]:
            self.assertIn("denylist", record["error"])
        self.assertEqual(records[3]["result"], "<workbook/>")
        self.assertEqual(bridge.mock_calls, [mock.call.call("GET", "/v0/workbook/document", timeout=mock.ANY)])

    def test_a_batch_cannot_nest_and_exits_with_the_first_failure(self):
        out = io.StringIO()
        with tempfile.TemporaryDirectory(dir=SCRIPT_DIR) as folder:
            path = Path(folder) / "calls.txt"
            path.write_text("search sheet\nbatch other.txt\nsearch drop\n", encoding="utf-8")
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = main(["batch", str(path), "--keep-going"])
        records = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual([record["ok"] for record in records], [True, False, True])
        self.assertIn("cannot run batch", records[1]["error"])
        self.assertEqual(code, 2)


class BatchWordsTest(TestCase):
    def test_unquoted_object_is_one_word(self):
        self.assertEqual(
            tableau_cli.batch_argv('field add {"field":"[ds].[none:Region:nk]","shelf":"rows"} --sheet smoke-a'),
            ["field", "add", '{"field":"[ds].[none:Region:nk]","shelf":"rows"}', "--sheet", "smoke-a"])

    def test_unquoted_array_is_one_word(self):
        self.assertEqual(tableau_cli.batch_argv('x [{"a":[1, 2]}, "b"] --keep'),
                         ["x", '[{"a":[1, 2]}, "b"]', "--keep"])

    def test_quoted_forms_still_work(self):
        self.assertEqual(tableau_cli.batch_argv("run c '{\"a\": 1}' --sheet s"), ["run", "c", '{"a": 1}', "--sheet", "s"])
        self.assertEqual(tableau_cli.batch_argv('run c "{\\"a\\": 1}"'), ["run", "c", '{"a": 1}'])

    def test_strings_with_spaces_braces_and_escaped_quotes(self):
        word = '{"a":"x } y [","b":"say \\"hi\\" {","c":"back\\\\"}'
        self.assertEqual(tableau_cli.batch_argv(f"run c {word} --sheet s"), ["run", "c", word, "--sheet", "s"])
        self.assertEqual(json.loads(word)["b"], 'say "hi" {')

    def test_unbalanced_input_names_the_problem(self):
        for line, message in (('run c {"a":1', "missing '}'"), ('run c {"a":[1}', "unbalanced '}'"),
                              ('run c {"a":"x', "unterminated string"), ('run c {"a":1}x', "unexpected 'x'"),
                              ('run c ]', None)):
            if message is None:
                self.assertEqual(tableau_cli.batch_argv(line), ["run", "c", "]"])
                continue
            with self.assertRaises(tableau_cli.CliError) as caught:
                tableau_cli.batch_argv(line)
            self.assertIn(message, str(caught.exception))


class LauncherTest(TestCase):
    """tableau-cli.cmd and the tableau-cli shim run .venv-cli next to them, never uv."""

    def test_launchers_name_the_venv_python_next_to_themselves_and_a_setup_command(self):
        cmd = (SCRIPT_DIR / "tableau-cli.cmd").read_text(encoding="ascii")
        shim = (SCRIPT_DIR / "tableau-cli").read_text(encoding="ascii")
        self.assertIn("%~dp0", cmd)
        self.assertIn(".venv-cli\\Scripts\\python.exe", cmd)
        self.assertIn("tableau_cli.py", cmd)
        self.assertIn("--setup-env", cmd)
        self.assertIn('"$(dirname "$0")"', shim)
        self.assertIn(".venv-cli/Scripts/python.exe", shim)
        self.assertIn(".venv-cli/bin/python", shim)
        self.assertNotIn("uv run", cmd + shim)
        self.assertTrue((SCRIPT_DIR / "cli-requirements.txt").is_file())
        self.assertIn(".venv-cli/", (SCRIPT_DIR / ".gitignore").read_text(encoding="utf-8"))

    def test_without_a_prepared_python_the_launcher_says_how_to_make_one(self):
        import shutil
        import subprocess
        import sys
        name = "tableau-cli.cmd" if sys.platform == "win32" else "tableau-cli"
        with tempfile.TemporaryDirectory() as folder:
            shutil.copy(SCRIPT_DIR / name, folder)
            command = [str(Path(folder) / name), "help", "tabdoc:set-primitive"]
            done = subprocess.run(command if sys.platform == "win32" else ["sh", *command],
                                  capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)
        self.assertIn("--setup-env", done.stderr)

    def test_the_prepared_python_runs_the_cli(self):
        import subprocess
        import sys
        python = SCRIPT_DIR / ".venv-cli" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        if not python.is_file():
            self.skipTest("run tableau-cli --setup-env first")
        done = subprocess.run([str(python), "-X", "utf8", str(SCRIPT_DIR / "tableau_cli.py"), "help",
                               "tabdoc:set-primitive"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("tabdoc:set-primitive", done.stdout)
