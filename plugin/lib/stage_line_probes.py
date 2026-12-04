"""Post-sync advisory: the stage line's self-report sample is complete (#1309).

The owner ruled (2026-12-04) that the model writes each turn's ``Stage:`` line
unchecked, and that a check comes only if the self-report proves unreliable.
The Stop hook measures it (``lib/stage_line.measure``) until a plugin version
holds ``stage_line.SAMPLE_SIZE`` turns; this probe is what tells the owner the
result, so the measurement has a reader and the decision gets made.

Silent unless the repo's switch is on, so a repo without the line never pays
for the store read. Evidence is the fixed name plus the version, never a rate:
a rate in it would mint a new id as the numbers moved and un-dismiss a decision
already taken (the ``oversized_state_probes`` rule), while a new version's
sample is a new question and earns a new advisory.

Registered at the composition root (``lib/probe_families.register_all``).
"""

from __future__ import annotations

from pathlib import Path

from .advisory_store import AdvisoryCandidate, Codebase, ProjectState, register_probe
from .core import log

FEATURE = "governance"
PROBE_TYPE = "stage-line-sample-complete"
PROBE_VERSION = 1


def _rate(n: int, of: int) -> str:
    return f"{n} of {of} ({round(100 * n / of)}%)" if of else f"{n} of 0"


def probe_stage_line_sample(state: ProjectState, codebase: Codebase):
    """One advisory when this plugin version's stage-line sample is complete."""
    from . import evidence, stage_line  # noqa: PLC0415 — lazy; keeps probe registration light

    root = Path(codebase.root)
    if not stage_line.is_on(root):
        return []
    read = evidence.read_facts(root)
    if read.get("status") == "error":
        log(f"NOTE: the stage-line sample could not be read ({read.get('reason')}).")
        return None  # could not look — not "nothing to report"
    version = stage_line.current_bucket()
    facts = [f for f in stage_line.records(read.get("facts") or []) if stage_line.bucket_of(f) == version]
    summary = stage_line.summary(facts)
    if not summary["complete"]:
        return []
    reasons, directions, compared = summary["by_reason"], summary["by_direction"], summary["compared"]
    by_stage = "; ".join(
        f"{stage}: stated, not observed {c['stated_not_observed']}, observed, not stated "
        f"{c['observed_not_stated']}"
        for stage, c in summary["by_stage"].items()
        if c["stated_not_observed"] or c["observed_not_stated"]
    ) or "none"
    return [
        AdvisoryCandidate(
            type=PROBE_TYPE,
            evidence=("stage-line", version),
            trigger_summary=(
                f"the stage line's sample for plugin {version} is complete: {summary['turns']} turns "
                f"measured, {compared} of them comparing a stated stage with what the Stop hook "
                f"observed. A stage the hook saw but the turn did not state (a model miss): "
                f"{_rate(directions['observed_not_stated'], compared)} of compared turns. A stage "
                f"the turn stated but the hook did not see (a model error, or something the hook "
                f"cannot see): {_rate(directions['stated_not_observed'], compared)}. The line was "
                f"missing in {_rate(reasons[stage_line.ABSENT], summary['turns'])} of turns and "
                f"unreadable in {_rate(reasons[stage_line.MALFORMED], summary['turns'])}. By stage: "
                f"{by_stage}"
            ),
            owner_action=(
                "Decide whether the model's own stage is reliable enough, or whether the Stop hook "
                "should check it against what it observes. Weigh the model-miss rate most: a "
                "stated-but-not-observed stage can be work the hook cannot see. Dismiss this to "
                "keep the self-report as it is."
            ),
            recommended_action="prawduct-hook stats",
            priority="info",
        )
    ]


def register() -> None:
    """Register the stage-line sample probe. Idempotent."""
    register_probe(FEATURE, PROBE_TYPE, PROBE_VERSION, probe_stage_line_sample)
