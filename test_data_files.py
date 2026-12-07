"""Neutral data files: where data is connected from, the traces a workbook must not carry, `read traces`,
`datasource connect` / `repoint` and the session copy's name."""

from contextlib import contextmanager
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
from unittest import TestCase, mock
from xml.dom import minidom
import xml.etree.ElementTree as ET
import zipfile

import tableau_data_files
import tableau_native_ops
import tableau_reads
from tableau_desktop_ui import EDIT_DATASOURCE
from tableau_native_ops import MISSING_FILE_PROMPT
from tableau_api_bridge import Request, TableauSession
from tableau_errors import CliError

HERE = Path(__file__).resolve().parent
RULES = tableau_data_files.data_rules()
FOLDER = RULES["folder"]


def workbook(*sources):
    return "<workbook><datasources>" + "".join(sources) + "</datasources></workbook>"


def excel(path, caption="Orders", extract=None):
    inner = f"<extract enabled='true'><connection class='hyper' dbname='{extract}'/></extract>" if extract else ""
    return (f"<datasource caption='{caption}' name='federated.1'><connection class='federated'><named-connections>"
            f"<named-connection name='excel-direct.1'><connection class='excel-direct' filename='{path}'/>"
            f"</named-connection></named-connections></connection>{inner}</datasource>")


class PathFlagsTest(TestCase):
    def test_a_file_directly_in_the_download_folder_is_clean(self):
        self.assertEqual(tableau_data_files.path_flags(f"{FOLDER}/Store Sales.xlsx"), [])
        self.assertEqual(tableau_data_files.path_flags(f"{FOLDER}/Sales Summary.xlsx"), [])

    def test_only_words_of_a_script_or_tool_are_flagged(self):
        for path in ("D:/x/TableauAutomation-1/TableauTemp/2/Data/a.xlsx", "Data/Claude Export/a.xlsx",
                     "D:/x/mcp-cache/a.xlsx", "Data/codex.twb Files/federated.hyper", "D:/tableau-render-probe/a.xlsx"):
            self.assertTrue(tableau_data_files.path_flags(path), path)

    def test_folder_names_run_folders_and_renamed_files_are_not_traces(self):
        for path in ("D:/Work/runs/x/inputs/a.xlsx", "D:/x/tableau-temp/a.xlsx", "C:/Users/a/Documents/a.xlsx",
                     "Data/replica.twb Files/federated.hyper", "Data/data/a.xlsx", "Data/work/a.xlsx",
                     f"{FOLDER}/Store Sales-copy.xlsx", f"{FOLDER}/Store Sales Modified.xlsx",
                     "Data/Final.twb Files/federated.hyper", "Data/Extracts/federated.hyper"):
            self.assertEqual(tableau_data_files.path_flags(path), [], path)


class NeutralFileTest(TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(dir=HERE)
        self.rules = {**RULES, "folder": self.folder.name.replace("\\", "/")}
        (Path(self.folder.name) / "Store Sales.xlsx").write_bytes(b"x")
        (Path(self.folder.name) / "Store Sales-copy.xlsx").write_bytes(b"x")

    def tearDown(self):
        self.folder.cleanup()

    def test_a_data_file_by_name_or_by_full_path_is_connected_from_the_folder(self):
        expected = f"{self.rules['folder']}/Store Sales.xlsx"
        self.assertEqual(tableau_data_files.neutral_file("Store Sales.xlsx", self.rules), (expected, None))
        self.assertEqual(tableau_data_files.neutral_file(expected.replace("/", "\\"), self.rules), (expected, None))

    def test_the_data_directory_can_be_configured_without_editing_the_rules_file(self):
        with mock.patch.dict(os.environ, {"TABLEAU_DATA_DIR": self.folder.name}):
            self.assertEqual(tableau_data_files.neutral_file("Store Sales-copy.xlsx"),
                             (f"{self.rules['folder']}/Store Sales-copy.xlsx", None))

    def test_anything_else_is_refused_with_the_reason(self):
        for file, reason in (("Missing.xlsx", "does not exist"),
                             ("D:/Work/runs/a/Store Sales.xlsx", "not directly in"),
                             ("sub/a.xlsx", "give the file name"), ("a.pdf", "data files are")):
            path, problem = tableau_data_files.neutral_file(file, self.rules)
            self.assertIsNone(path)
            self.assertIn(reason, problem, file)

    def test_the_operations_check_the_body_with_the_same_rules(self):
        with mock.patch.object(tableau_native_ops, "neutral_file", lambda file: tableau_data_files.neutral_file(file, self.rules)):
            for key in ("connect-datasource", "repoint-datasource"):
                op = tableau_native_ops.NATIVE_OPERATIONS[key]
                self.assertIsNone(op.problem({"file": "Store Sales.xlsx"}))
                self.assertIn("does not exist", op.problem({"file": "Missing.xlsx"}))
                self.assertIn("file is required", op.problem({}))


class TracesTest(TestCase):
    def test_every_connection_and_extract_path_is_listed_with_its_flags(self):
        root = ET.fromstring(workbook(
            excel(f"{FOLDER}/a.xlsx", "Clean"),
            excel("D:/x/TableauAutomation-1/a.xlsx", "Dirty", extract="Data/Claude.twb Files/federated.hyper")))
        items = tableau_data_files.traces(root)
        self.assertEqual([(item["datasource"], item["kind"], bool(item["flags"])) for item in items],
                         [("Clean", "connection", False), ("Dirty", "connection", True), ("Dirty", "extract", True)])

    def test_a_text_file_joins_its_directory_and_name(self):
        root = ET.fromstring(workbook(
            "<datasource caption='T'><connection class='federated'><named-connections><named-connection name='t'>"
            f"<connection class='textscan' directory='{FOLDER}' filename='Sample Survey.csv'/>"
            "</named-connection></named-connections></connection></datasource>"))
        self.assertEqual(tableau_data_files.traces(root)[0]["path"], f"{FOLDER}/Sample Survey.csv")

    def test_a_saved_package_is_scanned_with_its_member_names(self):
        with tempfile.TemporaryDirectory(dir=HERE) as folder:
            package = Path(folder) / "out.twbx"
            with zipfile.ZipFile(package, "w") as archive:
                archive.writestr("out.twb", workbook(excel("Data/download/a.xlsx")))
                archive.writestr("Data/download/a.xlsx", b"x")
                archive.writestr("Data/Claude.twb Files/federated.hyper", b"x")
            items = tableau_data_files.file_traces(package)
        self.assertEqual([(item["kind"], bool(item["flags"])) for item in items],
                         [("connection", False), ("member", True)])

    def test_the_text_ends_with_the_verdict(self):
        clean = [{"datasource": "A", "kind": "connection", "path": f"{FOLDER}/a.xlsx", "flags": []}]
        self.assertTrue(tableau_data_files.traces_text(clean).endswith("clean"))
        self.assertIn("1 of 2 paths", tableau_data_files.traces_text(
            clean + [{"datasource": "B", "kind": "extract", "path": "x", "flags": ["contains automation"]}]))

    def test_read_traces_prints_a_clean_workbook_and_fails_on_a_flagged_one(self):
        class Bridge:
            def __init__(self, document):
                self.document = document

            def call(self, method, path, body=None, timeout=60):
                return 200, self.document.encode()

        args = mock.Mock(file=None)
        self.assertTrue(tableau_reads.traces(Bridge(workbook(excel(f"{FOLDER}/a.xlsx"))), args).endswith("clean"))
        with self.assertRaisesRegex(CliError, "carry a trace of a tool"):
            tableau_reads.traces(Bridge(workbook(excel("D:/x/TableauAutomation-1/a.xlsx"))), args)


class ConnectionHandlerTest(TestCase):
    """The bridge routes behind `datasource connect` and `datasource repoint`."""

    def session(self, document, names=None):
        session = object.__new__(TableauSession)
        session.exclusive, session.ui_busy = threading.Lock(), threading.Lock()
        self.document = minidom.parseString(document if document.startswith("<workbook") else workbook(document))
        session.workbook_document = lambda: (self.document, {})
        session.datasource_names = lambda: dict(names or {"federated.1": "Orders"})
        self.ran, self.operations = [], []

        class Ui:
            @contextmanager
            def operation(inner, **options):
                self.operations.append(options)
                yield {}

            def dialogs(inner):
                return [{"objectName": "ExtractRemoveDialog"}]

            def press_dialog(inner, button):
                self.ran.append(("press", button))
                return {"pressed": True}

            def run_command(inner, command, start_timeout=15, menu=None):
                self.ran.append(("menu", command, menu))
                for extract in self.document.getElementsByTagName("extract"):
                    extract.parentNode.removeChild(extract)
        session.desktop_ui = Ui
        return session

    @contextmanager
    def found(self, path):
        """The data file exists: the body check and the handler both resolve it to `path`."""
        with (mock.patch("tableau_api_bridge.neutral_file", return_value=(path, None)),
              mock.patch("tableau_native_ops.neutral_file", return_value=(path, None))):
            yield

    def request(self, body):
        return Request("POST", "/", json.dumps(body).encode(), "application/json", "t", None)

    def edit_connection(self, session):
        def command_result(command, parameters, namespace="tabdoc", timeout=15):
            self.ran.append((namespace, command, parameters))
            if command == "desktop-edit-connection":
                self.document.getElementsByTagName("connection")[1].setAttribute("filename", f"{FOLDER}/a.xlsx")
            return {}
        session.command_result = command_result

    def test_repoint_answers_the_open_dialog_and_reads_the_new_path_back(self):
        session = self.session(excel("D:/Work/runs/x/a.xlsx"))
        self.edit_connection(session)
        with self.found(f"{FOLDER}/a.xlsx"):
            _, _, data = session.repoint_datasource(self.request({"file": "a.xlsx"}), "federated.1")
        operation = json.loads(data)
        self.assertEqual(operation["state"], "SUCCEEDED", operation)
        self.assertEqual(operation["result"], {"datasource": "federated.1", "connection": "excel-direct.1",
                                               "was": "D:/Work/runs/x/a.xlsx", "path": f"{FOLDER}/a.xlsx",
                                               "extract": None})
        self.assertEqual(self.operations, [
            {"guard": True, "answer": f"{FOLDER}/a.xlsx", "press": MISSING_FILE_PROMPT},
            {"guard": True, "answer": f"{FOLDER}/a.xlsx"}])
        # the data source's own page is shown first: Edit Connection acts on the data source whose page is shown
        self.assertEqual(self.ran, [("menu", EDIT_DATASOURCE, "Orders"),
                                    ("tabdoc", "desktop-edit-connection", {"connection-name": "excel-direct.1"})])

    def test_repoint_removes_the_old_extract_and_makes_it_again_when_it_was_in_use(self):
        session = self.session(excel("D:/Work/runs/x/a.xlsx", extract="Data/replica.twb Files/f.hyper"))
        self.edit_connection(session)
        def make_extract(id, caption):
            self.ran.append(("extract", id, caption))
            source = self.document.getElementsByTagName("datasource")[0]
            extract = self.document.createElement("extract")
            extract.setAttribute("enabled", "true")
            source.appendChild(extract)
            return None, {"rows": 3}
        session.make_extract = make_extract
        with self.found(f"{FOLDER}/a.xlsx"):
            _, _, data = session.repoint_datasource(self.request({"file": "a.xlsx"}), "federated.1")
        operation = json.loads(data)
        self.assertEqual(operation["state"], "SUCCEEDED", operation)
        self.assertEqual(operation["result"]["extract"], "made again")
        self.ran = self.ran[1:]  # the page of the data source comes first
        steps = [step[0] for step in self.ran]
        # the extract is removed before Edit Connection (the menu action runs beside the dialog's answers) ...
        self.assertEqual(sorted(steps[0:3]), ["menu", "press", "press"])
        self.assertEqual(steps[3], "tabdoc")
        # ... and made again from the new file
        self.assertEqual(steps[4], "extract")
        self.assertIn(("press", "Remove the extract and delete the extract file."), self.ran)
        self.assertIn(("menu", "183ba5219c0feff9", "Orders"), self.ran)
        self.assertEqual(self.ran[4][1:], ("federated.1", "Orders"))

    def test_repoint_of_a_second_data_source_shows_its_page_and_edits_its_connection(self):
        second = excel("D:/x/b.xlsx", "Second").replace("federated.1", "federated.2").replace("excel-direct.1", "excel-direct.2")
        session = self.session(workbook(excel("D:/x/a.xlsx", "First"), second),
                               {"federated.1": "First", "federated.2": "Second"})

        def command_result(command, parameters, namespace="tabdoc", timeout=15):
            self.ran.append((namespace, command, parameters))
            self.document.getElementsByTagName("connection")[3].setAttribute("filename", f"{FOLDER}/a.xlsx")
            return {}
        session.command_result = command_result
        with self.found(f"{FOLDER}/a.xlsx"):
            _, _, data = session.repoint_datasource(self.request({"file": "a.xlsx"}), "federated.2")
        self.assertEqual(json.loads(data)["state"], "SUCCEEDED", data)
        self.assertEqual(self.ran, [("menu", EDIT_DATASOURCE, "Second"),
                                    ("tabdoc", "desktop-edit-connection", {"connection-name": "excel-direct.2"})])

    def test_a_missing_file_is_replaced_by_tableaus_own_prompt_and_needs_no_edit_connection(self):
        session = self.session(excel("D:/gone/a.xlsx"))

        def show_page(caption, answer=None):
            self.ran.append(("page", caption, answer))
            self.document.getElementsByTagName("connection")[1].setAttribute("filename", answer)  # the answered dialog
        session.show_datasource_page = show_page
        session.command_result = lambda *args, **options: self.fail("Edit Connection must not run")
        with self.found(f"{FOLDER}/a.xlsx"):
            _, _, data = session.repoint_datasource(self.request({"file": "a.xlsx"}), "federated.1")
        self.assertEqual(json.loads(data)["state"], "SUCCEEDED", data)
        self.assertEqual(self.ran, [("page", "Orders", f"{FOLDER}/a.xlsx")])

    def test_repoint_fails_when_the_data_source_page_cannot_be_shown(self):
        session = self.session(excel("D:/x/a.xlsx"))
        session.show_datasource_page = lambda caption, answer=None: "no menu action"
        session.command_result = lambda *args, **options: self.fail("Edit Connection must not run")
        with self.found(f"{FOLDER}/a.xlsx"):
            _, _, data = session.repoint_datasource(self.request({"file": "a.xlsx"}), "federated.1")
        self.assertEqual(json.loads(data)["error"]["message"], "no menu action")

    @staticmethod
    def text_source(table, pivot=False):
        relation = ("<relation connection='textscan.1' name='Survey Responses.csv' table='%s' type='table'/>" % table)
        if pivot:
            relation = f"<relation name='Pivot' type='pivot'>{relation}</relation>"
        return ("<datasource caption='Survey' name='federated.1'><connection class='federated'><named-connections>"
                "<named-connection name='textscan.1'><connection class='textscan' directory='D:/x' "
                "filename='Survey Responses.csv'/></named-connection></named-connections></connection>"
                f"<object-graph><objects><object id='obj.1'><properties>{relation}</properties></object></objects>"
                "</object-graph></datasource>")

    def test_repoint_of_a_text_file_replaces_the_table_named_after_the_old_file(self):
        session = self.session(self.text_source("[Survey Responses#csv]"), {"federated.1": "Survey"})

        def command_result(command, parameters, namespace="tabdoc", timeout=15):
            self.ran.append((namespace, command, parameters))
            if command == "desktop-edit-connection":
                connection = self.document.getElementsByTagName("connection")[1]
                connection.setAttribute("directory", FOLDER)
                connection.setAttribute("filename", "Sample Survey.csv")
            else:
                self.document.getElementsByTagName("relation")[0].setAttribute("table", parameters["in-sql-relation"]["sqlObjectTableName"])
            return {}
        session.command_result = command_result
        with self.found(f"{FOLDER}/Sample Survey.csv"):
            _, _, data = session.repoint_datasource(self.request({"file": "Sample Survey.csv"}), "federated.1")
        self.assertEqual(json.loads(data)["state"], "SUCCEEDED", data)
        self.assertEqual(self.ran[-1], ("tabdoc", "add-object-and-setup-relationship", {
            "data-object-model-object-id": "obj.1", "datasource": "federated.1", "is-replacing-object": True,
            "in-sql-relation": {"sqlObjectTableName": "[Sample Survey#csv]", "sqlObjectConnectionName": "textscan.1"}}))

    def test_a_pivoted_text_table_is_refused_with_the_way_out(self):
        session = self.session(self.text_source("[Survey Responses#csv]", pivot=True), {"federated.1": "Survey"})
        self.assertEqual(session.text_tables("federated.1", "textscan.1"), [("obj.1", "[Survey Responses#csv]", True)])
        failure = session.retable_text_file("federated.1", "textscan.1", f"{FOLDER}/Sample Survey.csv")
        self.assertIn("pivoted", failure)

    def test_use_extract_switches_an_unused_extract_on_and_reports_when_tableau_does_not(self):
        session = self.session(excel("D:/x/a.xlsx", extract="Data/f.twb Files/f.hyper").replace("enabled='true'", "enabled='false'"))
        flipped = []
        type(session.desktop_ui()).run_command = lambda inner, command, start_timeout=15, menu=None: (
            flipped.append((command, menu)) or self.document.getElementsByTagName("extract")[0].setAttribute("enabled", "true"))
        self.assertEqual(session.extract_state("federated.1"), (True, False))
        self.assertIsNone(session.use_extract("federated.1", "Orders"))
        self.assertEqual(flipped, [("183b104401a5951a", "Orders")])
        self.document.getElementsByTagName("extract")[0].setAttribute("enabled", "false")
        type(session.desktop_ui()).run_command = lambda inner, command, start_timeout=15, menu=None: None
        self.assertIn("did not switch", session.use_extract("federated.1", "Orders"))

    def test_repoint_fails_when_tableau_keeps_the_old_path(self):
        session = self.session(excel("D:/Work/runs/x/a.xlsx"))
        session.command_result = lambda *args, **options: {}
        with self.found(f"{FOLDER}/a.xlsx"):
            _, _, data = session.repoint_datasource(self.request({"file": "a.xlsx"}), "federated.1")
        operation = json.loads(data)
        self.assertEqual(operation["state"], "FAILED")
        self.assertIn("kept the connection", operation["error"]["message"])

    def test_repoint_refuses_an_unknown_data_source_and_a_missing_connection_name(self):
        session = self.session(excel("D:/x/a.xlsx"))
        with self.found(f"{FOLDER}/a.xlsx"):
            self.assertEqual(session.repoint_datasource(self.request({"file": "a.xlsx"}), "nope")[0], 404)
            self.assertEqual(session.repoint_datasource(
                self.request({"file": "a.xlsx", "connection": "other"}), "federated.1")[0], 400)

    def test_connect_runs_the_connection_class_of_the_suffix_and_names_the_new_data_source(self):
        names = {"federated.1": "Orders"}
        session = self.session(workbook(), names)
        session.command_result = lambda command, parameters, namespace="tabdoc", timeout=15: (
            self.ran.append((namespace, command, parameters)) or names.__setitem__("federated.2", "Survey (x)") or {})
        with self.found(f"{FOLDER}/Sample Survey.csv"):
            _, _, data = session.connect_file(self.request({"file": "Sample Survey.csv"}))
        operation = json.loads(data)
        self.assertEqual(operation["result"], {"datasource": "federated.2", "caption": "Survey (x)",
                                               "path": f"{FOLDER}/Sample Survey.csv"})
        self.assertEqual(self.ran, [("tabui", "data-catalog-connect-to-file",
                                     {"dsclass": "textscan", "filepath": f"{FOLDER}/Sample Survey.csv"})])


class SessionCopyTest(TestCase):
    def test_the_session_copy_keeps_the_original_file_name(self):
        spec = importlib.util.spec_from_file_location("session_module", HERE / "replica" / "session.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(dir=HERE) as folder:
            source = Path(folder) / "Lecture 6 - Exercise 3.twbx"
            source.write_bytes(b"workbook")
            session = Path(folder) / "session"
            session.mkdir()
            owned = module.copy_session_workbook(source, session)
            self.assertEqual(owned, session / "Lecture 6 - Exercise 3.twbx")
            self.assertEqual(owned.read_bytes(), b"workbook")
            self.assertEqual(module.copy_session_workbook(owned, session), owned)  # already in the session folder
