"""Bounded, single-flight provider reads for the loopback dashboard."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import BoundedSemaphore, Lock
from time import monotonic
from http.server import ThreadingHTTPServer


@dataclass
class Entry:
    data: object = None
    seen: float = 0
    retry: float = 0
    pending: bool = False
    error: bool = False
    generation: int = 0


class ProviderReads:
    def __init__(self, clock=monotonic):
        self.clock = clock
        self.lock = Lock()
        self.groups = {name: Lock() for name in ("kaggle", "cmux")}
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="provider")
        self.entries = {}
        self.closed = False

    def request(self, key, domain, load, ttl, rejected=lambda _: False):
        with self.lock:
            entry = self.entries.setdefault(key, Entry())
            now = self.clock()
            fresh = entry.data is not None and now - entry.seen < ttl and not entry.error
            if not fresh and not entry.pending and now >= entry.retry and not self.closed:
                entry.pending = True
                self.pool.submit(self._read, entry, self.groups[domain], load, rejected, entry.generation)
            status = ("FRESH" if fresh else "STALE" if entry.data is not None
                      else "ERROR" if entry.error else "LOADING")
            return entry.data, status

    def _read(self, entry, gate, load, rejected, generation):
        try:
            with gate:
                data = load()
            if rejected(data):
                raise ValueError("Read failed")
        except Exception:
            with self.lock:
                entry.pending = False
                if generation != entry.generation:
                    return
                entry.error = True
                entry.retry = self.clock() + 5
        else:
            with self.lock:
                entry.pending = False
                if generation != entry.generation:
                    return
                entry.data, entry.seen = data, self.clock()
                entry.error = False
                entry.retry = 0

    def peek(self, key):
        with self.lock:
            entry = self.entries.get(key)
            return entry.data if entry else None

    def invalidate(self, *keys):
        with self.lock:
            for key in keys:
                if entry := self.entries.get(key):
                    entry.generation += 1
                    entry.data = None
                    entry.retry = 0
                    entry.error = False

    def close(self):
        with self.lock:
            self.closed = True
        self.pool.shutdown(wait=True, cancel_futures=True)


class BoundedHTTPServer(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, *args, **kwargs):
        self.slots = BoundedSemaphore(12)
        super().__init__(*args, **kwargs)

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            try:
                request.settimeout(.2)
                request.sendall(b"HTTP/1.0 503 Service Unavailable\r\nContent-Length: 0\r\n\r\n")
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()
