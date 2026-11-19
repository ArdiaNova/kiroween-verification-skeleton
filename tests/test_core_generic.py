"""The Core must stay generic: no domain words and no imports from apps or packs.

Domain logic lives in apps/ and packs/. This test scans every .py file under core/.
"""

import ast
import re
from pathlib import Path

import pytest

import core

CORE_DIR = Path(core.__file__).parent
ROOT = CORE_DIR.parent

# Word-boundary patterns, case-insensitive. "reports" must not match "repo".
# Underscore counts as a word character, so the repo_necromancer spellings are
# listed on their own. Plurals of receipt and invoice are included.
FORBIDDEN_WORDS = {
    "receipt": r"\breceipts?\b",
    "invoice": r"\binvoices?\b",
    "necromancer": r"\bnecromancer\b",
    "repo_necromancer": r"\brepo_necromancer\b",
    "reponecromancer": r"\breponecromancer\b",
    "hypothesis": r"\bhypothesis\b",
    "repo": r"\brepo\b",
}
FORBIDDEN_IMPORT_ROOTS = {"apps", "packs", "adapters"}

_PATTERNS = {name: re.compile(rx, re.IGNORECASE) for name, rx in FORBIDDEN_WORDS.items()}


def core_files() -> list[Path]:
    return sorted(p for p in CORE_DIR.rglob("*.py") if "__pycache__" not in p.parts)


def find_word_hits(text: str) -> list[tuple[int, str]]:
    """Return (line number, forbidden word) for every hit in the text."""
    hits = []
    for number, line in enumerate(text.splitlines(), start=1):
        for pattern in _PATTERNS.values():
            hits += [(number, match.group(0)) for match in pattern.finditer(line)]
    return hits


def find_import_hits(source: str) -> list[tuple[int, str]]:
    """Return (line number, module) for every import of apps, packs or adapters."""
    hits = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules = [node.module]
        else:
            continue
        hits += [(node.lineno, m) for m in modules if m.split(".")[0] in FORBIDDEN_IMPORT_ROOTS]
    return sorted(hits)


def scan_core() -> list[str]:
    lines = []
    for path in core_files():
        source = path.read_text(encoding="utf-8")
        rel = path.relative_to(ROOT)
        lines += [f"{rel}:{n}: forbidden word {w!r}" for n, w in find_word_hits(source)]
        lines += [f"{rel}:{n}: forbidden import {m!r}" for n, m in find_import_hits(source)]
    return lines


def test_core_has_no_domain_words_and_no_imports_from_apps_packs_or_adapters() -> None:
    hits = scan_core()
    message = "Core must stay generic. Hits:\n" + "\n".join(hits)
    if hits:
        print(message)
    assert not hits, message


def test_the_scan_really_covers_the_core_files() -> None:
    names = {p.relative_to(CORE_DIR).as_posix() for p in core_files()}
    assert {"models.py", "pipeline.py", "verify.py", "storage/sqlalchemy_store.py"} <= names
    assert not any(n.endswith((".pyc", ".md", ".json")) for n in names)


@pytest.mark.parametrize(
    "text,word",
    [
        ("a receipt here", "receipt"),
        ("two Receipts", "Receipts"),
        ("INVOICE total", "INVOICE"),
        ("an invoices list", "invoices"),
        ("the Necromancer", "Necromancer"),
        ("import repo_necromancer", "repo_necromancer"),
        ("class RepoNecromancer:", "RepoNecromancer"),
        ("from hypothesis import given", "hypothesis"),
        ("Hypothesis tests", "Hypothesis"),
        ("clone the repo now", "repo"),
        ("(repo)", "repo"),
        ("REPO", "REPO"),
    ],
)
def test_forbidden_words_are_found_whatever_the_case(text: str, word: str) -> None:
    assert [w for _, w in find_word_hits(text)] == [word]


@pytest.mark.parametrize(
    "text",
    ["reports", "a repository", "repos", "report_repo", "reposition", "the repo_name field",
     "receiptless", "preinvoice", "hypotheses", "necromancers"],
)
def test_ordinary_words_do_not_match(text: str) -> None:
    assert find_word_hits(text) == []


def test_hits_report_line_numbers() -> None:
    assert find_word_hits("ok\nok\nsee the receipt\n") == [(3, "receipt")]


@pytest.mark.parametrize(
    "source,expected",
    [
        ("import apps", [(1, "apps")]),
        ("import os\nimport packs.template.pack", [(2, "packs.template.pack")]),
        ("from adapters.web import app", [(1, "adapters.web")]),
        ("from apps.receipt_checker.pack import PACK", [(1, "apps.receipt_checker.pack")]),
        ("import core.models, apps.x", [(1, "apps.x")]),
        ("from core.models import Finding", []),
        ("from . import models", []),
        ("import appsettings", []),
        ("from packaging import version", []),
    ],
)
def test_forbidden_imports_are_found(source: str, expected: list[tuple[int, str]]) -> None:
    assert find_import_hits(source) == expected
