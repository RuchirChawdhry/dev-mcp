"""LuaRocks search and metadata for locally installed rocks."""

import re

from .package_common import dep, hit, link, partial, run


# Keep luarocks package behavior consistent across callers.
def luarocks_package(result):
    result.source = "luarocks"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", result.query):
        raise ValueError("Use a LuaRocks name or name fragment")
    if result.operation == "search":
        for row in run("luarocks", "search", "--porcelain", result.query).splitlines():
            fields = row.split("\t")
            if len(fields) >= 3 and fields[0] and fields[1]:
                hit(result, fields[0], fields[1])
        return
    text = run("luarocks", "show", "--porcelain", result.query)
    if result.operation == "dependencies":
        for row in text.splitlines():
            field, _, value = row.partition("\t")
            if field.lower() in {"dependency", "dependencies"} and value:
                name, _, constraint = value.partition(" ")
                dep(result, name, constraint or None)
        partial(
            result, "Installed rock metadata only; porcelain output differs by LuaRocks version"
        )
    else:
        for row in text.splitlines():
            field, _, value = row.partition("\t")
            if field.lower() in {"homepage", "repository", "documentation"}:
                link(result, field, value)
        if not result.links:
            partial(result, "Installed rock has no recognized documentation URL")
