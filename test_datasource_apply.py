"""Identity preservation for per-datasource applies."""

from contextlib import nullcontext
import json
from unittest import TestCase
from unittest.mock import Mock
from xml.dom import minidom

from tableau_api_bridge import TableauSession, xml_signature


SOURCE = '<datasource name="original"><column name="[Field]"/></datasource>'
WORKBOOK = f'<workbook><datasources>{SOURCE}</datasources></workbook>'


class DatasourceApplyTest(TestCase):
    def test_exact_match_does_not_invoke_import(self):
        session = object.__new__(TableauSession)
        session.exclusive = nullcontext()
        session.workbook_document = lambda: (minidom.parseString(WORKBOOK), {})
        session.post_document = Mock()
        source = minidom.parseString(SOURCE).documentElement
        _, _, body = session.splice(None, source, "datasources", "datasource", "original")
        self.assertEqual(json.loads(body)["result"], {"changed": False})
        session.post_document.assert_not_called()

    def test_identity_change_undoes_only_this_import_and_verifies_definitions(self):
        session = object.__new__(TableauSession)
        session.ui_busy = nullcontext()
        session.desktop_ui = lambda: Mock(operation=lambda **kwargs: nullcontext({}))
        session.workbook_document = lambda: (minidom.parseString(WORKBOOK), {})
        session.command_result = Mock(side_effect=[{"undoPosition": 4}, {}, {"undoPosition": 3}])
        session.datasource_names = lambda: {"original": "Original"}
        expected = {"original": xml_signature(minidom.parseString(SOURCE).documentElement)}
        _, _, body = session.undo_datasource_import(3, {"original"}, expected)
        result = json.loads(body)
        self.assertEqual(result["state"], "FAILED")
        self.assertIn("original datasource definitions were verified", result["error"]["message"])
        session.command_result.assert_any_call("undo", {"undo-position": 3})
