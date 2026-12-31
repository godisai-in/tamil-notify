"""Tests for the command-line template translation tool."""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

import tamil_notify.cli as cli
from tamil_notify.translators import FakeTranslator, Translator

ROOT = Path(__file__).resolve().parent.parent


class SelectiveTranslator(Translator):
    """Return fixed outputs per masked input text for testing mixed outcomes."""

    def __init__(self, responses: dict[str, str]) -> None:
        self.responses = responses
        self.calls: list[list[str]] = []

    def translate(
        self, texts: Sequence[str], target_lang: str = "ta"
    ) -> list[str]:
        self.calls.append(list(texts))
        return [self.responses[text] for text in texts]


class ModelLoadErrorTranslator(Translator):
    """Raise ImportError or OSError on translate to simulate model load failure."""

    def __init__(self, exc: Exception) -> None:
        self.exc = exc
        self.calls = 0

    def translate(
        self, texts: Sequence[str], target_lang: str = "ta"
    ) -> list[str]:
        self.calls += 1
        raise self.exc


def _write_json(path: Path, data: object, *, encoding: str = "utf-8") -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding=encoding,
    )


def test_cli_success_writes_utf8_tamil_and_keeps_other_fields(tmp_path):
    input_path = tmp_path / "en.json"
    output_path = tmp_path / "nested" / "ta.json"
    _write_json(
        input_path,
        {
            "order_placed": {
                "text": "Hi {user_name}, order {order_id} is confirmed.",
                "category": "orders",
                "description": "Sent when an order is placed.",
                "sample_data": {"user_name": "Priya", "order_id": "ORD-1"},
                "tags": ["edge-case:case-ending"],
            },
            "otp_notice": {
                "text": "Never share your OTP.",
                "category": "otp",
                "description": "Safety notice.",
                "sample_data": {},
            },
        },
    )

    exit_code = cli.main(
        [str(input_path), "-o", str(output_path), "--translator", "fake"]
    )

    assert exit_code == 0
    raw_bytes = output_path.read_bytes()
    assert not raw_bytes.startswith(b"\xef\xbb\xbf")
    raw_text = raw_bytes.decode("utf-8")
    assert "மொழிபெயர்ப்பு:" in raw_text
    assert "\\u0bae" not in raw_text

    result = json.loads(raw_text)
    assert result["order_placed"] == {
        "text": "மொழிபெயர்ப்பு: Hi {user_name}, order {order_id} is confirmed.",
        "category": "orders",
        "description": "Sent when an order is placed.",
        "sample_data": {"user_name": "Priya", "order_id": "ORD-1"},
        "tags": ["edge-case:case-ending"],
    }
    assert result["otp_notice"]["category"] == "otp"
    assert result["otp_notice"]["sample_data"] == {}


def test_cli_module_execution_preserves_placeholders(tmp_path):
    input_path = ROOT / "templates" / "en.json"
    output_path = tmp_path / "ta.json"

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "tamil_notify.cli",
            str(input_path),
            "-o",
            str(output_path),
            "--translator",
            "fake",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )

    assert completed.returncode == 0, completed.stderr
    translated = json.loads(output_path.read_text(encoding="utf-8"))
    assert len(translated) == 50
    assert (
        translated["order_refund_started"]["text"]
        == "மொழிபெயர்ப்பு: We are refunding ₹{amount} for order {order_id}. "
        "You will see ₹{amount} in your account within 7 days."
    )
    assert (
        translated["order_summary"]["text"]
        == "மொழிபெயர்ப்பு: Hi {user_name}, order {order_id} for ₹{amount} "
        "from {merchant_name} will arrive by {delivery_date}."
    )


def test_cli_failed_validation_omits_bad_template_and_continues(
    tmp_path, monkeypatch, capsys
):
    input_path = tmp_path / "en.json"
    output_path = tmp_path / "ta.json"
    _write_json(
        input_path,
        {
            "good_msg": {"text": "Hello {name}.", "category": "account"},
            "bad_msg": {"text": "Order {order_id} ready.", "category": "orders"},
        },
    )
    translator = SelectiveTranslator(
        {
            "Hello <ph0>.": "வணக்கம் <ph0>.",
            "Order <ph0> ready.": "ஆர்டர் தயார்.",
        }
    )
    monkeypatch.setattr(cli, "_build_translator", lambda _name: translator)

    exit_code = cli.main([str(input_path), "-o", str(output_path)])

    assert exit_code == 1
    captured = capsys.readouterr()
    assert "bad_msg" in captured.err
    assert "Missing placeholder {order_id}" in captured.err

    output_data = json.loads(output_path.read_text(encoding="utf-8"))
    assert list(output_data) == ["good_msg"]
    assert output_data["good_msg"]["text"] == "வணக்கம் {name}."


def test_cli_masks_placeholders_with_ph_tokens(tmp_path, monkeypatch):
    input_path = tmp_path / "en.json"
    output_path = tmp_path / "ta.json"
    _write_json(input_path, {"greeting": {"text": "Hello {name}."}})
    translator = SelectiveTranslator({"Hello <ph0>.": "வணக்கம் <ph0>."})
    monkeypatch.setattr(cli, "_build_translator", lambda _name: translator)

    exit_code = cli.main([str(input_path), "-o", str(output_path)])

    assert exit_code == 0
    assert translator.calls == [["Hello <ph0>."]]
    assert "__V0__" not in translator.calls[0][0]


def test_cli_all_templates_fail_does_not_create_output_file(
    tmp_path, monkeypatch, capsys
):
    input_path = tmp_path / "en.json"
    output_path = tmp_path / "ta.json"
    _write_json(
        input_path,
        {
            "first": {"text": "Hello {name}."},
            "second": {"text": "Order {order_id}."},
        },
    )
    monkeypatch.setattr(
        cli,
        "_build_translator",
        lambda _name: FakeTranslator(drop_token=True),
    )

    exit_code = cli.main(
        [str(input_path), "-o", str(output_path), "--translator", "fake"]
    )

    assert exit_code == 1
    assert not output_path.exists()
    err = capsys.readouterr().err
    assert "first" in err
    assert "second" in err


def test_cli_empty_input_object_does_not_create_output_file(tmp_path, capsys):
    input_path = tmp_path / "empty.json"
    output_path = tmp_path / "ta.json"
    _write_json(input_path, {})

    exit_code = cli.main(
        [str(input_path), "-o", str(output_path), "--translator", "fake"]
    )

    assert exit_code == 1
    assert not output_path.exists()
    assert "no templates" in capsys.readouterr().err.lower()


@pytest.mark.parametrize(
    "raw_content",
    [
        "{not valid json",
        '["list", "not", "object"]',
    ],
)
def test_cli_invalid_json_exits_2_without_output(
    tmp_path, capsys, raw_content
):
    input_path = tmp_path / "bad.json"
    output_path = tmp_path / "ta.json"
    input_path.write_text(raw_content, encoding="utf-8")

    exit_code = cli.main(
        [str(input_path), "-o", str(output_path), "--translator", "fake"]
    )

    assert exit_code == 2
    assert not output_path.exists()
    assert capsys.readouterr().err


def test_cli_rejects_duplicate_template_ids(tmp_path, capsys):
    input_path = tmp_path / "dup.json"
    output_path = tmp_path / "ta.json"
    input_path.write_text(
        '{"welcome": {"text": "Hello."}, "welcome": {"text": "Hi."}}',
        encoding="utf-8",
    )

    exit_code = cli.main(
        [str(input_path), "-o", str(output_path), "--translator", "fake"]
    )

    assert exit_code == 2
    assert not output_path.exists()
    assert "duplicate" in capsys.readouterr().err.lower()


def test_cli_reads_utf8_bom_and_writes_without_bom(tmp_path):
    input_path = tmp_path / "bom.json"
    output_path = tmp_path / "ta.json"
    _write_json(
        input_path,
        {"welcome": {"text": "Welcome, {name}.", "category": "account"}},
        encoding="utf-8-sig",
    )
    assert input_path.read_bytes().startswith(b"\xef\xbb\xbf")

    exit_code = cli.main(
        [str(input_path), "-o", str(output_path), "--translator", "fake"]
    )

    assert exit_code == 0
    out_bytes = output_path.read_bytes()
    assert not out_bytes.startswith(b"\xef\xbb\xbf")
    assert json.loads(out_bytes.decode("utf-8"))["welcome"]["text"] == (
        "மொழிபெயர்ப்பு: Welcome, {name}."
    )


def test_cli_missing_text_field_reports_id_and_continues(tmp_path, capsys):
    input_path = tmp_path / "en.json"
    output_path = tmp_path / "ta.json"
    _write_json(
        input_path,
        {
            "broken": {"category": "orders"},
            "valid": {"text": "Order confirmed.", "category": "orders"},
        },
    )

    exit_code = cli.main(
        [str(input_path), "-o", str(output_path), "--translator", "fake"]
    )

    assert exit_code == 1
    err = capsys.readouterr().err
    assert "broken" in err
    assert "text" in err

    output_data = json.loads(output_path.read_text(encoding="utf-8"))
    assert list(output_data) == ["valid"]


def test_cli_never_overwrites_existing_output_file(tmp_path, capsys):
    input_path = tmp_path / "en.json"
    output_path = tmp_path / "ta.json"
    _write_json(input_path, {"welcome": {"text": "Hello."}})
    output_path.write_text('{"keep": "existing"}\n', encoding="utf-8")

    exit_code = cli.main(
        [str(input_path), "-o", str(output_path), "--translator", "fake"]
    )

    assert exit_code == 2
    assert output_path.read_text(encoding="utf-8") == '{"keep": "existing"}\n'
    assert "already exists" in capsys.readouterr().err


@pytest.mark.parametrize(
    "exc",
    [
        ImportError('Install the model dependencies with:\npip install "tamil-notify[model]"'),
        OSError("download failed: connection reset"),
    ],
)
def test_cli_model_load_failure_stops_immediately_with_exit_2(
    tmp_path, monkeypatch, capsys, exc
):
    input_path = tmp_path / "en.json"
    output_path = tmp_path / "ta.json"
    _write_json(
        input_path,
        {
            "one": {"text": "First message."},
            "two": {"text": "Second message."},
            "three": {"text": "Third message."},
        },
    )
    translator = ModelLoadErrorTranslator(exc)
    selected: list[str] = []

    def fake_builder(name: str) -> Translator:
        selected.append(name)
        return translator

    monkeypatch.setattr(cli, "_build_translator", fake_builder)

    exit_code = cli.main([str(input_path), "-o", str(output_path)])

    assert exit_code == 2
    assert selected == ["indictrans2"]
    assert translator.calls == 1
    assert not output_path.exists()
    err = capsys.readouterr().err
    assert err.count("could not load translation model") == 1


def test_cli_deletes_partial_file_if_write_fails_partway(
    tmp_path, monkeypatch, capsys
):
    input_path = tmp_path / "en.json"
    output_path = tmp_path / "ta.json"
    _write_json(input_path, {"welcome": {"text": "Hello."}})

    def failing_dump(_data, stream, **_kwargs):
        stream.write('{"welcome": ')
        stream.flush()
        raise OSError("disk full")

    monkeypatch.setattr(cli.json, "dump", failing_dump)

    exit_code = cli.main(
        [str(input_path), "-o", str(output_path), "--translator", "fake"]
    )

    assert exit_code == 2
    assert not output_path.exists()
    assert "disk full" in capsys.readouterr().err


def test_cli_write_output_never_deletes_existing_file_on_race(tmp_path):
    output_path = tmp_path / "ta.json"
    output_path.write_text("original", encoding="utf-8")

    error = cli._write_output(output_path, {"welcome": {"text": "வணக்கம்"}})

    assert error is not None
    assert "already exists" in error
    assert output_path.read_text(encoding="utf-8") == "original"


def test_cli_unreadable_input_and_bad_args_exit_2(tmp_path, capsys):
    output_path = tmp_path / "ta.json"

    missing_code = cli.main(
        [str(tmp_path / "missing.json"), "-o", str(output_path), "--translator", "fake"]
    )
    bad_arg_code = cli.main(["--unknown-flag"])

    assert missing_code == 2
    assert bad_arg_code == 2
    assert not output_path.exists()
    assert capsys.readouterr().err
