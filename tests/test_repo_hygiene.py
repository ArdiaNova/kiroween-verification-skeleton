"""Repository hygiene: license, credits, README sections, and no secrets in the files git would commit."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", ".hypothesis", ".pytest_cache", "node_modules"}
TEXT_SUFFIXES = {".py", ".md", ".json", ".toml", ".txt", ".js", ".html", ".css", ".svg", ".yml", ".yaml", ".cfg", ".ini", ".sh", ".env", ""}

# Shapes of real keys. Short test values such as "secret-key" do not match.
SECRET_PATTERNS = {
    "google api key": re.compile(r"AIza[0-9A-Za-z_\-]{35}"),
    "openai-style key": re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}"),
    "telegram bot token": re.compile(r"\b\d{8,10}:[A-Za-z0-9_\-]{35}\b"),
    "aws access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "github token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "private key block": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "assigned secret": re.compile(
        r"""(?i)\b(?:api[_-]?key|token|secret|password)\b\s*[:=]\s*['"][A-Za-z0-9_\-+/=]{16,}['"]"""
    ),
}


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def repo_files() -> list[Path]:
    """Files git would commit: tracked and untracked but not ignored. Falls back to a walk."""
    try:
        out = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            cwd=ROOT, capture_output=True, check=True, timeout=30,
        ).stdout.decode("utf-8")
        paths = [ROOT / name for name in out.split("\0") if name]
    except (OSError, subprocess.SubprocessError):
        paths = [p for p in ROOT.rglob("*") if not SKIP_DIRS & set(p.relative_to(ROOT).parts)]
    return sorted(p for p in paths if p.is_file() and p.suffix.lower() in TEXT_SUFFIXES)


def test_license_exists_and_is_mit() -> None:
    text = read("LICENSE")
    assert text.startswith("MIT License") and "Permission is hereby granted, free of charge" in text


def test_the_kiro_directory_is_not_ignored() -> None:
    lines = [line.strip().rstrip("/") for line in read(".gitignore").splitlines()]
    assert not any(line in {".kiro", "/.kiro", ".kiro/*", ".kiro/**"} or line.startswith(".kiro/") for line in lines)
    assert (ROOT / ".kiro").is_dir()


def test_the_env_file_is_ignored() -> None:
    assert ".env" in [line.strip() for line in read(".gitignore").splitlines()]


def test_credits_mention_cord_and_its_license() -> None:
    text = read("CREDITS.md")
    assert "CORD" in text and "CC BY 4.0" in text
    assert "creativecommons.org/licenses/by/4.0" in text and "github.com/clovaai/cord" in text


def test_the_cord_folder_notes_have_no_placeholder_left() -> None:
    assert "placeholder" not in (ROOT / "apps/receipt_checker/samples/cord/README.md").read_text(encoding="utf-8").lower()


def test_readme_explains_how_to_add_a_third_domain_pack() -> None:
    assert re.search(r"^#+ How to add a third Domain Pack\s*$", read("README.md"), re.M)


def test_readme_has_a_supported_currencies_section_with_idr_usd_and_the_default() -> None:
    text = read("README.md")
    match = re.search(r"^#+ Supported currencies\s*$(.*?)(?=^#+ |\Z)", text, re.M | re.S)
    assert match, "no 'Supported currencies' section"
    body = match.group(1)
    assert "IDR" in body and "USD" in body and "default is USD" in body and "rejected" in body


def test_readme_documents_every_setting_the_code_reads() -> None:
    text = read("README.md")
    settings = ["LLM_API_KEY", "LLM_MODEL", "LLM_FALLBACK_API_KEY", "LLM_FALLBACK_MODEL", "DATABASE_URL",
                "RATE_LIMIT_PER_VISITOR", "RATE_LIMIT_PER_DAY", "ENABLED_PACKS", "TRUSTED_PROXY_HEADER",
                "WEB_HOST", "WEB_PORT", "TELEGRAM_TOKEN", "TELEGRAM_PACK", "ALLOW_FREEFORM_CODE", "AUDIO_TRANSCRIPTION"]
    assert [name for name in settings if name not in text] == []


def test_every_setting_in_the_code_is_in_the_readme() -> None:
    names = set()
    for folder in ("core", "adapters", "apps"):
        for path in (ROOT / folder).rglob("*.py"):
            if "tests" in path.parts:
                continue
            names |= set(re.findall(r'["\']([A-Z][A-Z0-9_]{3,})["\']', path.read_text(encoding="utf-8")))
    read_from_env = {n for n in names if re.search(rf'(?:get|environ\[)\(?\s*["\']{n}["\']', "\n".join(
        p.read_text(encoding="utf-8") for f in ("core", "adapters", "apps") for p in (ROOT / f).rglob("*.py")
        if "tests" not in p.parts))}
    readme = read("README.md")
    assert [n for n in sorted(read_from_env) if n not in readme] == []


def test_the_documented_sandbox_image_name_matches_the_code() -> None:
    from apps.repo_necromancer.sandbox import IMAGE

    assert f"docker build -t {IMAGE} apps/repo_necromancer/sandbox" in read("README.md")


def test_the_public_files_are_in_english_ascii_free_of_private_paths() -> None:
    for name in ("README.md", "CREDITS.md"):
        assert "/home/" not in read(name)


def test_no_exif_metadata_is_left_in_the_own_receipt_photos() -> None:
    """A JPEG keeps GPS, device and time in an APP1 segment that starts with b"Exif"."""
    photos = sorted((ROOT / "apps/receipt_checker/samples/own").glob("*.jpg"))
    assert photos
    for path in photos:
        assert b"Exif\x00\x00" not in path.read_bytes()[:65536], path.name


@pytest.mark.parametrize("path", repo_files(), ids=lambda p: str(p.relative_to(ROOT)))
def test_no_secret_in_a_file_git_would_commit(path: Path) -> None:
    text = path.read_text(encoding="utf-8", errors="ignore")
    hits = [name for name, pattern in SECRET_PATTERNS.items() if pattern.search(text)]
    assert hits == [], f"{path.relative_to(ROOT)} looks like it holds: {hits}"
