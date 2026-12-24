"""mytube command line interface.

    mytube [options] FILES|URLS...      auto-detect and run pipelines
    mytube do <action> [options] ...    run one atomic action
    mytube run <pipeline> [options] ... run a named pipeline
    mytube plan FILES > PLAN; mytube apply PLAN   edit, then do
    mytube admin <command> ...          checks and chores
"""

from __future__ import annotations

import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

import click
from click.shell_completion import CompletionItem

from . import actions, admin as admin_mod, completers, pipeline as pipeline_mod, plan as plan_mod, remote
from .actions import Context, describe
from .completions import add_completions
from .config import EXAMPLE, Config, default_path, redact
from .media import collect
from .transfer import is_local_host

CONTEXT = {"help_option_names": ["-h", "--help"]}


@dataclass
class State:
    argv: list[str] = field(default_factory=list)
    config_path: str | None = None
    dry_run: bool = False
    yes: bool = False
    host: str | None = None
    _config: Config | None = None

    @property
    def config(self) -> Config:
        if self._config is None:
            try:
                self._config = Config.load(self.config_path)
            except (FileNotFoundError, ValueError) as err:
                raise click.ClickException(str(err)) from None
        return self._config

    def context(self, dry_run: bool = False) -> Context:
        return Context(
            config=self.config,
            dry_run=self.dry_run or dry_run,
            interactive=not self.yes and sys.stdin.isatty(),
            say=lambda m: click.echo(m, err=True),
            ask=lambda q, d: click.prompt(q, default=d or None, err=True),
        )


def state() -> State:
    return click.get_current_context().find_object(State)


def items_from(args) -> list:
    try:
        return collect(list(args))
    except FileNotFoundError as err:
        raise click.BadParameter(f"no such file: {err}", param_hint="FILES") from None


def maybe_remote() -> None:
    """If --on names another machine, re-run this command line there and exit."""
    st = state()
    host = st.host
    if not host or is_local_host(host):
        return
    argv = remote.strip_option(st.argv, ("--on",))
    cmd = remote.ssh_argv(host, argv, st.config["remote"].get("command", "mytube"),
                          tty=sys.stdin.isatty())
    click.echo(f"running on {host}: {cmd[-1]}", err=True)
    sys.exit(subprocess.run(cmd).returncode)


# --- shared options -------------------------------------------------------

def _set_state(name: str):
    def callback(cctx, param, value):
        if value:
            st = cctx.ensure_object(State)
            setattr(st, name, value)
            if name == "config_path":
                st._config = None  # reload if a group already read the config
    return callback


def global_options(f):
    """Options accepted by mytube, every group and every command.

    They may be given anywhere: ``mytube -n do --on h transfer F`` and
    ``mytube do transfer F -n --on h`` mean the same.
    """
    for opt in reversed([
        click.option("-c", "--config", type=click.Path(dir_okay=False), expose_value=False,
                     callback=_set_state("config_path"), is_eager=True,
                     help=f"Config file [default: {default_path()}]."),
        click.option("-n", "--dry-run", is_flag=True, expose_value=False,
                     callback=_set_state("dry_run"),
                     help="Show what would be done without doing it."),
        click.option("-y", "--yes", is_flag=True, expose_value=False, callback=_set_state("yes"),
                     help="Never prompt; accept suggested values."),
        click.option("--on", metavar="HOST", expose_value=False, callback=_set_state("host"),
                     shell_complete=completers.complete_host,
                     help="Run on HOST via ssh (paths are remote; ignored if HOST is this machine)."),
    ]):
        f = opt(f)
    return f


def as_option(f, complete=completers.complete_kind):
    return click.option("-a", "--as", "as_kind", metavar="KIND", shell_complete=complete,
                        help="Force the kind: movie, series, video (or a pipeline name).")(f)


def pipeline_options(f):
    for opt in reversed([
        click.option("-O", "--option", "options", multiple=True, metavar="STEP.KEY=VALUE",
                     shell_complete=completers.complete_step_option,
                     help="Set an option of a pipeline step, e.g. transfer.move=true."),
        click.option("-L", "--library", shell_complete=completers.complete_library,
                     help="Library to transfer into (see admin libraries)."),
        click.option("--dest", metavar="DIR|HOST:DIR", shell_complete=completers.complete_dir,
                     help="Transfer into this directory instead of a library."),
        click.option("--title", help="Title for home videos (skips the prompt)."),
        click.option("--lookup/--no-lookup", default=None, help="Look up canonical titles online."),
        click.option("--move", is_flag=True, default=None, help="Remove local files after transfer."),
    ]):
        f = opt(f)
    return f


SHORTCUTS = {
    "library": ("transfer", "library"),
    "dest": ("transfer", "dest"),
    "title": ("name", "title"),
    "lookup": ("name", "lookup"),
    "move": ("transfer", "move"),
}


def overrides_from(pipe: pipeline_mod.Pipeline, options, **shortcuts) -> dict:
    try:
        over = pipeline_mod.parse_overrides(list(options))
    except ValueError as err:
        raise click.BadParameter(str(err), param_hint="-O") from None
    for key, val in shortcuts.items():
        step, opt = SHORTCUTS[key]
        if val is not None and step in pipe.steps:
            over.setdefault(step, {}).setdefault(opt, val)
    return over


def run_pipeline(ctx: Context, pipe, items, options, **shortcuts):
    over = overrides_from(pipe, options, **shortcuts)
    try:
        items = pipeline_mod.run(pipe, items, ctx, over)
    except ValueError as err:
        raise click.ClickException(str(err)) from None
    for it in items:
        if "dest" in it.info:
            click.echo(f"{it.label}\t{it.info['dest']}")
    return items


# --- root -----------------------------------------------------------------

class AutoGroup(click.Group):
    """A group that runs the ``auto`` command when no subcommand is named."""

    def resolve_command(self, ctx, args):
        if args and args[0] not in self.commands:
            return "auto", self.commands["auto"], args
        return super().resolve_command(ctx, args)

    def shell_complete(self, ctx, incomplete):
        # What starts no command may be a file for ``auto``.
        return super().shell_complete(ctx, incomplete) or [CompletionItem(incomplete, type="file")]


@click.group(cls=AutoGroup, context_settings={**CONTEXT, "ignore_unknown_options": True},
             no_args_is_help=True)
@global_options
@click.pass_context
def cli(cctx):
    """Get media files into Jellyfin libraries.

    Given FILES or URLS without a command, mytube guesses which pipeline
    handles each (youtube, movie, series, video) and runs it.  Use
    --dry-run to see what was guessed.
    """
    cctx.ensure_object(State)


add_completions(cli, "mytube")


@cli.command(context_settings=CONTEXT, no_args_is_help=True)
@partial(as_option, complete=completers.complete_kind_or_pipeline)
@pipeline_options
@global_options
@click.argument("paths", nargs=-1, required=True, metavar="FILES|URLS...",
                shell_complete=completers.complete_file)
def auto(paths, as_kind, options, **shortcuts):
    """Detect and run the right pipeline(s) for FILES or URLS.

    This is the default when mytube is given files without a command.
    """
    maybe_remote()
    st = state()
    ctx = st.context()
    try:
        groups = pipeline_mod.detect(items_from(paths), ctx, as_kind)
    except ValueError as err:
        raise click.BadParameter(str(err), param_hint="--as") from None
    pipes = pipeline_mod.pipelines(st.config)
    for name, items in groups:
        click.echo(f"detected {name or 'unhandled'}: {len(items)} item(s)", err=True)
        for it in items:
            click.echo(f"  {describe(it) if it.path else 'url     '}  {it.label}", err=True)
    for name, items in groups:
        if name is None:
            click.echo(f"skipping {len(items)} item(s) no pipeline handles", err=True)
            continue
        run_pipeline(ctx, pipes[name], items, options, **shortcuts)


# --- plan / apply ---------------------------------------------------------

@cli.command(context_settings=CONTEXT, no_args_is_help=True)
@as_option
@click.option("--lookup/--no-lookup", default=None, help="Look up canonical titles online.")
@click.option("--move", is_flag=True, help="Plan to move files (default: copy).")
@click.option("-l", "--subtitles", "langs", multiple=True, metavar="LANG",
              shell_complete=completers.complete_language,
              help="Plan to fetch subtitles in LANG (repeatable).")
@click.option("-o", "--output", type=click.Path(dir_okay=False, writable=True),
              help="Write the plan here [default: stdout].")
@global_options
@click.argument("paths", nargs=-1, required=True, metavar="FILES|DIRS...",
                shell_complete=completers.complete_file)
def plan(paths, as_kind, lookup, move, langs, output):
    """Write an editable plan of where each file would go.

    Review and edit the plan (TOML), then run `mytube apply PLAN`.
    Nothing is changed by making a plan, and nobody is asked for
    titles: home videos get suggested ones to edit.
    """
    maybe_remote()
    ctx = state().context()
    ctx.interactive = False
    entries = plan_mod.make(items_from(paths), ctx, as_kind=as_kind, lookup=lookup)
    text = plan_mod.dump(entries, move=move, subtitles=list(langs), sources=list(paths))
    if output:
        Path(output).write_text(text)
        click.echo(f"wrote {output}: {len(entries)} item(s)", err=True)
    else:
        click.echo(text)


@cli.command(context_settings=CONTEXT, no_args_is_help=True)
@click.option("--move/--copy", default=None, help="Override the plan's move setting.")
@click.option("-l", "--subtitles", "langs", multiple=True, metavar="LANG",
              shell_complete=completers.complete_language,
              help="Override the plan's subtitle languages (repeatable).")
@click.option("--no-subtitles", is_flag=True, help="Do not fetch subtitles.")
@global_options
@click.argument("plan_file", type=click.Path(exists=True, dir_okay=False), metavar="PLAN")
def apply(plan_file, move, langs, no_subtitles):
    """Carry out a plan made by `mytube plan` (and edited by you).

    The whole plan is checked first; any problem stops it before a
    single file is touched.
    """
    maybe_remote()
    subs = [] if no_subtitles else (list(langs) or None)
    try:
        done = plan_mod.apply(Path(plan_file), state().context(), move=move, subtitles=subs)
    except plan_mod.PlanError as err:
        raise click.ClickException("plan has problems:\n  " + "\n  ".join(err.args[0])) from None
    except tomllib.TOMLDecodeError as err:
        raise click.ClickException(f"{plan_file}: {err}") from None
    for it in done:
        if "dest" in it.info:
            click.echo(f"{it.label}\t{it.info['dest']}")


# --- run ------------------------------------------------------------------

def _pipeline_command(pipe: pipeline_mod.Pipeline) -> click.Command:
    @click.command(pipe.name, context_settings=CONTEXT, no_args_is_help=True,
                   help=f"{pipe.help}\n\nSteps: {' -> '.join(pipe.steps)}",
                   short_help=pipe.help)
    @pipeline_options
    @global_options
    @click.argument("paths", nargs=-1, required=True, metavar="FILES|URLS...",
                    shell_complete=completers.complete_file)
    def cmd(paths, options, **shortcuts):
        maybe_remote()
        run_pipeline(state().context(), pipe, items_from(paths), options, **shortcuts)

    return cmd


class PipelineGroup(click.Group):
    def _pipes(self, cctx):
        st = cctx.find_object(State) or State()
        try:
            return pipeline_mod.pipelines(st.config)
        except Exception as err:
            if cctx.resilient_parsing:  # a traceback would garble the command line being typed
                return {}
            if isinstance(err, ValueError):
                raise click.ClickException(str(err)) from None
            raise

    def list_commands(self, cctx):
        return sorted(self._pipes(cctx))

    def get_command(self, cctx, name):
        pipe = self._pipes(cctx).get(name)
        return _pipeline_command(pipe) if pipe else None


@cli.group(cls=PipelineGroup, context_settings=CONTEXT)
@global_options
def run():
    """Run a named pipeline (built-in or from config)."""


# --- do -------------------------------------------------------------------

@cli.group(context_settings=CONTEXT, name="do")
@global_options
def do_():
    """Run one atomic action."""


def _do(steps: list[tuple[str, dict]], paths, dry_run: bool = False):
    ctx = state().context(dry_run)
    items = items_from(paths)
    for step, opts in steps:
        items = actions.ACTIONS[step](items, ctx, **{k: v for k, v in opts.items() if v is not None})
    return ctx, items


@do_.command(context_settings=CONTEXT, no_args_is_help=True)
@as_option
@click.option("--no-probe", is_flag=True, help="Do not consult ffprobe metadata.")
@global_options
@click.argument("paths", nargs=-1, required=True, metavar="FILES...",
                shell_complete=completers.complete_file)
def classify(paths, as_kind, no_probe):
    """Determine the library type of each file."""
    maybe_remote()
    _, items = _do([("classify", {"kind": as_kind, "probe": not no_probe})], paths, False)
    for it in items:
        click.echo(f"{describe(it)}\t{it.label}")


def naming_options(f):
    for opt in reversed([
        as_option,
        click.option("--lookup/--no-lookup", default=None, help="Look up canonical titles online."),
        click.option("--title", help="Title for home videos (skips the prompt)."),
        click.option("--date", metavar="YYYY-MM-DD", help="Recording date for home videos."),
        click.option("--force", is_flag=True, help="Rename even already named items."),
    ]):
        f = opt(f)
    return f


@do_.command(context_settings=CONTEXT, no_args_is_help=True)
@naming_options
@global_options
@click.argument("paths", nargs=-1, required=True, metavar="FILES|DIRS...",
                shell_complete=completers.complete_file)
def name(paths, as_kind, lookup, title, date, force):
    """Determine better (Jellyfin) names for files or a directory tree."""
    maybe_remote()
    _do([("classify", {"kind": as_kind}),
         ("name", {"lookup": lookup, "title": title, "date": date, "force": force})],
        paths, True)


@do_.command(context_settings=CONTEXT, no_args_is_help=True)
@naming_options
@click.option("--into", type=click.Path(file_okay=False),
              help="Directory to place renamed files under [default: beside the input].")
@global_options
@click.argument("paths", nargs=-1, required=True, metavar="FILES|DIRS...",
                shell_complete=completers.complete_file)
def rename(paths, as_kind, lookup, title, date, force, into):
    """Rename files (and their subtitles) to their better names."""
    maybe_remote()
    _do([("classify", {"kind": as_kind}),
         ("name", {"lookup": lookup, "title": title, "date": date, "force": force}),
         ("rename", {"into": into})], paths)


@do_.command(context_settings=CONTEXT, no_args_is_help=True)
@click.option("-d", "--dir", type=click.Path(file_okay=False), help="Download directory.")
@click.option("--cookies", type=click.Path(dir_okay=False), help="Cookies file for yt-dlp.")
@click.option("-f", "--format", help="yt-dlp format selection.")
@click.option("-l", "--sub-lang", "sub_langs", multiple=True,
              shell_complete=completers.complete_language, help="Subtitle language (repeatable) [default: en].")
@click.option("--no-subs", is_flag=True, help="Do not download subtitles.")
@global_options
@click.argument("urls", nargs=-1, required=True, metavar="URLS...")
def download(urls, dir, cookies, format, sub_langs, no_subs):
    """Download media (and English subtitles) with yt-dlp."""
    maybe_remote()
    langs = [] if no_subs else (list(sub_langs) or None)
    _, items = _do([("download", {"dir": dir, "cookies": cookies, "format": format,
                                  "sub_langs": langs})], urls)
    for it in items:
        click.echo(it.label)


@do_.command(context_settings=CONTEXT, no_args_is_help=True)
@as_option
@click.option("-l", "--lang", "langs", multiple=True,
              shell_complete=completers.complete_language, help="Subtitle language (repeatable) [default: en].")
@click.option("--force", is_flag=True, help="Search even if subtitles exist.")
@global_options
@click.argument("paths", nargs=-1, required=True, metavar="FILES|DIRS...",
                shell_complete=completers.complete_file)
def subtitles(paths, as_kind, langs, force):
    """Download subtitles for movies and episodes, named to match."""
    maybe_remote()
    _, items = _do([("classify", {"kind": as_kind}),
                    ("subtitles", {"langs": list(langs) or None, "skip_existing": not force})],
                   paths)
    for it in items:
        for s in it.sidecars:
            click.echo(s)


@do_.command(context_settings=CONTEXT, no_args_is_help=True)
@as_option
@click.option("-L", "--library", shell_complete=completers.complete_library,
              help="Library to transfer into [default: by kind].")
@click.option("--dest", metavar="DIR|HOST:DIR", shell_complete=completers.complete_dir,
              help="Transfer into this directory instead of a library.")
@click.option("--move", is_flag=True, default=None, help="Remove local files after transfer.")
@global_options
@click.argument("paths", nargs=-1, required=True, metavar="FILES|DIRS...",
                shell_complete=completers.complete_file)
def transfer(paths, as_kind, library, dest, move):
    """Copy files and subtitles into a (local or remote) library.

    Movies and episodes are placed in their Jellyfin layout derived from
    their current names; other files keep their names.
    """
    maybe_remote()
    _, items = _do([("classify", {"kind": as_kind}),
                    ("transfer", {"library": library, "dest": dest, "move": move})],
                   paths)
    for it in items:
        if "dest" in it.info:
            click.echo(f"{it.label}\t{it.info['dest']}")


# --- admin ----------------------------------------------------------------

@cli.group(context_settings=CONTEXT)
@global_options
def admin():
    """Checks and chores that keep pipelines working."""


@admin.command(context_settings=CONTEXT)
@click.option("-b", "--browser", shell_complete=completers.complete_browser,
              help="Browser to read cookies from, e.g. firefox, waterfox, chrome [default: from config].")
@click.option("-p", "--profile", shell_complete=completers.complete_profile,
              help="Browser profile name or path [default: most recently used].")
@click.option("--domain", "domains", multiple=True, shell_complete=completers.complete_domain,
              help="Keep cookies of this domain (repeatable).")
@click.option("-o", "--output", type=click.Path(dir_okay=False), help="Cookies file [default: download.cookies].")
@click.option("--push", "pushes", multiple=True, metavar="HOST:PATH",
              shell_complete=completers.complete_push,
              help="Also copy the file here (repeatable) [default: cookies.push].")
@click.option("--no-push", is_flag=True, help="Do not copy to cookies.push destinations.")
@global_options
def cookies(browser, profile, domains, output, pushes, no_push):
    """Export browser cookies to a yt-dlp cookies file and place copies.

    Log in to YouTube in the browser first.  The file is written mode
    600 and pushed to remote hosts (e.g. the Jellyfin server) so that
    downloads there are authenticated.
    """
    maybe_remote()
    st = state()
    cfg = st.config["cookies"]
    out = Path(output).expanduser() if output else st.config.path_value("download", "cookies")
    browser = browser or cfg.get("browser")
    dry = st.dry_run
    if dry:
        click.echo(f"[dry-run] would export {browser} cookies to {out}", err=True)
    else:
        try:
            info = admin_mod.make_cookies(browser, out, profile or cfg.get("profile"),
                                          list(domains) or cfg.get("domains"))
        except Exception as err:
            raise click.ClickException(f"cookie export failed: {err}") from None
        click.echo(f"read {info['source']}", err=True)
        click.echo(f"wrote {info['count']} cookies to {out}"
                   f" ({'logged in' if info['logged_in'] else 'NOT logged in'})", err=True)
    targets = [] if no_push else (list(pushes) or cfg.get("push", []))
    try:
        for cmd in admin_mod.push_cookies(out, targets, dry_run=dry):
            click.echo(("[dry-run] " if dry else "") + " ".join(cmd), err=True)
    except subprocess.CalledProcessError as err:
        raise click.ClickException(f"push failed: {err}") from None


@admin.command(context_settings=CONTEXT)
@click.option("--no-remote", is_flag=True, help="Skip checking library directories.")
@global_options
def check(no_remote):
    """Check tools, config, cookies and library directories."""
    maybe_remote()
    cfg = state().config
    checks = (admin_mod.check_tools() + admin_mod.check_config(cfg)
              + admin_mod.check_cookies(cfg.path_value("download", "cookies")))
    if not no_remote:
        checks += admin_mod.check_libraries(cfg)
    for c in checks:
        click.echo(f"{'ok  ' if c.ok else 'FAIL'}  {c.name:24s} {c.detail}")
    if not all(c.ok for c in checks):
        sys.exit(1)


@admin.command(context_settings=CONTEXT)
@click.option("--init", is_flag=True, help="Write an example config file if none exists.")
@global_options
def config(init):
    """Show the effective configuration (or create one with --init)."""
    maybe_remote()
    import json

    st = state()
    if init:
        path = Path(st.config_path).expanduser() if st.config_path else default_path()
        if path.exists():
            raise click.ClickException(f"{path} exists; not overwriting")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(EXAMPLE)
        click.echo(f"wrote {path}; edit libraries to match your Jellyfin server")
        return
    click.echo(f"# {st.config.path or 'no config file; defaults only'}")
    click.echo(json.dumps(redact(st.config.data), indent=2, default=str))


@admin.command("setup-library", context_settings=CONTEXT, no_args_is_help=True)
@click.option("--apply", is_flag=True, help="Run the commands (with sudo, over ssh if remote).")
@click.argument("names", nargs=-1, required=True, metavar="LIBRARY...",
                shell_complete=completers.complete_shared_library)
@global_options
def setup_library(names, apply):
    """Share library directories with their configured group.

    For each library with a `group` (e.g. jellyfin) print, or with
    --apply run, the one-time root commands that give that group write
    access to the library: group ownership, setgid directories, a
    default ACL, and membership of the sudo user in the group.  Copies
    made by mytube then remain deletable from the Jellyfin UI without
    logging in as the jellyfin user.
    """
    maybe_remote()
    cfg = state().config
    for n in names:
        try:
            lib = cfg.library(n)
            dest = cfg.library_dest(n)
        except KeyError as err:
            raise click.ClickException(err.args[0]) from None
        if not lib.get("group"):
            raise click.ClickException(f"library {n!r} has no group set")
        cmd = admin_mod.setup_command(dest, lib["group"])
        where = f"on {dest.host}" if dest.host else "locally"
        click.echo(f"# library {n}: run as root {where}", err=True)
        click.echo(admin_mod.setup_script(dest.path, lib["group"]))
        if apply and not state().dry_run:
            res = subprocess.run(cmd)
            if res.returncode:
                raise click.ClickException(f"setup of {n} failed ({res.returncode})")


@admin.command(context_settings=CONTEXT)
@global_options
def libraries():
    """List configured libraries."""
    maybe_remote()
    cfg = state().config
    if not cfg.libraries:
        click.echo("no libraries configured; see `mytube admin config --init`", err=True)
    for n, lib in cfg.libraries.items():
        mark = "*" if lib.get("default") else " "
        grp = f"  group={lib['group']}" if lib.get("group") else ""
        try:
            where = str(cfg.library_dest(n))
        except KeyError as err:
            where = f"ERROR: {err.args[0]}"
        click.echo(f"{mark}{n:16s} {lib.get('type', '?'):8s} {where}{grp}")


@admin.command(context_settings=CONTEXT)
@global_options
def pipelines():
    """List pipelines and their steps."""
    maybe_remote()
    for name, p in sorted(pipeline_mod.pipelines(state().config).items()):
        click.echo(f"{name:10s} {' -> '.join(p.steps)}")
        for step, opts in p.options.items():
            click.echo(f"{'':10s}   {step}: {opts}")


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    cli.main(args=argv, prog_name="mytube", obj=State(argv=list(argv)))
