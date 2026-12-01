"""Bounded, read-only CTRF and JUnit test-report inspection."""

import json
from pathlib import Path
from xml.etree import ElementTree

from .execution import redact
from .models import TestFailure, TestReport

MAX_REPORT_BYTES = 10 * 1024 * 1024
MAX_FAILURES = 50


def clean(value, limit: int = 2000) -> str:
    return redact(str(value or ""))[:limit]


def safe_line(value) -> int | None:
    try:
        line = int(value)
        return line if line > 0 else None
    except (ValueError, TypeError):
        return None


def read_report(path: Path) -> bytes:
    if path.stat().st_size > MAX_REPORT_BYTES:
        raise ValueError("Report exceeds size limit")
    return path.read_bytes()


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
            failures.append(TestFailure(name=clean(test.get("name"), 500),
                suite=clean(test.get("suite"), 500) or None, file=clean(test.get("filePath"), 500) or None,
                line=safe_line(test.get("line")), message=clean(test.get("message")),
                trace=clean(test.get("trace"), 4000)))
    return TestReport(path=relative, format="ctrf", modified_at=path.stat().st_mtime,
        total=len(tests), failures=failures, **counts)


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
                failures.append(TestFailure(name=clean(case.get("name"), 500),
                    suite=clean(case.get("classname"), 500) or None,
                    file=clean(case.get("file"), 500) or None, line=safe_line(case.get("line")),
                    message=clean(problem.get("message")), trace=clean("".join(problem.itertext()), 4000),
                    status="failed" if failure is not None else "error"))
        elif case.find("skipped") is not None:
            counts["skipped"] += 1
        else:
            counts["passed"] += 1
    return TestReport(path=relative, format="junit", modified_at=path.stat().st_mtime,
        total=len(cases), failures=failures, **counts)
