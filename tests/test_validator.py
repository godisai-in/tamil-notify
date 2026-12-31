import pytest

from tamil_notify.validator import (
    InvalidTranslationError,
    ValidationError,
    ValidationResult,
    ensure_valid,
    validate,
)

SOURCE = "Hi {name}, your order {order_id} has shipped."
GOOD = "வணக்கம் {name}, உங்கள் ஆர்டர் {order_id} அனுப்பப்பட்டது."


def messages(source, translated):
    return [str(error) for error in validate(source, translated).errors]


def test_good_translation_passes():
    result = validate(SOURCE, GOOD)
    assert isinstance(result, ValidationResult)
    assert result.ok
    assert result.errors == []


def test_reordered_placeholders_pass():
    result = validate(SOURCE, "{order_id} ஆர்டர் அனுப்பப்பட்டது, {name}.")
    assert result.ok


def test_all_styles_pass():
    source = "{a} {{b}} {c:.2f} %s %d %(e)s"
    translated = "{a} {{b}} {c:.2f} %s %d %(e)s தமிழ்"
    assert validate(source, translated).ok


def test_missing_placeholder_fails():
    result = validate(SOURCE, "வணக்கம் {name}, உங்கள் ஆர்டர் அனுப்பப்பட்டது.")
    assert not result.ok
    assert any("Missing placeholder {order_id}" in str(e) for e in result.errors)


def test_renamed_placeholder_fails():
    result = validate(SOURCE, "வணக்கம் {name}, ஆர்டர் {orderid} அனுப்பப்பட்டது.")
    assert not result.ok
    assert [e.kind for e in result.errors] == ["renamed"]


def test_style_change_counts_as_renamed():
    result = validate("Hi {name}", "வணக்கம் {{name}}")
    assert not result.ok


def test_format_spec_change_fails():
    result = validate("Paid {amount:.2f}", "செலுத்தப்பட்டது {amount}")
    assert not result.ok


def test_dropped_once_from_repeated_source_fails():
    source = "{name} மற்றும் {name}"
    result = validate(source, "{name} தமிழ்")
    assert not result.ok
    assert any("the source has 2, the translation has 1" in str(e) for e in result.errors)


def test_extra_copy_of_placeholder_fails():
    result = validate("Hi {name}", "வணக்கம் {name} {name}")
    assert not result.ok
    assert any("Duplicated placeholder {name}" in str(e) for e in result.errors)


def test_added_placeholder_fails():
    result = validate("Hi {name}", "வணக்கம் {name} {extra}")
    assert not result.ok
    assert any("Extra placeholder {extra}" in str(e) for e in result.errors)


def test_no_tamil_characters_fails():
    result = validate(SOURCE, "Hi {name}, your order {order_id} has shipped.")
    assert not result.ok
    assert any("no Tamil characters" in str(e) for e in result.errors)


def test_multiple_problems_are_all_reported():
    result = validate(SOURCE, "Hello {nam}")
    assert not result.ok
    assert len(result.errors) == 3  # 1 renamed, 1 missing, 1 no Tamil


def test_source_without_placeholders():
    assert validate("Welcome!", "வரவேற்கிறோம்!").ok
    assert not validate("Welcome!", "வரவேற்கிறோம் {x}").ok


@pytest.mark.parametrize(
    "source, translated",
    [
        ("%s paid %d", "%d தமிழ் %s"),
        ("%.2f for %s", "%s தமிழ் %.2f"),
        ("{} paid {:.2f}", "{:.2f} தமிழ் {}"),
    ],
)
def test_reordered_unnamed_placeholders_fail(source, translated):
    result = validate(source, translated)
    assert not result.ok
    assert len(result.errors) == 1
    assert "were reordered" in str(result.errors[0])


@pytest.mark.parametrize(
    "source, translated",
    [
        ("%s paid %d", "%s தமிழ் %d"),
        ("{0} paid {1}", "{1} தமிழ் {0}"),
        ("%(a)s paid %(b)d", "%(b)d தமிழ் %(a)s"),
        ("{name} paid %s", "%s தமிழ் {name}"),
    ],
)
def test_order_that_is_safe_passes(source, translated):
    assert validate(source, translated).ok


@pytest.mark.parametrize(
    "source, translated, expected",
    [
        (
            "Order {order_id}",
            "ஆர்டர்",
            "Missing placeholder {order_id}: the source has 1, the translation has 0.",
        ),
        (
            "Hi {name}",
            "வணக்கம் {name} {name}",
            "Duplicated placeholder {name}: the source has 1, the translation has 2.",
        ),
        (
            "Hi",
            "வணக்கம் {foo}",
            "Extra placeholder {foo}: it is not in the source template.",
        ),
        (
            "Hi {user_name}",
            "வணக்கம் {username}",
            "Renamed placeholder: expected {user_name} but found {username}.",
        ),
        (
            "Hi",
            "வணக்கம் {items[0]}",
            "Unsupported brace syntax in the translation: "
            "'{items[0]}' is not a supported placeholder.",
        ),
        (
            "Hi {user-name}",
            "வணக்கம்",
            "Unsupported brace syntax in the source: "
            "'{user-name}' is not a supported placeholder.",
        ),
    ],
)
def test_exact_message(source, translated, expected):
    assert messages(source, translated) == [expected]


@pytest.mark.parametrize("translated", ["வணக்கம் {name", "வணக்கம் name}"])
def test_stray_brace_is_unsupported(translated):
    errors = validate("Hi", translated).errors
    assert [e.kind for e in errors] == ["unsupported"]


def test_unrelated_names_are_missing_and_extra_not_renamed():
    errors = validate("Order {order_id}", "ஆர்டர் {foo}").errors
    assert [e.kind for e in errors] == ["missing", "extra"]


def test_ensure_valid_returns_none_for_a_valid_translation():
    assert ensure_valid(SOURCE, GOOD) is None


def test_ensure_valid_raises_with_every_reason():
    with pytest.raises(InvalidTranslationError) as caught:
        ensure_valid("Hi {name}, order {order_id}", "Hello {name} {name} {foo}")
    error = caught.value
    assert isinstance(error, ValueError)
    assert all(isinstance(e, ValidationError) for e in error.errors)
    assert str(error).splitlines() == [
        "Duplicated placeholder {name}: the source has 1, the translation has 2.",
        "Missing placeholder {order_id}: the source has 1, the translation has 0.",
        "Extra placeholder {foo}: it is not in the source template.",
        "Translation contains no Tamil characters",
    ]
