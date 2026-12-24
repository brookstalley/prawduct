"""
prawduct plugin lib — the dev-time governance library the runtime hook uses.

The plugin ships only *governance* modules `bin/prawduct-hook` needs, plus the
plugin-native onboarding (`init_product`) and file-sync→plugin migration
(`migrate_plugin`). The plugin is dev-time governance, not a sync engine
(design §2, §7). `migrate_plugin` still references the `tools/` + `tools/lib/`
paths a *consuming* repo carries — the file-sync residue it removes during a
repo's migration onto the plugin, not framework code.

This file is deliberately empty of code: no import, no re-exported name, no
module ``__getattr__``. Import a name from the module that defines it
(`from lib.critic_mode import infer_mode`, `from lib import gitstate`).

Why nothing at all: every import of any `lib.<submodule>` runs this file first,
so whatever it reaches, every importer reaches. Eager re-exports made importing
a leaf load every heavy module, and a lazy PEP 562 ``__getattr__`` map is no
better for a test runner that keys a result on the files a test could reach:
testament counts each import statement in a file a test reaches, at any depth,
and charges a module loaded through ``importlib.import_module`` to the file that
called it, so a lazy map put every module it names, and everything those reach,
in every test's dependency closure. An edit to any of them then invalidated
nearly every cached result. With this file empty, a module's reach is its own
imports, and `bin/prawduct-hook`'s lazy, per-command imports load only what each
command needs. `tests/test_lib_lazy_imports.py` pins both.
"""
