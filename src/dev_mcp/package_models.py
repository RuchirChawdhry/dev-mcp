"""Compact package metadata shared by CLI and MCP."""

from typing import Literal

from pydantic import Field

from .models import Model

Ecosystem = Literal[
    "python",
    "npm",
    "apt",
    "vcpkg",
    "conan",
    "pkg-config",
    "winget",
    "scoop",
    "brew",
    "dotnet",
    "luarocks",
    "go",
]
Operation = Literal["search", "dependencies", "documentation"]


class PackageHit(Model):
    name: str
    version: str | None = None
    description: str | None = None


class PackageDependency(Model):
    name: str
    constraint: str | None = None
    kind: str = "runtime"


class PackageLink(Model):
    label: str
    url: str


class PackageResult(Model):
    ecosystem: Ecosystem
    operation: Operation
    query: str
    source: str
    status: Literal["ok", "partial", "unsupported", "unavailable", "error"] = "ok"
    packages: list[PackageHit] = Field(default_factory=list)
    dependencies: list[PackageDependency] = Field(default_factory=list)
    links: list[PackageLink] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    truncated: bool = False
