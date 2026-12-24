# mytube

Automate getting media files into Jellyfin libraries via atomic actions and pipelines


mytube uses `uv` for development.

```
uv sync              # update development area after changes to pyproject.toml
uv run pytest        # run unit tests
uv run mytube  # run CLI
```


The main entry is a command line program based on Click:

```
mytube [general-options] <command> [command-options-and-arguments]
```

CLI commands do something and then exit. With some exceptions, every command emits a help message if given neither options nor arguments. An explicit `-h/--help` is accepted by every command and exits ignoring other arguments.


The implementation is well factored and layered. CLI and UI modules contain no data processing logic; that logic lives in separate Python modules. As new functionality is added or reused across commands, it is factored out — follow DRY, not copy-paste.


Tests live in `tests/` and run with `uv run pytest`. Write tests for new functionality. Keep tests focused and independent; avoid mocking internals.


mytube follows freedesktop's XDG convention to locate configuration files, hold state, and use file cache. It accepts a `config.toml` on the command line or looks for one at `~/.config/mytube/config.toml`. Configuration is layered in last-one-wins order: environment variables → config file → command line options.


Use `git` freely to commit work locally as logical units are completed. Never push to a remote without an explicit user request.


## Architecture

- `media.py` — `Item` (the unit flowing through actions), file collection, sidecar matching, ffprobe.
- `classify.py`, `naming.py`, `lookup.py` — kind detection (guessit + heuristics), Jellyfin layouts, mnamer lookups.
- `download.py`, `subtitles.py`, `transfer.py`, `cookies.py` — thin wrappers over yt-dlp, subliminal, rsync/ssh, browser cookies.
- `actions.py` — atomic actions registered in `ACTIONS`; signature `(items, ctx, **opts) -> items`. Options default from config; honor `ctx.dry_run` by reporting and updating items as if done.
- `pipeline.py` — built-in pipelines, config-defined pipelines, `-O step.key=value` overrides, auto `detect`.
- `plan.py` — `mytube plan`/`apply`: editable TOML plan of per-file kind/library/name, checked as a whole before any transfer.
- `admin.py` — checks and cookie export/push.
- `completers.py` — `shell_complete` functions for the CLI's parameters; silent and free of side effects.
- `cli.py` — Click only: `mytube [FILES]` (routes to `auto`), `do`, `run` (dynamic, one command per pipeline), `admin`. `--on HOST` re-runs the command line over ssh.

A new atomic action is a function in `actions.py` decorated with `@action`, plus a `do` command in `cli.py`; it is then usable as a pipeline step.
