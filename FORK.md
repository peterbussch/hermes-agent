# Peter's hermes-agent fork

This checkout is the live Hermes install on Peter's Mac. Everything here is fork-only (this
file and `.peter/`); upstream merges never touch it. Read it before building, testing or
deploying.

## What is live

- **Maintenance mode & routing bans (2026-12-11):** Keep changes minimal; never call `agy/claude-*` (Claude uses native `claude` / `claude-sub`), never proxy `agy/` through OmniRoute, and cap concurrent gateway workers at `<= 25` (saturation cliff near 40).
- `venv/` is an editable install of this checkout (`direct_url.json` points here), and
  `~/.local/bin/hermes` runs `venv/bin/hermes`. Every new `hermes` process, including each
  `hermes chat -q` dispatch, runs the working tree as it stands. Edit in a worktree, never
  here.
- The gateway is launchd `ai.hermes.gateway` (`venv/bin/python -m hermes_cli.main gateway run
  --external-supervisor`, `HERMES_HOME=~/.hermes`, health at `http://127.0.0.1:8644/health`).
  It loads code only when it restarts.
- `.hermes-runtime/` backs `venv/`; see "Local runtime preservation" in `AGENTS.md` before
  any venv cleanup. The venv is uv-managed and has no pip, and `hermes update` can't advance
  the fork.

## Branches

- `main` tracks `origin/main` (`peterbussch/hermes-agent`). Upstream is `upstream/main`
  (NousResearch); merge it by hand in a worktree, classifying failures against a base tree.
- Fork CI on GitHub is disabled; nothing tests a push. Test locally.
- Upstream contributions: worktrees under `~/Code/upstream-contrib/hermes-*`, cut from
  `upstream/main`; ledger at `~/Code/upstream-contrib/_drafts/LEDGER.md`.

## Worktrees and testing

- Worktrees live in `~/Code/hermes-agent-worktrees/<name>` (merges) or
  `~/Code/hermes-campaign-worktrees/<name>`. Since the 2026-11 merge the application needs
  Python 3.14 (every runtime dependency is marked `python_version >= '3.14'`), so a worktree
  needs its own venv: `uv sync --locked --python 3.14 --extra all --group dev` plus the extras
  the live venv carries (list in the merge commit message).
- Upstream's `scripts/run_tests.sh` provisions a PM test environment (about 1.4 GB of tools
  under `~/.hermes/tools`, `~/.hermes/installs`, `~/.hermes/cache/uv`) unless `HERMES_PYTHON`
  names an interpreter with pytest. Always set it; `.peter/test-new-failures.sh` does.
- Never start the merged code (`hermes_cli.main`, any `hermes` subcommand, even `--help`)
  without a scratch `HERMES_HOME`: the boot bootstrap migrates that home's config.yaml to the
  newest version, fetches the plugin catalog and may start the default-plugin installer.
- `.peter/test-new-failures.sh [paths...]` wraps `scripts/run_tests.sh` and exits 1 only on
  failures missing from `.peter/known-failures.txt`. It also lists known failures that now
  pass, so prune the list when it says so.

## Making a change live

1. Test in the worktree with `.peter/test-new-failures.sh` on the affected paths.
2. Smoke the worktree's code before it goes live, from the worktree with its own venv and a
   scratch `HERMES_HOME`: `HERMES_HOME=<scratch> .venv/bin/python -m hermes_cli.main --version`.
3. `git -C ~/Code/hermes-agent merge --ff-only <branch>`. New CLI processes run it at once.
4. If gateway code changed, restart it only when no dispatch is in flight (no
   `hermes-submit`, `hermes-dispatch`, `hermes chat -q` or `hermes -z` processes, no running
   rows in the dispatch ledger), then `launchctl kickstart -k gui/$(id -u)/ai.hermes.gateway`
   and require `/health` 200 on 8644.
5. To roll back, `git revert` the commits in a worktree and fast-forward `main` again, then
   restart the gateway if it had been restarted.
