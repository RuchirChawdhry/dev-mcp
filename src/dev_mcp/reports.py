"""Bounded, read-only CTRF and JUnit test-report inspection."""

import json
from pathlib import Path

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
