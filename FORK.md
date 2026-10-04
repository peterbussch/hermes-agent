# Peter's hermes-agent fork

This checkout is the live Hermes install on Peter's Mac. Everything here is fork-only (this
file and `.peter/`); upstream merges never touch it. Read it before building, testing or
deploying.

## What is live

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

- Worktrees live in `~/Code/hermes-campaign-worktrees/<name>`. `scripts/run_tests.sh` falls
  back to this checkout's `venv`. A worktree that needs its own venv:
  `uv sync --locked --python 3.11 --extra all --extra dev` (`--extra dev` alone breaks the
  gateway import).
- `.peter/test-new-failures.sh [paths...]` wraps `scripts/run_tests.sh` and exits 1 only on
  failures missing from `.peter/known-failures.txt`. It also lists known failures that now
  pass, so prune the list when it says so. `tests/agent/` alone takes about 9 minutes at
  `JOBS=3`.

## Making a change live

1. Test in the worktree with `.peter/test-new-failures.sh` on the affected paths.
2. Smoke the worktree's code before it goes live: from the worktree,
   `~/Code/hermes-agent/venv/bin/python -m hermes_cli.main --version` imports the worktree's
   package, not this checkout's.
3. `git -C ~/Code/hermes-agent merge --ff-only <branch>`. New CLI processes run it at once.
4. If gateway code changed, restart it only when no dispatch is in flight (no
   `hermes-submit`, `hermes-dispatch`, `hermes chat -q` or `hermes -z` processes, no running
   rows in the dispatch ledger), then `launchctl kickstart -k gui/$(id -u)/ai.hermes.gateway`
   and require `/health` 200 on 8644.
5. To roll back, `git revert` the commits in a worktree and fast-forward `main` again, then
   restart the gateway if it had been restarted.
