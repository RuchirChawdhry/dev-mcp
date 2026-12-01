# Copier intelligence

Dev MCP v0.6 understands Copier templates and generated projects without running Copier rendering, tasks, migrations or Jinja extensions. All operations are read-only. Git inspection uses local object reads and local tag enumeration; it does not clone, fetch, checkout or mutate repositories. The compatibility doctor only invokes the installed Copier CLI with --version. Copier itself remains responsible for generating and updating projects.

## CLI and MCP

| CLI | MCP |
| --- | --- |
| dev-mcp copier origin PROJECT | template_origin |
| dev-mcp copier answers PROJECT | template_answers |
| dev-mcp copier features PROJECT | template_features |
| dev-mcp copier status PROJECT | template_status |
| dev-mcp copier compare PROJECT | template_compare |
| dev-mcp copier dependencies PROJECT | template_dependencies |
| dev-mcp copier docs PROJECT | template_docs |
| dev-mcp copier doctor PROJECT | template_doctor |
| dev-mcp copier plan-copy PROJECT DESTINATION | plan_generation |
| dev-mcp copier plan-update PROJECT | plan_update |

Every operation accepts --json and an explicit project ID, registered name or path. Operations that need template content accept --template PATH. The path points to an existing local checkout, not a URL. Alternatively, configure:

```yaml
copier_template: /home/me/projects/copier-fastapi-svelte
# Optional custom answer file (workspace-relative):
copier_answers_file: .copier-answers.yml
```

Templates with copier.yml or copier.yaml can be inspected directly. Generated projects need a local template checkout for full question, version and comparison inspection. The recorded source/revision can be read without a local template. Do not automatically clone an answer-file source or overwrite a generated project.

```sh
dev-mcp copier origin my-app --json
dev-mcp copier answers my-app --template ../copier-fastapi-svelte --json
dev-mcp copier features my-app --template ../copier-fastapi-svelte --json
dev-mcp copier status my-app --template ../copier-fastapi-svelte --json
dev-mcp copier compare my-app --template ../copier-fastapi-svelte --json
dev-mcp copier dependencies my-app --template ../copier-fastapi-svelte --json
dev-mcp copier docs my-app --json
dev-mcp copier doctor my-app --template ../copier-fastapi-svelte --json
dev-mcp copier plan-copy ./copier-fastapi-svelte ../new-app --json
dev-mcp copier plan-update my-app --template ../copier-fastapi-svelte --json
```

Relative template and destination paths resolve against the selected project's root. When inspecting a generated project, metadata and comparison default to its recorded _commit, not template HEAD. Supply --ref explicitly to inspect a different revision. A missing baseline is not silently substituted. Non-Git local templates are inspectable when no revision is recorded.

## What the tools report

- Origin: recorded source, answers file, revision and selected local template. HTTP URL userinfo/query/fragment are omitted.
- Questions: types, answer presence, literal defaults, choices and conditional/dynamic indicators. Secret questions (declared secret or sensitive name) and unknown non-boolean values are omitted. This is best-effort masking; don't store secrets in ordinary answers.
- Features: boolean answers and literal unconditional defaults, including false and unknown states. A missing answer is not assumed false. No Jinja expression is evaluated.
- Status: local Git commit and tag metadata, PEP 440 version comparison, stable releases (excluding prereleases/dev releases), and local update status. A known source mismatch blocks an update recommendation. Unknown source identity is explicitly warned. No remote latest-version claim.
- Compare: literal layout, existing destination paths, byte-equal and modified literal files, missing files, dynamic Jinja paths/content and extra-file candidates. The baseline is a recorded/selected Git object or working tree. These are not a full Copier render/diff: patterns, custom Jinja syntax, conditional names, _skip_if_exists and arbitrary filters can affect output. Modified literal files and extras are customization candidates, not proof of user edits. Output is bounded.
- Dependencies: lexical candidates from simple Jinja if guards in pyproject.toml and package.json templates, with feature state and observed project declaration. Complex branches, expressions, inline conditionals and rendered lock profiles are not resolved.
- Docs: paths to project and template instructions/documentation, plus official Copier links. Documents are located, not treated as authoritative instructions.
- Doctor: static YAML, installed CLI version, minimum required version, executable settings, answers path and Git working tree. Unknown checks remain unknown. YAML includes/custom tags require manual review.
- Plans: proposed argument arrays, questions, checks and review steps. Copy plans refuse nonempty destinations or paths inside the template checkout. Update plans require provenance, a locally resolvable baseline/target, clean Git worktree and no known source mismatch. No command is executed. Update uses the recorded source (not necessarily the selected local checkout) when the user actually runs it; verify the tag is available there. Neither plan uses --trust, --force, --defaults or secret arguments automatically.

The local scanner is bounded to 10,000 entries, 1 MiB per document, 200 questions/comparison rows/dependency candidates and 100 displayed tags. No YAML includes, tasks, migrations or Jinja code are executed. Use the native Copier CLI for full rendering, updates and actual compatibility validation.

## Test and benchmark

The test suite uses real Copier generation against a temporary local tagged template, then verifies the generated project, version ordering, literal customizations, secret masking, blocked updates, missing baselines and CLI/MCP parity. The installed Copier package is a development/test dependency, not a Dev MCP runtime requirement.

```sh
uv run --locked pytest tests/test_copier.py tests/test_copier_benchmarks.py
```

The benchmark measures static inspection of 50 questions at a recorded local tag. CI publishes benchmark JSON and coverage alongside CTRF. This is a component benchmark, not end-to-end agentic throughput.

References: [Generating](https://copier.readthedocs.io/en/stable/generating/), [Configuring](https://copier.readthedocs.io/en/stable/configuring/), [Updating](https://copier.readthedocs.io/en/stable/updating/).
