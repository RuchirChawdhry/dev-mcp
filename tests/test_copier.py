import json
import shutil
import subprocess
import sys

import pytest


# Keep git behavior consistent across callers.
def git(root, *args):
    result = subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


# Keep commit behavior consistent across callers.
def commit(root, message):
    git(root, "add", ".")
    git(
        root,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "-m",
        message,
    )


# Keep copier fixture behavior consistent across callers.
@pytest.fixture
def copier_fixture(tmp_path):
    template = tmp_path / "template-source"
    template.mkdir()
    (template / "copier.yml").write_text(
        "_min_copier_version: '9.14.1'\n_subdirectory: template\n_templates_suffix: .jinja\n"
        "project_name: {type: str, default: Fixture}\n"
        "enable_jobs: {type: bool, default: false}\n"
        "enable_rss: {type: bool, default: false}\n"
        "enable_conditional: {type: bool, default: true, when: '{{ enable_jobs }}'}\n"
        "api_token: {type: str, secret: true, default: fixture-token}\n",
        encoding="utf-8",
    )
    content = template / "template"
    content.mkdir()
    (content / "{{ _copier_conf.answers_file }}.jinja").write_text(
        "{{ _copier_answers | to_nice_yaml }}\n", encoding="utf-8"
    )
    (content / "AGENTS.md").write_text("Use task check.\n", encoding="utf-8")
    (content / "README.md").write_text("# Fixture\n", encoding="utf-8")
    (content / "pyproject.toml.jinja").write_text(
        '[project]\nname = "fixture"\ndependencies = [\n'
        '{% if enable_jobs %}\n"taskiq>=1",\n{% endif %}\n'
        '{% if enable_rss %}\n"feedgenerator>=2",\n{% endif %}\n]\n',
        encoding="utf-8",
    )
    (content / "docs").mkdir()
    (content / "docs" / "guide.md").write_text("Guide\n", encoding="utf-8")
    git(template, "init")
    commit(template, "v1")
    git(template, "tag", "v1.0.0")
    project = tmp_path / "generated"
    cli = shutil.which("copier")
    assert cli, "Copier must be installed as a development dependency"
    subprocess.run(
        [
            cli,
            "copy",
            "--defaults",
            "--vcs-ref",
            "v1.0.0",
            "--data",
            "enable_jobs=true",
            str(template),
            str(project),
        ],
        check=True,
        capture_output=True,
        timeout=45,
    )
    git(project, "init")
    commit(project, "generated")
    (content / "AGENTS.md").write_text("New instructions.\n", encoding="utf-8")
    config = template / "copier.yml"
    config.write_text(
        config.read_text(encoding="utf-8") + "new_question: {type: str}\n", encoding="utf-8"
    )
    commit(template, "v2")
    git(
        template,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "tag",
        "-a",
        "v2.0.0",
        "-m",
        "v2",
    )
    git(template, "tag", "v3.0.0rc1")
    return template.resolve(), project.resolve()


# Guard real generated project inspection against regressions.
def test_real_generated_project_inspection(service, copier_fixture):
    template, project = map(str, copier_fixture)
    origin = service.template_origin(project, template)
    assert origin.kind == "generated"
    assert origin.recorded_ref == "v1.0.0"
    assert origin.answers_file == ".copier-answers.yml"
    assert "copier" in {item.name for item in service.list_adapters(project).adapters}
    info = service.template_answers(project, template)
    assert info.schema_available
    rows = {row.name: row for row in info.questions}
    assert rows["enable_jobs"].value is True
    assert rows["enable_rss"].value is False
    assert rows["api_token"].secret and rows["api_token"].default is None
    assert "fixture-token" not in info.model_dump_json()
    features = {
        item.name: item.enabled for item in service.template_features(project, template).features
    }
    assert features["enable_jobs"] is True and features["enable_rss"] is False
    compare = service.template_compare(project, template)
    assert compare.baseline == "recorded"
    assert {row.path: row.status for row in compare.files}["AGENTS.md"] == "identical"
    dependencies = {
        row.name: row for row in service.template_dependencies(project, template).dependencies
    }
    assert dependencies["taskiq"].enabled and dependencies["taskiq"].declared_in_project
    assert (
        not dependencies["feedgenerator"].enabled
        and not dependencies["feedgenerator"].declared_in_project
    )
    docs = service.template_docs(project, template)
    assert any(
        row.scope == "template" and row.path == "template/AGENTS.md" for row in docs.documents
    )
    assert any(row.scope == "project" and row.path == "AGENTS.md" for row in docs.documents)
    assert "dev-mcp copier answers" in service.context_summary(project).summary


# Guard customization and read only plans against regressions.
def test_customization_and_read_only_plans(service, copier_fixture, tmp_path):
    template, project = copier_fixture
    old = git(project, "rev-parse", "HEAD")
    plan = service.plan_update(str(project), str(template))
    assert plan.ready_for_review
    assert plan.target_ref == "v2.0.0"
    assert "new_question" in plan.required_questions
    assert plan.argv[:4] == ["copier", "update", "--vcs-ref", "v2.0.0"]
    assert git(project, "rev-parse", "HEAD") == old
    assert git(project, "status", "--porcelain") == ""
    (project / "AGENTS.md").write_text("Customized\n", encoding="utf-8")
    (project / "extra.md").write_text("Extra\n", encoding="utf-8")
    comparison = service.template_compare(str(project), str(template))
    rows = {row.path: row.status for row in comparison.files}
    assert rows["AGENTS.md"] == "modified"
    assert rows["extra.md"] == "extra_candidate"
    assert rows["pyproject.toml"] == "dynamic"
    blocked = service.plan_update(str(project), str(template))
    assert not blocked.ready_for_review and not blocked.argv
    destination = tmp_path / "new-project"
    copy = service.plan_generation(str(template), str(destination))
    assert copy.ready_for_review and copy.target_ref == "v2.0.0"
    assert copy.argv[:4] == ["copier", "copy", "--vcs-ref", "v2.0.0"]
    assert not destination.exists()
    assert not service.plan_generation(str(template), str(project)).ready_for_review


# Guard copier cli service parity against regressions.
def test_copier_cli_service_parity(service, copier_fixture):
    template, project = map(str, copier_fixture)
    process = subprocess.run(
        [
            sys.executable,
            "-m",
            "dev_mcp",
            "copier",
            "status",
            project,
            "--template",
            template,
            "--json",
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert json.loads(process.stdout)["latest_local_stable"] == "v2.0.0"

    assert json.loads(process.stdout) == service.template_status(project, template).model_dump(
        mode="json"
    )


# Guard unavailable and secret answers against regressions.
def test_unavailable_and_secret_answers(service, make_project, tmp_path):
    project = make_project("unknown-template")
    (project / ".copier-answers.yml").write_text(
        "_src_path: https://user:credential-value@github.com/example/template.git\n"
        "_commit: v9.0.0\napi_token: private-value\nunknown_text: hidden-value\nenable_jobs: false\n",
        encoding="utf-8",
    )
    result = service.template_answers(str(project))
    output = result.model_dump_json()
    assert "credential-value" not in output
    assert "private-value" not in output
    assert "hidden-value" not in output
    assert service.template_status(str(project)).update == "unknown"
    assert not service.plan_update(str(project)).ready_for_review
    outside = tmp_path / "outside.yml"
    outside.write_text("secret: hidden\n", encoding="utf-8")
    (project / ".dev-mcp.yml").write_text("copier_answers_file: ../outside.yml\n", encoding="utf-8")
    with pytest.raises(ValueError, match="escapes"):
        service.template_origin(str(project))


# Guard local versions and unavailable baseline against regressions.
def test_local_versions_and_unavailable_baseline(service, copier_fixture):
    template, project = map(str, copier_fixture)
    result = service.template_status(project, template)
    assert result.recorded_version == "1.0.0"
    assert result.recorded_commit
    assert result.latest_local_stable == "v2.0.0"
    assert result.update == "available"
    assert result.tags[0].tag == "v3.0.0rc1" and result.tags[0].prerelease
    assert result.checkout_commit != result.recorded_commit
    assert not service.plan_update(project, template, "v0.0.1").ready_for_review
    from pathlib import Path

    answer = Path(project) / ".copier-answers.yml"
    answer.write_text(
        answer.read_text(encoding="utf-8").replace("v1.0.0", "v99.0.0"), encoding="utf-8"
    )
    assert service.template_status(project, template).update == "unknown"
    with pytest.raises(ValueError, match="unavailable|not available"):
        service.template_compare(project, template)


# Guard mismatched template blocks update against regressions.
def test_mismatched_template_blocks_update(service, copier_fixture, tmp_path):
    template, project = copier_fixture
    other = tmp_path / "different-template"
    git(template, "clone", str(template), str(other))
    status = service.template_status(str(project), str(other))
    assert status.source_matches is False
    assert status.update == "unknown"
    assert not service.plan_update(str(project), str(other), "v2.0.0").ready_for_review
