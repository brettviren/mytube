# Sort a mixed directory into libraries

Goal: an old directory on the server, owned by you, holding movies,
episodes, home videos and YouTube downloads, emptied into the right
Jellyfin libraries.

This guide runs pipelines directly, which suits a directory of a few dozen
files.  For more, or to review every name before anything moves, see
[Plan, edit and apply a big move](plan-and-apply.md).

Work on the server, so files move over its local disk, not the network:

```sh
ssh yobox
cd /mnt/boxdsk2/old-stuff
```

## 1. Look before touching anything

```sh
mytube -n . --no-lookup 2>&1 | less    # kinds and new names from file names
mytube -n . 2>&1 | less                # with online title lookup
```

The `detected …` lines group the files by pipeline.  What mytube decides:

- YouTube downloads (`Title [videoid].ext`) and names that start with a
  date (`2019-07-04 Fireworks.mp4`) are **videos**.
- A video with a year or release tags in its name (`Family trip 2015.mp4`)
  is guessed to be a **movie**.  Look out for these.
- Audio files are `unhandled` and left alone.
- Only video and subtitle files move.  `.nfo` files and artwork stay
  behind.

## 2. Separate what each library should get

Move the YouTube downloads and the misguessed home videos into their own
directories:

```sh
mkdir ../yt ../home
find . -regex '.*\[[A-Za-z0-9_-]\{11\}\]\.[a-z0-9]*' -exec mv -t ../yt {} +
mv 'Family trip 2015.mp4' ../home/      # etc.
mytube -n do transfer ../yt -L youtube --as video
mytube -n run video ../home
```

## 3. Move them

Use `--move`, or files are copied and the originals kept.  Global options
(`-n -y -c --on`) go anywhere.  Command options go after the command
(`do transfer`, `run video`) or after `mytube` when there is no command.

```sh
mytube do transfer ../yt -L youtube --as video --move   # keeps yt-dlp names
mytube run video ../home --move                         # asks for each title
mytube . --move -O subtitles.langs='[]'                 # the rest, no subtitle search
```

Add `-y` to accept the suggested title for each home video instead of
being asked.  A video's date comes from its recording metadata, else a
date in its name, else the file time; set it with `-O name.date=2015-06-01`.  Leave out `-O subtitles.langs='[]'` to fetch English
subtitles for the movies and episodes.  For a big directory, work through
it in batches (one show, one year of videos) instead of `.`.

## 4. Tidy up and verify

```sh
find . ../yt ../home -type d -empty -delete   # --move leaves empty directories
find . -type f | head                         # what was left behind
mytube admin check
```

Then rescan the libraries in Jellyfin.

With `--move`, files going to a library on the same disk are renamed
there instantly; anything else is copied, then deleted.
