"""Drive Tableau Desktop 2026.3.0's own File-menu actions for save, close and workbook export.

The tabui save/close commands need a native Workspace pointer that the External API's JSON cannot
carry, so the bridge triggers the same QAction Tableau's File menu triggers. Each File-menu action
holds Tableau's ActionData in its QVariant data(); the command id inside it identifies the action
independently of the UI language. Actions run on the GUI thread through a user32 timer on the main
window; a modal dialog opened by an action runs a nested message loop in which later timer jobs still
execute, so every job reports its own result. A triggered action defers its command, so an operation
is done when CommandsController::FetchDocumentAndDoOne returns for that command id (after any prompt
it showed was answered); Workspace::CloseWorkbook marks a close that really happened.

Tableau's file dialogs are answered by replacing TableauFileDialog::GetSaveFilePath and GetOpenFilePath: while a path is
armed for the current request, the next call returns it (Tableau picks the file format from its
extension); unarmed calls show the real dialog. While an operation runs, a monitor timer records the
active modal widget for the API's blockingWindows. In guarded mode (workbook exports, which must never
show a dialog) it accepts the PDF options dialog with "entire workbook" and closes any other modal
dialog, and an unarmed file dialog is cancelled instead of shown.

Every NativeFunction that calls into Tableau save, close or trigger code lets C++ exceptions propagate:
Tableau throws and catches first-chance exceptions internally during a save.
"""

from contextlib import contextmanager
import hashlib
import itertools
import threading

import frida


MODULE_HASHES = {
    "tabdoc.dll": "4e24bcd7b824148f01dae14d9cf4b78e543b66b9e8ea7109320673b744ff1f83",
    "tabui.dll": "2af2cfabad7fb937ce78a7218f72ed99abf712f1f1663fec0ab8d67bd6802f50",
    "tabdesktopui.dll": "c517ac01bd116d21d6c53c98df0762208f0364af246c62ace3f5f1702981794d",
    "tabcoreplatform.dll": "a5d545a31dd282b6a53f590584b9a54ad714be20851c1857bb3f28b37d9b5f90",
    "Qt6Core.dll": "85ce0225ebd19ae8b37db7c90b77e2eb4705a64a1544779f49ddf5ed533bad5b",
    "Qt6Gui.dll": "f2863bda17ad91ad7267f87177a7ae97928f4f885d27c3570c7caed8eb6f4ab6",
    "Qt6Widgets.dll": "9940cdcc3914a058c99b1523b9ce2c6eea2f40a3ed91aac69ab02145976f9234",
}

# Command ids carried by Tableau's File-menu actions (ActionData), as lowercase hex.
SAVE_WORKBOOK = "183b22c3e1d2d086"          # tabui:save-workbook
SAVE_AS_WORKBOOK = "183bcbb22782027d"       # tabui:save-as-workbook
CLOSE_WORKBOOK = "183bba5bedee124c"         # tabui:close-workbook
EXPORT_PACKAGED_WORKBOOK = "183bdc180488b6b4"
PRINT_TO_PDF = "183b266cde26c31c"
# File > Page Setup opens the native PageSetupDialog for the active sheet.
PAGE_SETUP = "183bf1675af082ad"
# Data > <data source> > Close: tabui:close-datasource-ui takes {datasource, workspace}, so it runs by triggering the
# action inside the data source's own submenu of the Data menu (titled with the caption).
CLOSE_DATASOURCE = "183bff1d02b4785e"
# Data > <data source> > Extract Data... (tabui:extract-ui): opens the Extract Data dialog (a web page without Qt
# buttons); closing the dialog runs tabdoc:extract, which takes pointers JSON cannot carry (extract-attr).
EXTRACT_DATASOURCE = "183b31b380d8fd62"
# Data > <data source> > Rename...: opens the native Rename Data Source dialog (Name field, OK).
RENAME_DATASOURCE = "183b09614a83ed4c"
# Data > <data source> > Extract > Remove (tabui:remove-extract-ui), inside the data source's own menu.
REMOVE_EXTRACT = "183ba5219c0feff9"
# Data > <data source> > Extract > Use Extract (tabui:use-extract-ui): switches the data source between its file and
# its extract.
USE_EXTRACT = "183b104401a5951a"
# Data > <data source> > Edit Data Source... (tabui:edit-datasource-ui): shows that data source's page. Commands that act
# on "the data source being edited" (desktop-edit-connection, the object model commands) use the page's data source.
EDIT_DATASOURCE = "183bce051c78fbe8"
# Worksheet > Auto Updates > Auto Update Worksheet and Run Update > Update Worksheet.
AUTO_UPDATE_WORKSHEET = "212ef821874ed1"
RUN_UPDATE_WORKSHEET = "212ed293ac62cf"
# Worksheet menu actions by the tabui command they run. Their commands take a workspace object that JSON cannot
# carry, so they run by triggering the action (Worksheet > Show Title toggles the title card, no arguments).
UI_COMMANDS = {
    "view-title-card": "183b455b0ac356c6",
    "view-marks-shelf": "183b7ac0424066aa",
    "view-filters-shelf": "183bd3b5f8e552cd",
    "view-pages-shelf": "183b76e3f76ba578",
    "view-rows-shelf": "183bb34a58c3fb17",
    "view-columns-shelf": "183b84bbb7d0c57d",
    "view-summary-card": "183b5929b2594f8d",
    "view-caption-card": "183b199e57f63941",
    "reset-cards": "183bf22b2bcb9077",
    "presentation-mode": "183be4bb97438e28",
}

SCRIPT = r"""
const doc = Process.getModuleByName('tabdoc.dll');
const ui = Process.getModuleByName('tabui.dll');
const desktopUi = Process.getModuleByName('tabdesktopui.dll');
const platform = Process.getModuleByName('tabcoreplatform.dll');
const core = Process.getModuleByName('Qt6Core.dll');
const gui = Process.getModuleByName('Qt6Gui.dll');
const widgets = Process.getModuleByName('Qt6Widgets.dll');
const user = Process.getModuleByName('user32.dll');
const PROPAGATE = {exceptions: 'propagate'};
const fn = (module, name, ret, args, options) => new NativeFunction(module.getExportByName(name), ret, args, options || {});

const mainWindow = fn(ui, '?Get@MainWindow@@SAAEAV1@XZ', 'pointer', []);
const getWorkspace = fn(ui, '?GetWorkspace@MainWindow@@QEBAPEAVWorkspace@@XZ', 'pointer', ['pointer']);
const getSavePath = fn(ui, '?GetSavePath@Workspace@@QEBA?AVTString@@XZ', 'pointer', ['pointer', 'pointer']);
const tstring = fn(platform, '??0TString@@QEAA@PEB_WH@Z', 'pointer', ['pointer', 'pointer', 'int']);
const tstringDtor = fn(platform, '??1TString@@QEAA@XZ', 'void', ['pointer']);
const tstringData = fn(platform, '?data@TString@@QEBAPEB_SXZ', 'pointer', ['pointer']);
const tstringLength = fn(platform, '?length@TString@@QEBAHXZ', 'int', ['pointer']);
const tpath = fn(platform, '??0TPath@@QEAA@AEBVTString@@@Z', 'pointer', ['pointer', 'pointer']);
const children = fn(core, '?children@QObject@@QEBAAEBV?$QList@PEAVQObject@@@@XZ', 'pointer', ['pointer']);
const objectName = fn(core, '?objectName@QObject@@QEBA?AVQString@@XZ', 'pointer', ['pointer', 'pointer']);
const utf16 = fn(core, '?utf16@QString@@QEBAPEBGXZ', 'pointer', ['pointer']);
const qstringDtor = fn(core, '??1QString@@QEAA@XZ', 'void', ['pointer']);
const variantDtor = fn(core, '??1QVariant@@QEAA@XZ', 'void', ['pointer']);
const actionData = fn(gui, '?data@QAction@@QEBA?AVQVariant@@XZ', 'pointer', ['pointer', 'pointer']);
const actionText = fn(gui, '?text@QAction@@QEBA?AVQString@@XZ', 'pointer', ['pointer', 'pointer']);
const actionCheckable = fn(gui, '?isCheckable@QAction@@QEBA_NXZ', 'bool', ['pointer']);
const actionChecked = fn(gui, '?isChecked@QAction@@QEBA_NXZ', 'bool', ['pointer']);
const trigger = fn(gui, '?trigger@QAction@@QEAAXXZ', 'void', ['pointer'], PROPAGATE);
const menuTitle = fn(widgets, '?title@QMenu@@QEBA?AVQString@@XZ', 'pointer', ['pointer', 'pointer']);
const activeModal = fn(widgets, '?activeModalWidget@QApplication@@SAPEAVQWidget@@XZ', 'pointer', []);
const windowTitle = fn(widgets, '?windowTitle@QWidget@@QEBA?AVQString@@XZ', 'pointer', ['pointer', 'pointer']);
const isVisible = fn(widgets, '?isVisible@QWidget@@QEBA_NXZ', 'bool', ['pointer']);
const internalWinId = fn(widgets, '?internalWinId@QWidget@@QEBA_KXZ', 'pointer', ['pointer']);
const closeWidget = fn(widgets, '?close@QWidget@@QEAA_NXZ', 'bool', ['pointer'], PROPAGATE);
const messageText = fn(widgets, '?text@QMessageBox@@QEBA?AVQString@@XZ', 'pointer', ['pointer', 'pointer']);
const informativeText = fn(widgets, '?informativeText@QMessageBox@@QEBA?AVQString@@XZ', 'pointer', ['pointer', 'pointer']);
const labelText = fn(widgets, '?text@QLabel@@QEBA?AVQString@@XZ', 'pointer', ['pointer', 'pointer']);
const buttonText = fn(widgets, '?text@QAbstractButton@@QEBA?AVQString@@XZ', 'pointer', ['pointer', 'pointer']);
const setChecked = fn(widgets, '?setChecked@QAbstractButton@@QEAAX_N@Z', 'void', ['pointer', 'bool']);
const click = fn(widgets, '?click@QAbstractButton@@QEAAXXZ', 'void', ['pointer'], PROPAGATE);
const qstringFromUtf16 = fn(core, '?fromUtf16@QString@@SA?AV1@PEB_S_J@Z', 'pointer', ['pointer', 'pointer', 'int64']);
const lineEditSetText = fn(widgets, '?setText@QLineEdit@@QEAAXAEBVQString@@@Z', 'void', ['pointer', 'pointer'], PROPAGATE);
const setTimer = fn(user, 'SetTimer', 'pointer', ['pointer', 'pointer', 'uint', 'pointer']);
const killTimer = fn(user, 'KillTimer', 'bool', ['pointer', 'pointer']);

function qs(getter, object) {
    const value = Memory.alloc(32);
    getter(object, value);
    try { return utf16(value).readUtf16String(); } finally { qstringDtor(value); }
}
function readTString(value) {
    const length = tstringLength(value);
    return length ? tstringData(value).readUtf16String(length) : '';
}
function withTString(text, use) {
    const value = Memory.alloc(64);
    tstring(value, Memory.allocUtf16String(text), text.length);
    try { return use(value); } finally { tstringDtor(value); }
}
// MSVC RTTI of a polymorphic object: complete-object offset, class name and base classes.
function rtti(object) {
    const locator = object.readPointer().sub(Process.pointerSize).readPointer();
    const image = locator.sub(locator.add(20).readU32());
    const typeName = rva => image.add(rva).add(16).readCString();
    const hierarchy = image.add(locator.add(16).readU32());
    const list = image.add(hierarchy.add(12).readU32());
    const bases = [];
    for (let i = 0; i < Math.min(hierarchy.add(8).readU32(), 64); i++) {
        const descriptor = image.add(list.add(i * 4).readU32());
        bases.push({name: typeName(descriptor.readU32()), offset: descriptor.add(8).readS32()});
    }
    return {offsetInComplete: locator.add(4).readU32(), className: typeName(locator.add(12).readU32()), bases};
}
const plainName = decorated => decorated.slice(4, -2).split('@').reverse().join('::');
const derives = (info, name) => info.bases.some(base => base.name === '.?AV' + name + '@@');
function childList(object) {
    const list = children(object);
    const count = list.add(16).readS64().toNumber();
    if (count < 1 || count > 4000) return [];
    const items = list.add(8).readPointer();
    return Array.from({length: count}, (_, i) => items.add(i * 8).readPointer());
}
function* descendants(root, limit) {
    const stack = [root], seen = new Set();
    while (stack.length && seen.size < limit) {
        const object = stack.pop();
        if (seen.has(object.toString())) continue;
        seen.add(object.toString());
        let info;
        try { info = rtti(object); } catch (e) { continue; }
        yield [object, info];
        stack.push(...childList(object));
    }
}
// MainWindow::Get returns a subobject of TMainWindow; QObject/QWidget sit at offset 0 of the complete object.
function mainWidget() {
    const main = mainWindow();
    const complete = main.sub(rtti(main).offsetInComplete);
    const info = rtti(complete);
    if (!info.bases.some(base => base.name === '.?AVQWidget@@' && base.offset === 0)) {
        throw new Error('Unexpected main window layout: ' + info.className);
    }
    return complete;
}
// A File-menu action's QVariant holds Tableau's ActionData, stored shared: payload = p + p[4..8],
// and the command id is the uint64 at payload + 8.
function commandId(action) {
    const variant = Memory.alloc(64);
    actionData(action, variant);
    try {
        if (variant.add(24).readU64().and(1).toNumber() !== 1) return null;
        const shared = variant.readPointer();
        return shared.add(shared.add(4).readS32()).add(8).readU64().toString(16);
    } finally { variantDtor(variant); }
}
// The actions carrying `command` with the titles of the QMenus that own each, innermost first (the Data menu has
// one submenu per data source, titled with its caption, each holding the same Close command, and a nested
// Extract submenu holding Remove and Refresh).
function actionsOf(command) {
    const found = [], stack = [[mainWidget(), []]], seen = new Set();
    while (stack.length && seen.size < 20000) {
        const [object, menus] = stack.pop();
        if (seen.has(object.toString())) continue;
        seen.add(object.toString());
        let info;
        try { info = rtti(object); } catch (e) { continue; }
        let owners = menus;
        if (derives(info, 'QMenu')) owners = [stripMnemonic(qs(menuTitle, object)), ...menus];
        if (derives(info, 'QAction')) {
            let id = null;
            try { id = commandId(object); } catch (e) {}
            if (id === command) found.push({action: object, menus: owners});
        }
        for (const child of childList(object)) stack.push([child, owners]);
    }
    return found;
}
function findAction(command, title, label) {
    const found = actionsOf(command).filter(({action, menus}) =>
        (!title || menus.includes(title)) && (!label || stripMnemonic(qs(actionText, action)) === label));
    if (found.length && (!label || found.length === 1)) return found[0].action;
    throw new Error('Tableau has no unique menu action for command ' + command +
        (title ? ' in the menu ' + title : '') + (label ? ' labelled ' + label : ''));
}
const dialogSessions = new Map();
let dialogSerial = 0;
function sessionId(prefix, key) {
    if (!dialogSessions.has(key)) dialogSessions.set(key, prefix + '-' + (++dialogSerial));
    return dialogSessions.get(key);
}
const stripMnemonic = text => text.replace(/&(.)/g, '$1');
function describe(widget) {
    const info = rtti(widget);
    const entry = {
        objectName: qs(objectName, widget), title: qs(windowTitle, widget), className: plainName(info.className),
        sessionId: sessionId('qt', widget.toString()), revision: 1, family: derives(info, 'QFileDialog') ? 'file' : 'qt',
        mode: 'modal', status: 'active',
    };
    const isMessageBox = derives(info, 'QMessageBox');
    if (isMessageBox) {
        entry.messageText = qs(messageText, widget);
        const informative = qs(informativeText, widget);
        if (informative) entry.informativeText = informative;
    }
    const buttons = [], labels = [];
    for (const [object, child] of descendants(widget, 2000)) {
        if (object.equals(widget) || !derives(child, 'QWidget') || !isVisible(object)) continue;
        if (derives(child, 'QAbstractButton')) {
            const text = stripMnemonic(qs(buttonText, object));
            if (text) buttons.push(text);
        } else if (!isMessageBox && derives(child, 'QLabel')) {
            const text = qs(labelText, object);
            if (text) labels.push(text);
        }
    }
    if (!isMessageBox && labels.length) entry.messageText = labels.join('\n');
    entry.buttons = buttons;
    const progress = derives(info, 'QProgressDialog') || /Progress/i.test(info.className);
    return {entry, progress, messageBox: isMessageBox, pdfOptions: info.className === '.?AVExportPdfDialog@@'};
}
function namedChild(root, name) {
    for (const [object] of descendants(root, 2000)) {
        let value = null;
        try { value = qs(objectName, object); } catch (e) {}
        if (value === name) return object;
    }
    throw new Error('The dialog has no ' + name);
}

// GUI-thread jobs ---------------------------------------------------------------------------
let window = null;
const TIMER_BASE = 0x7a5b0000;
let timerSerial = 0;
const queued = new Map();
const jobs = {
    checkedAction: arg => {
        const matching = actionsOf(arg.command).filter(({action, menus}) =>
            menus.includes(arg.menu) && actionCheckable(action) && stripMnemonic(qs(actionText, action)) === arg.label);
        const states = new Set(matching.map(({action}) => actionChecked(action)));
        if (states.size !== 1) throw new Error('No unambiguous checked state for Tableau action ' + arg.label);
        return Boolean(states.values().next().value);
    },
    state: () => {
        const workspace = getWorkspace(mainWindow());
        if (workspace.isNull()) return {workspace: false, savePath: null};
        const value = Memory.alloc(64);
        getSavePath(workspace, value);
        try { return {workspace: true, savePath: readTString(value)}; } finally { tstringDtor(value); }
    },
    // arg: a command id, or [command id, title of its menu, optional action label].
    trigger: arg => {
        const [command, title, label] = Array.isArray(arg) ? arg : [arg, null];
        trigger(findAction(command, title, label));
        return {};
    },
    actionMenus: command => actionsOf(command).map(entry => entry.menus),
    // Whether the Data Source page (the Data Source tab's ConnectToDataTabWindow) is showing instead of a sheet.
    uiMode: () => {
        for (const [object, info] of descendants(mainWidget(), 40000)) {
            if (!derives(info, 'QWidget') || qs(objectName, object) !== 'ConnectToDataTabWindow') continue;
            return {found: true, dataSourcePage: isVisible(object)};
        }
        return {found: false, dataSourcePage: false};
    },
    // The modal Qt dialog on top (and a native file dialog Tableau shows), as the API's dialog list describes it.
    dialogs: () => {
        const widget = activeModal(), found = [];
        if (!widget.isNull()) {
            const seen = describe(widget);
            found.push({...seen.entry, progress: seen.progress});
        }
        if (fileDialog !== null && !found.some(entry => entry.family === 'file')) found.push(fileDialog);
        return found;
    },
    // Click the visible button of the top modal Qt dialog whose label (without its mnemonic) is `button`, ignoring case.
    pressDialog: button => {
        const widget = activeModal();
        if (widget.isNull()) return {pressed: false, reason: 'no-dialog'};
        const entry = describe(widget).entry;
        const wanted = button.toLowerCase();
        for (const [object, child] of descendants(widget, 2000)) {
            if (object.equals(widget) || !derives(child, 'QAbstractButton') || !isVisible(object)) continue;
            if (stripMnemonic(qs(buttonText, object)).toLowerCase() !== wanted) continue;
            click(object);
            return {pressed: true, window: entry};
        }
        return {pressed: false, reason: 'no-button', window: entry};
    },
    // Put `text` into the visible line edit of the top modal Qt dialog (a dialog with a single Name field).
    setDialogText: text => {
        const widget = activeModal();
        if (widget.isNull()) return {typed: false, reason: 'no-dialog'};
        const entry = describe(widget).entry;
        const edits = [...descendants(widget, 2000)].filter(([object, child]) =>
            derives(child, 'QLineEdit') && isVisible(object));
        if (edits.length !== 1) return {typed: false, reason: 'line-edits:' + edits.length, window: entry};
        const value = Memory.alloc(32), chars = Memory.allocUtf16String(text);
        qstringFromUtf16(value, chars, text.length);
        try { lineEditSetText(edits[0][0], value); } finally { qstringDtor(value); }
        return {typed: true, window: entry};
    },
    // Set the checkboxes and radio choices of File > Page Setup and press its own OK button.
    applyPageSetup: controls => {
        const widget = activeModal();
        if (widget.isNull()) return false;
        if (qs(objectName, widget) !== 'PageSetupDialog') throw new Error('Expected the Page Setup dialog');
        const buttons = Object.entries(controls).map(([name, value]) => [namedChild(widget, name), value]);
        const ok = namedChild(widget, 'm_buttonBoxOk');
        for (const [button] of buttons) {
            if (!derives(rtti(button), 'QAbstractButton')) throw new Error('Page Setup control is not a button');
        }
        for (const [button, value] of buttons) setChecked(button, value ? 1 : 0);
        click(ok);
        return true;
    },
    // Close the modal dialog a command left behind that is no error report (an Edit dialog Tableau shows after its web
    // view loaded, once the command that opened it has returned); a message box or a progress dialog stays.
    closeStale: () => {
        const widget = activeModal();
        if (widget.isNull()) return {closed: false};
        const seen = describe(widget);
        if (seen.messageBox || seen.progress || seen.entry.family === 'file') return {closed: false, window: seen.entry};
        closeWidget(widget);
        return {closed: true, window: seen.entry};
    },
};

// CardManager owns the live strip layout. Workbook imports do not synchronize a strip whose
// widgets already exist. Send the same mouse events as a resize, in the owned GUI thread.
const cardMouse = fn(gui, '??0QMouseEvent@@QEAA@W4Type@QEvent@@AEBVQPointF@@11W4MouseButton@Qt@@V?$QFlags@W4MouseButton@Qt@@@@V?$QFlags@W4KeyboardModifier@Qt@@@@PEBVQPointingDevice@@@Z',
    'pointer', ['pointer', 'int', 'pointer', 'pointer', 'pointer', 'int', 'int', 'int', 'pointer']);
const cardMouseDtor = fn(gui, '??1QMouseEvent@@UEAA@XZ', 'void', ['pointer']);
const deliverEvent = fn(core, '?sendEvent@QCoreApplication@@SA_NPEAVQObject@@PEAVQEvent@@@Z', 'bool', ['pointer', 'pointer'], PROPAGATE);
const primaryDevice = fn(gui, '?primaryPointingDevice@QPointingDevice@@SAPEBV1@AEBVQString@@@Z', 'pointer', ['pointer']);
const cardGlobal = fn(widgets, '?mapToGlobal@QWidget@@QEBA?AVQPointF@@AEBV2@@Z', 'pointer', ['pointer', 'pointer', 'pointer']);
let cardCursor = null;
let cardCursorThread = null;
// CardManager also consults QCursor::pos while handling the event. Answer only synchronous
// reads made by this job; this never moves the system cursor or changes another desktop.
Interceptor.attach(gui.getExportByName('?pos@QCursor@@SA?AVQPoint@@XZ'), {
    onEnter(args) { this.result = args[0]; },
    onLeave() {
        if (cardCursor !== null && Process.getCurrentThreadId() === cardCursorThread) {
            this.result.writeS32(cardCursor[0]);
            this.result.add(4).writeS32(cardCursor[1]);
        }
    },
});
const activeWorksheetWidget = fn(ui, '?GetActiveWorksheetWidget@MainWindow@@QEBAPEAVWorksheetWidget@@XZ', 'pointer', ['pointer']);
const sheetWidgetByName = fn(ui, '?GetOrCreateSheetWidgetByName@MainWindow@@QEBAPEAVBaseSheetWidget@@AEBVTString@@@Z', 'pointer', ['pointer', 'pointer'], PROPAGATE);
function cardWorksheet(arg) {
    // QObject::objectName keeps the creation-time name after rename-sheet. Tableau's registry
    // resolves the current sheet identity, including when a different sheet reuses that name.
    const named = withTString(arg.worksheetName, value => sheetWidgetByName(mainWindow(), value));
    if (named.isNull() || rtti(named).className !== '.?AVWorksheetWidget@@') throw new Error('The requested sheet has no worksheet widget.');
    if (!arg.active) return named;
    const active = activeWorksheetWidget(mainWindow());
    if (active.isNull() || !active.equals(named)) throw new Error('The requested worksheet is not the active worksheet.');
    return active;
}
function cardManager(worksheet) {
    const manager = [...descendants(worksheet, 20000)].find(([object, info]) => info.className === '.?AVCardManager@@');
    if (!manager) throw new Error('The worksheet has no CardManager.');
    return manager[0];
}
function cardStrip(m, arg) {
    // Tableau 2026.3.0, guarded by MODULE_HASHES: vector<Edge> at 0x48, Edge 0x30 bytes;
    // Edge contains its rectangle, direction, vector<Strip> at 0x18. Strip is 0x40 bytes,
    // with rectangle, direction, current thickness, minimum thickness, and card pointers.
    const begin = m.add(0x48).readPointer(), end = m.add(0x50).readPointer();
    const count = end.sub(begin).toInt32() / 0x30;
    if (!Number.isInteger(count) || count < 1 || count > 4) throw new Error('Unexpected CardManager edges.');
    const direction = {left: 76, right: 82, top: 84, bottom: 66}[arg.edge];
    let strip = null;
    for (let i = 0; i < count; i++) {
        const edge = begin.add(i * 0x30);
        if (edge.add(0x10).readS32() !== direction) continue;
        const strips = edge.add(0x18).readPointer(), last = edge.add(0x20).readPointer();
        const n = last.sub(strips).toInt32() / 0x40;
        if (!Number.isInteger(n) || n < 1 || n > 100 || arg.index >= n) throw new Error('Unexpected CardManager strips.');
        strip = strips.add(arg.index * 0x40);
    }
    if (strip === null) throw new Error('The requested card edge is absent.');
    return strip;
}
function cardStripPixels(size, scale, minimum, maximum) {
    const target = Math.ceil(size * scale);
    if (!Number.isSafeInteger(target) || target > 2147483647) throw new Error('The requested size exceeds Tableau\'s live pixel range.');
    if (target < minimum || target > maximum) throw new Error(`The strip native range is ${Math.ceil(minimum / scale)}..${Math.floor(maximum / scale)} workbook pixels (${minimum}..${maximum} live pixels); requested ${size}.`);
    return target;
}
function cardLayout(arg) {
    let worksheet = cardWorksheet(arg), m = cardManager(worksheet), strip = cardStrip(m, arg);
    // A newly created/imported worksheet can still have its Qt layout queued. Deliver pending
    // events once, excluding user input, before using that geometry; never retry the resize.
    if (arg.card !== 'title' && strip.add(0x14).readS32() === 0) {
        fn(core, '?processEvents@QCoreApplication@@SAXV?$QFlags@W4ProcessEventsFlag@QEventLoop@@@@@Z', 'void', ['uint'], PROPAGATE)(1);
        worksheet = cardWorksheet(arg); m = cardManager(worksheet); strip = cardStrip(m, arg);
    }
    return {worksheet, m, strip};
}
// Edit Aliases dialog (tabdoc edit-aliases-dialog, objectName EditAliasesDialog): its table's model is a
// QSortFilterProxyModel with the member in column 0 and the editable alias in column 2. The dialog's own OK
// commits through tabdoc commit-alias-changes. arg: {aliases: {member: alias}, accept: bool}; an empty alias
// clears the member's alias. Returns the members it set, the members the dialog lacks and every member's alias.
const itemModel = fn(widgets, '?model@QAbstractItemView@@QEBAPEAVQAbstractItemModel@@XZ', 'pointer', ['pointer']);
const proxyIndex = fn(core, '?index@QSortFilterProxyModel@@UEBA?AVQModelIndex@@HHAEBV2@@Z', 'pointer', ['pointer', 'pointer', 'int', 'int', 'pointer']);
const proxyData = fn(core, '?data@QSortFilterProxyModel@@UEBA?AVQVariant@@AEBVQModelIndex@@H@Z', 'pointer', ['pointer', 'pointer', 'pointer', 'int']);
const proxyRows = fn(core, '?rowCount@QSortFilterProxyModel@@UEBAHAEBVQModelIndex@@@Z', 'int', ['pointer', 'pointer']);
const proxySet = fn(core, '?setData@QSortFilterProxyModel@@UEAA_NAEBVQModelIndex@@AEBVQVariant@@H@Z', 'bool', ['pointer', 'pointer', 'pointer', 'int'], PROPAGATE);
const variantToString = fn(core, '?toString@QVariant@@QEBA?AVQString@@XZ', 'pointer', ['pointer', 'pointer']);
const qstringCtor = fn(core, '??0QString@@QEAA@PEBVQChar@@_J@Z', 'pointer', ['pointer', 'pointer', 'int64']);
const variantFromString = fn(core, '??0QVariant@@QEAA@AEBVQString@@@Z', 'pointer', ['pointer', 'pointer']);
jobs.setAliases = arg => {
    const widget = activeModal();
    if (widget.isNull() || qs(objectName, widget) !== 'EditAliasesDialog') return null;
    const model = itemModel(namedChild(widget, 'table'));
    const root = Memory.alloc(32), index = Memory.alloc(32), data = Memory.alloc(32);
    root.writeS32(-1); root.add(4).writeS32(-1);
    const cell = (row, column) => {
        proxyIndex(model, index, row, column, root);
        proxyData(model, data, index, 2);
        try { return qs(variantToString, data); } finally { variantDtor(data); }
    };
    const rows = proxyRows(model, root), set = [], missing = new Set(Object.keys(arg.aliases));
    for (let row = 0; row < rows; row++) {
        const member = cell(row, 0);
        if (!Object.prototype.hasOwnProperty.call(arg.aliases, member)) continue;
        const text = arg.aliases[member], name = Memory.alloc(32);
        qstringCtor(name, Memory.allocUtf16String(text), text.length);
        variantFromString(data, name);
        proxyIndex(model, index, row, 2, root);
        try { if (proxySet(model, index, data, 2)) set.push(member); } finally { variantDtor(data); qstringDtor(name); }
        missing.delete(member);
    }
    const aliases = {};
    for (let row = 0; row < rows; row++) aliases[cell(row, 0)] = cell(row, 2).trim();
    if (arg.accept && missing.size === 0) click(namedChild(widget, 'm_buttonBoxOk'));
    else closeWidget(widget);
    return {set, missing: [...missing], aliases};
};
jobs.resizeCardStrip = arg => {
    if (arg.size === 2147483647) return {resized: false, reason: 'automatic-content-height'};
    const {m, strip} = cardLayout(arg);
    const side = arg.edge === 'left' || arg.edge === 'right';
    const scale = fn(Process.getModuleByName('tabwidgets.dll'), '?DpiScaleFactorQtScalingAware@@YAMAEBVQPaintDevice@@@Z',
        'float', ['pointer'])(m.add(16));
    if (!(scale > 0 && scale < 10)) throw new Error('Unexpected Tableau DPI scale.');
    const current = strip.add(0x14).readS32();
    if (current === 0 && arg.card === 'title') return {resized: false, reason: 'title-inside-visual-canvas'};
    if (current === 0 && !arg.active) return {resized: false, reason: 'layout-unavailable'};
    if (current === 0) throw new Error(`The ${arg.card} strip has zero live thickness; its layout cannot be resized.`);
    const minimum = strip.add(0x18).readS32();
    // CardManager's own drag clamp reads this ICardWindowContainer metric (11: side, 13: top/bottom).
    const container = m.add(0x28);
    const metric = new NativeFunction(container.readPointer().add(0x38).readPointer(), 'int', ['pointer', 'int']);
    const maximum = metric(container, side ? 11 : 13);
    if (!(minimum > 0 && maximum >= minimum)) throw new Error('Unexpected CardManager size limits.');
    let target;
    try { target = cardStripPixels(arg.size, scale, minimum, maximum); }
    catch (error) {
        const requestedPixels = Math.ceil(arg.size * scale);
        if (arg.active) {
            if (requestedPixels > maximum && requestedPixels <= 2147483647) {
                // A saved strip can be larger than the interactive drag limit.
                return {resized: false, reason: 'above-native-drag-maximum'};
            }
            throw error;
        }
        return {resized: false, reason: 'native-size-limit', requested: arg.size,
            minimum: Math.ceil(minimum / scale), maximum: Math.floor(maximum / scale)};
    }
    const rect = [0, 4, 8, 12].map(offset => strip.add(offset).readS32());
    const x = side ? (arg.edge === 'left' ? rect[2] : rect[0]) : Math.floor((rect[0] + rect[2]) / 2);
    const y = side ? Math.floor((rect[1] + rect[3]) / 2) : (arg.edge === 'top' ? rect[3] : rect[1]);
    const sign = arg.edge === 'right' || arg.edge === 'bottom' ? -1 : 1;
    const dx = side ? sign * (target - current) : 0, dy = side ? 0 : sign * (target - current);
    const empty = Memory.alloc(24), device = primaryDevice(empty);
    function event(type, x, y, button, buttons) {
        const value = Memory.alloc(160), local = Memory.alloc(16), global = Memory.alloc(16);
        local.writeDouble(x); local.add(8).writeDouble(y);
        cardGlobal(m, global, local);
        cardCursor = [Math.round(global.readDouble()), Math.round(global.add(8).readDouble())];
        cardCursorThread = Process.getCurrentThreadId();
        cardMouse(value, type, local, local, global, button, buttons, 0, device);
        try { deliverEvent(m, value); } finally { cardMouseDtor(value); cardCursor = null; cardCursorThread = null; }
    }
    if (current !== target) {
        event(5, x, y, 0, 0);
        event(2, x, y, 1, 1);
        try { event(5, x + dx, y + dy, 0, 1); }
        finally { event(3, x + dx, y + dy, 1, 0); }
    }
    return {resized: true, scale, requestedPixels: target, actualPixels: strip.add(0x14).readS32()};
};
const widgetGeometry = fn(widgets, '?geometry@QWidget@@QEBAAEBVQRect@@XZ', 'pointer', ['pointer']);
const widgetWindow = fn(widgets, '?window@QWidget@@QEBAPEAV1@XZ', 'pointer', ['pointer']);
const windowClientRect = fn(user, 'GetClientRect', 'bool', ['pointer', 'pointer']);
const postWindowMessage = fn(user, 'PostMessageW', 'bool', ['pointer', 'uint', 'pointer', 'pointer']);

function widgetOrigin(widget) {
    const origin = Memory.alloc(16), global = Memory.alloc(16);
    origin.writeDouble(0); origin.add(8).writeDouble(0);
    cardGlobal(widget, global, origin);
    return [global.readDouble(), global.add(8).readDouble()];
}
function widgetSize(widget) {
    const rect = widgetGeometry(widget);
    return [rect.add(8).readS32() - rect.readS32() + 1, rect.add(12).readS32() - rect.add(4).readS32() + 1];
}
jobs.markLabelGeometry = arg => {
    const manager = cardManager(cardWorksheet({worksheetName: arg.worksheetName, active: true}));
    const matches = [...descendants(manager, 20000)].filter(([object, info]) =>
        info.className === '.?AVVisualCanvas@@' && qs(objectName, object) === 'm_visualCanvas' && isVisible(object));
    if (matches.length !== 1) throw new Error('The active worksheet does not have one visible VisualCanvas.');
    const scenes = [...descendants(matches[0][0], 200)].filter(([object, info]) =>
        info.className === '.?AVSceneWidget@@' && isVisible(object));
    if (scenes.length !== 1) throw new Error('The active worksheet does not have one visible SceneWidget.');
    const scene = scenes[0][0], window = widgetWindow(scene), hwnd = internalWinId(window);
    if (hwnd.isNull() || !hwnd.equals(internalWinId(mainWidget()))) throw new Error('The scene is outside the main window.');
    const nativeRect = Memory.alloc(16);
    if (!windowClientRect(hwnd, nativeRect)) throw new Error('Cannot read the native client dimensions.');
    const [width, height] = widgetSize(scene), [windowWidth, windowHeight] = widgetSize(window);
    const [x, y] = widgetOrigin(scene), [windowX, windowY] = widgetOrigin(window);
    return {width, height, x: x - windowX, y: y - windowY,
        scaleX: nativeRect.add(8).readS32() / windowWidth, scaleY: nativeRect.add(12).readS32() / windowHeight};
};
jobs.postMarkLabelMouse = arg => {
    const message = {hover: 0x0200, press: 0x0201, move: 0x0200, release: 0x0202}[arg.phase];
    const buttons = arg.phase === 'press' || arg.phase === 'move' ? 1 : 0;
    const x = Math.round((arg.geometry.x + arg.x) * arg.geometry.scaleX);
    const y = Math.round((arg.geometry.y + arg.y) * arg.geometry.scaleY);
    if (!message || !Number.isInteger(x) || x < 0 || x > 32767 || !Number.isInteger(y) || y < 0 || y > 32767) {
        throw new Error('Label gesture is outside the native client coordinate range.');
    }
    const hwnd = internalWinId(mainWidget());
    // The native queue supplies Qt's mouse-button state and real event sequence classification.
    if (!postWindowMessage(hwnd, message, ptr(buttons), ptr((y << 16) | x))) {
        throw new Error('Tableau did not queue the label gesture.');
    }
    return true;
};

const runner = new NativeCallback((hwnd, message, timer, tick) => {
    killTimer(hwnd, timer);
    const job = queued.get(timer.toString());
    if (!job) return;
    queued.delete(timer.toString());
    let outcome;
    try { outcome = {ok: jobs[job.name](job.arg)}; } catch (e) { outcome = {error: String(e.stack || e)}; }
    send({type: 'job', id: job.id, ...outcome});
}, 'void', ['pointer', 'uint', 'pointer', 'uint']);
function schedule(id, name, arg) {
    const timer = ptr(TIMER_BASE + (timerSerial++ % 0xfff0));
    queued.set(timer.toString(), {id, name, arg});
    if (setTimer(window, timer, 1, runner).isNull()) {
        queued.delete(timer.toString());
        throw new Error('SetTimer failed on the Tableau main window');
    }
}

// Operation monitor ---------------------------------------------------------------------------
const MONITOR_TIMER = ptr(TIMER_BASE + 0xfffe);
let monitor = null;
const monitorTick = new NativeCallback((hwnd, message, timer, tick) => {
    if (monitor === null) { killTimer(hwnd, timer); return; }
    if (monitor.busy) return;
    monitor.busy = true;
    monitor.tickAt = Date.now();
    try {
        const widget = activeModal();
        if (monitor.closing !== null && !widget.equals(monitor.closing.widget)) {
            send({type: 'dialog-closed', title: monitor.closing.title});
            monitor.closing = null;
        }
        if (widget.isNull()) {
            // No modal: a widget address seen later belongs to a new dialog session.
            monitor.current = null;
            dialogSessions.clear();
            return;
        }
        const seen = describe(widget);
        monitor.current = seen;
        if (!monitor.seen.some(item => item.entry.sessionId === seen.entry.sessionId)) monitor.seen.push(seen);
        // press: {text a message box contains: label of the button to click}, for prompts an operation must accept.
        for (const [needle, label] of Object.entries(monitor.press || {})) {
            if (!(seen.entry.messageText || '').includes(needle) || !seen.entry.buttons.includes(label)) continue;
            monitor.events.push({kind: 'button-pressed', window: seen.entry, button: label});
            for (const [object, child] of descendants(widget, 2000)) {
                if (derives(child, 'QAbstractButton') && isVisible(object) && stripMnemonic(qs(buttonText, object)) === label) {
                    click(object);
                    return;
                }
            }
        }
        if (!monitor.guard || seen.progress) return;
        // A dialog the operation drives itself (its own commands fill and accept it) stays open.
        if (monitor.keep && seen.entry.objectName === monitor.keep) return;
        if (seen.pdfOptions && monitor.pdf) {
            monitor.pdf = false;
            setChecked(namedChild(widget, 'm_radioRangeAll'), 1);
            setChecked(namedChild(widget, 'm_checkOpenPdfFile'), 0);
            monitor.events.push({kind: 'pdf-options-accepted'});
            click(namedChild(widget, 'm_buttonBoxOk'));
            return;
        }
        monitor.events.push({kind: 'dialog-closed', window: seen.entry});
        monitor.closing = {widget, title: seen.entry.title};
        closeWidget(widget);
    } catch (e) {
        // Closing a dialog runs a nested event loop in which the operation can end (monitor null).
        if (monitor !== null) monitor.events.push({kind: 'monitor-error', message: String(e.stack || e)});
    } finally {
        if (monitor !== null) monitor.busy = false;
    }
}, 'void', ['pointer', 'uint', 'pointer', 'uint']);

// Command completion ----------------------------------------------------------------------------
// A File-menu action defers its command: the trigger returns first, then the GUI thread runs
// CommandsController::FetchDocumentAndDoOne(&commandId, ...), which shows any prompt and returns
// when the command is done. (Static, returns by value: args[0] is the hidden result.)
const expected = new Set();
Interceptor.attach(doc.getExportByName('?FetchDocumentAndDoOne@CommandsController@@SA?AV?$RefCntPtr@VParameters@@VRefCntObject@@@@AEB_KV?$RefCntPtr@$$CBVParameters@@VRefCntObject@@@@PEA_N_NPEAVexception_ptr@std@@@Z'), {
    onEnter(args) {
        if (expected.size === 0) return;
        const command = args[1].readU64().toString(16);
        if (!expected.has(command)) return;
        expected.delete(command);
        this.command = command;
        send({type: 'command', command, phase: 'begin'});
    },
    onLeave() {
        if (this.command) send({type: 'command', command: this.command, phase: 'end'});
    },
});
Interceptor.attach(ui.getExportByName('?CloseWorkbook@Workspace@@UEAAX_N@Z'), {
    onEnter() { if (monitor !== null) monitor.events.push({kind: 'workbook-closed'}); },
});

// File dialogs ----------------------------------------------------------------------------------
let armed = null;
let answered = [];
let fileDialog = null;
const fileDialogs = [];
const SIGNATURE = ['pointer', 'int', 'pointer', 'pointer', 'pointer', 'pointer', 'pointer'];
for (const name of desktopUi.enumerateExports().map(e => e.name).filter(n => n.startsWith('?GetSaveFilePath@TableauFileDialog@@'))) {
    const address = desktopUi.getExportByName(name);
    // (hidden TPath result, FileContext, format choices, title, directory, selected format, extra)
    const original = new NativeFunction(address, 'pointer', SIGNATURE, PROPAGATE);
    fileDialogs.push(name);
    Interceptor.replace(address, new NativeCallback(function (result, context, choices, title, directory, selected, extra) {
        let titleText = '';
        try { titleText = readTString(title); } catch (e) {}
        if (armed !== null) {
            const path = armed;
            armed = null;
            answered.push({path, context, title: titleText});
            withTString(path, value => tpath(result, value));
            return result;
        }
        if (monitor !== null && monitor.guard) {
            monitor.events.push({kind: 'file-dialog-cancelled', title: titleText});
            withTString('', value => tpath(result, value));
            return result;
        }
        fileDialog = {
            objectName: '', title: titleText, className: 'TableauFileDialog', sessionId: 'file-' + (++dialogSerial),
            revision: 1, family: 'file', mode: 'save', status: 'active', buttons: [],
        };
        if (monitor !== null) monitor.fileDialogs.push(fileDialog);
        try { return original(result, context, choices, title, directory, selected, extra); } finally { fileDialog = null; }
    }, 'pointer', SIGNATURE));
}
// The open dialog (GetOpenFilePath: Data > Edit Connection... on a file connection) is answered the same way:
// (hidden TPath result, FileContext, format choices, title, directory, parent widget).
const OPEN_SIGNATURE = ['pointer', 'int', 'pointer', 'pointer', 'pointer', 'pointer'];
for (const name of desktopUi.enumerateExports().map(e => e.name).filter(n => n.startsWith('?GetOpenFilePath@TableauFileDialog@@'))) {
    const address = desktopUi.getExportByName(name);
    const original = new NativeFunction(address, 'pointer', OPEN_SIGNATURE, PROPAGATE);
    fileDialogs.push(name);
    Interceptor.replace(address, new NativeCallback(function (result, context, choices, title, directory, parent) {
        let titleText = '';
        try { titleText = readTString(title); } catch (e) {}
        if (armed !== null) {
            const path = armed;
            armed = null;
            answered.push({path, context, title: titleText});
            withTString(path, value => tpath(result, value));
            return result;
        }
        if (monitor !== null && monitor.guard) {
            monitor.events.push({kind: 'file-dialog-cancelled', title: titleText});
            withTString('', value => tpath(result, value));
            return result;
        }
        fileDialog = {
            objectName: '', title: titleText, className: 'TableauFileDialog', sessionId: 'file-' + (++dialogSerial),
            revision: 1, family: 'file', mode: 'open', status: 'active', buttons: [],
        };
        if (monitor !== null) monitor.fileDialogs.push(fileDialog);
        try { return original(result, context, choices, title, directory, parent); } finally { fileDialog = null; }
    }, 'pointer', OPEN_SIGNATURE));
}
Interceptor.flush();

rpc.exports = {
    init() {
        const widget = mainWidget();
        window = internalWinId(widget);
        if (window.isNull()) throw new Error('The Tableau main window has no native window');
        return {window: window.toString(), fileDialogs};
    },
    run(id, name, arg) { schedule(id, name, arg); },
    expect(command) { expected.add(command); },
    unexpect(command) { expected.delete(command); },
    arm(path) { armed = path; answered = []; },
    disarm() { armed = null; return answered.splice(0); },
    monitorStart(guard, pdf, keep, press) {
        monitor = {guard, pdf, keep, press, busy: false, tickAt: 0, current: null, closing: null,
            seen: [], events: [], fileDialogs: []};
        dialogSessions.clear();
        if (setTimer(window, MONITOR_TIMER, 150, monitorTick).isNull()) throw new Error('SetTimer failed for the monitor');
    },
    monitorStop() {
        const report = monitor;
        monitor = null;
        killTimer(window, MONITOR_TIMER);
        return report === null ? null : {
            seen: report.seen.map(item => item.entry), events: report.events, fileDialogs: report.fileDialogs};
    },
    snapshot() {
        const blocking = [], progress = [];
        if (monitor !== null && monitor.current !== null) (monitor.current.progress ? progress : blocking).push(monitor.current.entry);
        // A Qt QFileDialog hosting the native dialog already reports it.
        if (fileDialog !== null && !blocking.some(entry => entry.family === 'file')) blocking.push(fileDialog);
        return {available: monitor !== null && Date.now() - monitor.tickAt < 1000, blocking, progress};
    },
    // Timers must not outlive the callbacks they call when the script unloads.
    dispose() {
        monitor = null;
        killTimer(window, MONITOR_TIMER);
        for (const timer of queued.keys()) killTimer(window, ptr(timer));
        queued.clear();
    },
};
"""


def verify_modules(tableau):
    for name, expected in MODULE_HASHES.items():
        with (tableau.parent / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise RuntimeError(f"Unsupported Tableau build for the Desktop UI driver: {name}.")


class Job:
    def __init__(self):
        self.done = threading.Event()
        self.outcome = None


class DesktopUi:
    """GUI-thread access to Tableau's File-menu actions, file dialogs and modal state."""

    def __init__(self, session, script):
        self._script = script
        self._jobs = {}
        self._commands = {}
        self._dialog_waiter = None
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._failure = None
        script.on("message", self._message)
        session.on("detached", lambda reason, *_: self._fail(f"Frida detached from Tableau: {reason}"))

    def _message(self, message, _data):
        if message.get("type") == "error":
            self._fail(f"The Desktop UI script failed: {message.get('stack') or message.get('description')}")
            return
        payload = message.get("payload") or {}
        if message.get("type") != "send":
            return
        with self._lock:
            if payload.get("type") == "job":
                job = self._jobs.pop(payload["id"], None)
                if job is not None:
                    job.outcome = payload
                    job.done.set()
            elif payload.get("type") == "command" and payload["command"] in self._commands:
                self._commands[payload["command"]][payload["phase"]].set()
            elif payload.get("type") == "dialog-closed" and self._dialog_waiter is not None:
                title, closed = self._dialog_waiter
                if (payload.get("title") or "").startswith(title):
                    closed.set()

    def _fail(self, reason):
        with self._lock:
            self._failure = reason
            pending, self._jobs = list(self._jobs.values()), {}
            for events in self._commands.values():
                for event in events.values():
                    event.set()
            if self._dialog_waiter is not None:
                self._dialog_waiter[1].set()
        for job in pending:
            job.outcome = {"error": reason}
            job.done.set()

    def _rpc(self, name, *args):
        if self._failure:
            raise RuntimeError(self._failure)
        try:
            return getattr(self._script.exports_sync, name)(*args)
        except (frida.InvalidOperationError, frida.ProcessNotFoundError, frida.RPCException,
                frida.TransportError) as error:
            raise RuntimeError(f"The Desktop UI driver stopped responding: {error}") from error

    def start(self, name, arg=None):
        job = Job()
        with self._lock:
            identifier = next(self._ids)
            self._jobs[identifier] = job
        try:
            self._rpc("run", identifier, name, arg)
        except BaseException:
            with self._lock:
                self._jobs.pop(identifier, None)
            raise
        return job

    def call(self, name, arg=None, timeout=None):
        """Run a GUI-thread job and return its result; timeout None waits until it returns."""
        job = self.start(name, arg)
        if not job.done.wait(timeout):
            raise TimeoutError(f"Tableau's GUI thread did not run {name} within {timeout} s.")
        if "error" in job.outcome:
            raise RuntimeError(f"Desktop UI job {name} failed: {job.outcome['error']}")
        return job.outcome["ok"]

    def state(self, timeout=10):
        """{"workspace": bool, "savePath": str | None} of the open document."""
        return self.call("state", timeout=timeout)

    def action_checked(self, command, label, menu):
        """Read the checked state of a menu action. The toolbar dropdown has an empty menu title."""
        return self.call("checkedAction", {"command": command, "label": label, "menu": menu}, timeout=10)

    def ui_mode(self, timeout=10):
        """"data-source" while the Data Source page is showing, otherwise "document" (a sheet)."""
        return "data-source" if self.call("uiMode", timeout=timeout)["dataSourcePage"] else "document"

    def dialogs(self, timeout=10):
        """The modal Qt dialog on top (and a native file dialog being shown), as dicts with title, messageText, buttons."""
        return self.call("dialogs", timeout=timeout)

    def type_dialog(self, text, timeout=10):
        """Replace the text of the one line edit of the top modal Qt dialog; {typed, ...}."""
        return self.call("setDialogText", text, timeout=timeout)

    def press_dialog(self, button, timeout=10):
        """Click the button labelled `button` (ignoring case and mnemonics) of the top modal Qt dialog; {pressed, ...}."""
        return self.call("pressDialog", button, timeout=timeout)

    def snapshot(self):
        """(uiSnapshotAvailable, blocking windows, progress windows) while an operation runs."""
        try:
            snapshot = self._rpc("snapshot")
        except RuntimeError:
            return False, [], []
        return snapshot["available"], snapshot["blocking"], snapshot["progress"]

    @contextmanager
    def wait_for_dialog_close(self, title, timeout):
        """Within a guarded operation, wait after a command for the monitor to close its late dialog."""
        closed = threading.Event()
        with self._lock:
            if self._dialog_waiter is not None:
                raise RuntimeError("A Desktop dialog wait is already active.")
            self._dialog_waiter = title, closed
        try:
            yield
            closed.wait(timeout)
            if self._failure:
                raise RuntimeError(self._failure)
        finally:
            with self._lock:
                self._dialog_waiter = None

    @contextmanager
    def operation(self, answer=None, guard=False, pdf=False, keep=None, press=None, stale=True):
        """Monitor modal state for one operation, answering the next file dialog with `answer`.

        press {text: button label} clicks that button of a message box whose text contains the text.

        Yields a report filled on exit: answered file dialogs, modal windows seen, guard events
        and real file dialogs shown. guard=True closes every modal dialog (accepting the PDF
        options dialog when pdf=True; leaving open the one whose objectName is keep) and cancels
        unarmed file dialogs. A guarded operation first closes an Edit dialog an earlier command left open
        (Tableau shows some after the command returned) and reports it as report["stale"], not as a guard event:
        it is no failure of this operation. stale=False leaves that to the caller (a loop that waits for a dialog).
        """
        report = {}
        if answer is None:
            self._rpc("disarm")
        else:
            self._rpc("arm", answer)
        if guard and stale:
            left = self.call("closeStale", timeout=10)
            if left["closed"]:
                report["stale"] = left["window"]
        self._rpc("monitorStart", guard, pdf, keep, press)
        try:
            yield report
        finally:
            report.update(self._rpc("monitorStop") or {})
            report["answered"] = self._rpc("disarm")

    def run_command(self, command, start_timeout=15, menu=None, label=None):
        """Trigger the menu action carrying `command` (the one inside the menu titled `menu`, if given) and return
        when Tableau's command is done. A label picks one action when a menu reuses the same command id.

        The action defers its command, so completion is the return of the command itself, after
        any prompt or dialog it shows has been answered. Waits without a deadline for a person.
        """
        events = {"begin": threading.Event(), "end": threading.Event()}
        with self._lock:
            self._commands[command] = events
        try:
            self._rpc("expect", command)
            self.call("trigger", [command, menu, label] if menu or label else command)
            if not events["begin"].wait(start_timeout):
                raise RuntimeError(f"Tableau did not run command {command} after its menu action was triggered.")
            events["end"].wait()
            if self._failure:
                raise RuntimeError(self._failure)
        finally:
            with self._lock:
                self._commands.pop(command, None)
            if not self._failure:
                self._rpc("unexpect", command)


def attach_desktop_ui(tableau, session):
    """Load the driver into an attached Frida session of the owned Desktop process."""
    verify_modules(tableau)
    try:
        script = session.create_script(SCRIPT)
        driver = DesktopUi(session, script)
        script.load()
        script.exports_sync.init()
    except (frida.InvalidOperationError, frida.ProcessNotFoundError, frida.RPCException,
            frida.TransportError) as error:
        raise RuntimeError(f"Could not load the Desktop UI driver: {error}") from error
    return driver
