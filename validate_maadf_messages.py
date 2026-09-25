#!/usr/bin/env python3
"""Offline MAADF JSON Schema validator for the schema subset used in v1.0.

Supports the structural keywords present in the supplied contract, including
role-dependent if/then branches. No third-party packages or network required.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


SUPPORTED = {"$schema", "$id", "title", "description", "type", "properties",
             "required", "additionalProperties", "allOf", "if", "then",
             "items", "minItems", "maxItems", "enum", "const", "format"}


def type_matches(value: Any, expected: str) -> bool:
    return {
        "object": isinstance(value, dict),
        "array": isinstance(value, list),
        "string": isinstance(value, str),
        "boolean": isinstance(value, bool),
        "null": value is None,
        "number": isinstance(value, (int, float)) and not isinstance(value, bool),
        "integer": isinstance(value, int) and not isinstance(value, bool),
    }.get(expected, True)


def validate(value: Any, schema: dict, path: str = "$", strict_format: bool = True) -> list[str]:
    errors: list[str] = []
    stype = schema.get("type")
    if stype is not None:
        allowed = stype if isinstance(stype, list) else [stype]
        if not any(type_matches(value, t) for t in allowed):
            return [f"{path}: expected type {' or '.join(allowed)}, got {type(value).__name__}"]
    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: must equal {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: value {value!r} is outside the allowed enum")
    if isinstance(value, str) and schema.get("format") == "date-time":
        try:
            if not re.search(r"(Z|[+-]\d\d:\d\d)$", value):
                raise ValueError("timezone required")
            datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
        except ValueError:
            if strict_format:
                errors.append(f"{path}: expected ISO 8601 date-time with timezone")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}: missing required property {key!r}")
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            for key in value:
                if key not in props:
                    errors.append(f"{path}.{key}: additional property is not allowed")
        for key, child_schema in props.items():
            if key in value:
                errors.extend(validate(value[key], child_schema, f"{path}.{key}", strict_format))
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{path}: has {len(value)} items; minimum is {schema['minItems']}")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{path}: has {len(value)} items; maximum is {schema['maxItems']}")
        item_schema = schema.get("items")
        if item_schema:
            for i, item in enumerate(value):
                errors.extend(validate(item, item_schema, f"{path}[{i}]", strict_format))
    for branch in schema.get("allOf", []):
        condition_errors = validate(value, branch.get("if", {}), path, strict_format)
        if not condition_errors:
            errors.extend(validate(value, branch.get("then", {}), path, strict_format))
    unsupported = set(schema) - SUPPORTED
    if unsupported:
        errors.append(f"{path}: unsupported schema keywords: {', '.join(sorted(unsupported))}")
    return errors


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as f:
        return json.load(f)


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate MAADF agent messages against the supplied JSON Schema.")
    parser.add_argument("input", type=Path, help="A message object/array, a JSONL file, or the approved examples file")
    parser.add_argument("--schema", type=Path, default=(Path(__file__).parent / "MAADF_Message_Contract_Schema_v1.0.schema.json") if (Path(__file__).parent / "MAADF_Message_Contract_Schema_v1.0.schema.json").exists() else (Path(__file__).parent.parent / "MAADF_Message_Contract_Schema_v1.0.schema.json"))
    parser.add_argument("--messages-key", default="messages", help="Object key containing messages (default: messages)")
    parser.add_argument("--strict-format", action="store_true", help="Reject malformed date-time fields")
    parser.add_argument("--report", type=Path, help="Write a JSON report")
    args = parser.parse_args()
    try:
        schema = load_json(args.schema)
        raw = load_json(args.input)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 2
    if isinstance(raw, dict) and args.messages_key in raw:
        messages = raw[args.messages_key]
    elif isinstance(raw, list):
        messages = raw
    else:
        messages = [raw]
    if not isinstance(messages, list):
        print(f"Input error: {args.messages_key} must be an array", file=sys.stderr)
        return 2
    results = []
    for i, message in enumerate(messages, 1):
        errors = validate(message, schema, strict_format=args.strict_format)
        results.append({"index": i, "message_id": message.get("message_id") if isinstance(message, dict) else None,
                        "role_id": message.get("role_id") if isinstance(message, dict) else None,
                        "valid": not errors, "errors": errors})
    valid_count = sum(r["valid"] for r in results)
    report = {"schema": str(args.schema.name), "input": str(args.input.name), "messages": len(results),
              "valid": valid_count, "invalid": len(results)-valid_count, "results": results}
    output = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        args.report.write_text(output + "\n", encoding="utf-8")
    print(f"MAADF validation: {valid_count}/{len(results)} valid; {len(results)-valid_count} invalid")
    for item in results:
        state = "PASS" if item["valid"] else "FAIL"
        print(f"{state} #{item['index']} {item['message_id'] or '(no message_id)'} [{item['role_id'] or '?'}]")
        for error in item["errors"]:
            print(f"  - {error}")
    return 0 if valid_count == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())

