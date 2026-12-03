import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import BaseModel, ValidationError
from typing import Annotated

from core.bounds import at_most


class Box(BaseModel):
    text: Annotated[str, at_most(5, "characters")]


def test_a_value_over_the_limit_is_refused_with_a_message() -> None:
    with pytest.raises(ValidationError, match="At most 5 characters."):
        Box(text="123456")
    assert "maxLength" not in str(Box.model_json_schema())


@given(st.text(max_size=12))
def test_the_limit_is_exactly_the_length(text: str) -> None:
    if len(text) <= 5:
        assert Box(text=text).text == text
    else:
        with pytest.raises(ValidationError):
            Box(text=text)
