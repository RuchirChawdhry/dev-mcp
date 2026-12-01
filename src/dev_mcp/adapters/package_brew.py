"""Homebrew formula inspection on Linux and macOS using the same CLI."""

import re

from .package_common import dep, hit, link, obj, partial, run


# Keep brew package behavior consistent across callers.
def brew_package(result):
    result.source = "brew (formulae, Linux and macOS)"
    if result.operation == "search":
        # Formula names only; do not search casks or external package managers.
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@+-]*", result.query):
            partial(result, "Homebrew formula search accepts a literal name fragment")
            return
        for row in run("brew", "search", "--formulae", result.query).splitlines():
            for name in row.split():
                if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@+-]*", name):
                    hit(result, name)
        return
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@+-]*", result.query):
        raise ValueError("Use an exact formula name (core formulae only)")
    data = obj(run("brew", "info", "--json=v2", "--formula", result.query))
    formulae = data.get("formulae", [])
    if len(formulae) != 1:
        partial(result, "Formula not uniquely identified")
        return
    formula = formulae[0]
    if result.operation == "dependencies":
        for field, kind in (
            ("dependencies", "runtime"),
            ("build_dependencies", "build"),
            ("recommended_dependencies", "recommended"),
            ("optional_dependencies", "optional"),
            ("test_dependencies", "test"),
        ):
            for name in formula.get(field) or []:
                dep(result, name, kind=kind)
        result.warnings.append(
            "Formula metadata for the current Homebrew environment; no resolver or installation"
        )
    else:
        link(result, "Homepage", formula.get("homepage"))
        if formula.get("tap") == "homebrew/core":
            link(result, "Homebrew formula", "https://formulae.brew.sh/formula/" + result.query)
