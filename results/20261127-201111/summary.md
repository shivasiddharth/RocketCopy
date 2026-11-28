# Copy benchmark results

- Date: 2026-11-27 20:55
- Machine: Windows-11-10.0.26200-SP0, Intel64 Family 6 Model 170 Stepping 4, GenuineIntel
- Runs per measurement: 3 (median shown); engine order rotated every run
- Data scale: 1.0
- Times are wall-clock from starting the copy until it returns. Source data was
  freshly generated, so reads mostly come from the Windows file cache for every engine.
- Every copy was checked afterwards: same file count and total bytes as the source.

Engines:

- **explorer**: Windows Explorer copy (Shell engine)
- **robocopy**: robocopy, default (1 thread)
- **rocketcopy-8**: RocketCopy, 8 threads
- **rocketcopy-32**: RocketCopy, 32 threads

## D: NVMe CT500P3SSD8 (NVMe) → D: NVMe CT500P3SSD8 (NVMe)

| Scenario | Data | explorer | robocopy | rocketcopy-8 | rocketcopy-32 | Fastest vs Explorer |
|---|---|---|---|---|---|---|
| 20,000 tiny files (1–8 KB) | 20,000 files, 88 MB | 57.04s | 11.55s | 4.59s | 4.60s | **12.4×** (rocketcopy-8) |
| 8,000-file source tree (mixed sizes, nested) | 8,000 files, 124 MB | 44.83s | 4.68s | 2.13s | 2.17s | **21.0×** (rocketcopy-8) |
| 250 photos (2–10 MB each) | 250 files, 1,489 MB | 1.66s | 0.89s | 0.34s | 0.46s | **4.9×** (rocketcopy-8) |
| 2 large files (1 GB each) | 2 files, 2,048 MB | 1.21s | 1.03s | 9.51s | 10.63s | **1.2×** (robocopy) |
| Deep tree: 25 levels × 40 files | 1,000 files, 2 MB | 4.05s | 0.49s | 0.28s | 0.33s | **14.3×** (rocketcopy-8) |
| Re-copy of the source tree onto an identical copy | 8,000 files, 124 MB | 37.58s | 0.42s | 0.32s | 0.29s | **128.6×** (rocketcopy-32) |

## D: NVMe CT500P3SSD8 (NVMe) → C: NVMe WD PC SN560 SDDPNQE-1T00-1102 (NVMe)

| Scenario | Data | explorer | robocopy | rocketcopy-8 | rocketcopy-32 | Fastest vs Explorer |
|---|---|---|---|---|---|---|
| 20,000 tiny files (1–8 KB) | 20,000 files, 88 MB | 63.99s | 17.73s | 9.22s | 8.16s | **7.8×** (rocketcopy-32) |
| 8,000-file source tree (mixed sizes, nested) | 8,000 files, 124 MB | 54.29s | 8.81s | 3.65s | 3.39s | **16.0×** (rocketcopy-32) |
| 250 photos (2–10 MB each) | 250 files, 1,489 MB | 1.83s | 0.99s | 0.34s | 0.47s | **5.4×** (rocketcopy-8) |
| 2 large files (1 GB each) | 2 files, 2,048 MB | 1.01s | 0.88s | 0.64s | 0.64s | **1.6×** (rocketcopy-8) |
| Deep tree: 25 levels × 40 files | 1,000 files, 2 MB | 4.68s | 0.70s | 0.49s | 0.50s | **9.5×** (rocketcopy-8) |
| Re-copy of the source tree onto an identical copy | 8,000 files, 124 MB | 45.74s | 0.52s | 0.33s | 0.31s | **148.4×** (rocketcopy-32) |

## D: NVMe CT500P3SSD8 (NVMe) → G: Realtek RTL9210CN NVME (USB)

| Scenario | Data | explorer | robocopy | rocketcopy-8 | rocketcopy-32 | Fastest vs Explorer |
|---|---|---|---|---|---|---|
| 20,000 tiny files (1–8 KB) | 20,000 files, 88 MB | 68.82s | 26.96s | 11.48s | 11.55s | **6.0×** (rocketcopy-8) |
| 8,000-file source tree (mixed sizes, nested) | 8,000 files, 124 MB | 60.09s | 15.47s | 7.26s | 6.90s | **8.7×** (rocketcopy-32) |
| 250 photos (2–10 MB each) | 250 files, 1,489 MB | 3.97s | 2.94s | 1.61s | 1.56s | **2.5×** (rocketcopy-32) |
| 2 large files (1 GB each) | 2 files, 2,048 MB | 3.49s | 3.48s | 2.17s | 2.21s | **1.6×** (rocketcopy-8) |
| Deep tree: 25 levels × 40 files | 1,000 files, 2 MB | 5.01s | 1.20s | 0.54s | 0.54s | **9.3×** (rocketcopy-32) |
| Re-copy of the source tree onto an identical copy | 8,000 files, 124 MB | 51.29s | 0.47s | 0.31s | 0.30s | **169.7×** (rocketcopy-32) |
