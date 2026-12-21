from pathlib import Path

import pytest

from quant_terminal.tooling.ts_types import UnsupportedSchemaError, generate, ts_type

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    ("schema", "expected"),
    [
        ({"type": "string"}, "string"),
        ({"type": "string", "format": "date"}, "string"),
        ({"type": "integer"}, "number"),
        ({"type": "number"}, "number"),
        ({"type": "boolean"}, "boolean"),
        ({"type": "array", "items": {"type": "string"}}, "string[]"),
        (
            {"type": "array", "items": {"anyOf": [{"type": "number"}, {"type": "null"}]}},
            "(number | null)[]",
        ),
        ({"anyOf": [{"$ref": "#/components/schemas/X"}, {"type": "null"}]}, "X | null"),
        ({"type": "object", "additionalProperties": {"type": "integer"}}, "Record<string, number>"),
        ({"type": "object"}, "Record<string, unknown>"),
        ({"enum": ["bransch", "marknad"]}, '"bransch" | "marknad"'),
        ({"const": "USD"}, '"USD"'),
        ({"title": "Input"}, "unknown"),
        ({}, "unknown"),
        (
            {"allOf": [{"$ref": "#/components/schemas/A"}, {"$ref": "#/components/schemas/B"}]},
            "A & B",
        ),
    ],
)
def test_ts_type(schema: dict[str, object], expected: str) -> None:
    assert ts_type(schema) == expected


def test_objekt_med_valfria_falt_och_beskrivning() -> None:
    schema = {
        "type": "object",
        "properties": {
            "id": {"type": "string", "description": "Id"},
            "note": {"type": "string"},
            "odd-key": {"type": "number"},
        },
        "required": ["id"],
    }
    assert ts_type(schema) == (
        '{\n  /** Id */\n  id: string;\n  note?: string;\n  "odd-key"?: number;\n}'
    )


def test_okand_konstruktion_stoppar() -> None:
    with pytest.raises(UnsupportedSchemaError):
        ts_type({"type": "tuple-av-okant-slag"})


def test_generate_sorterar_och_exporterar() -> None:
    out = generate(
        {
            "components": {
                "schemas": {
                    "B": {
                        "type": "object",
                        "properties": {"x": {"type": "string"}},
                        "required": ["x"],
                    },
                    "A": {"type": "string", "description": "En sträng.\nMer text."},
                }
            }
        }
    )
    assert out.index("export type A") < out.index("export type B")
    assert "/** En sträng. */" in out
    assert out.startswith("// Genererad av `make api-types`")


def test_frontendens_typer_ar_aktuella() -> None:
    """Samma kontroll som make api-types-check, så att den även syns i testerna."""
    from quant_terminal.cli import _openapi_schema  # noqa: PLC0415

    current = (REPO / "frontend" / "src" / "api" / "schema.ts").read_text(encoding="utf-8")
    assert current == generate(_openapi_schema()), "kör: make api-types"
