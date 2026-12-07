"""Fixes from the coursework tests: Data Source page, shown sheets, leftover dialogs, search, locale, cache, palettes."""

import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from unittest import TestCase, mock

import tableau_catalogue
import tableau_cli
import tableau_native_ops
import tableau_reads
from tableau_api_bridge import Request, TableauSession, dialog_failure
from tableau_cli import main, rules, search, search_commands, render_help
from tableau_desktop_ui import DesktopUi

SCRIPT_DIR = Path(__file__).parent


class ModeBridge(tableau_cli.Bridge):
    """A Bridge whose Tableau is a list of calls; connecting data leaves it on the Data Source page."""
    mode = "document"
    commands = []

    def __init__(self, session, shared=False):
        pass

    def call(self, method, path, body=None, timeout=60):
        if path == "/v0/bridge/uiMode":
            return 200, {"uiMode": type(self).mode}
        raise AssertionError(path)

    def sheets(self):
        return [("worksheets", "S1", "id1", True), ("worksheets", "S2", "id2", False)]

    def run_command(self, namespace, command, parameters, show=None, timeout=30):
        type(self).commands.append((command, parameters, show))
        if command == "change-workbook-ui-mode":
            type(self).mode = "document"
        if command == "data-catalog-connect-to-file":
            type(self).mode = "data-source"
        return {}


class DataSourcePageTest(TestCase):
    def run_cli(self, mode, *argv):
        ModeBridge.mode, ModeBridge.commands = mode, []
        with tempfile.TemporaryDirectory(dir=SCRIPT_DIR) as folder, mock.patch("tableau_cli.Bridge", ModeBridge), \
                contextlib.redirect_stdout(io.StringIO()):
            code = main(["--session", folder, *argv])
        return code, ModeBridge.commands

    def test_connecting_data_returns_to_the_sheet_that_was_active(self):
        code, commands = self.run_cli("document", "run", "tabui:data-catalog-connect-to-file",
                                      '{"dsclass":"excel-direct","filepath":"C:/a.xlsx"}')
        self.assertEqual(code, 0)
        self.assertEqual([command for command, *_ in commands], ["data-catalog-connect-to-file", "change-workbook-ui-mode"])
        self.assertEqual(commands[1][1], {"ui-mode": "document", "sheet-name": "S1"})

    def test_a_sheet_command_on_the_data_source_page_switches_to_document_mode_first(self):
        code, commands = self.run_cli("data-source", "run", "tabdoc:goto-sheet", '{"sheet":"S2"}')
        self.assertEqual(code, 0)
        self.assertEqual(commands[0], ("change-workbook-ui-mode", {"ui-mode": "document", "sheet-name": "S2"}, None))
        self.assertEqual(commands[1][0], "goto-sheet")

    def test_in_document_mode_nothing_is_switched(self):
        _, commands = self.run_cli("document", "run", "tabdoc:goto-sheet", '{"sheet":"S2"}')
        self.assertEqual([command for command, *_ in commands], ["goto-sheet"])

    def test_a_read_of_a_sheet_and_a_grouped_command_switch_too(self):
        ModeBridge.mode, ModeBridge.commands = "data-source", []
        bridge = ModeBridge("x")
        spec = rules()["reads"]["image"]
        with mock.patch.object(ModeBridge, "call", lambda self, method, path, body=None, timeout=60: (
                (200, {"uiMode": type(self).mode}) if path == "/v0/bridge/uiMode" else (200, {"ok": 1}))):
            tableau_cli.run_read(bridge, {**spec, "get": "/x", "format": "json"} if "get" not in spec else spec,
                                 mock.Mock(what="image", sheet="S2", out="C:/x.png", datasource=None, table=None, id=None,
                                           field=None, search=None, formula=None, max_rows=None, all_columns=False,
                                           ignore_aliases=False, ignore_selection=False, timeout=5))
        self.assertEqual(ModeBridge.commands[0][1]["sheet-name"], "S2")

    def test_the_mode_command_itself_and_unnamed_commands_do_not_check(self):
        _, commands = self.run_cli("data-source", "run", "tabdoc:change-workbook-ui-mode",
                                   '{"ui-mode":"document","sheet-name":"S1"}')
        self.assertEqual([command for command, *_ in commands], ["change-workbook-ui-mode"])

    def test_without_a_default_the_active_then_the_first_worksheet_is_used(self):
        ModeBridge.mode, ModeBridge.commands = "data-source", []
        self.assertTrue(ModeBridge("x").ensure_document_mode())
        self.assertEqual(ModeBridge.commands[0][1]["sheet-name"], "S1")


class ShownSheetTest(TestCase):
    def session(self, active):
        from contextlib import contextmanager
        session = object.__new__(TableauSession)
        session.exclusive, session.ui_busy = threading.Lock(), threading.Lock()  # as in the bridge: not reentrant
        session.pane_fix = None
        session.hidden_legends = {}
        session.ran = []
        session.active_sheet = lambda: active
        session.command_result = lambda command, parameters: session.ran.append((command, parameters["Sheet"]))
        session.settle_render = lambda: None

        class Ui:
            @contextmanager
            def operation(self, guard):
                yield {}
        session.desktop_ui = Ui
        return session

    def test_the_sheet_is_shown_during_the_render_and_the_previous_one_comes_back(self):
        session = self.session("Other")
        self.assertEqual(session.rendered(lambda: list(session.ran), "S"), [("goto-sheet", "S")])
        self.assertEqual(session.ran, [("goto-sheet", "S"), ("goto-sheet", "Other")])

    def test_a_sheet_that_is_shown_already_costs_no_command(self):
        session = self.session("S")
        session.rendered(lambda: None, "S")
        session.rendered(lambda: None)
        self.assertEqual(session.ran, [])

    def test_the_previous_sheet_comes_back_after_a_failed_render(self):
        session = self.session("Other")

        def render():
            raise ValueError("boom")
        with self.assertRaises(ValueError):
            session.rendered(render, "S")
        self.assertEqual(session.ran[-1], ("goto-sheet", "Other"))

    def test_every_image_route_renders_with_its_sheet_shown(self):
        session = self.session("Other")
        session.native_json = lambda path: ({"name": "S", "datasources": [1]}, None)
        shown = []
        session.rendered = lambda render, show=None: shown.append(show) or (200, {}, b'{"filePath": "x"}')
        session.native = lambda request: None
        session.sheet_name = lambda id, kind=None: "D"
        session.sheet_inventory = lambda: [("B", "uuid", "storyboards")]
        session.file_image = lambda request, export, show: shown.append(show)
        with mock.patch("tableau_api_bridge.parse_id", return_value="uuid"), mock.patch(
                "builtins.open", mock.mock_open(read_data=bytes([137, 80, 78, 71, 13, 10, 26, 10]))):
            session.worksheet_image(Request("GET", "/", None, None, "t", None), "id")
            session.dashboard_image(Request("GET", "/", None, None, "t", None), "id")
        session.native_json = lambda path: ({"name": "S"}, None)
        with mock.patch("tableau_api_bridge.export_layout_image"):
            session.worksheet_image(Request("GET", "/", None, None, "t", None), "id")
        self.assertEqual(shown, ["S", "D", "S"])


PARAMETERS = {
    "set-axis-title": {"visual-id-pres-model": {"worksheet": "S"}, "fn": "[d].[sum:T:qk]", "axis-orientation": "o-vert",
                       "duplicate-index": 0, "axis-title": "x"},
    "show-title": {"worksheet": "S", "show-title": True}}


class LeftoverDialogTest(TestCase):
    EDIT_AXIS = {"kind": "dialog-closed", "window": {"title": "Edit Axis [Total]", "messageText": ""}}
    ERROR = {"kind": "dialog-closed", "window": {"title": "Error", "messageText": "<b>Go to Support</b>"}}

    def test_the_dialog_a_command_is_known_to_open_is_no_failure_of_it(self):
        self.assertIsNone(dialog_failure({"events": [self.EDIT_AXIS]}, ignore="Edit Axis"))
        self.assertIn("Edit Axis [Total]", dialog_failure({"events": [self.EDIT_AXIS]}))
        self.assertIn("Go to Support", dialog_failure({"events": [self.EDIT_AXIS, self.ERROR]}, ignore="Edit Axis"))

    def route(self, late_events, command="set-axis-title"):
        """run_raw_command with a UI whose later guarded operations report `late_events` (one list per operation)."""
        from contextlib import contextmanager
        session = object.__new__(TableauSession)
        session.exclusive, session.ui_busy = threading.Lock(), threading.Lock()
        operations = []
        queue = list(late_events)

        class Ui:
            @contextmanager
            def operation(self, guard, stale=True):
                report = {}
                operations.append(stale)
                yield report
                report["events"] = queue.pop(0) if queue else []

        session.desktop_ui = Ui
        session.active_sheet = lambda: "S"
        session.invoke = lambda *a: (200, {}, json.dumps({"state": "SUCCEEDED", "result": {}}).encode())
        with mock.patch("tableau_api_bridge.DIALOG_CLOSE_WAIT", 0.001):
            status, _, data = session.run_raw_command(Request(
                "POST", "/", json.dumps({"command": command, "parameters": PARAMETERS[command]}).encode(),
                "application/json", "t", None))
        return json.loads(data), operations

    def test_set_axis_title_waits_for_its_late_dialog_and_closes_it(self):
        operation, operations = self.route([[], [], [self.EDIT_AXIS]])
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertEqual(operations, [True, False, False])  # the command, then waits that leave stale to us

    def test_a_late_dialog_that_never_shows_costs_only_the_wait(self):
        operation, operations = self.route([])
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertEqual(len(operations), 1 + round(2.0 / 0.001))

    def test_another_late_dialog_fails_the_command(self):
        operation, _ = self.route([[], [self.ERROR]])
        self.assertEqual(operation["state"], "FAILED")
        self.assertIn("Go to Support", operation["error"]["message"])

    def test_other_commands_do_not_wait(self):
        operation, operations = self.route([], command="show-title")
        self.assertEqual((operation["state"], len(operations)), ("SUCCEEDED", 1))

    def test_guarded_dialog_wait_requires_a_matching_close_notification(self):
        ui = DesktopUi(mock.Mock(), mock.Mock())
        closed = threading.Event()
        waiter = mock.Mock(wraps=closed)

        def notify(title):
            ui._message({"type": "send", "payload": {"type": "dialog-closed", "title": title}}, None)

        with mock.patch("tableau_desktop_ui.threading.Event", return_value=waiter):
            with ui.wait_for_dialog_close("Edit Axis", 2):
                notify("Other dialog")
                self.assertFalse(closed.is_set())
                notify("Edit Axis [Total]")
                self.assertTrue(closed.is_set())

        waiter.wait.assert_called_once_with(2)
        self.assertIsNone(ui._dialog_waiter)

    def test_a_guarded_operation_closes_a_stale_edit_dialog_before_it_runs_and_not_as_a_failure(self):
        ui = object.__new__(DesktopUi)
        calls = []
        ui._rpc = lambda name, *args: calls.append(name) or None
        window = {"title": "Edit Axis [Total]"}
        ui.call = lambda name, arg=None, timeout=None: calls.append(name) or {"closed": True, "window": window}
        with ui.operation(guard=True) as report:
            self.assertEqual(report["stale"], window)
        self.assertEqual(calls[:3], ["disarm", "closeStale", "monitorStart"])
        calls.clear()
        with ui.operation(guard=True, stale=False) as report:
            self.assertNotIn("stale", report)
        self.assertNotIn("closeStale", calls)
        calls.clear()
        with ui.operation(guard=False):
            pass
        self.assertNotIn("closeStale", calls)

    def test_stale_closing_leaves_message_boxes_to_the_guard(self):
        source = (SCRIPT_DIR / "tableau_desktop_ui.py").read_text(encoding="utf-8")
        job = source[source.index("closeStale:"):]
        self.assertIn("seen.messageBox || seen.progress", job[:500])

    def test_dialog_list_and_press_answer_without_the_lock(self):
        session = object.__new__(TableauSession)
        session.exclusive = threading.Lock()
        session.exclusive.acquire()  # a command waits on a modal dialog
        calls = []

        class Ui:
            def dialogs(self):
                return [{"title": "Save", "buttons": ["Yes", "No"]}]

            def press_dialog(self, button):
                calls.append(button)
                return {"pressed": True, "window": {"title": "Save"}}

        session.desktop_ui = Ui
        status, _, data = session.dialog_list(None)
        self.assertEqual(json.loads(data)["dialogs"][0]["title"], "Save")
        with mock.patch("tableau_api_bridge.DIALOG_CLOSE_WAIT", 0):
            status, _, data = session.dialog_press(Request("POST", "/", b'{"button":"Yes"}', "application/json", "t", None))
        self.assertEqual((status, calls, json.loads(data)["state"]), (200, ["Yes"], "SUCCEEDED"))
        status, _, data = session.dialog_press(Request("POST", "/", b'{"nope":1}', "application/json", "t", None))
        self.assertEqual(status, 400)

    def test_the_cli_dialog_command_lists_and_presses(self):
        seen = []

        class DialogBridge(ModeBridge):
            def call(self, method, path, body=None, timeout=60):
                seen.append((method, path, body))
                if method == "GET":
                    return 200, {"dialogs": [{"title": "T"}]}
                return 200, {"state": "SUCCEEDED", "result": {"pressed": body["button"]}}

        out = io.StringIO()
        with tempfile.TemporaryDirectory(dir=SCRIPT_DIR) as folder, mock.patch("tableau_cli.Bridge", DialogBridge), \
                contextlib.redirect_stdout(out):
            self.assertEqual(main(["--session", folder, "dialog", "list"]), 0)
            self.assertEqual(main(["--session", folder, "dialog", "press", "OK"]), 0)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(["--session", folder, "dialog", "press"]), 2)
        self.assertEqual(seen, [("GET", "/v0/bridge/dialogs", None), ("POST", "/v0/bridge/dialogs:press", {"button": "OK"})])
        self.assertEqual(out.getvalue().splitlines(), ['[{"title": "T"}]', '{"pressed": "OK"}'])


class SmallFixesTest(TestCase):
    def test_mark_colors_takes_numbers_and_sends_text(self):
        changes = list(tableau_native_ops.quantitative_color_changes({"field": "[d].[sum:S:qk]", "center": 0, "start": -2.5,
                                                                      "end": 1000000}))
        self.assertEqual(changes, [{"use-start-value": True, "start-value": "-2.5"},
                                   {"use-end-value": True, "end-value": "1000000"},
                                   {"use-center-value": True, "center-value": "0"}])
        self.assertIsNone(tableau_native_ops.quantitative_color_problem({"field": "[d].[sum:S:qk]", "center": 0}))
        self.assertIn("number", tableau_native_ops.quantitative_color_problem({"field": "[d].[sum:S:qk]", "center": "0"}))

    def test_help_prints_no_line_twice(self):
        for command in ("show-me", "goto-sheet", "change-workbook-ui-mode"):
            lines = [line for line in render_help("tabdoc", command).splitlines() if line.strip()]
            repeated = [line for line in lines if lines.count(line) > 1 and not line.startswith("##")]
            self.assertEqual(repeated, [], command)

    def test_search_finds_synonyms_notes_text_and_keeps_the_ranking(self):
        for words, command in ((["activate", "sheet"], "tabdoc:goto-sheet"), (["switch", "sheet"], "tabdoc:goto-sheet"),
                               (["grand", "totals"], "tabdoc:show-col-totals"),
                               (["grand", "totals"], "tabdoc:show-row-totals"),
                               (["hide", "field", "labels"], "tabdoc:set-sheet-style-bool")):
            _, lines = search(words)
            self.assertTrue(any(line.startswith(command + " ") for line in lines), (words, lines[:3]))
        self.assertTrue(any("sheet style" in line for line in search_commands(["hide", "field", "labels"])))
        # notes text: "Pending Extract Creation" appears only in a note body
        _, lines = search(["pending", "extract", "creation"])
        self.assertTrue(any(line.startswith("tabdoc:close-extract-settings-dialog") for line in lines))
        # a name match still comes before a notes-only match
        _, lines = search(["goto"])
        self.assertIn("goto", lines[0].split()[0])

    def test_search_ranks_name_then_synonym_then_parameter_then_notes(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "tabdoc__zzz-notes-only.md").write_text("# x\nholds the word frobnicate", encoding="utf-8")
            _, lines = search(["frobnicate"], notes_dir=Path(folder))
        self.assertEqual(len(lines), 1)
        self.assertIn("[notes]", lines[0])

    def test_every_synonym_names_a_known_command_or_grouped_command(self):
        grouped = {f"{group} {verb}" for group, verbs in tableau_cli.command_table().items() for verb in verbs}
        for entry in rules()["searchSynonyms"]:
            for command in entry["commands"]:
                if ":" in command:
                    self.assertTrue(tableau_cli.known_command(*tableau_cli.split_command(command)), command)
                else:
                    self.assertIn(command, grouped)

    def test_notes_exist_for_the_ui_mode_and_connect_commands(self):
        self.assertIn("document", tableau_cli.load_notes("tabdoc", "change-workbook-ui-mode"))
        self.assertIn("change-workbook-ui-mode", tableau_cli.load_notes("tabui", "data-catalog-connect-to-file"))
        self.assertIn("count-d", tableau_cli.load_notes("tabdoc", "categorical-filter"))

    def test_operation_help_documents_move_to_generated_fields_and_palettes(self):
        ops = tableau_native_ops.NATIVE_OPERATIONS
        self.assertIn("counted before the pill leaves", ops["move-field"].description)
        self.assertIn("[ds].[Latitude (generated)]", ops["drop-field"].description)
        self.assertIn("read palettes", ops["categorical-palette"].description)
        self.assertIn("read palettes", ops["quantitative-color"].description)

    def test_member_colors_help_ties_date_part_members_to_the_workbook_locale(self):
        description = tableau_native_ops.NATIVE_OPERATIONS["member-colors"].description
        self.assertIn("member 'Q1'", description)
        self.assertIn("workbook-locale", description)


class PalettesReadTest(TestCase):
    def test_palettes_lists_ids_releases_the_component_and_needs_a_field(self):
        ran = []

        class Bridge:
            def run_command(self, namespace, command, parameters, show=None, timeout=30):
                ran.append((command, parameters, show))
                return {"categoricalColorEncoding": {"componentId": 2, "colorPalettes": [
                    {"colorPaletteId": "", "colorPaletteName": "Automatic", "colors": ["a"] * 20},
                    {"colorPaletteId": "purple_10_0", "colorPaletteName": "Purple", "colors": ["a"] * 10}]}}

        args = mock.Mock(sheet="S", field=["[d].[none:Rep:nk]"])
        text = tableau_reads.palettes(Bridge(), args)
        self.assertEqual(text.splitlines(), ["(automatic)\tAutomatic\t20", "purple_10_0\tPurple\t10"])
        self.assertEqual([command for command, *_ in ran], ["get-categorical-color-encoding", "release-component"])
        self.assertEqual(ran[1][1], {"component-id": 2})
        with self.assertRaises(tableau_cli.CliError):
            tableau_reads.palettes(Bridge(), mock.Mock(sheet="S", field=None))

    def test_help_of_the_grouped_palette_command_names_the_read_and_common_ids(self):
        text = tableau_cli.operation_help("mark", "palette")
        self.assertIn("read palettes", text)
        self.assertIn("purple_10_0", text)
        self.assertIn("palettes", rules()["reads"])


class CatalogueCacheTest(TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        patcher = mock.patch.object(tableau_catalogue, "CACHE_ROOT", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.folder.cleanup)
        self.addCleanup(tableau_catalogue.reload)
        tableau_catalogue.reload()

    def test_a_cache_directory_deleted_under_a_running_process_is_resolved_again(self):
        first = tableau_catalogue.entry("tabdoc", "goto-sheet")
        self.assertIsNotNone(first)
        directory = tableau_catalogue.loaded()[0]
        import shutil
        shutil.rmtree(directory)
        self.assertEqual(tableau_catalogue.entry("tabdoc", "goto-sheet"), first)
        self.assertTrue(directory.is_dir())  # rebuilt
        shutil.rmtree(directory)
        self.assertTrue(tableau_catalogue.structures())

    def test_a_new_cache_does_not_delete_directories_a_process_may_use(self):
        other = self.root / "deadbeef"
        other.mkdir()
        (other / "index.json").write_text("{}", encoding="utf-8")
        tableau_catalogue.entry("tabdoc", "goto-sheet")
        self.assertTrue(other.is_dir())

    def test_only_directories_unused_for_days_are_pruned(self):
        old, young = self.root / "old", self.root / "young"
        for path in (old, young):
            path.mkdir()
        week = time.time() - (tableau_catalogue.PRUNE_DAYS + 1) * 86400
        os.utime(old, (week, week))
        current = self.root / "current"
        current.mkdir()
        tableau_catalogue.prune(current)
        self.assertFalse(old.exists())
        self.assertTrue(young.exists())
        self.assertTrue(current.exists())


class QualifyFieldTest(TestCase):
    SOURCES = {"datasources": [{"name": "federated.abc", "caption": "Orders (stationary2)"},
                               {"name": "federated.def", "caption": "Likert"}]}

    def bridge(self):
        bridge = mock.Mock()
        bridge.call.return_value = (200, self.SOURCES)
        return bridge

    def test_a_caption_becomes_the_internal_name_and_an_internal_name_stays(self):
        body = {"field": "[Orders (stationary2)].[none:Item:nk]", "shelf": "rows"}
        self.assertEqual(tableau_cli.qualify_field(self.bridge(), body),
                         {"field": "[federated.abc].[none:Item:nk]", "shelf": "rows"})
        same = {"field": "[federated.def].[none:Item:nk]"}
        self.assertIs(tableau_cli.qualify_field(self.bridge(), same), same)

    def test_unknown_or_ambiguous_captions_and_bodies_without_a_field_are_left_to_the_bridge(self):
        unknown = {"field": "[Nope].[x]"}
        self.assertIs(tableau_cli.qualify_field(self.bridge(), unknown), unknown)
        bridge = mock.Mock()
        bridge.call.return_value = (200, {"datasources": self.SOURCES["datasources"] * 2 + [
            {"name": "federated.zzz", "caption": "Likert"}]})
        twice = {"field": "[Likert].[x]"}
        self.assertIs(tableau_cli.qualify_field(bridge, twice), twice)
        bridge = mock.Mock()
        self.assertEqual(tableau_cli.qualify_field(bridge, {"shelf": "rows"}), {"shelf": "rows"})
        bridge.call.assert_not_called()
