from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from core import pack as pack_module
from core.errors import PackError
from core.models import RuleContext, Severity
from core.pack import DomainPack, get, register
from packs._template.pack import PACK
from packs._template.rules import amount_not_negative
from packs._template.schema import TemplateClaims

CTX = RuleContext(now=datetime(2026, 1, 1, tzinfo=timezone.utc), history=[])


@pytest.fixture(autouse=True)
def clean_registry():
    saved = dict(pack_module._registry)
    pack_module._registry.clear()
    yield
    pack_module._registry.clear()
    pack_module._registry.update(saved)


def test_template_pack_registers_and_is_found_by_name() -> None:
    register(PACK)
    assert get("template") is PACK
    assert PACK.schema is TemplateClaims and PACK.rules and PACK.prompt.strip()


def test_complete_pack_registers() -> None:
    register(replace(PACK, name="other"))
    assert get("other").name == "other"


@pytest.mark.parametrize(
    "part,empty",
    [
        ("schema", None),
        ("prompt", ""),
        ("prompt", "   \n"),
        ("prompt_version", ""),
        ("prompt_version", "  "),
        ("rules", None),
        ("theme", None),
    ],
)
def test_missing_part_is_refused_and_named(part: str, empty: object) -> None:
    broken: DomainPack = replace(PACK, **{part: empty})
    with pytest.raises(PackError, match=f"^missing part: {part}$"):
        register(broken)
    with pytest.raises(PackError):
        get(broken.name)  # nothing was registered


def test_empty_rules_list_is_valid() -> None:
    register(replace(PACK, name="no_rules", rules=[]))
    assert get("no_rules").rules == []


def test_missing_name_is_refused() -> None:
    with pytest.raises(PackError, match="^missing part: name$"):
        register(replace(PACK, name=" "))


def test_unknown_pack_raises() -> None:
    with pytest.raises(PackError, match="unknown pack"):
        get("nope")


def test_register_same_name_replaces() -> None:
    register(PACK)
    newer = replace(PACK, prompt_version="template-v2")
    register(newer)
    assert get("template").prompt_version == "template-v2"


def test_post_verify_is_optional() -> None:
    assert PACK.post_verify is None


def test_template_rule_example() -> None:
    assert amount_not_negative(TemplateClaims(title="t", amount=Decimal("1")), CTX) == []
    (finding,) = amount_not_negative(TemplateClaims(title="t", amount=Decimal("-1")), CTX)
    assert finding.severity is Severity.error and finding.evidence == {"amount": Decimal("-1")}


@given(st.decimals(allow_nan=False, allow_infinity=False, places=2, min_value=-10**9, max_value=10**9))
def test_template_rule_property(amount: Decimal) -> None:
    findings = amount_not_negative(TemplateClaims(title="t", amount=amount), CTX)
    assert bool(findings) == (amount < 0)
