"""Apply user edits to a claims dict. Generic: no domain knowledge.

A field path is dotted keys and list indexes, for example "total" or
"items.0.unit_price". Every part but the last must already exist. The last part
may add a new key to a dict, so optional fields can be filled in. The schema
decides afterwards whether the result is valid.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

from pydantic_core import to_jsonable_python

from core.errors import StageError

Applied = tuple[str, Any, Any]  # (field_path, old, new), values in JSON mode


def apply_changes(
    claims: dict[str, Any], changes: Mapping[str, Any]
) -> tuple[dict[str, Any], list[Applied]]:
    """Return an edited deep copy and the changes that really changed a value."""
    edited = copy.deepcopy(claims)
    applied: list[Applied] = []
    for path, value in changes.items():
        container, key = _locate(edited, path)
        old = container.get(key) if isinstance(container, dict) else container[key]
        new = _to_json(path, value)
        container[key] = new
        if old != new:
            applied.append((path, old, new))
    return edited, applied


def _to_json(path: str, value: Any) -> Any:
    try:
        return to_jsonable_python(value)
    except Exception as exc:
        raise StageError("edit", f"The value for {path} cannot be stored as JSON.") from exc


def _locate(root: Any, path: Any) -> tuple[Any, str | int]:
    parts = path.split(".") if isinstance(path, str) else []
    if not parts or "" in parts:
        raise StageError("edit", f"Invalid field path: {path!r}.")
    node = root
    for part in parts[:-1]:
        node = node[_key(node, part, path, must_exist=True)]
    return node, _key(node, parts[-1], path, must_exist=False)


def _key(node: Any, part: str, path: str, *, must_exist: bool) -> str | int:
    if isinstance(node, dict):
        if must_exist and part not in node:
            raise StageError("edit", f"Unknown field: {path}")
        return part
    if isinstance(node, list) and part.isdecimal() and int(part) < len(node):
        return int(part)
    raise StageError("edit", f"Unknown field: {path}")
