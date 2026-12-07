"""Launch a Windows process on a desktop separate from the input desktop."""

from concurrent.futures import ThreadPoolExecutor
import ctypes
from ctypes import wintypes
import math
import os
import shutil
import subprocess
import time
import uuid

from tableau_work_root import temp_root

# Held open by the launcher while its tree runs: Windows refuses to delete an open file, so a folder whose
# owner file can be deleted belongs to a launcher that is gone.
OWNER_FILE = ".owner"
# Tableau's -D property for its log directory (also passed by Tableau to its own child processes); without it
# every session writes into the user's repository (Documents/My Tableau Repository/Logs) on C:.
LOG_DIR_PROPERTY = "-DLogDir="
LOG_DIR_NAME = "logs"


class StartupInfo(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD), ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p), ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE),
    ]


class ProcessInfo(ctypes.Structure):
    _fields_ = [
        ("process", wintypes.HANDLE), ("thread", wintypes.HANDLE),
        ("process_id", wintypes.DWORD), ("thread_id", wintypes.DWORD),
    ]


class JobBasicLimits(ctypes.Structure):
    _fields_ = [
        ("process_time_limit", ctypes.c_longlong), ("job_time_limit", ctypes.c_longlong),
        ("flags", wintypes.DWORD), ("min_working_set", ctypes.c_size_t),
        ("max_working_set", ctypes.c_size_t), ("process_limit", wintypes.DWORD),
        ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
        ("scheduling", wintypes.DWORD),
    ]


class JobExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("basic", JobBasicLimits), ("io_counters", ctypes.c_ulonglong * 6),
        ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
        ("peak_process_memory", ctypes.c_size_t), ("peak_job_memory", ctypes.c_size_t),
    ]


def _function(dll, name, result, *arguments):
    function = getattr(dll, name)
    function.restype = result
    function.argtypes = arguments
    return function


def _api():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    user = ctypes.WinDLL("user32", use_last_error=True)
    handle, boolean, dword = wintypes.HANDLE, wintypes.BOOL, wintypes.DWORD
    string, pointer = wintypes.LPCWSTR, ctypes.c_void_p
    _function(user, "CreateDesktopW", handle, string, string, pointer, dword, dword, pointer)
    _function(user, "CloseDesktop", boolean, handle)
    _function(kernel, "CreateJobObjectW", handle, pointer, string)
    _function(kernel, "SetInformationJobObject", boolean, handle, ctypes.c_int, pointer, dword)
    _function(kernel, "AssignProcessToJobObject", boolean, handle, handle)
    _function(kernel, "CreateProcessW", boolean, string, wintypes.LPWSTR, pointer, pointer,
              boolean, dword, pointer, string, ctypes.POINTER(StartupInfo), ctypes.POINTER(ProcessInfo))
    _function(kernel, "ResumeThread", dword, handle)
    _function(kernel, "TerminateJobObject", boolean, handle, wintypes.UINT)
    _function(kernel, "TerminateProcess", boolean, handle, wintypes.UINT)
    _function(kernel, "WaitForSingleObject", dword, handle, dword)
    _function(kernel, "GetExitCodeProcess", boolean, handle, ctypes.POINTER(dword))
    _function(kernel, "CloseHandle", boolean, handle)
    return kernel, user


def _checked(result):
    if not result:
        raise ctypes.WinError(ctypes.get_last_error())
    return result


class DesktopProcess:
    def __init__(self, args, pid, process, job, desktop, name, kernel, user, temp, owner):
        self.args = args
        self.pid = pid
        self.returncode = None
        self.desktop_name = name
        self.temp = temp
        self._owner = owner
        self._process = process
        self._job = job
        self._desktop = desktop
        self._kernel = kernel
        self._user = user

    def poll(self):
        try:
            return self.wait(timeout=0)
        except subprocess.TimeoutExpired:
            return None

    def resize_main_window(self, width, height):
        """Resize the largest titled top-level window owned by this process."""
        user = self._user
        hwnd, flag, dword = wintypes.HWND, wintypes.BOOL, wintypes.DWORD
        callback_type = ctypes.WINFUNCTYPE(flag, hwnd, wintypes.LPARAM)
        _function(user, "EnumDesktopWindows", flag, wintypes.HANDLE, callback_type, wintypes.LPARAM)
        _function(user, "GetWindowThreadProcessId", dword, hwnd, ctypes.POINTER(dword))
        _function(user, "GetWindowTextLengthW", ctypes.c_int, hwnd)
        _function(user, "GetWindowRect", flag, hwnd, ctypes.POINTER(wintypes.RECT))
        _function(user, "IsWindowVisible", flag, hwnd)
        _function(user, "SetWindowPos", flag, hwnd, hwnd, ctypes.c_int, ctypes.c_int,
                  ctypes.c_int, ctypes.c_int, wintypes.UINT)
        candidates = []

        @callback_type
        def collect(window, _):
            owner = dword()
            user.GetWindowThreadProcessId(window, ctypes.byref(owner))
            if owner.value == self.pid and user.IsWindowVisible(window) and user.GetWindowTextLengthW(window):
                rect = wintypes.RECT()
                if user.GetWindowRect(window, ctypes.byref(rect)):
                    candidates.append(((rect.right - rect.left) * (rect.bottom - rect.top), window))
            return True

        _checked(user.EnumDesktopWindows(self._desktop, collect, 0))
        if not candidates:
            raise RuntimeError("Tableau did not create a titled window on the private desktop.")
        window = max(candidates)[1]
        # SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS.
        _checked(user.SetWindowPos(window, None, 0, 0, width, height, 0x4016))
        rect = wintypes.RECT()
        for delay in (0.1, 0.3, 0.6, 1):
            time.sleep(delay)
            _checked(user.GetWindowRect(window, ctypes.byref(rect)))
            size = (rect.right - rect.left, rect.bottom - rect.top)
            if size == (width, height):
                return size
        return size

    def terminate(self):
        if self.returncode is None:
            _checked(self._kernel.TerminateJobObject(self._job, 1))

    def wait(self, timeout=None):
        if self.returncode is not None:
            return self.returncode
        milliseconds = 0xFFFFFFFF if timeout is None else min(0xFFFFFFFE, max(0, math.ceil(timeout * 1000)))
        status = self._kernel.WaitForSingleObject(self._process, milliseconds)
        if status == 0x102:
            raise subprocess.TimeoutExpired(self.args, timeout)
        if status != 0:
            raise ctypes.WinError(ctypes.get_last_error())
        exit_code = wintypes.DWORD()
        _checked(self._kernel.GetExitCodeProcess(self._process, ctypes.byref(exit_code)))
        self.returncode = exit_code.value
        # Closing the job ends the rest of the tree (KILL_ON_JOB_CLOSE); then its TEMP folder goes.
        self._kernel.CloseHandle(self._job)
        self._kernel.CloseHandle(self._process)
        self._user.CloseDesktop(self._desktop)
        self._owner.close()
        _remove_temp(self.temp)
        return self.returncode


def _prune_temp(root):
    """Delete TEMP folders (Temp/<n>) of launched trees whose launcher is gone (it died before it could)."""
    if not os.path.isdir(root):
        return
    for entry in os.scandir(root):
        if not entry.is_dir() or not entry.name.isdigit():
            continue
        try:
            os.remove(os.path.join(entry.path, OWNER_FILE))
        except FileNotFoundError:
            pass
        except PermissionError:
            continue  # its launcher still holds it
        shutil.rmtree(entry.path, ignore_errors=True)


def _new_temp(root):
    """Create the lowest unused numbered folder under `root` (the mkdir is the claim, so launches cannot collide)."""
    number = 1
    while True:
        folder = os.path.join(root, str(number))
        try:
            os.mkdir(folder)
            return folder
        except FileExistsError:
            number += 1


def _remove_temp(folder):
    """Delete a launched tree's TEMP folder; files of exiting processes may stay locked for a moment."""
    for delay in (0, 0.5, 1, 2, 4):
        time.sleep(delay)
        shutil.rmtree(folder, ignore_errors=True)
        if not os.path.exists(folder):
            return


def tableau_arguments(args, temp):
    """`args` with Tableau's log directory set to a folder inside the session's TEMP folder (removed with it)."""
    return [args[0], LOG_DIR_PROPERTY + os.path.join(temp, LOG_DIR_NAME), *args[1:]]


def _environment_block(temp):
    environment = dict(os.environ)
    environment["TEMP"] = temp
    environment["TMP"] = temp
    return "".join(f"{key}={value}\0" for key, value in sorted(environment.items(), key=lambda item: item[0].upper())) + "\0"


def _launch(args, cwd, before_resume):
    kernel, user = _api()
    # Each launched tree gets its own TEMP/TMP (Tableau extracts packaged workbooks there), deleted on exit.
    root = str(temp_root())
    os.makedirs(root, exist_ok=True)
    _prune_temp(root)
    temp = _new_temp(root)
    name = f"Tableau-{os.path.basename(temp)}-{uuid.uuid4().hex[:8]}"  # the desktop's name
    owner = open(os.path.join(temp, OWNER_FILE), "w")  # noqa: SIM115 - held open for the tree's lifetime
    # DESKTOP_READOBJECTS | DESKTOP_CREATEWINDOW | DESKTOP_ENUMERATE.
    desktop = _checked(user.CreateDesktopW(name, None, None, 0, 0x43, None))
    job = None
    process = ProcessInfo()
    try:
        job = _checked(kernel.CreateJobObjectW(None, None))
        limits = JobExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        _checked(kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)))
        startup = StartupInfo()
        startup.cb = ctypes.sizeof(startup)
        startup.lpDesktop = name
        startup.dwFlags = 0x80  # STARTF_FORCEOFFFEEDBACK
        command = ctypes.create_unicode_buffer(subprocess.list2cmdline(tableau_arguments(args, temp)))
        environment = ctypes.create_unicode_buffer(_environment_block(temp))
        # Assign the whole process tree to the job before the first instruction.
        # CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT.
        _checked(kernel.CreateProcessW(args[0], command, None, None, False, 0x404, environment, cwd,
                                       ctypes.byref(startup), ctypes.byref(process)))
        _checked(kernel.AssignProcessToJobObject(job, process.process))
        if before_resume is not None:
            before_resume(process.process_id)
        if kernel.ResumeThread(process.thread) == 0xFFFFFFFF:
            raise ctypes.WinError(ctypes.get_last_error())
        return DesktopProcess(args, process.process_id, process.process, job, desktop, name, kernel, user, temp,
                              owner)
    except BaseException:
        if process.process:
            kernel.TerminateProcess(process.process, 1)
            kernel.WaitForSingleObject(process.process, 5000)
            kernel.CloseHandle(process.process)
        if job:
            kernel.CloseHandle(job)
        user.CloseDesktop(desktop)
        owner.close()
        _remove_temp(temp)
        raise
    finally:
        if process.thread:
            kernel.CloseHandle(process.thread)


def launch_on_private_desktop(args, *, cwd=None, before_resume=None):
    """Return a process with Popen-style pid, poll, terminate, and wait methods."""
    if os.name != "nt":
        raise OSError("Private desktop launching requires Windows")
    arguments = [os.fspath(argument) for argument in args]
    if not arguments or not os.path.isabs(arguments[0]):
        raise ValueError("The process executable must be an absolute path")
    # Keep any desktop association from CreateDesktop on a short-lived thread.
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(
            _launch, arguments, os.fspath(cwd) if cwd is not None else None, before_resume,
        ).result()
