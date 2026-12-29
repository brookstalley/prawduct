"""Fail-closed Codex and Prawduct version compatibility checks."""

from __future__ import annotations

import json
import os
import re
import subprocess

VERSION_PATTERN = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")


def codex_bin() -> str:
    """Return the Codex executable configured for this adapter."""
    return os.environ.get("PRAWDUCT_CODEX_BIN") or "codex"


def _version(token: object, *, allow_leading_v: bool = False) -> tuple[int, int, int] | None:
    """Parse one strict stable semantic version token."""
    if not isinstance(token, str):
        return None
    if allow_leading_v and token.startswith("v"):
        token = token[1:]
    if not VERSION_PATTERN.fullmatch(token):
        return None
    return tuple(int(part) for part in token.split("."))  # type: ignore[return-value]


def evaluate(text: str, prawduct_version: str, codex_token: str) -> dict[str, str]:
    """Evaluate adapter manifest text against product and observed Codex versions.

    Returns ``{"status": "ok|warn|incompatible", "message": str}`` and fails
    closed for malformed manifests, invalid ranges, or version skew.
    """
    observed = _version(codex_token, allow_leading_v=True)
    try:
        manifest = json.loads(text)
        codex = manifest["codex"]
        manifest_prawduct = manifest["prawduct_version"]
        status = manifest["status"]
        minimum_text = codex["min_version"]
        tested_text = codex["max_tested_version"]
        exclusive_text = codex["max_version_exclusive"]
        excluded_text = codex["excluded_versions"]
        minimum = _version(minimum_text)
        tested = _version(tested_text)
        exclusive = _version(exclusive_text)
        excluded = [_version(item) for item in excluded_text]
        valid = (
            type(manifest.get("schema_version")) is int
            and manifest.get("schema_version") == 1
            and manifest.get("adapter") == "codex"
            and status in {"experimental", "supported"}
            and isinstance(manifest_prawduct, str)
            and bool(manifest_prawduct.strip())
            and minimum is not None and tested is not None and exclusive is not None
            and minimum <= tested < exclusive
            and isinstance(excluded_text, list) and all(item is not None for item in excluded)
        )
    except (KeyError, TypeError, ValueError, AttributeError):
        valid = False
        manifest_prawduct = "unknown"
        minimum_text = tested_text = exclusive_text = "unknown"
        status = "invalid"
        minimum = tested = exclusive = None
        excluded = []
    if not valid:
        return {"status": "incompatible", "message":
                f"Prawduct {prawduct_version} compatibility manifest is invalid; observed Codex {codex_token}."}
    if manifest_prawduct != prawduct_version:
        return {"status": "incompatible", "message":
                f"Prawduct version skew: manifest {manifest_prawduct}, running {prawduct_version}; observed Codex {codex_token}."}
    if observed is None:
        return {"status": "incompatible", "message":
                f"Prawduct {prawduct_version} cannot verify unparseable or prerelease Codex version {codex_token!r}."}
    if observed < minimum or observed in excluded:
        return {"status": "incompatible", "message":
                f"Prawduct {prawduct_version} requires Codex >= {minimum_text}; observed Codex {codex_token} is below minimum or excluded."}
    if status == "supported" and observed >= exclusive:
        return {"status": "incompatible", "message":
                f"Prawduct {prawduct_version} supports Codex below {exclusive_text}; observed Codex {codex_token}."}
    if status == "experimental" and observed > tested:
        return {"status": "warn", "message":
                f"Prawduct {prawduct_version} is experimental and tested through Codex {tested_text}; observed Codex {codex_token}. Experimental gates keep running."}
    return {"status": "ok", "message": ""}


def read_codex_version() -> str:
    """Return the Codex version token from the first output line, or 'unavailable'."""
    try:
        result = subprocess.run([codex_bin(), "--version"], capture_output=True,
                                text=True, timeout=5, check=False)
    except (OSError, ValueError, subprocess.SubprocessError):
        return "unavailable"
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    if result.returncode != 0 or not lines:
        return "unavailable"
    tokens = lines[0].split()
    return tokens[-1] if tokens else "unavailable"
