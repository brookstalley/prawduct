"""Run one adapter script as a fresh interpreter would: ``python _as_fresh_child.py SCRIPT ARGS``.

`run_python` runs a script in the test process, which has the live plugin's `lib` package loaded
and its directory on `sys.path`. A fresh child has neither, and a test of a broken or missing
plugin needs the script to find only the plugin it names. So for the run the adapter's modules,
the plugin's `bin/` modules (the host seam's cache with them) and `lib` are forgotten, `sys.path`
loses any plugin root, and the script's own directory leads it; the modules and the path come
back after.
"""

from __future__ import annotations

import atexit
import runpy
import sys
from pathlib import Path

#: What the adapter imports from the canonical plugin's ``bin/`` (it puts that directory on
#: ``sys.path``): the modules beside this checkout's plugin scripts, and the host seam's cache,
#: which ``bin/_host_seam.py`` keeps under one name. Each is forgotten, so the plugin under test
#: loads its own.
_PLUGIN_BIN = Path(__file__).resolve().parents[2] / "plugin" / "bin"
_BIN_MODULES = frozenset({path.stem for path in _PLUGIN_BIN.glob("*.py")} | {"prawduct_host"})


#: The test process's own memo module, if loaded: its handler is the suite's to run at exit.
_SUITE_MEMO = sys.modules.get("lib.tree_key_memo")


def _forgettable(script_dir: Path) -> list[str]:
    """Every loaded module a fresh child would not have: the adapter's own (each module beside
    the script, or one directory up, where a script in the adapter's ``bin/`` imports from), the
    plugin's ``bin/`` modules and the ``lib`` package."""
    adapter = {path.stem for directory in (script_dir, script_dir.parent)
               for path in directory.glob("*.py")}
    return [name for name in sys.modules
            if name in adapter or name in _BIN_MODULES
            or name == "lib" or name.startswith("lib.")]


def main() -> None:
    script, *args = sys.argv[1:]
    script_dir = Path(script).resolve().parent
    saved = {name: sys.modules.pop(name) for name in _forgettable(script_dir)}
    sys.path[:] = [entry for entry in sys.path
                   if not (Path(entry or ".") / "lib" / "host.py").is_file()]
    sys.path.insert(0, str(script_dir))
    sys.argv = [script, *args]
    try:
        runpy.run_path(script, run_name="__main__")
    finally:
        _exit_as_a_child_would()
        for name in _forgettable(script_dir):
            del sys.modules[name]
        sys.modules.update(saved)


def _exit_as_a_child_would() -> None:
    """Run the exit handler a memo module the script itself loaded registered, as the child's
    exit ran it, and unregister it, so its tree-key memo is saved (any NOTE on this run's stderr)
    now, not at the suite's exit against a temp repo long gone. A memo loaded by one of the
    script's own Python children is saved at that child's end by the harness's twin."""
    memo = sys.modules.get("lib.tree_key_memo")
    if memo is not None and memo is not _SUITE_MEMO:
        memo.flush_all()
        atexit.unregister(memo.flush_all)


if __name__ == "__main__":
    main()
