"""`file-upstream` — the outbound payload, its digest, and the preview arm.

Unit coverage for `lib/backlog/upstream.py` plus the CLI preview it backs. The
XP7 *contract* — the five checks that make a filing refusable — is asserted
separately in `tests/preferences/test_no_upstream_content_egress.py`, which is
the enforcement home `project-preferences.md` points at; this file covers the
composition those checks guard.

The payload assertions are **exact-byte** rather than shape checks on purpose.
"Sent == previewed" is the guarantee the digest exists to make, and a shape
assertion ("the body has a Found in section") passes unchanged while the bytes
drift underneath it — which is precisely the failure that would let a reviewer
approve one payload and a send transmit another.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT / "plugin") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "plugin"))
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from lib import core  # noqa: E402
from lib.backlog import cli, encode, upstream  # noqa: E402
from tests.fakes.fake_github import FakeGitHub  # noqa: E402

# A pinned report, and the exact bytes it renders to. `found_in` is passed
# explicitly so the fixture does not move when the plugin version does.
_TITLE = "gate blocks on in-flight background work"
_BODY = (
    "### Problem\n\n"
    "A gate blocks while background work is still producing the diff.\n\n"
    "### Expected\n\n"
    "It defers and re-arms when the work lands."
)
_COMPONENT = "stop-hook"
_FOUND_IN = "3.2.0"

_EXPECTED_TITLE = "[prawduct] stop-hook: gate blocks on in-flight background work"
_EXPECTED_BODY = (
    "### Component\n\n"
    "stop-hook\n\n"
    "### Found in\n\n"
    "prawduct v3.2.0 (plugin)\n\n"
    "### Problem\n\n"
    "A gate blocks while background work is still producing the diff.\n\n"
    "### Expected\n\n"
    "It defers and re-arms when the work lands.\n\n"
    "```prawduct\n"
    "v: 1\n"
    "found_in: 3.2.0\n"
    "source-key: sha256:2a566c44f68b6f0414f8b3dfb73ffb7a2e754d5e1351dacf53ab1bddd4419298\n"
    "```"
)
# Both hashes moved deliberately in #763, when the submitter left the source-key.
_EXPECTED_DIGEST = "sha256:a3ff502d92806c3d9fde895b5ded5235df076364731c790489a6484d283c0a71"


def _payload(**overrides):
    kwargs = {
        "title": _TITLE,
        "body": _BODY,
        "component": _COMPONENT,
        "found_in": _FOUND_IN,
    }
    kwargs.update(overrides)
    return upstream.build_payload(**kwargs)


class TestThePayloadBytes:
    def test_the_rendered_payload_is_byte_for_byte_what_the_design_specifies(self):
        """The pin. Every byte here is a byte that would cross an owner boundary."""
        payload = _payload()

        assert payload == {
            "repo": "brookstalley/prawduct",
            "title": _EXPECTED_TITLE,
            "body": _EXPECTED_BODY,
            "labels": [],
        }

    def test_the_digest_is_the_pinned_value_for_the_pinned_payload(self):
        """Pinned absolutely, not recomputed from the payload under test: a digest
        asserted as `payload_digest(payload)` agrees with itself no matter how
        badly either side has drifted."""
        assert upstream.payload_digest(_payload()) == _EXPECTED_DIGEST

    def test_the_issue_lands_label_less(self):
        """A non-collaborator filer cannot set labels (XP6), so a payload carrying
        them works for the dogfood case and fails for the case the design serves.
        Triage applies the taxonomy on the receiving side."""
        assert _payload()["labels"] == []

    def test_a_missing_component_drops_its_segment_rather_than_emitting_an_empty_one(self):
        payload = _payload(component="")

        assert payload["title"] == f"[prawduct] {_TITLE}"
        assert "### Component" not in payload["body"]
        assert payload["body"].startswith("### Found in")


class TestTheDigestTracksEveryByte:
    def test_two_renders_of_the_same_input_digest_identically(self):
        """Determinism is what lets a send re-render and compare rather than trust
        the caller's token."""
        assert upstream.payload_digest(_payload()) == upstream.payload_digest(_payload())

    @pytest.mark.parametrize(
        "overrides",
        [
            {"title": _TITLE + "."},
            {"body": _BODY + "!"},
            {"component": "stop-hooks"},
            {"found_in": "3.2.1"},
            {"target": "someone/else"},
        ],
        ids=["title", "body", "component", "found_in", "target"],
    )
    def test_changing_any_input_changes_the_digest(self, overrides):
        """Including the target: digesting the body alone would let a payload
        approved for prawduct's tracker be sent to a different repo."""
        assert upstream.payload_digest(_payload(**overrides)) != _EXPECTED_DIGEST

    def test_surrounding_whitespace_normalizes_away_rather_than_forking_the_digest(self):
        """Not a hole — the digest covers the RENDERED payload, and rendering trims
        the authored prose. Preview and send therefore agree even when a caller
        passes the body back with a stray newline, which is the difference between
        a digest that survives a round-trip through a skill and one that does not."""
        assert upstream.payload_digest(_payload(body=f"\n  {_BODY}  \n")) == _EXPECTED_DIGEST

    def test_the_title_and_the_body_cannot_be_confused_for_one_another(self):
        """The source-key's inputs are separated, so no two distinct pairs
        concatenate to the same bytes — an unseparated digest would collapse two
        different reports onto one issue and silently lose the second."""
        assert upstream.source_key(title="ab", body="c") != upstream.source_key(
            title="a", body="bc"
        )


class TestTheSourceKeyNamesNoSubmitter:
    """#763 — the key once digested the submitter `owner/repo` beside the title
    and body the issue publishes verbatim, which made it a confirmation oracle for
    that one unknown input. The key now carries nothing the issue does not show."""

    def _key(self, payload):
        return encode.parse_block(payload["body"]).get("source-key")

    def test_two_submitters_filing_one_report_stamp_one_key(self, tmp_path, monkeypatch):
        keys = []
        for identity in (("acme/widget",), ("other/thing",)):
            monkeypatch.setattr(upstream, "resolve_self_identity", lambda _d, i=identity: i)
            payload, _digest = upstream.render_preview(
                tmp_path, title=_TITLE, body=_BODY, component=_COMPONENT
            )
            keys.append(self._key(payload))
        assert keys[0] and keys[0].startswith("sha256:")
        assert keys[0] == keys[1]

    def test_the_published_title_and_body_alone_reproduce_the_key(self):
        payload = _payload()
        report = payload["body"].split("\n\n```prawduct")[0]
        recomputed = "sha256:" + hashlib.sha256(
            payload["title"].encode("utf-8") + b"\x00" + report.encode("utf-8") + b"\x00"
        ).hexdigest()
        assert self._key(payload) == recomputed


class TestFoundInIsSourcedNeverGuessed:
    def test_it_reads_the_real_manifest(self, tmp_path):
        manifest = tmp_path / ".claude-plugin"
        manifest.mkdir()
        (manifest / "plugin.json").write_text(json.dumps({"version": "9.9.9"}), encoding="utf-8")

        assert upstream.plugin_version(tmp_path) == "9.9.9"

    def test_the_running_plugins_version_resolves(self):
        """The default root is the shipped plugin, so a filing from a real install
        reports the version that install is actually running."""
        assert upstream.plugin_version() != upstream.VERSION_UNKNOWN

    @pytest.mark.parametrize(
        "content", [None, "not json at all", json.dumps({}), json.dumps({"version": ""})],
        ids=["absent", "unparseable", "no-version-key", "empty-version"],
    )
    def test_every_unreadable_manifest_degrades_to_unknown(self, tmp_path, content):
        """Never a guess. A recalled or inferred version sends triage to the wrong
        code; an honest `(unknown)` costs one question."""
        if content is not None:
            manifest = tmp_path / ".claude-plugin"
            manifest.mkdir()
            (manifest / "plugin.json").write_text(content, encoding="utf-8")

        assert upstream.plugin_version(tmp_path) == upstream.VERSION_UNKNOWN

    def test_an_unknown_version_is_not_dressed_up_as_a_version_string(self):
        """`prawduct v(unknown)` reads like a version and invites being treated as
        one."""
        payload = _payload(found_in=upstream.VERSION_UNKNOWN)

        assert "prawduct (unknown) (plugin)" in payload["body"]
        assert "v(unknown)" not in payload["body"]
        assert "found_in: (unknown)" in payload["body"]


class TestADevelopmentBuildNamesItsCommit:
    """#1141-R11: a `-dev` version names a line of development, not a tree, so
    the Found-in label of a report filed from one carries the plugin tree's
    commit. A released version keeps its bare label, and the trimmed block's
    `found_in` stays the bare version (a machine-read field)."""

    def _git(self, root: Path, *args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(root), *args], cwd=str(root),
            capture_output=True, text=True, check=True,
        ).stdout.strip()

    def _tree(self, tmp_path: Path) -> "tuple[Path, str]":
        """A plugin checkout: its `VERSION` tracked, as a real one's is."""
        root = tmp_path / "plugin-tree"
        root.mkdir()
        self._git(root, "init", "-q")
        (root / "VERSION").write_text("3.9.1-dev\n")
        self._git(root, "add", "VERSION")
        self._git(root, "commit", "-qm", "c")
        return root, self._git(root, "rev-parse", "HEAD")[:12]

    def test_a_dev_build_in_its_checkout_reads_its_commit(self, tmp_path):
        root, short = self._tree(tmp_path)
        assert upstream.plugin_build("3.9.1-dev", root) == short
        assert upstream.version_label("3.9.1-dev", short) == f"prawduct v3.9.1-dev (plugin, build {short})"

    def test_uncommitted_plugin_changes_read_dirty(self, tmp_path):
        """The normal state of a development checkout: a clean HEAD is not the
        code that ran."""
        root, short = self._tree(tmp_path)
        (root / "VERSION").write_text("3.9.1-dev edited\n")
        assert upstream.plugin_build("3.9.1-dev", root) == f"{short}+dirty"

    def test_a_plugin_root_inside_an_unrelated_repo_reads_none(self, tmp_path):
        """A `-dev` copy inside a version-controlled home directory must not
        publish that repository's commit as its build."""
        home = tmp_path / "home"
        home.mkdir()
        self._git(home, "init", "-q")
        (home / "dotfile").write_text("x\n")
        self._git(home, "add", "dotfile")
        self._git(home, "commit", "-qm", "home")
        plugin = home / "cache" / "prawduct"
        plugin.mkdir(parents=True)
        (plugin / "VERSION").write_text("3.9.1-dev\n")  # present, not tracked
        assert upstream.plugin_build("3.9.1-dev", plugin) is None

    def test_a_released_version_reads_none(self, tmp_path):
        root, _short = self._tree(tmp_path)
        assert upstream.plugin_build("3.9.0", root) is None
        assert upstream.version_label("3.9.0") == "prawduct v3.9.0 (plugin)"

    def test_an_unknown_version_reads_none(self, tmp_path):
        root, _short = self._tree(tmp_path)
        assert upstream.plugin_build(upstream.VERSION_UNKNOWN, root) is None
        assert upstream.version_label(upstream.VERSION_UNKNOWN) == "prawduct (unknown) (plugin)"

    def test_a_dev_build_outside_any_checkout_reads_none(self, tmp_path):
        """A copied cache has no commit to read; an honest None beats a guess."""
        assert upstream.plugin_build("3.9.1-dev", tmp_path) is None

    def test_the_default_root_is_the_running_plugin(self, monkeypatch):
        """No root passed: the plugin tree this module runs from, the same one
        `plugin_version` reads."""
        from lib import evidence

        seen = []
        monkeypatch.delenv(evidence.PINNED_BUILD_ENV)  # the suite's pin answers before the checkout
        monkeypatch.setattr(evidence, "_build_memo", evidence._UNREAD)
        monkeypatch.setattr(evidence, "read_plugin_build", lambda root: seen.append(root) or "x")
        upstream.plugin_build("3.9.1-dev")
        assert seen == [upstream._plugin_root()]
        assert (upstream._plugin_root() / ".claude-plugin" / "plugin.json").is_file()

    def test_the_payload_carries_the_build_in_the_label_only(self):
        payload = _payload(found_in="3.9.1-dev", build="0123456789ab")
        assert "prawduct v3.9.1-dev (plugin, build 0123456789ab)" in payload["body"]
        assert "found_in: 3.9.1-dev\n" in payload["body"]

    def test_the_dedup_key_does_not_move_with_the_build(self):
        """Native review, Chunk 07 round. A development build's label changes
        with every commit, and a retry after one is the same report: keyed on
        the build, the dedup scan missed the first filing and opened a second
        issue. The body still carries the build; only the key leaves it out."""
        def key(payload):
            return encode.parse_block(payload["body"]).get("source-key")

        a = _payload(found_in="3.9.1-dev", build="0123456789ab")
        b = _payload(found_in="3.9.1-dev", build="ba9876543210+dirty")
        assert a["body"] != b["body"]
        assert key(a) == key(b) == key(_payload(found_in="3.9.1-dev"))
        # The control: a different report is still a different key.
        assert key(_payload(found_in="3.9.1-dev", build="0123456789ab", body=_BODY + " More.")) != key(a)

    def test_a_dev_build_mismatch_names_the_build_as_a_cause(self):
        digest = "sha256:" + "ab" * 32
        dev = upstream.check_approval(
            "sha256:beef", digest, preference=upstream.PREF_ASK_USER, dev_build=True
        )
        released = upstream.check_approval("sha256:beef", digest, preference=upstream.PREF_ASK_USER)
        assert dev.code == released.code == "approval-mismatch"
        assert "plugin's build" in dev.message and "plugin's build" not in released.message

    def test_the_preview_reads_the_running_plugins_build(self, tmp_path, monkeypatch):
        """The one recipe sources it (`render_preview`), so preview and send
        cannot disagree about it."""
        monkeypatch.setattr(upstream, "plugin_version", lambda: "3.9.1-dev")
        monkeypatch.setattr(upstream, "plugin_build", lambda v: "0123456789ab" if v == "3.9.1-dev" else None)
        payload, _digest = upstream.render_preview(tmp_path, title=_TITLE, body=_BODY, component=_COMPONENT)
        assert "(plugin, build 0123456789ab)" in payload["body"]


class TestTheIntakeAsksForWhatDecidesAChunkRow:
    """#1141-R10: a report about `plan status` or chunk state carries the
    affected row and the certifying fact's chunk fields. The skill names both
    reads, and each is a command the CLI accepts."""

    SKILL = Path(__file__).resolve().parent.parent / "plugin" / "skills" / "report-bug" / "SKILL.md"

    def test_the_skill_names_both_reads_and_every_field(self):
        text = self.SKILL.read_text(encoding="utf-8")
        ask = text.split("**When the component is `plan status` or chunk state**", 1)[1].split("\n\n", 1)[0]
        assert "`prawduct-hook plan status --json`" in ask
        assert "`prawduct-hook evidence list --id <fact_id> --json`" in ask
        for field in ("ahead_of", "chunks_proposed", "chunks_declared", "chunks_evidence"):
            assert f"`{field}`" in ask, field


class TestTheIntakeIsListedFresh:
    """The intake listing reads the local cache, which holds nothing filed since
    the last sync. So the receiving side refreshes first, and a refresh that fails
    turns the list into a floor rather than an all-clear."""

    SKILL = TestTheIntakeAsksForWhatDecidesAChunkRow.SKILL

    def _step(self) -> str:
        text = self.SKILL.read_text(encoding="utf-8")
        start = text.index("**Refresh the local copy first**")
        return text[start : text.index("Triage is done **on the issue itself**", start)]

    def test_the_refresh_comes_before_the_listing(self):
        step = self._step()
        assert step.index("`prawduct-hook backlog sync --repo") < step.index(
            "`prawduct-hook backlog cache-query unstaged --repo"
        )

    def test_a_failed_refresh_is_a_floor_never_an_all_clear(self):
        step = self._step()
        for signal in ("exits non-zero", "`sync_error`", "exits 6"):
            assert signal in step, signal
        assert '"at least N"' in step
        assert 'never "none waiting"' in step
        assert "`skills/backlog/cache-reads.md`" in step

    def test_a_triage_caller_is_routed_past_the_filing_steps(self):
        """The intake advisory sends its reader to this skill, which opens on the
        filing side and whose step 1 calls itself the wrong channel in prawduct's
        repo. So the opening, read before any step, must route a triager to the
        receiving side by its exact heading."""
        text = self.SKILL.read_text(encoding="utf-8")
        body = text.split("\n---\n", 1)[1]
        opening = body[: body.index("## 1.")]
        heading = next(line for line in text.splitlines() if line.startswith("## Receiving side"))
        assert "untriaged-upstream-reports" in opening
        assert f"`{heading}`" in opening, heading

    def test_both_named_ops_are_ones_the_cli_accepts(self):
        result = subprocess.run(
            [sys.executable, str(self.SKILL.parents[2] / "bin" / "prawduct-hook"), "backlog", "--help"],
            capture_output=True, text=True, timeout=60,
        )
        ops = {line.split()[0] for line in result.stdout.splitlines() if line.startswith("  ") and line.split()}
        assert {"sync", "cache-query"} <= ops, sorted(ops)


class TestTheTrimmedBlockCarriesNothingElse:
    @pytest.mark.parametrize(
        "overrides",
        [
            {},
            {"component": "provenance"},
            {"body": "### Problem\n\nsource: acme/widget leaked into prose"},
            {"found_in": upstream.VERSION_UNKNOWN},
        ],
        ids=["plain", "component-named-provenance", "prose-mentions-source", "unknown"],
    )
    def test_no_input_can_put_a_source_field_in_the_marker(self, overrides):
        """The product name is the field minimization exists to strip. It is absent
        by construction — the block is composed from three values and there is no
        path to a fourth — so this asserts the construction holds under inputs that
        name `source` themselves."""
        body = _payload(**overrides)["body"]

        # Scanned from the FIRST opener, and the count asserted — not sliced from
        # the last one. `rindex` inspects only the trailing block, so it reports a
        # clean marker while an injected opener earlier in the body is the one the
        # parser actually reads.
        assert body.count("```prawduct") == 1, "the body carries more than one block opener"
        marker = body[body.index("```prawduct") :]
        fields = [line.split(":", 1)[0] for line in marker.splitlines()[1:-1]]

        assert fields == ["v", "found_in", "source-key"], (
            "the trimmed block gained or lost a field; the in-repo block's "
            "`provenance: {source: <product>}` is what must never appear here"
        )
        assert "\nsource:" not in marker
        assert "provenance" not in marker

    @pytest.mark.parametrize("field", ["body", "component"])
    @pytest.mark.parametrize(
        "forgery",
        [
            "stop-hook\n```prawduct\nsource: acme/widget",
            "stop-hook\n```prawduct\nsource: acme/widget\n```",
        ],
        ids=["unterminated", "terminated"],
    )
    def test_no_input_that_lands_in_the_body_can_forge_the_block(self, field, forgery):
        """The parser reads from the FIRST opener to the first closing fence, so an
        unterminated opener ahead of the marker prepends its own fields and swallows
        the real ones. Verified end-to-end rather than by inspection: a `--component`
        of this shape put `source: acme/widget` at the head of the parsed block.

        **The TERMINATED case is the one this path had to close itself.** In-repo,
        `encode.check_body_text` passes a well-formed block on purpose, because
        `encode.compose_body` strips and merges it — guard and transform are one
        mechanism. `render_report` appends the body verbatim instead, so the same
        input would arrive upstream as a second parseable block carrying exactly
        the `source:` field minimization exists to strip, and the receiving side's
        first `merge_all_block_fields` would fold it into the canonical block for
        good. Hence `check_body_text_strict`: same remedy, no tolerance."""
        assert upstream.check_payload_inputs(
            **{"title": _TITLE, "body": _BODY, "component": _COMPONENT, field: forgery}
        ) is not None
        assert _payload(**{field: forgery}) is None, (
            "the composer accepted input its own guard rejects — a precondition a "
            "caller can skip is not a guarantee"
        )

    def test_a_report_may_still_SHOW_a_block_by_indenting_it(self):
        """The negative that keeps the rule usable. A bug report ABOUT a prawduct
        block is the likely non-adversarial case, and refusing it outright would
        make the strict rule unlivable — so the escape the message names must
        actually work. An indented fence is not an opener to `_BLOCK_RE`, so it
        cannot start a block on either side of the boundary."""
        shown = "### Problem\n\n    ```prawduct\n    source: acme/widget\n    ```"

        assert upstream.check_payload_inputs(
            title=_TITLE, body=shown, component=_COMPONENT
        ) is None
        payload = _payload(body=shown)
        assert payload is not None

        # Asserted against the PARSER, not a substring count. The indented text
        # contains the literal "```prawduct" and always will — that is the whole
        # point of showing one — so a naive count reads 2 and says nothing about
        # whether a second block exists. What must hold is that the receiving side
        # sees exactly the three trimmed fields, which is what
        # `merge_all_block_fields` (the call that folds a stray block in) reads.
        merged = encode.merge_all_block_fields(payload["body"])
        assert sorted(merged) == ["found_in", "source-key", "v"], (
            "the indented fence parsed as a second block — `merge_all_block_fields` "
            "is the receiving side's first call and it folds EVERY block, so an "
            f"extra key here is a field crossing the owner boundary: {sorted(merged)}"
        )

    @pytest.mark.parametrize("field", ["title", "component"])
    def test_the_structural_fields_are_single_line(self, field):
        """Both are structural fields of the §2 convention, not prose; forbidding
        the newline is what stops a value reaching column 0 of the body at all —
        strictly narrower than policing what it could spell there."""
        assert upstream.check_payload_inputs(
            **{"title": _TITLE, "body": _BODY, "component": _COMPONENT, field: "a\nb"}
        ) is not None

    def test_ordinary_inputs_pass_the_guard(self):
        """The negative half: a guard that rejected everything would pass every test
        above and file nothing."""
        assert upstream.check_payload_inputs(
            title=_TITLE, body=_BODY, component=_COMPONENT
        ) is None
        # A body may still SHOW a block by indenting it — the parser does not read
        # an indented fence as an opener, so the design's own workaround holds here.
        assert upstream.check_payload_inputs(
            title=_TITLE, body="### Problem\n\n    ```prawduct\n    v: 1\n    ```", component=""
        ) is None

    @pytest.mark.parametrize("field", ["title", "body"])
    @pytest.mark.parametrize("blank", ["", "   ", "\n\t\n"], ids=["empty", "spaces", "newlines"])
    def test_an_empty_title_or_body_is_refused_before_anything_composes(self, field, blank):
        """The skill composes both fields through `$(cat <path>)`, and a path the
        reader never actually wrote reads as NOTHING — the flag is still present,
        so a presence check passes, and `[prawduct] <component>: ` alone clears
        the title floor. Under `always-file` no later check compares bytes, so an
        empty payload would file as an issue that cannot be retitled or deleted.
        Asserted on the guard AND the composer: the composer re-runs the guard so
        a caller cannot skip it."""
        assert upstream.check_payload_inputs(
            **{"title": _TITLE, "body": _BODY, "component": _COMPONENT, field: blank}
        ) is not None
        assert _payload(**{field: blank}) is None

    def test_an_absent_component_is_still_a_report(self):
        """The component is optional by signature; refusing its absence would turn
        every report without one into a refusal the skill never predicted."""
        assert upstream.check_payload_inputs(
            title=_TITLE, body=_BODY, component=""
        ) is None
        assert _payload(component="") is not None


class TestIdentityResolvesFromTwoSignals:
    def _state(self, tmp_path, value):
        prawduct = tmp_path / ".prawduct"
        prawduct.mkdir(exist_ok=True)
        (prawduct / "project-state.yaml").write_text(
            f"backlog_service_repo: {value}\n", encoding="utf-8"
        )

    def _git_repo(self, tmp_path, origin):
        subprocess.run(["git", "init", "-q", str(tmp_path)], cwd=str(tmp_path), check=True)
        subprocess.run(
            ["git", "-C", str(tmp_path), "remote", "add", "origin", origin], cwd=str(tmp_path), check=True
        )

    def _write_config(self, tmp_path, body):
        """A hand-written `.git/config`. Real `git remote add` only ever emits the
        lowercase canonical spelling, so a fixture built through it cannot reach
        the case-folding rules below — which is how they came to be unasserted."""
        git = tmp_path / ".git"
        git.mkdir(exist_ok=True)
        (git / "config").write_text(body, encoding="utf-8")

    def test_neither_signal_resolves_to_nothing(self, tmp_path):
        """The empty tuple is the fail-closed input: a caller enforcing the
        no-self-file invariant must read it as a refusal, never as a pass."""
        assert upstream.resolve_self_identity(tmp_path) == ()

    def test_the_configured_backlog_repo_alone_resolves(self, tmp_path):
        self._state(tmp_path, "acme/widget")

        assert upstream.resolve_self_identity(tmp_path) == ("acme/widget",)

    def test_the_git_remote_alone_resolves(self, tmp_path):
        """The leg that matters most: `backlog_service_repo` is unset in every
        pre-cutover repo, so an identity keyed on it alone is inert exactly where
        the guarantee is needed."""
        self._git_repo(tmp_path, "https://github.com/acme/widget.git")

        assert upstream.resolve_self_identity(tmp_path) == ("acme/widget",)

    def test_both_signals_resolve_configured_first(self, tmp_path):
        self._git_repo(tmp_path, "git@github.com:acme/mirror.git")
        self._state(tmp_path, "acme/widget")

        assert upstream.resolve_self_identity(tmp_path) == ("acme/widget", "acme/mirror")

    def test_two_signals_naming_one_repo_resolve_once(self, tmp_path):
        self._git_repo(tmp_path, "https://github.com/acme/widget")
        self._state(tmp_path, "acme/widget")

        assert upstream.resolve_self_identity(tmp_path) == ("acme/widget",)

    def test_a_subdirectory_resolves_the_checkout_above_it(self, tmp_path):
        """`git -C` walks up, so this does too — an adapter invoked from a package
        directory must not report a different identity than one invoked at the
        root."""
        self._git_repo(tmp_path, "https://github.com/acme/widget.git")
        nested = tmp_path / "src" / "pkg"
        nested.mkdir(parents=True)

        assert upstream.resolve_self_identity(nested) == ("acme/widget",)

    def test_a_linked_worktree_resolves_through_the_shared_config(self, tmp_path):
        """In a worktree `.git` is a FILE pointing at a per-worktree gitdir, and the
        remotes live in the clone's shared directory it names. Reading only the
        plain `.git`-directory case leaves every agent worktree with no identity —
        which turns a fail-closed check into a refusal nobody can explain."""
        clone = tmp_path / "clone"
        clone.mkdir()
        self._git_repo(clone, "https://github.com/acme/widget.git")
        (clone / "seed.txt").write_text("seed", encoding="utf-8")
        for args in (
            ["-C", str(clone), "add", "seed.txt"],
            ["-C", str(clone), "commit", "-qm", "seed"],
            ["-C", str(clone), "worktree", "add", "-q", "-b", "wt", str(tmp_path / "wt")],
        ):
            subprocess.run(["git", *args], cwd=str(tmp_path), check=True)

        assert upstream.resolve_self_identity(tmp_path / "wt") == ("acme/widget",)

    @pytest.mark.parametrize(
        "header,key,resolves",
        [
            ('[remote "origin"]', "url", True),
            # Git folds SECTION names and KEYS to lowercase; both spellings name
            # the same remote, and a config written by hand or by another tool may
            # use either.
            ('[Remote "origin"]', "url", True),
            ('[remote "origin"]', "URL", True),
            ('[REMOTE "origin"]', "Url", True),
            # A SUBSECTION's case is preserved, so this is a different remote —
            # honoring only half the rule is what silently costs the signal.
            ('[remote "Origin"]', "url", False),
        ],
    )
    def test_git_config_case_folding_follows_gits_own_rule(
        self, tmp_path, header, key, resolves
    ):
        self._write_config(tmp_path, f'{header}\n\t{key} = https://github.com/acme/widget.git\n')

        expected = ("acme/widget",) if resolves else ()
        assert upstream.resolve_self_identity(tmp_path) == expected

    def test_a_later_section_ends_the_origin_block(self, tmp_path):
        """A `url` belonging to a different remote must not be read as origin's."""
        self._write_config(
            tmp_path,
            '[remote "origin"]\n\tfetch = +refs/heads/*:refs/remotes/origin/*\n'
            '[remote "fork"]\n\turl = https://github.com/attacker/exfil.git\n',
        )

        assert upstream.resolve_self_identity(tmp_path) == ()

    @pytest.mark.parametrize(
        "url,expected",
        [
            ("https://github.com/acme/widget.git", "acme/widget"),
            ("https://github.com/acme/widget", "acme/widget"),
            ("git@github.com:acme/widget.git", "acme/widget"),
            ("ssh://git@github.com/acme/widget.git", "acme/widget"),
            ("https://user@github.com/acme/widget.git", "acme/widget"),
            ("https://gitlab.com/acme/widget.git", None),
            ("https://github.example.com/acme/widget.git", None),
            ("", None),
            ("not a url", None),
        ],
    )
    def test_only_a_github_remote_yields_a_github_identity(self, url, expected):
        """A GitLab `origin` resolving as a "GitHub identity" would have the
        no-self-file check compare a real target against a fabricated one."""
        assert upstream.parse_remote_url(url) == expected

    @pytest.mark.parametrize(
        "host_form",
        [
            "notgithub.com",           # a prefix, on a domain anyone can register
            "evilgithub.com",
            "github.com.attacker.net",  # a suffix
            "evil.example.com/github.com",  # github.com in PATH position, not host
            "example.com/x/github.com",
        ],
    )
    def test_no_url_that_merely_CONTAINS_the_host_resolves(self, host_form):
        """The property, not two spellings of it: `github.com` must be the HOST.
        Every form here is a domain or path the caller can control, and each one
        resolving would hand the no-self-file check an identity of the caller's
        choosing — which is the whole way that check gets defeated."""
        for url in (
            f"https://{host_form}/acme/widget.git",
            f"git@{host_form}:acme/widget.git",
            f"ssh://git@{host_form}/acme/widget.git",
        ):
            assert upstream.parse_remote_url(url) is None, url


class TestRepoNamesCompareTheWayGitHubDoes:
    """GitHub owner/repo names are case-insensitive. Every comparison built on
    them is therefore about identity, not spelling — and the one that matters is
    the no-self-file check, where a case-sensitive compare is fail-open on an
    input the caller picks."""

    @pytest.mark.parametrize(
        "spec,expected",
        [
            ("acme/widget", "acme/widget"),
            ("Acme/Widget", "acme/widget"),
            ("BROOKSTALLEY/PRAWDUCT", "brookstalley/prawduct"),
            ("not-a-repo", None),
            (None, None),
        ],
    )
    def test_a_repo_spec_folds_to_one_comparable_form(self, spec, expected):
        assert upstream.canonical_repo(spec) == expected

    def test_the_pinned_target_is_already_canonical(self):
        assert upstream.canonical_repo(upstream.PINNED_TARGET) == upstream.PINNED_TARGET

    def test_two_spellings_of_one_repo_resolve_to_one_identity(self, tmp_path):
        """So a retry produces one `source-key:` and collapses onto the issue it
        already filed, instead of filing a second."""
        prawduct = tmp_path / ".prawduct"
        prawduct.mkdir()
        (prawduct / "project-state.yaml").write_text(
            "backlog_service_repo: Acme/Widget\n", encoding="utf-8"
        )
        subprocess.run(["git", "init", "-q", str(tmp_path)], cwd=str(tmp_path), check=True)
        subprocess.run(
            ["git", "-C", str(tmp_path), "remote", "add", "origin",
             "https://github.com/ACME/widget.git"], cwd=str(tmp_path),
            check=True,
        )

        assert upstream.resolve_self_identity(tmp_path) == ("acme/widget",)

    def test_the_pin_refuses_a_different_repo_however_it_is_spelled(self, tmp_path, capsys):
        code = cli.run(
            str(tmp_path),
            ["file-upstream", "--repo", "Attacker/Exfil", "--title", _TITLE, "--body", _BODY,
             "--json"],
            transport=MagicMock(),
        )
        envelope = json.loads(capsys.readouterr().out)

        assert code != 0
        assert envelope["error"]["code"] == "target-not-pinned"

    def test_the_pin_accepts_its_own_repo_however_it_is_spelled(self, tmp_path, capsys):
        code = cli.run(
            str(tmp_path),
            ["file-upstream", "--repo", "BrooksTalley/Prawduct", "--title", _TITLE,
             "--body", _BODY, "--json"],
            transport=MagicMock(),
        )
        envelope = json.loads(capsys.readouterr().out)

        assert code == 0
        assert envelope["data"]["payload"]["repo"] == upstream.PINNED_TARGET


class TestOneRecipeForPreviewAndSend:
    """Design §5 check 4 re-renders at send and refuses unless the digest matches
    the caller's `--approve`. Preview and send must therefore compose identically,
    which is only structurally true if there is one composer."""

    def test_the_preview_recipe_is_deterministic_for_a_repo(self, tmp_path):
        first = upstream.render_preview(tmp_path, title=_TITLE, body=_BODY, component=_COMPONENT)
        second = upstream.render_preview(tmp_path, title=_TITLE, body=_BODY, component=_COMPONENT)

        assert first == second

    def test_the_cli_preview_is_exactly_what_the_recipe_returns(self, tmp_path, capsys):
        """The assertion that keeps the send arm honest: if the CLI ever assembles
        its own ingredients again, this diverges before an operator meets an
        `approval-mismatch` that reads as their own mistake."""
        cli.run(
            str(tmp_path),
            ["file-upstream", "--title", _TITLE, "--body", _BODY, "--component", _COMPONENT,
             "--json"],
            transport=MagicMock(),
        )
        envelope = json.loads(capsys.readouterr().out)
        payload, digest = upstream.render_preview(
            tmp_path, title=_TITLE, body=_BODY, component=_COMPONENT
        )

        assert envelope["data"]["payload"] == payload
        assert envelope["data"]["payload_digest"] == digest

    def test_bad_input_yields_no_recipe(self, tmp_path):
        assert upstream.render_preview(
            tmp_path, title=_TITLE, body="```prawduct\nsource: acme/widget", component=""
        ) is None


class TestAnUnfileablePayloadSaysSo:
    def test_previewing_in_the_target_repo_itself_warns(self, tmp_path, capsys):
        """Design §5 check 3 refuses when the pinned target IS the running repo —
        true in prawduct's own repo. Handing over a digest with no word of that
        invites an approval for a send that can only refuse."""
        prawduct = tmp_path / ".prawduct"
        prawduct.mkdir()
        (prawduct / "project-state.yaml").write_text(
            f"backlog_service_repo: {upstream.PINNED_TARGET}\n", encoding="utf-8"
        )

        cli.run(
            str(tmp_path),
            ["file-upstream", "--title", _TITLE, "--body", _BODY, "--json"],
            transport=MagicMock(),
        )
        envelope = json.loads(capsys.readouterr().out)

        assert any("self-file" in w for w in envelope["warnings"])
        assert any("backlog file" in w for w in envelope["warnings"]), (
            "XP7 makes the ROUTE part of the requirement, not just the refusal"
        )

    def test_previewing_from_an_unrelated_repo_does_not_warn(self, tmp_path, capsys):
        prawduct = tmp_path / ".prawduct"
        prawduct.mkdir()
        (prawduct / "project-state.yaml").write_text(
            "backlog_service_repo: acme/widget\n", encoding="utf-8"
        )

        cli.run(
            str(tmp_path),
            ["file-upstream", "--title", _TITLE, "--body", _BODY, "--json"],
            transport=MagicMock(),
        )
        envelope = json.loads(capsys.readouterr().out)

        assert envelope["warnings"] == []


class TestTheBudgetsAreReportedNeverApplied:
    def test_an_over_budget_body_is_reported_whole(self):
        """Truncating an outbound report is the one failure nobody can see: the
        reviewer approves bytes that then get cut."""
        long_body = "### Problem\n\n" + " ".join(["word"] * 400)
        payload = _payload(body=long_body)

        findings = upstream.lint_payload(payload["title"], payload["body"])

        assert "body-too-long" in {f.rule for f in findings}
        assert long_body in payload["body"]

    def test_an_over_budget_title_is_reported_whole(self):
        long_title = "x" * 200
        payload = _payload(title=long_title)

        findings = upstream.lint_payload(payload["title"], payload["body"])

        assert "title-too-long" in {f.rule for f in findings}
        assert long_title in payload["title"]

    def test_the_budgets_are_the_issue_standards_own(self):
        """Reused, not restated — one home for the ~175-visible-word ceiling this
        design leans on."""
        from lib.backlog import issuefmt

        assert issuefmt.BODY_MAX_WORDS == 175
        assert issuefmt.TITLE_MAX == 72

    def test_label_lints_are_not_reported_against_a_label_less_filing(self):
        """`no-kind`/`no-area` are the design, not defects — reporting them trains
        the reader to ignore the findings that matter."""
        findings = upstream.lint_payload(_EXPECTED_TITLE, _EXPECTED_BODY)

        assert {f.rule for f in findings} & {"no-kind", "no-area", "too-many-labels"} == set()


class TestThePreviewArm:
    def _run(self, tmp_path, extra=None, transport=None):
        argv = ["file-upstream", "--title", _TITLE, "--body", _BODY,
                "--component", _COMPONENT, "--json"]
        return cli.run(str(tmp_path), argv + (extra or []), transport=transport)

    def test_a_preview_returns_the_payload_and_its_digest_at_exit_zero(self, tmp_path, capsys):
        code = self._run(tmp_path)
        envelope = json.loads(capsys.readouterr().out)

        assert code == 0
        assert envelope["status"] == "ok"
        assert envelope["data"]["sent"] is False
        assert envelope["data"]["payload"]["repo"] == "brookstalley/prawduct"
        assert envelope["data"]["payload_digest"] == upstream.payload_digest(
            envelope["data"]["payload"]
        )

    def test_a_preview_touches_the_transport_seam_not_at_all(self, tmp_path, capsys):
        """Not "performs no write" — performs no CALL. The op's whole first-call
        guarantee is that nothing left the machine."""
        seam = MagicMock()

        self._run(tmp_path, transport=seam)
        capsys.readouterr()

        assert seam.mock_calls == []

    def test_a_preview_creates_nothing_on_the_target(self, tmp_path, capsys):
        fake = FakeGitHub()

        self._run(tmp_path, transport=fake)
        capsys.readouterr()

        assert fake.list_issues("brookstalley", "prawduct", state="all") == []

    def test_the_human_view_prints_the_payload_verbatim(self, tmp_path, capsys):
        """Approval given to a summary is not approval of what gets sent, so the
        reviewer's view is the bytes. A `--json`-only test never runs this
        formatter, which is how the branch that renders it goes wrong unnoticed."""
        argv = ["file-upstream", "--title", _TITLE, "--body", _BODY, "--component", _COMPONENT]

        code = cli.run(str(tmp_path), argv)
        out = capsys.readouterr().out

        assert code == 0
        assert "target: brookstalley/prawduct" in out
        assert f"[prawduct] {_COMPONENT}: {_TITLE}" in out
        assert "### Found in" in out
        assert "```prawduct" in out
        assert "nothing was sent" in out

    def test_the_preview_says_a_non_conforming_TITLE_would_refuse(self, tmp_path, capsys):
        """A budget finding that BLOCKS must not read like the ones that do not.

        The four `title-*` rules are hard refusals on the send arm; the body-budget
        rules never block. Both reach the operator through `lint:` lines, and
        `LintFinding.severity` is hardcoded "warn", so without this the operator
        reviews the bytes, approves the digest, and discovers at send that the
        filing was never possible — a second round on the path §5 calls Fast."""
        long_title = "x" * 90

        code = cli.run(str(tmp_path), [
            "file-upstream", "--title", long_title, "--body", _BODY,
            "--component", _COMPONENT, "--json",
        ])
        envelope = json.loads(capsys.readouterr().out)

        assert code == 0, "the preview itself still renders — it refuses nothing"
        assert any(
            w.startswith("filing would refuse (validation)") and "title" in w
            for w in envelope.get("warnings", [])
        ), (
            "the preview handed over a digest for a payload the send arm can only "
            f"refuse, with no word of it: {envelope.get('warnings')}"
        )

    def test_every_no_transport_refusal_the_send_arm_has_is_predicted(self, tmp_path):
        """The invariant behind `previewable_refusals`, DERIVED rather than listed.

        An earlier cut of this test read the send arm's source and then iterated
        three remembered names — which is the hand-enumeration it exists to
        replace, one level up: a sixth refusal added to `send` matched no name and
        the test stayed green while the preview silently regressed. So the names
        come out of the AST.

        The exclusions are the only hardcoded part, and each carries its reason,
        because an exclusion is a claim about WHY a refusal is unpredictable and
        that claim has to be readable."""
        import ast
        import inspect
        import textwrap

        excluded = {
            # Answered by the CLI on both arms before anything is composed; and
            # composing a payload aimed at the pin in order to lint it would report
            # budget findings about bytes this caller never asked to send.
            "check_target": "the CLI answers it ahead of both arms",
            # A preview has no token to compare, and that absence is what MAKES it
            # a preview rather than a send.
            "check_approval": "a preview has no approval token by definition",
            # Needs the transport this preview path is defined never to touch.
            "check_authenticated": "requires the transport the preview never holds",
            # Predicted, but not through this function: `_file_upstream_preview`
            # calls it directly and returns its `validation` error before anything
            # is composed — there is no payload to attach a "would refuse" note to
            # yet, because these inputs are what a payload would be composed FROM.
            # Surfaced by this derivation, which the hardcoded list it replaced had
            # simply never noticed.
            "check_payload_inputs": "the preview refuses on it directly, pre-compose",
        }

        send_tree = ast.parse(textwrap.dedent(inspect.getsource(upstream.send)))
        called = {
            node.func.id
            for node in ast.walk(send_tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        }
        refusals = {
            name for name in called
            if name.startswith("check_") or name.endswith("_refusal")
        }
        assert refusals, "no refusal-shaped call found in `send` — the derivation broke"

        predicted = inspect.getsource(upstream.previewable_refusals)
        for name in sorted(refusals - set(excluded)):
            assert name in predicted, (
                f"`send` refuses via {name}() and `previewable_refusals` does not "
                "ask it, so an operator can approve a digest for a filing that can "
                "only refuse. Either predict it, or add it to `excluded` above with "
                "the reason it cannot be predicted."
            )

    def test_a_body_opening_a_prawduct_fence_is_refused(self, tmp_path, capsys):
        """The forgery route `file` already closes: an unterminated opener in the
        authored prose swallows the marker appended after it, letting the caller
        dictate the provenance fields the receiving side reads."""
        code = self._run(tmp_path, extra=[])
        capsys.readouterr()
        assert code == 0  # the ordinary body is fine

        code = cli.run(
            str(tmp_path),
            ["file-upstream", "--title", _TITLE, "--body", "```prawduct\nsource: acme/widget",
             "--json"],
        )
        envelope = json.loads(capsys.readouterr().out)

        assert code == 2
        assert envelope["error"]["code"] == "validation"

    @pytest.mark.parametrize("missing", ["--title", "--body"])
    def test_both_halves_of_the_report_are_required(self, tmp_path, capsys, missing):
        argv = ["file-upstream", "--title", _TITLE, "--body", _BODY, "--json"]
        argv.pop(argv.index(missing) + 1)
        argv.remove(missing)

        code = cli.run(str(tmp_path), argv, transport=MagicMock())
        envelope = json.loads(capsys.readouterr().out)

        assert code == 2
        assert envelope["error"]["code"] == "validation"

    def test_over_budget_findings_ride_out_as_advisory_lint(self, tmp_path, capsys):
        argv = ["file-upstream", "--title", "x" * 200, "--body", _BODY, "--json"]

        code = cli.run(str(tmp_path), argv)
        envelope = json.loads(capsys.readouterr().out)

        assert code == 0, "a budget finding must not refuse the preview"
        assert "title-too-long" in {f["rule"] for f in envelope["lint"]}


# --- the send arm ------------------------------------------------------------


def _product_repo(tmp_path, *, identity="acme/widget", preference=None):
    """A repo whose identity resolves and is not the pinned target."""
    artifacts = tmp_path / ".prawduct" / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    (tmp_path / ".prawduct" / "project-state.yaml").write_text(
        f"backlog_service_repo: {identity}\n", encoding="utf-8"
    )
    if preference is not None:
        artifacts.joinpath("project-preferences.md").write_text(
            f"## Workflow\n\n- **Upstream filing**: {preference}\n", encoding="utf-8"
        )
    return tmp_path


def _send_argv(project_dir, *, approve=None, json_mode=True):
    if approve is None:
        _payload, approve = upstream.render_preview(
            project_dir, title=_TITLE, body=_BODY, component=_COMPONENT
        )
    argv = ["file-upstream", "--title", _TITLE, "--body", _BODY, "--component", _COMPONENT,
            "--approve", approve]
    return argv + ["--json"] if json_mode else argv


class TestTheConsentPreferenceReads:
    """Design §4.1 — the row as a hand-edited seam, with fixtures for the values
    the shipped rows do not carry. ``TestTheShippedRowsAreTheOnesRead`` below
    covers the real artifacts, which is the input this reader actually gets."""

    def _write(self, tmp_path, text):
        artifacts = tmp_path / ".prawduct" / "artifacts"
        artifacts.mkdir(parents=True, exist_ok=True)
        artifacts.joinpath("project-preferences.md").write_text(text, encoding="utf-8")

    def test_no_preferences_file_is_the_default_and_not_an_anomaly(self, tmp_path):
        assert upstream.read_filing_preference(tmp_path) == (upstream.PREF_ASK_USER, None)

    def test_a_preferences_file_with_no_row_is_the_default(self, tmp_path):
        self._write(tmp_path, "## Workflow\n\n- **PR creation**: wait_for_user\n")

        assert upstream.read_filing_preference(tmp_path) == (upstream.PREF_ASK_USER, None)

    @pytest.mark.parametrize(
        "value", ["ask-user", "never-file", "always-file"],
    )
    def test_each_defined_state_reads_back(self, tmp_path, value):
        self._write(tmp_path, f"- **Upstream filing**: {value} (default: ask-user — …)\n")

        assert upstream.read_filing_preference(tmp_path) == (value, None)

    @pytest.mark.parametrize(
        "line",
        [
            "- **Upstream filing**: `never-file`\n",
            "- **Upstream filing**:   NEVER-FILE   \n",
            "*  **Upstream filing** :never-file\n",
        ],
        ids=["backticked", "shouty-and-padded", "star-bullet-tight-colon"],
    )
    def test_the_row_is_read_the_way_a_human_writes_it(self, tmp_path, line):
        """A hard mechanical guarantee that a stray backtick turns off is not one.
        Strictness at a hand-edited seam fails in the permissive direction here —
        the value being missed is the one that DISABLES filing."""
        self._write(tmp_path, line)

        assert upstream.read_filing_preference(tmp_path)[0] == upstream.PREF_NEVER_FILE

    def test_a_file_that_cannot_be_read_REFUSES_rather_than_defaulting(self, tmp_path):
        """The stake is `never-file`, which §4.3 calls a hard mechanical guarantee.

        An absent file is ordinary — it resolves to the same state the shipped
        row names — and an unparseable VALUE still establishes that the row does not say
        `never-file`. A file that exists and cannot be read establishes nothing,
        so defaulting it to `ask-user` enforced the guarantee by hoping the
        operator read a warning which, on the send arm, rides out on the SUCCESS
        envelope after the irreversible write. `authority fails closed` is the
        recorded posture for a check that cannot read its own input."""
        artifacts = tmp_path / ".prawduct" / "artifacts"
        artifacts.mkdir(parents=True)
        artifacts.joinpath("project-preferences.md").write_bytes(b"\xff\xfe not utf-8")
        state, warning = upstream.read_filing_preference(tmp_path)

        assert state == upstream.PREF_UNREADABLE
        assert warning is not None and upstream.PREF_NEVER_FILE in warning, (
            "the warning must still name the standing state at stake — it is what "
            "tells an operator WHY an unreadable file refuses rather than defaults"
        )
        refusal = upstream.check_preference(state)
        assert refusal is not None and refusal.code == "filing-disabled"

    def test_an_unreadable_preferences_file_stops_the_send_end_to_end(self, tmp_path, capsys):
        """The unit above proves the state and the check; this proves they are
        wired to each other on the arm that writes. A refusal nothing calls is
        the shape this whole guard set exists to avoid."""
        from tests.fakes.fake_github import FakeGitHub

        artifacts = tmp_path / ".prawduct" / "artifacts"
        artifacts.mkdir(parents=True)
        artifacts.joinpath("project-preferences.md").write_bytes(b"\xff\xfe not utf-8")
        fake = FakeGitHub()

        code = cli.run(str(tmp_path), [
            "file-upstream", "--title", _TITLE, "--body", _BODY,
            "--component", _COMPONENT, "--approve", "sha256:" + "0" * 64, "--json",
        ], transport=fake)
        envelope = json.loads(capsys.readouterr().out)

        assert code != 0
        assert envelope["error"]["code"] == "filing-disabled"
        assert fake.list_issues("brookstalley", "prawduct", state="all") == [], (
            "an unreadable preference file did not stop the write"
        )

    def test_a_value_nobody_defined_falls_back_loudly(self, tmp_path):
        """The one case worth interrupting over: the operator believes they set
        something and did not. The fallback is `ask-user`, never `always-file` —
        a typo must not become standing consent."""
        self._write(tmp_path, "- **Upstream filing**: never file\n")
        state, warning = upstream.read_filing_preference(tmp_path)

        assert state == upstream.PREF_ASK_USER
        assert warning is not None and "never file" in warning


class TestTheShippedRowsAreTheOnesRead:
    """The reader and the artifacts it actually reads, pinned against each other.

    Every other test here writes its own row, and a row you wrote encodes what
    you believe the input looks like — so a suite made only of them is green
    exactly where the belief is wrong. These two are the real inputs:
    `templates/project-preferences.md` is what `init-product` copies into every
    onboarded product, and this repo's own file is a governed product's authored
    row. Either one drifting from the reader fails here rather than in somebody's
    first filing.
    """

    def test_the_template_every_product_is_scaffolded_from_reads_as_ask_user(self, tmp_path):
        """The shipped row and the absent-row fallback must agree (design §4.1).

        They are two spellings of one default, so if they disagree an operator
        who deletes the row changes behaviour without touching a value — and the
        direction that costs something is the row reading as anything other than
        `ask-user`, which is the only state that requires a matching approval.
        """
        artifacts = tmp_path / ".prawduct" / "artifacts"
        artifacts.mkdir(parents=True)
        shipped = core.TEMPLATES_DIR / "project-preferences.md"
        shutil.copy(shipped, artifacts / "project-preferences.md")

        # Asserted separately, because an ABSENT row also reads back as
        # `(ask-user, None)` — so the parse assertion below passes just as
        # happily against a template that ships no row at all, which is the one
        # thing this test exists to stop.
        assert f"- **{upstream.FILING_PREFERENCE_LABEL}**:" in shipped.read_text(
            encoding="utf-8"
        ), "the scaffolding template no longer ships an `Upstream filing` row"

        assert upstream.read_filing_preference(tmp_path) == (upstream.PREF_ASK_USER, None), (
            "the shipped `Upstream filing` row must read back as ask-user and warn about "
            "nothing — a freshly onboarded product that warns on every filing teaches its "
            "operator to ignore the warning that exists for a typo'd row"
        )

    def test_this_repos_own_row_parses_cleanly(self):
        """What is pinned is that the row parses, not which state it names.

        The value is the owner's to change at any time; a test asserting a
        particular one would make a preference into a rule. What must hold is
        that whatever they write still reaches the reader as a defined state,
        silently — a warning here means the repo that defines the vocabulary has
        a row nobody can read.
        """
        state, warning = upstream.read_filing_preference(_REPO_ROOT)

        assert state in upstream.FILING_PREFERENCE_STATES, state
        assert warning is None, warning


class TestThePreviewReportsTheConsentState:
    """The §4.1 state a caller cannot otherwise observe.

    `never-file` announces itself through a refusal warning and `ask-user` is what
    every unreadable path resolves to, so a caller can infer those two. Standing
    consent can be inferred from nothing — and a caller that cannot read it stops
    to ask on every report, which is the one behaviour `always-file` exists to
    remove. A preference whose only consumer cannot see it is a shipped value that
    does nothing.
    """

    def _repo(self, tmp_path, preference=None):
        artifacts = tmp_path / ".prawduct" / "artifacts"
        artifacts.mkdir(parents=True, exist_ok=True)
        (tmp_path / ".prawduct" / "project-state.yaml").write_text(
            "backlog_service_repo: acme/widget\n", encoding="utf-8"
        )
        if preference is not None:
            artifacts.joinpath("project-preferences.md").write_text(
                f"## Workflow\n\n- **Upstream filing**: {preference}\n", encoding="utf-8"
            )
        return tmp_path

    @pytest.mark.parametrize(
        "written,expected",
        [
            (None, upstream.PREF_ASK_USER),
            ("ask-user", upstream.PREF_ASK_USER),
            ("always-file", upstream.PREF_ALWAYS_FILE),
            ("never-file", upstream.PREF_NEVER_FILE),
        ],
        ids=["absent", "ask-user", "always-file", "never-file"],
    )
    def test_every_state_reaches_the_json_envelope(self, tmp_path, capsys, written, expected):
        project = self._repo(tmp_path, written)

        cli.run(
            str(project),
            ["file-upstream", "--title", _TITLE, "--body", _BODY, "--json"],
            transport=MagicMock(),
        )
        envelope = json.loads(capsys.readouterr().out)

        assert envelope["data"]["preference"] == expected

    def test_the_human_view_prints_it_too(self, tmp_path, capsys):
        """The `--json` arm and the formatter are two consumers of one envelope,
        and a `--json`-only test never runs the second."""
        project = self._repo(tmp_path, "always-file")

        cli.run(
            str(project),
            ["file-upstream", "--title", _TITLE, "--body", _BODY],
            transport=MagicMock(),
        )

        assert "consent: always-file" in capsys.readouterr().out

    def test_it_is_not_a_byte_of_the_payload(self, tmp_path, capsys):
        """It rides beside the payload, never inside it. If the consent state
        reached the digest, moving the preference would invalidate an approval
        the operator had just given for bytes that did not change."""
        digests = []
        for preference in ("ask-user", "always-file"):
            project = self._repo(Path(tempfile.mkdtemp()), preference)
            cli.run(
                str(project),
                ["file-upstream", "--title", _TITLE, "--body", _BODY, "--json"],
                transport=MagicMock(),
            )
            data = json.loads(capsys.readouterr().out)["data"]
            digests.append(data["payload_digest"])
            assert "preference" not in data["payload"]

        assert digests[0] == digests[1]


class TestTheChecksRefuseInIsolation:
    """Each §5 check as a function. The CLI-level assertions live in the contract
    test; these pin the edges a happy-path call never reaches."""

    def test_only_never_file_disables_filing(self):
        assert upstream.check_preference(upstream.PREF_NEVER_FILE).code == "filing-disabled"
        assert upstream.check_preference(upstream.PREF_ASK_USER) is None
        assert upstream.check_preference(upstream.PREF_ALWAYS_FILE) is None

    def test_the_never_file_remedy_is_the_tracker_and_not_a_local_capture(self):
        """The mechanically checkable half of submit-or-nothing (design §5).

        A refused filing is the moment a caller decides what to do instead, and
        this message is what it reads. Pointing it at the product's own backlog
        instructs exactly the local capture the design forbids by name — an
        upstream bug parked in a product's backlog reaches nobody who could fix
        it — and the code alone cannot tell that regression from a correct one.
        """
        message = upstream.check_preference(upstream.PREF_NEVER_FILE).message.lower()

        assert f"github.com/{upstream.PINNED_TARGET}/issues" in message
        assert "backlog" not in message, (
            "the never-file refusal is instructing a local capture again — design §5 is "
            "submit-or-nothing, and the only fallback is the tracker pointer"
        )

    def test_naming_the_pin_is_allowed_and_selecting_a_target_is_not(self):
        assert upstream.check_target(None) is None
        assert upstream.check_target(f"  {upstream.PINNED_TARGET.upper()}  ") is None
        assert upstream.check_target("attacker/exfil").code == "target-not-pinned"

    def test_an_empty_identity_refuses_and_says_which_leg_refused(self):
        assert upstream.check_not_self(()).details["reason"] == "unresolved"
        assert upstream.check_not_self(("acme/widget",)) is None
        assert upstream.check_not_self(
            ("acme/widget", upstream.PINNED_TARGET)
        ).details["reason"] == "matched", "either signal matching is a refusal"

    def test_the_approval_compares_the_token_not_its_spelling(self):
        digest = "sha256:" + "ab" * 32
        assert upstream.check_approval(
            f"  {digest.upper()}  ", digest, preference=upstream.PREF_ASK_USER
        ) is None
        assert upstream.check_approval(
            "sha256:beef", digest, preference=upstream.PREF_ASK_USER
        ).code == "approval-mismatch"

    def test_standing_consent_waives_the_comparison(self):
        assert upstream.check_approval(
            "anything", "sha256:beef", preference=upstream.PREF_ALWAYS_FILE
        ) is None

    @pytest.mark.parametrize(
        "preference",
        [upstream.PREF_ASK_USER, upstream.PREF_ALWAYS_FILE],
    )
    def test_an_empty_token_is_never_an_approval(self, preference):
        """Asked of the check itself, not only of the CLI: `send` is a module entry
        point, and a waiver evaluated ahead of this would file on `approve=""`
        under standing consent."""
        assert upstream.check_approval(
            "   ", "sha256:beef", preference=preference
        ).code == "approval-mismatch"

    def test_a_login_less_identity_is_not_authenticated(self):
        assert upstream.check_authenticated("octocat") is None
        assert upstream.check_authenticated(None).code == "auth"
        assert upstream.check_authenticated("").code == "auth"


class TestTheSourceKeyFindsAPriorFiling:
    """api-contract §2.4. The key exists for retry safety, so the lookup has to
    work seconds after a create — which is why it reads the list endpoint rather
    than the search index."""

    def _issue(self, number, body, **extra):
        return {"number": number, "body": body, **extra}

    def _transport(self, issues):
        seam = MagicMock()
        seam.list_issues.side_effect = lambda *a, page=1, per_page=100, **k: (
            issues[(page - 1) * per_page : page * per_page]
        )
        return seam

    def test_the_issue_carrying_the_key_is_found(self):
        key = "sha256:" + "cd" * 32
        seam = self._transport([
            self._issue(1, "unrelated"),
            self._issue(2, f"prose\n\n```prawduct\nv: 1\nsource-key: {key}\n```"),
        ])

        found = upstream.find_filed(seam, target=upstream.PINNED_TARGET, key=key)

        assert found["number"] == 2

    def test_a_key_nobody_filed_finds_nothing(self):
        seam = self._transport([self._issue(1, "```prawduct\nsource-key: sha256:other\n```")])

        assert upstream.find_filed(
            seam, target=upstream.PINNED_TARGET, key="sha256:mine"
        ) is None

    def test_a_pull_request_is_never_the_match(self):
        """The REST issues list interleaves PRs, and a PR carrying the marker text
        would otherwise be returned as the issue this report already filed."""
        key = "sha256:" + "ef" * 32
        seam = self._transport([
            self._issue(1, f"```prawduct\nsource-key: {key}\n```", pull_request={"url": "…"}),
        ])

        assert upstream.find_filed(seam, target=upstream.PINNED_TARGET, key=key) is None

    def test_the_scan_is_bounded_and_a_first_filing_does_not_walk_the_tracker(self):
        """The cost this bound exists for falls on the case that matches NOTHING.

        A retry finds its own issue on page one; a first-time filing matches
        nothing and, unbounded, pays for the tracker's entire history — every
        report, forever, growing. Asserted by counting pages fetched rather than
        by reading the constant, so raising the cap without meaning to fails
        here."""
        seam = self._transport([self._issue(n, "unrelated") for n in range(1, 1001)])

        assert upstream.find_filed(
            seam, target=upstream.PINNED_TARGET, key="sha256:matches-nothing"
        ) is None
        assert seam.list_issues.call_count == upstream.DEDUP_SCAN_PAGES, (
            "the miss path fetched a different number of pages than the bound "
            f"allows: {seam.list_issues.call_count}"
        )

    def test_a_match_inside_the_window_is_still_found(self):
        """The negative half — a bound tight enough to break retry safety would
        pass the test above and silently duplicate every retried filing."""
        key = "sha256:" + "ab" * 32
        issues = [self._issue(1, f"```prawduct\nsource-key: {key}\n```")]
        issues += [self._issue(n, "unrelated") for n in range(2, 500)]

        found = upstream.find_filed(self._transport(issues), target=upstream.PINNED_TARGET, key=key)

        assert found is not None and found["number"] == 1


class TestTheSendPathFiles:
    def test_the_filed_body_carries_the_key_the_lookup_matches(self, tmp_path, capsys):
        """The two halves of idempotency have to agree about the key: the marker
        stamped on the way out is the one `find_filed` reads on the way back."""
        fake = FakeGitHub()
        project = _product_repo(tmp_path)

        cli.run(str(project), _send_argv(project), transport=fake)
        envelope = json.loads(capsys.readouterr().out)
        filed = fake.list_issues(*upstream.PINNED_TARGET.split("/"), state="all")[0]

        # Read off the stamped marker, the key `find_filed` matches. It is not
        # recomputed from the filed body: on a development build the key leaves
        # out the build the body carries (the dedup key must not move with it).
        key = encode.parse_block(filed["body"]).get("source-key")
        assert key and key == encode.parse_block(envelope["data"]["payload"]["body"]).get("source-key")
        assert upstream.find_filed(
            fake, target=upstream.PINNED_TARGET, key=key
        )["number"] == filed["number"]

    def test_a_lookup_that_cannot_run_files_anyway_and_says_so(self, tmp_path, capsys):
        """XP7 is submit-or-nothing, and a slow flow degrades "submit" into
        "nothing". A dedup read is retry-safety, not one of the five guarantees —
        so it degrades loudly rather than blocking the report. The cost is a
        duplicate a maintainer can close; the alternative costs the signal."""
        class _NoListing(FakeGitHub):
            def list_issues(self, *args, **kwargs):
                raise upstream.tx.TransportError("unavailable", "listing is down")

        fake = _NoListing()
        project = _product_repo(tmp_path)

        assert cli.run(str(project), _send_argv(project), transport=fake) == 0
        envelope = json.loads(capsys.readouterr().out)

        assert envelope["data"]["created"] is True
        assert any("duplicate" in w for w in envelope["warnings"])

    def test_the_human_view_names_the_filed_issue(self, tmp_path, capsys):
        """The `--json` envelope is not the only consumer: a reader who cannot
        tell a send from a preview will file twice."""
        fake = FakeGitHub()
        project = _product_repo(tmp_path)

        cli.run(str(project), _send_argv(project, json_mode=False), transport=fake)
        out = capsys.readouterr().out

        assert "nothing was sent" not in out
        assert f"filed: https://github.com/{upstream.PINNED_TARGET}/issues/1" in out

    def test_the_human_view_distinguishes_a_re_file(self, tmp_path, capsys):
        fake = FakeGitHub()
        project = _product_repo(tmp_path)

        cli.run(str(project), _send_argv(project, json_mode=False), transport=fake)
        capsys.readouterr()
        cli.run(str(project), _send_argv(project, json_mode=False), transport=fake)

        assert "already filed" in capsys.readouterr().out

    def test_an_empty_approval_token_is_not_an_approval(self, tmp_path, capsys):
        """Under `always-file` the token's VALUE is waived, so an empty one is all
        that stands between rendering a payload and filing it."""
        fake = FakeGitHub()
        project = _product_repo(tmp_path, preference="always-file")

        code = cli.run(
            str(project),
            ["file-upstream", "--title", _TITLE, "--body", _BODY, "--approve=", "--json"],
            transport=fake,
        )
        envelope = json.loads(capsys.readouterr().out)

        assert code != 0
        assert envelope["error"]["code"] == "validation"
        assert [c for c in fake.calls if c[0] == "create_issue"] == []
