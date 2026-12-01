"""Typed, read-only Copier intelligence."""

from typing import Literal

from pydantic import Field

from .adapter_models import AdapterResult
from .models import Model


class Provenance(AdapterResult):
    kind: Literal["generated", "template", "unknown"]
    answers_file: str | None = None
    source: str | None = None
    recorded_ref: str | None = None
    local_template: str | None = None
    config_file: str | None = None
