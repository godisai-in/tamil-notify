import pytest

from tamil_notify.glossary import DEFAULT_GLOSSARY, Glossary, GlossaryEntry


def test_default_glossary_contains_approved_terms():
    assert DEFAULT_GLOSSARY.lookup("OTP") == "ஓ.டி.பி"
    assert DEFAULT_GLOSSARY.lookup("order") == "ஆர்டர்"
    assert DEFAULT_GLOSSARY.lookup("payment") == "கட்டணம்"


def test_lookup_is_case_insensitive_and_ignores_outer_whitespace():
    assert DEFAULT_GLOSSARY.lookup("  OrDeR  ") == "ஆர்டர்"


def test_lookup_returns_none_for_unknown_terms_and_unconfigured_variants():
    assert DEFAULT_GLOSSARY.lookup("refund") is None
    assert DEFAULT_GLOSSARY.lookup("orders") is None


def test_format_guidance_is_deterministic_and_keeps_entry_order():
    expected = (
        "Use these approved Tamil terms consistently:\n"
        "- OTP → ஓ.டி.பி\n"
        "- order → ஆர்டர்\n"
        "- payment → கட்டணம்"
    )
    assert DEFAULT_GLOSSARY.format_guidance() == expected
    assert DEFAULT_GLOSSARY.format_guidance() == expected


@pytest.mark.parametrize(
    "term, translation",
    [
        ("", "தமிழ்"),
        ("   ", "தமிழ்"),
        ("order", ""),
        ("order", "  "),
        (" order", "ஆர்டர்"),
        ("order", "ஆர்டர் "),
    ],
)
def test_glossary_entry_rejects_empty_or_untrimmed_values(term, translation):
    with pytest.raises(ValueError):
        GlossaryEntry(term, translation)


def test_glossary_rejects_duplicate_terms_case_insensitively():
    entries = (
        GlossaryEntry("order", "ஆர்டர்"),
        GlossaryEntry("ORDER", "ஒழுங்கு"),
    )
    with pytest.raises(ValueError, match="duplicate glossary term"):
        Glossary(entries)


def test_glossary_rejects_empty_entries():
    with pytest.raises(ValueError, match="at least one entry"):
        Glossary([])


def test_glossary_rejects_non_entry_values():
    with pytest.raises(TypeError, match="GlossaryEntry"):
        Glossary(["order"])  # type: ignore[list-item]


def test_lookup_rejects_non_string_terms():
    with pytest.raises(TypeError, match="term must be a string"):
        DEFAULT_GLOSSARY.lookup(None)  # type: ignore[arg-type]
