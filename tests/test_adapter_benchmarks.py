# Guard fastapi inspection baseline against regressions.
def test_fastapi_inspection_baseline(benchmark, service, make_project):
    root = make_project("fastapi-bench")
    (root / "api.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n"
        + "\n".join(f"@app.get('/route{i}')\ndef route{i}(): pass" for i in range(100)),
        encoding="utf-8",
    )
    result = benchmark.pedantic(service.list_endpoints, args=(str(root),), rounds=5, iterations=1)
    assert len(result.endpoints) == 100


# Guard svelte inspection baseline against regressions.
def test_svelte_inspection_baseline(benchmark, service, make_project):
    root = make_project("svelte-bench")
    frontend = root / "frontend/src/components"
    frontend.mkdir(parents=True)
    for i in range(100):
        (frontend / f"Component{i}.svelte").write_text(
            "<script lang='ts'>let { label }: Props = $props();</script><span>{label}</span>",
            encoding="utf-8",
        )
    result = benchmark.pedantic(service.list_components, args=(str(root),), rounds=5, iterations=1)
    assert len(result.components) == 100
