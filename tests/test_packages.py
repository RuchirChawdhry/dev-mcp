import asyncio
import json
import shutil
import subprocess
import sys

import pytest
from fastmcp import Client

from dev_mcp.adapters import package_common, package_python, packages
from dev_mcp.server import create_server


# Keep pypi behavior consistent across callers.
@pytest.fixture
def pypi(monkeypatch):
    # Keep metadata behavior consistent across callers.
    def metadata(name):
        assert name == "fastapi"
        return {
            "name": "fastapi",
            "version": "1.2.3",
            "summary": "API framework",
            "requires_dist": ["starlette>=0.40", "pydantic<3; python_version >= '3.12'"],
            "project_urls": {
                "Documentation": "https://fastapi.tiangolo.com/",
                "Private": "https://user:secret@example.org/",
            },
            "package_url": "https://pypi.org/project/fastapi/",
        }

    monkeypatch.setattr(package_python, "pypi_metadata", metadata)


# Guard python published metadata against regressions.
def test_python_published_metadata(service, pypi, make_project):
    root = make_project("packages")
    result = service.search_packages("fastapi", project=str(root))
    assert result.ecosystem == "python"
    assert result.packages[0].version == "1.2.3" and result.status == "partial"
    dependencies = service.package_dependencies("fastapi", "python")
    assert {row.name for row in dependencies.dependencies} == {"starlette", "pydantic"}
    assert dependencies.dependencies[0].constraint == ">=0.40"
    docs = service.package_documentation("fastapi", "python")
    assert "https://fastapi.tiangolo.com/" in {row.url for row in docs.links}
    assert "secret" not in docs.model_dump_json()
    assert service.search_packages("html parser", "python").status == "unsupported"


# Guard package search parsers against regressions.
@pytest.mark.parametrize(
    ("ecosystem", "fixture", "expected"),
    [
        ("npm", '[{"name":"svelte","version":"5.0.0","description":"UI"}]', "svelte"),
        ("apt", "libsqlite3-dev - SQLite headers\n", "libsqlite3-dev"),
        ("vcpkg", "sqlite3  3.0  SQLite\n", "sqlite3"),
        ("conan", '{"conancenter":{"sqlite3/3.0":{}}}', "sqlite3"),
        ("pkg-config", "sqlite3 SQLite library\n", "sqlite3"),
        (
            "winget",
            "Name      Id             Version\n--------------------------------\nSQLite    SQLite.SQLite  3.0\n",
            "SQLite.SQLite",
        ),
        ("scoop", "Name Version Source\n---- ------- ------\nsqlite 3.0 main\n", "main/sqlite"),
        ("brew", "sqlite sqlite-utils\n", "sqlite"),
        (
            "dotnet",
            '{"searchResult":[{"packages":[{"id":"SQLite","latestVersion":"3.0"}]}]}',
            "SQLite",
        ),
        ("luarocks", "lsqlite3\t0.9.6-1\trockspec\thttps://luarocks.org\n", "lsqlite3"),
        (
            "go",
            '{"Path":"github.com/example/sqlite","Version":"v1.0.0"}',
            "github.com/example/sqlite",
        ),
    ],
)
def test_package_search_parsers(service, monkeypatch, ecosystem, fixture, expected):
    handler = packages.HANDLERS[ecosystem]
    monkeypatch.setitem(handler.__globals__, "run", lambda *args: fixture)
    monkeypatch.setattr(shutil, "which", lambda name: name)
    query = "github.com/example/sqlite" if ecosystem == "go" else "sqlite"
    result = service.search_packages(query, ecosystem)
    assert expected in {row.name for row in result.packages}, result.model_dump_json()


# Guard npm and brew metadata against regressions.
def test_npm_and_brew_metadata(service, monkeypatch):
    npm = packages.HANDLERS["npm"]
    brew = packages.HANDLERS["brew"]
    monkeypatch.setattr(shutil, "which", lambda name: name)
    monkeypatch.setitem(
        npm.__globals__,
        "run",
        lambda *args: json.dumps(
            {
                "dependencies": {"a": "^1.0"},
                "peerDependencies": {"b": "^2"},
                "homepage": "https://example.org/docs",
                "repository": {"url": "git+https://github.com/example/app.git"},
            }
        ),
    )
    monkeypatch.setitem(
        brew.__globals__,
        "run",
        lambda *args: json.dumps(
            {
                "formulae": [
                    {
                        "tap": "homebrew/core",
                        "dependencies": ["openssl@3"],
                        "build_dependencies": ["cmake"],
                        "homepage": "https://example.org/",
                    }
                ]
            }
        ),
    )
    assert {row.kind for row in service.package_dependencies("svelte", "npm").dependencies} == {
        "runtime",
        "peer",
    }
    assert len(service.package_documentation("svelte", "npm").links) == 3
    assert {row.name for row in service.package_dependencies("sqlite", "brew").dependencies} == {
        "openssl@3",
        "cmake",
    }
    assert "https://formulae.brew.sh/formula/sqlite" in {
        row.url for row in service.package_documentation("sqlite", "brew").links
    }


# Guard local port manifest against regressions.
def test_local_port_manifest(service, tmp_path, monkeypatch):
    directory = tmp_path / "ports" / "sqlite3"
    directory.mkdir(parents=True)
    (directory / "vcpkg.json").write_text(
        json.dumps(
            {
                "name": "sqlite3",
                "dependencies": ["zlib", {"name": "cmake", "host": True}],
                "homepage": "https://sqlite.org/",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("VCPKG_ROOT", str(tmp_path))
    deps = service.package_dependencies("sqlite3", "vcpkg")
    assert [(item.name, item.kind) for item in deps.dependencies] == [
        ("zlib", "runtime"),
        ("cmake", "host"),
    ]
    assert service.package_documentation("sqlite3", "vcpkg").links[0].url == "https://sqlite.org/"


# Guard unavailable unsupported and validation against regressions.
def test_unavailable_unsupported_and_validation(service, monkeypatch, make_project):
    monkeypatch.setattr(package_common, "executable_path", lambda name: None)
    assert service.search_packages("sqlite", "apt").status == "unavailable"
    assert service.package_dependencies("sqlite", "conan").status == "unsupported"
    assert service.package_dependencies("sqlite", "dotnet").status == "unsupported"
    with pytest.raises(ValueError):
        service.search_packages("--help", "npm")
    with pytest.raises(ValueError):
        service.package_dependencies("https://example.org/repo", "npm")
    with pytest.raises(ValueError):
        service.search_packages("sqlite", "apt", limit=100)
    root = make_project("mixed")
    (root / "package.json").write_text('{"name":"mixed"}', encoding="utf-8")
    with pytest.raises(ValueError, match="Specify ecosystem"):
        service.search_packages("sqlite", project=str(root))


# Guard real pkgconfig cli and mcp against regressions.
@pytest.mark.skipif(not shutil.which("pkg-config"), reason="pkg-config not installed")
def test_real_pkgconfig_cli_and_mcp(service, tmp_path, monkeypatch):
    # Real native subprocess, deterministic local fixture; no registry traffic.
    folder = tmp_path / "pc"
    folder.mkdir()
    (folder / "fixture-dev-mcp.pc").write_text(
        "prefix=/usr\nurl=https://example.org/docs\nName: fixture-dev-mcp\n"
        "Description: Example package\nVersion: 1.0\nRequires: fixture-dependency >= 2\n"
        "Libs: -L/usr/lib -lfixture\n",
        encoding="utf-8",
    )
    (folder / "fixture-dependency.pc").write_text(
        "Name: fixture-dependency\nDescription: Dependency\nVersion: 2.0\nLibs: -ldependency\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("PKG_CONFIG_PATH", str(folder))
    monkeypatch.setenv("PKG_CONFIG_LIBDIR", str(folder))
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "dev_mcp",
            "packages",
            "search",
            "fixture-dev-mcp",
            "--ecosystem",
            "pkg-config",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    data = json.loads(result.stdout)
    assert data["packages"][0]["name"] == "fixture-dev-mcp"
    deps = service.package_dependencies("fixture-dev-mcp", "pkg-config")
    assert deps.dependencies[0].name == "fixture-dependency"
    assert (
        service.package_documentation("fixture-dev-mcp", "pkg-config").links[0].url
        == "https://example.org/docs"
    )

    # Keep asynchronous verification within its transport lifetime.
    async def verify():
        async with Client(create_server(service)) as client:
            response = await client.call_tool(
                "search_packages", {"query": "fixture-dev-mcp", "ecosystem": "pkg-config"}
            )
            assert "fixture-dev-mcp" in str(response)

    asyncio.run(verify())


# Guard real apt cache against regressions.
@pytest.mark.skipif(not shutil.which("apt-cache"), reason="apt-cache not installed")
def test_real_apt_cache(service):
    result = service.search_packages("sqlite", "apt")
    assert result.status == "ok"
    assert len(result.packages) <= 10
