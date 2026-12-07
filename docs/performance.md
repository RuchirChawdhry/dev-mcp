# Performance baselines

Measured on the v0.1 main commit 3b0c9c8 in [GitHub Actions run 46615744842](https://github.com/RuchirChawdhry/dev-mcp/actions/runs/46615744842), 2026-12-01. Values are arithmetic mean wall-clock time reported by pytest-benchmark; discovery fixture contains 30 synthetic projects, context fixture contains one registered project.

| Runner | Python | Discover 30 projects (ms) | Project context (ms) |
| --- | --- | ---: | ---: |
| Ubuntu 24.04 | 3.12 | 11.252 | 0.475 |
| Windows Server 2022 | 3.14 | 36.885 | 1.990 |
| macOS | 3.14 | 30.039 | 2.245 |

Different runner hardware and load make cross-platform comparisons descriptive, not causal. These measurements do not include MCP transport, agent reasoning or actual completed development tasks. Each run uploads benchmark JSON for inspection. To reproduce locally:

```sh
uv run pytest tests/test_benchmarks.py --benchmark-json=benchmarks.json
```

No performance threshold is enforced yet. Compare on the same runner class and fixture.


## v1.0 filesystem optimization: paired Go catalog comparison

Measured on December 7, 2026 in [GitHub Actions run 47760069721](https://github.com/RuchirChawdhry/dev-mcp/actions/runs/47760069721). Both catalog implementations were built using Go 1.26.11 on the same Ubuntu 24.04 runner (AMD EPYC 9V45, four visible logical CPUs). Baseline: `98e8d653f7e96ab00bcff3d5dd6801d46bb26593` (original Go indexer). Candidate: `315225a299e367c2ff484e49061b4b92690d0e41` (optimized Go code from merged v1.0 commit `f3ff5db01eee97cdb087ce014430d99ab9509914` plus the benchmark harness).

Three paired rounds, alternating execution order, each with an isolated Git worktree containing 2,000 synthetic Python files, 120 lines and three lexical chunks per file. Cold indexing includes process startup and an empty catalog but does not flush the operating system's filesystem cache. All other samples follow an initial index build. Baseline uses one-shot full inventory; candidate uses one resident Go process and targeted path requests except when explicitly reconciling the full repository. File changes and correctness checks take place outside the timer. No AST worker, watcher debounce, MCP transport, Python supervisor or agent inference time is included.

| Operation | Samples/version | Before median (ms) | After median (ms) | Speedup | Before p95 (ms) | After p95 (ms) | Full Git inventories before/after |
|---|---:|---:|---:|---:|---:|---:|---:|
| Cold indexing | 3 | 755.482 | 721.053 | 1.05x | 758.881 | 726.407 | 3/3 |
| Full reconciliation | 15 | 39.773 | 31.392 | 1.27x | 80.972 | 41.773 | 15/15 |
| One-file edit | 30 | 40.564 | 2.058 | 19.71x | 57.642 | 10.897 | 30/0 |
| 100-file edit | 15 | 79.908 | 30.146 | 2.65x | 92.330 | 42.829 | 15/0 |
| File addition | 15 | 39.339 | 4.122 | 9.54x | 42.190 | 5.055 | 15/0 |
| File deletion | 15 | 38.701 | 1.891 | 20.47x | 53.286 | 13.750 | 15/0 |

| Complete workload, median of rounds | Before | After | Change |
|---|---:|---:|---:|
| Catalog CPU time (GNU time) | 1.86 s | 1.12 s | -39.8% |
| Peak catalog RSS | 37,236 KiB | 27,744 KiB | -25.5% |
| Final main database file | 8,146,944 bytes | 8,396,800 bytes | +3.1% |
| Full Git inventory calls (all rounds) | 93 | 18 | -80.6% |

The largest improvements come from removing repeated repository scans and process startup from ordinary file operations. These are combined architecture effects, not isolated measurements of every FS-01 through FS-12 change. CPU and RSS are GNU time process resource metrics, not total daemon-tree or whole-machine usage. Main database size excludes WAL/SHM and AST result cache contents. Nearest-rank p95 values use small samples and should not be interpreted as stable production tail estimates.

All measured trials verified file counts, chunk counts, analysis queue counts, operation outcomes and FTS visibility. The workflow uploads `catalog-benchmark.json` with every timed observation and Git invocation counts. To reproduce, use the **Filesystem performance comparison** Actions workflow or build the two revisions and run:

```sh
python3 tools/benchmark_catalog.py \
  --baseline /path/to/baseline-indexer \
  --candidate /path/to/candidate-indexer \
  --baseline-source /path/to/baseline-checkout \
  --candidate-source /path/to/candidate-checkout \
  --output catalog-benchmark.json --files 2000 --rounds 3
```

The harness uses Linux GNU time and /proc, and requires Git, Go and Python with SQLite FTS5 support. No performance regression threshold is enforced; further work should cover actual repositories, larger catalogs, AST worker cache hits, full event-to-search visibility, and Windows/native T14 resource measurements.

## CI validation versus measurement

The required `ci-gate` aggregates two disjoint functional test groups:

- `validation`: the Python test suite excluding `tests/test_background.py`, `tests/test_mcp.py` and `tests/test_index.py`, plus lint, formatting, lockfile, intent comments, build and CLI smoke check.
- `acceptance`: those three test modules, with the compiled Go catalog, installed JavaScript worker and PSScriptAnalyzer available, plus Go formatting, tests and build.

Both use `--benchmark-disable`: benchmark fixtures still execute and their assertions remain required, but repeated timing is not collected. Neither test group is allowed to fail or skip as a job. The individual jobs retain their normal platform-dependent pytest skip behavior.

The independent **Performance and coverage** workflow (`catalog-performance.yml`) runs on manual dispatch or when a PR changes the performance workflow or catalog benchmark harness. It uploads three distinct artifacts: paired Go catalog timings, Python benchmark-only timings (without coverage), and Python coverage (without repeated benchmark timings). Coverage is the same default Python environment as previous general validation, without the opt-in Go/JS/PSSA integration setup; it is not a complete service coverage measurement. None of these measurement jobs is a required merge gate. Existing measurements and thresholds are unchanged.
