"""Windows GPU engine performance counters; no vendor-specific driver required."""
import ctypes
import math
import time
from ctypes import wintypes

COUNTER_PATH = r'\GPU Engine(*)\Utilization Percentage'
PDH_MORE_DATA = 0x800007D2
PDH_FMT_DOUBLE = 0x200
HANDLE = ctypes.c_void_p
DWORD = ctypes.c_uint32
DWORD_PTR = ctypes.c_size_t

class Value(ctypes.Structure):
    _fields_ = [('status', DWORD), ('value', ctypes.c_double)]

class Item(ctypes.Structure):
    _fields_ = [('name', ctypes.c_wchar_p), ('value', Value)]

class GPUStats:
    def __init__(self):
        self.query = None
        self.counter = None
        self.pdh = None
        self.retry_at = 0.
        self.failures = 0

    def _load(self):
        pdh = ctypes.WinDLL('pdh')
        signatures = {
            'PdhOpenQueryW': [wintypes.LPCWSTR, DWORD_PTR, ctypes.POINTER(HANDLE)],
            'PdhAddEnglishCounterW': [HANDLE, wintypes.LPCWSTR, DWORD_PTR, ctypes.POINTER(HANDLE)],
            'PdhCollectQueryData': [HANDLE],
            'PdhGetFormattedCounterArrayW': [HANDLE, DWORD, ctypes.POINTER(DWORD), ctypes.POINTER(DWORD), ctypes.c_void_p],
            'PdhCloseQuery': [HANDLE],
        }
        for name, args in signatures.items():
            fn = getattr(pdh, name)
            fn.argtypes = args
            fn.restype = ctypes.c_int32
        return pdh

    def _reset(self):
        if self.query is not None:
            self.pdh.PdhCloseQuery(self.query)
        self.query = self.counter = None
        self.failures = 0
        self.retry_at = time.monotonic() + 3

    def _failed(self):
        self.failures += 1
        if self.failures >= 3:
            self._reset()
        return '—'

    def read(self):
        if time.monotonic() < self.retry_at:
            return '—'
        try:
            if self.pdh is None:
                self.pdh = self._load()
            pdh = self.pdh
            if self.query is None:
                q, c = HANDLE(), HANDLE()
                if pdh.PdhOpenQueryW(None, 0, ctypes.byref(q)):
                    self._reset()
                    return '—'
                self.query = q
                if pdh.PdhAddEnglishCounterW(q, COUNTER_PATH, 0, ctypes.byref(c)):
                    self._reset()
                    return '—'
                self.counter = c
                if pdh.PdhCollectQueryData(q):
                    self._reset()
                return '—'  # Rate counters need two samples.
            if pdh.PdhCollectQueryData(self.query):
                return self._failed()
            # The number of GPU-engine instances may change between calls.
            for _ in range(3):
                size, count = DWORD(), DWORD()
                status = pdh.PdhGetFormattedCounterArrayW(self.counter, PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), None)
                if status & 0xffffffff != PDH_MORE_DATA or not size.value:
                    return self._failed()
                buf = ctypes.create_string_buffer(size.value)
                status = pdh.PdhGetFormattedCounterArrayW(self.counter, PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), buf)
                if status & 0xffffffff == PDH_MORE_DATA:
                    continue
                if status:
                    return self._failed()
                items = ctypes.cast(buf, ctypes.POINTER(Item))
                engines = {}
                for i in range(count.value):
                    item = items[i]
                    value = item.value.value
                    if item.value.status not in (0, 1) or not math.isfinite(value):
                        continue
                    # Remove the process ID, retaining the adapter and engine ID.
                    key = (item.name or '').split('_', 2)[-1]
                    engines[key] = engines.get(key, 0.) + max(0., value)
                if not engines:
                    return self._failed()
                self.failures = 0
                return f'{min(100., max(engines.values())):.0f}%'
            return self._failed()
        except Exception:
            self._reset()
            return '—'

