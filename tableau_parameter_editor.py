"""Find the controller of Tableau Desktop 2026.3.0's Edit Parameter dialog for POST /v0/bridge/parameters:edit.

tabdoc edit-existing-parameter {fn} opens the Edit Parameter dialog (the HybridUI plugin
@tableau/parameters-dialog) on a ParameterEditController. Every edit command of that dialog
(parameter-edit-name, -data-type, -domain, -value, -value-index, -format, -default-value, -comment,
the range and list commands) and parameter-close-dialog {commit-edits} name the controller by its
controller-id, which the dialog only receives inside the pres model Tableau builds for it
(ParameterEditController::BuildParameterEditDialogPresModel; ParameterEditDialogPresModel::
GetControllerId). This module hooks that builder while a request is armed and reads the id of the
model the next edit-existing-parameter builds. Tableau rebuilds the model after every edit command.
"""

import hashlib
import threading

import frida

MODULE_HASHES = {
    "docapi.dll": "9a863ef7f6f8b0a998fe23ec7d0a19f7e5dd41efd3c8b9b8c15f0ee45822320c",
    "tabdocparameters.dll": "061259eb55cc3dbfdbc4c61c7b3bd03175326554f81880d3d416f70300c03150",
}

SCRIPT = r"""
const docapi = Process.getModuleByName('docapi.dll');
const parameters = Process.getModuleByName('tabdocparameters.dll');
const controllerId = new NativeFunction(
    docapi.getExportByName('?GetControllerId@ParameterEditDialogPresModel@@QEBAIXZ'), 'uint', ['pointer']);
let armed = false;
let captured = null;
// Returns RefCntPtr<ParameterEditDialogPresModel> by value: args[1] is the hidden result.
Interceptor.attach(parameters.getExportByName(
    '?BuildParameterEditDialogPresModel@ParameterEditController@@QEAA?AV?$RefCntPtr@VParameterEditDialogPresModel@@VRefCntObject@@@@XZ'), {
    onEnter(args) { this.result = args[1]; },
    onLeave() {
        if (!armed) return;
        const model = this.result.readPointer();
        if (!model.isNull()) captured = controllerId(model);
    },
});
rpc.exports = {
    arm: function () { armed = true; captured = null; },
    disarm: function () { armed = false; const result = captured; captured = null; return result; },
};
"""


def verify_modules(tableau):
    for name, expected in MODULE_HASHES.items():
        with (tableau.parent / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise RuntimeError(f"Unsupported Tableau build for the parameter editor: {name}.")


class ParameterEditor:
    """Open the Edit Parameter dialog's controller one request at a time."""

    def __init__(self, script):
        self._script = script
        self._lock = threading.Lock()

    def open(self, invoke):
        """Run invoke() (the native edit-existing-parameter) and return the dialog's controller id."""
        with self._lock:
            try:
                self._script.exports_sync.arm()
                invoke()
                controller = self._script.exports_sync.disarm()
            except (frida.InvalidOperationError, frida.ProcessNotFoundError, frida.RPCException,
                    frida.TransportError) as error:
                raise RuntimeError(f"The parameter editor stopped responding: {error}") from error
            if controller is None:
                raise RuntimeError("Tableau did not open the Edit Parameter dialog.")
            return controller


def attach_parameter_editor(tableau, session):
    """Load the controller reader into an attached Frida session of the owned Desktop process."""
    verify_modules(tableau)
    try:
        script = session.create_script(SCRIPT)
        script.load()
    except (frida.InvalidOperationError, frida.ProcessNotFoundError, frida.RPCException,
            frida.TransportError) as error:
        raise RuntimeError(f"Could not load the parameter editor: {error}") from error
    return ParameterEditor(script)
