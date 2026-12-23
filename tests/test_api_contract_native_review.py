"""The CLI contract names every verb and flag of the paired native review's surface (#1355).

The contract says exit codes are the contract, so an undocumented verb is an undocumented contract,
and prose describing a CLI drifts as verbs are added. This reads the verbs and flags from the
dispatcher's own usage string, and the consolidation flags from the constants its handler reads, so a
verb or flag added later fails here until the contract names it.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "plugin"))
from lib import critic_consolidate as cc  # noqa: E402

HOOK = (REPO / "plugin" / "bin" / "prawduct-hook").read_text()
CONTRACT = (REPO / ".prawduct" / "artifacts" / "api-contract.md").read_text()


def _native_review_usage() -> str:
    start = HOOK.index("def cmd_native_review(")
    block = HOOK[start: HOOK.index("\ndef ", start + 1)]
    usage = re.search(r'usage = \((.*?)\n    \)', block, re.S).group(1)
    return "".join(re.findall(r'"(.*?)"', usage))


def _verbs_and_flags() -> "tuple[list[str], list[str]]":
    usage = _native_review_usage().split("native-review", 1)[1]
    verbs = [part.strip().split()[0] for part in usage.split("|")]
    flags = sorted(set(re.findall(r"--[a-z-]+", usage)))
    return verbs, flags


def test_the_usage_is_read():
    verbs, flags = _verbs_and_flags()
    assert {"prepare", "record", "show", "brief", "submit"} <= set(verbs), verbs
    assert {"--text-file", "--wait", "--partial-file"} <= set(flags), flags


def test_every_native_review_verb_is_in_the_contract():
    verbs, _flags = _verbs_and_flags()
    missing = [v for v in verbs if f"`native-review {v}" not in CONTRACT]
    assert not missing, f"api-contract.md does not document native-review {missing}"


def test_every_native_review_flag_is_in_the_contract():
    _verbs, flags = _verbs_and_flags()
    missing = [f for f in flags if f not in CONTRACT]
    assert not missing, f"api-contract.md does not document {missing}"


def _critic_consolidate_flags() -> "list[str]":
    start = HOOK.index("def cmd_critic_consolidate(")
    body = HOOK[start: HOOK.index("\ndef ", start + 1)]
    names = sorted(set(re.findall(r"critic_consolidate\.([A-Z_]+_FLAG)\b", body)))
    return [getattr(cc, name) for name in names]


def test_every_critic_consolidate_flag_is_in_the_contract():
    flags = _critic_consolidate_flags()
    assert {"--tree-changed-by-builder", "--without-native"} <= set(flags), flags
    missing = [f for f in flags if f not in CONTRACT]
    assert not missing, f"api-contract.md does not document critic-consolidate {missing}"
