"""Package discovery dispatch. Managers are optional, not installed automatically."""

from ..models import Project
from ..package_models import Ecosystem, Operation, PackageResult
from .package_apt import apt_package
from .package_brew import brew_package
from .package_common import executable_path, unsupported, validate
from .package_conan import conan_package
from .package_dotnet import dotnet_package
from .package_go import go_package
from .package_luarocks import luarocks_package
from .package_npm import npm_package
from .package_pkgconfig import pkgconfig_package
from .package_python import python_package
from .package_scoop import scoop_package
from .package_vcpkg import vcpkg_package
from .package_winget import winget_package

MANAGERS = {
    "python": ("uv", "pip"),
    "npm": ("npm", "pnpm"),
    "apt": ("apt-cache",),
    "vcpkg": ("vcpkg",),
    "conan": ("conan",),
    "pkg-config": ("pkg-config",),
    "winget": ("winget",),
    "scoop": ("scoop",),
    "brew": ("brew",),
    "dotnet": ("dotnet",),
    "luarocks": ("luarocks",),
    "go": ("go",),
}


# Keep available managers behavior consistent across callers.
def available_managers() -> dict[str, list[str]]:
    return {
        ecosystem: [name for name in managers if executable_path(name)]
        for ecosystem, managers in MANAGERS.items()
    }


HANDLERS = {
    "python": python_package,
    "npm": npm_package,
    "apt": apt_package,
    "vcpkg": vcpkg_package,
    "conan": conan_package,
    "pkg-config": pkgconfig_package,
    "winget": winget_package,
    "scoop": scoop_package,
    "brew": brew_package,
    "dotnet": dotnet_package,
    "luarocks": luarocks_package,
    "go": go_package,
}


# Inspect package in a single reusable operation.
def inspect_package(
    ecosystem: Ecosystem, operation: Operation, query: str, limit: int = 10
) -> PackageResult:
    query = validate(query, exact=operation != "search")
    if ecosystem not in MANAGERS or not 1 <= limit <= 20:
        raise ValueError("Unknown ecosystem or limit outside 1–20")
    result = PackageResult(ecosystem=ecosystem, operation=operation, query=query, source=ecosystem)
    handler = HANDLERS.get(ecosystem)
    if handler is None:
        unsupported(result, "No adapter available")
        return result
    try:
        handler(result)
    except FileNotFoundError as exc:
        result.status = "unavailable"
        result.warnings.append(str(exc))
    except (ValueError, OSError, TypeError, KeyError, IndexError, AttributeError) as exc:
        result.status = "error"
        result.warnings.append(
            f"Metadata unavailable: {type(exc).__name__}; check package name, tool and configured source"
        )
    result.truncated |= len(result.packages) > limit
    result.packages = result.packages[:limit]
    return result


# Search a registry or installed metadata, depending on the manager.
def search_packages(ecosystem: Ecosystem, query: str, limit: int = 10) -> PackageResult:
    """Search a registry or installed metadata, depending on the manager."""
    return inspect_package(ecosystem, "search", query, limit)


# Return direct declared dependencies, never a resolved installation graph.
def package_dependencies(ecosystem: Ecosystem, package: str) -> PackageResult:
    """Return direct declared dependencies, never a resolved installation graph."""
    return inspect_package(ecosystem, "dependencies", package)


# Return declared reference links without following them.
def package_documentation(ecosystem: Ecosystem, package: str) -> PackageResult:
    """Return declared reference links without following them."""
    result = inspect_package(ecosystem, "documentation", package)
    if result.status == "ok" and not result.links:
        result.status = "partial"
        result.warnings.append("No documentation or project URLs declared in available metadata")
    return result


# Keep infer ecosystem behavior consistent across callers.
def infer_ecosystem(project: Project) -> Ecosystem:
    stacks = set(project.stacks)
    candidates = []
    if stacks & {"python", "fastapi"}:
        candidates.append("python")
    if stacks & {"javascript", "typescript", "svelte", "vscode-extension", "browser-extension"}:
        candidates.append("npm")
    if "go" in stacks or (project.root / "go.mod").is_file():
        candidates.append("go")
    if (
        "dotnet" in stacks
        or any(project.root.glob("*.csproj"))
        or any(project.root.glob("*.sln"))
        or any(project.root.glob("*.slnx"))
    ):
        candidates.append("dotnet")
    if "lua" in stacks or any(project.root.glob("*.rockspec")):
        candidates.append("luarocks")
    if (project.root / "vcpkg.json").is_file() or (
        project.root / "vcpkg-configuration.json"
    ).is_file():
        candidates.append("vcpkg")
    if (project.root / "conanfile.py").is_file() or (project.root / "conanfile.txt").is_file():
        candidates.append("conan")
    if stacks & {"cmake", "c", "cpp", "c++"} and not {"vcpkg", "conan"}.intersection(candidates):
        candidates.extend(["vcpkg", "conan", "pkg-config"])
    if (project.root / "Brewfile").is_file():
        candidates.append("brew")
    if len(candidates) != 1:
        names = ", ".join(candidates) or "none"
        raise ValueError(f"Specify ecosystem explicitly; project candidates: {names}")
    return candidates[0]
