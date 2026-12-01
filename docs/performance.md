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
