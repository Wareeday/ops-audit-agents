"""Offline regression tests for the model response JSON extraction helper."""

import json

import pytest

from app.llm import _extract_json


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param('{"ok": true}', '{"ok": true}', id="plain"),
        pytest.param('  {"ok": true}\n', '{"ok": true}', id="whitespace"),
        pytest.param('```json\n{"ok": true}\n```', '{"ok": true}', id="json-fence"),
        pytest.param('```\n{"ok": true}\n```', '{"ok": true}', id="unlabelled-fence"),
        pytest.param('Result: {"ok": true} End.', '{"ok": true}', id="surrounding-prose"),
        pytest.param(
            'Response:\n```json\n{"nested": {"ok": true}}\n```\nDone.',
            '{"nested": {"ok": true}}',
            id="nested-with-prose-and-fences",
        ),
    ],
)
def test_extract_json_valid_object(text, expected):
    extracted = _extract_json(text)
    assert extracted == expected
    assert json.loads(extracted) == json.loads(expected)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("", "", id="empty"),
        pytest.param(" \n\t", "", id="whitespace-only"),
        pytest.param("not JSON", "not JSON", id="no-object"),
        pytest.param('{"ok":', '{"ok":', id="missing-closing-brace"),
        pytest.param('Result: {"ok": }', '{"ok": }', id="invalid-object"),
        pytest.param('{"ok": true} {"ok": false}', '{"ok": true} {"ok": false}', id="multiple-objects"),
    ],
)
def test_extract_json_does_not_repair_malformed_text(text, expected):
    # Extraction is deliberately not validation: incomplete or malformed text
    # stays invalid, and structured() leaves validation/retry to Pydantic.
    extracted = _extract_json(text)
    assert extracted == expected
    with pytest.raises(json.JSONDecodeError):
        json.loads(extracted)
