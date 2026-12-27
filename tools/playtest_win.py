# SPDX-License-Identifier: GPL-2.0-or-later
"""Run one test host away from the user's desktop. Only its own pipes and process handle are used."""
import ctypes as C
from ctypes import wintypes as W
import os
import queue
import subprocess
import threading
import uuid


class StartupInfo(C.Structure):
    _fields_ = [
        ("cb", W.DWORD), ("reserved", W.LPWSTR), ("desktop", W.LPWSTR), ("title", W.LPWSTR),
        ("position_and_size", W.DWORD * 7), ("flags", W.DWORD), ("show", W.WORD),
        ("reserved_size", W.WORD), ("reserved_data", W.LPVOID),
        ("stdin", W.HANDLE), ("stdout", W.HANDLE), ("stderr", W.HANDLE),
    ]


class ProcessInfo(C.Structure):
    _fields_ = [("process", W.HANDLE), ("thread", W.HANDLE), ("pid", W.DWORD), ("tid", W.DWORD)]


def api(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = result, args
    return fn


class Child:
    """Use STARTUPINFO.lpDesktop so even the game's own pop-ups stay on the test desktop."""
    def __init__(self, args, cwd):
        import msvcrt
        u = C.WinDLL("user32", use_last_error=True)
        k = C.WinDLL("kernel32", use_last_error=True)
        desktop = api(u, "CreateDesktopW", W.HANDLE, W.LPCWSTR, W.LPCWSTR, W.LPVOID,
                      W.DWORD, W.DWORD, W.LPVOID)
        self.close_desktop = api(u, "CloseDesktop", W.BOOL, W.HANDLE)
        self.close_handle = api(k, "CloseHandle", W.BOOL, W.HANDLE)
        self.wait = api(k, "WaitForSingleObject", W.DWORD, W.HANDLE, W.DWORD)
        self.terminate = api(k, "TerminateProcess", W.BOOL, W.HANDLE, W.UINT)
        create = api(k, "CreateProcessW", W.BOOL, W.LPCWSTR, W.LPWSTR, W.LPVOID, W.LPVOID,
                     W.BOOL, W.DWORD, W.LPVOID, W.LPCWSTR, C.POINTER(StartupInfo), C.POINTER(ProcessInfo))

        name = "ChaosBumps-test-" + uuid.uuid4().hex
        self.desk = desktop(name, None, None, 0, 0x10000000, None)  # GENERIC_ALL on our new desktop
        if not self.desk:
            raise C.WinError(C.get_last_error())
        self.handle = self.writer = self.reader = None
        self.replies = queue.Queue()
        try:
            r, w = os.pipe()
            self.writer = os.fdopen(w, "wb", buffering=0)
            with os.fdopen(r, "rb") as child_in, open(os.devnull, "wb") as null:
                r, w = os.pipe()
                self.reader = os.fdopen(r, "rb")
                with os.fdopen(w, "wb") as child_err:
                    si = StartupInfo(cb=C.sizeof(StartupInfo), desktop=name, flags=0x100)
                    si.stdin, si.stdout, si.stderr = (
                        msvcrt.get_osfhandle(f.fileno()) for f in (child_in, null, child_err))
                    pi = ProcessInfo()
                    command = C.create_unicode_buffer(subprocess.list2cmdline(args))
                    for fd in (si.stdin, si.stdout, si.stderr):
                        os.set_handle_inheritable(fd, True)
                    if not create(str(args[0]), command, None, None, True, subprocess.CREATE_NO_WINDOW,
                                  None, str(cwd), C.byref(si), C.byref(pi)):
                        raise C.WinError(C.get_last_error())
                    self.handle = pi.process
                    self.close_handle(pi.thread)
            threading.Thread(target=self._read, daemon=True).start()
            if self.reply(15) != "playtest ready":
                raise RuntimeError("Expected a host built with --playtest support.")
        except BaseException:
            self.close()
            raise

    def _read(self):
        try:
            for line in self.reader:
                if line.startswith(b"playtest "):
                    self.replies.put(line.decode("ascii", "replace").strip())
        finally:
            self.replies.put(None)

    def alive(self):
        return bool(self.handle and self.wait(self.handle, 0) == 258)  # WAIT_TIMEOUT

    def reply(self, timeout):
        try:
            answer = self.replies.get(timeout=timeout)
        except queue.Empty:
            raise RuntimeError("Host timed out. Check the game directory and host log.") from None
        if answer is None:
            raise RuntimeError("Host exited. Check the game directory, --playtest support and host log.")
        return answer

    def send(self, line):
        if not self.alive():
            raise RuntimeError("Test host has exited.")
        self.writer.write(line.encode("ascii") + b"\n")
        try:
            reply = self.reply(5)
        except RuntimeError:
            self.close()  # Don't let a late reply satisfy the next command.
            raise
        if not reply.startswith("playtest ok "):
            raise RuntimeError("Host rejected the command or the screen isn't ready.")
        return int(reply.split()[2])

    def close(self):
        forced = False
        if self.writer:
            self.writer.close()  # EOF asks the host to close normally.
        if self.handle:
            if self.wait(self.handle, 2500) == 258:
                forced = True
                self.terminate(self.handle, 1)
                self.wait(self.handle, 2500)
            self.close_handle(self.handle)
            self.handle = None
        if self.reader:
            self.reader.close()
        if self.desk:
            self.close_desktop(self.desk)
            self.desk = None
        return forced
