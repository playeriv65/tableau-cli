"""Run Tableau Desktop 2026.3.0 commands that the External API does not register.

Two kinds: Data pane menu commands, whose ids are read from the menu, and the shelf and Marks card
commands a drag or the Marks card's mark type list runs (UNREGISTERED_COMMANDS), whose ids are fixed in
this build and checked by name before their first run.

The Data pane's field context menu (tabdoc build-data-schema-field-context-menu, which the API serves)
lists commands such as tabdoc:convert-to-dimension, convert-to-discrete, set-default-aggregation,
hide-field, add-drill-path, add-to-drill-path and remove-from-drill-path. invokeCommand answers
"Unknown command" for them: externalapi::BuildInvocationFromCommandName looks names up in the legacy
registry only, and these are registered with the schema viewer. Their command ids are not derived from
their names; Tableau gives each menu item its id when it builds the menu
(CommandsPresModel::AbstractCommandItem's constructor: id, parameters, label).

This module reads those ids while the menu command runs (arm/take), and runs a menu command the way
Desktop runs a menu item, through CommandsController::FetchDocumentAndDoOne(&commandId, parameters):
the API builds the parameters from JSON for a carrier command (get-default-font-settings: no inputs,
read-only; parameters are typed by their global names, so any known name is accepted) and the hook
replaces the carrier's command id with the menu item's id for that one call.
"""

import hashlib
import threading

import frida

MODULE_HASHES = {
    "tabdoc.dll": "4e24bcd7b824148f01dae14d9cf4b78e543b66b9e8ea7109320673b744ff1f83",
    "tabpreslayer.dll": "d16947d35e7e7fdd589e8df95771bc8ac1e653a87eff55f00fddd655d0a1a59b",
    "tabcoreplatform.dll": "a5d545a31dd282b6a53f590584b9a54ad714be20851c1857bb3f28b37d9b5f90",
}
# The carrier: tabdoc:get-default-font-settings (legacy registry id; no inputs, reads only).
CARRIER = "get-default-font-settings"
CARRIER_ID = "f8345f9369d810cd"
# Commands of the legacy registry without a command description (so invokeCommand cannot name them), by
# their registry ids in this build: drop-on-shelf (a field dropped on Rows, Columns or the Marks card, from
# the Data pane or another shelf), drop-nowhere (a pill dragged off its shelf) and set-primitive (the Marks
# card's mark type list).
UNREGISTERED_COMMANDS = {
    "forecast-toggle": "216e9341c04c6a",  # Analysis > Forecast > Show Forecast.
    "drop-on-shelf": "21184d4bdfb6cf",
    "drop-nowhere": "218ba6d6e6d518",
    "set-primitive": "214475e6be456c",
    "change-aggregation": "21fc011294a8ad",
    "change-field-type": "2176cfb61cb311",
    # Analysis menu items (QAction ids, runs/ui-command-recorder/evidence/actions1.json). The menu labels are the
    # reverse of the names: "Show Column Grand Totals" runs show-row-totals, "Show Row Grand Totals" show-col-totals.
    "show-row-totals": "216b1f4fee2dd3",
    "show-col-totals": "2104cb11723119",
    "aggregate-measures": "21d38f14888805",
    # The Marks card's Color popup: Markers (mmm_none|mmm_all|mmm_default), Opacity (alpha-level 0-255), Border and Halo.
    "change-markers": "212cbed4ab64fc",
    "change-alpha-level": "217efb2ef9e414",
    "change-border": "21dd9df622d5bd",
    "change-halo": "2144e8ae652690",
    # Format > Cell Size (bigger|smaller|wider|narrower|taller|shorter) and Clear Manual Sizing: they act on the shown sheet.
    "cell-size": "6d4f6b11e931164a",
    "clear-layout": "217c959381e0e7",
    # File > Workbook Locale: the menu item runs it with {locale: 'en_US'} (or {index: position in get-locale-options}).
    "set-workbook-locale": "21985251d9ea32",
}

SCRIPT = r"""
const pres = Process.getModuleByName('tabpreslayer.dll');
const doc = Process.getModuleByName('tabdoc.dll');
const platform = Process.getModuleByName('tabcoreplatform.dll');
const fn = (m, n, r, a) => new NativeFunction(m.getExportByName(n), r, a);
const tstringData = fn(platform, '?data@TString@@QEBAPEB_SXZ', 'pointer', ['pointer']);
const tstringLength = fn(platform, '?length@TString@@QEBAHXZ', 'int', ['pointer']);
const readT = value => { const n = tstringLength(value); return n ? tstringData(value).readUtf16String(n) : ''; };
const registry = fn(doc, '?GetLegacyCommandRegistry@CommandsController@@SAAEAVLegacyCommandRegistry@@XZ', 'pointer', []);
// Member returning a TString by value: this, hidden result, uint64 command id.
const commandName = fn(doc, '?GetCommandNameFromCommandId@LegacyCommandRegistry@@QEBA?AVTString@@_K@Z',
    'pointer', ['pointer', 'pointer', 'uint64']);
const releaseT = fn(platform, '??1TString@@QEAA@XZ', 'void', ['pointer']);
let items = null;
// AbstractCommandItem(uint64 id, RefCntPtr<const Parameters>, const TString& label, MenuTelemetryID[, CommandState]).
for (const e of pres.enumerateExports()) {
    if (!e.name.startsWith('??0AbstractCommandItem@CommandsPresModel@@QEAA@_K')) continue;
    Interceptor.attach(e.address, {
        onEnter(args) { if (items !== null) items.push([args[1].toString(16), readT(args[3])]); },
    });
}
let carrier = null, target = null, swapped = false;
const slot = Memory.alloc(8);
// Static: args[0] is the hidden result, args[1] the const uint64& command id.
Interceptor.attach(doc.getExportByName('?FetchDocumentAndDoOne@CommandsController@@SA?AV?$RefCntPtr@VParameters@@VRefCntObject@@@@AEB_KV?$RefCntPtr@$$CBVParameters@@VRefCntObject@@@@PEA_N_NPEAVexception_ptr@std@@@Z'), {
    onEnter(args) {
        if (carrier === null || !args[1].readU64().equals(carrier)) return;
        slot.writeU64(target);
        args[1] = slot;
        carrier = null;
        swapped = true;
    },
});
rpc.exports = {
    arm: function () { items = []; },
    take: function () { const result = items; items = null; return result; },
    swap: function (from, to) { carrier = uint64('0x' + from); target = uint64('0x' + to); swapped = false; },
    done: function () { carrier = null; const result = swapped; swapped = false; return result; },
    name: function (id) {
        const value = Memory.alloc(64);
        commandName(registry(), value, uint64('0x' + id));
        const result = readT(value);
        releaseT(value);
        return result;
    },
};
"""


def verify_modules(tableau):
    for name, expected in MODULE_HASHES.items():
        with (tableau.parent / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise RuntimeError(f"Unsupported Tableau build for the Data pane commands: {name}.")


def menu_items(commands):
    """Flatten a menu pres model's commandItems into [(label, command string)] in menu order."""
    out = []
    for item in commands:
        if item.get("commandsType") == "item":
            out.append((item.get("name", ""), item.get("command", "")))
        elif item.get("commandsType") == "subcommands":
            out += menu_items(item["commands"]["commandItems"])
    return out


class DataPane:
    """Menu command ids and menu command runs, one request at a time."""

    def __init__(self, script):
        self._script = script
        self._lock = threading.Lock()
        self._checked = set()

    def _rpc(self, name, *args):
        try:
            return getattr(self._script.exports_sync, name)(*args)
        except (frida.InvalidOperationError, frida.ProcessNotFoundError, frida.RPCException,
                frida.TransportError) as error:
            raise RuntimeError(f"The Data pane command runner stopped responding: {error}") from error

    def menu(self, build):
        """Run build() (a menu command, returning its result) and return [(label, command, id)]."""
        with self._lock:
            self._rpc("arm")
            try:
                result = build()
            finally:
                captured = self._rpc("take") or []
        listed = menu_items(result["commands"]["commandItems"])
        # The pres model can hold items the JSON leaves out (a UI-only item); match by label, in order.
        by_label = {}
        for command_id, label in captured:
            by_label.setdefault(label, []).append(command_id)
        seen = {}
        out = []
        for label, command in listed:
            index = seen.get(label, 0)
            seen[label] = index + 1
            ids = by_label.get(label, [])
            out.append((label, command, ids[index] if index < len(ids) else None))
        return out

    def command_id(self, name):
        """The registry id of an UNREGISTERED_COMMANDS command, checked against the registry's name for it."""
        command_id = UNREGISTERED_COMMANDS[name]
        if command_id not in self._checked:
            found = self._rpc("name", command_id)
            if found != name:
                raise RuntimeError(f"Tableau's command {command_id} is {found!r}, not {name}.")
            self._checked.add(command_id)
        return command_id

    def run(self, command_id, invoke_carrier):
        """Run the menu command command_id with the parameters invoke_carrier() posts for the carrier."""
        with self._lock:
            self._rpc("swap", CARRIER_ID, command_id)
            try:
                result = invoke_carrier()
            finally:
                swapped = self._rpc("done")
        if not swapped:
            raise RuntimeError("Tableau did not run the menu command (the carrier command never ran).")
        return result


def attach_data_pane(tableau, session):
    """Load the runner into an attached Frida session of the owned Desktop process."""
    verify_modules(tableau)
    try:
        script = session.create_script(SCRIPT)
        script.load()
    except (frida.InvalidOperationError, frida.ProcessNotFoundError, frida.RPCException,
            frida.TransportError) as error:
        raise RuntimeError(f"Could not load the Data pane command runner: {error}") from error
    return DataPane(script)
