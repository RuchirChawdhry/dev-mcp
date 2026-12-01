"""NuGet discovery through the installed .NET SDK."""

import re

from .package_common import hit, link, obj, partial, run, unsupported


# Keep dotnet package behavior consistent across callers.
def dotnet_package(result):
    result.source = "dotnet package search (configured NuGet sources)"
    if result.operation == "dependencies":
        unsupported(
            result,
            "dotnet package search does not report direct package dependencies; package restore is not performed",
        )
        return
    args = ["package", "search", result.query, "--format", "json", "--take", "20"]
    if result.operation == "documentation":
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", result.query):
            raise ValueError("Use an exact NuGet package ID")
        args.append("--exact-match")
    data = obj(run("dotnet", *args))
    for source in data.get("searchResult", []):
        for row in source.get("packages", []):
            name = row.get("id")
            if result.operation == "search":
                hit(
                    result,
                    name,
                    row.get("latestVersion") or row.get("version"),
                    row.get("description"),
                )
            elif isinstance(name, str) and name.casefold() == result.query.casefold():
                link(result, "Project URL", row.get("projectUrl"))
                if "nuget.org" in str(source.get("sourceName", "")).lower():
                    link(result, "NuGet registry", "https://www.nuget.org/packages/" + name)
    if result.operation == "documentation" and not result.links:
        partial(result, "No project documentation URL exposed by the configured source")
