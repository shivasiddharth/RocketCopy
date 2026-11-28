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
    ap.add_argument("--src-root", help="Folder for generated source data")
    ap.add_argument("--dst", action="append", help="Destination root (repeat for several drives)")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--scale", type=float, default=1.0, help="Shrink data sets for a quick run, e.g. 0.05")
    ap.add_argument("--scenarios", default=",".join(s.name for s in SCENARIOS))
    ap.add_argument("--engines", default=",".join(ENGINES))
    ap.add_argument("--out", default=os.path.join(REPO, "results"))
    ap.add_argument("--keep-data", action="store_true")
    ap.add_argument("--resummarize", metavar="RESULTS_DIR",
                    help="only rebuild summary.md of an earlier run from its runs.csv")
    args = ap.parse_args()
    if args.resummarize:
        resummarize(args.resummarize)
        return
    if not args.src_root or not args.dst:
        ap.error("--src-root and --dst are required")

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


SHORT = {"explorer": "Explorer", "robocopy": "robocopy (1 thread)",
         "rocketcopy-8": "RocketCopy 8 threads", "rocketcopy-32": "RocketCopy 32 threads"}


def fmt_secs(s: float) -> str:
    """57.0 s, 4.59 s, 1 min 04 s: readable at any size."""
    if s != s:
        return "–"
    if s < 10:
        return f"{s:.2f} s"
    if s < 60:
        return f"{s:.1f} s"
    m, sec = divmod(round(s), 60)
    if m < 60:
        return f"{m} min {sec:02d} s"
    h, m = divmod(m, 60)
    return f"{h} h {m:02d} min"


def route_title(route: str) -> str:
    """'D: … → G: … (USB)' -> 'D: → G: (to a USB drive)', for headings."""
    src, _, dst = route.partition(" → ")
    a, b = src[:2], dst[:2]
    if a == b:
        kind = "same drive"
    elif "(USB)" in dst:
        kind = "to a USB drive"
    else:
        kind = "drive to drive"
    return f"{a} → {b} ({kind})"


def medians(rows, route, scenario, engines):
    """Median verified time per engine, and how many runs failed."""
    med, bad = {}, {}
    for e in engines:
        times = [r["seconds"] for r in rows
                 if r["route"] == route and r["scenario"] == scenario and r["engine"] == e
                 and r["verified"] and r["seconds"] == r["seconds"]]
        bad[e] = sum(1 for r in rows if r["route"] == route and r["scenario"] == scenario
                     and r["engine"] == e and not r["verified"])
        if times:
            med[e] = statistics.median(times)
    return med, bad


def best_rocketcopy(med: dict):
    """(seconds, engine) of RocketCopy's fastest setting, or None."""
    rc = [(t, e) for e, t in med.items() if e.startswith("rocketcopy")]
    return min(rc) if rc else None


def compare(med: dict) -> str:
    """'12.4× faster, 52.5 s saved' (RocketCopy's best against Explorer)."""
    best = best_rocketcopy(med)
    if not best or BASELINE not in med:
        return "–"
    t, base = best[0], med[BASELINE]
    if t <= base:
        return f"**{base / t:.1f}× faster**, {fmt_secs(base - t)} saved"
    return f"{t / base:.1f}× slower ({fmt_secs(t - base)} more)"


def summary_markdown(rows, scenarios, engines, runs, scale, totals, when, machine) -> str:
    routes = list(dict.fromkeys(r["route"] for r in rows))
    lines = [
        "# Copy benchmark results",
        "",
        f"- Date: {when}",
        f"- Machine: {machine}",
        f"- Runs per measurement: {runs} (median shown); engine order rotated every run",
        f"- Data scale: {scale}",
        "- Times are wall-clock from starting the copy until it returns. Source data was",
        "  freshly generated, so reads mostly come from the Windows file cache for every engine.",
        "- Every copy was checked afterwards: same file count and total bytes as the source.",
        "",
        "Drives:",
        "",
    ]
    for route in routes:
        lines.append(f"- {route_title(route)}: {route}")
    lines += ["", "Engines:", ""]
    lines += [f"- **{SHORT.get(e, e)}**: {ENGINES[e]}" for e in engines]

    # At a glance: Explorer's time and RocketCopy's best time, per route.
    lines += ["", "## At a glance: Explorer → RocketCopy", "",
              "| Scenario | " + " | ".join(route_title(r) for r in routes) + " |",
              "|---|" + "---|" * len(routes)]
    for sc in scenarios:
        cells = []
        for route in routes:
            med, _ = medians(rows, route, sc.name, engines)
            best = best_rocketcopy(med)
            if best and BASELINE in med:
                cells.append(f"{fmt_secs(med[BASELINE])} → **{fmt_secs(best[0])}**")
            else:
                cells.append("–")
        lines.append(f"| {sc.title} | " + " | ".join(cells) + " |")

    for route in routes:
        lines += ["", f"## {route_title(route)}", "", f"{route}", ""]
        lines += ["| Scenario | Data | " + " | ".join(SHORT.get(e, e) for e in engines)
                  + " | RocketCopy vs Explorer |", "|" + "---|" * (len(engines) + 3)]
        for sc in scenarios:
            files, nbytes = totals["project" if sc.resync else sc.name]
            med, bad = medians(rows, route, sc.name, engines)
            best = best_rocketcopy(med)
            cells = []
            for e in engines:
                if e not in med:
                    cells.append("failed")
                    continue
                c = fmt_secs(med[e])
                if best and e == best[1]:
                    c = f"**{c}**"
                cells.append(c + (f" ({bad[e]} failed)" if bad[e] else ""))
            data = f"{files:,} files, {nbytes / 1024**2:,.0f} MB"
            lines.append(f"| {sc.title} | {data} | " + " | ".join(cells) + f" | {compare(med)} |")
    return "\n".join(lines) + "\n"


def write_summary(out_dir, rows, scenarios, engines, args, disks, totals) -> None:
    text = summary_markdown(rows, scenarios, engines, args.runs, args.scale, totals,
                            f"{dt.datetime.now():%Y-%m-%d %H:%M}",
                            f"{platform.platform()}, {platform.processor()}")
    with open(os.path.join(out_dir, "summary.md"), "w", encoding="utf-8") as f:
        f.write(text)
    with open(os.path.join(out_dir, "runs.json"), "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=1, default=str)


def resummarize(out_dir: str) -> None:
    """Rebuild summary.md from an earlier run's runs.csv (keeps its date line)."""
    rows, totals = [], {}
    with open(os.path.join(out_dir, "runs.csv"), encoding="utf-8") as f:
        for r in csv.DictReader(f):
            r["seconds"] = float(r["seconds"])
            r["verified"] = r["verified"] == "True"
            r["run"] = int(r["run"])
            rows.append(r)
            totals.setdefault(r["scenario"], (int(r["files"]), int(r["bytes"])))
    names = list(dict.fromkeys(r["scenario"] for r in rows))
    scenarios = [s for s in SCENARIOS if s.name in names]
    for sc in scenarios:
        if sc.resync:
            totals.setdefault("project", totals[sc.name])
    engines = [e for e in ENGINES if any(r["engine"] == e for r in rows)]
    with open(os.path.join(out_dir, "summary.md"), encoding="utf-8") as f:
        old = f.read()

    def field(name, default):
        for line in old.splitlines():
            if line.startswith(f"- {name}: "):
                return line[len(name) + 4:]
        return default

    runs = max(r["run"] for r in rows)
    text = summary_markdown(rows, scenarios, engines, runs, field("Data scale", "1.0"), totals,
                            field("Date", "?"), field("Machine", "?"))
    with open(os.path.join(out_dir, "summary.md"), "w", encoding="utf-8") as f:
        f.write(text)


if __name__ == "__main__":
    main()
