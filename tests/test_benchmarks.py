# Guard discovery baseline against regressions.
def test_discovery_baseline(benchmark, service, make_project, tmp_path):
    for i in range(30):
        make_project(f"project-{i}")
    result = benchmark(service.discover_projects, str(tmp_path))
    assert len(result.projects) == 30


# Guard context baseline against regressions.
def test_context_baseline(benchmark, service, make_project):
    project = service.register_project(str(make_project("baseline")))
    result = benchmark(service.project_context, project.id)
    assert result.id == project.id
