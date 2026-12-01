import json
import shutil
import sys

from dev_mcp.adapters import package_common, packages


# Guard package metadata normalization baseline against regressions.
def test_package_metadata_normalization_baseline(benchmark, service, monkeypatch):
    data = json.dumps(
        [{"name": f"package-{i}", "version": "1.0.0", "description": "Sample"} for i in range(20)]
    )
    monkeypatch.setattr(shutil, "which", lambda name: name)
    monkeypatch.setitem(packages.HANDLERS["npm"].__globals__, "run", lambda *args: data)
    result = benchmark.pedantic(
        service.search_packages, args=("package", "npm"), rounds=10, iterations=1
    )
    assert len(result.packages) == 10


# Guard native metadata subprocess baseline against regressions.
def test_native_metadata_subprocess_baseline(benchmark):
    result = benchmark.pedantic(
        package_common.run, args=(sys.executable, "-c", "print('metadata')"), rounds=5, iterations=1
    )
    assert result.strip() == "metadata"
