"""Receipt Checker Domain Pack. Adapters load it with
importlib.import_module("apps.receipt_checker.pack") and register PACK."""

from pathlib import Path

from apps.receipt_checker.rules import RULES
from apps.receipt_checker.schema import ReceiptClaims
from core.models import ThemeTokens
from core.pack import DomainPack

_HERE = Path(__file__).parent

PACK = DomainPack(
    name="receipt_checker",  # same as the folder name, so the adapters can import it
    schema=ReceiptClaims,
    prompt=(_HERE / "prompt.md").read_text(encoding="utf-8"),
    prompt_version="receipt-v2",
    rules=RULES,
    theme=ThemeTokens.model_validate_json((_HERE / "theme.json").read_text(encoding="utf-8")),
)
