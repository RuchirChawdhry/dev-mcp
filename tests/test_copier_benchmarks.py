from test_copier import commit, git


# Guard copier inspection baseline against regressions.
def test_copier_inspection_baseline(benchmark, service, make_project, tmp_path):
    template = tmp_path / "template-benchmark"
    template.mkdir()
    (template / "copier.yml").write_text(
        "\n".join(f"enable_feature{i}: {{type: bool, default: false}}" for i in range(50)),
        encoding="utf-8",
    )
    git(template, "init")
    commit(template, "baseline")
    git(template, "tag", "v1.0.0")
    root = make_project("generated-benchmark")
    (root / ".copier-answers.yml").write_text(
        f"_src_path: {template.as_posix()}\n_commit: v1.0.0\n"
        + "\n".join(f"enable_feature{i}: true" for i in range(50)),
        encoding="utf-8",
    )
    result = benchmark.pedantic(
        service.template_answers, args=(str(root), str(template)), rounds=5, iterations=1
    )
    assert len(result.questions) == 50 and result.schema_available
