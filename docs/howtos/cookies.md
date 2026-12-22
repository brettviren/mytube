# Get and push YouTube cookies

yt-dlp needs a logged-in browser's cookies for many YouTube downloads.

1. Log in to YouTube in your browser.

2. Export the cookies (only youtube.com and google.com are kept; the file
   is mode 600):

   ```sh
   mytube admin cookies -b waterfox -p tv
   ```

   `-p` takes a profile name from `profiles.ini`, the part of a
   `~/.waterfox/<hash>.<name>` directory after the dot, or a path.
   Without `-p` the profile with the newest cookies is used.  Other
   browsers: `firefox`, `chrome`, `chromium`, `brave`, …

3. Make that the default in the config:

   ```toml
   [cookies]
   browser = "waterfox"
   profile = "tv"
   push = ["yobox:/home/bv/.config/mytube/cookies.txt"]
   ```

4. Export and copy to the server in one go (a `push` entry on this host
   is just a local copy):

   ```sh
   mytube admin cookies -n      # show what would happen
   mytube admin cookies
   ```

5. Check it worked, here and on the server:

   ```sh
   mytube admin check | grep cookies
   mytube admin check --on yobox | grep cookies
   mytube do download -n https://www.youtube.com/watch?v=jNQXAC9IVRw
   ```

Re-run step 4 when `check` reports the cookies expired or too old.
