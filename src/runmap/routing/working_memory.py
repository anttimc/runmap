"""Admit accounted active graph working sets independently of cache retention."""

from threading import Condition
from time import monotonic

from runmap.routing.deadlines import check_deadline


class WorkingSetLimitError(ValueError):
    pass


class WorkingMemory:
    def __init__(self, capacity: int) -> None:
        if capacity <= 0:
            raise ValueError("Routing working memory bytes must be positive")
        self.capacity = capacity
        self.resident_bytes = 0
        self.peak_bytes = 0
        self.condition = Condition()

    def acquire(self, size: int, deadline: float) -> "WorkingLease":
        if size <= 0 or size > self.capacity:
            raise WorkingSetLimitError("Routing area exceeds the configured working memory budget")
        with self.condition:
            while self.resident_bytes + size > self.capacity:
                check_deadline(deadline)
                self.condition.wait(min(.05, max(0, deadline-monotonic())))
            check_deadline(deadline)
            self.resident_bytes += size
            self.peak_bytes = max(self.peak_bytes, self.resident_bytes)
        return WorkingLease(self, size)


class WorkingLease:
    def __init__(self, budget: WorkingMemory, size: int) -> None:
        self.budget = budget
        self.size = size

    def __del__(self) -> None:
        self.release()

    def release(self) -> None:
        with self.budget.condition:
            self.budget.resident_bytes -= self.size
            self.size = 0
            self.budget.condition.notify_all()
