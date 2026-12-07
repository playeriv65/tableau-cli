# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["tabpy", "statsmodels"]
# ///
"""Start a loopback analytics service for a trusted Tableau workbook."""

import argparse
from collections import deque
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import subprocess
from threading import Thread
import time
from xml.etree import ElementTree as ET
import ctypes
from ctypes import wintypes

from windows_desktop_process import JobExtendedLimits, _api, _checked


HOST = "127.0.0.1"
CREATE_SUSPENDED = 0x4


# Frida source for an owned Tableau process: points ExtSvcConfig at the loopback service's config file
# and answers the analytics-extension script prompt "Yes" once, after that config was parsed.
# extension_hook_source() prefixes configPath, expectedPort and expectedType.
CONFIG_REDIRECT = r"""
const replacement = Memory.allocUtf16String(configPath);
const state = {pathReads: 0, parsed: [], accepted: 0};
const installed = new Set();
const native = (module, name, result, args) =>
    new NativeFunction(module.getExportByName(name), result, args);

function attachConfigHooks() {
    const core = Process.findModuleByName('tabcore.dll');
    const platform = Process.findModuleByName('tabcoreplatform.dll');
    if (core === null || platform === null) return;
    if (!installed.has('path')) {
        const assign = native(platform, '??4TString@@QEAAAEAV0@PEB_S@Z', 'pointer', ['pointer', 'pointer']);
        const symbol = core.getExportByName('?GetConfigPath@ExtSvcConfig@@SA?BVTString@@AEBV2@@Z');
        Interceptor.attach(symbol, {
            onEnter(args) {
                this.output = args[0];
            },
            onLeave() {
                assign(this.output, replacement);
                state.pathReads++;
                send({kind: 'path', count: state.pathReads});
            },
        });
        installed.add('path');
    }

    const fileFormat = Process.findModuleByName('tabfileformat.dll');
    if (fileFormat === null || installed.has('parse')) return;
    const data = native(platform, '?data@TString@@QEBAPEB_SXZ', 'pointer', ['pointer']);
    const length = native(platform, '?length@TString@@QEBAHXZ', 'int', ['pointer']);
    const string = value => {
        const size = length(value);
        return size > 0 && size < 1024 ? data(value).readUtf16String(size) : '';
    };
    const host = native(core, '?GetHost@ExtSvcConfig@@QEBAAEBVTString@@XZ', 'pointer', ['pointer']);
    const port = native(core, '?GetPort@ExtSvcConfig@@QEBAAEBVTString@@XZ', 'pointer', ['pointer']);
    const type = native(core, '?GetExtSvcType@ExtSvcConfig@@QEBAAEBVTString@@XZ', 'pointer', ['pointer']);
    Interceptor.attach(fileFormat.getExportByName(
        '?ParseConfigFile@ExtSvcConfigParser@@SA?AV?$shared_ptr@VExtSvcConfig@@@std@@XZ',
    ), {
        onEnter(args) {
            this.output = args[0];
        },
        onLeave() {
            const value = this.output.readPointer();
            if (value.isNull()) return;
            const parsed = {host: string(host(value)), port: string(port(value)), type: string(type(value))};
            state.parsed.push(parsed);
            send({kind: 'parsed', ...parsed});
        },
    });
    installed.add('parse');
}

function attachDialogTrace() {
    const widgets = Process.findModuleByName('Qt6Widgets.dll');
    const core = Process.findModuleByName('Qt6Core.dll');
    if (widgets === null || core === null || installed.has('dialog')) return;

    const destroyString = native(core, '??1QString@@QEAA@XZ', 'void', ['pointer']);
    const getChildren = native(core, '?children@QObject@@QEBAAEBV?$QList@PEAVQObject@@@@XZ', 'pointer', ['pointer']);
    const cast = native(core, '?cast@QMetaObject@@QEBAPEAVQObject@@PEAV2@@Z', 'pointer', ['pointer', 'pointer']);
    const title = native(widgets, '?windowTitle@QWidget@@QEBA?AVQString@@XZ', 'pointer', ['pointer', 'pointer']);
    const label = native(widgets, '?text@QLabel@@QEBA?AVQString@@XZ', 'pointer', ['pointer', 'pointer']);
    const button = native(widgets, '?text@QAbstractButton@@QEBA?AVQString@@XZ', 'pointer', ['pointer', 'pointer']);
    const labelMeta = widgets.getExportByName('?staticMetaObject@QLabel@@2UQMetaObject@@B');
    const buttonMeta = widgets.getExportByName('?staticMetaObject@QPushButton@@2UQMetaObject@@B');
    const singleShot = native(core, '?singleShot@QTimer@@SAXHPEBVQObject@@PEBD@Z',
        'void', ['int', 'pointer', 'pointer']);
    const clickSlot = Memory.allocUtf8String('1click()');

    function stringValue(getter, object) {
        // Qt 6 QString uses QArrayDataPointer<QChar> on 64-bit Windows.
        const result = Memory.alloc(24);
        getter(object, result);
        try {
            const size = result.add(16).readS64().toNumber();
            return size > 0 && size <= 4096 ? result.add(8).readPointer().readUtf16String(size) : '';
        } finally {
            destroyString(result);
        }
    }

    function describeDialog(dialog) {
        const labels = [];
        const buttons = [];
        const stack = [dialog];
        let examined = 0;
        while (stack.length && examined++ < 128) {
            const object = stack.pop();
            const labelObject = cast(labelMeta, object);
            const buttonObject = cast(buttonMeta, object);
            if (!labelObject.isNull()) labels.push(stringValue(label, labelObject));
            if (!buttonObject.isNull()) {
                buttons.push({text: stringValue(button, buttonObject), object: buttonObject});
            }
            const children = getChildren(object);
            const count = children.add(16).readS64().toNumber();
            if (count < 1 || count > 128) continue;
            const data = children.add(8).readPointer();
            for (let i = 0; i < count; i++) stack.push(data.add(i * Process.pointerSize).readPointer());
        }
        return {title: stringValue(title, dialog), labels, buttons};
    }

    Interceptor.attach(widgets.getExportByName('?exec@QDialog@@UEAAHXZ'), {
        onEnter(args) {
            try {
                const dialog = describeDialog(args[0]);
                const buttons = dialog.buttons.map(button => button.text);
                send({kind: 'dialog', title: dialog.title, labels: dialog.labels, buttons});
                const message = dialog.labels.join(' ');
                const isAnalyticsScriptPrompt =
                    (message.includes('\u811a\u672c') && message.includes('\u6269\u5c55') && message.includes('\u6587\u672c')) ||
                    (/analytics extensions?/i.test(message) && /scripts?/i.test(message) && /text/i.test(message));
                const isYes = text => text.endsWith('(&Y)') || text === '&Yes' || text === 'Yes';
                const isNo = text => text.endsWith('(&N)') || text === '&No' || text === 'No';
                const yes = dialog.buttons.find(button => isYes(button.text));
                const parsedLoopback = state.parsed.some(connection =>
                    connection.host === '127.0.0.1' && connection.port === expectedPort &&
                    connection.type === expectedType);
                if (isAnalyticsScriptPrompt && parsedLoopback && state.accepted === 0 &&
                        buttons.length === 2 && buttons.some(isNo) && yes !== undefined) {
                    // Queue the Qt button slot after the modal event loop starts.
                    singleShot(0, yes.object, clickSlot);
                    state.accepted++;
                    send({kind: 'queued-analytics-script-consent'});
                }
            } catch (error) {
                send({kind: 'dialog-error', error: String(error)});
            }
        },
    });
    installed.add('dialog');
}

const observer = Process.attachModuleObserver({
    onAdded() {
        attachConfigHooks();
        attachDialogTrace();
    },
});
rpc.exports.status = () => state;
"""

class JobAccounting(ctypes.Structure):
    _fields_ = [
        ("user", ctypes.c_longlong), ("kernel", ctypes.c_longlong),
        ("period_user", ctypes.c_longlong), ("period_kernel", ctypes.c_longlong),
        ("faults", wintypes.DWORD), ("total", wintypes.DWORD),
        ("active", wintypes.DWORD), ("terminated", wintypes.DWORD),
    ]


def terminate_service_job(kernel, job, process):
    try:
        _checked(kernel.TerminateJobObject(job, 1))
        if process is not None:
            process.wait(timeout=5)
        query = kernel.QueryInformationJobObject
        query.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
        ]
        query.restype = wintypes.BOOL
        accounting = JobAccounting()
        for delay in (0, 0.1, 0.25, 0.5, 1):
            if delay:
                time.sleep(delay)
            _checked(query(job, 1, ctypes.byref(accounting), ctypes.sizeof(accounting), None))
            if not accounting.active:
                return
        raise RuntimeError("Analytics extension subprocesses did not exit.")
    finally:
        kernel.CloseHandle(job)


def serve_tabpy(config):
    from tabpy.tabpy_server.app.app import TabPyApp
    from tornado.web import Application

    listen = Application.listen

    def loopback_listen(self, port, **options):
        return listen(self, port, address=HOST, **options)

    Application.listen = loopback_listen
    TabPyApp(str(config), disable_auth_warning=True).run()


def unused_port():
    with socket.socket() as listener:
        listener.bind((HOST, 0))
        return listener.getsockname()[1]


def write_extension_config(path, kind, port):
    root = ET.Element("ext-svc-config", {"is-auth-enabled": "false", "is-ssl": "false"})
    ET.SubElement(root, "connection", host=HOST, port=str(port), timeout="30000",
                  **{"ext-svc-type": f"ext-svc-type-{kind}"})
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


@contextmanager
def extension_service(kind, work):
    port = unused_port()
    config = work / ("tabpy.conf" if kind == "tabpy" else "Rserv.conf")
    environment = os.environ.copy()
    if kind == "tabpy":
        query_objects = work / "query_objects"
        query_objects.mkdir()
        config.write_text(
            f"[TabPy]\nTABPY_PORT = {port}\n"
            f"TABPY_QUERY_OBJECT_PATH = {query_objects}\n"
            f"TABPY_STATE_PATH = {work}\n"
            "TABPY_EVALUATE_ENABLE = true\nTABPY_ARROW_ENABLE = false\n",
            encoding="utf-8",
        )
        # TabPy runs in this script's own environment (tabpy, statsmodels), whatever the caller's is.
        command = ["uv", "run", "--no-project", "--script", str(Path(__file__).resolve()),
                   "--serve-tabpy", str(config)]
    elif kind == "rserve":
        rserve = os.environ.get("TABLEAU_RSERVE_EXE")
        r_home = os.environ.get("R_HOME")
        if not rserve or not r_home:
            raise ValueError("Set TABLEAU_RSERVE_EXE to Rserve.exe and R_HOME to the R installation directory.")
        rserve = Path(rserve).expanduser().resolve(strict=True)
        r_home = Path(r_home).expanduser().resolve(strict=True)
        environment["R_HOME"] = str(r_home)
        environment["PATH"] = str(r_home / "bin/x64") + os.pathsep + environment["PATH"]
        config.write_text(
            f"remote disable\nauth disable\nfileio disable\ninteractive no\nport {port}\n",
            encoding="ascii",
        )
        command = [str(rserve), "--RS-conf", str(config), "--no-save", "--no-restore"]
    else:
        raise ValueError(f"Unknown analytics extension: {kind}")
    kernel, _ = _api()
    job = _checked(kernel.CreateJobObjectW(None, None))
    process = None
    log_reader = None
    recent_log = deque(maxlen=60)
    try:
        limits = JobExtendedLimits()
        limits.basic.flags = 0x2000
        _checked(kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)))
        # Started suspended so the whole tree (uv's Python child included) is in the job.
        process = subprocess.Popen(command, cwd=work, env=environment, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT,
                                   creationflags=subprocess.CREATE_NO_WINDOW | CREATE_SUSPENDED)
        try:
            _checked(kernel.AssignProcessToJobObject(job, process._handle))
            if ctypes.WinDLL("ntdll").NtResumeProcess(wintypes.HANDLE(process._handle)) != 0:
                raise OSError(f"NtResumeProcess failed for {kind}.")
        except OSError:
            process.terminate()
            raise

        def drain_log():
            with process.stdout:
                for line in process.stdout:
                    recent_log.append(line.decode("utf-8", errors="replace"))

        log_reader = Thread(target=drain_log, daemon=True)
        log_reader.start()
        for delay in (0.2, 0.5, 1, 2, 3, 4, 5, 6, 8, 10, 15):
            time.sleep(delay)
            try:
                with socket.create_connection((HOST, port), timeout=1):
                    break
            except OSError:
                if process.poll() is not None:
                    break
        else:
            raise RuntimeError(f"{kind} did not listen on loopback:\n" + "".join(recent_log)[-3000:])
        if process.poll() is not None:
            raise RuntimeError(f"{kind} exited with code {process.returncode}:\n"
                               + "".join(recent_log)[-3000:])
        xml = work / "ExtSvcConfig.xml"
        write_extension_config(xml, kind, port)
        yield port, xml
    finally:
        terminate_service_job(kernel, job, process)
        if log_reader is not None:
            log_reader.join(timeout=2)


def extension_hook_source(config, port, kind):
    return (f"const configPath = {json.dumps(str(config))};\n"
            f"const expectedPort = {json.dumps(str(port))};\n"
            f"const expectedType = {json.dumps(f'ext-svc-type-{kind}')};\n{CONFIG_REDIRECT}")


@contextmanager
def analytics_extension(kind, work):
    """Run the service in work; yield (port, before_resume) for each Tableau launched against it.

    before_resume(pid, on_message=None) attaches Frida to the suspended process with CONFIG_REDIRECT and
    returns the loaded script (exports status()). Every attachment is detached when the service stops.
    """
    import frida

    attachments = []
    with extension_service(kind, work) as (port, config):
        def before_resume(pid, on_message=None):
            attachment = frida.attach(pid)
            attachments.append(attachment)
            script = attachment.create_script(extension_hook_source(config, port, kind))
            if on_message is not None:
                script.on("message", on_message)
            script.load()
            return script

        try:
            yield port, before_resume
        finally:
            for attachment in attachments:
                try:
                    attachment.detach()
                except frida.InvalidOperationError:
                    pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve-tabpy", required=True, type=Path, help="Path to the TabPy configuration file.")
    args = parser.parse_args()
    serve_tabpy(args.serve_tabpy)


if __name__ == "__main__":
    main()
