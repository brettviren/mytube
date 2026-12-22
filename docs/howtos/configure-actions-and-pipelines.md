# Configure actions and pipelines

## Atomic actions

`mytube do <action>` runs one step.  Try them on any file:

```sh
mytube do classify ~/Downloads/*.mkv        # movie, episode, video, audio
mytube do name ~/Downloads/Some.Show.S01    # show new names, change nothing
mytube do rename -n ~/Downloads/Some.Show.S01
mytube do subtitles The.Matrix.1999.mkv
mytube do transfer -L movies "The Matrix (1999)/The Matrix (1999).mkv"
mytube do download https://www.youtube.com/watch?v=jNQXAC9IVRw
```

Defaults for the actions come from config sections:

```toml
[download]
dir = "~/Downloads/mytube"
sub_langs = ["en"]

[subtitles]
langs = ["en"]               # [] turns subtitle search off
providers = ["opensubtitlescom"]

[subtitles.provider_configs.opensubtitlescom]
username = "me"
passname = "web/opensubtitles.com"   # first line of `pass web/opensubtitles.com`

[naming]
lookup = true                # canonical titles from TMDb / TVMaze
video = "{date:%Y}/{date:%Y-%m-%d} {title}"

[transfer]
move = false
```

## Pipelines

`mytube run <pipeline>` runs a sequence of actions.  List them:

```sh
mytube admin pipelines
mytube run movie -h
```

Set a step option for one pipeline in the config:

```toml
[pipelines.video.transfer]
library = "personal"

[pipelines.youtube.transfer]
library = "youtube"
```

Or for one run with `-O STEP.KEY=VALUE` (values are TOML):

```sh
mytube run movie Alien.1979.mkv -n -O transfer.move=true -O subtitles.langs='[]'
```

Options of a command go after it; only `-n`, `-y`, `-c` and `--on` may
also come before (`mytube -n run movie …`).

A step with an unknown option fails and lists the step's options.

Define a new pipeline from the actions `download`, `classify`, `name`,
`rename`, `subtitles` and `transfer`:

```toml
[pipelines.grab]
help = "Download on the server straight into the youtube library"
steps = ["download", "transfer"]
download = { dir = "/tmp/mytube" }
transfer = { library = "youtube", move = true }
```

```sh
mytube run grab --on yobox https://www.youtube.com/watch?v=jNQXAC9IVRw
```

## Auto detection

With no command, mytube classifies its arguments and runs the matching
pipeline (`youtube`, `movie`, `series`, `video`).  `-n` shows the guesses:

```sh
mytube -n ~/Downloads/stuff 2>&1 | less        # the plan goes to stderr
mytube ~/Downloads/Odd.Named.Show --as series   # override the guess
```
