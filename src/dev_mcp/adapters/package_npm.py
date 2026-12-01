import shutil

from .package_common import dep, hit, link, obj, run, unsupported, validate


# Keep npm package behavior consistent across callers.
def npm_package(result):
    manager = "npm" if shutil.which("npm") else "pnpm"
    result.source = manager
    if result.operation == "search":
        if manager != "npm":
            unsupported(
                result, "pnpm does not implement registry keyword search; install npm for search"
            )
            return
        rows = obj(run(manager, "search", "--json", "--searchlimit=20", "--", result.query))
        for row in rows:
            hit(result, row.get("name"), row.get("version"), row.get("description"))
        return
    name = validate(result.query, exact=True)
    # Prevent npm from accepting Git, local file, URL or alias package specs.
    import re

    if not re.fullmatch(r"(?:@[\w.-]+/)?[\w.-]+", name):
        raise ValueError("Use an npm registry package name")
    data = obj(run(manager, "view", "--json", "--", name))
    if isinstance(data, list):
        data = data[-1]
    if result.operation == "dependencies":
        for field, kind in (
            ("dependencies", "runtime"),
            ("optionalDependencies", "optional"),
            ("peerDependencies", "peer"),
        ):
            for key, value in (data.get(field) or {}).items():
                dep(result, key, value, kind)
    else:
        link(result, "Homepage", data.get("homepage"))
        repo = data.get("repository")
        link(result, "Repository", repo.get("url") if isinstance(repo, dict) else repo)
        bugs = data.get("bugs")
        link(result, "Issues", bugs.get("url") if isinstance(bugs, dict) else bugs)
        link(result, "npm registry", "https://www.npmjs.com/package/" + name)
