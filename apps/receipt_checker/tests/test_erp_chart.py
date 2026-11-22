"""Tests for chart_geometry (ERP dashboard task 2.4)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.receipt_checker.erp.products import CHART_PADDING, MovementPoint, chart_geometry

T0 = datetime(2025, 1, 1, tzinfo=timezone.utc)
PAD = CHART_PADDING


def point(days: int, price: str, seconds: int = 0) -> MovementPoint:
    return MovementPoint(
        when=T0 + timedelta(days=days, seconds=seconds),
        estimated_when=False,
        quantity=Decimal("1"),
        unit_price=Decimal(price),
        store="S",
        record_id=f"r{days}",
    )


def test_empty_returns_none() -> None:
    assert chart_geometry([]) is None


def test_one_point_is_centred() -> None:
    chart = chart_geometry([point(0, "100")], 320, 160)
    assert chart is not None
    assert [(p.x, p.y) for p in chart.points] == [(160, 80)]
    assert chart.price_min == chart.price_max == Decimal("100")


def test_equal_prices_use_centre_y_and_spread_x() -> None:
    chart = chart_geometry([point(0, "5"), point(10, "5")], 320, 160)
    assert chart is not None
    assert [(p.x, p.y) for p in chart.points] == [(PAD, 80), (320 - PAD, 80)]


def test_equal_dates_use_centre_x() -> None:
    chart = chart_geometry([point(0, "5"), point(0, "9")], 320, 160)
    assert chart is not None
    assert [p.x for p in chart.points] == [160, 160]
    assert chart.points[1].y < chart.points[0].y


def test_rising_price_moves_up_and_right() -> None:
    chart = chart_geometry([point(0, "10"), point(7, "20"), point(14, "30")], 320, 160)
    assert chart is not None
    assert [(p.x, p.y) for p in chart.points] == [(24, 136), (160, 80), (296, 24)]
    assert (chart.first_when, chart.last_when) == (T0, T0 + timedelta(days=14))
    assert (chart.price_min, chart.price_max) == (Decimal("10"), Decimal("30"))


def test_too_small_viewbox_is_rejected() -> None:
    with pytest.raises(ValueError):
        chart_geometry([point(0, "1")], 2 * PAD, 160)


@st.composite
def movements(draw: st.DrawFn) -> list[MovementPoint]:
    data = draw(
        st.lists(
            st.tuples(
                st.integers(0, 5000),
                st.decimals(min_value=0, max_value=10_000_000, places=2),
            ),
            min_size=1,
            max_size=30,
        )
    )
    return [point(0, str(price), seconds=s) for s, price in sorted(data, key=lambda t: t[0])]


@settings(max_examples=200, deadline=None)
@given(
    pts=movements(),
    width=st.integers(2 * PAD + 1, 1000),
    height=st.integers(2 * PAD + 1, 1000),
)
def test_chart_geometry_property(pts: list[MovementPoint], width: int, height: int) -> None:
    """Feature: erp-dashboard, Property 9: Chart geometry stays inside the viewBox and preserves order.

    **Validates: Requirements 4.3, 4.4, 4.5**
    """
    chart = chart_geometry(pts, width, height)
    assert chart is not None
    assert len(chart.points) == len(pts)
    xs = [p.x for p in chart.points]
    for cp in chart.points:
        assert isinstance(cp.x, int) and isinstance(cp.y, int)
        assert 0 <= cp.x <= width and 0 <= cp.y <= height
    assert xs == sorted(xs)
    for a in chart.points:
        for b in chart.points:
            if a.price > b.price:
                assert a.y <= b.y
    if len({p.when for p in pts}) == 1:
        assert set(xs) == {PAD + (width - 2 * PAD + 1) // 2}
    if len({p.unit_price for p in pts}) == 1:
        assert {p.y for p in chart.points} == {height - PAD - (height - 2 * PAD + 1) // 2}
