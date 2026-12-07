"""Read Tableau Desktop 2026.3.0's native Show Me model for GET /v0/workbook/worksheets/{id}/showMe.

tabdoc get-show-me {worksheet, datasource, field-vector} evaluates every Show Me builder for the
worksheet and the selected fields: it builds a ShowMePresModel (docapi) with one ShowMeTilePresModel
per offered chart type, in the Show Me pane's order, and then answers with only a command item
("GetShowMeText"). The tile model holds exactly what the 0.2.34 ShowMeOption reports:
- GetShowMeCommandType: the ShowMeCommandType enum value; its order is the ShowMeType enum order of
  the published spec (checked against each tile's help topic: 0 text, 1 heat, 2 spottable,
  3 horizontal-bars, ... 22 bullet, 23 treemap, 24 bubble, 25 boxplot). bar-measure (6) and
  scatter-matrix (15) are never offered by this build.
- GetVizAndSchemaViewerHaveRequiredFields: the tile is enabled (isApplicable).
- GetVizHasRequiredFields, GetDataSourceHasRequiredFields, GetHelpLink.
This module hooks the ShowMePresModel constructor and destructor while a request is armed and reads
the finished model in the destructor (it is destroyed when the command has used it).
"""

import hashlib
import threading
import time

import frida


MODULE_HASHES = {
    "docapi.dll": "9a863ef7f6f8b0a998fe23ec7d0a19f7e5dd41efd3c8b9b8c15f0ee45822320c",
    "tabcoreplatform.dll": "a5d545a31dd282b6a53f590584b9a54ad714be20851c1857bb3f28b37d9b5f90",
}

SCRIPT = r"""
const api = Process.getModuleByName('docapi.dll');
const platform = Process.getModuleByName('tabcoreplatform.dll');
const fn = (module, name, ret, args) => new NativeFunction(module.getExportByName(name), ret, args);
const tileCount = fn(api, '?GetShowMeTileCount@ShowMePresModel@@QEBAIXZ', 'uint', ['pointer']);
const tileAt = fn(api, '?GetShowMeTile@ShowMePresModel@@QEBAAEBV?$RefCntPtr@$$CBVShowMeTilePresModel@@VRefCntObject@@@@I@Z', 'pointer', ['pointer', 'uint']);
const commandType = fn(api, '?GetShowMeCommandType@ShowMeTilePresModel@@QEBA?AW4ShowMeCommandType@@XZ', 'int', ['pointer']);
// NativeFunction returns a 'bool' as the number 0 or 1.
const vizHas = fn(api, '?GetVizHasRequiredFields@ShowMeTilePresModel@@QEBA_NXZ', 'bool', ['pointer']);
const dataSourceHas = fn(api, '?GetDataSourceHasRequiredFields@ShowMeTilePresModel@@QEBA_NXZ', 'bool', ['pointer']);
const applicable = fn(api, '?GetVizAndSchemaViewerHaveRequiredFields@ShowMeTilePresModel@@QEBA_NXZ', 'bool', ['pointer']);
const helpLink = fn(api, '?GetHelpLink@ShowMeTilePresModel@@QEBAAEBVTString@@XZ', 'pointer', ['pointer']);
const selectedCount = fn(api, '?GetSchemaViewerSelectedFieldCount@ShowMePresModel@@QEBAIXZ', 'uint', ['pointer']);
const worksheetName = fn(api, '?GetWorksheetName@ShowMePresModel@@QEBAAEBVTString@@XZ', 'pointer', ['pointer']);
const tstringData = fn(platform, '?data@TString@@QEBAPEB_SXZ', 'pointer', ['pointer']);
const tstringLength = fn(platform, '?length@TString@@QEBAHXZ', 'int', ['pointer']);
const text = p => tstringData(p).readUtf16String(tstringLength(p));

let armed = false;
const live = new Set();
let captured = [];
Interceptor.attach(api.getExportByName('??0ShowMePresModel@@QEAA@XZ'), {
    onEnter(args) { if (armed) live.add(args[0].toString()); },
});
Interceptor.attach(api.getExportByName('??1ShowMePresModel@@MEAA@XZ'), {
    onEnter(args) {
        const model = args[0];
        if (!live.delete(model.toString())) return;
        const tiles = [];
        const count = tileCount(model);
        for (let index = 0; index < count; index++) {
            const tile = tileAt(model, index).readPointer();
            tiles.push({
                type: commandType(tile), applicable: Boolean(applicable(tile)), viz: Boolean(vizHas(tile)),
                dataSource: Boolean(dataSourceHas(tile)), help: text(helpLink(tile)),
            });
        }
        captured.push({worksheet: text(worksheetName(model)), selected: selectedCount(model), tiles});
    },
});
rpc.exports = {
    arm() { armed = true; live.clear(); captured = []; },
    take() { return captured; },
    disarm() { armed = false; live.clear(); const result = captured; captured = []; return result; },
};
"""


def verify_modules(tableau):
    for name, expected in MODULE_HASHES.items():
        with (tableau.parent / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise RuntimeError(f"Unsupported Tableau build for the Show Me reader: {name}.")


class ShowMeReader:
    """Capture the ShowMePresModel tabdoc get-show-me builds for one request at a time."""

    def __init__(self, script):
        self._script = script
        self._lock = threading.Lock()

    def read(self, invoke, worksheet, selected, timeout=5.0):
        """Run invoke() (the native get-show-me) and return the model it built for worksheet.

        selected is the number of selected fields the request passes, or None when it passes none.
        """
        with self._lock:
            try:
                self._script.exports_sync.arm()
                invoke()
                deadline = time.monotonic() + timeout
                while True:
                    models = [
                        model for model in self._script.exports_sync.take()
                        if model["worksheet"] == worksheet and (selected is None or model["selected"] == selected)
                    ]
                    if models:
                        return models[-1]
                    if time.monotonic() > deadline:
                        raise RuntimeError("Tableau did not build a Show Me model for the request.")
                    time.sleep(0.05)
            except (frida.InvalidOperationError, frida.ProcessNotFoundError, frida.RPCException,
                    frida.TransportError) as error:
                raise RuntimeError(f"The Show Me reader stopped responding: {error}") from error
            finally:
                try:
                    self._script.exports_sync.disarm()
                except (frida.InvalidOperationError, frida.ProcessNotFoundError, frida.RPCException,
                        frida.TransportError):
                    pass


def attach_show_me_reader(tableau, session):
    """Load the reader into an attached Frida session of the owned Desktop process."""
    verify_modules(tableau)
    try:
        script = session.create_script(SCRIPT)
        script.load()
    except (frida.InvalidOperationError, frida.ProcessNotFoundError, frida.RPCException,
            frida.TransportError) as error:
        raise RuntimeError(f"Could not load the Show Me reader: {error}") from error
    return ShowMeReader(script)
