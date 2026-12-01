"""Package discovery dispatch. Managers are optional, not installed automatically."""

import shutil

from ..package_models import Ecosystem, Operation, PackageResult
from .package_common import unsupported, validate

MANAGERS = {
    "python": ("uv", "pip"), "npm": ("npm", "pnpm"), "apt": ("apt-cache",),
    "vcpkg": ("vcpkg",), "conan": ("conan",), "pkg-config": ("pkg-config",),
    "winget": ("winget",), "scoop": ("scoop",), "brew": ("brew",),
    "dotnet": ("dotnet",), "luarocks": ("luarocks",), "go": ("go",),
}


def available_managers() -> dict[str, list[str]]:
    return {ecosystem: [name for name in managers if shutil.which(name)]
            for ecosystem, managers in MANAGERS.items()}


HANDLERS = {}


def inspect_package(ecosystem: Ecosystem, operation: Operation, query: str, limit: int = 10) -> PackageResult:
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
        result.warnings.append(f"Metadata unavailable: {type(exc).__name__}; check package name, tool and configured source")
    result.truncated |= len(result.packages) > limit
    result.packages = result.packages[:limit]
    return result
