"""Read the item list of Tableau Desktop 2026.3.0's Edit Group model for POST .../{id}:editGroup.

The Edit Group dialog's commands (tabdoc categorical-bin-*) act on a CategoricalBinModel that
tabdoc categorical-bin-edit {fn} builds from the group field (CategoricalBinActionUtils::MakeModel):
one bin per <bin> of the group's calculation, numbered 1.. in document order, plus bin 0 for the
"Other" group when the group has one (calculation default). categorical-bin-rename-bin
{fn, target-bin-id, value-string} renames a bin; categorical-bin-move-items {fn, item-indices,
target-bin-id} and categorical-bin-remove-items-from-bin {fn, item-indices} move members, where an
item index points into the model's displayable items (CategoricalBinModel::GetDisplayableItems):
members in no group, then each group (ordered by its first member) followed by its members, with
members of the base field's whole domain, so members only in the data appear too. Each command
writes the group back at once (CategoricalBinModel::InstantiateBin), as the dialog's OK does: groups
sorted by name, the default sort rewritten, and an "Other" group only while it has members.
This module hooks GetDisplayableItems while a request is armed and reads the item list (type,
bin id, display text) the next categorical-bin-edit computes, so the bridge can pass item indices.
"""

import hashlib
import threading

import frida

MODULE_HASHES = {
    "tabdoc.dll": "4e24bcd7b824148f01dae14d9cf4b78e543b66b9e8ea7109320673b744ff1f83",
    "tabcoreplatform.dll": "a5d545a31dd282b6a53f590584b9a54ad714be20851c1857bb3f28b37d9b5f90",
}

# CategoricalBin::Item::Type values.
UNBINNED, MEMBER, GROUP = 0, 1, 2

SCRIPT = r"""
const doc = Process.getModuleByName('tabdoc.dll');
const platform = Process.getModuleByName('tabcoreplatform.dll');
const fn = (module, name, ret, args) => new NativeFunction(module.getExportByName(name), ret, args);
const itemType = fn(doc, '?GetType@Item@CategoricalBin@@QEBA?AW4Type@12@XZ', 'int', ['pointer']);
const itemBin = fn(doc, '?GetBinId@Item@CategoricalBin@@QEBAHXZ', 'int', ['pointer']);
const formatItem = fn(doc, '?FormatItem@CategoricalBinModel@@UEBA?AVTString@@AEBVItem@CategoricalBin@@_N@Z',
                      'pointer', ['pointer', 'pointer', 'pointer', 'bool']);
const tstringData = fn(platform, '?data@TString@@QEBAPEB_SXZ', 'pointer', ['pointer']);
const tstringLength = fn(platform, '?length@TString@@QEBAHXZ', 'int', ['pointer']);
const tstringDtor = fn(platform, '??1TString@@QEAA@XZ', 'void', ['pointer']);

let armed = false;
let captured = null;
Interceptor.attach(doc.getExportByName(
    '?GetDisplayableItems@CategoricalBinModel@@UEAAAEBV?$vector@VItem@CategoricalBin@@V?$allocator@VItem@CategoricalBin@@@std@@@std@@XZ'), {
    onEnter(args) { this.model = args[0]; },
    onLeave(result) {
        if (!armed) return;
        const begin = result.readPointer(), end = result.add(8).readPointer();
        const bytes = end.sub(begin).toInt32();
        const items = [];
        if (bytes > 0) {
            // Items are polymorphic (vtable first): the stride is the distance to the next vtable.
            const vtable = begin.readPointer();
            let stride = 0;
            for (let size = 8; size <= 256 && size < bytes; size += 8) {
                if (begin.add(size).readPointer().equals(vtable)) { stride = size; break; }
            }
            if (stride === 0) stride = bytes;
            for (let offset = 0; offset < bytes; offset += stride) {
                const item = begin.add(offset);
                const text = Memory.alloc(64);
                formatItem(this.model, text, item, 0);
                const length = tstringLength(text);
                items.push([itemType(item), itemBin(item), length ? tstringData(text).readUtf16String(length) : '']);
                tstringDtor(text);
            }
        }
        captured = items;
    },
});
rpc.exports = {
    arm() { armed = true; captured = null; },
    disarm() { armed = false; const result = captured; captured = null; return result; },
};
"""


def verify_modules(tableau):
    for name, expected in MODULE_HASHES.items():
        with (tableau.parent / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise RuntimeError(f"Unsupported Tableau build for the group editor: {name}.")


class GroupItems:
    """Capture the displayable items of the Edit Group model one request at a time."""

    def __init__(self, script):
        self._script = script
        self._lock = threading.Lock()

    def read(self, invoke):
        """Run invoke() (the native categorical-bin-edit) and return [(type, bin id, text)].

        The command builds the model and computes its items before it answers.
        """
        with self._lock:
            try:
                self._script.exports_sync.arm()
                invoke()
                items = self._script.exports_sync.disarm()
                if items is None:
                    raise RuntimeError("Tableau did not build the Edit Group model.")
                return [tuple(item) for item in items]
            except (frida.InvalidOperationError, frida.ProcessNotFoundError, frida.RPCException,
                    frida.TransportError) as error:
                raise RuntimeError(f"The group editor stopped responding: {error}") from error
            finally:
                try:
                    self._script.exports_sync.disarm()
                except (frida.InvalidOperationError, frida.ProcessNotFoundError, frida.RPCException,
                        frida.TransportError):
                    pass


def attach_group_items(tableau, session):
    """Load the item reader into an attached Frida session of the owned Desktop process."""
    verify_modules(tableau)
    try:
        script = session.create_script(SCRIPT)
        script.load()
    except (frida.InvalidOperationError, frida.ProcessNotFoundError, frida.RPCException,
            frida.TransportError) as error:
        raise RuntimeError(f"Could not load the group editor: {error}") from error
    return GroupItems(script)
