# Copy benchmark results

- Date: 2026-11-27 20:55
- Machine: Windows-11-10.0.26200-SP0, Intel64 Family 6 Model 170 Stepping 4, GenuineIntel
- Runs per measurement: 3 (median shown); engine order rotated every run
- Data scale: 1.0
- Times are wall-clock from starting the copy until it returns. Source data was
  freshly generated, so reads mostly come from the Windows file cache for every engine.
- Every copy was checked afterwards: same file count and total bytes as the source.

Drives:

- D: → D: (same drive): D: NVMe CT500P3SSD8 (NVMe) → D: NVMe CT500P3SSD8 (NVMe)
- D: → C: (drive to drive): D: NVMe CT500P3SSD8 (NVMe) → C: NVMe WD PC SN560 SDDPNQE-1T00-1102 (NVMe)
- D: → G: (to a USB drive): D: NVMe CT500P3SSD8 (NVMe) → G: Realtek RTL9210CN NVME (USB)

Engines:

- **Explorer**: Windows Explorer copy (Shell engine)
- **robocopy (1 thread)**: robocopy, default (1 thread)
- **RocketCopy 8 threads**: RocketCopy, 8 threads
- **RocketCopy 32 threads**: RocketCopy, 32 threads

## At a glance: Explorer → RocketCopy

| Scenario | D: → D: (same drive) | D: → C: (drive to drive) | D: → G: (to a USB drive) |
|---|---|---|---|
| 20,000 tiny files (1–8 KB) | 57.0 s → **4.59 s** | 1 min 04 s → **8.15 s** | 1 min 09 s → **11.5 s** |
| 8,000-file source tree (mixed sizes, nested) | 44.8 s → **2.13 s** | 54.3 s → **3.39 s** | 1 min 00 s → **6.90 s** |
| 250 photos (2–10 MB each) | 1.66 s → **0.34 s** | 1.83 s → **0.34 s** | 3.97 s → **1.56 s** |
| 2 large files (1 GB each) | 1.21 s → **9.51 s** | 1.01 s → **0.64 s** | 3.49 s → **2.17 s** |
| Deep tree: 25 levels × 40 files | 4.05 s → **0.28 s** | 4.68 s → **0.49 s** | 5.01 s → **0.54 s** |
| Re-copy of the source tree onto an identical copy | 37.6 s → **0.29 s** | 45.7 s → **0.31 s** | 51.3 s → **0.30 s** |

## D: → D: (same drive)

D: NVMe CT500P3SSD8 (NVMe) → D: NVMe CT500P3SSD8 (NVMe)

| Scenario | Data | Explorer | robocopy (1 thread) | RocketCopy 8 threads | RocketCopy 32 threads | RocketCopy vs Explorer |
|---|---|---|---|---|---|---|
| 20,000 tiny files (1–8 KB) | 20,000 files, 88 MB | 57.0 s | 11.6 s | **4.59 s** | 4.60 s | **12.4× faster**, 52.5 s saved |
| 8,000-file source tree (mixed sizes, nested) | 8,000 files, 124 MB | 44.8 s | 4.68 s | **2.13 s** | 2.17 s | **21.0× faster**, 42.7 s saved |
| 250 photos (2–10 MB each) | 250 files, 1,489 MB | 1.66 s | 0.89 s | **0.34 s** | 0.47 s | **4.9× faster**, 1.32 s saved |
| 2 large files (1 GB each) | 2 files, 2,048 MB | 1.21 s | 1.03 s | **9.51 s** | 10.6 s | 7.9× slower (8.30 s more) |
| Deep tree: 25 levels × 40 files | 1,000 files, 2 MB | 4.05 s | 0.49 s | **0.28 s** | 0.33 s | **14.3× faster**, 3.77 s saved |
| Re-copy of the source tree onto an identical copy | 8,000 files, 124 MB | 37.6 s | 0.42 s | 0.33 s | **0.29 s** | **128.7× faster**, 37.3 s saved |

## D: → C: (drive to drive)

D: NVMe CT500P3SSD8 (NVMe) → C: NVMe WD PC SN560 SDDPNQE-1T00-1102 (NVMe)

| Scenario | Data | Explorer | robocopy (1 thread) | RocketCopy 8 threads | RocketCopy 32 threads | RocketCopy vs Explorer |
|---|---|---|---|---|---|---|
| 20,000 tiny files (1–8 KB) | 20,000 files, 88 MB | 1 min 04 s | 17.7 s | 9.22 s | **8.15 s** | **7.8× faster**, 55.8 s saved |
| 8,000-file source tree (mixed sizes, nested) | 8,000 files, 124 MB | 54.3 s | 8.81 s | 3.65 s | **3.39 s** | **16.0× faster**, 50.9 s saved |
| 250 photos (2–10 MB each) | 250 files, 1,489 MB | 1.83 s | 0.99 s | **0.34 s** | 0.47 s | **5.4× faster**, 1.49 s saved |
| 2 large files (1 GB each) | 2 files, 2,048 MB | 1.01 s | 0.89 s | **0.64 s** | 0.64 s | **1.6× faster**, 0.37 s saved |
| Deep tree: 25 levels × 40 files | 1,000 files, 2 MB | 4.68 s | 0.70 s | **0.49 s** | 0.50 s | **9.6× faster**, 4.19 s saved |
| Re-copy of the source tree onto an identical copy | 8,000 files, 124 MB | 45.7 s | 0.52 s | 0.33 s | **0.31 s** | **148.5× faster**, 45.4 s saved |

## D: → G: (to a USB drive)

D: NVMe CT500P3SSD8 (NVMe) → G: Realtek RTL9210CN NVME (USB)

| Scenario | Data | Explorer | robocopy (1 thread) | RocketCopy 8 threads | RocketCopy 32 threads | RocketCopy vs Explorer |
|---|---|---|---|---|---|---|
| 20,000 tiny files (1–8 KB) | 20,000 files, 88 MB | 1 min 09 s | 27.0 s | **11.5 s** | 11.6 s | **6.0× faster**, 57.3 s saved |
| 8,000-file source tree (mixed sizes, nested) | 8,000 files, 124 MB | 1 min 00 s | 15.5 s | 7.26 s | **6.90 s** | **8.7× faster**, 53.2 s saved |
| 250 photos (2–10 MB each) | 250 files, 1,489 MB | 3.97 s | 2.94 s | 1.61 s | **1.56 s** | **2.5× faster**, 2.41 s saved |
| 2 large files (1 GB each) | 2 files, 2,048 MB | 3.49 s | 3.48 s | **2.17 s** | 2.21 s | **1.6× faster**, 1.32 s saved |
| Deep tree: 25 levels × 40 files | 1,000 files, 2 MB | 5.01 s | 1.20 s | 0.54 s | **0.54 s** | **9.3× faster**, 4.47 s saved |
| Re-copy of the source tree onto an identical copy | 8,000 files, 124 MB | 51.3 s | 0.47 s | 0.31 s | **0.30 s** | **169.8× faster**, 51.0 s saved |
