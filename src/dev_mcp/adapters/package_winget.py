"""WinGet metadata; never accept agreements or install packages."""

import re

from .package_common import dep, hit, link, partial, run

ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


# Keep winget package behavior consistent across callers.
def winget_package(result):
    result.source = "winget (configured sources)"
    if result.operation == "search":
        text = ANSI.sub(
            "", run("winget", "search", "--query", result.query, "--disable-interactivity")
        )
        lines = text.splitlines()
        for i, line in enumerate(lines):
            header = re.search(r"\bName\s+Id\s+Version\b", line)
            if not header:
                continue
            id_start = line.index("Id")
            version_start = line.index("Version")
            for row in lines[i + 2 :]:
                name = row[id_start:version_start].strip()
                version = row[version_start:].split()
                if re.fullmatch(r"[\w.-]+", name) and version:
                    hit(result, name, version[0], row[:id_start].strip())
            return
        partial(result, "WinGet output has no recognized English search table")
        return
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", result.query):
        raise ValueError("Use an exact WinGet package ID")
    text = ANSI.sub(
        "", run("winget", "show", "--id", result.query, "--exact", "--disable-interactivity")
    )
    if result.operation == "documentation":
        for line in text.splitlines():
            name, sep, value = line.strip().partition(": ")
            if sep and name in {
                "Publisher Url",
                "Package Url",
                "Homepage",
                "Documentation",
                "Publisher Support Url",
            }:
                link(result, name, value.strip())
        if not result.links:
            partial(result, "No recognized documentation URLs in WinGet output")
    else:
        in_dependencies = False
        for line in text.splitlines():
            if line.strip() == "Package Dependencies:":
                in_dependencies = True
                continue
            if not in_dependencies:
                continue
            match = re.fullmatch(r"\s+([A-Za-z0-9][A-Za-z0-9_.-]+)(?:\s+\[([^\]]+)\])?\s*", line)
            if not match:
                in_dependencies = False
                continue
            dep(result, match[1], match[2])
        partial(
            result,
            "Best-effort English manifest output; Windows features and architecture-specific requirements may be omitted",
        )
