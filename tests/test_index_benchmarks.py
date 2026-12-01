import pytest


# Keep indexed fixture behavior consistent across callers.
@pytest.fixture
def indexed_fixture(service, make_project):
    root = make_project("index-benchmark")
    folder = root / "src"
    folder.mkdir()
    for i in range(100):
        (folder / f"module_{i}.py").write_text(
            f"def download_progress_{i}():\n    return 'download progress'\n" * 10,
            encoding="utf-8",
        )
    return str(root)


# Guard full index baseline against regressions.
def test_full_index_baseline(benchmark, service, indexed_fixture):
    result = benchmark.pedantic(
        service.index_refresh, args=(indexed_fixture, True), rounds=3, iterations=1
    )
    assert result.stats.files >= 100


# Guard incremental index baseline against regressions.
def test_incremental_index_baseline(benchmark, service, indexed_fixture):
    service.index_refresh(indexed_fixture)
    result = benchmark.pedantic(
        service.index_refresh, args=(indexed_fixture,), rounds=5, iterations=1
    )
    assert result.updated == result.added == 0
    assert result.unchanged >= 100


# Guard bm25 retrieval baseline against regressions.
def test_bm25_retrieval_baseline(benchmark, service, indexed_fixture):
    service.index_refresh(indexed_fixture)
    result = benchmark.pedantic(
        service.search_code,
        args=(indexed_fixture, "download progress", 20, False),
        rounds=10,
        iterations=1,
    )
    assert len(result.hits) == 20
