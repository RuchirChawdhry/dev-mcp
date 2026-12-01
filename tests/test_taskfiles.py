import subprocess


# Guard recursive taskfile includes against regressions.
def test_recursive_taskfile_includes(service, make_project, monkeypatch):
    root = make_project("includes")
    sub = root / "tasks"
    sub.mkdir()
    (root / "Taskfile.yml").write_text(
        "version: '3'\nincludes:\n  ui: {taskfile: ./tasks/ui.yml, aliases: [web]}\n"
        "  flat: {taskfile: ./tasks/flat.yml, flatten: true}\n"
        "  hidden: {taskfile: ./tasks/flat.yml, internal: true}\n"
        "  absent: {taskfile: ./missing.yml, optional: true}\n"
        "  remote: https://example.invalid/Taskfile.yml\n"
        "tasks:\n  check: {}\n",
        encoding="utf-8",
    )
    (sub / "ui.yml").write_text(
        "version: '3'\nincludes:\n  nested: ./nested.yml\n"
        "tasks:\n  build: {aliases: [compile], desc: Build UI}\n",
        encoding="utf-8",
    )
    (sub / "nested.yml").write_text(
        "version: '3'\nincludes:\n  cycle: ./ui.yml\ntasks:\n  test: {}\n", encoding="utf-8"
    )
    (sub / "flat.yml").write_text("version: '3'\ntasks:\n  lint: {}\n", encoding="utf-8")

    # Keep forbidden behavior consistent across callers.
    def forbidden(*args, **kwargs):
        raise AssertionError("Task discovery executed a process")

    monkeypatch.setattr(subprocess, "run", forbidden)
    inventory = service.list_tasks(str(root))
    tasks = {item.name: item for item in inventory.tasks}
    assert set(tasks) == {"check", "ui:build", "ui:nested:test", "lint", "hidden:lint"}
    assert tasks["ui:build"].source == "tasks/ui.yml"
    assert tasks["ui:build"].aliases == ["ui:compile", "web:build", "web:compile"]
    assert "web:nested:test" in tasks["ui:nested:test"].aliases
    assert tasks["hidden:lint"].internal
    assert any("Cyclic" in warning for warning in inventory.warnings)
    assert any("remote" in warning for warning in inventory.warnings)
    assert not any("absent" in warning for warning in inventory.warnings)


# Guard workspace boundary and conflicts against regressions.
def test_workspace_boundary_and_conflicts(service, make_project, tmp_path):
    root = make_project("boundary")
    outside = tmp_path / "outside.yml"
    outside.write_text("tasks:\n  external: {}\n", encoding="utf-8")
    (root / "sub.yml").write_text("tasks:\n  check: {}\n", encoding="utf-8")
    (root / "Taskfile.yml").write_text(
        "includes:\n  external: ../outside.yml\n  flat: {taskfile: sub.yml, flatten: true}\n"
        "tasks:\n  check: {}\n",
        encoding="utf-8",
    )
    result = service.list_tasks(str(root))
    assert result.tasks == []
    assert any("outside project root" in warning for warning in result.warnings)
    assert any("Conflicting" in warning for warning in result.warnings)


# Guard capability provenance and ambiguity against regressions.
def test_capability_provenance_and_ambiguity(service, make_project):
    root = make_project("capabilities")
    (root / "sub.yml").write_text("tasks:\n  build: {}\n  lint: {}\n", encoding="utf-8")
    (root / "Taskfile.yml").write_text(
        "includes:\n  ui: sub.yml\n  api: sub.yml\n"
        "tasks:\n  verify: {}\n  format-code: {aliases: [fmt]}\n",
        encoding="utf-8",
    )
    (root / ".dev-mcp.yml").write_text("tasks:\n  build: ui:build\n", encoding="utf-8")
    result = service.project_capabilities(str(root))
    assert result.operations == {"check": "verify", "format": "format-code", "build": "ui:build"}
    assert result.evidence["build"].inferred_by == "configured"
    assert result.evidence["check"].inferred_by == "synonym"
    assert result.evidence["format"].inferred_by == "alias"
    assert result.evidence["build"].source == "sub.yml"
    assert any("Ambiguous operation lint" in warning for warning in result.warnings)
