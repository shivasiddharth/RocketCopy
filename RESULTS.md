# Benchmark results

Measured on 27 November 2026 on the development machine (Windows 11, Intel CPU,
32 GB RAM) with `bench/run_bench.py --runs 3` at full scale: 216 timed
copies, all verified (same file count and total bytes as the source). Raw data:
[`results/20261127-201111/`](results/20261127-201111/).

Drives:
- **D:**: Crucial P3 NVMe SSD (source for every test)
- **C:**: WD SN560 NVMe SSD
- **G:**: NVMe SSD in a USB enclosure (Realtek RTL9210)

Engines: **Explorer** = Windows' built-in Shell copy engine (what Explorer's copy
dialog uses), **robocopy** = robocopy defaults (1 thread), **RocketCopy 8/32** =
RocketCopy with 8 or 32 threads. Times are medians of 3 runs, in seconds.

## Summary

| Scenario | D: → D: | D: → C: | D: → G: (USB) |
|---|---|---|---|
| 20,000 tiny files (88 MB) | **12.4×** faster | **7.8×** | **6.0×** |
| 8,000-file source tree (124 MB) | **21.0×** | **16.0×** | **8.7×** |
| 1,000 files in a 25-level deep tree | **14.3×** | **9.5×** | **9.3×** |
| 250 photos (1.5 GB) | **4.9×** | **5.4×** | **2.5×** |
| 2 large files (2 GB) | inconclusive* | **1.6×** | **1.6×** |
| Re-copy onto an identical copy (8,000 files) | **129×** | **148×** | **170×** |

RocketCopy's best time compared with Explorer's engine, per scenario and route.

## Detailed times (seconds)

### D: → D: (same NVMe SSD)

| Scenario | Explorer | robocopy | RocketCopy 8 | RocketCopy 32 |
|---|---|---|---|---|
| 20,000 tiny files | 57.04 | 11.55 | **4.59** | 4.60 |
| 8,000-file source tree | 44.83 | 4.68 | **2.13** | 2.17 |
| 250 photos | 1.66 | 0.89 | **0.34** | 0.46 |
| 2 large files* | 1.21 | 1.03 | 9.51 | 10.63 |
| Deep tree | 4.05 | 0.49 | **0.28** | 0.33 |
| Re-copy, nothing changed | 37.58 | 0.42 | 0.32 | **0.29** |

### D: → C: (NVMe to NVMe)

| Scenario | Explorer | robocopy | RocketCopy 8 | RocketCopy 32 |
|---|---|---|---|---|
| 20,000 tiny files | 63.99 | 17.73 | 9.22 | **8.16** |
| 8,000-file source tree | 54.29 | 8.81 | 3.65 | **3.39** |
| 250 photos | 1.83 | 0.99 | **0.34** | 0.47 |
| 2 large files | 1.01 | 0.88 | **0.64** | 0.64 |
| Deep tree | 4.68 | 0.70 | **0.49** | 0.50 |
| Re-copy, nothing changed | 45.74 | 0.52 | 0.33 | **0.31** |

### D: → G: (NVMe to USB NVMe)

| Scenario | Explorer | robocopy | RocketCopy 8 | RocketCopy 32 |
|---|---|---|---|---|
| 20,000 tiny files | 68.82 | 26.96 | **11.48** | 11.55 |
| 8,000-file source tree | 60.09 | 15.47 | 7.26 | **6.90** |
| 250 photos | 3.97 | 2.94 | 1.61 | **1.56** |
| 2 large files | 3.49 | 3.48 | **2.17** | 2.21 |
| Deep tree | 5.01 | 1.20 | 0.54 | **0.54** |
| Re-copy, nothing changed | 51.29 | 0.47 | 0.31 | **0.30** |

## What the numbers say

- **Many small files is where the gain is.** Explorer's engine spends about
  3 ms per file; RocketCopy spends 0.2–0.6 ms. That is the difference between
  about a day and about 1.5 hours for the 10-million-file folder that started
  this project.
- **Re-copying is almost free.** RocketCopy skips identical files; Explorer
  rewrites every one. Re-running a copy to pick up changes took 0.3 s instead of
  38–51 s.
- **8 threads is usually enough.** 32 threads was only slightly faster on
  NVMe-to-NVMe copies and no faster to the USB drive. Use 8 for USB and hard
  drives; 16–32 for internal SSDs.
- **Large files gain little**, because the disk's speed is the limit. RocketCopy is
  about 1.6× faster across drives.

\* **Large files on D: → D: are inconclusive.** Roughly one run in four took about
10 s instead of about 1 s while the SSD flushed its write cache, and this hit
every engine: Explorer (run 1), RocketCopy 32 (runs 1 and 2), RocketCopy 8 (runs 2
and 3) and robocopy (run 3). With 3 runs, the median depends on which engine
happened to land on a flush. Every engine's fastest run was 0.8–1.0 s.

## Caveats

- The source data was freshly written, so reads mostly come from the Windows
  file cache for every engine.
- Times run until the copy call returns. Windows may still be writing cached data
  to disk afterwards, which is why 2 GB can appear to copy in 0.6 s.
- Explorer was measured without its progress window, so real Explorer copies are
  likely a little slower than shown.
