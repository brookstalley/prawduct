"""Run one adapter script as a fresh interpreter would: ``python _as_fresh_child.py SCRIPT ARGS``.

`run_python` runs a script in the test process, which has the live plugin's `lib` package loaded
and its directory on `sys.path`. A fresh child has neither, and a test of a broken or missing
plugin needs the script to find only the plugin it names. So for the run the adapter's modules and
`lib` are forgotten, `sys.path` loses any plugin root, and the script's own directory leads it;
the modules and the path come back after.
"""

from __future__ import annotations

import atexit
import os
import runpy
import sys
from pathlib import Path

_ADAPTER_MODULES = ("_entry", "session_start", "stop", "observation", "doctor", "methodology",
                    "_python_floor")


#: The test process's own memo module, if loaded: its handler is the suite's to run at exit.
_SUITE_MEMO = sys.modules.get("lib.tree_key_memo")


def _forgettable() -> list[str]:
    return [name for name in sys.modules
            if name in _ADAPTER_MODULES or name == "lib" or name.startswith("lib.")]


def main() -> None:
    script, *args = sys.argv[1:]
    saved = {name: sys.modules.pop(name) for name in _forgettable()}
    sys.path[:] = [entry for entry in sys.path
                   if not (Path(entry or ".") / "lib" / "host.py").is_file()]
    sys.path.insert(0, os.path.dirname(os.path.abspath(script)))
    sys.argv = [script, *args]
    try:
        runpy.run_path(script, run_name="__main__")
    finally:
        _exit_as_a_child_would()
        for name in _forgettable():
            del sys.modules[name]
        sys.modules.update(saved)


def _exit_as_a_child_would() -> None:
    """Run the exit handler the copied plugin registered, as the child's exit ran it, and
    unregister it, so its tree-key memo is saved (and any NOTE lands on this run's stderr)
    now, not at the end of the suite against a temp repo long gone."""
    memo = sys.modules.get("lib.tree_key_memo")
    if memo is not None and memo is not _SUITE_MEMO:
        memo.flush_all()
        atexit.unregister(memo.flush_all)


if __name__ == "__main__":
    main()
