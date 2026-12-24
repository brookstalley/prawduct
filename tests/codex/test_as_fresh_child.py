"""The fresh-child wrapper hides, for one run, every module a new interpreter would not have.

What the Codex tests rely on when they say a broken or missing plugin finds only the plugin it
names: the test process's adapter modules, the plugin's `bin/` modules (the host seam's cache
among them) and its `lib` are not visible to the script, and all of them come back after.
"""

from __future__ import annotations

import json
import sys
import types

import _hook_inproc
from codex_fixtures import run_adapter  # noqa: F401

_PROBE = """\
import json, sys
import beside
print(json.dumps({
    "beside": beside.__file__,
    "bin": [name for name in ("prawduct_host", "_host_seam", "_python_floor")
            if name in sys.modules],
    "lib": [name for name in sys.modules if name == "lib" or name.startswith("lib.")],
}))
"""


def test_the_script_sees_none_of_this_processs_modules(tmp_path, monkeypatch, run_adapter):
    adapter = tmp_path / "adapter"
    adapter.mkdir()
    (adapter / "beside.py").write_text("")
    script = adapter / "probe.py"
    script.write_text(_PROBE)
    stale = {name: types.ModuleType(name)
             for name in ("beside", "prawduct_host", "_host_seam", "_python_floor")}
    for module_name, attr, _fresh in _hook_inproc.PROCESS_STATE:  # the state the harness resets
        if module_name in stale:
            setattr(stale[module_name], attr, None)
    for name, module in stale.items():
        monkeypatch.setitem(sys.modules, name, module)
    assert "lib" in sys.modules, "the suite has lib loaded, so hiding it is tested"

    proc = run_adapter(script)
    assert (proc.returncode, proc.stderr) == (0, "")
    seen = json.loads(proc.stdout)
    assert seen == {"beside": str((adapter / "beside.py").resolve()), "bin": [], "lib": []}
    assert all(sys.modules[name] is module for name, module in stale.items()), "restored"


_BIN_PROBE = """\
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import beside
print(json.dumps(beside.__file__))
"""


def test_a_script_in_the_adapters_bin_sees_the_adapter_beside_it(tmp_path, monkeypatch,
                                                                   run_adapter):
    """`bin/doctor` puts its parent on the path and imports the adapter's module from there; a
    module of that name already loaded here must not answer instead."""
    adapter = tmp_path / "adapter"
    (adapter / "bin").mkdir(parents=True)
    (adapter / "beside.py").write_text("")
    script = adapter / "bin" / "probe"
    script.write_text(_BIN_PROBE)
    stale = types.ModuleType("beside")
    monkeypatch.setitem(sys.modules, "beside", stale)

    proc = run_adapter(script)
    assert (proc.returncode, proc.stderr) == (0, "")
    assert json.loads(proc.stdout) == str((adapter / "beside.py").resolve())
    assert sys.modules["beside"] is stale, "restored"
