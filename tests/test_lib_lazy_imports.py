"""Import discipline for the ``lib`` package.

Two halves. **Isolation**: importing a leaf submodule must not load the heavy
ones. This guards the hook's hot path: ``bin/prawduct-hook`` imports lib lazily
inside functions and is "robust even on an incomplete plugin install"; a package
that loaded its submodules eagerly would couple every ``from lib import <leaf>``
to every heavy module's importability (and cost ~34ms). **No edges**:
``lib/__init__.py`` holds no import, no re-exported name and no module
``__getattr__``, because every importer of any submodule runs it, so whatever it
reaches is in every test's dependency closure, which is what a test runner keys
a cached result on. A lazy ``__getattr__`` map (the flat API this package used
to carry) passes the isolation half and fails this one: the runner counts each
module the map names. Each former flat name is imported from its own module.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent / "plugin"

# The flat API the package used to re-export (``from lib import <name>``,
# ``lib.<name>``). Hard-coded, so a re-export creeping back fails here.
FORMER_FLAT_EXPORTS = frozenset({
    # core
    "BLOCK_BEGIN", "BLOCK_END", "BUILD_PLAN_POINTER_KEY", "DEFAULT_BUILD_PLAN_REL",
    "FRAMEWORK_DIR", "GITIGNORE_ENTRIES", "MANAGED_FILES", "PRAWDUCT_VERSION",
    "TEMPLATES_DIR", "read_str_yaml_key", "extract_block",
    "log", "render_template", "update_gitignore", "write_template",
    # advisory_store
    "AdvisoryCandidate", "Codebase", "ProjectState", "clear_registry", "compute_id",
    "dismiss", "load_project_state", "make_codebase", "read_store", "reconcile",
    "register_probe", "resolve", "run_all_probes", "run_sync_advisories", "undismiss",
    "write_store",
    # advisory_cmd
    "dismiss_advisory", "list_advisories", "resolve_advisory", "show_advisory",
    "undismiss_advisory",
    # critic_mode
    "infer_mode",
    # operator_verification
    "VerificationEntry", "count_pending", "format_operator_verification",
    "mark_accepted", "mark_verified",
    "parse_operator_verification", "pending_entries", "run_accept_pending",
    "run_check_operator_verification", "run_verify_entry",
})

# Heavy submodules that must NOT be pulled in by importing a leaf.
#
# `lib.views` was a member and served as the positive control below. It was
# deleted with the derived-view machinery, so the control moved to
# `lib.advisory_store` — a heavy module with no retirement in view. **The list
# must keep at least one member that something imports directly**, or
# `test_the_probe_can_fail` has nothing to prove the probe with and every
# empty-set assertion here goes vacuous rather than red.
HEAVY_SUBMODULES = (
    "lib.advisory_store",
    "lib.operator_verification",
    "lib.critic_mode",
)

# The control's subject, named once so the two places that must agree — the
# import statement and the membership assertion — cannot drift apart.
POSITIVE_CONTROL = "lib.advisory_store"


def _clean_import_probe(import_stmt: str, probe_modules: tuple[str, ...]) -> set[str]:
    """Run ``import_stmt`` in a fresh interpreter; return which ``probe_modules``
    ended up in ``sys.modules``. A clean process is required because ``sys.modules``
    is process-global and the in-test interpreter has already loaded heavy modules."""
    code = (
        "import sys\n"
        f"{import_stmt}\n"
        f"print(','.join(m for m in {probe_modules!r} if m in sys.modules))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    out = result.stdout.strip()
    return set(out.split(",")) if out else set()


class TestLazyIsolation:
    """Importing a leaf submodule must not eager-load the heavy ones."""

    @pytest.mark.uncacheable("its subject is a fresh interpreter's sys.modules after an import")
    def test_leaf_submodule_does_not_drag_in_heavy(self):
        dragged = _clean_import_probe("import lib.core", HEAVY_SUBMODULES)
        assert dragged == set(), (
            f"importing lib.core pulled in heavy modules {sorted(dragged)} — "
            "lib/__init__.py must not eager-import them (PEP-562 __getattr__)"
        )

    @pytest.mark.uncacheable("its subject is a fresh interpreter's sys.modules after an import")
    def test_package_import_alone_is_light(self):
        # `import lib` (the package, no submodule) must also stay light — the
        # eager re-export blocks are what this chunk removed.
        dragged = _clean_import_probe("import lib", HEAVY_SUBMODULES)
        assert dragged == set(), (
            f"`import lib` pulled in {sorted(dragged)} — the package __init__ must "
            "not eager-import heavy submodules"
        )

    @pytest.mark.uncacheable("its subject is a fresh interpreter's sys.modules after an import")
    def test_the_probe_can_fail(self):
        """The positive control, without which every assertion above is vacuous.

        Each test here asserts an empty set. An empty set is also what a probe
        that silently stopped working returns — a renamed module, a changed
        `sys.modules` key, a subprocess whose import failed and printed nothing.
        So one test imports a heavy module directly and requires the probe to
        SEE it. If this fails, none of the greens above mean anything.

        The subject is `POSITIVE_CONTROL` rather than a literal, because the
        previous control (`lib.views`) was deleted by the work that retired
        derived views — and a control whose subject can vanish is a control that
        can go vacuous without anyone editing this file.
        """
        dragged = _clean_import_probe(f"import {POSITIVE_CONTROL}", HEAVY_SUBMODULES)
        assert POSITIVE_CONTROL in dragged, (
            "the probe reported no heavy module after importing one directly — "
            f"it is not measuring what these tests claim (got {sorted(dragged)})"
        )

    def test_the_positive_control_is_actually_probed(self):
        """The control's subject must be in the probed set.

        `_clean_import_probe` only reports modules it was ASKED about, so a
        `POSITIVE_CONTROL` missing from `HEAVY_SUBMODULES` would make the test
        above fail confusingly rather than guard anything — and a future edit
        that drops the control's module from the tuple is exactly the edit that
        would do it.
        """
        assert POSITIVE_CONTROL in HEAVY_SUBMODULES

    @pytest.mark.uncacheable("its subject is a fresh interpreter's sys.modules after an import")
    def test_plan_index_does_not_drag_in_heavy(self):
        """`plan_index` is imported at MODULE scope by `buildplan_refs`.

        That is a deliberate change from its predecessor `views`, which had to
        be lazy because it also carried the change-log parser and is now deleted.
        The module-scope import is only defensible while `plan_index` stays
        cheap, and "cheap" is
        a property that decays silently — one convenience import inside it bills
        every SessionStart and every Stop. Probed at the module itself so the
        regression is attributed here rather than at the three consumers.
        """
        dragged = _clean_import_probe("import lib.plan_index", HEAVY_SUBMODULES)
        assert dragged == set(), (
            f"importing lib.plan_index pulled in heavy modules {sorted(dragged)} — "
            "it is on the session hot path at module scope and must stay light"
        )

    @pytest.mark.uncacheable("its subject is a fresh interpreter's sys.modules after an import")
    def test_ledger_does_not_drag_in_heavy(self):
        """`ledger` reaches `plan_index.parse_build_plan_frontmatter_scope` for
        its scope fallback. A module-scope import there would pull that module
        into every consumer of `ledger`; the existing probes only cover `lib`
        and `lib.core`, so the coupling would have re-landed green."""
        dragged = _clean_import_probe("import lib.ledger", HEAVY_SUBMODULES)
        assert dragged == set(), (
            f"importing lib.ledger pulled in heavy modules {sorted(dragged)} — "
            "import them inside the function that needs them"
        )

    @pytest.mark.uncacheable("its subject is a fresh interpreter's sys.modules after an import")
    def test_telemetry_does_not_drag_in_heavy(self):
        """`telemetry` module-scope-imports `ledger`, so it inherits whatever
        `ledger` eager-loads. Probed separately because the inheritance is the
        part nobody looks at."""
        dragged = _clean_import_probe("import lib.telemetry", HEAVY_SUBMODULES)
        assert dragged == set(), (
            f"importing lib.telemetry pulled in heavy modules {sorted(dragged)} — "
            "it inherits ledger's module-scope imports"
        )

    @pytest.mark.parametrize("module", ["buildplan_refs", "briefing", "gates"])
    @pytest.mark.uncacheable("its subject is a fresh interpreter's sys.modules after an import")
    def test_the_hot_path_does_not_drag_in_heavy(self, module: str):
        """The SessionStart/Stop path, probed at all three of its modules.

        `buildplan_refs` resolves a branch's plan, which `briefing`
        (SessionStart) and `gates` (Stop) both reach through a module-scope
        import — so a heavy import here bills every session. It used to reach
        the now-deleted `views` for that and had to do so lazily; it now imports
        `plan_index` at module scope, which is only safe while that module stays
        light (probed separately above). The `ledger`/`telemetry` probes were added in the
        same work that let a heavy import land at the *hotter* consumer, so the
        two importers are probed alongside the module itself rather than trusted
        to inherit its discipline.
        """
        dragged = _clean_import_probe(f"import lib.{module}", HEAVY_SUBMODULES)
        assert dragged == set(), (
            f"importing lib.{module} pulled in heavy modules {sorted(dragged)} — "
            "import them inside the function that needs them"
        )

    def test_core_never_reaches_up_into_buildplan_refs(self):
        """#657: `buildplan_refs` imports `core` at module scope, so a `core`
        edge back to it — even a lazy one — holds the graph acyclic only while
        nobody hoists it. The Status-roster readers live in `plan_index`, which
        imports nothing in `lib`, and `core` has no upward edge at all since
        the `resolve_build_plan_path` shim (its one lazy `work_unit` import)
        was deleted."""
        import ast

        tree = ast.parse((REPO_ROOT / "lib" / "core.py").read_text(encoding="utf-8"))
        reached = [
            node.lineno for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
            and (node.module == "buildplan_refs"
                 or any(alias.name == "buildplan_refs" for alias in node.names))
        ]
        assert reached == [], f"core.py imports buildplan_refs at line(s) {reached}"

    @pytest.mark.uncacheable("its subject is a fresh interpreter's sys.modules after an import")
    def test_importing_one_former_flat_name_loads_only_its_owner(self):
        # A core-owned name, imported from core, must not import advisory_store/critic_mode/etc.
        dragged = _clean_import_probe(
            "from lib.core import GITIGNORE_ENTRIES", HEAVY_SUBMODULES
        )
        assert dragged == set(), (
            f"importing GITIGNORE_ENTRIES from lib.core pulled in {sorted(dragged)} — "
            "lib/__init__.py must load nothing"
        )


def init_edges(source: str) -> list[str]:
    """Every way ``source`` (a package ``__init__``) could reach another module: an
    import statement (``from __future__`` aside, which loads nothing), a call to
    ``importlib.import_module`` or ``__import__``, and a module-level
    ``__getattr__``, which exists to load on access. Each is ``"<line>: <what>"``."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            continue
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            found.append(f"{node.lineno}: import")
        elif isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if name in ("import_module", "__import__"):
                found.append(f"{node.lineno}: {name}()")
        elif isinstance(node, ast.FunctionDef) and node.name in ("__getattr__", "__dir__"):
            found.append(f"{node.lineno}: def {node.name}")
    return found


class TestThePackageCarriesNoEdges:
    """``lib/__init__.py`` reaches no module, and exports no flat name."""

    def test_init_reaches_no_module(self):
        source = (REPO_ROOT / "lib" / "__init__.py").read_text(encoding="utf-8")
        assert init_edges(source) == [], (
            "lib/__init__.py reaches other modules; every importer of any lib submodule "
            "then carries them in its dependency closure. Import names from their own module."
        )

    @pytest.mark.parametrize("source", [
        "import importlib\n",
        "from .core import GITIGNORE_ENTRIES\n",
        "def __getattr__(name):\n    return name\n",
        "def f():\n    import importlib\n    return importlib.import_module('lib.core')\n",
        "x = __import__('lib.core')\n",
    ], ids=["import", "relative-from", "module-getattr", "nested-import-module", "dunder-import"])
    def test_the_edge_check_sees_each_form(self, source: str):
        """The control: each form a package ``__init__`` has used, or could, to reach
        a module must be reported, or the empty answer above means nothing."""
        assert init_edges(source)

    def test_the_edge_check_passes_a_docstring_and_future_import(self):
        assert init_edges('"""Doc."""\nfrom __future__ import annotations\n') == []

    @pytest.mark.uncacheable("its subject is a fresh interpreter's sys.modules after an import")
    def test_no_former_flat_name_resolves_on_the_package(self):
        """In a fresh interpreter, so no submodule an earlier test imported has set
        an attribute on the package: every former flat name is gone from ``lib``."""
        code = (
            "import lib\n"
            f"print(','.join(sorted(n for n in {sorted(FORMER_FLAT_EXPORTS)!r} "
            "if hasattr(lib, n))))\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", code], cwd=str(REPO_ROOT),
            capture_output=True, text=True, timeout=30,
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "", f"lib still exports: {result.stdout.strip()}"

    def test_a_former_flat_name_does_not_import_from_the_package(self):
        with pytest.raises(ImportError):
            from lib import infer_mode  # noqa: F401
        from lib.critic_mode import infer_mode  # noqa: F401  — its owner still has it

        assert callable(infer_mode)

    def test_submodule_imports_resolve(self):
        # `from lib import plan_index` resolves natively through the import system.
        from lib import change_log, plan_index, waivers

        assert change_log.__name__ == "lib.change_log"
        assert plan_index.__name__ == "lib.plan_index"
        assert waivers.__name__ == "lib.waivers"

    def test_unknown_attribute_raises(self):
        import lib

        with pytest.raises(AttributeError):
            lib.this_name_does_not_exist  # noqa: B018
