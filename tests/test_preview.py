"""Tests for the standalone template preview page."""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PREVIEW_HTML = ROOT / "web" / "preview.html"
EN_JSON = ROOT / "templates" / "en.json"
PLACEHOLDER_RE = re.compile(r"\{([A-Za-z][A-Za-z0-9_]*)\}")


class _PreviewHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.meta_tags: list[dict[str, str | None]] = []
        self.inputs: list[dict[str, str | None]] = []
        self.ids: set[str] = set()
        self.external_refs: list[str] = []
        self.inline_scripts: list[str] = []
        self.inline_styles: list[str] = []
        self._in_script = False
        self._in_style = False
        self._buffer: list[str] = []

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        attr_map = dict(attrs)
        element_id = attr_map.get("id")
        if element_id:
            self.ids.add(element_id)

        if tag == "meta":
            self.meta_tags.append(attr_map)
        elif tag == "input":
            self.inputs.append(attr_map)
        elif tag == "script":
            src = attr_map.get("src")
            if src:
                self.external_refs.append(src)
            else:
                self._in_script = True
                self._buffer = []
        elif tag == "style":
            self._in_style = True
            self._buffer = []
        elif tag == "link":
            href = attr_map.get("href")
            if href:
                self.external_refs.append(href)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._in_script:
            self.inline_scripts.append("".join(self._buffer))
            self._in_script = False
            self._buffer = []
        elif tag == "style" and self._in_style:
            self.inline_styles.append("".join(self._buffer))
            self._in_style = False
            self._buffer = []

    def handle_data(self, data: str) -> None:
        if self._in_script or self._in_style:
            self._buffer.append(data)


def _parse_preview() -> tuple[str, _PreviewHTMLParser]:
    html = PREVIEW_HTML.read_text(encoding="utf-8")
    parser = _PreviewHTMLParser()
    parser.feed(html)
    parser.close()
    return html, parser


def test_preview_is_self_contained_html_with_expected_controls():
    html, parser = _parse_preview()

    assert html.lstrip().startswith("<!DOCTYPE html>")
    assert parser.external_refs == []
    assert "http://" not in html and "https://" not in html
    assert len(parser.inline_scripts) == 1
    assert len(parser.inline_styles) == 1

    viewport = [
        tag for tag in parser.meta_tags if tag.get("name") == "viewport"
    ]
    assert len(viewport) == 1
    assert "width=device-width" in (viewport[0].get("content") or "")

    file_inputs = [
        item for item in parser.inputs if item.get("type") == "file"
    ]
    search_inputs = [
        item for item in parser.inputs if item.get("type") == "search"
    ]
    assert len(file_inputs) == 2
    assert len(search_inputs) == 1
    assert {"en-file", "ta-file", "search-input", "en-text", "ta-text"} <= parser.ids


def test_preview_uses_safe_dom_apis_and_makes_no_network_calls():
    html, parser = _parse_preview()
    script = parser.inline_scripts[0]

    for forbidden in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "fetch(",
        "XMLHttpRequest",
        "sendBeacon",
    ):
        assert forbidden not in html

    assert "textContent" in script
    assert "createTextNode" in script


def test_preview_supports_required_checks_and_mobile_layout():
    _, parser = _parse_preview()
    script = parser.inline_scripts[0]
    styles = parser.inline_styles[0]

    assert r"\{([A-Za-z][A-Za-z0-9_]*)\}" in script
    assert "No translation" in script
    assert "JSON.parse" in script
    assert "state[kind] = null" in script
    assert "@media (max-width: 768px)" in styles


def test_english_templates_match_documented_placeholder_syntax():
    templates = json.loads(EN_JSON.read_text(encoding="utf-8"))
    for template_id, entry in templates.items():
        stripped = PLACEHOLDER_RE.sub("", entry["text"])
        assert "{" not in stripped and "}" not in stripped, template_id
