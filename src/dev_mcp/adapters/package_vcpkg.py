"""Search the installed vcpkg ports catalog; inspect local port manifests."""

import os
import re
import shutil
from pathlib import Path

from .package_common import dep, hit, link, obj, partial, run


# Keep vcpkg package behavior consistent across callers.
def vcpkg_package(result):
    result.source = "vcpkg local ports"
    if result.operation == "search":
        for row in run("vcpkg", "search", result.query).splitlines():
            match = re.match(r"^([a-z0-9][a-z0-9-]+)\s+(\S+)\s+(.*)$", row)
            if match:
                hit(result, *match.groups())
        return
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", result.query):
        raise ValueError("Use a literal vcpkg port name")
    exe = shutil.which("vcpkg")
    roots = [Path(os.environ["VCPKG_ROOT"])] if os.environ.get("VCPKG_ROOT") else []
    if exe:
        roots.append(Path(exe).resolve().parent)
    manifest = next(
        (
            root / "ports" / result.query / "vcpkg.json"
            for root in roots
            if (root / "ports" / result.query / "vcpkg.json").is_file()
        ),
        None,
    )
    if manifest is None:
        partial(
            result,
            "Local vcpkg port manifest unavailable; set VCPKG_ROOT. Registry resolution is not performed.",
        )
        return
    with manifest.open("rb") as stream:
        raw = stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError("Port manifest too large")
    data = obj(raw.decode("utf-8-sig"))
    if result.operation == "dependencies":
        for item in data.get("dependencies", []):
            if isinstance(item, str):
                dep(result, item)
            elif isinstance(item, dict):
                constraint = item.get("version>=")
                platform = item.get("platform")
                detail = "; ".join(
                    part
                    for part in (
                        f">={constraint}" if constraint else "",
                        f"platform={platform}" if platform else "",
                    )
                    if part
                )
                dep(
                    result,
                    item.get("name"),
                    detail or None,
                    "host" if item.get("host") else "runtime",
                )
        result.warnings.append(
            "Default port dependencies only; feature dependencies are not resolved."
        )
    else:
        link(result, "Homepage", data.get("homepage"))
        link(result, "Documentation", data.get("documentation"))
