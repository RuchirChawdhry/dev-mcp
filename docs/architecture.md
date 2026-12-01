# Architecture

Cyclopts and FastMCP call DevelopmentService; neither owns project selection. Pydantic defines models at the boundaries. Config reads safe YAML and uses round-trip YAML only for explicit edits. The SQLite registry uses one connection per operation, WAL, busy timeout and canonical path-derived IDs. Registry snapshots are not live state.

Discovery recognizes Git checkouts, worktrees, explicit project manifests, Copier answers, Taskfiles and language manifests. It skips common generated directories, symlink directories and Windows junctions. Nested independent Git or explicit projects are discovered; ordinary nested packages are part of their parent. Discovery is bounded by depth, project count and directory count. Malformed manifests are reported as warnings when scanning.

Trust boundary: the local stdio client has access to the user's filesystem. Registration does not sandbox paths or authorize future code execution. Only globally trusted project roots may execute public Taskfile tasks. Static discovery does not run project commands. Git status uses Git with fsmonitor disabled and optional locks off. No arbitrary shell or network tools are included. Do not expose the server publicly.

v0.2 hardens discovery and validation. v0.3 adds controlled Task execution, shared SQLite execution history, cancellation and report intelligence. Incremental indexing remains a subsequent milestone. Framework-specific runtime inspection must run in the selected project's environment, not Dev MCP's environment. Broader throughput measurement requires a controlled agent benchmark with and without this tool.
