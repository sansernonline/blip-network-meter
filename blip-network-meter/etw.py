"""ETW consumer for per-process network bytes (SRS FR-501..507).

Optional module. blip.py imports it only when config process_monitor is true.
Kept out of blip.py because it is admin-only, off by default, and must not be
read (or paid for) by anyone running Blip in its normal low-power mode.

Why ETW: Windows exposes no per-process network performance counter. Task
Manager itself consumes the Microsoft-Windows-Kernel-Network provider, which
emits one event per packet. That is expensive by nature, so the hot path below
does the minimum: read two little-endian uint32s at fixed offsets and add them
into a dict. Name resolution, formatting and SQLite writes all happen later,
once per sample, on the caller's thread.

No third-party dependency: the Win32 calls are declared with ctypes here
rather than via pywintrace, whose last release was 2019.
"""
import ctypes
import logging
import struct
import threading
from ctypes import POINTER, Structure, byref, c_uint16, c_uint32, c_uint64, c_void_p, c_wchar_p

# Microsoft-Windows-Kernel-Network {7DD42A49-5329-4832-8DFD-43D979153A88}
PROVIDER = (0x7DD42A49, 0x5329, 0x4832, (0x8D, 0xFD, 0x43, 0xD9, 0x79, 0x15, 0x3A, 0x88))
SESSION_NAME = "Blip-Network"

# Event IDs of the provider's data-transfer events. Every one of these templates
# begins with PID (uint32) then size (uint32), which is all we read.
#            TCPv4  TCPv6  UDPv4  UDPv6
SENT_IDS = frozenset((10, 26, 42, 58))
RECV_IDS = frozenset((11, 27, 43, 59))

_HEAD = struct.Struct("<II").unpack_from  # pid, size


def parse(event_id, data, length):
    """-> (pid, rx, tx) for a data-transfer event, else None."""
    if length < 8:
        return None
    if event_id in RECV_IDS:
        pid, size = _HEAD(data)
        return pid, size, 0
    if event_id in SENT_IDS:
        pid, size = _HEAD(data)
        return pid, 0, size
    return None


class Aggregator:
    """Per-PID byte totals. Written from the ETW thread, drained by the sampler."""

    def __init__(self):
        self._lock = threading.Lock()
        self._totals = {}
        self.events = 0
        self.dropped = 0

    def add(self, event_id, data, length):
        hit = parse(event_id, data, length)
        if hit is None:
            return False
        pid, rx, tx = hit
        with self._lock:
            self.events += 1
            slot = self._totals.get(pid)
            if slot is None:
                self._totals[pid] = [rx, tx]
            else:
                slot[0] += rx
                slot[1] += tx
        return True

    def drain(self):
        """Return {pid: (rx, tx)} accumulated since the last call, and reset."""
        with self._lock:
            out, self._totals = self._totals, {}
        return {pid: (v[0], v[1]) for pid, v in out.items()}


# --------------------------------------------------------------- Win32 layer
# Declared lazily so this module still imports (and its parsing stays testable)
# on machines without the Windows API.

EVENT_TRACE_REAL_TIME_MODE = 0x00000100
PROCESS_TRACE_MODE_REAL_TIME = 0x00000100
PROCESS_TRACE_MODE_EVENT_RECORD = 0x10000000
WNODE_FLAG_TRACED_GUID = 0x00020000
EVENT_CONTROL_CODE_ENABLE_PROVIDER = 1
EVENT_TRACE_CONTROL_STOP = 1
INVALID_HANDLE = 0xFFFFFFFFFFFFFFFF
ERROR_ALREADY_EXISTS = 183
ERROR_ACCESS_DENIED = 5
KEYWORD_IPV4_IPV6 = 0x30

# Expected x64 sizes; a mismatch means a field was mistyped and the callback
# pointer would land at the wrong offset, so we refuse to start.
SIZES = {"GUID": 16, "WNODE_HEADER": 48, "EVENT_TRACE_PROPERTIES": 120,
         "EVENT_TRACE_HEADER": 48, "EVENT_TRACE": 88, "TIME_ZONE_INFORMATION": 172,
         "TRACE_LOGFILE_HEADER": 280, "EVENT_TRACE_LOGFILEW": 448,
         "EVENT_HEADER": 80, "EVENT_RECORD": 112}


class GUID(Structure):
    _fields_ = [("Data1", c_uint32), ("Data2", c_uint16), ("Data3", c_uint16),
                ("Data4", ctypes.c_ubyte * 8)]


class WNODE_HEADER(Structure):
    _fields_ = [("BufferSize", c_uint32), ("ProviderId", c_uint32),
                ("HistoricalContext", c_uint64), ("TimeStamp", c_uint64),
                ("Guid", GUID), ("ClientContext", c_uint32), ("Flags", c_uint32)]


class EVENT_TRACE_PROPERTIES(Structure):
    _fields_ = [("Wnode", WNODE_HEADER), ("BufferSize", c_uint32),
                ("MinimumBuffers", c_uint32), ("MaximumBuffers", c_uint32),
                ("MaximumFileSize", c_uint32), ("LogFileMode", c_uint32),
                ("FlushTimer", c_uint32), ("EnableFlags", c_uint32),
                ("AgeLimit", ctypes.c_int32), ("NumberOfBuffers", c_uint32),
                ("FreeBuffers", c_uint32), ("EventsLost", c_uint32),
                ("BuffersWritten", c_uint32), ("LogBuffersLost", c_uint32),
                ("RealTimeBuffersLost", c_uint32), ("LoggerThreadId", c_void_p),
                ("LogFileNameOffset", c_uint32), ("LoggerNameOffset", c_uint32)]


class EVENT_TRACE_HEADER(Structure):
    _fields_ = [("Size", c_uint16), ("FieldTypeFlags", c_uint16), ("Version", c_uint32),
                ("ThreadId", c_uint32), ("ProcessId", c_uint32), ("TimeStamp", c_uint64),
                ("Guid", GUID), ("ProcessorTime", c_uint64)]


class EVENT_TRACE(Structure):
    _fields_ = [("Header", EVENT_TRACE_HEADER), ("InstanceId", c_uint32),
                ("ParentInstanceId", c_uint32), ("ParentGuid", GUID),
                ("MofData", c_void_p), ("MofLength", c_uint32), ("ClientContext", c_uint32)]


class SYSTEMTIME(Structure):
    _fields_ = [(n, c_uint16) for n in ("wYear", "wMonth", "wDayOfWeek", "wDay",
                                        "wHour", "wMinute", "wSecond", "wMilliseconds")]


class TIME_ZONE_INFORMATION(Structure):
    _fields_ = [("Bias", ctypes.c_int32), ("StandardName", c_uint16 * 32),
                ("StandardDate", SYSTEMTIME), ("StandardBias", ctypes.c_int32),
                ("DaylightName", c_uint16 * 32), ("DaylightDate", SYSTEMTIME),
                ("DaylightBias", ctypes.c_int32)]


class TRACE_LOGFILE_HEADER(Structure):
    _fields_ = [("BufferSize", c_uint32), ("Version", c_uint32),
                ("ProviderVersion", c_uint32), ("NumberOfProcessors", c_uint32),
                ("EndTime", c_uint64), ("TimerResolution", c_uint32),
                ("MaximumFileSize", c_uint32), ("LogFileMode", c_uint32),
                ("BuffersWritten", c_uint32), ("LogInstanceGuid", GUID),
                ("LoggerName", c_void_p), ("LogFileName", c_void_p),
                ("TimeZone", TIME_ZONE_INFORMATION), ("BootTime", c_uint64),
                ("PerfFreq", c_uint64), ("StartTime", c_uint64),
                ("ReservedFlags", c_uint32), ("BuffersLost", c_uint32)]


class EVENT_DESCRIPTOR(Structure):
    _fields_ = [("Id", c_uint16), ("Version", ctypes.c_ubyte), ("Channel", ctypes.c_ubyte),
                ("Level", ctypes.c_ubyte), ("Opcode", ctypes.c_ubyte),
                ("Task", c_uint16), ("Keyword", c_uint64)]


class EVENT_HEADER(Structure):
    _fields_ = [("Size", c_uint16), ("HeaderType", c_uint16), ("Flags", c_uint16),
                ("EventProperty", c_uint16), ("ThreadId", c_uint32),
                ("ProcessId", c_uint32), ("TimeStamp", c_uint64),
                ("ProviderId", GUID), ("EventDescriptor", EVENT_DESCRIPTOR),
                ("ProcessorTime", c_uint64), ("ActivityId", GUID)]


class ETW_BUFFER_CONTEXT(Structure):
    _fields_ = [("ProcessorNumber", ctypes.c_ubyte), ("Alignment", ctypes.c_ubyte),
                ("LoggerId", c_uint16)]


class EVENT_RECORD(Structure):
    _fields_ = [("EventHeader", EVENT_HEADER), ("BufferContext", ETW_BUFFER_CONTEXT),
                ("ExtendedDataCount", c_uint16), ("UserDataLength", c_uint16),
                ("ExtendedData", c_void_p), ("UserData", c_void_p),
                ("UserContext", c_void_p)]


def _logfile_type():
    """EVENT_TRACE_LOGFILEW, whose callback field offset depends on every
    struct above being byte-exact."""
    # WINFUNCTYPE on Windows; CFUNCTYPE elsewhere so the layout stays checkable
    factory = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
    callback = factory(None, POINTER(EVENT_RECORD))

    class EVENT_TRACE_LOGFILEW(Structure):
        _fields_ = [("LogFileName", c_wchar_p), ("LoggerName", c_wchar_p),
                    ("CurrentTime", c_uint64), ("BuffersRead", c_uint32),
                    ("ProcessTraceMode", c_uint32), ("CurrentEvent", EVENT_TRACE),
                    ("LogfileHeader", TRACE_LOGFILE_HEADER),
                    ("BufferCallback", c_void_p), ("BufferSize", c_uint32),
                    ("Filled", c_uint32), ("EventsLost", c_uint32),
                    ("EventRecordCallback", callback), ("IsKernelTrace", c_uint32),
                    ("Context", c_void_p)]

    return EVENT_TRACE_LOGFILEW, callback


def check_layout():
    """Verify every struct matches the documented x64 layout. Raises on drift."""
    actual = {
        "GUID": ctypes.sizeof(GUID), "WNODE_HEADER": ctypes.sizeof(WNODE_HEADER),
        "EVENT_TRACE_PROPERTIES": ctypes.sizeof(EVENT_TRACE_PROPERTIES),
        "EVENT_TRACE_HEADER": ctypes.sizeof(EVENT_TRACE_HEADER),
        "EVENT_TRACE": ctypes.sizeof(EVENT_TRACE),
        "TIME_ZONE_INFORMATION": ctypes.sizeof(TIME_ZONE_INFORMATION),
        "TRACE_LOGFILE_HEADER": ctypes.sizeof(TRACE_LOGFILE_HEADER),
        "EVENT_HEADER": ctypes.sizeof(EVENT_HEADER),
        "EVENT_RECORD": ctypes.sizeof(EVENT_RECORD),
    }
    actual["EVENT_TRACE_LOGFILEW"] = ctypes.sizeof(_logfile_type()[0])
    bad = {k: (v, SIZES[k]) for k, v in actual.items() if v != SIZES[k]}
    if bad:
        raise RuntimeError(f"ETW struct layout mismatch (got, want): {bad}")
    return actual


class Session:
    """A real-time ETW session feeding an Aggregator.

    ProcessTrace blocks until the session is stopped, so it gets its own
    thread. That is the second thread in the process and exists only while
    process_monitor is on (SRS NFR-02 note).
    """

    def __init__(self, aggregator=None, name=SESSION_NAME):
        self.totals = aggregator or Aggregator()
        self.name = name
        self.running = False
        self._advapi = self._trace = self._handle = self._session = None
        self._props = self._cb = self._thread = None

    # -- lifecycle ---------------------------------------------------------

    def start(self):
        if self.running:
            return True
        check_layout()
        self._advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        self._declare()
        self._stop_stale()
        self._start_session()
        self._enable_provider()
        self._open_trace()
        self._thread = threading.Thread(target=self._consume, name="blip-etw", daemon=True)
        self._thread.start()
        self.running = True
        logging.info("ETW session '%s' started", self.name)
        return True

    def stop(self):
        if not self.running:
            return
        self.running = False
        try:
            if self._session:
                self._advapi.ControlTraceW(self._session, None, byref(self._props),
                                           EVENT_TRACE_CONTROL_STOP)
            if self._handle not in (None, INVALID_HANDLE):
                self._advapi.CloseTrace(self._handle)
        except Exception as e:
            logging.warning("ETW stop: %s", e)
        if self._thread:
            self._thread.join(timeout=5)
        logging.info("ETW session stopped (%d events seen)", self.totals.events)

    def drain(self):
        return self.totals.drain()

    # -- Win32 plumbing ----------------------------------------------------

    def _declare(self):
        a = self._advapi
        a.StartTraceW.argtypes = [POINTER(c_uint64), c_wchar_p, POINTER(EVENT_TRACE_PROPERTIES)]
        a.StartTraceW.restype = c_uint32
        a.ControlTraceW.argtypes = [c_uint64, c_wchar_p, POINTER(EVENT_TRACE_PROPERTIES), c_uint32]
        a.ControlTraceW.restype = c_uint32
        a.EnableTraceEx2.argtypes = [c_uint64, POINTER(GUID), c_uint32, ctypes.c_ubyte,
                                     c_uint64, c_uint64, c_uint32, c_void_p]
        a.EnableTraceEx2.restype = c_uint32
        a.CloseTrace.argtypes = [c_uint64]
        a.CloseTrace.restype = c_uint32
        a.ProcessTrace.argtypes = [POINTER(c_uint64), c_uint32, c_void_p, c_void_p]
        a.ProcessTrace.restype = c_uint32
        self._logfile_cls, self._cb_type = _logfile_type()
        a.OpenTraceW.argtypes = [POINTER(self._logfile_cls)]
        a.OpenTraceW.restype = c_uint64

    def _make_props(self):
        """EVENT_TRACE_PROPERTIES followed by the session name, as Win32 wants."""
        head = ctypes.sizeof(EVENT_TRACE_PROPERTIES)
        total = head + (len(self.name) + 1) * 2 + 2
        buf = (ctypes.c_byte * total)()
        props = ctypes.cast(buf, POINTER(EVENT_TRACE_PROPERTIES)).contents
        props.Wnode.BufferSize = total
        props.Wnode.Flags = WNODE_FLAG_TRACED_GUID
        props.Wnode.ClientContext = 1  # QueryPerformanceCounter
        props.LogFileMode = EVENT_TRACE_REAL_TIME_MODE
        props.BufferSize = 64          # KB per buffer
        props.MinimumBuffers = 4
        props.MaximumBuffers = 16
        props.FlushTimer = 1
        props.LoggerNameOffset = head
        self._buf = buf                # keep alive: props points into it
        return props

    def _stop_stale(self):
        """A previous crash can leave the session registered; stopping an
        absent session just returns an error we ignore."""
        self._advapi.ControlTraceW(0, self.name, byref(self._make_props()),
                                   EVENT_TRACE_CONTROL_STOP)

    def _start_session(self):
        self._props = self._make_props()
        handle = c_uint64(0)
        rc = self._advapi.StartTraceW(byref(handle), self.name, byref(self._props))
        if rc == ERROR_ACCESS_DENIED:
            raise PermissionError("starting an ETW session needs administrator rights")
        if rc == ERROR_ALREADY_EXISTS:
            raise RuntimeError(f"ETW session '{self.name}' already exists")
        if rc:
            raise OSError(rc, f"StartTraceW failed ({rc})")
        self._session = handle.value

    def _enable_provider(self):
        guid = GUID(PROVIDER[0], PROVIDER[1], PROVIDER[2], (ctypes.c_ubyte * 8)(*PROVIDER[3]))
        rc = self._advapi.EnableTraceEx2(self._session, byref(guid),
                                         EVENT_CONTROL_CODE_ENABLE_PROVIDER,
                                         4,  # TRACE_LEVEL_INFORMATION
                                         KEYWORD_IPV4_IPV6, 0, 0, None)
        if rc:
            self.stop()
            raise OSError(rc, f"EnableTraceEx2 failed ({rc})")

    def _open_trace(self):
        self._cb = self._cb_type(self._on_event)   # keep alive: Win32 holds this
        log = self._logfile_cls()
        log.LoggerName = self.name
        log.ProcessTraceMode = PROCESS_TRACE_MODE_REAL_TIME | PROCESS_TRACE_MODE_EVENT_RECORD
        log.EventRecordCallback = self._cb
        self._logfile = log
        handle = self._advapi.OpenTraceW(byref(log))
        if handle == INVALID_HANDLE:
            err = ctypes.get_last_error()
            raise OSError(err, f"OpenTraceW failed ({err})")
        self._handle = handle

    def _consume(self):
        h = (c_uint64 * 1)(self._handle)
        try:
            rc = self._advapi.ProcessTrace(h, 1, None, None)
            if rc and self.running:
                logging.warning("ProcessTrace returned %d", rc)
        except Exception as e:
            logging.warning("ETW consumer stopped: %s", e)

    def _on_event(self, record):
        """Hot path — runs once per packet. Keep it to two integer reads."""
        try:
            rec = record.contents
            length = rec.UserDataLength
            if length < 8 or not rec.UserData:
                return
            eid = rec.EventHeader.EventDescriptor.Id
            if eid not in RECV_IDS and eid not in SENT_IDS:
                return
            data = ctypes.string_at(rec.UserData, 8)
            self.totals.add(eid, data, 8)
        except Exception:
            self.totals.dropped += 1


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False
