# Codex adapter

Prawduct on Codex is experimental. The plugin id is `prawduct-codex@prawduct`.
A repository with no `.prawduct/` directory is silent: the hooks do not write
session state there.

The version window lives only in `adapters/codex/compatibility.json`. This
guide does not copy those numbers.

## Prerequisites

You need Codex inside the range that file records, `git`, and Python `>= 3.14`.

While the adapter is experimental, SessionStart treats the pair like this:

- Below `min_version`, or on a version in `excluded_versions`, SessionStart
  halts before it writes session state. The message names both the Prawduct
  version and the Codex version it saw.
- Above `max_tested_version`, SessionStart warns. The message names both the
  Prawduct version (and the tested Codex version) and the Codex version it
  saw, and the gates keep running.

A Prawduct version that does not match the manifest, a Codex token that is not
a stable `MAJOR.MINOR.PATCH`, and a manifest that cannot be read also halt and
name both versions.

## Install

```bash
codex plugin marketplace add brookstalley/prawduct --ref main \
  --sparse .agents/plugins --sparse adapters/codex --sparse plugin
codex plugin add prawduct-codex@prawduct
```

This does not copy `plugin/` into the adapter tree, does not use a symlink,
and does not use `--dangerously-bypass-hook-trust`. Claude's install command
is unchanged and is not this command.

## Trust

Hooks stay untrusted until you approve them in Codex's startup review or in
`/hooks`. One approval covers every handler declared in
`adapters/codex/hooks/hooks.json`. A local `hooks.json` is not a trust receipt.
After an upgrade that changes the bundle, Codex reports the hook `modified`
and you approve it again in `/hooks`. There is no bypass flag.

## Doctor

Run the command the SessionStart briefing prints:

```bash
adapters/codex/bin/doctor --session-id <id> --plugin-data <dir>
```

Doctor asks two different host fields and does not treat them as one path:

- `codex plugin list --json` `source.path` is the marketplace source path
  (where the plugin was installed from).
- `codex app-server` `hooks/list` `sourcePath` is the hook file Codex loaded.

`registration: observed` only when the plugin list shows this plugin installed
and enabled, and `hooks/list` returns every handler declared in
`hooks/hooks.json` with a `sourcePath` under that install. The expected set is
the keys of `hooks/hooks.json` `hooks`, read when doctor runs. Adding
`PreToolUse` to that file adds it to the check with no doctor edit. A timeout
or a schema change is `not-verified`, never `observed` built from `config.toml`.

`trust: observed` only when every expected handler's `trustStatus` is
`trusted` or `managed`. `untrusted` and `modified` print the `/hooks` remedy.
`session_identity` stays `not-verified`.

## Onboarding

A repo that already has `.prawduct/` and `AGENTS.md` needs no second copy of
those files for Codex. A Codex-only repo runs the canonical plugin's product
scaffold from `<marketplace-root>/plugin/bin/prawduct-hook` (find
`<marketplace-root>` with `codex plugin marketplace list --json`):

```bash
"<marketplace-root>/plugin/bin/prawduct-hook" init-product <target> --name '<name>' --apply
```

Do not shorten that to `prawduct-hook init`. SessionStart of `startup` and
`clear` begins a session. `resume` and `compact` do not. Any other source is
refused before state changes.

## Per-repo disable

In `<repo>/.codex/config.toml`:

```toml
[plugins."prawduct-codex@prawduct"]
enabled = false
```

This edits that key only. It does not delete `.prawduct/` and it does not
change Claude's `enabledPlugins`.

## Upgrade

```bash
codex plugin marketplace upgrade prawduct
```

The upgrade refreshes the marketplace snapshot and reinstalls the adapter.
The next session can report hooks `modified` until you re-approve them in
`/hooks`. A `plugin.json` version that does not match `plugin/VERSION` fails
closed and names both versions, with `codex plugin marketplace upgrade prawduct`
as the remedy. It does not fall open.

## Removal

Clean removal is two steps. The plugin command does not delete repository
files, and deleting those files is what removes Prawduct from the repo for
every host, including Claude.

Machine:

```bash
codex plugin remove prawduct-codex@prawduct
codex plugin marketplace remove prawduct
```

`codex plugin marketplace remove prawduct` is required. `codex plugin remove`
alone leaves the marketplace registered.

Then delete the `[plugins."prawduct-codex@prawduct"]` table from
`<repo>/.codex/config.toml` if it is there.

Repository, in the consumer checkout:

- Delete `.prawduct/`.
- Delete `.claude/rules/learnings/` if that directory is present.
- Remove the `PRAWDUCT:ANCHOR` block from `AGENTS.md`.
- Remove an `@AGENTS.md` line from `CLAUDE.md` when nothing else in that file uses it.

The Claude marketplace plugin `prawduct@prawduct` is a different install.
`codex plugin remove` does not uninstall it. Deleting `.prawduct/` does remove
the shared governance state Claude was using.
