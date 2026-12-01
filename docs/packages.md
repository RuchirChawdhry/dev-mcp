# Package discovery

Dev MCP v0.8 exposes exactly three package operations. It is a read-only convenience layer over native package metadata commands, not a package manager. It does not install, upgrade, resolve dependencies, execute package build scripts, accept source agreements, or fetch documentation pages.

| MCP | CLI |
| --- | --- |
| search_packages(query, ecosystem, project, limit) | dev-mcp packages search QUERY |
| package_dependencies(package, ecosystem, project) | dev-mcp packages dependencies PACKAGE |
| package_documentation(package, ecosystem, project) | dev-mcp packages documentation PACKAGE |

All commands accept --ecosystem and --project, and --json. The default search limit is 10 (maximum 20). Explicit ecosystems do not require a registered project. Without an ecosystem, Dev MCP infers it from an unambiguous project's detected stack and manifests. Mixed stacks or ambiguous C/C++ package managers require an explicit selection; it does not silently pick a registry.

```sh
dev-mcp packages search "html parser" --ecosystem npm --json
dev-mcp packages search beautifulsoup4 --ecosystem python --json
dev-mcp packages dependencies fastapi --ecosystem python --json
dev-mcp packages documentation svelte --ecosystem npm --json
dev-mcp packages search sqlite --ecosystem apt --json
dev-mcp packages search sqlite --ecosystem vcpkg --json
dev-mcp packages dependencies sqlite --ecosystem brew --json
dev-mcp packages documentation sqlite --ecosystem brew --json
dev-mcp packages search sqlite --ecosystem pkg-config --json
dev-mcp packages search SQLite --ecosystem dotnet --json
```

## Sources and coverage

| Ecosystem | Search | Dependencies | Documentation |
| --- | --- | --- | --- |
| python | Exact PyPI name only | Published requires_dist, markers preserved | Declared project URLs |
| npm | npm keyword search; pnpm-only search unsupported | npm/pnpm view, default release dependencies/optional/peer | Published homepage/repository links |
| apt | apt-cache search, existing local index | apt-cache show, first matching record | Declared Homepage |
| vcpkg | vcpkg search, local ports | Local vcpkg.json manifest, default port dependencies | Manifest homepage/documentation |
| conan | Conan 2 search, configured remotes | Unsupported without recipe resolution | Unsupported without recipe inspection |
| pkg-config | Installed .pc modules | Requires and Requires.private | Declared url variable, if present |
| winget | WinGet English search table | Best-effort package dependencies from show output | Declared URLs in show output |
| scoop | Local bucket search table | scoop cat manifest, default dependencies/suggestions | Manifest homepage |
| brew | Formula search on Linux and macOS | brew info JSON, declared formula dependencies | Homepage and core formula page |
| dotnet | dotnet package search JSON | Unsupported by native search command | Project URL or verified NuGet.org registry listing when present |
| luarocks | LuaRocks repository search | Installed rock metadata only, best-effort porcelain | Installed rock homepage/repository if available |
| go | Exact Go module path via go list -m | Cached go.mod declarations when available | pkg.go.dev module reference |

Homebrew supports Linux, including WSL, and macOS. It uses the same adapter on both platforms; PATH is preferred, then the standard Homebrew installation paths. Formulae are supported, not cask discovery. Cargo/Rust discovery is excluded.

PyPI disabled pip search; the adapter uses the official PyPI JSON endpoint for exact public distribution-name queries without requiring pip or uv. It does not claim keyword search support. Go also has no native keyword search. These limitations are surfaced explicitly rather than inventing results. No external search scraping or third-party search service is used.

The adapter uses installed executables and user-configured package sources. Native commands run without shell interpolation in a temporary working directory, with a 20-second subprocess timeout, a 4 MiB metadata read cap and compact typed output. The commands may read or update their own metadata caches or contact configured registries. Homebrew automatic update and analytics are disabled. Do not pass secrets or private identifiers to public registry queries. Configured package managers and sources must be trusted. No generic package-manager command execution tool is exposed.

## Result semantics

Results include the selected ecosystem, operation, query, metadata source, status, packages/dependencies/links, warnings and truncation flag. The statuses distinguish successful inspection, partial results, unsupported operations, missing executables and errors. An empty successful dependency list means the inspected metadata declared none; a partial/unsupported/error response is not proof of zero dependencies. Metadata typically describes the default/latest published release or current local catalog, not necessarily the version installed in the project. Direct dependencies are declarations, not a resolved graph. Platform/feature variants may be incomplete. Links are declared by publishers or explicitly labeled registry references, not independently verified documentation contents.

Package search is bounded to 20 returned hits; dependencies are bounded to 100 and links to 20. The adapter does not download or read documentation pages. Agents should review package selection and use the project's normal dependency workflow.

## Validation and benchmarks

```sh
uv run --locked pytest tests/test_packages.py tests/test_package_benchmarks.py
```

Representative output fixtures cover all adapters. Real subprocess integration tests exercise pkg-config against local test .pc files, and apt-cache against the runner's existing cache if those executables are installed. These are not authenticated remote registry tests or live tests of all Windows/macOS managers. Benchmarks separate normalization overhead and native subprocess startup from network-dependent package-manager latency.

References:
- https://docs.pypi.org/api/json/
- https://pip.pypa.io/en/stable/cli/pip_search/
- https://docs.npmjs.com/cli/npm-view/
- https://docs.brew.sh/Homebrew-on-Linux
- https://docs.brew.sh/Querying-Brew
- https://learn.microsoft.com/en-us/dotnet/core/tools/dotnet-package-search
- https://go.dev/ref/mod
