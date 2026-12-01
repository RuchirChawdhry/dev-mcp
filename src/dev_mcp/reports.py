"""Bounded, read-only CTRF and JUnit test-report inspection."""

import json
import os
from pathlib import Path
from xml.etree import ElementTree

from .config import load_project
from .discovery import SKIP
from .execution import redact
from .models import Project, TestFailure, TestReport, TestResults

MAX_REPORT_BYTES = 10 * 1024 * 1024
MAX_FAILURES = 50


# Keep clean behavior consistent across callers.
def clean(value, limit: int = 2000) -> str:
    return redact(str(value or ""))[:limit]


# Keep safe line behavior consistent across callers.
def safe_line(value) -> int | None:
    try:
        line = int(value)
        return line if line > 0 else None
    except (ValueError, TypeError):
        return None


# Read report in a single reusable operation.
def read_report(path: Path) -> bytes:
    if path.stat().st_size > MAX_REPORT_BYTES:
        raise ValueError("Report exceeds size limit")
    return path.read_bytes()


# Parse ctrf in a single reusable operation.
def parse_ctrf(path: Path, relative: str) -> TestReport:
    data = json.loads(read_report(path))
    tests = data["results"]["tests"]
    if not isinstance(tests, list):
        raise ValueError("CTRF results.tests must be a list")
    counts = {"passed": 0, "failed": 0, "skipped": 0, "other": 0}
    failures = []
    for test in tests:
        status = test.get("status")
        category = status if status in ("passed", "failed", "skipped") else "other"
        counts[category] += 1
        if status == "failed" and len(failures) < MAX_FAILURES:
            failures.append(
                TestFailure(
                    name=clean(test.get("name"), 500),
                    suite=clean(test.get("suite"), 500) or None,
                    file=clean(test.get("filePath"), 500) or None,
                    line=safe_line(test.get("line")),
                    message=clean(test.get("message")),
                    trace=clean(test.get("trace"), 4000),
                )
            )
    return TestReport(
        path=relative,
        format="ctrf",
        modified_at=path.stat().st_mtime,
        total=len(tests),
        failures=failures,
        **counts,
    )


# Parse junit in a single reusable operation.
def parse_junit(path: Path, relative: str) -> TestReport:
    raw = read_report(path)
    # Do not expand DTDs or entities. Only conventional UTF-8/ASCII reports are supported.
    if b"\x00" in raw or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("Unsupported JUnit encoding or DTD")
    root = ElementTree.fromstring(raw)
    if root.tag not in ("testsuite", "testsuites"):
        raise ValueError("Not a JUnit test report")
    counts = {"passed": 0, "failed": 0, "skipped": 0, "other": 0}
    failures = []
    cases = list(root.iter("testcase"))
    for case in cases:
        failure = case.find("failure")
        error = case.find("error")
        problem = failure if failure is not None else error
        if problem is not None:
            counts["failed"] += 1
            if len(failures) < MAX_FAILURES:
                failures.append(
                    TestFailure(
                        name=clean(case.get("name"), 500),
                        suite=clean(case.get("classname"), 500) or None,
                        file=clean(case.get("file"), 500) or None,
                        line=safe_line(case.get("line")),
                        message=clean(problem.get("message")),
                        trace=clean("".join(problem.itertext()), 4000),
                        status="failed" if failure is not None else "error",
                    )
                )
        elif case.find("skipped") is not None:
            counts["skipped"] += 1
        else:
            counts["passed"] += 1
    return TestReport(
        path=relative,
        format="junit",
        modified_at=path.stat().st_mtime,
        total=len(cases),
        failures=failures,
        **counts,
    )


DEFAULT_REPORTS = (
    "report.json",
    "ctrf/ctrf-report.json",
    "ctrf-report.json",
    "reports/ctrf.json",
    "junit.xml",
    "backend.xml",
    "reports/junit.xml",
    "test-results/junit.xml",
    "frontend/browser.xml",
    "frontend/junit.xml",
    "frontend/test-results/junit.xml",
)


# Guard results against regressions.
def test_results(project: Project) -> TestResults:
    config = load_project(project.root)
    result = TestResults(project_id=project.id)
    paths = config.test_reports or list(DEFAULT_REPORTS)
    if len(paths) > 50:
        result.warnings.append("Report discovery limited to 50 paths")
    seen = set()
    for value in paths[:50]:
        path = (project.root / value).resolve()
        if not path.is_relative_to(project.root):
            result.warnings.append("Skipped report outside project root")
            continue
        if path in seen:
            continue
        seen.add(path)
        if not path.is_file():
            if config.test_reports:
                result.warnings.append(f"Missing configured report: {value}")
            continue
        relative = path.relative_to(project.root).as_posix()
        try:
            if path.suffix.lower() == ".json":
                report = parse_ctrf(path, relative)
            elif path.suffix.lower() == ".xml":
                report = parse_junit(path, relative)
            else:
                raise ValueError("Report must be JSON or XML")
            result.reports.append(report)
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            ElementTree.ParseError,
        ) as exc:
            result.warnings.append(f"Cannot inspect {relative}: {type(exc).__name__}")
    result.reports.sort(key=lambda item: item.modified_at, reverse=True)
    mark_freshness(project, result)
    return result


SOURCE_EXTENSIONS = {
    ".py",
    ".pyi",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".svelte",
    ".vue",
    ".c",
    ".cpp",
    ".cc",
    ".h",
    ".hpp",
    ".rs",
    ".go",
    ".kt",
    ".kts",
    ".java",
    ".cs",
    ".toml",
    ".yml",
    ".yaml",
    ".json",
    ".html",
    ".css",
    ".scss",
    ".sql",
    ".cmake",
}
SKIP_REPORT_SCAN = SKIP | {
    "reports",
    "test-results",
    "playwright-report",
    "coverage",
    "ctrf",
    "screenshots",
}
MAX_SCAN_ENTRIES = 10000


# Keep mark freshness behavior consistent across callers.
def mark_freshness(project: Project, results: TestResults) -> None:
    if not results.reports:
        return
    report_paths = {(project.root / report.path).resolve() for report in results.reports}
    sources: list[tuple[float, str]] = []
    entries = 0
    incomplete = False

    # Scan error in a single reusable operation.
    def scan_error(exc):
        nonlocal incomplete
        incomplete = True

    for directory, dirs, files in os.walk(project.root, followlinks=False, onerror=scan_error):
        base = Path(directory)
        entries += len(dirs) + len(files)
        if entries > MAX_SCAN_ENTRIES:
            incomplete = True
            break
        dirs[:] = sorted(
            name
            for name in dirs
            if name not in SKIP_REPORT_SCAN
            and not name.startswith(".")
            and not (base / name).is_symlink()
            and not getattr(base / name, "is_junction", lambda: False)()
        )
        for name in files:
            path = base / name
            if path.suffix.lower() not in SOURCE_EXTENSIONS and name != "CMakeLists.txt":
                continue
            if (
                path.is_symlink()
                or path in report_paths
                or name
                in {
                    "benchmarks.json",
                    "coverage.json",
                    "report.json",
                    "package-lock.json",
                }
            ):
                continue
            try:
                sources.append((path.stat().st_mtime, path.relative_to(project.root).as_posix()))
            except OSError:
                incomplete = True
    sources.sort(reverse=True)
    for report in results.reports:
        newer = [name for modified, name in sources if modified > report.modified_at]
        report.newer_sources = newer[:20]
        report.freshness = (
            "stale" if newer else ("unknown" if incomplete or not sources else "fresh")
        )
    if incomplete:
        results.warnings.append("Source scan incomplete; freshness may be unknown")
