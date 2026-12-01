"""Exact Go module metadata; no source installation or dependency resolution."""

import re
from pathlib import Path

from .package_common import dep, hit, link, obj, partial, run, unsupported


# Keep go package behavior consistent across callers.
def go_package(result):
    result.source = "go list -m (configured module proxy)"
    if (
        not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.~/-]+", result.query)
        or "/" not in result.query
        or "." not in result.query.split("/")[0]
    ):
        unsupported(result, "Go has no native keyword search; use an exact public module path")
        return
    if any(part in {".", "..", ""} for part in result.query.split("/")):
        raise ValueError("Invalid module path")
    data = obj(run("go", "list", "-m", "-json", result.query + "@latest"))
    name = data.get("Path")
    if name != result.query:
        raise ValueError("Unexpected module identity")
    if result.operation == "search":
        hit(result, name, data.get("Version"))
        partial(result, "Exact module lookup, not keyword search")
    elif result.operation == "documentation":
        link(result, "Go package documentation", "https://pkg.go.dev/" + name)
    else:
        mod = data.get("GoMod")
        if not isinstance(mod, str) or not Path(mod).is_file():
            partial(
                result, "No cached module metadata available; no source archive download attempted"
            )
            return
        manifest = obj(run("go", "mod", "edit", "-json", mod))
        for row in manifest.get("Require") or []:
            dep(
                result,
                row.get("Path"),
                row.get("Version"),
                "indirect" if row.get("Indirect") else "runtime",
            )
        result.warnings.append("Declared go.mod requirements, not the resolved module graph")
