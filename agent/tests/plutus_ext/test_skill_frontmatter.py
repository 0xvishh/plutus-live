"""Confirms the two new SKILL.md files have valid frontmatter -- a malformed
frontmatter block silently drops a skill from the loader with no error, so
this is the one cheap check that catches it.

ponytail: hand-rolled key: value parser, not a YAML library -- the
frontmatter here is two flat scalar fields (name, description), and pulling
in a YAML dependency (unverified as already installed) for that is more
machinery than the problem needs."""
from __future__ import annotations

from pathlib import Path

_SKILLS_DIR = Path(__file__).parents[2] / "src" / "skills"


def _frontmatter(skill_md_path: Path) -> dict[str, str]:
    text = skill_md_path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{skill_md_path} must start with a --- frontmatter block"
    _, block, _ = text.split("---\n", 2)
    fields: dict[str, str] = {}
    for line in block.splitlines():
        if not line.strip() or ":" not in line:
            continue
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip().strip('"')
    return fields


def test_quant_persona_frontmatter_valid():
    fm = _frontmatter(_SKILLS_DIR / "quant-persona" / "SKILL.md")
    assert fm["name"] == "quant-persona"
    assert fm["description"]


def test_trading_psychology_frontmatter_valid():
    fm = _frontmatter(_SKILLS_DIR / "trading-psychology" / "SKILL.md")
    assert fm["name"] == "trading-psychology"
    assert fm["description"]
