"""Scoop search and JSON manifests from configured local buckets."""

import re

from .package_common import dep, hit, link, obj, partial, run


# Keep scoop package behavior consistent across callers.
def scoop_package(result):
    result.source = "scoop (configured buckets)"
    if result.operation == "search":
        text = run("scoop", "search", result.query)
        # Scoop's PowerShell table varies with console width. Only consume rows
        # following the recognized Name/Version/Source heading.
        table = False
        for row in text.splitlines():
            if re.search(r"\bName\s+Version\s+Source\b", row):
                table = True
                continue
            if not table:
                continue
            fields = row.split()
            if (
                len(fields) >= 3
                and re.fullmatch(r"[\w.-]+", fields[0])
                and not fields[0].startswith("-")
            ):
                hit(result, fields[2] + "/" + fields[0], fields[1])
        if not table:
            partial(result, "No recognized Scoop search table; console output varies by version")
        return
    if not re.fullmatch(r"(?:[\w.-]+/)?[\w.-]+", result.query):
        raise ValueError("Use an exact Scoop package or bucket/package name")
    data = obj(run("scoop", "cat", result.query))
    if result.operation == "dependencies":
        for field, kind in (("depends", "runtime"), ("suggest", "optional")):
            values = data.get(field) or []
            if isinstance(values, dict):
                values = list(values.values())
            if isinstance(values, str):
                values = [values]
            for item in values:
                for name in item if isinstance(item, list) else [item]:
                    if isinstance(name, str):
                        dep(result, name, kind=kind)
        result.warnings.append(
            "Default manifest only; architecture-specific overrides are not resolved"
        )
    else:
        link(result, "Homepage", data.get("homepage"))
        if not result.links:
            partial(result, "No homepage in Scoop manifest")
