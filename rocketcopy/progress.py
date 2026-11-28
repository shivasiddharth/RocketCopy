"""Progress maths and formatting shared by the GUI and the tests."""
from __future__ import annotations

import collections
from typing import Optional

INF = float("inf")


def fmt_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:,.0f} {unit}" if unit == "B" else f"{n:,.2f} {unit}"
        n /= 1024
    return f"{n:.2f} TB"


def fmt_duration(seconds: Optional[float]) -> str:
    if seconds is None or seconds != seconds or seconds == INF:
        return "--:--"
    seconds = int(round(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def plural(n: int, word: str) -> str:
    return f"{n:,} {word}" + ("" if n == 1 else "s")


def split_patterns(text: str) -> list[str]:
    return [p.strip() for p in text.replace(",", ";").split(";") if p.strip()]


class RateMeter:
    """Rates over the last few seconds, falling back to the average since the
    start when the recent window shows no progress (e.g. one huge file)."""

    def __init__(self, window: float = 8.0):
        self.window = window
        self.samples: collections.deque = collections.deque()
        self.first: Optional[tuple] = None

    def reset(self) -> None:
        self.samples.clear()
        self.first = None

    def add(self, t: float, *values: float) -> None:
        sample = (t, *values)
        if self.first is None:
            self.first = sample
        self.samples.append(sample)
        while len(self.samples) > 2 and t - self.samples[0][0] > self.window:
            self.samples.popleft()

    @staticmethod
    def _rate(a: tuple, b: tuple) -> list[float]:
        dt = b[0] - a[0]
        return [(y - x) / dt if dt > 0 else 0.0 for x, y in zip(a[1:], b[1:])]

    def recent(self) -> list[float]:
        if len(self.samples) < 2:
            return [0.0] * (len(self.samples[0]) - 1 if self.samples else 0)
        return self._rate(self.samples[0], self.samples[-1])

    def overall(self) -> list[float]:
        if self.first is None or not self.samples:
            return []
        return self._rate(self.first, self.samples[-1])

    def rates(self) -> list[float]:
        """Recent rate for each value, or the overall rate where recent is 0."""
        rec, avg = self.recent(), self.overall()
        return [r if r > 0 else (avg[i] if i < len(avg) else 0.0) for i, r in enumerate(rec)]


def progress_fraction(done_files: int, done_bytes: int, total_files: int, total_bytes: int) -> float:
    """Halfway between the file count and byte count fractions: many small
    files are limited by count, few large files by bytes."""
    if total_files <= 0:
        return 1.0
    f = min(1.0, done_files / total_files)
    b = min(1.0, done_bytes / total_bytes) if total_bytes > 0 else f
    return (f + b) / 2


def eta_seconds(done_files: int, done_bytes: int, total_files: int, total_bytes: int,
                files_per_s: float, bytes_per_s: float) -> Optional[float]:
    """Time left: whichever of 'files left at the file rate' and 'bytes left
    at the byte rate' is longer. None while there is nothing to go on."""
    parts = []
    rem_f = max(0, total_files - done_files)
    rem_b = max(0, total_bytes - done_bytes)
    if rem_f:
        if files_per_s <= 0:
            return None
        parts.append(rem_f / files_per_s)
    if rem_b:
        if bytes_per_s <= 0:
            return None
        parts.append(rem_b / bytes_per_s)
    return max(parts) if parts else 0.0
