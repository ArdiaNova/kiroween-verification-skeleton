from decimal import Decimal

import pytest

from core.edits import apply_changes
from core.errors import StageError

CLAIMS = {"store": "Cafe", "total": "12.50", "items": [{"name": "tea", "price": "3.00"}]}


def test_sets_top_level_and_nested_values_and_reports_old_and_new() -> None:
    edited, applied = apply_changes(CLAIMS, {"total": "13.00", "items.0.price": "4.00"})
    assert edited["total"] == "13.00" and edited["items"][0]["price"] == "4.00"
    assert applied == [("total", "12.50", "13.00"), ("items.0.price", "3.00", "4.00")]


def test_the_input_is_not_modified() -> None:
    apply_changes(CLAIMS, {"items.0.name": "coffee"})
    assert CLAIMS["items"][0]["name"] == "tea"


def test_values_are_converted_to_json_mode() -> None:
    edited, applied = apply_changes(CLAIMS, {"total": Decimal("7.50")})
    assert edited["total"] == "7.50" and applied == [("total", "12.50", "7.50")]


def test_unchanged_values_are_not_reported() -> None:
    _, applied = apply_changes(CLAIMS, {"total": "12.50"})
    assert applied == []


def test_a_new_key_can_be_added_on_the_last_part_only() -> None:
    edited, applied = apply_changes(CLAIMS, {"note": "paid"})
    assert edited["note"] == "paid" and applied == [("note", None, "paid")]


@pytest.mark.parametrize(
    "path", ["", ".", "total.", ".total", "a..b", "nope.x", "items.5.name", "items.x.name",
             "items.-1.name", "store.first", "items.5", "items.x", 3, None],
)
def test_bad_paths_raise_stage_error_edit(path) -> None:
    with pytest.raises(StageError) as err:
        apply_changes(CLAIMS, {path: "x"})
    assert err.value.stage == "edit"


def test_a_value_that_cannot_be_json_raises_stage_error_edit() -> None:
    with pytest.raises(StageError, match="cannot be stored as JSON") as err:
        apply_changes(CLAIMS, {"total": object()})
    assert err.value.stage == "edit"
