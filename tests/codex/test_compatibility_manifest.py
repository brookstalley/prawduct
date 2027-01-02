"""Codex compatibility manifest: schema, evaluator, and the D-4 staleness fixture.

The evaluator contract is ``compatibility.evaluate(text, prawduct_version, codex_token)``
and ``compatibility.codex_bin()``. While ``status`` is ``experimental``, a Codex
token above ``max_tested_version`` warns and names both versions; it does not
halt. Below ``min_version``, on ``excluded_versions``, and for a prerelease,
skew, or unreadable manifest, the result is ``incompatible`` and names both
versions. A supported adapter at or above ``max_version_exclusive`` is
``incompatible``. The schema file stays under ``tests/codex/`` and is not an
adapter file.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ADAPTER_DIR = REPO / "adapters" / "codex"
SCHEMA_PATH = Path(__file__).with_name("compatibility.schema.json")
MANIFEST_PATH = ADAPTER_DIR / "compatibility.json"
_STABLE_MINOR = re.compile(r"^rust-v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.0$")

# Stable minors only. The patch and the prerelease are present so a counter
# that lets them move N is wrong. Six minors ahead of 0.180.0 is 0.186.0.
D4_TAGS = [
    "rust-v0.180.0",
    "rust-v0.181.0",
    "rust-v0.182.0",
    "rust-v0.183.0",
    "rust-v0.184.0",
    "rust-v0.185.0",
    "rust-v0.186.0",
    "rust-v0.180.4",
    "rust-v0.187.0-alpha.1",
]


def _load_compatibility():
    """Load the adapter module by path so the suite does not depend on packaging.

    Bytecode is left off for this load so importing the module does not drop a
    ``__pycache__`` into the adapter tree the packaging checks read.
    """
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        if str(ADAPTER_DIR) not in sys.path:
            sys.path.insert(0, str(ADAPTER_DIR))
        spec = importlib.util.spec_from_file_location(
            "codex_adapter_compatibility", ADAPTER_DIR / "compatibility.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.dont_write_bytecode = previous


compatibility = _load_compatibility()


def _product_version() -> str:
    """The canonical plugin version the manifest must name."""
    return (REPO / "plugin" / "VERSION").read_text(encoding="utf-8").strip()


def _manifest_text(**changes) -> str:
    """Shipped manifest text, with optional top-level or ``codex`` replacements."""
    data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    codex_changes = changes.pop("codex", {})
    data.update(changes)
    data["codex"].update(codex_changes)
    return json.dumps(data)


def _evaluate(token: str, *, prawduct_version: str | None = None, text: str | None = None):
    """Evaluate one token against the shipped manifest unless a case replaces it."""
    version = _product_version() if prawduct_version is None else prawduct_version
    body = MANIFEST_PATH.read_text(encoding="utf-8") if text is None else text
    return compatibility.evaluate(body, version, token)


def _names_both(message: str, left: str, right: str) -> None:
    """The halt or warn text has to name the two versions the operator compares."""
    assert left in message, message
    assert right in message, message


def _ref(schema: dict, ref: str) -> dict:
    """Resolve a local JSON Schema ``$ref``."""
    node = schema
    for part in ref.removeprefix("#/").split("/"):
        node = node[part]
    return node


def schema_errors(instance, schema: dict, *, root: dict | None = None, path: str = "$") -> list[str]:
    """Validate ``instance`` against the Draft 2020-12 keywords this manifest uses.

    The suite does not depend on a JSON Schema package. Keywords outside this
    manifest's schema are reported rather than ignored.
    """
    root = schema if root is None else root
    if "$ref" in schema:
        return schema_errors(instance, _ref(root, schema["$ref"]), root=root, path=path)
    errors = []
    known = {
        "$schema", "$id", "$defs", "$ref", "type", "additionalProperties", "required",
        "properties", "const", "enum", "minLength", "pattern", "items", "minimum",
    }
    unknown = set(schema) - known
    if unknown:
        errors.append(f"{path} uses unsupported keywords {sorted(unknown)}")
    if "const" in schema and instance != schema["const"]:
        errors.append(f"{path} must be {schema['const']!r}")
    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{path} must be one of {schema['enum']!r}")
    kind = schema.get("type")
    if kind == "object":
        if not isinstance(instance, dict):
            return errors + [f"{path} must be an object"]
        for key in schema.get("required", []):
            if key not in instance:
                errors.append(f"{path} is missing {key}")
        allowed = set(schema.get("properties", {}))
        if schema.get("additionalProperties") is False:
            for key in instance:
                if key not in allowed:
                    errors.append(f"{path} has unexpected {key}")
        for key, child in schema.get("properties", {}).items():
            if key in instance:
                errors.extend(schema_errors(instance[key], child, root=root, path=f"{path}.{key}"))
        return errors
    if kind == "array":
        if not isinstance(instance, list):
            return errors + [f"{path} must be an array"]
        item_schema = schema.get("items")
        if item_schema is not None:
            for index, item in enumerate(instance):
                errors.extend(schema_errors(item, item_schema, root=root, path=f"{path}[{index}]"))
        return errors
    if kind == "string":
        if not isinstance(instance, str):
            return errors + [f"{path} must be a string"]
        if len(instance) < schema.get("minLength", 0):
            errors.append(f"{path} is empty")
        pattern = schema.get("pattern")
        if pattern is not None and re.fullmatch(pattern, instance) is None:
            errors.append(f"{path} is not a stable MAJOR.MINOR.PATCH")
        return errors
    if kind == "integer":
        if isinstance(instance, bool) or not isinstance(instance, int):
            return errors + [f"{path} must be an integer"]
        if instance < schema.get("minimum", instance):
            errors.append(f"{path} is below {schema['minimum']}")
        return errors
    if kind is not None:
        errors.append(f"{path} has unsupported type {kind}")
    return errors


def stable_minors(tags: list[str]) -> list[tuple[int, int]]:
    """Stable ``rust-v0.X.0`` minors. Patches and prereleases do not count."""
    found = []
    for tag in tags:
        match = _STABLE_MINOR.fullmatch(tag)
        if match:
            found.append((int(match.group(1)), int(match.group(2))))
    return found


def minors_ahead(max_tested: str, newest: tuple[int, int]) -> int:
    """How many stable minors ``newest`` sits ahead of ``max_tested``."""
    match = re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", max_tested)
    if match is None:
        raise ValueError(max_tested)
    major, minor = int(match.group(1)), int(match.group(2))
    if newest[0] != major:
        raise ValueError(f"{max_tested} and {newest} are different majors")
    return newest[1] - minor


def drops_for_staleness(status: str, max_tested: str, tags: list[str], n: int) -> bool:
    """A supported adapter drops once it is ``n`` or more stable minors behind.

    Experimental status does not drop through this rule. ``n`` is the manifest's
    ``staleness_drop_back_releases`` (D-4, six).
    """
    if status != "supported":
        return False
    newest = max(stable_minors(tags))
    return minors_ahead(max_tested, newest) >= n


def test_shipped_manifest_matches_the_schema():
    """The shipped manifest is the schema's instance, including N = 6."""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    assert schema_errors(manifest, schema) == []
    assert manifest["status"] == "experimental"
    assert manifest["prawduct_version"] == _product_version()
    assert manifest["codex"]["staleness_drop_back_releases"] == 6
    assert manifest["codex"]["min_version"] == "0.180.0"
    assert manifest["codex"]["max_tested_version"] == "0.180.0"
    assert manifest["codex"]["max_version_exclusive"] == "0.181.0"


def test_schema_rejects_a_prerelease_and_an_extra_field():
    """The schema itself refuses a prerelease bound and a field it does not name."""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    manifest["codex"]["min_version"] = "0.180.0-alpha.1"
    assert schema_errors(manifest, schema)
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    manifest["notes"] = "no"
    assert schema_errors(manifest, schema)


def test_version_inside_range_is_supported():
    """The tested version is a match and says nothing."""
    result = _evaluate("0.180.0")
    assert result["status"] == "ok"
    assert result["message"] == ""


def test_experimental_status_does_not_reject_a_matching_pair():
    """``experimental`` does not turn the tested version into a halt."""
    result = _evaluate("0.180.0")
    assert result["status"] == "ok"
    assert result["message"] == ""


def test_patch_above_max_tested_warns_while_experimental():
    """A newer patch is above the tested version, so an experimental adapter warns."""
    result = _evaluate("0.180.9")
    assert result["status"] == "warn"
    _names_both(result["message"], _product_version(), "0.180.9")
    assert "0.180.0" in result["message"]
    assert "gate" in result["message"].lower()
    assert "running" in result["message"].lower()


def test_version_below_min_is_rejected():
    """Below ``min_version`` halts and names both versions."""
    result = _evaluate("0.179.9")
    assert result["status"] == "incompatible"
    _names_both(result["message"], _product_version(), "0.179.9")


def test_version_above_max_tested_warns_while_experimental():
    """Above the tested version warns, including past the old exclusive ceiling."""
    for token in ("0.181.0", "0.185.0"):
        result = _evaluate(token)
        assert result["status"] == "warn", token
        _names_both(result["message"], _product_version(), token)
        assert "0.180.0" in result["message"]
        assert "gate" in result["message"].lower()
        assert "running" in result["message"].lower()
        assert "incompatible" not in result["message"].lower()


def test_version_at_max_exclusive_is_incompatible_when_supported():
    """A supported adapter still halts at ``max_version_exclusive``."""
    text = _manifest_text(status="supported")
    result = _evaluate("0.181.0", text=text)
    assert result["status"] == "incompatible"
    _names_both(result["message"], _product_version(), "0.181.0")


def test_supported_patch_inside_the_exclusive_window_is_ok():
    """The experimental warn rule does not apply once status is ``supported``."""
    text = _manifest_text(status="supported")
    result = _evaluate("0.180.9", text=text)
    assert result["status"] == "ok"
    assert result["message"] == ""


def test_excluded_version_inside_range_is_rejected():
    """An excluded token inside the numeric window still halts."""
    text = _manifest_text(codex={"excluded_versions": ["0.180.1"]})
    result = _evaluate("0.180.1", text=text)
    assert result["status"] == "incompatible"
    _names_both(result["message"], _product_version(), "0.180.1")


def test_prerelease_token_is_rejected():
    """A prerelease is not a stable token and halts, naming both versions."""
    result = _evaluate("0.180.0-alpha.1")
    assert result["status"] == "incompatible"
    _names_both(result["message"], _product_version(), "0.180.0-alpha.1")


def test_leading_v_is_a_stable_token():
    """One leading ``v`` is stripped before the stable-token check."""
    result = _evaluate("v0.180.0")
    assert result["status"] == "ok", result
    assert result["message"] == ""


def test_prawduct_version_skew_names_both():
    """A manifest that names a different Prawduct release halts and names both."""
    result = _evaluate("0.180.0", prawduct_version="3.14.0")
    assert result["status"] == "incompatible"
    _names_both(result["message"], "3.14.1-dev", "3.14.0")


def test_corrupt_json_fails_closed():
    """Unreadable manifest text is incompatible and does not raise."""
    result = _evaluate("0.180.0", text="{")
    assert result["status"] == "incompatible"
    assert _product_version() in result["message"]
    assert "traceback" not in result["message"].lower()


def test_inverted_range_fails_closed():
    """``min <= max_tested < max_exclusive`` is required; a broken range halts."""
    text = _manifest_text(codex={
        "min_version": "0.180.0",
        "max_tested_version": "0.181.0",
        "max_version_exclusive": "0.181.0",
    })
    result = _evaluate("0.180.0", text=text)
    assert result["status"] == "incompatible"


def test_codex_bin_defaults_to_codex(monkeypatch):
    """An unset or empty override leaves the command name ``codex``."""
    monkeypatch.delenv("PRAWDUCT_CODEX_BIN", raising=False)
    assert compatibility.codex_bin() == "codex"
    monkeypatch.setenv("PRAWDUCT_CODEX_BIN", "")
    assert compatibility.codex_bin() == "codex"


def test_codex_bin_honors_env(monkeypatch):
    """``PRAWDUCT_CODEX_BIN`` is returned as given and is not resolved on ``PATH``."""
    shim = "/no/such/codex-shim"
    monkeypatch.setenv("PRAWDUCT_CODEX_BIN", shim)
    assert compatibility.codex_bin() == shim


def test_d4_counts_stable_minors_only_and_drops_at_six():
    """N = 6 stable minors. A supported adapter six behind drops; five behind does not."""
    assert stable_minors(D4_TAGS) == [
        (0, 180), (0, 181), (0, 182), (0, 183), (0, 184), (0, 185), (0, 186),
    ]
    assert drops_for_staleness("supported", "0.180.0", D4_TAGS, 6) is True
    five = [tag for tag in D4_TAGS if tag != "rust-v0.186.0"]
    assert drops_for_staleness("supported", "0.180.0", five, 6) is False
    assert drops_for_staleness("experimental", "0.180.0", D4_TAGS, 6) is False
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    assert manifest["codex"]["staleness_drop_back_releases"] == 6


def test_schema_file_is_not_shipped_in_the_adapter():
    """The schema is a test artifact. A copy under the adapter is a packaging leak."""
    leaked = list(ADAPTER_DIR.rglob("compatibility.schema.json"))
    assert leaked == []


def test_schema_version_boolean_and_manifest_leading_v_are_rejected():
    """Python True == 1 must not pass schema_version, and manifest bounds reject leading 'v'."""
    bad_bool = _manifest_text(schema_version=True)
    assert _evaluate("0.180.0", text=bad_bool)["status"] == "incompatible"
    bad_bound = _manifest_text(codex={"min_version": "v0.180.0"})
    assert _evaluate("0.180.0", text=bad_bound)["status"] == "incompatible"


def test_read_codex_version_uses_first_nonempty_line(monkeypatch):
    """Multi-line notices after the version line must not corrupt the version token."""
    class _Done:
        returncode = 0
        stdout = "\ncodex-cli 0.180.0\nnotice: update available 0.185.0\n"

    monkeypatch.setattr(compatibility.subprocess, "run", lambda *a, **k: _Done())
    assert compatibility.read_codex_version() == "0.180.0"
