"""RepoNecromancer Domain Pack. Adapters load it with
importlib.import_module("apps.repo_necromancer.pack") and register PACK."""
from pathlib import Path

from apps.repo_necromancer.postverify import make_post_verify
from apps.repo_necromancer.rules import RULES
from apps.repo_necromancer.schema import CodeClaims
from core.pack import DomainPack
from core.theme import load_theme

_HERE = Path(__file__).parent

PACK = DomainPack(
    name="repo_necromancer",  # same as the folder name, so the adapters can import it
    schema=CodeClaims,
    prompt=(_HERE / "prompt.md").read_text(encoding="utf-8"),
    prompt_version="repo-v1",
    rules=list(RULES),
    theme=load_theme(_HERE / "theme.json"),
    post_verify=make_post_verify(),
)
