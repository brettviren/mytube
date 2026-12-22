# Plan, edit and apply a big move

For a directory of many mixed files, write down where every file would
go, fix that by hand, then carry it out.  Nothing moves until `apply`, and
a plan with a mistake moves nothing at all.

Work on the server, so moves are renames on its disk:

```sh
ssh yobox
cd /mnt/boxdsk2/old-stuff
```

## 1. Make a plan

```sh
mytube plan . --move -o ~/old-stuff.plan.toml
```

Options: `--no-lookup` (names from file names only, no TMDb/TVMaze),
`--as video` (force one kind for everything), `-l en` (fetch English
subtitles for movies and episodes when applying).  Without `--move` the
plan copies and keeps the originals.

## 2. Edit it

```sh
$EDITOR ~/old-stuff.plan.toml
```

Each file has an entry; the comment shows what mytube guessed:

```toml
[defaults]
move = true
subtitles = []

[[item]]
# movie    Family trip (2015)
source = "/mnt/boxdsk2/old-stuff/Family trip 2015.mp4"
kind = "movie"
library = "movies"
name = "Family trip (2015)/Family trip (2015).mp4"
```

Fix what is wrong.  Here, a home video guessed as a movie:

```toml
kind = "video"
library = "personal"
name = "2015/2015-08-01 Family trip.mp4"
```

- `kind`: `movie`, `episode`, `video`, or `skip` to leave the file alone.
  Audio and anything else mytube does not handle start as `skip`.
- `library`: a name from `mytube admin libraries`.
- `name`: the path inside the library, with the same extension as the
  source.  Subtitle `sidecars` are renamed to match it.
- Home videos get suggested titles; this is the place to improve them.

Things to look for: home videos with a year in the name guessed as movies,
`Untitled` videos, wrong show names, and episodes from the same show
spelled two ways.

## 3. Check, then apply

```sh
mytube apply ~/old-stuff.plan.toml -n
mytube apply ~/old-stuff.plan.toml
```

`apply` first checks the whole plan: unknown kinds or libraries, missing
sources, absolute or `..` names, changed extensions, and two files with
the same destination.  It lists every problem and stops before touching
anything.  Fix the plan and run it again.

Moves within one disk are renames and are instant.  Anything else is
copied with rsync and, with `move = true`, then deleted.  Files and new
directories get the library's group (`jellyfin`) with group write.

Override the plan's settings for one run:

```sh
mytube apply ~/old-stuff.plan.toml --copy           # keep the originals
mytube apply ~/old-stuff.plan.toml -l en            # also fetch subtitles
```

## 4. Tidy up

```sh
find . -type d -empty -delete
find . -type f | head          # what was skipped
mytube admin check
```

Then rescan the libraries in Jellyfin.
