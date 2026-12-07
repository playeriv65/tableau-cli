"""Focused checks for preserving explicit card dimensions across document import."""

from contextlib import contextmanager, nullcontext
import ast
import json
from pathlib import Path
import subprocess
from unittest import TestCase, main
from xml.dom import minidom
from xml.etree import ElementTree as ET

from tableau_api_bridge import TableauSession, explicit_card_strip_sizes


def workbook(size):
    return ("<workbook><windows><window class='worksheet' name='Sheet 1'><cards>"
            f"<edge name='left'><strip size='{size}'><card type='marks'/></strip></edge>"
            "<edge name='top'><strip size='2147483647'><card type='rows'/></strip></edge>"
            "</cards></window></windows></workbook>")


class CardStripSizesTest(TestCase):
    def run_card_functions(self, harness, *names):
        module = ast.parse(Path(__file__).with_name('tableau_desktop_ui.py').read_text())
        script = next(ast.literal_eval(node.value) for node in module.body
                      if isinstance(node, ast.Assign) and any(isinstance(n, ast.Name) and n.id == 'SCRIPT'
                                                             for n in node.targets))
        # Top-level function declarations begin and end at the left margin in SCRIPT. Load only
        # the declarations the mock uses, without executing unrelated Frida bindings.
        functions = []
        for name in names:
            start = script.index(f'\nfunction {name}(') + 1
            end = script.index('\n}', start) + 2
            functions.append(script[start:end])
        source = 'const FUNCTION = ' + json.dumps('\n'.join(functions)) + ';\n' + harness
        result = subprocess.run(['node', '-e', source], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_native_registry_resolves_renamed_and_duplicate_object_names(self):
        harness = r'''
const vm = require('node:vm');
const assert = require('node:assert/strict');
const pointer = key => ({key, isNull: () => key === null, equals: other => key === other.key});
const current = pointer('current'), stale = pointer('stale'), other = pointer('other');
let active = current;
const registry = new Map([['Renamed sheet', current]]);
// Both objects have the old QObject name, with the stale one appearing first.
const objects = [{pointer: stale, objectName: 'Sheet 1_WorksheetWidget'},
                 {pointer: current, objectName: 'Sheet 1_WorksheetWidget'}];
const context = {mainWindow: () => ({}), withTString: (name, callback) => callback(name),
  sheetWidgetByName: (_, name) => registry.get(name) ?? pointer(null),
  activeWorksheetWidget: () => active, rtti: () => ({className: '.?AVWorksheetWidget@@'}),
  descendants: () => {throw Error('Must not select by creation-time QObject names');}};
const resolve = vm.runInNewContext(FUNCTION + '\ncardWorksheet', context);
assert.equal(resolve({worksheetName: 'Renamed sheet', active: true}), current);
active = other;
assert.equal(resolve({worksheetName: 'Renamed sheet'}), current);
assert.equal(active, other); // Restoring a hidden sheet does not activate it.
assert.throws(() => resolve({worksheetName: 'Renamed sheet', active: true}), /not the active/);
assert.throws(() => resolve({worksheetName: 'Missing sheet'}), /no worksheet widget/);
console.log(JSON.stringify({cases: 4, duplicateObjects: objects.length}));
'''
        result = self.run_card_functions(harness, 'cardWorksheet')
        self.assertEqual(json.loads(result), {'cases': 4, 'duplicateObjects': 2})

    def test_first_layout_delivery_and_native_range(self):
        harness = r'''
const vm = require('node:vm'), assert = require('node:assert/strict');
let thickness = 0, flushes = 0;
const context = {core: {}, PROPAGATE: {}, fn: () => flags => {
  assert.equal(flags, 1); flushes++; thickness = 200;
}};
vm.runInNewContext(FUNCTION, context);
context.cardWorksheet = () => ({});
context.cardManager = () => ({});
context.cardStrip = () => ({add: () => ({readS32: () => thickness})});
context.cardLayout({active: true, card: 'pages'});
assert.equal(flushes, 1); assert.equal(thickness, 200);
context.cardLayout({active: true, card: 'pages'}); assert.equal(flushes, 1);
thickness = 0;
context.cardLayout({active: true, card: 'title'}); assert.equal(flushes, 1);
context.cardLayout({card: 'pages'}); assert.equal(flushes, 2);
assert.equal(context.cardStripPixels(300, 1.25, 125, 375), 375);
assert.equal(context.cardStripPixels(206, 1.25, 60, 375), 258);
assert.throws(() => context.cardStripPixels(312, 1.25, 125, 375), /100..300.*requested 312/);
assert.throws(() => context.cardStripPixels(99, 1.25, 125, 375), /100..300.*requested 99/);
'''
        self.run_card_functions(harness, 'cardLayout', 'cardStripPixels')

    def test_explicit_sizes_exclude_automatic_content_height(self):
        self.assertEqual(explicit_card_strip_sizes(ET.fromstring(workbook(250))),
                         {('Sheet 1', 'left', 0): 250})

    def session(self, size, native_result=True, update=True):
        owner = self
        session = object.__new__(TableauSession)
        session.ui_busy = nullcontext()
        session.current = size
        session.calls = []
        session.workbook_document = lambda: (minidom.parseString(workbook(session.current)), {})

        class Ui:
            @contextmanager
            def operation(self, **kwargs):
                yield {}

            def call(self, name, arg, timeout):
                owner.assertEqual(name, 'resizeCardStrip')
                owner.assertEqual(arg['worksheetName'], 'Sheet 1')
                session.calls.append(arg)
                if native_result and update:
                    session.current = arg['size']
                return native_result if isinstance(native_result, dict) else {'resized': native_result}

        session.desktop_ui = lambda: Ui()
        return session

    def test_restores_only_a_changed_explicit_size_without_activating_sheets(self):
        session = self.session(248)
        session.restore_card_strip_sizes(minidom.parseString(workbook(250)))
        self.assertEqual(session.current, 250)
        self.assertEqual(len(session.calls), 1)
        session.restore_card_strip_sizes(minidom.parseString(workbook(250)))
        self.assertEqual(len(session.calls), 1)

    def test_keeps_document_semantics_when_the_card_has_no_live_boundary(self):
        session = self.session(29, native_result=False)
        session.restore_card_strip_sizes(minidom.parseString(workbook(31)))
        self.assertEqual(session.current, 29)

    def test_optional_restoration_reports_a_readback_mismatch_without_failing_import(self):
        session = self.session(248, update=False)
        warnings = session.restore_card_strip_sizes(minidom.parseString(workbook(250)))
        self.assertEqual(warnings[0]['code'], 'native-card-strip-readback-mismatch')
        self.assertIn('250 was not restored', warnings[0]['message'])
        self.assertIn('248', warnings[0]['message'])

    def test_legacy_out_of_range_geometry_warns_without_blocking_import(self):
        session = self.session(310, native_result={'resized': False, 'reason': 'native-size-limit',
                                                   'minimum': 100, 'maximum': 300}, update=False)
        warnings = session.restore_card_strip_sizes(minidom.parseString(workbook(312)))
        self.assertEqual(session.current, 310)
        self.assertEqual(warnings[0]['code'], 'native-card-strip-size-limit')
        self.assertIn('312 was not restored', warnings[0]['message'])
        self.assertIn('100..300', warnings[0]['message'])
        session.active_sheet = lambda: 'Sheet 1'
        session.hidden_sheets = lambda: set()
        session.request = lambda *args, **kwargs: (200, {}, json.dumps({'id': 'apply-1',
                                                                       'state': 'SUCCEEDED'}).encode())
        request = type('Request', (), {'user_agent': 'unit-test'})()
        status, _, body = session.post_document(request, minidom.parseString(workbook(312)))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['state'], 'SUCCEEDED')
        self.assertEqual(json.loads(body)['warnings'][0]['code'], 'native-card-strip-size-limit')

    def test_hidden_layout_unavailable_warns_without_blocking_semantic_import(self):
        session = self.session(204, native_result={'resized': False, 'reason': 'layout-unavailable'}, update=False)
        warnings = session.restore_card_strip_sizes(minidom.parseString(workbook(206)))
        self.assertEqual(session.current, 204)
        self.assertEqual(warnings[0]['code'], 'native-card-strip-layout-unavailable')
        self.assertIn('206 was not restored', warnings[0]['message'])


if __name__ == '__main__':
    main()
