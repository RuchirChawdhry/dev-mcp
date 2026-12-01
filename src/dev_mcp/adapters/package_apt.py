"""APT metadata from the existing local package cache."""

import re

from .package_common import dep, hit, link, partial, run


# Keep apt package behavior consistent across callers.
def apt_package(result):
    result.source = "apt-cache (local package index)"
    if result.operation == "search":
        # apt-cache interprets regex patterns; make the user's query literal.
        for row in run("apt-cache", "search", re.escape(result.query)).splitlines():
            name, separator, description = row.partition(" - ")
            if separator:
                hit(result, name, description=description)
        return
    if not re.fullmatch(r"[a-z0-9][a-z0-9+.-]*(?::[a-z0-9-]+)?", result.query):
        raise ValueError("Use an APT package name")
    text = run("apt-cache", "show", result.query)
    paragraphs = text.split("\n\n")
    fields = {}
    for paragraph in paragraphs:
        current = dict(
            line.split(": ", 1)
            for line in paragraph.splitlines()
            if ": " in line and not line.startswith(" ")
        )
        if current.get("Package") == result.query.split(":")[0]:
            fields = current
            break
    if not fields:
        partial(result, "No matching package metadata in local APT cache")
        return
    if result.operation == "dependencies":
        for field in ("Pre-Depends", "Depends", "Recommends", "Suggests"):
            for value in fields.get(field, "").split(","):
                value = value.strip()
                if value:
                    name, _, constraint = value.partition(" ")
                    dep(result, name, constraint or None, field.lower())
        result.warnings.append(
            "APT alternatives are preserved in constraint text; no resolver was run."
        )
    else:
        link(result, "Homepage", fields.get("Homepage"))
        if not result.links:
            partial(result, "No homepage declared in APT metadata")
