import json
from pathlib import Path

import pytest

from tamil_notify.placeholders import (
    MaskedText,
    extract_placeholders,
    is_positional,
    mask,
    token_order,
    tokens_intact,
    unmask,
)

# ---------- extract_placeholders ----------


@pytest.mark.parametrize(
    "template, expected",
    [
        ("Hi {name}", ["{name}"]),
        ("Hi {{name}}", ["{{name}}"]),
        ("Hi {{ name }}", ["{{ name }}"]),
        ("Paid {amount:.2f}", ["{amount:.2f}"]),
        ("Hello %s", ["%s"]),
        ("You have %d items", ["%d"]),
        ("Hi %(name)s", ["%(name)s"]),
        ("Paid %(amount).2f", ["%(amount).2f"]),
        ("Total %.2f", ["%.2f"]),
        ("Item {0} and {}", ["{0}", "{}"]),
        ("No placeholders here", []),
        ("", []),
    ],
)
def test_extract_each_style(template, expected):
    assert extract_placeholders(template) == expected


def test_extract_double_braces_is_one_placeholder():
    # Must not come back as "{name}" wrapped in extra braces.
    assert extract_placeholders("{{name}}") == ["{{name}}"]


def test_extract_order_and_repeats():
    t = "%s then {b} then %(c)s then {b} then {{d}}"
    assert extract_placeholders(t) == ["%s", "{b}", "%(c)s", "{b}", "{{d}}"]


def test_extract_mixed_styles_in_one_template():
    t = "{a} {{b}} {c:.2f} %s %d %(e)s"
    assert extract_placeholders(t) == [
        "{a}", "{{b}}", "{c:.2f}", "%s", "%d", "%(e)s",
    ]


def test_percent_escape_is_not_a_placeholder():
    assert extract_placeholders("100%% sure") == []
    assert extract_placeholders("100%%d and %d") == ["%d"]


def test_plain_percent_text_is_not_a_placeholder():
    assert extract_placeholders("Get 50% off today") == []
    assert extract_placeholders("100% done") == []


def test_non_placeholder_braces_are_ignored():
    assert extract_placeholders("a { b } c") == []
    assert extract_placeholders('{"k": 1}') == []


# ---------- mask / unmask round trip ----------

ROUND_TRIP_TEMPLATES = [
    "Your order has shipped.",
    "Hi {name}, welcome!",
    "{name} is your name",
    "Your code is {otp}",
    "{a}{b}",
    "₹{amount} received",
    "Paid ₹{amount:.2f} to {{merchant}}",
    "Hi {name}, {name} again",
    "Hello %s, you have %d new messages",
    "Dear %(name)s, due on %(date)s",
    "Mixed {a} {{b}} {c:.2f} %s %d %(e)s",
    "100%% sure, {name}",
    "",
    "வணக்கம் {user_name}, உங்கள் order {order_id} தயார்.",
    "₹{amount} உங்கள் கணக்கில் வரவு வைக்கப்பட்டது",
]


@pytest.mark.parametrize("template", ROUND_TRIP_TEMPLATES)
def test_round_trip(template):
    masked = mask(template)
    assert unmask(masked.text, masked.mapping) == template


def test_mask_returns_masked_text_dataclass():
    masked = mask("Hi {name}")
    assert isinstance(masked, MaskedText)
    assert masked.text == "Hi __V0__"
    assert masked.mapping == {"__V0__": "{name}"}


def test_mask_without_placeholders_is_unchanged():
    masked = mask("Nothing to see")
    assert masked.text == "Nothing to see"
    assert masked.mapping == {}


def test_repeated_placeholder_gets_separate_tokens():
    masked = mask("{name} and {name}")
    assert masked.text == "__V0__ and __V1__"
    assert masked.mapping == {"__V0__": "{name}", "__V1__": "{name}"}


def test_adjacent_placeholders_get_separate_tokens():
    masked = mask("{a}{b}")
    assert masked.text == "__V0____V1__"
    assert list(masked.mapping.values()) == ["{a}", "{b}"]


def test_currency_symbol_is_kept_outside_the_token():
    masked = mask("₹{amount}")
    assert masked.text == "₹__V0__"


def test_custom_token_format():
    masked = mask("Hi {name}, {name}", token_format="<ph{}>")
    assert masked.text == "Hi <ph0>, <ph1>"
    assert unmask(masked.text, masked.mapping) == "Hi {name}, {name}"


def test_token_format_without_index_is_rejected():
    with pytest.raises(ValueError):
        mask("Hi {name}", token_format="__V__")


def test_template_already_containing_a_token_is_rejected():
    with pytest.raises(ValueError):
        mask("literal __V0__ and {name}")


# ---------- reordering (Tamil word order) ----------


def test_reordered_tokens_still_restore():
    masked = mask("Hi {name}, your order {order_id} ships on {date}.")
    # Pretend the model moved the tokens around.
    reordered = "__V2__ அன்று __V1__ அனுப்பப்படும், __V0__."
    assert unmask(reordered, masked.mapping) == (
        "{date} அன்று {order_id} அனுப்பப்படும், {name}."
    )


def test_reordered_repeated_placeholder_restores_each_token():
    masked = mask("{x} then {x}")
    assert unmask("__V1__ பிறகு __V0__", masked.mapping) == "{x} பிறகு {x}"


# ---------- 10+ placeholders: V1 vs V10 ----------


def _twelve_placeholder_template() -> str:
    return " ".join(f"{{p{i}}}" for i in range(12))


@pytest.mark.parametrize("token_format", ["__V{}__", "V{}", "<{}>", "[[{}]]"])
def test_twelve_placeholders_round_trip(token_format):
    template = _twelve_placeholder_template()
    masked = mask(template, token_format=token_format)
    assert len(masked.mapping) == 12
    assert unmask(masked.text, masked.mapping) == template
    assert tokens_intact(masked.text, masked.mapping)


def test_twelve_placeholders_reversed_with_unterminated_tokens():
    # "V1" is a prefix of "V10" and "V11"; longest-first matching must cope.
    template = _twelve_placeholder_template()
    masked = mask(template, token_format="V{}")
    reversed_text = " ".join(reversed(masked.text.split(" ")))
    expected = " ".join(f"{{p{i}}}" for i in reversed(range(12)))
    assert unmask(reversed_text, masked.mapping) == expected


def test_token_ten_is_not_confused_with_token_one():
    mapping = {f"__V{i}__": f"{{p{i}}}" for i in range(12)}
    assert unmask("__V10__ __V1__", mapping) == "{p10} {p1}"
    # Without a V10 in the output, V1 present must not hide a missing V10.
    only_one = {"__V1__": "{a}", "__V10__": "{b}"}
    assert not tokens_intact("__V1__", only_one)


# ---------- tokens_intact ----------


def test_tokens_intact_passes_on_good_output():
    masked = mask("Hi {name}, order {id}")
    assert tokens_intact("__V1__ வணக்கம் __V0__", masked.mapping)


def test_tokens_intact_fails_on_missing_token():
    masked = mask("Hi {name}, order {id}")
    assert not tokens_intact("வணக்கம் __V0__", masked.mapping)


def test_tokens_intact_fails_on_damaged_token():
    masked = mask("Hi {name}, order {id}")
    assert not tokens_intact("வணக்கம் __V0__ _ V1 _", masked.mapping)


def test_tokens_intact_fails_on_duplicated_token():
    masked = mask("Hi {name}, order {id}")
    assert not tokens_intact("__V0__ __V1__ __V1__", masked.mapping)


def test_tokens_intact_with_no_placeholders():
    assert tokens_intact("எதுவும் இல்லை", {})


# ---------- sample templates ----------


def test_sample_templates_round_trip():
    path = Path(__file__).parent.parent / "templates" / "en.json"
    if not path.exists():
        pytest.skip("templates/en.json does not exist yet (added by issue #1)")
    with path.open(encoding="utf-8") as file:
        samples = json.load(file)
    for template_id, sample in samples.items():
        text = sample["text"]
        masked = mask(text)
        assert unmask(masked.text, masked.mapping) == text, template_id


# ---------- is_positional / token_order ----------


@pytest.mark.parametrize("placeholder", ["%s", "%d", "%.2f", "{}", "{:.2f}"])
def test_unnamed_placeholders_are_positional(placeholder):
    assert is_positional(placeholder)


@pytest.mark.parametrize("placeholder", ["{name}", "{{name}}", "{0}", "%(a)s"])
def test_named_placeholders_are_not_positional(placeholder):
    assert not is_positional(placeholder)


def test_token_order_follows_the_output():
    mapping = {"V1": "%s", "V10": "%d"}
    assert token_order("V10 தமிழ் V1", mapping) == ["V10", "V1"]
    assert token_order("தமிழ்", {}) == []
