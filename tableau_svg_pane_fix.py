"""Draw worksheet panes that Tableau 2026.3.0 drops from viewport SVG exports.

Tableau's vector branch of the pane viewport calculation (tabdoc.dll, called from
RenderPaneTableWithPainter) builds the viewport from the scroll offset and the
pane rectangle size. When the pane rectangle is inverted, the viewport has a
negative extent and the whole pane (marks and labels) is omitted from the SVG,
while the PNG branch normalizes the rectangle and draws it.

For SVG renders only, and only for panes whose vector viewport would be empty,
the hook below uses the raster branch's viewport, translates the SVG painter by
that viewport's origin, and passes the scroll offset as the scene origin. Every
other pane keeps Tableau's original code path. Each correction is recorded, and
an empty vector viewport that was not corrected is reported as an error.
"""

import hashlib
import threading

import frida


MODULE_HASHES = {
    "tabdoc.dll": "4e24bcd7b824148f01dae14d9cf4b78e543b66b9e8ea7109320673b744ff1f83",
    "Qt6Gui.dll": "f2863bda17ad91ad7267f87177a7ae97928f4f885d27c3570c7caed8eb6f4ab6",
}

SCRIPT = r"""
const document = Process.getModuleByName('tabdoc.dll');
const gui = Process.getModuleByName('Qt6Gui.dll');
const save = new NativeFunction(gui.getExportByName('?save@QPainter@@QEAAXXZ'), 'void', ['pointer']);
const restore = new NativeFunction(gui.getExportByName('?restore@QPainter@@QEAAXXZ'), 'void', ['pointer']);
const translate = new NativeFunction(gui.getExportByName('?translate@QPainter@@QEAAXNN@Z'), 'void',
    ['pointer', 'double', 'double']);
const SVG_API = 3;
const RASTER_API = 0;
const VIEWPORT_CALLER = document.base.add(0x979fe9);
const SVG_SCENE_CALLER = document.base.add(0x97a409);
const contexts = new Map();
const events = [];
function ints(address, count) {
    return Array.from({length: count}, (_, i) => address.add(i * 4).readS32());
}
// Rectangles are [left, top, right, bottom]. A zero-area pane has nothing to draw;
// an inverted pane rectangle is the case the vector branch drops.
function empty(rect) {
    return rect[2] < rect[0] || rect[3] < rect[1];
}
function hasArea(rect) {
    return rect[2] > rect[0] && rect[3] > rect[1];
}
// Native file render entry: args[1] is the visual model renderer, args[7] the output API.
Interceptor.attach(document.base.add(0x78c3c0), {
    onEnter(args) {
        if (args[7].toInt32() === SVG_API && !contexts.has(this.threadId)) {
            this.tracked = true;
            contexts.set(this.threadId, {renderer: args[1], pending: null});
        }
    },
    onLeave() {
        if (this.tracked) contexts.delete(this.threadId);
    }
});
// Pane viewport calculation: (renderer, result, api, paneRect, clipRect).
Interceptor.attach(document.base.add(0x97818c), {
    onEnter(args) {
        const context = contexts.get(this.threadId);
        if (!context || !args[0].equals(context.renderer) || !this.returnAddress.equals(VIEWPORT_CALLER)
                || args[2].toInt32() !== SVG_API) return;
        this.paneContext = context;
        this.result = args[1];
        this.paneRect = ints(args[3], 4);
        this.corrected = empty(this.paneRect);
        if (this.corrected) args[2] = ptr(RASTER_API);
    },
    onLeave() {
        if (!this.paneContext) return;
        const viewport = ints(this.result, 6);
        if (this.corrected) {
            this.paneContext.pending = {paneRect: this.paneRect, viewport};
        } else if (empty(viewport) && hasArea(this.paneRect)) {
            events.push({kind: 'uncorrected-empty-viewport', paneRect: this.paneRect, viewport});
        }
    }
});
// DoRenderScene from the SVG branch: (renderer, painter, ..., sceneClip, sceneOrigin, labelLayout).
Interceptor.attach(document.base.add(0x976c90), {
    onEnter(args) {
        const context = contexts.get(this.threadId);
        if (!context || !context.pending || !args[0].equals(context.renderer)
                || !this.returnAddress.equals(SVG_SCENE_CALLER) || args[1].isNull()) return;
        const correction = context.pending;
        context.pending = null;
        const [, , , , offsetX, offsetY] = correction.viewport;
        save(args[1]);
        this.painter = args[1];
        translate(this.painter, offsetX, offsetY);
        args[6] = args[0].add(0x238).readPointer();
        events.push({kind: 'corrected-pane', ...correction, sceneClip: ints(args[5], 4),
                     scrollOffset: ints(args[0].add(0x238), 2)});
    },
    onLeave() {
        if (this.painter) restore(this.painter);
    }
});
Interceptor.flush();
rpc.exports.take = () => events.splice(0);
"""


def verify_modules(tableau):
    for name, expected in MODULE_HASHES.items():
        with (tableau.parent / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise RuntimeError(f"Unsupported Tableau build for the SVG pane correction: {name}.")


class PaneFix:
    """Hooks stay installed until the owned Tableau process exits."""

    def __init__(self, session, script):
        self._session = session
        self._script = script
        self._errors = []
        script.on("message", self._message)

    def _message(self, message, _data):
        if message.get("type") == "error":
            self._errors.append(message.get("stack") or message.get("description"))

    def take(self):
        """Return pane corrections since the last call; fail on an uncorrected empty pane."""
        if self._errors:
            raise RuntimeError(f"The SVG pane correction script failed: {self._errors}")
        try:
            events = self._script.exports_sync.take()
        except (frida.InvalidOperationError, frida.ProcessNotFoundError, frida.RPCException,
                frida.TransportError) as error:
            raise RuntimeError(f"The SVG pane correction stopped responding: {error}") from error
        missing = [event for event in events if event["kind"] == "uncorrected-empty-viewport"]
        if missing:
            raise RuntimeError(f"Tableau computed an empty SVG pane viewport that was not corrected: {missing}")
        return [event for event in events if event["kind"] == "corrected-pane"]


def attach_process(pid, timeout=20, attempts=2):
    """Attach Frida to an owned process; frida.attach has no deadline and occasionally stalls once."""
    for _ in range(attempts):
        outcome = {}

        def attach():
            try:
                outcome["session"] = frida.attach(pid)
            except Exception as error:  # Re-raised on the caller's thread.
                outcome["error"] = error

        worker = threading.Thread(target=attach, daemon=True)
        worker.start()
        worker.join(timeout)
        if worker.is_alive():
            continue
        if "error" in outcome:
            raise outcome["error"]
        return outcome["session"]
    raise TimeoutError(f"Frida timed out attaching to Tableau PID {pid} {attempts} times ({timeout} s each).")


def attach_svg_pane_fix(tableau, pid, session=None):
    """Load the pane correction into the process, reusing an existing Frida session when given."""
    verify_modules(tableau)
    try:
        session = session or attach_process(pid)
        script = session.create_script(SCRIPT)
        fix = PaneFix(session, script)
        script.load()
    except (frida.InvalidOperationError, frida.ProcessNotFoundError, frida.TransportError) as error:
        raise RuntimeError(f"Could not attach the SVG pane correction: {error}") from error
    return fix
