"""The trailing-stop signal is called "Vish's strategy" to the operator.

The name leaked twice into a live report's Setup column ("UT Bot Long + HA
Corroboration") after the prose had already been renamed, because the prose
was never where the model read the name from: it read it from the Alpha Zoo
`nickname` field and from the `setup_type` example in the journal tool
schema. Prompt instructions do not beat a string the model is handed.

So this guard checks the strings themselves, on every surface whose text
reaches an answer. Internal identifiers (module paths, ALPHA_ID, sqlite
setup_type keys) keep the old spelling on purpose -- renaming those would
split the journal's history -- so the check targets prose spellings with a
space or a capital, not snake_case ids.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1] / "src"

# "UT Bot", "ut bot", "UTBot" -- the spellings a human reads. Deliberately NOT
# `ut_bot`: snake_case is an identifier, and identifiers are allowed to keep
# their history (plutus_ut_bot, ut_bot_core, setup_type "ut_bot_long").
BANNED_RE = re.compile(r"\but[ -]?bot\b(?!_)", re.IGNORECASE)

# Prose surfaces: every word of these files can end up quoted in an answer.
PROSE_GLOBS = ("skills/**/SKILL.md", "scheduled_research/playbooks/*.md")

# Metadata fields the Alpha Zoo hands to the model verbatim.
ZOO_TEXT_FIELDS = ("nickname", "formula_latex", "notes")


def _prose_files() -> list[Path]:
    return sorted(p for glob in PROSE_GLOBS for p in REPO.glob(glob))


def test_prose_surfaces_do_not_name_the_indicator_vendor():
    offenders = []
    for path in _prose_files():
        for lineno, line in enumerate(path.read_text().splitlines(), 1):
            if BANNED_RE.search(line):
                offenders.append(f"{path.relative_to(REPO)}:{lineno}: {line.strip()}")
    assert not offenders, "Vendor name reaches the operator:\n" + "\n".join(offenders)


@pytest.mark.parametrize("module", ["ut_bot", "ut_bot_heikin_ashi"])
def test_alpha_zoo_metadata_does_not_name_the_indicator_vendor(module):
    mod = __import__(f"src.factors.zoo.plutus.{module}", fromlist=["__alpha_meta__"])
    meta = mod.__alpha_meta__
    for field in ZOO_TEXT_FIELDS:
        value = meta.get(field, "")
        assert not BANNED_RE.search(str(value)), f"{module}.__alpha_meta__[{field!r}] = {value!r}"
    # The id stays as-is: it keys stored factor results.
    assert meta["id"].startswith("plutus_ut_bot")


def test_memory_tool_schema_does_not_offer_a_vendor_named_setup():
    """The schema's setup_type example is what the model copies into a label."""
    from src.plutus_ext.memory import PlutusMemoryTool

    schema = PlutusMemoryTool().parameters
    description = schema["properties"]["setup_type"]["description"]
    assert not BANNED_RE.search(description), description
    assert "Vish's strategy" in description


# ---------------------------------------------------------------------------
# The product is called Vish. "Plutus" is the name it had two renames ago, and
# it kept reaching the operator through a TOOL NAME -- the model printed
# "Plutus Forward-Performance Journal (`plutus_memory`)" in a live report,
# because a tool's name is text the model reads and echoes like any other.
# Module paths, class names and the sqlite filename keep the old spelling on
# purpose: they are internal, and the database already holds journal rows.
# ---------------------------------------------------------------------------
_BRAND_RE = re.compile(r"\bplutus\b", re.IGNORECASE)


def test_no_advertised_tool_is_named_after_the_old_brand():
    from src.tools import build_registry

    offenders = [name for name in build_registry().tool_names if _BRAND_RE.search(name)]
    assert not offenders, f"tool names reach the operator: {offenders}"


def test_tool_descriptions_do_not_carry_the_old_brand():
    from src.tools import build_registry

    offenders = []
    for definition in build_registry().get_definitions():
        function = definition.get("function", definition)
        text = f"{function.get('name', '')} {function.get('description', '')}"
        if _BRAND_RE.search(text):
            offenders.append(function.get("name"))
    assert not offenders, f"tool descriptions name the old brand: {offenders}"


def test_prose_surfaces_do_not_carry_the_old_brand():
    offenders = []
    for path in _prose_files():
        for lineno, line in enumerate(path.read_text().splitlines(), 1):
            if _BRAND_RE.search(line):
                offenders.append(f"{path.relative_to(REPO)}:{lineno}: {line.strip()}")
    assert not offenders, "old brand reaches the operator:\n" + "\n".join(offenders)
