"""Conan 2 recipe discovery without downloading or evaluating recipes."""

import re

from .package_common import hit, obj, run, unsupported


# Keep conan package behavior consistent across callers.
def conan_package(result):
    result.source = "conan search (configured remotes)"
    if result.operation != "search":
        unsupported(
            result,
            "Conan dependencies and documentation require recipe inspection; no recipe is downloaded or executed",
        )
        return
    if not re.fullmatch(r"[a-zA-Z0-9_.+-]+", result.query):
        unsupported(result, "Use a literal Conan recipe name or name fragment")
        return
    data = obj(run("conan", "search", f"*{result.query}*", "--format=json"))
    seen = set()
    for remote, rows in data.items():
        if remote == "error" or not isinstance(rows, dict):
            continue
        for reference in rows:
            name, separator, version = reference.partition("/")
            if separator and reference not in seen:
                seen.add(reference)
                hit(result, name, version.split("@")[0])
