"""Composition root for the production advisory probe families.

The advisory infrastructure (``lib.advisory_store``) is deliberately
feature-agnostic: it owns the registry mechanics (``register_probe`` /
``run_all_probes``) but knows about no specific probe. Something has to know the
full roster and register it before the roster runs, and that "something" is a
composition root — this module.

Two call sites run the roster and so must register it first:

- ``bin/prawduct-hook`` ``cmd_clear`` — the session-start advisory sync.
- ``lib.advisory_cmd.show_advisory`` — the on-demand ``advisory show`` evidence
  reconstruction, which re-runs the probes to recover a compacted entry's full
  citation list.

Before this module, each call site had to know the family list independently, and
the second one didn't — so ``show`` reconstructed against an empty registry and
silently no-op'd for *every* probe family. Homing the list here, imported by both
call sites, is the fix: one roster, no transcription, no call site left behind.

**Lazy imports inside :func:`register_all`.** Each ``*_probes`` module imports
names from ``advisory_store`` at module load. Importing those modules at *this*
module's top level would risk a partially-initialized import cycle
(``advisory_cmd`` imports this module; a probe module importing back through the
chain could see a half-built module). Deferring the imports into the function body
sidesteps it — by the time :func:`register_all` is *called*, every module is fully
importable.
"""

from __future__ import annotations


def register_all() -> None:
    """Register every production probe family into the advisory registry.

    Idempotent: ``register_probe`` overwrites by ``(feature, probe_type)``, so
    calling this twice in a process (session-start sync, then an ``advisory
    show``) simply re-registers the same probes. Registration order does not
    matter — the roster runs them all and each probe is independent.
    """
    from .backlog_probes import register as register_backlog
    from .upstream_probes import register as register_upstream
    from .api_versioning_probes import register as register_api_versioning
    from .gitignore_probes import register as register_gitignore
    from .install_reference_probes import register as register_install_reference
    from .norm_probes import register as register_norm
    from .coverage_probes import register as register_coverage
    from .stale_base_probes import register as register_stale_base
    from .gitattributes_probes import register as register_gitattributes
    from .change_record_probes import register as register_change_record
    from .retired_state_probes import register as register_retired_state
    from .onboarding_probes import register as register_onboarding
    from .adhoc_delegate_probes import register as register_adhoc_delegate
    from .oversized_state_probes import register as register_oversized_state
    from .stranded_branch_probes import register as register_stranded_branch
    from .evidence_size_probes import register as register_evidence_size
    from .git_hygiene_probes import register as register_git_hygiene
    from .work_unit_probes import register as register_work_unit
    from .testament_cache_probes import register as register_testament_cache
    from .testament_evidence_probes import register as register_testament_evidence
    from .stage_line_probes import register as register_stage_line
    from .flaky_test_probes import register as register_flaky_tests

    register_backlog()  # the backlog feature's probes (incl. legacy-backlog-format)
    register_upstream()  # upstream-bug-reporting receiving-side probe
    register_api_versioning()  # api-design versioning-undecided migration nudge
    register_gitignore()  # session-file .gitignore contract-drift nudge
    register_install_reference()  # committed install-reference (ref/autoUpdate) drift nudge
    register_norm()  # norm-lifecycle time-domain probes (docs/norms.md § Enforcement)
    register_coverage()  # structural-coverage strategy-class artifact probe
    register_stale_base()  # stale remote-base / unpromoted-release-prep nudge (COV-7K4N)
    register_gitattributes()  # change-log merge=union recommendation (top-append conflicts)
    register_change_record()  # change record still on the single-file log: move onto fragments
    register_retired_state()  # retired build_state.test_tracking strip nudge
    register_onboarding()  # plugin enabled but /prawduct:onboard (or a file-sync repo's /prawduct:migrate) never run
    register_adhoc_delegate()  # ad-hoc delegate worktree left unintegrated (its brief is the signal)
    register_oversized_state()  # governance files over this repo's size threshold
    register_evidence_size()  # clone-shared evidence store over its size threshold (#953)
    register_stranded_branch()  # #843: a branch checked out nowhere with commits no remote has; a finished, pushed, unmerged one
    register_git_hygiene()  # merged branches and dead worktrees whose removal loses nothing
    register_work_unit()  # plan-unbound-legacy: a plan governing through the retiring legacy window (#1050)
    register_testament_cache()  # causes that alone keep tests uncacheable, from testament's offline snapshot
    register_testament_evidence()  # testament in use, but no declared suite command runs it
    register_stage_line()  # #1309: the stage line's self-report sample is complete, for the owner's check decision
    register_flaky_tests()  # a flaky test still in the tree with no backlog item of its own
