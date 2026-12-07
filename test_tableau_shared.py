"""Tests of the shared session rules: session choice, owner prefix, deny rules (no Tableau needed)."""

import json
import os
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

import tableau_cli
import tableau_shared
from tableau_cli import CliError, command_checks, main, rules
from tableau_native_ops import FILE_OPERATIONS, NATIVE_OPERATIONS
from tableau_shared import check_owner, choose_session, command_refusal, operation_refusal, shown_sheet

RULES = rules()


def refusal(command, parameters, owner="w4", namespace="tabdoc"):
    return command_refusal(namespace, command, parameters, owner, RULES)


class SharedFolder(TestCase):
    """A temporary shared-session folder named by TABLEAU_SHARED_DIR; no TABLEAU_SESSION."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.folder.cleanup)
        self.shared = Path(self.folder.name)
        environment = patch.dict(os.environ, {"TABLEAU_SHARED_DIR": str(self.shared)})
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop("TABLEAU_SESSION", None)
        os.environ.pop("TABLEAU_OWNER", None)

    def start_shared(self, ready=True, runner=os.getpid()):
        session = self.shared / "session"
        session.mkdir(exist_ok=True)
        if ready:
            (session / "ready.json").write_text("{}")
        (self.shared / "current.json").write_text(json.dumps({"session": str(session), "runner": runner}))
        return session


class SessionChoiceTest(SharedFolder):
    def test_a_named_private_session_wins_over_the_shared_one(self):
        shared = self.start_shared()
        private = self.shared / "private"
        private.mkdir()
        self.assertEqual(choose_session(str(private), None, RULES), (private, False))
        self.assertEqual(choose_session(None, str(private), RULES), (private, False))
        self.assertEqual(choose_session(None, None, RULES), (shared, True))

    def test_no_shared_session_fails_fast_and_says_to_tell_the_main_agent(self):
        with self.assertRaises(CliError) as caught:
            choose_session(None, None, RULES)
        self.assertIn("shared start --workbook", str(caught.exception))
        self.assertEqual(caught.exception.exit_code, 2)

    def test_a_shared_session_that_is_dead_or_not_ready_fails_fast(self):
        self.start_shared(runner=2 ** 31 - 5)
        with self.assertRaises(CliError) as caught:
            choose_session(None, None, RULES)
        self.assertIn("shared start --workbook", str(caught.exception))
        self.start_shared(ready=False)
        (self.shared / "session" / "ready.json").unlink(missing_ok=True)
        with self.assertRaises(CliError):
            choose_session(None, None, RULES)

    def test_the_shared_session_needs_an_owner_and_logs_it(self):
        self.start_shared()
        self.assertEqual(main(["run", "tabdoc:undo", "{}"]), 2)  # no owner
        self.assertEqual(main(["run", "tabdoc:undo", "{}", "--owner", "w4"]), 3)  # refused, logged with the owner
        record = json.loads((self.shared / "cli-calls.jsonl").read_text().splitlines()[-1])
        self.assertEqual((record["owner"], record["outcome"], record["command"]), ("w4", "refused", "tabdoc:undo"))
        with patch.dict(os.environ, {"TABLEAU_OWNER": "d1"}):
            self.assertEqual(main(["run", "tabdoc:undo", "{}"]), 3)
        self.assertEqual(json.loads((self.shared / "cli-calls.jsonl").read_text().splitlines()[-1])["owner"], "d1")

    def test_owner_names_have_no_hyphen(self):
        self.assertEqual(check_owner("w4_b"), "w4_b")
        for bad in ("", None, "a-b", "a b", "a/b"):
            with self.assertRaises(CliError):
                check_owner(bad)


class SharedRestartTest(SharedFolder):
    def test_restart_reuses_the_recorded_source_workbook(self):
        source = self.shared / "Source.twbx"
        source.touch()
        (self.shared / "current.json").write_text(json.dumps({"workbook": str(source)}))
        with patch.object(tableau_shared, "start") as start, patch.object(tableau_shared, "stop") as stop:
            tableau_shared.restart(RULES)
        stop.assert_called_once_with(RULES)
        start.assert_called_once_with(RULES, source.resolve(), None, None, 600)

    def test_restart_validates_the_source_before_stopping(self):
        with patch.object(tableau_shared, "stop") as stop, self.assertRaisesRegex(CliError, "--workbook"):
            tableau_shared.restart(RULES)
        stop.assert_not_called()


class OwnerPrefixTest(TestCase):
    def test_own_sheets_pass_and_other_sheets_are_refused_in_every_argument_shape(self):
        self.assertIsNone(refusal("set-primitive", {"worksheet": "w4-sales", "pane-spec": 0, "primitive-type": "bar"}))
        self.assertIsNone(refusal("drop-on-shelf", {"visual-id": {"worksheet": "w4-x", "dashboard": ""}}))
        self.assertIn("not yours", refusal("set-primitive", {"worksheet": "Sheet 1"})[1])
        self.assertIn("not yours", refusal("set-primitive", {"worksheet": "d1-sales"})[1])
        self.assertIn("visual-id.worksheet", refusal("set-x-nothing", {"visual-id": {"worksheet": "Sheet 1"}})[1])
        self.assertIn("not yours", refusal("rename-sheet", {"sheet": "w4-a", "new-sheet": "d1-a"})[1])

    def test_a_prefix_must_be_the_whole_owner_name(self):
        self.assertIsNotNone(refusal("set-primitive", {"worksheet": "w4b-sales"}))
        self.assertIsNotNone(refusal("set-primitive", {"worksheet": "w4sales"}, owner="w4"))

    def test_a_sheet_is_created_only_with_the_owner_name(self):
        for command in ("new-worksheet", "new-dashboard", "new-storyboard"):
            self.assertIn("must name", refusal(command, {})[1])
            self.assertIsNone(refusal(command, {"new-sheet": "w4-sales"}))
            self.assertIn("not yours", refusal(command, {"new-sheet": "Sheet 9"})[1])

    def test_a_write_naming_no_sheet_is_refused(self):
        self.assertIn("names no sheet", refusal("set-primitive", {"pane-spec": 0})[1])

    def test_the_shown_sheet_names_the_sheet_of_a_command_that_takes_none(self):
        args = {"dashboard-object-handle": "{1}"}
        self.assertIsNone(command_refusal("tabdoc", "set-button-caption", args, "w4", RULES, shown="w4-board"))
        self.assertIn("not yours", command_refusal("tabdoc", "set-button-caption", args, "w4", RULES, shown="Sheet 1")[1])

    def test_reads_are_exempt(self):
        self.assertIsNone(refusal("get-shelves", {"visual-id": {"worksheet": "Sheet 1", "dashboard": ""}}))
        self.assertIsNone(refusal("get-workbook-xml", {}))
        self.assertIsNone(refusal("get-datasource-inventory", {}))

    def test_dialog_getters_are_refused(self):
        self.assertIn("refused in the shared session", refusal("get-button-config-dialog", {})[1])
        self.assertIn("refused in the shared session", refusal("launch-filter-dialog", {})[1])

    def test_operations_check_the_sheet_and_the_body(self):
        self.assertIsNone(operation_refusal("drop-field", "worksheet", "w4-sales", {}, "w4", None, RULES))
        self.assertIn("not yours", operation_refusal("drop-field", "worksheet", "Sheet 1", {}, "w4", None, RULES)[1])
        self.assertIsNone(operation_refusal("duplicate-sheet", "sheet", "w4-a", {}, "w4", "w4-b", RULES))
        self.assertIn("--as", operation_refusal("duplicate-sheet", "sheet", "w4-a", {}, "w4", None, RULES)[1])
        self.assertIn("not yours", operation_refusal("duplicate-sheet", "sheet", "w4-a", {}, "w4", "copy", RULES)[1])

    def test_commands_run_shown_on_their_sheet_except_sheet_making_ones(self):
        self.assertEqual(shown_sheet("set-primitive", {"worksheet": "w4-a"}, RULES), "w4-a")
        self.assertEqual(shown_sheet("sort", {"sheet": "w4-a"}, RULES), "w4-a")
        for command in ("rename-sheet", "delete-sheet", "goto-sheet", "new-worksheet", "duplicate-sheet"):
            self.assertIsNone(shown_sheet(command, {"sheet": "w4-a", "new-sheet": "w4-b"}, RULES))
        self.assertEqual(shown_sheet("get-shelves", {"visual-id": {"worksheet": "w4-a"}}, RULES), "w4-a")
        self.assertIsNone(shown_sheet("get-active-sheet", {}, RULES))


class DenyRulesTest(TestCase):
    def test_global_state_commands_are_refused_with_the_private_session_hint(self):
        denied = [("tabdoc", "undo"), ("tabdoc", "redo"), ("tabdoc", "reorder-sheets"), ("tabdoc", "revert"),
                  ("tabdoc", "save"), ("tabui", "save-workbook"), ("tabui", "export-theme"),
                  ("tabdoc", "replace-data-source"), ("tabdoc", "remove-connection"),
                  ("tabui", "data-catalog-connect-to-file"), ("tabdoc", "establish-connection"),
                  ("tabdoc", "clear-workbook-formatting"), ("tabdoc", "apply-theme"), ("tabdoc", "set-workbook-xml"),
                  ("tabui", "close-workbook"), ("tabui", "open-bookmark"), ("tabdoc", "set-sheets-hidden")]
        for namespace, command in denied:
            kind, text = refusal(command, {"worksheet": "w4-a", "sheet": "w4-a"}, namespace=namespace)
            self.assertEqual(kind, "shared", command)
            self.assertIn("use a private session (session.py) for this", text)

    def test_authoring_commands_on_own_sheets_are_not_denied(self):
        for command in ("set-primitive", "drop-on-shelf", "show-me", "sort", "rename-sheet", "delete-sheet",
                        "set-sheet-style-bool", "set-axis-title", "duplicate-sheet"):
            result = refusal(command, {"worksheet": "w4-a", "sheet": "w4-a"})
            self.assertTrue(result is None or result[0] != "shared", command)

    def test_operations_that_change_global_state_are_refused(self):
        for key in ("save", "save-as", "export", "sheet-order"):
            kind, text = operation_refusal(key, "workbook", None, {}, "w4", None, RULES)
            self.assertEqual(kind, "shared")
            self.assertIn("use a private session (session.py) for this", text)

    def test_data_source_scope_operations_are_refused(self):
        kind, text = operation_refusal("field-caption", "datasource", None, {}, "w4", None, RULES)
        self.assertEqual(kind, "shared")
        self.assertIn("private session", text)

    def test_every_rule_names_a_real_operation_and_gives_a_reason(self):
        for key, reason in RULES["shared"]["denyRecipes"].items():
            self.assertIn(key, {**NATIVE_OPERATIONS, **FILE_OPERATIONS})
            self.assertTrue(reason)
        for entry in RULES["shared"]["deny"]:
            self.assertTrue(entry["reason"].endswith(tableau_shared.PRIVATE_HINT + "."))
            self.assertIn(entry["namespace"], ("tabdoc", "tabui", "*"))

    def test_the_private_denylist_still_applies_first(self):
        self.assertEqual(command_checks("tabdoc", "save", {})[0], "denylist")
