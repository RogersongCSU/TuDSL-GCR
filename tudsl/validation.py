"""Read local JSON and validate the public TuDSL contracts offline."""

from functools import lru_cache
import json
import math
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schemas"
_FILENAMES = ("tudsl.schema.json", "tudsl.engineering.schema.json", "case.schema.json")


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"Duplicate JSON member {key!r}")
        obj[key] = value
    return obj


def _reject_constant(value):
    raise ValueError(f"Non-finite number {value!r} is outside the input domain")


def _read_float(token):
    value = float(token)
    if not math.isfinite(value):
        _reject_constant(token)
    return value


def read_json(path):
    """Reject duplicate keys, nonstandard NaN/Infinity and float overflow."""
    return json.loads(Path(path).read_text(encoding="utf-8-sig"),
                      object_pairs_hook=_unique_object, parse_float=_read_float,
                      parse_constant=_reject_constant)


@lru_cache(maxsize=1)
def _contracts():
    schemas = {name: read_json(SCHEMA_DIR / name) for name in _FILENAMES}
    registry = Registry()
    for name, schema in schemas.items():
        resource = Resource.from_contents(schema)
        registry = registry.with_resource(name, resource)
        if "$id" in schema:
            registry = registry.with_resource(schema["$id"], resource)
    return schemas, registry


def _path(parent, key):
    if isinstance(key, int):
        return f"{parent}[{key}]"
    return f"{parent}.{key}" if parent else str(key)


def _nonfinite(value, path):
    if isinstance(value, float) and not math.isfinite(value):
        yield {"path": path or "$", "message": "number must be finite", "value": repr(value)}
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _nonfinite(item, _path(path, key))
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from _nonfinite(item, _path(path, i))


def schema_errors(value, schema=None, path=""):
    """List structural issues. The default contract is the TuDSL transport schema."""
    schemas, registry = _contracts()
    validator = Draft202012Validator(
        schemas["tudsl.schema.json"] if schema is None else schema, registry=registry)
    errors = list(_nonfinite(value, path))
    for error in validator.iter_errors(value):
        location = path
        for key in error.absolute_path:
            location = _path(location, key)
        errors.append({"path": location or "$", "message": error.message,
                       "value": error.instance})
    return errors


def _validate(value, filename):
    schema = _contracts()[0][filename]
    errors = schema_errors(value, schema)
    if errors:
        raise ValueError("\n".join(f"{e['path']}: {e['message']}" for e in errors))


def validate_design(design, *, engineering=False):
    """Raise ValueError on a schema violation. Success does not imply completeness."""
    _validate(design, "tudsl.engineering.schema.json" if engineering else "tudsl.schema.json")


def validate_case(case):
    """Validate one synthetic case envelope and the structure of its two designs."""
    _validate(case, "case.schema.json")
