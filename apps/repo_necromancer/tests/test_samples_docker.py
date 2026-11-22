"""The bundled samples against the real sandbox. Skipped when Docker or the image is missing."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from apps.repo_necromancer.pack import PACK
from apps.repo_necromancer.sandbox import docker_available
from apps.repo_necromancer.samples import generate
from core.models import RuleContext, Severity

pytestmark = pytest.mark.skipif(not docker_available(), reason="Docker or the sandbox image is not available")
SAMPLES = Path(generate.__file__).parent
CTX = RuleContext(now=datetime(2026, 3, 4, tzinfo=timezone.utc), history=[])
EXPECTED = {"planted_rounding": "x=-1.0", "planted_timezone": "x=0", "planted_empty_input": "x=''"}


@pytest.mark.parametrize("name, counterexample", sorted(EXPECTED.items()))
def test_each_planted_bug_is_found_with_its_smallest_counterexample(name, counterexample) -> None:
    claims = PACK.schema.model_validate_json((SAMPLES / f"{name}.json").read_text(encoding="utf-8"))
    (finding,) = PACK.post_verify(claims, CTX)
    assert finding.severity is Severity.error
    assert finding.evidence["counterexample"] == counterexample
