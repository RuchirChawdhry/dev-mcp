"""Inspect installed pkg-config metadata."""

import re

from .package_common import dep, hit, link, partial, run


# Keep pkgconfig package behavior consistent across callers.
def pkgconfig_package(result):
    result.source = "pkg-config (installed .pc files)"
    if result.operation == "search":
        query = result.query.casefold()
        for row in run("pkg-config", "--list-all").splitlines():
            name, _, description = row.strip().partition(" ")
            if query in row.casefold():
                hit(result, name, description=description)
        return
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]*", result.query):
        raise ValueError("Use a literal pkg-config module")
    if result.operation == "dependencies":
        for flag, kind in (
            ("--print-requires", "runtime"),
            ("--print-requires-private", "private"),
        ):
            for row in run("pkg-config", flag, result.query).splitlines():
                name, _, constraint = row.strip().partition(" ")
                if name:
                    dep(result, name, constraint or None, kind)
    else:
        link(result, "Declared URL", run("pkg-config", "--variable=url", result.query).strip())
        if not result.links:
            partial(result, "The installed .pc file does not expose a URL variable")
