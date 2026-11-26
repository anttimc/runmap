"""Lease bounded read-only SQLite handles within one validated artifact generation."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from queue import Empty, LifoQueue
import sqlite3
from threading import RLock

from runmap.routing.deadlines import check_deadline


class ArtifactReaders:
    def __init__(self, path: Path, source: sqlite3.Connection, capacity: int = 2) -> None:
        if capacity <= 0:
            raise ValueError("Routing reader capacity must be positive")
        self.lock = RLock()
        self.closed = False
        self.connections: LifoQueue[sqlite3.Connection] = LifoQueue(capacity)
        version = source.execute("PRAGMA user_version").fetchone()[0]
        metadata = dict(source.execute("SELECT key,value FROM metadata"))
        try:
            for _ in range(capacity):
                connection = sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, check_same_thread=False)
                self.connections.put_nowait(connection)
                if (connection.execute("PRAGMA user_version").fetchone()[0] != version
                        or dict(connection.execute("SELECT key,value FROM metadata")) != metadata):
                    raise ValueError("Routing artifact generation changed while opening readers")
                connection.execute("PRAGMA cache_size=-2048")
        except BaseException:
            self.close()
            raise

    @contextmanager
    def connection(self, deadline: float | None) -> Iterator[sqlite3.Connection]:
        while True:
            check_deadline(deadline)
            with self.lock:
                if self.closed:
                    raise RuntimeError("Routing artifact readers are closed")
            try:
                connection = self.connections.get(timeout=.05)
                break
            except Empty:
                continue
        try:
            check_deadline(deadline)
            yield connection
        finally:
            with self.lock:
                if self.closed:
                    connection.close()
                else:
                    self.connections.put_nowait(connection)

    def close(self) -> None:
        with self.lock:
            self.closed = True
            while True:
                try:
                    self.connections.get_nowait().close()
                except Empty:
                    break
