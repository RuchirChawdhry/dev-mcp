"""PyPI published metadata. pip search is no longer supported by PyPI."""

import json
import re
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import urlopen

from packaging.requirements import InvalidRequirement, Requirement

from .package_common import MAX_OUTPUT, dep, hit, link, partial, unsupported


# Keep pypi metadata behavior consistent across callers.
def pypi_metadata(name: str):
    # Fixed official origin; never follow package-supplied URLs.
    with urlopen("https://pypi.org/pypi/" + quote(name, safe="") + "/json", timeout=12) as response:
        data = response.read(MAX_OUTPUT + 1)
    if len(data) > MAX_OUTPUT:
        raise ValueError("PyPI metadata exceeded limit")
    return json.loads(data)["info"]


# Keep python package behavior consistent across callers.
def python_package(result):
    result.source = "PyPI JSON API (published latest release)"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", result.query):
        unsupported(result, "PyPI does not expose keyword search; use an exact distribution name")
        return
    try:
        info = pypi_metadata(result.query)
    except HTTPError as exc:
        if exc.code == 404 and result.operation == "search":
            partial(result, "No exact PyPI name found; keyword search is unavailable")
            return
        raise
    if result.operation == "search":
        hit(result, info["name"], info.get("version"), info.get("summary"))
        partial(result, "Exact-name lookup only; PyPI disabled pip search")
    elif result.operation == "dependencies":
        for raw in info.get("requires_dist") or []:
            try:
                req = Requirement(raw)
                constraint = str(req.specifier) + (f"; {req.marker}" if req.marker else "")
                dep(result, req.name, constraint or None)
            except InvalidRequirement:
                partial(result, "Some dependency declarations could not be parsed")
    else:
        for label, value in (info.get("project_urls") or {}).items():
            link(result, label, value)
        link(result, "Documentation", info.get("docs_url"))
        link(result, "Homepage", info.get("home_page"))
        link(result, "PyPI", info.get("package_url"))
