"""Benchmark RocketCopy's engine against Windows' built-in (Explorer/Shell) copy.

Example:
    python -m bench.run_bench --src-root D:\\RocketCopyBench\\src ^
        --dst D:\\RocketCopyBench\\dst --dst G:\\RocketCopyBench\\dst --runs 3
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import platform
import shutil
import stat
import statistics
import subprocess
import sys
import time

from rocketcopy.engine import CopyOptions, RobocopyRun
from rocketcopy.scan import scan_tree
from bench.datasets import SCENARIOS
from bench.shellcopy import shell_copy_contents

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ENGINES = {
    "explorer": "Windows Explorer copy (Shell engine)",
    "robocopy": "robocopy, default (1 thread)",
    "rocketcopy-8": "RocketCopy, 8 threads",
    "rocketcopy-32": "RocketCopy, 32 threads",
}
BASELINE = "explorer"


def log(msg: str) -> None:
    print(f"[{dt.datetime.now():%H:%M:%S}] {msg}", flush=True)


def _rm_readonly(func, path, _exc):
    os.chmod(path, stat.S_IWRITE)
    func(path)


def remove_tree(path: str) -> None:
    if os.path.exists(path):
        shutil.rmtree(path, onexc=_rm_readonly) if sys.version_info >= (3, 12) else \
            shutil.rmtree(path, onerror=_rm_readonly)


def copy_with(engine: str, src: str, dst: str) -> float:
    """Run one timed copy and return wall-clock seconds."""
    t0 = time.perf_counter()
    if engine == "explorer":
        shell_copy_contents(src, dst)
    else:
        threads = 1 if engine == "robocopy" else int(engine.split("-")[1])
        run = RobocopyRun(CopyOptions(src, dst, threads=threads, retries=0, wait=0))
        run.start()
        code = run.wait()
        if code >= 8:
            raise RuntimeError(f"robocopy exit code {code}")
    return time.perf_counter() - t0


def mirror_untimed(src: str, dst: str) -> None:
    subprocess.run(["robocopy", src, dst, "/MIR", "/MT:32", "/R:0", "/W:0", "/NJH", "/NJS", "/NFL", "/NDL"],
                   stdout=subprocess.DEVNULL, check=False)


def disk_info() -> dict:
    """Map drive letters to disk model and bus type (best effort)."""
    ps = ("Get-Partition | Where-Object DriveLetter | ForEach-Object { $d = Get-Disk -Number $_.DiskNumber; "
          "[pscustomobject]@{L=[string]$_.DriveLetter; M=$d.FriendlyName; B=[string]$d.BusType} } | ConvertTo-Json")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=60).stdout
        rows = json.loads(out)
        rows = rows if isinstance(rows, list) else [rows]
        return {r["L"].upper(): f'{r["M"]} ({r["B"]})' for r in rows}
    except Exception:
        return {}


def drive_label(path: str, disks: dict) -> str:
    letter = os.path.splitdrive(os.path.abspath(path))[0].rstrip(":").upper()
    return f"{letter}: {disks.get(letter, '')}".strip()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src-root", required=True, help="Folder for generated source data")
    ap.add_argument("--dst", action="append", required=True, help="Destination root (repeat for several drives)")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--scale", type=float, default=1.0, help="Shrink data sets for a quick run, e.g. 0.05")
    ap.add_argument("--scenarios", default=",".join(s.name for s in SCENARIOS))
    ap.add_argument("--engines", default=",".join(ENGINES))
    ap.add_argument("--out", default=os.path.join(REPO, "results"))
    ap.add_argument("--keep-data", action="store_true")
    args = ap.parse_args()

    scenarios = [s for s in SCENARIOS if s.name in args.scenarios.split(",")]
    engines = [e for e in args.engines.split(",") if e in ENGINES]
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = os.path.join(args.out, stamp + ("" if args.scale == 1 else f"-scale{args.scale}"))
    os.makedirs(out_dir, exist_ok=True)
    disks = disk_info()

    # 1. Generate source data.
    sources: dict[str, str] = {}
    totals: dict[str, tuple[int, int]] = {}
    for sc in scenarios:
        data_name = "project" if sc.resync else sc.name
        src = os.path.join(args.src_root, data_name)
        if data_name not in totals:
            remove_tree(src)
            log(f"Generating {data_name} data in {src}")
            sc_build = next(s for s in SCENARIOS if s.name == data_name).build
            sc_build(src, args.scale)
            r = scan_tree(src)
            totals[data_name] = (r.files, r.bytes)
            log(f"  {r.files:,} files, {r.bytes / 1024**2:,.1f} MB")
        sources[sc.name] = src

    total_runs = len(scenarios) * len(args.dst) * len(engines) * args.runs
    rows = []
    n = 0
    csv_path = os.path.join(out_dir, "runs.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as fcsv:
        w = csv.writer(fcsv)
        w.writerow(["scenario", "route", "engine", "run", "seconds", "files", "bytes", "verified"])
        for sc in scenarios:
            src = sources[sc.name]
            files, nbytes = totals["project" if sc.resync else sc.name]
            for dst_root in args.dst:
                route = f"{drive_label(src, disks)} → {drive_label(dst_root, disks)}"
                dst = os.path.join(dst_root, sc.name)
                for rep in range(args.runs):
                    k = rep % len(engines)  # rotate order so no engine always goes first
                    for engine in engines[k:] + engines[:k]:
                        n += 1
                        if sc.resync:
                            mirror_untimed(src, dst)
                        else:
                            remove_tree(dst)
                        try:
                            secs = copy_with(engine, src, dst)
                            got = scan_tree(dst)
                            ok = (got.files, got.bytes) == (files, nbytes)
                        except Exception as e:  # record and continue
                            log(f"  ERROR {engine}: {e}")
                            secs, ok = float("nan"), False
                        rows.append(dict(scenario=sc.name, route=route, dst_root=dst_root, engine=engine,
                                         run=rep + 1, seconds=secs, files=files, bytes=nbytes, verified=ok))
                        w.writerow([sc.name, route, engine, rep + 1, f"{secs:.3f}", files, nbytes, ok])
                        fcsv.flush()
                        log(f"[{n}/{total_runs}] {sc.name:8s} {dst_root[:2]} {engine:12s} run {rep + 1}: "
                            f"{secs:7.2f}s {'ok' if ok else 'MISMATCH'}")
                remove_tree(dst)

    write_summary(out_dir, rows, scenarios, engines, args, disks, totals)
    if not args.keep_data:
        remove_tree(args.src_root)
        for d in args.dst:
            try:
                os.rmdir(d)
            except OSError:
                pass
    log(f"Done. Results in {out_dir}")


def fmt_rate(nbytes: int, files: int, secs: float) -> str:
    if not secs or secs != secs:
        return "–"
    mbs = nbytes / 1024**2 / secs
    return f"{mbs:,.0f} MB/s · {files / secs:,.0f} files/s"


def write_summary(out_dir, rows, scenarios, engines, args, disks, totals) -> None:
    lines = [
        "# Copy benchmark results",
        "",
        f"- Date: {dt.datetime.now():%Y-%m-%d %H:%M}",
        f"- Machine: {platform.platform()}, {platform.processor()}",
        f"- Runs per measurement: {args.runs} (median shown); engine order rotated every run",
        f"- Data scale: {args.scale}",
        "- Times are wall-clock from starting the copy until it returns. Source data was",
        "  freshly generated, so reads mostly come from the Windows file cache for every engine.",
        "- Every copy was checked afterwards: same file count and total bytes as the source.",
        "",
        "Engines:",
        "",
    ]
    lines += [f"- **{e}**: {ENGINES[e]}" for e in engines]
    routes = list(dict.fromkeys(r["route"] for r in rows))
    for route in routes:
        lines += ["", f"## {route}", ""]
        head = "| Scenario | Data | " + " | ".join(engines) + " | Fastest vs Explorer |"
        lines += [head, "|" + "---|" * (len(engines) + 3)]
        for sc in scenarios:
            files, nbytes = totals["project" if sc.resync else sc.name]
            med = {}
            cells = []
            for e in engines:
                times = [r["seconds"] for r in rows
                         if r["route"] == route and r["scenario"] == sc.name and r["engine"] == e
                         and r["verified"] and r["seconds"] == r["seconds"]]
                bad = sum(1 for r in rows if r["route"] == route and r["scenario"] == sc.name
                          and r["engine"] == e and not r["verified"])
                if times:
                    med[e] = statistics.median(times)
                    cells.append(f"{med[e]:.2f}s" + (f" ({bad} failed)" if bad else ""))
                else:
                    cells.append("failed")
            speed = "–"
            if BASELINE in med:
                best = min((m, e) for e, m in med.items() if e != BASELINE) if len(med) > 1 else None
                if best:
                    speed = f"**{med[BASELINE] / best[0]:.1f}×** ({best[1]})"
            data = f"{files:,} files, {nbytes / 1024**2:,.0f} MB"
            lines.append(f"| {sc.title} | {data} | " + " | ".join(cells) + f" | {speed} |")
    with open(os.path.join(out_dir, "summary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    with open(os.path.join(out_dir, "runs.json"), "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=1, default=str)


if __name__ == "__main__":
    main()
