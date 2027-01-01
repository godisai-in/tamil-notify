# Glossary Guide

The glossary provides approved Tamil renderings for recurring English terms in
notification templates. A translation backend can use its guidance to keep
those terms consistent.

The current project does not include a translation backend. The glossary does
not translate text or replace words in an existing translation; it exposes
lookups and deterministic guidance for a future translator to consume.

## Current approved terms

| English term | Tamil rendering |
| --- | --- |
| OTP | ஓ.டி.பி |
| order | ஆர்டர் |
| payment | கட்டணம் |

These entries are the approved initial terms. English variants are not
configured, so looking up `orders` will not match `order`.

## Using the glossary

```python
from tamil_notify.glossary import DEFAULT_GLOSSARY

tamil_term = DEFAULT_GLOSSARY.lookup("payment")
guidance = DEFAULT_GLOSSARY.format_guidance()
```

`lookup` is case-insensitive and ignores whitespace around the requested term.
It returns the approved rendering, or `None` if no matching term is configured.
`format_guidance` returns all entries in their configured order, which makes
its output stable for a caller to pass to a translation backend.

## Adding or changing terms

Create a `GlossaryEntry` for each approved English term and Tamil rendering,
then pass the entries to `Glossary`:

```python
from tamil_notify.glossary import Glossary, GlossaryEntry

glossary = Glossary(
    (
        GlossaryEntry("OTP", "ஓ.டி.பி"),
        GlossaryEntry("payment", "கட்டணம்"),
    )
)
```

Terms and renderings must be non-empty and have no leading or trailing
whitespace. A glossary cannot contain duplicate English terms, including
duplicates that differ only by letter case. Add variants as separate entries
only after their intended Tamil rendering has been approved.

## Tests

Run the focused glossary tests with:

```bash
pytest tests/test_glossary.py
```

Run the full project test suite with:

```bash
pytest
```
