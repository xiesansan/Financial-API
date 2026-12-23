"""Wake an existing Portal in the same Windows desktop session without sharing its URL."""
import ctypes
from ctypes import wintypes
from hashlib import sha256
import os
from pathlib import Path
import threading


def event_name(port, database):
    key = os.path.normcase(str(Path(database).resolve()))
    return "Local\\WatchAlerts-{}-{}".format(port, sha256(key.encode()).hexdigest()[:24])


def _kernel():
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    api.CreateEventW.restype = wintypes.HANDLE
    api.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    api.OpenEventW.restype = wintypes.HANDLE
    api.SetEvent.argtypes = [wintypes.HANDLE]
    api.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    api.WaitForSingleObject.restype = wintypes.DWORD
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    return api


def request(port, database):
    if os.name != "nt":
        return False
    api = _kernel()
    handle = api.OpenEventW(0x0002, False, event_name(port, database))  # EVENT_MODIFY_STATE
    if not handle:
        return False
    try:
        return bool(api.SetEvent(handle))
    finally:
        api.CloseHandle(handle)


def listen(port, database, stop, callback):
    if os.name != "nt":
        return
    api = _kernel()
    handle = api.CreateEventW(None, False, False, event_name(port, database))
    if not handle:
        return

    def wait():
        try:
            while not stop.is_set():
                result = api.WaitForSingleObject(handle, 500)
                if result == 0 and not stop.is_set():
                    callback()
                elif result != 258:  # WAIT_TIMEOUT
                    break
        finally:
            api.CloseHandle(handle)

    worker = threading.Thread(target=wait, daemon=True)
    worker.start()
    return worker
