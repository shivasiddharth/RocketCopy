"""Deterministic test data sets for the copy benchmark."""
from __future__ import annotations

import os
import random
from dataclasses import dataclass
from typing import Callable

KB, MB, GB = 1024, 1024 ** 2, 1024 ** 3
_BLOCK = os.urandom(4 * MB)  # random data (incompressible), reused for speed


def _write(path: str, size: int, salt: int) -> None:
    with open(path, "wb") as f:
        f.write(salt.to_bytes(8, "little"))
        left = size - 8
        off = salt % (len(_BLOCK) // 2)
        while left > 0:
            n = min(left, len(_BLOCK) - off)
            f.write(_BLOCK[off:off + n])
            left -= n
            off = 0


@dataclass
class Scenario:
    name: str
    title: str
    build: Callable[[str, float], None]
    resync: bool = False  # destination already holds an identical copy


def _tiny(root: str, scale: float) -> None:
    rnd = random.Random(1)
    n = max(50, int(20_000 * scale))
    for i in range(n):
        d = os.path.join(root, f"group{i % 200:03d}")
        os.makedirs(d, exist_ok=True)
        _write(os.path.join(d, f"note{i:06d}.txt"), rnd.randint(1 * KB, 8 * KB), i)


def _project(root: str, scale: float) -> None:
    """Source-code-like tree: many small files, a few big ones, nested folders."""
    rnd = random.Random(2)
    n = max(50, int(8_000 * scale))
    for i in range(n):
        depth = rnd.randint(1, 5)
        d = os.path.join(root, *[f"pkg{rnd.randint(0, 6)}" for _ in range(depth)])
        os.makedirs(d, exist_ok=True)
        size = min(int(rnd.lognormvariate(8.7, 1.4)), 4 * MB)  # median ~6 KB
        _write(os.path.join(d, f"file{i:05d}.dat"), max(size, 16), i)


def _photos(root: str, scale: float) -> None:
    rnd = random.Random(3)
    n = max(4, int(250 * scale))
    for i in range(n):
        d = os.path.join(root, f"album{i // 50:02d}")
        os.makedirs(d, exist_ok=True)
        _write(os.path.join(d, f"IMG_{i:04d}.jpg"), rnd.randint(2 * MB, 10 * MB), i)


def _large(root: str, scale: float) -> None:
    os.makedirs(root, exist_ok=True)
    size = max(16 * MB, int(1 * GB * scale))
    for i in range(2):
        _write(os.path.join(root, f"disk-image-{i}.vhdx"), size, i)


def _deep(root: str, scale: float) -> None:
    """25 nested levels with files at every level (paths kept under 260 chars)."""
    rnd = random.Random(5)
    per_level = max(4, int(40 * scale))
    d = root
    for level in range(25):
        d = os.path.join(d, f"lvl{level:02d}")
        os.makedirs(d, exist_ok=True)
        for i in range(per_level):
            _write(os.path.join(d, f"f{i:03d}.cfg"), rnd.randint(1 * KB, 4 * KB), level * 1000 + i)


SCENARIOS = [
    Scenario("tiny", "20,000 tiny files (1–8 KB)", _tiny),
    Scenario("project", "8,000-file source tree (mixed sizes, nested)", _project),
    Scenario("photos", "250 photos (2–10 MB each)", _photos),
    Scenario("large", "2 large files (1 GB each)", _large),
    Scenario("deep", "Deep tree: 25 levels × 40 files", _deep),
    Scenario("resync", "Re-copy of the source tree onto an identical copy", _project, resync=True),
]
