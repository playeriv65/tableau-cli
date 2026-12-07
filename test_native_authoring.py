"""Regression checks for the native map and navigation action models and the shelf drag routes."""

from contextlib import contextmanager
import json
import threading
from unittest import TestCase
from unittest.mock import patch
from xml.dom import minidom

from tableau_api_bridge import Request, TableauSession, action_specification


class NativeAuthoringTest(TestCase):
    def test_mark_label_move_checks_points_and_exact_tuple(self):
        from tableau_native_ops import NATIVE_OPERATIONS

        operation = NATIVE_OPERATIONS["move-mark-label"]
        source, target = {"x": 10, "y": 20}, {"x": 30, "y": 30}
        self.assertIsNone(operation.problem({"from": source, "to": target}))
        self.assertIn("differ", operation.problem({"from": source, "to": source}))
        self.assertIn("integers", operation.problem({"from": source, "to": {"x": True, "y": 30}}))
        session = object.__new__(TableauSession)
        label = {"tupleId": 1, "sceneModelDetailEnum": "label-detail", "sceneModelHitType": "exact-hit"}
        session.command_result = lambda *_: {"sceneElements": [{**label, "sceneModelDetailEnum": "mark-detail"}, label]}
        self.assertEqual(session.scene_label_at("Pie Chart", source, 1), label)
        self.assertIsNone(session.scene_label_at("Pie Chart", source, 2))

    def test_mark_label_drag_releases_left_button_if_a_move_fails(self):
        class DesktopUi:
            def __init__(self):
                self.phases = []

            def call(self, name, args, timeout):
                self.phases.append(args["phase"])
                if args["phase"] == "move":
                    raise RuntimeError("The move failed.")

        ui = DesktopUi()
        with patch("tableau_api_bridge.time.sleep"), self.assertRaisesRegex(RuntimeError, "move failed"):
            TableauSession.drag_scene_label(ui, {}, {"x": 10, "y": 10}, {"x": 20, "y": 20})
        self.assertEqual(ui.phases, ["hover", "press", "move", "release"])

    def test_mark_label_drag_refuses_standalone_select_and_hover_actions(self):
        actions = """<workbook><actions>
          <action caption='Select here'><activation type='on-select'/><source worksheet='Pie'/></action>
          <nav-action caption='Hover anywhere'><activation type='on-hover'/><source type='sheet'/></nav-action>
          <action caption='Dashboard only'><activation type='on-hover'/><source dashboard='Overview' worksheet='Pie'/></action>
          <action caption='Other sheet'><activation type='on-select'/><source worksheet='Other'/></action>
          <action caption='Except Pie'><activation type='on-hover'/><source><exclude-sheet name='Pie'/></source></action>
          <action caption='Disabled' enabled='false'><activation type='on-select'/><source worksheet='Pie'/></action>
          <action caption='Menu only'><source worksheet='Pie'/></action>
        </actions></workbook>"""
        session = object.__new__(TableauSession)
        session.workbook_document = lambda: (minidom.parseString(actions), {})
        self.assertEqual(session.label_gesture_actions("Pie"), ["Select here", "Hover anywhere"])

    def test_mark_label_undo_signature_checks_native_positions(self):
        session = object.__new__(TableauSession)
        sheet = "<worksheet name='Pie'><mark-labels><mark-label id='0'><label-position x='-63' y='19'/>"
        sheet += "</mark-label></mark-labels></worksheet>"
        session.workbook_document = lambda: (minidom.parseString(f"<workbook><worksheets>{sheet}</worksheets></workbook>"), {})
        checkpoint = session.mark_label_signature("Pie")
        sheet = sheet.replace("x='-63'", "x='-64'")
        self.assertNotEqual(session.mark_label_signature("Pie"), checkpoint)

    def test_map_selection_is_read_from_the_requested_viewpoint(self):
        document = minidom.parseString("""
            <workbook>
              <dashboards><dashboard name="Overview"><zones>
                <zone><zone name="Map"/></zone>
              </zones></dashboard></dashboards>
              <windows>
                <window class="worksheet" name="Map"><viewpoint>
                  <default-map-tool-selection tool="4"/>
                </viewpoint></window>
                <window class="dashboard" name="Overview"><viewpoints>
                  <viewpoint name="Sales"><default-map-tool-selection tool="2"/></viewpoint>
                  <viewpoint name="Map"><default-map-tool-selection tool="8"/></viewpoint>
                </viewpoints></window>
              </windows>
            </workbook>
        """)
        session = object.__new__(TableauSession)
        session.workbook_document = lambda: (document, {})
        self.assertEqual(session.default_map_tool("Map", None), "4")
        self.assertEqual(session.default_map_tool("Map", "Overview"), "8")
        with self.assertRaisesRegex(ValueError, "does not contain worksheet"):
            session.default_map_tool("Sales", "Overview")

    def test_go_to_sheet_uses_the_native_navigation_script_and_source(self):
        element = minidom.parseString("""
            <nav-action caption="Go to Details" name="[Action1]">
              <source type="sheet" dashboard="Overview"><exclude-sheet name="Sales"/></source>
              <params><param name="sheet" value="Details"/><param name="single-select" value=""/></params>
            </nav-action>
        """).documentElement
        spec = action_specification(element, "[Action1]")
        self.assertEqual(spec["fn"], "[Action1]")
        self.assertEqual(spec["activation"], "explicitly")
        self.assertEqual(spec["actionSource"], {"sourceType": "sheet", "worksheet": "",
                                                "dashboard": "Overview", "datasource": "",
                                                "excludeSheets": ["Sales"]})
        self.assertEqual(spec["scriptDescription"], {
            "commandNamespace": "tabdoc", "commandName": "goto-sheet",
            "lookupTable": {"sheet": "Details", "single-select": ""},
        })

    def test_selected_field_filter_spec_matches_tableau_readback(self):
        from tableau_native_ops import native_action_spec

        element = minidom.parseString(r"""
            <action caption="Filter by Region" name="[Action1]">
              <activation auto-clear="true" type="on-select"/>
              <source type="sheet" dashboard="Overview (2024)!" worksheet="Sales"/>
              <link caption="Filter by Region" delimiter="," escape="\"
                    expression="tsl:Overview%20%282024%29%21?%5Bds%5D.%5BRegion%5D~s0=&lt;[Region]~na&gt;"
                    include-null="true" multi-select="true" url-escape="true"/>
              <command command="tsc:tsl-filter">
                <param name="exclude" value="Sales"/>
                <param name="on-empty" value="none"/>
                <param name="target" value="Overview (2024)!"/>
              </command>
            </action>
        """).documentElement
        supplied = {"id": "[Action1]", "kind": "filter", "caption": "Filter by Region", "sourceSheet": "Sales",
                    "sourceDashboard": "Overview (2024)!", "target": "Overview (2024)!", "fields": ["[Region]"],
                    "datasource": "ds", "sourceFieldsByName": True, "excludeTargetSheets": ["Sales"],
                    "clearSelection": "exclude-all"}
        self.assertEqual(native_action_spec(supplied), action_specification(element, "[Action1]"))


class ShelfCommandsTest(TestCase):
    """Shelf and Marks card routes: the drag commands they run, from get-shelves and the drop instance list."""

    SHEET_ID = "{7C5AD913-5D3F-4F51-A6F0-5A27EE8878D9}"
    DS = "[federated.0oqczq41ej6228137zhmj0hz7vo4]"

    def run_route(self, handler, body, results, menu=None, tabs=None, **session_attributes):
        tabs = tabs or {}
        session = object.__new__(TableauSession)
        for key, value in session_attributes.items():
            setattr(session, key, value)
        session.exclusive, session.ui_busy = threading.Lock(), threading.Lock()
        session.sheet_name = lambda id, kind: "Sheet 1"
        session.active_sheet = session_attributes.get("active_sheet", lambda: "Other")
        session.settle_render = session_attributes.get("settle_render", lambda: None)
        ran = []

        def command_result(command, parameters):
            ran.append((command, parameters))
            result = results.get(command, {})
            return result(parameters) if callable(result) else result

        class Ui:
            @contextmanager
            def operation(self, guard):
                yield {}

            @contextmanager
            def wait_for_dialog_close(self, title, timeout):
                yield

            def run_command(self, command, **parameters):
                ran.append((command, parameters))

        class Runner:
            def command_id(self, name):
                return name

            def menu(self, build):
                build()
                return menu or []

        session.command_result = command_result
        session.desktop_ui = Ui
        session.data_pane_runner = Runner
        session.run_menu_command = command_result
        session.sheet_inventory = lambda: [("Sheet 1", None, "worksheets"), ("Other", None, "dashboards")]
        session.native_json = lambda path: ({path.rsplit("/", 1)[1]: tabs.get(path.rsplit("/", 1)[1], [])}, None)
        request = Request("POST", "/", json.dumps(body).encode(), "application/json", "test", None)
        status, _, data = session.native_operation(request, handler, self.SHEET_ID)
        return status, json.loads(data), ran

    def shelves(self, shelf, *items):
        return {"get-shelves": {"shelves": {"shelfList": [{"shelfType": shelf, "shelfItems": [
            {"shelfItemId": item_id, "fn": f"{self.DS}.{fn}",
             "encodingTypePresModel": {"encodingType": encoding}} for item_id, fn, encoding in items]}]}}}

    def test_drop_on_a_marks_card_button_goes_before_the_next_pill_of_that_encoding(self):
        field = f"{self.DS}.[none:Market:nk]"
        results = {**self.shelves("encoding-shelf", (5, "[none:Region:nk]", "color-encoding"),
                                  (6, "[none:Segment:nk]", "level-of-detail-encoding")),
                   "get-drop-field-aggregations": {"filterSelectMeasure": {"fieldDisplayList": [{"fn": field}]}}}
        status, operation, ran = self.run_route(
            "drop-field",
            {"field": field, "shelf": "encoding", "encoding": "detail", "pane": 2, "index": 0}, results)
        self.assertEqual((status, operation["state"]), (200, "SUCCEEDED"))
        self.assertEqual([command for command, _ in ran], [
            "goto-sheet", "set-active-layer", "get-shelves", "get-drop-field-aggregations", "drop-on-shelf",
            "goto-sheet"])
        self.assertEqual(ran[3][1], {"fn": f"{self.DS}.[Market]", "shelf-type": "encoding-shelf"})
        drop = ran[4][1]
        self.assertEqual(drop["shelf-drop-target-position"], {
            "shelfType": "encoding-shelf", "shelfPosIndex": 1, "isOverride": True, "paneSpec": 2,
            "encodingTypePresModel": {"encodingType": "level-of-detail-encoding"}})
        self.assertEqual((drop["drag-source"], drop["is-right-drag"]), ("drag-drop-schema", True))

    def test_drop_refuses_an_instance_tableau_does_not_offer_and_drags_fields_without_instances(self):
        shelves = self.shelves("rows-shelf")
        offered = {"get-drop-field-aggregations": {"filterSelectMeasure": {"fieldDisplayList": [
            {"fn": f"{self.DS}.[sum:Sales:qk]"}]}}}
        status, operation, ran = self.run_route(
            "drop-field", {"field": f"{self.DS}.[tmn:Sales:qk]", "shelf": "rows"}, {**shelves, **offered})
        self.assertEqual(operation["state"], "FAILED")
        self.assertIn("does not offer", operation["error"]["message"])
        self.assertNotIn("drop-on-shelf", [command for command, _ in ran])
        status, operation, ran = self.run_route(
            "drop-field", {"field": f"{self.DS}.[:Measure Names]", "shelf": "rows"}, shelves)
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertFalse(dict(ran)["drop-on-shelf"]["is-right-drag"])

    def test_remove_drags_the_pill_shelf_item_off_its_shelf(self):
        results = self.shelves("columns-shelf", (1, "[sum:Sales:qk]", "invalid-encoding"),
                               (2, "[avg:Profit:qk]", "invalid-encoding"))
        _, operation, ran = self.run_route(
            "remove-field", {"field": f"{self.DS}.[avg:Profit:qk]", "shelf": "columns"}, results)
        self.assertEqual(operation["state"], "SUCCEEDED")
        drop = dict(ran)["drop-nowhere"]
        self.assertEqual(drop["shelf-selection"], [2])
        self.assertEqual(drop["shelf-drag-source-position"]["shelfPosIndex"], 1)
        self.assertEqual((drop["drop-target"], drop["is-dead-drop"]), ("drag-drop-none", True))

    def test_move_drags_the_pill_from_its_slot_to_the_drop_slot(self):
        results = self.shelves("rows-shelf", (3, "[none:Region:nk]", "invalid-encoding"),
                               (4, "[none:Market:nk]", "invalid-encoding"))
        _, operation, ran = self.run_route(
            "move-field", {"shelf": "rows", "from": 0, "toShelf": "columns", "to": 0}, results)
        self.assertEqual(operation["state"], "SUCCEEDED")
        drop = dict(ran)["drop-on-shelf"]
        self.assertEqual((drop["drag-source"], drop["shelf-selection"]), ("drag-drop-shelf", [3]))
        self.assertEqual(drop["shelf-drop-target-position"]["shelfType"], "columns-shelf")
        self.assertEqual(drop["field-encodings"][0]["fn"], f"{self.DS}.[none:Region:nk]")

    def test_mark_type_runs_the_mark_type_list_on_one_pane(self):
        _, operation, ran = self.run_route("mark-type", {"markType": "gantt", "pane": 1}, {})
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertEqual(ran, [("set-primitive", {"worksheet": "Sheet 1", "pane-spec": 1, "primitive-type": "gantt"})])

    def test_legend_waits_after_activation_before_hiding_the_card(self):
        field = f"{self.DS}.[none:Region:nk]"
        timeline = []
        results = {"goto-sheet": lambda args: timeline.append(("activate", args["Sheet"])),
                   "show-hide-legend": lambda args: timeline.append(("write", args["show-legend"]))}
        _, operation, _ = self.run_route("worksheet-legend", {"kind": "color", "field": field, "show": False}, results,
                                         settle_render=lambda: timeline.append(("settle", "Sheet 1")),
                                         window_card_list=lambda name: [])
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertEqual(timeline, [("activate", "Sheet 1"), ("settle", "Sheet 1"),
                                    ("write", False), ("activate", "Other")])

    def test_member_colors_select_each_legend_item_then_color_it(self):
        field = f"{self.DS}.[yr:OrderDate:ok]"
        results = {"get-categorical-color-encoding": {"categoricalColorEncoding": {"componentId": 8}},
                   "get-categorical-legends": {"categoricalLegends": [{
                       "legendNames": [field], "colorLegendItems": [{"text": "2016"}, {"text": "2017"}]}]}}
        status, operation, ran = self.run_route("member-colors", {"field": field, "reset": True, "colors": [
            {"member": "2017", "color": "#ff0000"}, {"index": 0, "color": "#00ff00"}]}, results)
        self.assertEqual(operation["state"], "SUCCEEDED", operation)
        self.assertEqual(ran[0], ("goto-sheet", {"Sheet": "Sheet 1"}))
        self.assertEqual(ran[-1], ("goto-sheet", {"Sheet": "Other"}))
        self.assertEqual([command for command, _ in ran[3:-1]], [
            "reset-categorical-color-map", "set-selected-legend-items", "set-categorical-legend-item-color",
            "set-selected-legend-items", "set-categorical-legend-item-color"])
        self.assertEqual(ran[4][1]["item-indices"], [1])
        self.assertEqual(ran[5][1]["color"], "#ff0000")
        self.assertEqual(ran[6][1]["item-indices"], [0])

    def test_member_colors_refuse_a_member_the_legend_lacks(self):
        field = f"{self.DS}.[none:Rep:nk]"
        results = {"get-categorical-color-encoding": {"categoricalColorEncoding": {"componentId": 4}},
                   "get-categorical-legends": {"categoricalLegends": [{
                       "legendNames": [field], "colorLegendItems": [{"text": "Jones"}]}]}}
        _, operation, ran = self.run_route("member-colors", {"field": field, "colors": [
            {"member": "Nobody", "color": "#ffffff"}]}, results)
        self.assertEqual(operation["state"], "FAILED")
        self.assertEqual([command for command, _ in ran], [
            "goto-sheet", "get-categorical-color-encoding", "get-categorical-legends", "goto-sheet",
        ])

    def test_bodies_are_checked_before_tableau_runs(self):
        for handler, body in (
                ("drop-field", {"field": "Sales", "shelf": "rows"}),
                ("drop-field", {"field": f"{self.DS}.[none:Market:nk]", "shelf": "encoding",
                                          "encoding": "color"}),
                ("drop-field", {"field": f"{self.DS}.[none:Market:nk]", "shelf": "rows",
                                          "encoding": "color"}),
                ("remove-field", {"field": f"{self.DS}.[none:Market:nk]", "shelf": "pages"}),
                ("move-field", {"shelf": "rows", "from": 0, "to": 1}),
                ("mark-type", {"markType": "hexbin", "pane": 0}),
                ("member-colors", {"field": f"{self.DS}.[none:Rep:nk]", "colors": [{"color": "#ffffff"}]}),
                ("member-colors", {"field": f"{self.DS}.[none:Rep:nk]", "colors": [
                    {"member": "Jones", "index": 1, "color": "#ffffff"}]}),
                ("member-colors", {"field": f"{self.DS}.[none:Rep:nk]", "colors": [
                    {"member": "Jones", "color": "red"}]})):
            status, _, ran = self.run_route(handler, body, {})
            self.assertEqual(status, 400, (handler, body))
            self.assertEqual(ran, [])



class NativeOperationsTest(ShelfCommandsTest):
    """The caption route and the command catalogue check every operation shares."""

    def test_caption_runs_the_rich_text_command_then_show_caption(self):
        _, operation, ran = self.run_route(
            "worksheet-caption", {"content": "<p>Hi</p>", "show": False}, {},
            workbook_document=self.worksheet_document("<caption><formatted-text><run>Hi</run></formatted-text></caption>"))
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertEqual(ran, [
            ("set-worksheet-caption-rich-text", {"worksheet": "Sheet 1", "rich-text-content": "<p>Hi</p>"}),
            ("show-caption", {"worksheet": "Sheet 1", "show-caption": False})])
        _, _, ran = self.run_route("worksheet-caption", {"content": None}, {})
        self.assertEqual(ran, [("reset-caption", {"worksheet": "Sheet 1"})])

    def test_caption_bodies_are_checked(self):
        for body in ({}, {"content": ""}, {"show": "yes"}, {"text": "x"}):
            status, _, ran = self.run_route("worksheet-caption", body, {})
            self.assertEqual((status, ran), (400, []), body)

    def test_title_runs_the_rich_text_command_and_toggles_only_a_changed_visibility(self):
        shown = {"value": True}
        _, operation, ran = self.run_route("worksheet-title", {"content": "<p>Hi</p>", "show": False}, {},
                                           title_shown=lambda name: shown["value"], workbook_document=self.worksheet_document(
                                               "<title><formatted-text><run>Hi</run></formatted-text></title>"))
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertEqual(ran, [
            ("goto-sheet", {"Sheet": "Sheet 1"}),
            ("set-worksheet-title-rich-text", {"worksheet": "Sheet 1", "rich-text-content": "<p>Hi</p>"}),
            ("183b455b0ac356c6", {}),  # Worksheet > Show Title action
            ("goto-sheet", {"Sheet": "Other"})])
        _, _, ran = self.run_route("worksheet-title", {"show": True}, {}, title_shown=lambda name: True)
        self.assertEqual([command for command, _ in ran], ["goto-sheet", "goto-sheet"])
        _, _, ran = self.run_route("worksheet-title", {"content": None}, {})
        self.assertEqual(ran, [("reset-title", {"worksheet": "Sheet 1"})])
        self.assertEqual(self.run_route("worksheet-title", {}, {})[0], 400)

    def test_plain_text_is_wrapped_as_escaped_editor_html(self):
        title = "<title><formatted-text><run>Q &amp; A &lt;1&gt;</run></formatted-text></title>"
        _, operation, ran = self.run_route(
            "worksheet-title", {"content": "Q & A <1>"}, {}, workbook_document=self.worksheet_document(title))
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertEqual(ran[0], ("set-worksheet-title-rich-text", {
            "worksheet": "Sheet 1", "rich-text-content": "<p>Q &amp; A &lt;1&gt;</p>"}))
        _, _, ran = self.run_route(
            "worksheet-caption", {"content": "a\nb"}, {}, workbook_document=self.worksheet_document(
                "<caption><formatted-text><run>a</run><run>b</run></formatted-text></caption>"))
        self.assertEqual(ran[0][1]["rich-text-content"], "<p>a</p><p>b</p>")

    def test_title_and_caption_fail_when_the_saved_text_lacks_the_request(self):
        for handler, tag in (("worksheet-title", "title"), ("worksheet-caption", "caption")):
            _, operation, _ = self.run_route(handler, {"content": "<p>Hello there</p>"}, {}, workbook_document=(
                self.worksheet_document(f"<{tag}><formatted-text/></{tag}>")))
            self.assertEqual(operation["state"], "FAILED", handler)
            self.assertIn("Hello there", operation["error"]["message"] if "error" in operation else str(operation))

    def test_mark_and_dashboard_text_fail_when_the_saved_text_lacks_the_request(self):
        pane = "<panes><pane id='0'><customized-label><formatted-text/></customized-label></pane></panes>"
        _, operation, ran = self.run_route("mark-label-text", {"content": "Sales", "pane": 0}, {},
                                           workbook_document=self.worksheet_document(pane))
        self.assertEqual(operation["state"], "FAILED")
        self.assertEqual(ran[0][1]["rich-text-content"], "<p>Sales</p>")
        pane = pane.replace("<formatted-text/>", "<formatted-text><run>Sales</run></formatted-text>")
        _, operation, _ = self.run_route("mark-label-text", {"content": "Sales", "pane": 0}, {},
                                         workbook_document=self.worksheet_document(pane))
        self.assertEqual(operation["state"], "SUCCEEDED")

    def test_cards_toggle_only_the_cards_whose_presence_differs(self):
        _, operation, ran = self.run_route(
            "worksheet-cards", {"rows": False, "marks": True, "caption": True}, {},
            window_card_list=lambda name: [("rows", None), ("marks", None), ("title", None)])
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertEqual([command for command, _ in ran],
                         ["goto-sheet", "183bb34a58c3fb17", "183b199e57f63941", "goto-sheet"])
        self.assertEqual(self.run_route("worksheet-cards", {}, {})[0], 400)
        self.assertEqual(self.run_route("worksheet-cards", {"legends": True}, {})[0], 400)
        self.assertEqual(self.run_route("worksheet-cards", {"rows": "no"}, {})[0], 400)

    def test_legends_false_hides_every_legend_card_of_the_sheet(self):
        _, operation, ran = self.run_route(
            "worksheet-cards", {"legends": False}, {},
            window_card_list=lambda name: [("marks", None), ("color", "[d].[none:Item:nk]"), ("size", "[d].[sum:T:qk]")])
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertEqual([parameters for command, parameters in ran if command == "show-hide-legend"], [
            {"worksheet": "Sheet 1", "legend-type": "color", "legend-names": ["[d].[none:Item:nk]"], "show-legend": False},
            {"worksheet": "Sheet 1", "legend-type": "size", "legend-names": ["[d].[sum:T:qk]"], "show-legend": False}])

    def test_axis_range_sets_the_end_then_the_start_and_repeats_until_both_read_back(self):
        from unittest import mock
        reads = iter([(0.0, 5.0), (0.0, 100.0)])  # the first read-back keeps the old end
        with mock.patch("tableau_native_ops.axis_range", side_effect=lambda *args: next(reads)), mock.patch(
                "tableau_api_bridge.LATE_DIALOG_WAIT", 0):
            _, operation, ran = self.run_route("axis-range", {"field": "[d].[sum:T:qk]", "min": 0, "max": 100}, {})
        self.assertEqual(operation["state"], "SUCCEEDED")
        commands = [(command, parameters.get("max-value") or parameters.get("min-value")) for command, parameters in ran
                    if command.startswith("set-axis-range")]
        self.assertEqual(commands, [("set-axis-range-end", "100"), ("set-axis-range-start", "0")] * 2)
        reads = iter([(None, None)] * 3)
        with mock.patch("tableau_native_ops.axis_range", side_effect=lambda *args: next(reads)), mock.patch(
                "tableau_api_bridge.LATE_DIALOG_WAIT", 0):
            _, operation, _ = self.run_route("axis-range", {"field": "[d].[sum:T:qk]", "max": 1.5}, {})
        self.assertEqual(operation["state"], "FAILED")
        self.assertEqual(self.run_route("axis-range", {"field": "[d].[sum:T:qk]"}, {})[0], 400)

    def test_worksheet_updates_toggle_only_when_needed_and_refresh_preserves_pause(self):
        from unittest import mock
        from tableau_desktop_ui import AUTO_UPDATE_WORKSHEET, RUN_UPDATE_WORKSHEET
        toggle = (AUTO_UPDATE_WORKSHEET, {"menu": "Auto Updates", "label": "Auto Update Worksheet"})
        refresh = (RUN_UPDATE_WORKSHEET, {"menu": "Run Update", "label": "Update Worksheet"})
        cases = (
            ("pause", (False, True, True), True, toggle),
            ("pause", (True, True), True, None),
            ("resume", (True, False, False), False, toggle),
            ("refresh", (True, True, True), True, refresh),
        )
        for action, states, expected, menu_action in cases:
            with self.subTest(action=action, states=states), mock.patch(
                    "tableau_native_ops.worksheet_updates_paused", side_effect=states):
                _, operation, ran = self.run_route("worksheet-updates", {"action": action}, {},
                                                   active_sheet=lambda: "Sheet 1")
                self.assertEqual(operation["result"], {"worksheet": "Sheet 1", "paused": expected})
                self.assertEqual(ran, [menu_action] if menu_action else [])
        _, operation, ran = self.run_route("worksheet-updates", {"action": "pause"}, {})
        self.assertEqual(operation["state"], "FAILED")
        self.assertIn("Activate 'Sheet 1'", operation["error"]["message"])
        self.assertEqual(ran, [])

    @staticmethod
    def worksheet_document(content):
        return lambda: (minidom.parseString(
            f'<workbook><worksheets><worksheet name="Sheet 1">{content}</worksheet></worksheets></workbook>'), {})

    def test_axis_title_verifies_the_title_of_the_requested_axis(self):
        from unittest import mock
        field = f"{self.DS}.[sum:Total:qk]"
        result = self.shelves("columns-shelf", (1, "[sum:Total:qk]", "invalid-encoding"))
        body = {"field": field, "axis": "columns", "title": ""}
        with mock.patch("tableau_api_bridge.LATE_DIALOG_WAIT", 0):
            _, operation, ran = self.run_route("axis-title", body, result, workbook_document=self.worksheet_document(
                f'<format attr="title" field="{field}" scope="rows" class="0" value="Old"/>'
                f'<format attr="title" field="{field}" scope="cols" class="0" value=""/>'))
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertIn(("set-axis-title", {"worksheet": "Sheet 1", "fn": field, "axis-orientation": "o-horiz",
                                         "duplicate-index": 0, "axis-title": ""}), ran)
        _, operation, ran = self.run_route("axis-title", {**body, "axis": "rows"}, result)
        self.assertEqual(operation["state"], "FAILED")
        self.assertFalse(any(command == "set-axis-title" for command, _ in ran))

    def test_axis_ticks_runs_fixed_state_before_spacing_and_checks_the_result(self):
        field = f"{self.DS}.[sum:Total:qk]"
        result = self.shelves("rows-shelf", (1, "[sum:Total:qk]", "invalid-encoding"))
        body = {"field": field, "mode": "fixed", "spacing": 0.1}
        encoding = f'<encoding attr="space" field="{field}" scope="rows" class="0" major-spacing="0.1"'
        _, operation, ran = self.run_route("axis-ticks", body, result,
                                           workbook_document=self.worksheet_document(encoding + "/>"))
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertEqual([(command, parameters.get("tick-mark-state") or parameters.get("tick-mark-spacing-data-value"))
                          for command, parameters in ran if command.startswith("set-major-tick-")], [
                              ("set-major-tick-mark-state", "ticks-manual"),
                              ("set-major-tick-mark-spacing", "0.1")])
        _, operation, _ = self.run_route("axis-ticks", body, result, workbook_document=self.worksheet_document(
            encoding + ' major-show="false"/>'))
        self.assertEqual(operation["state"], "FAILED")
        for spacing in (0, float("inf"), float("nan")):
            with self.subTest(spacing=spacing):
                self.assertEqual(self.run_route("axis-ticks", {**body, "spacing": spacing}, {})[0], 400)

    def test_field_sort_checks_the_stored_aggregation_and_dimension(self):
        field = f"{self.DS}.[none:Region:nk]"
        measure = f"{self.DS}.[Total]"
        body = {"field": field, "sortBy": "field", "direction": "desc", "sortField": measure,
                "aggregation": "average"}
        _, operation, ran = self.run_route("field-sort", body, {}, workbook_document=self.worksheet_document(
            f'<computed-sort column="{field}" direction="DESC" using="{self.DS}.[avg:Total:qk]"/>'))
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertEqual(ran, [("sort", {"worksheet": "Sheet 1", "global-field-name": field, "sort-by": "field",
                                        "sort-order": "desc", "sort-measure-name": measure, "aggregation": "average"})])
        _, operation, _ = self.run_route("field-sort", body, {}, workbook_document=self.worksheet_document(
            f'<computed-sort column="{field}" direction="DESC" using="{self.DS}.[sum:Total:qk]"/>'))
        self.assertEqual(operation["state"], "FAILED")
        self.assertEqual(self.run_route("field-sort", {**body, "sortBy": "alpha"}, {})[0], 400)

    def test_manual_sort_restores_the_measure_sort_after_member_validation_fails(self):
        field = f"{self.DS}.[none:Region:nk]"
        before = f'<computed-sort column="{field}" direction="DESC" using="{self.DS}.[avg:Total:qk]"/>'
        manual = (f'<manual-sort column="{field}"><dictionary><bucket>"West"</bucket>'
                  '<bucket>"East"</bucket></dictionary></manual-sort>')
        state = {"position": 5, "content": before}

        def start_sort(_):
            state.update(position=6, content=manual)

        def undo(parameters):
            self.assertEqual(parameters, {"undo-position": 5})
            state.update(position=5, content=before)

        _, operation, ran = self.run_route(
            "manual-sort", {"field": field, "members": ["Bogus"]},
            {"get-undo-position": lambda _: {"undoPosition": state["position"]}, "sort": start_sort, "undo": undo},
            workbook_document=lambda: self.worksheet_document(state["content"])())
        self.assertEqual(operation["state"], "FAILED")
        self.assertIn("not in the manual sort domain", operation["error"]["message"])
        self.assertNotIn("Rollback failed", operation["error"]["message"])
        self.assertEqual(state, {"position": 5, "content": before})
        self.assertEqual(ran[:2], [("get-undo-position", {}), ("goto-sheet", {"Sheet": "Sheet 1"})])
        self.assertIn(("goto-sheet", {"Sheet": "Other"}), ran)

    def test_manual_sort_restores_prior_member_order_after_a_later_move_fails(self):
        field = f"{self.DS}.[none:Region:nk]"
        before = ["Central", "East", "West"]
        state = {"position": 5, "order": before}

        def document():
            buckets = "".join(f'<bucket>"{member}"</bucket>' for member in state["order"])
            return self.worksheet_document(
                f'<manual-sort column="{field}"><dictionary>{buckets}</dictionary></manual-sort>')()

        def move(_):
            if state["position"] == 6:
                raise ValueError("Tableau rejected the second move")
            state.update(position=6, order=["West", "Central", "East"])

        def undo(parameters):
            self.assertEqual(parameters, {"undo-position": 5})
            state.update(position=5, order=before)

        _, operation, ran = self.run_route(
            "manual-sort", {"field": field, "members": ["West", "East"]},
            {"get-undo-position": lambda _: {"undoPosition": state["position"]},
             "manual-sort-reorder-legend-item": move, "undo": undo}, workbook_document=document)
        self.assertEqual(operation["state"], "FAILED")
        self.assertIn("Tableau rejected the second move", operation["error"]["message"])
        self.assertNotIn("Rollback failed", operation["error"]["message"])
        self.assertEqual(state, {"position": 5, "order": before})
        self.assertEqual(sum(command == "manual-sort-reorder-legend-item" for command, _ in ran), 2)

    def test_forecast_requires_generated_values_and_restores_the_undo_position(self):
        before = {"position": 5, "content": "", "sheet": "Other"}
        state = before.copy()

        def activate(parameters):
            state.update(position=state["position"] + 1, sheet=parameters["Sheet"])

        def enable(_):
            self.assertEqual(state["sheet"], "Sheet 1")
            state.update(position=state["position"] + 1, content='<forecast-specification enabled="true"/>')

        def undo(parameters):
            self.assertEqual(parameters, {"undo-position": 5})
            state.update(before)

        results = {"get-undo-position": lambda _: {"undoPosition": state["position"]},
                   "goto-sheet": activate, "forecast-toggle": enable, "undo": undo}
        document = lambda: self.worksheet_document(state["content"])()
        _, operation, ran = self.run_route("forecast", {"enabled": True}, results, workbook_document=document,
                                            active_sheet=lambda: state["sheet"])
        self.assertEqual(operation["state"], "FAILED")
        self.assertIn("generated no forecast values", operation["error"]["message"])
        self.assertNotIn("Rollback failed", operation["error"]["message"])
        self.assertEqual(state, before)
        self.assertIn(("forecast-toggle", {}), ran)

    def test_forecast_accepts_an_existing_value_field_without_toggling(self):
        stored = '<forecast-specification enabled="true"/><column-instance forecast-column-type="forecast-value"/>'
        _, operation, ran = self.run_route("forecast", {"enabled": True},
                                            {"get-undo-position": {"undoPosition": 5}},
                                            workbook_document=self.worksheet_document(stored))
        self.assertEqual(operation["result"], {"worksheet": "Sheet 1", "enabled": True})
        self.assertNotIn(("forecast-toggle", {}), ran)

    def test_duplicate_keeps_the_active_sheet_and_returns_the_copy(self):
        _, operation, ran = self.run_route("duplicate-sheet", {}, {"duplicate-sheet": {"newSheet": "Sheet 1 (2)"}})
        self.assertEqual(operation["result"], {"sheet": "Sheet 1 (2)"})
        self.assertEqual(ran, [("duplicate-sheet", {"sheet-pm": {"sheetName": "Sheet 1"}, "activate-new": False})])

    def test_delete_sheet_runs_delete_sheet_on_the_named_sheet(self):
        _, operation, ran = self.run_route("delete-sheet", {}, {"delete-sheet": {}})
        self.assertEqual(operation["result"], {"deleted": "Sheet 1"})
        self.assertEqual(ran, [("delete-sheet", {"sheet": "Sheet 1"})])

    def test_sheet_order_moves_each_tab_to_its_slot(self):
        from tableau_native_ops import sheet_order_plan
        tabs = [("A", False), ("B", False), ("H", True), ("C", False), ("D", False)]
        self.assertEqual(sheet_order_plan(tabs, ["D", "A", "B", "C"]), [(4, 0), (3, 2)])
        self.assertEqual(sheet_order_plan(tabs, ["A", "B", "C", "D"]), [])
        self.assertEqual(sheet_order_plan(tabs, ["C", "B", "A", "D"]), [(3, 0), (2, 1), (3, 2)])
        _, operation, ran = self.run_route(
            "sheet-order", {"sheets": ["B", "A"]}, {}, sheet_tabs=lambda: [("A", False), ("H", True), ("B", False)])
        self.assertEqual(ran, [("reorder-sheets", {"sheet-tab-positions": [2], "position-to-insert-tabs-at": 0}),
                               ("reorder-sheets", {"sheet-tab-positions": [2], "position-to-insert-tabs-at": 1})])
        self.assertIn("tab order is", operation["error"]["message"])  # the stub's order never changes
        self.assertEqual(self.run_route("sheet-order", {"sheets": ["B", "B"]}, {})[0], 400)

    def test_workbook_locale_runs_set_workbook_locale_for_a_known_code(self):
        options = {"get-locale-options": {"localeOptions": ["de_DE", "en_US"]}}
        _, operation, ran = self.run_route("workbook-locale", {"locale": "en_US"}, options, workbook_locale=lambda: "en_US")
        self.assertEqual(operation["result"], {"locale": "en_US"})
        self.assertEqual(ran, [("get-locale-options", {}), ("set-workbook-locale", {"locale": "en_US"})])
        _, operation, ran = self.run_route("workbook-locale", {"locale": "xx_XX"}, options, workbook_locale=lambda: "")
        self.assertEqual(operation["state"], "FAILED")
        self.assertIn("xx_XX is not a workbook locale", operation["error"]["message"])
        self.assertEqual(self.run_route("workbook-locale", {}, options)[0], 400)

    def test_workbook_locale_keep_existing_leaves_a_workbook_that_has_one(self):
        keep = {"locale": "en_US", "keepExisting": True}
        _, operation, ran = self.run_route("workbook-locale", keep, {}, workbook_locale=lambda: "de_DE")
        self.assertEqual((ran, operation["result"]), ([], {"locale": "de_DE"}))
        options = {"get-locale-options": {"localeOptions": ["en_US"]}}
        _, _, ran = self.run_route("workbook-locale", keep, options, workbook_locale=lambda: "")
        self.assertEqual(ran[-1], ("set-workbook-locale", {"locale": "en_US"}))

    def test_change_pill_picks_the_shelf_item_and_checks_the_result(self):
        before = self.shelves("rows-shelf", (7, "[sum:Sales:qk]", "invalid-encoding"))
        status, operation, ran = self.run_route(
            "change-pill", {"field": f"{self.DS}.[sum:Sales:qk]", "shelf": "rows", "aggregation": "average"}, before)
        self.assertEqual(operation["state"], "FAILED")  # the shelves did not change
        self.assertIn("did not apply change-aggregation", operation["error"]["message"])
        self.assertEqual(ran[1], ("get-shelves", {"visual-id": {"worksheet": "Sheet 1", "dashboard": ""}}))
        self.assertEqual(ran[2], ("change-aggregation", {
            "aggregation": "average", "shelf-selection-model": {"shelfType": "rows-shelf", "shelfPosIndices": [0]}}))
        for body in ({"field": f"{self.DS}.[sum:Sales:qk]", "shelf": "rows"},
                     {"field": f"{self.DS}.[sum:Sales:qk]", "shelf": "rows", "aggregation": "mean"}):
            self.assertEqual(self.run_route("change-pill", body, before)[0], 400)

    def test_a_parameter_the_catalogue_rejects_stops_before_tableau_runs(self):
        from tableau_native_ops import command_problem
        self.assertIsNone(command_problem("show-caption", {"worksheet": "S", "show-caption": True}))
        self.assertIn("needs show-caption", command_problem("show-caption", {"worksheet": "S"}))
        self.assertIn("exactly one of", command_problem("show-caption", {"show-caption": True}))
        self.assertIn("exactly one of", command_problem(
            "show-caption", {"worksheet": "S", "worksheet-pm": {}, "show-caption": True}))
        self.assertIn("has no parameter wrong", command_problem("show-caption", {"wrong": 1}))
        self.assertIn("must be a bool", command_problem("show-caption", {"worksheet": "S", "show-caption": "y"}))
        self.assertIn("non-negative", command_problem(
            "reorder-sheets", {"sheet-tab-positions": [1], "position-to-insert-tabs-at": -1}))
        self.assertIsNone(command_problem("drop-on-shelf", {"anything": 1}))

    PILL = '[none:Rep:nk]'

    def pill_menu_results(self, checked=True):
        command = 'tabdoc:show-header shelf-item-id="1"'
        return command, {**self.shelves("columns-shelf", (1, self.PILL, "invalid-encoding")),
                         "build-shelf-item-context-menu": {"commands": {"commandItems": [
                             {"commandsType": "separator"},
                             {"commandsType": "item", "name": "Show Header", "isChecked": checked, "command": command}]}}}

    def test_pill_menu_runs_show_header_by_the_id_of_the_menu_item(self):
        command, results = self.pill_menu_results()
        body = {"shelf": "columns", "field": f"{self.DS}.{self.PILL}", "item": "Show Header", "checked": False}
        _, operation, ran = self.run_route("pill-menu", body, results, menu=[("Show Header", command, "abc123")])
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertEqual(ran, [
            ("goto-sheet", {"Sheet": "Sheet 1"}), ("get-shelves", {"visual-id": {"worksheet": "Sheet 1", "dashboard": ""}}),
            ("build-shelf-item-context-menu", {"shelf-item-id": 1, "shelf-type": "columns-shelf", "pane-spec": 0}),
            ("abc123", {"shelf-item-id": 1}), ("goto-sheet", {"Sheet": "Other"})])

    def test_parameter_card_runs_a_menu_item_by_its_registry_id(self):
        parameter = "[Parameters].[Parameter 1]"
        command = f'tabdoc:set-parameter-ctrl-display-mode global-field-name="{parameter}" param-display-mode="type_in"'
        results = {"get-parameter-control-menu": {"commands": {"commandItems": [
            {"commandsType": "item", "name": "Single Value (slider)", "isChecked": True,
             "command": command.replace("type_in", "slider")},
            {"commandsType": "item", "name": "Type In", "command": command}]}}}
        body = {"parameter": parameter, "item": "Type In"}
        _, operation, ran = self.run_route("parameter-card", body, results, menu=[("Type In", command, "id42")])
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertEqual(ran, [
            ("goto-sheet", {"Sheet": "Sheet 1"}),
            ("get-parameter-control-menu", {"global-field-name": parameter, "sheet": "Sheet 1"}),
            ("id42", {"global-field-name": parameter, "param-display-mode": "type_in"}), ("goto-sheet", {"Sheet": "Other"})])
        _, operation, ran = self.run_route("parameter-card", {**body, "item": "Missing"}, results)
        self.assertEqual(operation["state"], "FAILED")

    def test_pill_menu_addresses_one_pill_of_a_marks_card_encoding(self):
        command = 'tabdoc:show-header shelf-item-id="1"'
        results = {**self.shelves("encoding-shelf", (3, self.PILL, "text-encoding")),
                   "build-shelf-item-context-menu": {"commands": {"commandItems": [
                       {"commandsType": "item", "name": "Show Header", "command": command}]}}}
        body = {"shelf": "encoding", "encoding": "text", "pane": 2, "field": f"{self.DS}.{self.PILL}",
                "item": "Show Header"}
        _, operation, ran = self.run_route("pill-menu", body, results, menu=[("Show Header", command, "abc123")])
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertIn(("set-active-layer", {"worksheet": "Sheet 1", "pane-spec": 2}), ran)
        self.assertIn(("build-shelf-item-context-menu",
                       {"shelf-item-id": 3, "shelf-type": "encoding-shelf", "pane-spec": 2}), ran)
        self.assertEqual(self.run_route("pill-menu", {**body, "pane": None}, results)[0], 400)

    def test_table_calc_edits_one_pill_through_the_dialog_commands(self):
        results = self.shelves("columns-shelf", (1, "[sum:Total:qk]", "invalid-encoding"))
        body = {"shelf": "columns", "field": f"{self.DS}.[sum:Total:qk]", "calculation": "rank",
                "rankType": "dense", "sortOrder": "asc", "computeUsing": "field",
                "dimensions": [f"{self.DS}.[none:Region:nk]"]}
        status, operation, ran = self.run_route("table-calc", body, results)
        self.assertEqual((status, operation["state"]), (200, "SUCCEEDED"))
        sheet = {"worksheet": "Sheet 1", "calc-nesting-level": "primary"}
        self.assertEqual(ran[2:], [
            ("table-calc-edit", {"worksheet": "Sheet 1", "pane-spec": 0, "shelf-selection-model": {
                "shelfType": "columns-shelf", "shelfPosIndices": [0]}}),
            ("table-calc-change-type", {**sheet, "table-calc-type": "rank"}),
            ("table-calc-set-ordering-type", {**sheet, "ordering-type": "field"}),
            ("table-calc-set-addressing-fields", {**sheet, "field-vector": [f"{self.DS}.[none:Region:nk]"]}),
            ("table-calc-set-rank-type", {**sheet, "rank-type": "rank-type-dense"}),
            ("table-calc-set-rank-sort-direction", {**sheet, "sort-order": "asc"}),
            ("table-calc-close", {"worksheet": "Sheet 1"}),
            ("get-shelves", {"visual-id": {"worksheet": "Sheet 1", "dashboard": ""}}),
            ("goto-sheet", {"Sheet": "Other"})])
        for bad in ({"computeUsing": "rows"}, {"calculation": "none"},
                    {"shelf": "encoding"}, {"calculation": "median"}):
            self.assertEqual(self.run_route("table-calc", {**body, **bad}, results)[0], 400)

    def test_table_calc_secondary_is_switched_on_only_when_missing(self):
        results = {**self.shelves("columns-shelf", (1, "[cum:sum:Total:qk]", "invalid-encoding")),
                   "table-calc-get-compound-pres-model": {"compoundTableCalculationPresModel": {
                       "tableCalculationPresModels": [{}]}}}
        body = {"shelf": "columns", "field": f"{self.DS}.[cum:sum:Total:qk]", "level": "secondary",
                "calculation": "pct-total"}
        _, _, ran = self.run_route("table-calc", body, results)
        names = [command for command, _ in ran]
        self.assertIn("table-calc-toggle-secondary-calc", names)
        self.assertEqual(ran[names.index("table-calc-change-type")][1]["calc-nesting-level"], "secondary")
        results["table-calc-get-compound-pres-model"]["compoundTableCalculationPresModel"][
            "tableCalculationPresModels"] = [{}, {}]
        _, _, ran = self.run_route("table-calc", body, results)
        self.assertNotIn("table-calc-toggle-secondary-calc", [command for command, _ in ran])

    def test_calculated_field_validates_the_formula_before_it_is_saved(self):
        from xml.dom import minidom
        body = {"datasource": "Orders", "caption": "Band", "formula": "MAX([Total])"}
        document = lambda: (minidom.parseString(
            "<workbook><datasources><datasource name='ds1'><column caption='Band' datatype='real' name='[Calc_1]' "
            "role='measure'><calculation formula='MAX([Total])'/></column></datasource></datasources></workbook>"), {})
        attributes = {"datasource_names": lambda: {"ds1": "Orders"}, "workbook_document": document}
        bad = {"get-calc-details-pres-model-for-formula": {"userCalculationDetails": {"errorMsgs": ["Syntax error"]}}}
        _, operation, ran = self.run_route("calculated-field", body, bad, **attributes)
        self.assertIn("formula is invalid: Syntax error", operation["error"]["message"])
        self.assertNotIn("apply-calculation-for-create-or-update", [command for command, _ in ran])
        good = {"get-calc-details-pres-model-for-formula": {"userCalculationDetails": {"errorMsgs": []}}}
        _, operation, ran = self.run_route("calculated-field", body, good, **attributes)
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertEqual(ran[-1], ("apply-calculation-for-create-or-update", {
            "datasource": "ds1", "calculation-formula": "MAX([Total])", "calculation-caption": "Band",
            "aa-side-pane-notification-type": "none"}))
        self.assertEqual(operation["result"]["name"], "[Calc_1]")

    def test_set_is_empty_or_made_from_the_selected_marks_of_the_members(self):
        attributes = {"datasource_names": lambda: {"ds1": "Orders"}}
        _, operation, ran = self.run_route("set", {"field": "[ds1].[none:Region:nk]"}, {}, **attributes)
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertEqual(ran, [("create-set", {"fn": "[ds1].[Region]"})])
        _, operation, ran = self.run_route(
            "set", {"field": "[ds1].[none:Region:nk]", "members": ["East"]}, {}, **attributes)
        self.assertEqual([command for command, _ in ran],
                         ["goto-sheet", "select-by-value", "create-fixed-set", "clear-selected-marks", "goto-sheet"])
        self.assertEqual(ran[1][1]["dimension-value-selection-models"],
                         [{"qualified-field-caption": "[Orders].[Region]", "select-values": ["East"]}])

    def test_pill_menu_runs_nothing_when_the_item_is_already_in_the_state(self):
        command, results = self.pill_menu_results()
        body = {"shelf": "columns", "field": f"{self.DS}.{self.PILL}", "item": "show header", "checked": True}
        _, operation, ran = self.run_route("pill-menu", body, results, menu=[("Show Header", command, "abc123")])
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertNotIn("abc123", [command for command, _ in ran])

    def test_pill_menu_names_what_the_menu_offers_when_the_item_or_the_pill_is_missing(self):
        command, results = self.pill_menu_results()
        _, operation, _ = self.run_route("pill-menu", {
            "shelf": "columns", "field": f"{self.DS}.{self.PILL}", "item": "Bold"}, results)
        self.assertIn("offers ['Show Header']", operation["error"]["message"])
        _, operation, _ = self.run_route("pill-menu", {
            "shelf": "rows", "field": f"{self.DS}.{self.PILL}", "item": "Show Header"}, results)
        self.assertIn("is not on that shelf", operation["error"]["message"])

    def test_menu_command_text_becomes_typed_parameters(self):
        from tableau_native_ops import parse_menu_command
        self.assertEqual(parse_menu_command('tabdoc:show-header shelf-item-id="1"'),
                         ("tabdoc", "show-header", {"shelf-item-id": 1}))
        self.assertEqual(parse_menu_command(
            'tabdoc:change-aggregation aggregation="min" shelf-selection-model={"shelf-type": "columns-shelf",'
            '"shelf-pos-indices":[0]} field-vector=["[a].[b]"]'),
            ("tabdoc", "change-aggregation", {"aggregation": "min", "field-vector": ["[a].[b]"],
                                              "shelf-selection-model": {"shelf-type": "columns-shelf",
                                                                        "shelf-pos-indices": [0]}}))

    def test_style_takes_bool_attributes_gridlines_and_field_labels(self):
        formats = [
            {"contexts": [{"element": "elementGridline", "scope": "fsRows"}], "attribute": "saLineVisibility",
             "type": "enum", "value": "off"},
            {"contexts": [{"element": "elementWorksheet", "scope": "fsColumns"}],
             "attribute": "saDisplayFieldLabels", "type": "bool", "value": False}]
        _, operation, ran = self.run_route("worksheet-style", {"formats": formats}, {})
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertEqual([command for command, _ in ran], ["set-sheet-style-enum", "set-sheet-style-bool"])
        self.assertIs(ran[1][1]["bool"], False)
        formats[1]["value"] = "false"
        status, _, ran = self.run_route("worksheet-style", {"formats": formats}, {})
        self.assertEqual((status, ran), (400, []))

    def test_categorical_palette_takes_the_dialog_component_and_releases_it(self):
        encoding = {"get-categorical-color-encoding": {"categoricalColorEncoding": {
            "componentId": 2, "colorPalettes": [{"colorPaletteId": "color_blind_10_0"}]}}}
        field = f"{self.DS}.[none:Rep:nk]"
        _, operation, ran = self.run_route("categorical-palette", {"field": field, "palette": "color_blind_10_0"}, encoding)
        self.assertEqual(operation["state"], "SUCCEEDED")
        self.assertEqual([command for command, _ in ran],
                         ["get-categorical-color-encoding", "assign-categorical-color-palette", "release-component"])
        self.assertEqual(ran[1][1]["component-id"], 2)
        self.assertEqual(ran[2][1], {"component-id": 2})
        _, operation, ran = self.run_route("categorical-palette", {"field": field, "palette": "nope"}, encoding)
        self.assertEqual(operation["state"], "FAILED")
        self.assertEqual([command for command, _ in ran], ["get-categorical-color-encoding"])

    def test_annotation_selects_a_mark_creates_and_sets_the_rich_text(self):
        results = {"get-selection-info": {"selectionList": [{"selectionType": "tuples", "objectIds": [11, 12]}]},
                   "get-annotations": {"annotationList": [{"annotationId": 4}]}}
        body = {"kind": "point", "x": 600, "y": 500, "text": "A &lt;Rep&gt;",
                "markField": "[Orders].[Rep]", "markValue": "Andrews"}
        _, operation, ran = self.run_route("annotation", body, results)
        self.assertEqual(operation["state"], "FAILED")  # the stub never gains an annotation
        create = next(parameters for command, parameters in ran if command == "create-annotation")
        self.assertEqual(create["selection-list"], [{"selectionType": "tuples", "objectIds": [11]}])
        self.assertEqual(create["annotate-enum"], "point")
        self.assertEqual(self.run_route("annotation", {**body, "kind": "line"}, results)[0], 400)


class FilterAndSortCommandsTest(TestCase):
    FIELD = "[ds].[none:Region:nk]"

    class Session:
        """A worksheet whose manual sort order moves as manual-sort-reorder-legend-item says."""

        def __init__(self, order):
            self.order = order

        def settle_render(self):
            pass

        def workbook_document(self):
            buckets = "".join(f"<bucket>&quot;{member}&quot;</bucket>" for member in self.order or [])
            # (an unsorted worksheet has no manual-sort element)
            manual = (f'<manual-sort column="[ds].[none:Region:nk]"><dictionary>{buckets}</dictionary></manual-sort>'
                      if self.order is not None else "")
            return minidom.parseString(
                f'<workbook><worksheets><worksheet name="Sheet 1"><table><view>{manual}</view></table>'
                f'</worksheet></worksheets></workbook>'), {}

        def shelf_items(self, name, shelf):
            return [{"shelfItemId": 7, "fn": FilterAndSortCommandsTest.FIELD,
                     "encodingTypePresModel": {"encodingType": "invalid-encoding"}}] if shelf == "filter-shelf" else []

    def drive(self, session, generator):
        steps = []
        for command, parameters in generator:
            steps.append((command, parameters))
            if command == "sort":
                session.order = ["Central", "East", "West"]
            elif command == "manual-sort-reorder-legend-item":
                start, end = parameters["sort-range-value-start"], parameters["sort-range-value-end"]
                session.order.insert(end, session.order.pop(start))
        return steps

    def test_manual_sort_starts_the_sort_then_moves_members_into_the_wanted_order(self):
        from tableau_native_ops import manual_sort_commands
        session = self.Session(None)
        steps = self.drive(session, manual_sort_commands(
            session, "Sheet 1", {"field": self.FIELD, "members": ["West", "Central", "East"]}))
        self.assertEqual([command for command, _ in steps],
                         ["sort", "manual-sort-reorder-legend-item"])
        self.assertEqual(steps[0][1]["sort-by"], "manual")
        self.assertEqual(session.order, ["West", "Central", "East"])

    def test_manual_sort_keeps_left_out_members_after_the_named_ones_and_moves_nothing_when_in_order(self):
        from tableau_native_ops import manual_sort_commands
        session = self.Session(["Central", "East", "West"])
        steps = self.drive(session, manual_sort_commands(
            session, "Sheet 1", {"field": self.FIELD, "members": ["Central", "East"]}))
        self.assertEqual(steps, [])
        steps = self.drive(session, manual_sort_commands(session, "Sheet 1", {"field": self.FIELD, "members": ["West"]}))
        self.assertEqual(session.order, ["West", "Central", "East"])

    def test_manual_sort_refuses_a_member_the_field_does_not_have(self):
        from tableau_native_ops import manual_sort_commands
        session = self.Session(["Central", "East", "West"])
        with self.assertRaisesRegex(ValueError, r"Members \['North'\] are not in the manual sort domain"):
            self.drive(session, manual_sort_commands(session, "Sheet 1", {"field": self.FIELD, "members": ["North"]}))

    def test_manual_sort_uses_live_indices_when_tableau_moves_other_members_too(self):
        from tableau_native_ops import manual_sort_commands
        session = self.Session(["Central", "East", "West"])
        commands = manual_sort_commands(session, "Sheet 1", {"field": self.FIELD, "members": ["West", "East"]})
        _, first = next(commands)
        self.assertEqual((first["sort-range-value-start"], first["sort-range-value-end"]), (2, 0))
        session.order = ["West", "East", "Central"]
        self.assertEqual(list(commands), [])

    def test_remove_filter_drags_the_pill_off_the_filters_shelf(self):
        from tableau_native_ops import remove_filter_commands
        (command, parameters), = list(remove_filter_commands(self.Session(None), "Sheet 1", {"field": self.FIELD}))
        self.assertEqual(command, "drop-nowhere")
        self.assertEqual(parameters["shelf-drag-source-position"]["shelfType"], "filter-shelf")
        self.assertEqual(parameters["shelf-selection"], [7])
        with self.assertRaisesRegex(ValueError, "not on the Filters shelf"):
            list(remove_filter_commands(self.Session(None), "Sheet 1", {"field": "[ds].[none:Other:nk]"}))


class PageSetupCommandsTest(TestCase):
    def test_page_setup_maps_only_requested_settings_to_native_buttons(self):
        from tableau_native_ops import NATIVE_OPERATIONS, page_setup_controls
        operation = NATIVE_OPERATIONS["worksheet-page-setup"]
        body = {"showTitle": False, "pageOrientationOption": "landscape", "pageLegendLayout": "bottom-vertical"}
        self.assertIsNone(operation.problem(body))
        self.assertEqual(page_setup_controls(body), {
            "checkTitle": False, "radioLandscape": True, "radioLegendBV": True})
        self.assertIn("Page Setup", operation.problem({}))
        self.assertIn("pageOrientationOption", operation.problem({"pageOrientationOption": "invalid"}))


class CategoricalFilterCommandsTest(TestCase):
    FIELD = "[ds].[none:Region:nk]"

    class Session:
        def __init__(self, filter_xml="", preview_error=False):
            self.filter_xml, self.preview_error = filter_xml, preview_error
            self.context = False
            self.aliases = {}
            self.ran = []

        def command_result(self, command, parameters):
            self.ran.append((command, parameters))
            if command == "get-filter-field-aggregations":
                return {"filterFieldInfo": {"isQuantitative": True}}
            if self.preview_error:
                return {"parameterError": "invalid-filter-values", "invalidValues": ["Bogus"]}
            return {"fn": CategoricalFilterCommandsTest.FIELD}

        def workbook_document(self):
            context = ' context="true"' if self.context else ''
            aliases = "".join(f"<alias key='&quot;{key}&quot;' value='{value}'/>" for key, value in self.aliases.items())
            return minidom.parseString(
                f'<workbook xmlns:user="http://www.tableausoftware.com/xml/user"><datasources><datasource name="ds">'
                f'<column name="[Region]"><aliases>{aliases}</aliases></column></datasource></datasources>'
                f'<worksheet name="Sales">'
                f'<filter class="categorical" column="{CategoricalFilterCommandsTest.FIELD}"{context}>'
                f'{self.filter_xml}</filter></worksheet></workbook>'), {}

    def test_invalid_members_are_rejected_before_commit(self):
        from tableau_native_ops import categorical_members_commands
        session = self.Session(preview_error=True)
        with self.assertRaisesRegex(ValueError, "invalid-filter-values.*Bogus"):
            list(categorical_members_commands(session, "Sales", {"field": self.FIELD, "members": ["East", "Bogus"]}))
        self.assertEqual(len(session.ran), 1)
        self.assertIs(session.ran[0][1]["auto-commit"], False)

    def test_categorical_readback_requires_the_expected_members(self):
        from tableau_native_ops import categorical_members_result
        session = self.Session('<groupfilter user:ui-marker="enumerate" user:ui-enumeration="inclusive" '
                               'function="member" member="&quot;East&quot;"/>')
        outputs = [{"fn": self.FIELD}]
        result = categorical_members_result(session, "Sales", {"field": self.FIELD, "members": ["East"]}, outputs)
        self.assertEqual(result["members"], ["East"])
        with self.assertRaisesRegex(ValueError, "expected inclusive"):
            categorical_members_result(session, "Sales", {"field": self.FIELD, "members": ["West"]}, outputs)

    def test_readback_unescapes_stored_members(self):
        from tableau_native_ops import categorical_members_result
        session = self.Session('<groupfilter user:ui-marker="enumerate" user:ui-enumeration="inclusive" '
                               r'function="member" member="&quot;3P\% leaders | 3P\%&quot;"/>'
                               r'<groupfilter function="member" member="&quot;a\\b&quot;"/>')
        members = ["3P% leaders | 3P%", r"a\b"]
        result = categorical_members_result(session, "Sales", {"field": self.FIELD, "members": members},
                                            [{"fn": self.FIELD}])
        self.assertEqual(result["members"], sorted(members))

    def test_readback_maps_aliases_to_stored_members(self):
        from tableau_native_ops import categorical_members_result
        session = self.Session('<groupfilter user:ui-marker="enumerate" user:ui-enumeration="inclusive" '
                               r'function="member" member="&quot;3P\% leaders&quot;"/>')
        session.aliases = {r"3P\% leaders": "3P: 3P%"}
        result = categorical_members_result(session, "Sales", {"field": self.FIELD, "members": ["3P: 3P%"]},
                                            [{"fn": self.FIELD}])
        self.assertEqual(result["members"], ["3P% leaders"])

    def test_top_uses_an_empty_delta_and_checks_the_measure_expression(self):
        from tableau_native_ops import top_filter_commands, top_filter_result
        session = self.Session('<groupfilter user:ui-marker="enumerate" user:ui-enumeration="exclusive"/>')
        body = {"field": self.FIELD, "count": 2, "measure": "[Total]", "direction": "bottom"}
        (command, parameters), = top_filter_commands(session, "Sales", body)
        self.assertEqual(command, "categorical-filter")
        self.assertEqual(parameters["filter-update-type"], "filter-delta")
        self.assertEqual((parameters["filter-add"], parameters["filter-remove"]), ([], []))
        session.filter_xml += ('<groupfilter function="end" count="2" end="bottom">'
                               '<groupfilter function="order" expression="SUM([Total])"/></groupfilter>')
        outputs = [{"fn": self.FIELD}]
        self.assertEqual(top_filter_result(session, "Sales", body, outputs)["direction"], "bottom")
        with self.assertRaisesRegex(ValueError, "did not store"):
            top_filter_result(session, "Sales", {**body, "aggregation": "average"}, outputs)

    def test_condition_uses_the_numeric_encoding_and_checks_the_expression(self):
        from tableau_native_ops import condition_filter_commands, condition_filter_result
        session = self.Session()
        body = {"field": self.FIELD, "measure": "[Total]", "comparison": ">", "value": 1000}
        (_, parameters), = condition_filter_commands(session, "Sales", body)
        self.assertEqual(parameters["categorical-filter-condition-update"], {
            "filterConditionType": "by-field", "fn": "[Total]", "aggregation": "sum",
            "expressionOp": "op-greater", "dataValue": "r:4:0:1000"})
        session.filter_xml = ('<groupfilter function="filter" user:ui-marker="filter-by" '
                              'user:ui-filter-by-field="true" expression="SUM([Total]) &gt; 1000."/>')
        outputs = [{"fn": self.FIELD}]
        self.assertEqual(condition_filter_result(session, "Sales", body, outputs)["expression"], "SUM([Total]) > 1000.")
        with self.assertRaisesRegex(ValueError, "expected SUM"):
            condition_filter_result(session, "Sales", {**body, "value": 1001}, outputs)

    def test_wildcard_retry_avoids_the_duplicate_native_command(self):
        from tableau_native_ops import wildcard_filter_commands, wildcard_filter_result
        session = self.Session('<groupfilter function="filter" user:ui-enumeration="exclusive" '
                               'user:ui-pattern_text="Pen" user:ui-pattern_type="starts-with"/>')
        body = {"field": self.FIELD, "pattern": "Pen", "match": "starts-with", "exclude": True}
        self.assertEqual(list(wildcard_filter_commands(session, "Sales", body)), [])
        self.assertTrue(wildcard_filter_result(session, "Sales", body, [])["exclude"])
        (command, parameters), = wildcard_filter_commands(session, "Sales", {"field": self.FIELD, "pattern": None})
        self.assertEqual(command, "set-categorical-filter")
        self.assertTrue(parameters["categorical-filter-pattern-update"]["useAllWhenPatternEmpty"])

    def test_wildcard_change_cannot_drop_an_existing_condition_or_limit(self):
        from tableau_native_ops import wildcard_filter_commands
        for rule in ('<groupfilter function="end" count="1"/>',
                     '<groupfilter function="filter" user:ui-marker="filter-by"/>'):
            with self.subTest(rule=rule):
                session = self.Session(rule)
                with self.assertRaisesRegex(ValueError, "Tableau resets those settings"):
                    list(wildcard_filter_commands(session, "Sales", {"field": self.FIELD, "pattern": "Pen"}))
                self.assertEqual(session.ran, [])

    def test_filter_context_readback_checks_the_saved_attribute(self):
        from tableau_native_ops import filter_context_commands, filter_context_result
        session = self.Session()
        self.assertEqual(list(filter_context_commands(session, "Sales", {"field": self.FIELD, "enabled": False})), [])
        with self.assertRaisesRegex(ValueError, "did not set context"):
            filter_context_result(session, "Sales", {"field": self.FIELD, "enabled": True}, [])
        session.context = True
        self.assertTrue(filter_context_result(session, "Sales", {"field": self.FIELD, "enabled": True}, [])["enabled"])


class QuantitativeFilterCommandsTest(TestCase):
    FIELD = "[ds].[none:Total:qk]"

    class Session:
        def __init__(self, filtered, present=True):
            self.filtered, self.present, self.ran = filtered, present, []

        def workbook_document(self):
            instance = '<column-instance name="[none:Total:qk]"/>' if self.present else ""
            return minidom.parseString(
                f'<workbook><worksheets><worksheet name="Sheet 1"><table><view>{instance}</view></table>'
                f'</worksheet></worksheets></workbook>'), {}

        def shelf_items(self, name, shelf):
            on_shelf = self.filtered if shelf == "filter-shelf" else not self.present
            return [{"shelfItemId": 1, "fn": QuantitativeFilterCommandsTest.FIELD,
                     "encodingTypePresModel": {"encodingType": "level-of-detail-encoding" if shelf != "filter-shelf"
                                               else "invalid-encoding"}}] if on_shelf else []

        def command_result(self, command, parameters):
            self.ran.append(command)
            return {"quantitativeFilter": {"filterStoreId": 4}, "relativeDateFilter": {"filterStoreId": 4}}

    def steps(self, generator):
        return [(command, parameters) for command, parameters in generator]

    def test_range_filter_creates_the_filter_then_loads_the_store_and_hides_the_card(self):
        from tableau_native_ops import range_filter_commands
        session = self.Session(False)
        steps = self.steps(range_filter_commands(session, "Sheet 1", {"field": self.FIELD, "min": 100, "max": None}))
        self.assertEqual([command for command, _ in steps],
                         ["show-quickfilter-doc", "apply-quantitative-filter-dialog", "hide-quickfilter-doc"])
        self.assertEqual(session.ran, ["create-quantitative-filter-store", "load-quantitative-filter-range"])
        self.assertEqual(steps[1][1]["quantitative-filter-dialog-range"], {
            "isMinOpen": False, "isMaxOpen": True, "minValue": "100", "maxValue": "", "included": "include-range"})

    def test_range_filter_on_an_existing_filter_keeps_its_card_as_it_is(self):
        from tableau_native_ops import range_filter_commands
        steps = self.steps(range_filter_commands(self.Session(True), "Sheet 1", {"field": self.FIELD, "min": 1.5}))
        self.assertEqual([command for command, _ in steps], ["apply-quantitative-filter-dialog"])

    def test_relative_date_sets_range_period_and_count_on_the_stores_model(self):
        from tableau_native_ops import relative_date_commands
        body = {"field": self.FIELD, "range": "lastn", "period": "year", "count": 2, "showCard": True}
        steps = self.steps(relative_date_commands(self.Session(False), "Sheet 1", body))
        self.assertEqual([command for command, _ in steps], ["show-quickfilter-doc", "apply-relative-date-filter"])
        model = steps[1][1]["relative-date-filter"]
        self.assertEqual((model["dateRangeType"], model["datePeriodType"], model["rangeN"]), ("lastn", "year", 2))

    def test_bodies_are_checked_before_anything_runs(self):
        from tableau_native_ops import NATIVE_OPERATIONS
        self.assertIn("min must not be above", NATIVE_OPERATIONS["filter-range"].problem(
            {"field": self.FIELD, "min": 5, "max": 1}))
        self.assertIn("count is required", NATIVE_OPERATIONS["filter-relative-date"].problem(
            {"field": self.FIELD, "range": "lastn", "period": "year"}))
        self.assertIsNone(NATIVE_OPERATIONS["filter-range"].problem({"field": self.FIELD, "min": 5, "max": None}))

    def test_a_field_instance_missing_from_the_worksheet_is_dragged_to_detail_and_off_first(self):
        from tableau_native_ops import range_filter_commands
        steps = self.steps(range_filter_commands(
            self.Session(False, present=False), "Sheet 1", {"field": self.FIELD, "min": 1}))
        self.assertEqual([command for command, _ in steps], [
            "set-active-layer", "drop-on-shelf", "set-active-layer", "drop-nowhere", "show-quickfilter-doc",
            "apply-quantitative-filter-dialog", "hide-quickfilter-doc"])



class DataPaneRecipesTest(TestCase):
    def test_field_body_is_checked_and_currency_gets_the_locale_symbol(self):
        from tableau_native_ops import NATIVE_OPERATIONS, number_formatting_options
        field = NATIVE_OPERATIONS["field"]
        self.assertIsNone(field.problem({"field": "[Total]", "numberFormat": {"type": "currency", "decimals": 0}}))
        self.assertIn("at least one", field.problem({"field": "[Total]"}))
        self.assertIn("code", field.problem({"field": "[Total]", "numberFormat": {"type": "custom"}}))
        self.assertIn("'[Name]'", field.problem({"field": "Total", "hidden": True}))
        self.assertIn("sortField", field.problem({"field": "[A]", "defaultSort": {"sortBy": "field"}}))
        options = number_formatting_options({"type": "currency", "decimals": 0}, 1033)
        self.assertEqual((options["displayFormatPrefix"], options["decimalPlaces"]), ("$", 0))
        self.assertEqual(number_formatting_options({"type": "currency", "prefix": "EUR "}, 1033)["displayFormatPrefix"],
                         "EUR ")
        self.assertEqual(number_formatting_options({"type": "number"}, 1033)["displayFormatPrefix"], "")
        with self.assertRaises(ValueError):
            number_formatting_options({"type": "currency"}, 1049)

    def test_hierarchy_group_and_parameter_bodies(self):
        from tableau_native_ops import NATIVE_OPERATIONS as ops
        self.assertIsNone(ops["hierarchy"].problem({"name": "Geo", "levels": ["[State]", "[City]"]}))
        self.assertIn("each field once", ops["hierarchy"].problem({"name": "Geo", "levels": ["[A]", "[A]"]}))
        self.assertIn("levels, rename", ops["hierarchy"].problem({"name": "Geo"}))
        self.assertIsNone(ops["group"].problem({"field": "[G]", "move": [{"members": ["a"], "to": None}]}))
        self.assertIn("at least one", ops["group"].problem({"field": "[G]"}))
        self.assertIsNone(ops["parameter"].problem({"parameter": "[Parameter 1]", "domain": {
            "type": "list", "members": [{"value": "a", "alias": "A"}]}}))
        self.assertIn("not both", ops["parameter"].problem({"parameter": "[P]", "value": "1", "valueIndex": 0}))
        self.assertIn("applies to a range", ops["parameter"].problem({"parameter": "[P]", "domain": {
            "type": "list", "min": "1"}}))

    def test_close_datasource_names_the_sheets_that_use_it(self):
        from tableau_native_ops import NATIVE_OPERATIONS as ops
        self.assertIsNone(ops["close-datasource"].problem({}))
        self.assertIsNone(ops["close-datasource"].problem({"force": True}))
        self.assertIn("force", ops["close-datasource"].problem({"force": "yes"}))
        document = minidom.parseString(
            "<workbook><worksheets>"
            "<worksheet name='A'><table><view><datasources><datasource name='ds1'/></datasources></view></table></worksheet>"
            "<worksheet name='B'><table><view><datasources/></view></table></worksheet></worksheets>"
            "<dashboards><dashboard name='D'><datasources><datasource name='ds1'/></datasources></dashboard></dashboards>"
            "<windows><window class='worksheet' name='A'/></windows></workbook>")
        session = object.__new__(TableauSession)
        session.workbook_document = lambda: (document, {})
        self.assertEqual(session.datasource_users("ds1"), ["A", "D"])
        self.assertEqual(session.datasource_users("ds2"), [])

    def test_grid_menu_and_save_extract_bodies(self):
        from tableau_native_ops import FILE_OPERATIONS as files, NATIVE_OPERATIONS as ops
        self.assertIsNone(ops["grid-menu"].problem({"fields": ["[Dislike]", "[Like]"], "item": ["Pivot"]}))
        self.assertIsNone(ops["grid-menu"].problem({"fields": ["[Dislike]"], "list": True}))
        self.assertIn("item", ops["grid-menu"].problem({"fields": ["[Dislike]"]}))
        self.assertIn("fields", ops["grid-menu"].problem({"item": ["Pivot"]}))
        self.assertIsNone(files["save"].problem({"createExtract": True}))
        self.assertIsNone(files["save-as"].problem({"filePath": "D:/a.twbx", "createExtract": True}))

    def test_field_menu_and_alias_bodies(self):
        from tableau_native_ops import NATIVE_OPERATIONS as ops, menu_path_entries
        self.assertIsNone(ops["field-menu"].problem({"field": "[Country]", "item": ["Geographic Role", "Country/Region"]}))
        self.assertIsNone(ops["field-menu"].problem({"field": "[Country]", "list": True}))
        self.assertIn("item", ops["field-menu"].problem({"field": "[Country]"}))
        self.assertIsNone(ops["field-aliases"].problem({"field": "[Region]", "aliases": {"East": "E", "West": ""}}))
        self.assertIn("at least one", ops["field-aliases"].problem({"field": "[Region]", "aliases": {}}))
        self.assertIn("alias", ops["field-aliases"].problem({"field": "[Region]", "aliases": {"East": 1}}))
        menu = [{"commandsType": "item", "name": "Hide"}, {"commandsType": "separator"},
                {"commandsType": "subcommands", "name": "Geographic Role", "commands": {"commandItems": [
                    {"commandsType": "item", "name": "City"}]}}]
        self.assertEqual([path for path, _ in menu_path_entries(menu)], [("Hide",), ("Geographic Role", "City")])

    def test_every_handler_names_a_bridge_method(self):
        import tableau_api_bridge
        from tableau_native_ops import NATIVE_OPERATIONS
        for key, op in NATIVE_OPERATIONS.items():
            self.assertTrue((op.handler is None) == (op.commands is not None), key)
            if op.handler:
                self.assertTrue(hasattr(tableau_api_bridge.TableauSession, op.handler), key)

    def test_parameter_commands_follow_the_dialog_order(self):
        from tableau_native_ops import parameter_edit_commands
        names = [name for name, _ in parameter_edit_commands({
            "parameter": "[P]", "caption": "X", "domain": {"type": "range", "min": "1", "max": "9"}, "value": "3"})]
        self.assertEqual(names, ["parameter-edit-name", "parameter-edit-domain", "parameter-edit-min-range-state",
                                 "parameter-edit-min-range-value", "parameter-edit-max-range-state",
                                 "parameter-edit-max-range-value", "parameter-edit-value"])

    def test_new_parameter_resets_copied_settings_and_selects_the_list_member(self):
        from tableau_native_ops import NATIVE_OPERATIONS, parameter_create_body, parameter_edit_commands

        op = NATIVE_OPERATIONS["create-parameter"]
        listed = {"caption": "Region", "dataType": "string", "value": "West",
                  "domain": {"type": "list", "members": [{"value": "East"}, {"value": "West"}]}}
        self.assertIsNone(op.problem(listed))
        commands = parameter_edit_commands(parameter_create_body(listed))
        self.assertIn(("parameter-edit-value-index", {"uindex": 1}), commands)
        self.assertIn(("parameter-edit-format", {"format-string": ""}), commands)
        self.assertIn(("parameter-edit-default-value", {}), commands)

        ranged = {"caption": "Top N", "dataType": "integer", "value": "3",
                  "domain": {"type": "range", "min": "1"}}
        self.assertIsNone(op.problem(ranged))
        commands = parameter_edit_commands(parameter_create_body(ranged))
        self.assertIn(("parameter-edit-max-range-state", {"is-checked": False}), commands)
        self.assertIn(("parameter-edit-step-range-state", {"is-checked": False}), commands)
        self.assertIn("outside", op.problem({**ranged, "value": "0"}))
