"""Template Domain Pack. Copy the folder, fill the four parts, then register PACK."""

from pathlib import Path

from core.pack import DomainPack
from core.theme import load_theme
from packs._template.rules import RULES
from packs._template.schema import TemplateClaims

_HERE = Path(__file__).parent

PACK = DomainPack(
    name="template",
    schema=TemplateClaims,
    prompt=(_HERE / "prompt.md").read_text(encoding="utf-8"),
    prompt_version="template-v1",
    rules=list(RULES),
    theme=load_theme(_HERE / "theme.json"),
)
