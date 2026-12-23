"""One-shot scheduling for derived values. Raw observations bypass this layer."""
import asyncio

LIVE = 5
DAILY = LIVE
LONG_PERIOD = LIVE
BALANCE = LIVE


class LatestUpdate:
    """Keep one latest callback per entity and a fixed monotonic deadline."""

    def __init__(self, interval):
        self.interval = interval
        self.last = None
        self.handle = None
        self.pending = None
        self.closed = False

    def cancel(self):
        """Discard superseded work without changing the last actual start."""
        if self.handle is not None:
            self.handle.cancel()
        self.pending = self.handle = None

    def close(self):
        """Prevent queued work from surviving unload."""
        self.closed = True
        self.cancel()

    def request(self, operation, *, immediate=False):
        """Run leading and trailing updates, including after the source goes quiet."""
        if self.closed:
            return
        loop = asyncio.get_running_loop()
        self.pending = operation
        if immediate or self.last is None or loop.time() >= self.last + self.interval:
            self.flush()
        elif self.handle is None:
            self.handle = loop.call_at(self.last + self.interval, self.flush)

    def flush(self):
        """Consume the newest pending operation exactly once."""
        operation = self.pending
        self.cancel()
        if operation is not None and not self.closed:
            self.last = asyncio.get_running_loop().time()
            operation()
