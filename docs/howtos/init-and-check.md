# Initialize and check

Install mytube on every machine you will run it on, including the server:

```sh
uv tool install /path/to/mytube
mytube -h
```

Write a starting config, then edit its `[libraries.*]` tables:

```sh
mytube admin config --init
$EDITOR ~/.config/mytube/config.toml
```

Each library names a `host` and a `path` on it.  On that host the path is
used directly; anywhere else it is reached with rsync over ssh, so the same
file can be synced to all your accounts:

```toml
[libraries.movies]
type = "movies"          # movies, series, videos or music
host = "yobox"
path = "/mnt/boxdsk2/jellyfin/movies"
group = "jellyfin"       # files land group-writable by Jellyfin
```

See what mytube made of it:

```sh
mytube admin libraries   # where each library resolves from this host
mytube admin config      # effective config (passwords hidden)
```

Let the `jellyfin` group manage the library directories (one time, as
root via sudo on the server).  Read the printed commands, then apply:

```sh
mytube admin setup-library movies shows personal youtube
mytube admin setup-library movies shows personal youtube --apply
```

Setup adds you to `jellyfin`.  Group changes only reach new logins, so
close any reused ssh master connection before checking:

```sh
ssh -O exit yobox        # harmless if there is none
mytube admin check
```

`check` exits non-zero if anything fails and says why, e.g. `missing` or
`not writable by bv (owner …; groups …)`.  Run it on the server too:

```sh
mytube admin check --on yobox
```
