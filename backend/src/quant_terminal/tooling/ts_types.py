"""Genererar TypeScript-typer från API:ets OpenAPI-schema.

Frontend och backend delar då samma typer, och `make check` stoppar om de har glidit
isär. Generatorn täcker det som våra Pydantic-modeller ger i schemat: objekt, listor,
ordböcker, nullbara fält (anyOf med null), referenser, enum och konstanter.
"""

from __future__ import annotations

import json
import re
from typing import Any

HEADER = (
    "// Genererad av `make api-types` från backendens OpenAPI-schema. Ändra inte för hand.\n"
    "/* eslint-disable */\n"
)

_IDENT = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")
_ANNOTATION_KEYS = frozenset({"title", "description", "default", "examples", "deprecated"})


class UnsupportedSchemaError(ValueError):
    """Schemat innehåller en konstruktion som generatorn inte hanterar."""


def _key(name: str) -> str:
    return name if _IDENT.fullmatch(name) else json.dumps(name)


_PRIMITIVES = {
    "integer": "number",
    "number": "number",
    "string": "string",
    "boolean": "boolean",
    "null": "null",
}


def _combined(schema: dict[str, Any], indent: str) -> str | None:
    """$ref, const, enum, anyOf/oneOf och allOf, eller None om inget av dem finns."""
    if "$ref" in schema:
        return str(schema["$ref"]).rsplit("/", 1)[-1]
    if "const" in schema:
        return json.dumps(schema["const"])
    if "enum" in schema:
        return " | ".join(json.dumps(v) for v in schema["enum"])
    for combinator in ("anyOf", "oneOf"):
        if combinator in schema:
            return " | ".join(dict.fromkeys(ts_type(s, indent) for s in schema[combinator]))
    if "allOf" in schema:
        return " & ".join(ts_type(s, indent) for s in schema["allOf"])
    return None


def _container(schema: dict[str, Any], indent: str) -> str | None:
    """Listor och objekt, eller None för andra scheman."""
    kind = schema.get("type")
    if kind == "array":
        item = ts_type(schema.get("items", {}), indent)
        return f"({item})[]" if " " in item else f"{item}[]"
    if "properties" in schema:
        return _object(schema, indent)
    if kind == "object":
        extra = schema.get("additionalProperties")
        value = ts_type(extra, indent) if isinstance(extra, dict) else "unknown"
        return f"Record<string, {value}>"
    return None


def ts_type(schema: dict[str, Any], indent: str = "") -> str:
    """TypeScript-typen för ett schemafragment."""
    combined = _combined(schema, indent)
    if combined is not None:
        return combined
    primitive = _PRIMITIVES.get(str(schema.get("type")))
    if primitive is not None:
        return primitive
    container = _container(schema, indent)
    if container is not None:
        return container
    if not set(schema) - _ANNOTATION_KEYS:
        return "unknown"  # schema utan typinformation, t.ex. {"title": "Input"}
    msg = f"schemat stöds inte: {json.dumps(schema)[:120]}"
    raise UnsupportedSchemaError(msg)


def _object(schema: dict[str, Any], indent: str) -> str:
    required = set(schema.get("required", []))
    inner = indent + "  "
    lines = ["{"]
    for name, prop in schema["properties"].items():
        if desc := prop.get("description"):
            lines.append(f"{inner}/** {desc} */")
        optional = "" if name in required else "?"
        lines.append(f"{inner}{_key(name)}{optional}: {ts_type(prop, inner)};")
    lines.append(f"{indent}}}")
    return "\n".join(lines)


def generate(openapi: dict[str, Any]) -> str:
    """Hela TypeScript-filen: en exporterad typ per komponentschema, sorterade."""
    schemas: dict[str, Any] = openapi.get("components", {}).get("schemas", {})
    out = [HEADER]
    for name in sorted(schemas):
        schema = schemas[name]
        if desc := schema.get("description"):
            out.append(f"/** {desc.strip().splitlines()[0]} */")
        out.append(f"export type {name} = {ts_type(schema)};\n")
    return "\n".join(out)
