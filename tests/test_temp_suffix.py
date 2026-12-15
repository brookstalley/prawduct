"""Every temp file prawduct writes into a working tree carries ``core.TEMP_SUFFIX`` (#1202).

A write goes through a sibling that is renamed into place, so for an instant the
sibling exists untracked. Consolidation's tree check must read it as a session
file, or the writer refuses a review; and it must be ignored, or a write that died
before the rename leaves it for the next ``git add -A``. One suffix makes that a
single ignore entry and a single exemption. These tests pin the three halves: the
writers use the suffix, the contract ignores it, and the tree check exempts it.

The writers include the scope-record producer that pytest runs from
``pytest_configure`` (``tests/conftest.py``) and the copy of it products take from
``plugin/docs/test-report-contract.md``. Its temp file is written before any test
runs, and a test-result cache that watches the tree (testament) treats an
unignored write there as making every later test in the process unkeyable: a
``.scope-*.tmp`` name cost this suite all of its cross-commit caching.
"""

from __future__ import annotations

import ast
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

from conftest import plugin_python_sources  # noqa: E402

from lib import core
from lib import critic_consolidate as cc

ROOT = Path(__file__).resolve().parent.parent


def _plugin_sources() -> list[Path]:
    """Every Python source under ``plugin/`` (the extensionless hook included) and
    this repo's ``tools/``, which write into ``.prawduct/research/``."""
    files = plugin_python_sources()
    files += sorted((ROOT / "tools").glob("*.py"))
    return files


def _shipped_producers() -> list[tuple[str, str]]:
    """``(label, source)`` for writers that run outside ``plugin/`` but write under
    ``.prawduct/``: this repo's ``tests/conftest.py``, and every parseable python
    fence in ``plugin/docs/``, which products copy verbatim."""
    out = [("tests/conftest.py", (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8"))]
    for doc in sorted((ROOT / "plugin" / "docs").glob("*.md")):
        text = doc.read_text(encoding="utf-8")
        for i, block in enumerate(re.findall(r"^```python\n(.*?)^```", text, re.S | re.M)):
            source = textwrap.dedent(block)
            try:
                ast.parse(source)
            except SyntaxError:
                continue
            out.append((f"{doc.relative_to(ROOT)}#python{i}", source))
    return out


def _tmp_literals(path: Path) -> list[tuple[int, str]]:
    """String constants in ``path`` that END in ``.tmp`` — a temp name or suffix.
    f-string parts are constants too, so ``f"{p}.{pid}.tmp"`` is seen."""
    return _tmp_literals_in(path.read_text(encoding="utf-8"))


def _tmp_literals_in(source: str) -> list[tuple[int, str]]:
    tree = ast.parse(source)
    return [
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and node.value.endswith(".tmp")
    ]


class TestWritersUseTheSuffix:
    def test_no_temp_name_in_plugin_ends_in_a_bare_tmp(self):
        sources = _plugin_sources()
        assert len(sources) > 100, "the scan read almost nothing — the glob broke"
        offenders = [
            f"{path.relative_to(ROOT)}:{line}: {value!r}"
            for path in sources
            for line, value in _tmp_literals(path)
            if not value.endswith(core.TEMP_SUFFIX)
        ]
        assert offenders == [], (
            "temp names must end in core.TEMP_SUFFIX (use core.temp_sibling, or end a "
            "mkstemp suffix with it): " + "; ".join(offenders)
        )

    def test_the_scan_reaches_the_spelled_sites(self):
        """The two modules that cannot import ``lib`` spell the suffix; the scan must
        see their literals, or a reverted spelling would pass unnoticed."""
        seen = {
            path.name
            for path in _plugin_sources()
            for _line, value in _tmp_literals(path)
            if value.endswith(core.TEMP_SUFFIX)
        }
        assert {"host.py", "prawduct-hook"} <= seen

    def test_atomic_write_goes_through_a_suffixed_sibling(self, tmp_path, monkeypatch):
        target = tmp_path / ".prawduct" / "state.json"
        target.parent.mkdir()
        replaced: list[tuple[str, str]] = []
        real_replace = core.os.replace

        def spy(src, dst):
            replaced.append((Path(src).name, Path(dst).name))
            real_replace(src, dst)

        monkeypatch.setattr(core.os, "replace", spy)
        core.atomic_write_text(target, "{}\n")
        assert replaced == [("state.json" + core.TEMP_SUFFIX, "state.json")]


#: Renames that move a finished file rather than stage one, by (file, function).
_MOVES_NOT_STAGING = {
    # Moves a dead review's leftover files into the archive; nothing is written.
    ("critic_consolidate.py", "_archive_leftovers"),
}


def _staged_renames(path: Path) -> list[tuple[int, str, str]]:
    """``(line, function, source)`` for each rename-into-place in ``path`` whose
    source is not built with the temp suffix.

    Keyed on the ACT, not the name shape: a write renamed into place leaves its
    source behind on a crash whatever it is called, which is how
    ``.critic-findings.json.derived`` escaped a ``.tmp``-name sweep. The act is
    ``os.replace``/``os.rename``/``shutil.move`` (or a bare ``replace``/``rename``
    imported from ``os``), and a one-argument, keyword-free ``.replace``/``.rename``
    on any receiver (``str.replace`` takes two). A source carries the suffix when
    it calls ``temp_sibling``, names ``TEMP_SUFFIX``, or spells a constant ending
    in it, directly or through names in the same function EVERY binding of which
    carries it. **What slips it:** a source passed in as a parameter, or built in
    another function; those read as unsuffixed and land in the exemption list."""
    return _staged_renames_in(path.read_text(encoding="utf-8"), path.name)


def _staged_renames_in(source: str, name: str) -> list[tuple[int, str, str]]:
    tree = ast.parse(source)
    from_os = {
        a.asname or a.name
        for n in ast.walk(tree)
        if isinstance(n, ast.ImportFrom) and n.module == "os"
        for a in n.names
        if a.name in ("replace", "rename")
    }
    out = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if (name, fn.name) in _MOVES_NOT_STAGING:
            continue
        bindings: dict[str, list[ast.AST]] = {}
        for node in ast.walk(fn):
            targets, value = [], None
            if isinstance(node, ast.Assign):
                targets, value = node.targets, node.value
            elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                targets, value = [node.target], node.value
            elif isinstance(node, ast.withitem) and node.optional_vars is not None:
                targets, value = [node.optional_vars], node.context_expr
            for target in targets:
                for leaf in ast.walk(target):
                    if isinstance(leaf, ast.Name):
                        bindings.setdefault(leaf.id, []).append(value)
        for node in ast.walk(fn):
            source = _rename_source(node, from_os)
            if source is not None and not _carries_suffix(source, bindings, frozenset()):
                out.append((node.lineno, fn.name, ast.unparse(source)))
    return out


def _rename_source(node: ast.AST, from_os: set[str]) -> "ast.expr | None":
    if not isinstance(node, ast.Call) or node.keywords:
        return None
    func = node.func
    if isinstance(func, ast.Name) and func.id in from_os and len(node.args) == 2:
        return node.args[0]
    if not isinstance(func, ast.Attribute):
        return None
    recv = func.value
    module = recv.id if isinstance(recv, ast.Name) else None
    if module == "os" and func.attr in ("replace", "rename") and len(node.args) == 2:
        return node.args[0]
    if module == "shutil" and func.attr == "move" and len(node.args) == 2:
        return node.args[0]
    if module not in ("os", "shutil") and func.attr in ("replace", "rename") and len(node.args) == 1:
        return recv
    return None


#: Calls that name a temp file from keyword parts; only ``suffix=`` ends the name.
_TEMP_NAMERS = ("mkstemp", "NamedTemporaryFile")


def _is_temp_namer(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
    return name in _TEMP_NAMERS


def _carries_suffix(value: ast.AST, bindings: dict, seen: frozenset) -> bool:
    """A ``mkstemp``/``NamedTemporaryFile`` call carries the suffix only through its
    ``suffix=``: the same text in ``prefix=`` or ``dir=`` leaves random characters
    after it, so the name no longer ends in the suffix the ignore rule matches."""
    namers = [n for n in ast.walk(value) if _is_temp_namer(n)]
    for call in namers:
        for kw in call.keywords:
            if kw.arg == "suffix" and _carries_suffix(kw.value, bindings, seen):
                return True
    inside = {id(x) for call in namers for x in ast.walk(call)}
    for n in ast.walk(value):
        if id(n) in inside:
            continue
        if isinstance(n, ast.Name) and n.id in ("TEMP_SUFFIX", "temp_sibling"):
            return True
        if isinstance(n, ast.Attribute) and n.attr in ("TEMP_SUFFIX", "temp_sibling"):
            return True
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.endswith(core.TEMP_SUFFIX):
            return True
    names = [
        n.id for n in ast.walk(value)
        if isinstance(n, ast.Name) and id(n) not in inside and n.id in bindings and n.id not in seen
    ]
    # A binding to `None` (a pre-bound name a cleanup path tests) is never the file
    # renamed, so it neither carries nor withholds the suffix.
    return any(
        all(
            _carries_suffix(v, bindings, seen | {name})
            for v in bindings[name]
            if not (isinstance(v, ast.Constant) and v.value is None)
        )
        for name in names
    )


class TestEveryRenameIntoPlaceStagesASuffixedFile:
    def test_every_staged_rename_source_carries_the_suffix(self):
        sources = _plugin_sources()
        offenders = [
            f"{path.relative_to(ROOT)}:{line} in {fn}(): {src}"
            for path in sources
            for line, fn, src in _staged_renames(path)
        ]
        assert offenders == [], (
            "a file renamed into place must be staged under core.TEMP_SUFFIX "
            "(core.temp_sibling), or a crash leaves it untracked: " + "; ".join(offenders)
        )

    def test_the_shipped_scope_record_producers_stage_under_the_suffix(self):
        """The producer pytest runs before any test, and the copy products take.

        Both rename their record into place from a temp file under `.prawduct/`.
        Named outside the ignored suffix, that file is an unignored in-tree write
        at `pytest_configure`, which a tree-watching result cache charges to every
        test after it, and which a crash leaves for the next `git add -A`."""
        producers = _shipped_producers()
        offenders = [
            f"{label}:{line} in {fn}(): {src}"
            for label, source in producers
            for line, fn, src in _staged_renames_in(source, label)
        ]
        offenders += [
            f"{label}:{line}: {value!r}"
            for label, source in producers
            for line, value in _tmp_literals_in(source)
            if not value.endswith(core.TEMP_SUFFIX)
        ]
        assert offenders == [], (
            "a scope-record producer stages its write outside core.TEMP_SUFFIX: "
            + "; ".join(offenders)
        )

    def test_the_producer_sweep_reaches_both_producers(self):
        """Non-vacuous: each producer's rename is seen, so a producer the sweep
        cannot find (a renamed fence, a moved conftest) fails here, not silently."""
        reached = {
            label.split("#")[0]
            for label, source in _shipped_producers()
            for node in ast.walk(ast.parse(source))
            if _rename_source(node, set()) is not None
        }
        assert {"tests/conftest.py", "plugin/docs/test-report-contract.md"} <= reached

    def test_the_sweep_reaches_the_renames_it_polices(self):
        """Non-vacuous: the act is seen at every kind of site — the core writer,
        the hook, a spelled suffix, a mkstemp suffix, and the findings candidate."""
        reached = set()
        for path in _plugin_sources():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr == "replace" and isinstance(node.func.value, ast.Name)
                        and node.func.value.id == "os" and len(node.args) == 2):
                    reached.add(path.name)
        assert {"core.py", "prawduct-hook", "host.py", "snapshot.py", "critic_consolidate.py"} <= reached

    def test_every_exempt_move_still_exists(self):
        """An exemption naming a function that is gone would exempt its successor
        silently, so each entry must still name a function in that file."""
        defined = {
            (path.name, n.name)
            for path in _plugin_sources()
            for n in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        assert _MOVES_NOT_STAGING <= defined

    def test_it_catches_an_unsuffixed_stage_and_passes_a_suffixed_one(self, tmp_path):
        planted = tmp_path / "planted.py"
        planted.write_text(
            "import os\n"
            "def bad(d, f):\n"
            "    candidate = d / '.x.json.derived'\n"
            "    candidate.write_text('{}')\n"
            "    os.replace(candidate, f)\n"
            "def bad_method(d, f):\n"
            "    tmp = d / 'x.tmp'\n"
            "    tmp.replace(f)\n"
            "def good(d, f):\n"
            "    tmp = d / ('.x.json.derived' + TEMP_SUFFIX)\n"
            "    os.replace(tmp, f)\n"
            "def good_sibling(f):\n"
            "    tmp = temp_sibling(f)\n"
            "    tmp.replace(f)\n"
            "def not_a_rename(s):\n"
            "    return s.replace('a', 'b')\n"
            "def bad_expr(d, f):\n"
            "    (d / '.x.json.derived').replace(f)\n"
            "def bad_rebound(d, f, cond):\n"
            "    tmp = temp_sibling(f)\n"
            "    if cond:\n"
            "        tmp = d / 'plain'\n"
            "    os.replace(tmp, f)\n"
            "def bad_move(d, f):\n"
            "    shutil.move(d / 'x', f)\n"
            "from os import replace as swap\n"
            "def bad_bare(d, f):\n"
            "    swap(d / 'x', f)\n"
            "def good_chain(d, f):\n"
            "    fd, staged = tempfile.mkstemp(dir=d, suffix=TEMP_SUFFIX)\n"
            "    candidate = Path(staged)\n"
            "    os.replace(candidate, f)\n"
            "def bad_prefix(d, f):\n"
            "    fd, staged = tempfile.mkstemp(dir=d, prefix='x' + TEMP_SUFFIX)\n"
            "    os.replace(staged, f)\n"
            "def bad_spelled_prefix(d, f):\n"
            "    fd, staged = tempfile.mkstemp(dir=d, prefix='x.prawduct.tmp')\n"
            "    os.replace(staged, f)\n"
            "def good_prebound(d, f):\n"
            "    staged = None\n"
            "    fd, staged = tempfile.mkstemp(dir=d, suffix=TEMP_SUFFIX)\n"
            "    os.replace(staged, f)\n"
            "def bad_prebound(d, f):\n"
            "    staged = None\n"
            "    fd, staged = tempfile.mkstemp(dir=d)\n"
            "    os.replace(staged, f)\n"
            "def good_spelled_suffix(d, f):\n"
            "    fd, staged = tempfile.mkstemp(dir=d, prefix='x.', suffix='.prawduct.tmp')\n"
            "    os.replace(staged, f)\n"
            "def good_expr(f):\n"
            "    temp_sibling(f).replace(f)\n"
            "def not_a_move(dt):\n"
            "    return dt.replace(tzinfo=None)\n",
            encoding="utf-8",
        )
        assert [(fn, src) for _l, fn, src in _staged_renames(planted)] == [
            ("bad", "candidate"), ("bad_method", "tmp"), ("bad_expr", "d / '.x.json.derived'"),
            ("bad_rebound", "tmp"), ("bad_move", "d / 'x'"), ("bad_bare", "d / 'x'"),
            ("bad_prefix", "staged"), ("bad_spelled_prefix", "staged"), ("bad_prebound", "staged"),
        ]


class TestTheContractCoversTheSuffix:
    def test_the_session_contract_ignores_the_suffix_under_prawduct(self):
        """Anchored under `.prawduct/`, so a wholesale `.prawduct/` rule in a
        product's `.gitignore` already satisfies it (test_gitignore_contract_semantics)."""
        assert ".prawduct/**/*" + core.TEMP_SUFFIX in core.GITIGNORE_ENTRIES

    def test_this_repos_gitignore_ignores_temp_files_under_prawduct(self, tmp_path):
        """The real ignore file, read by git: a temp directly under `.prawduct/` and
        one beside a plan are ignored; a bare `.tmp` (a product's own name) is not.
        The file is copied into a scratch repository, so git reads it from there."""
        scratch = tmp_path / "scratch"
        scratch.mkdir()
        shutil.copy2(ROOT / ".gitignore", scratch / ".gitignore")
        subprocess.run(["git", "init", "-q"], cwd=scratch, check=True)

        def ignored(rel: str) -> bool:
            return subprocess.run(
                ["git", "check-ignore", "-q", "--no-index", rel], cwd=scratch
            ).returncode == 0

        assert ignored(".prawduct/.critic-findings.json" + core.TEMP_SUFFIX)
        assert ignored(".prawduct/artifacts/build-plan.md" + core.TEMP_SUFFIX)
        assert ignored(".prawduct/.critic-findings.json.derived.k3x9q_ab" + core.TEMP_SUFFIX)
        assert ignored(".prawduct/.test-report.xml.scope.json.k3x9q_ab" + core.TEMP_SUFFIX)
        assert not ignored("src/scratch.tmp")
        assert not ignored(".prawduct/.critic-findings.json.tmp")


class TestTheTreeCheckExemptsTheSuffix:
    def test_a_temp_sibling_under_prawduct_is_a_session_file(self):
        for target in (".prawduct/.critic-findings.json", ".prawduct/artifacts/plan.md"):
            sibling = core.temp_sibling(Path(target)).as_posix()
            assert cc._is_session_file(sibling, ""), sibling
            assert cc._is_session_file("proj/" + sibling, "proj/"), sibling

    def test_the_exemption_is_the_suffix_under_prawduct_only(self):
        """Controls: not every `.tmp`; not another project's `.prawduct/`; and not
        the learnings temp file, the one writer outside `.prawduct/` (an attended
        compaction, whose leftover git shows): the boundary is deliberate."""
        assert not cc._is_session_file(".prawduct/.critic-findings.json.tmp", "")
        assert not cc._is_session_file("src/scratch.tmp", "")
        assert not cc._is_session_file(".prawduct/x.json" + core.TEMP_SUFFIX, "proj/")
        learnings = core.temp_sibling(Path(".claude/rules/learnings/core.md")).as_posix()
        assert not cc._is_session_file(learnings, "")
