"""Paired catalog benchmarks against a pinned pre-optimization Go implementation."""

import argparse
import ast
import json
import math
import os
import platform
import shutil
import sqlite3
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

CASES = ("cold", "reconcile", "edit_1", "edit_100", "add_1", "delete_1")


# Read the actual schema at each revision without importing application dependencies.
def schema(checkout):
    tree = ast.parse((checkout / "src/dev_mcp/index_store.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "SCHEMA" for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise ValueError("SCHEMA not found")


# Generate repeatable UTF-8 sources with exactly three lexical chunks per file.
def source(number, marker):
    return f"def function_{number}():\n    return '{marker}'\n" + "# stable source padding\n" * 118


# Prepare an identical Git worktree outside timed operations.
def fixture(root, count, git):
    root.mkdir()
    subprocess.run([git, "init", "-q", str(root)], check=True)
    for i in range(count):
        folder = root / f"package_{i // 100:03d}"
        folder.mkdir(exist_ok=True)
        (folder / f"module_{i:05d}.py").write_text(source(i, "original"), encoding="utf-8")


# Build a Git invocation counter without adding tracing to the catalog itself.
def git_environment(folder, git):
    shim = folder / "bin"
    shim.mkdir()
    log = folder / "git.log"
    script = shim / "git"
    script.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$*" >> "$BENCH_GIT_LOG"\nexec "$BENCH_REAL_GIT" "$@"\n'
    )
    script.chmod(0o755)
    return (
        {
            **os.environ,
            "PATH": str(shim) + os.pathsep + os.environ["PATH"],
            "BENCH_GIT_LOG": str(log),
            "BENCH_REAL_GIT": git,
        },
        log,
    )


class Catalog:
    # Time actual Go processes with GNU time resource accounting outside Python.
    def __init__(self, binary, db, root, env, resources, persistent):
        self.command = [
            "/usr/bin/time",
            "-a",
            "-o",
            str(resources),
            "-f",
            "%U %S %M",
            str(binary),
            "--db",
            str(db),
        ]
        self.item = {"ID": "benchmark", "Root": str(root), "Exclude": ["generated/*"]}
        self.env = env
        self.persistent = persistent
        self.process = None

    # Include process startup in cold and one-shot samples, but not resident warm requests.
    def request(self, paths=None):
        item = dict(self.item)
        if self.persistent and paths is not None:
            item["Paths"] = paths
        payload = json.dumps([item]) + "\n"
        started = time.perf_counter_ns()
        if self.persistent:
            if self.process is None:
                self.process = subprocess.Popen(
                    self.command + ["--stream"],
                    env=self.env,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                    bufsize=1,
                )
            self.process.stdin.write(payload)
            self.process.stdin.flush()
            response = json.loads(self.process.stdout.readline())
            assert response["OK"], response
            row = response["Results"][0]
        else:
            result = subprocess.run(
                self.command,
                env=self.env,
                input=payload,
                capture_output=True,
                text=True,
                check=True,
                timeout=180,
            )
            row = json.loads(result.stdout)
        elapsed = (time.perf_counter_ns() - started) / 1e6
        return elapsed, row

    # Flush resource accounting and close the persistent catalog normally.
    def close(self):
        if self.process is not None:
            self.process.stdin.close()
            self.process.stdout.close()
            assert self.process.wait(timeout=30) == 0


# Validate actual file counts, chunk counts and FTS visibility outside the timer.
def verify(db, count, marker=None, matches=None):
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT complete FROM indexed_projects").fetchone()[0]
        assert con.execute("SELECT count(*) FROM files").fetchone()[0] == count
        assert con.execute("SELECT count(*) FROM chunks").fetchone()[0] == count * 3
        assert con.execute("SELECT count(*) FROM analysis_jobs").fetchone()[0] == count
        if marker is not None:
            actual = con.execute(
                "SELECT count(*) FROM code_fts WHERE code_fts MATCH ?", (marker,)
            ).fetchone()[0]
            assert actual == matches, (marker, actual, matches)


# Count full Git inventories and targeted ignore checks separately.
def git_counts(log):
    if not log.exists():
        return {"inventory": 0, "ignore": 0}
    lines = log.read_text().splitlines()
    return {
        "inventory": sum(" ls-files " in line for line in lines),
        "ignore": sum(" check-ignore " in line for line in lines),
    }


# Record one timed operation and its independent work counters.
def sample(catalog, log, samples, case, paths=None):
    before = git_counts(log)
    elapsed, row = catalog.request(paths)
    after = git_counts(log)
    samples[case].append(
        {
            "ms": elapsed,
            "inventory_calls": after["inventory"] - before["inventory"],
            "ignore_calls": after["ignore"] - before["ignore"],
            "result": row,
        }
    )
    return row


# Run the same workload and correctness checks for each implementation.
def trial(binary, checkout, folder, count, git, persistent):
    folder.mkdir()
    root = folder / "repo"
    fixture(root, count, git)
    db = folder / "index.sqlite3"
    with sqlite3.connect(db) as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(schema(checkout))
    env, log = git_environment(folder, git)
    resources = folder / "resources.txt"
    catalog = Catalog(binary, db, root, env, resources, persistent)
    samples = {case: [] for case in CASES}
    try:
        row = sample(catalog, log, samples, "cold")
        assert row["Added"] == count
        verify(db, count, "original", count)
        for _ in range(5):
            row = sample(catalog, log, samples, "reconcile")
            assert row["Unchanged"] == count
        for i in range(10):
            number = i
            name = f"package_000/module_{number:05d}.py"
            marker = f"singleedit{i}x"
            (root / name).write_text(source(number, marker), encoding="utf-8")
            row = sample(catalog, log, samples, "edit_1", [name])
            assert row["Updated"] == 1
            verify(db, count, marker, 1)
        for i in range(5):
            names = []
            marker = f"batchrevision{i}x"
            for number in range(100, 200):
                name = f"package_001/module_{number:05d}.py"
                (root / name).write_text(source(number, marker), encoding="utf-8")
                # Explicitly advance mtime on filesystems with coarse timestamps.
                info = (root / name).stat()
                os.utime(root / name, ns=(info.st_atime_ns, info.st_mtime_ns + i * 10**9))
                names.append(name)
            row = sample(catalog, log, samples, "edit_100", names)
            assert row["Updated"] == 100, row
            verify(db, count, marker, 100)
        for i in range(5):
            name = f"added_{i}.py"
            marker = f"addedmarker{i}x"
            (root / name).write_text(source(i, marker), encoding="utf-8")
            row = sample(catalog, log, samples, "add_1", [name])
            assert row["Added"] == 1
            verify(db, count + 1, marker, 1)
            (root / name).unlink()
            row = sample(catalog, log, samples, "delete_1", [name])
            assert row["Deleted"] == 1
            verify(db, count, marker, 0)
    finally:
        catalog.close()
    usage = [list(map(float, line.split())) for line in resources.read_text().splitlines()]
    return {
        "samples": samples,
        "cpu_seconds": sum(row[0] + row[1] for row in usage),
        "peak_rss_kib": max(row[2] for row in usage),
        "database_bytes": db.stat().st_size,
    }


# Use a nearest-rank percentile and retain every observation in the output artifact.
def summarize(trials, case):
    rows = [row for trial in trials for row in trial["samples"][case]]
    values = sorted(row["ms"] for row in rows)
    return {
        "n": len(values),
        "median_ms": statistics.median(values),
        "p95_ms": values[math.ceil(0.95 * len(values)) - 1],
        "inventory_calls": sum(row["inventory_calls"] for row in rows),
        "ignore_calls": sum(row["ignore_calls"] for row in rows),
    }


# Produce a machine-readable result and a compact CI summary from measured observations.
def main():
    parser = argparse.ArgumentParser()
    for name in ("baseline", "candidate", "baseline-source", "candidate-source", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--files", type=int, default=2000)
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    assert args.files >= 200 and args.files <= 10000
    assert args.rounds >= 1
    git = shutil.which("git")
    variants = {
        "baseline": (args.baseline.resolve(), args.baseline_source.resolve(), False),
        "optimized": (args.candidate.resolve(), args.candidate_source.resolve(), True),
    }
    trials = {name: [] for name in variants}
    with tempfile.TemporaryDirectory(prefix="dev-mcp-perf-") as directory:
        for round_number in range(args.rounds):
            # Alternate order to reduce systematic runner warmup and drift effects.
            order = list(variants) if round_number % 2 == 0 else list(reversed(variants))
            for name in order:
                binary, checkout, persistent = variants[name]
                folder = Path(directory) / f"{round_number}-{name}"
                trials[name].append(
                    trial(binary, checkout, folder, args.files, git, persistent)
                )
                print(f"Completed {name} round {round_number + 1}", flush=True)
                shutil.rmtree(folder)
    summaries = {
        name: {case: summarize(data, case) for case in CASES} for name, data in trials.items()
    }
    environment = {
        "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
        "cpu_model": next(
            (
                line.split(":", 1)[1].strip()
                for line in Path("/proc/cpuinfo").read_text().splitlines()
                if line.startswith("model name")
            ),
            "unknown",
        ),
        "go": subprocess.check_output(["go", "version"], text=True).strip(),
        "baseline_sha": subprocess.check_output(
            [git, "-C", str(args.baseline_source), "rev-parse", "HEAD"], text=True
        ).strip(),
        "candidate_sha": subprocess.check_output(
            [git, "-C", str(args.candidate_source), "rev-parse", "HEAD"], text=True
        ).strip(),
        "files": args.files,
        "rounds": args.rounds,
    }
    output = {"environment": environment, "summary": summaries, "trials": trials}
    args.output.write_text(json.dumps(output, indent=2) + "\n")
    lines = [
        "## Go catalog benchmark",
        "",
        f"{args.files} files, {args.rounds} paired rounds; {environment['cpu_model']}.",
        "",
        "| Operation | n/version | Before median ms | After median ms | Speedup | Before p95 ms | After p95 ms | Full Git scans before/after |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for case in CASES:
        before, after = (summaries[name][case] for name in variants)
        speed = before["median_ms"] / after["median_ms"]
        lines.append(
            f"| {case} | {before['n']} | {before['median_ms']:.3f} | "
            f"{after['median_ms']:.3f} | {speed:.2f}x | {before['p95_ms']:.3f} | "
            f"{after['p95_ms']:.3f} | {before['inventory_calls']}/{after['inventory_calls']} |"
        )
    lines += [
        "",
        "| Complete workload, median of rounds | Before | After |",
        "|---|---:|---:|",
    ]
    for key, label in (
        ("cpu_seconds", "Catalog process CPU seconds (GNU time)"),
        ("peak_rss_kib", "Peak catalog RSS (KiB)"),
        ("database_bytes", "Final database bytes"),
    ):
        before, after = (statistics.median(row[key] for row in trials[name]) for name in variants)
        lines.append(f"| {label} | {before:.2f} | {after:.2f} |")
    print("\n".join(lines))
    print("BENCH_ENV=" + json.dumps(environment))
    summary = os.getenv("GITHUB_STEP_SUMMARY")
    if summary:
        with Path(summary).open("a") as stream:
            stream.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
