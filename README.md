# rns-blog

A small blog for a Reticulum node. You write, edit, publish and delete posts
from a NomadNet client, over the mesh. Visitors read the blog as ordinary
NomadNet pages on your node's usual address.

Published posts are plain `.mu` files that rns-blog writes into the folder
your page server (NomadNet) already serves. Nothing runs when a visitor reads
a page, so the reading side cannot break at request time.

Status: first version. It has been tested against NomadNet 1.5.2 and RNS 1.6.2
on a desktop. It has not been run on a router or a radio link. See
`docs/known-gaps.md` for what the tests do not cover and what is known to be
wrong.

Repository: `https://github.com/OWNER/rns-blog` (placeholder, replace with the
real address before publishing).

## How it fits together

There are two addresses.

- **Authors** use the address of the rns-blog daemon. `rns-blog init` and
  `rns-blog address` print it. You open it in NomadNet like any node. It shows
  a dashboard of your drafts and published posts, and the screens to write and
  edit them. It shows nothing to anyone who is not on the author list.
- **Readers** use your node's own address, the one NomadNet already announces.
  The blog is at `/page/blog/index.mu` on it.

```
NomadNet (you, identified) --> rns-blog daemon --writes--> <pages folder>/blog/*.mu
NomadNet (a reader) --------> NomadNet node ----reads----> <pages folder>/blog/*.mu
```

Login is by Reticulum identity. There are no passwords. The daemon only
accepts requests from identity hashes listed in `authors`.

The daemon announces its address at startup and every 6 hours, with the blog
title as the name. NomadNet clients that hear it list the author address among
the nodes they have seen, under the blog title. Anyone can open it, but they
only see a page saying they are not recognised.

## Requirements

- Python 3.11 or later.
- A running shared Reticulum instance: `rnsd`, or NomadNet running with its
  own shared instance, on the same machine. The daemon attaches to it and
  refuses to start without one. It never opens interfaces itself.
- NomadNet (or another page server) serving pages from a folder on the same
  machine. rns-blog writes into that folder. NomadNet is what this was built
  and tested against. NomadNet serves pages only when node hosting is on: in
  its config file (`~/.nomadnetwork/config`), under `[node]`, set
  `enable_node = yes` (the key in NomadNet 1.5.2; its default config ships
  with `no`). Its pages folder is `~/.nomadnetwork/storage/pages` unless
  `pages_path` is set in the same section.
- Python's `sqlite3` module. On OpenWrt and ImmortalWrt it is a separate
  package:

  ```
  opkg install python3-sqlite3
  ```

  According to OpenWrt's package definitions, the full `python3` package
  pulls it in and `python3-light` does not. That was read from the package
  files, not tried on a device. Check with `python3 -c "import sqlite3"` on
  the device; it should print nothing.

The only Python dependency is `rns` (1.4 or later).

## Install

```
pip install rns-blog
```

Until it is on PyPI, install from a checkout:

```
pip install .
```

On OpenWrt, `pip` may need to be installed first (`opkg install python3-pip`).
If `rns` came from the system package manager (for example `opkg install
python3-rns` or your distribution's package), install rns-blog without
letting pip fetch a second copy of `rns`:

```
pip install --no-deps .
```

If pip refuses with "externally-managed-environment" (Debian, Ubuntu,
recent Fedora and others), install into a virtual environment instead:

```
python3 -m venv ~/rns-blog-venv
```

```
~/rns-blog-venv/bin/pip install .
```

The command is then `~/rns-blog-venv/bin/rns-blog`. Use that full path in
the service files below.

## Set up

### 1. Create the config

```
rns-blog init
```

This creates `~/.rns-blog/` (mode 0700) with `config.toml`, `identity` (the
daemon's private key, mode 0600) and `blog.db`, and prints the author address
and the next steps. Running it again does not overwrite anything.

To keep the files elsewhere, put `--config DIR` before the command, for
example `rns-blog --config /etc/rns-blog init`. Use the same option on every
command.

### 2. Configuration keys

`config.toml` has these keys. An unknown key is an error.

| Key | Default | Meaning |
|---|---|---|
| `title` | `"My blog"` | The blog's name. Shown at the top of the public index and used as the announce name. One line, not empty. |
| `authors` | `[]` | List of identity hashes (32 hex characters) allowed to write. Must not be empty to run. Hashes pasted with `<...>` or colons are accepted; a hash listed twice counts once. |
| `pages_dir` | `"~/.nomadnetwork/storage/pages"` | The page server's pages folder. An absolute path (it may start with `~`). Must exist and be writable. |
| `blog_dir` | `"blog"` | Folder inside `pages_dir` that rns-blog writes to. Letters, digits, `.`, `-` and `_` only, not starting with a dot. |
| `home_link` | `":/page/index.mu"` | Where the "Home" link on the public index points. Empty (`""`) leaves it out. No backtick, `]` or line break. |
| `cache_seconds` | `300` | How long, in seconds, a reader's NomadNet client may cache a public page. |
| `listing_delay` | `90` | Seconds between publishing a post and listing it on the index. See step 3. |

The config is read when the daemon starts. After editing it, restart the
daemon.

Changing `pages_dir` or `blog_dir` after posts are published moves the
blog. At the next start (or `rns-blog rebuild`), rns-blog removes the pages
it wrote from the old folder, if that folder still exists, and writes every
published post and the index into the new one. It never touches other files
in either folder. If the new folder already holds an `index.mu`, or a file
at a published post's address, that rns-blog did not write, it refuses to
start, names the file, and leaves both folders as they were. Remember to
update the "Read my blog" link on your node's home page (step 7).
### 3. Let NomadNet see new posts

NomadNet reads the list of page files when it starts. A page file created
later is not served until NomadNet rescans, and by default it never rescans.
So new posts would not appear until you restart NomadNet.

Fix this once. In NomadNet's config file (`~/.nomadnetwork/config`), under the
`[node]` section, set:

```
page_refresh_interval = 1
```

The value is in minutes. Then restart NomadNet once. From then on a new file
is served within about a minute (NomadNet checks every 5 seconds whether the
interval is up).

This is why `listing_delay` exists. When you publish a post, its own page is
written at once, but it is added to the blog's list only after `listing_delay`
seconds (90 by default, enough for a one-minute rescan plus the check
interval). Otherwise the list could link to a page NomadNet has not picked up
yet. Editing a post that is already published, or republishing one that was
listed before, needs no wait.

If you set `page_refresh_interval` higher than 1, raise `listing_delay` to
cover it.

Editing the text of a published post shows up at once, because NomadNet reads
the file from disk on every request. Readers' clients may show their cached
copy for up to `cache_seconds`.

A deleted or unpublished post's file is removed at once, but NomadNet keeps
the address registered until it restarts. A reader who opens the old address
gets no answer and the request times out, instead of a "not found" page.

### 4. Find your identity hash and add it to `authors`

rns-blog identifies you by the identity NomadNet uses, and NomadNet does not
show that hash anywhere. The easy way to get it:

1. Do step 5 below (start the daemon) and open the author address in
   NomadNet. You will see the "not recognised" page.
2. Do the "identify on connect" steps below and reconnect. The page now shows
   "You presented the identity hash" followed by 32 hex characters.
3. Copy that hash into `authors` in `config.toml`:

   ```toml
   authors = ["0123456789abcdef0123456789abcdef"]
   ```

4. Restart the daemon. The config is read at startup.

The daemon will not start while `authors` is empty. For the first run, put
a placeholder of 32 zeros (`"00000000000000000000000000000000"`) in the list,
then replace it with your hash.

### 5. Run the daemon

```
rns-blog run
```

It runs in the foreground until you press Ctrl+C or stop it with SIGTERM. If
Reticulum's config is not in the default place, pass it:

```
rns-blog run --rnsconfig /root/.reticulum
```

The daemon checks the config and the pages folder before it touches
Reticulum, then attaches to the running shared instance. It prints:

```
Author address: <32 hex characters>
Address reachable: <32 hex characters>
```

**First start on RNS 1.6 or later.** RNS 1.6 asks every destination for a
one-time proof of work (a "stamp") before it will answer anyone or announce.
On first start the daemon prints:

```
Preparing the address (a one-time proof of work); this may take minutes on a slow device. It cannot be reached until this finishes.
```

On a desktop this takes seconds (about 16 on the machine it was measured on).
On a router it may take minutes. During that time the author address cannot be
opened. When it finishes the daemon prints `Address reachable:` and announces.
The result is saved in Reticulum's config directory under `storage/stamps/`,
so it happens once for this identity, not on every start. Older RNS versions
have no stamps and skip this.

If the daemon prints `no Reticulum shared instance is running; start rnsd (or
NomadNet) first`, start `rnsd` (or NomadNet) and run it again.

Only one rns-blog at a time can use a config directory. `run` and `rebuild`
hold a lock on the file `lock` in it while they work; a second `run`, or a
`rebuild` while the daemon runs, stops at once with `another rns-blog ... is
using <config dir>; stop it first`. The lock is released when the process
ends, however it ends.

Post dates come from the machine's clock when you publish. A router without
a battery-backed clock may start with the wrong time until it syncs over the
network; a post published then gets that wrong date, and keeps it.

### 6. Turn on "identify on connect" in NomadNet

The daemon can only recognise you if NomadNet sends your identity when it
connects. NomadNet does that only for saved nodes with the option ticked.

1. In NomadNet, open the author address (Ctrl+U, paste the address).
2. While connected, press Ctrl+S to save it as a node.
3. Go to Network, then Saved Nodes. Select the node and choose Info.
4. Tick "Identify when connecting", then Save.
5. Disconnect and open the address again.

You should now see the dashboard. If you still see the "not recognised" page,
it shows which hash was presented (or that none was). Add that hash to
`authors`.

### 7. Link to the blog from your node's home page

Add this line to your node's own `index.mu` (for NomadNet,
`~/.nomadnetwork/storage/pages/index.mu`):

```
`[Read my blog`:/page/blog/index.mu]
```

If you changed `blog_dir`, use that name in place of `blog`.

## Running as a service

Both files below are examples. They have not been tested on a device; check
the paths and user before use.

### OpenWrt / ImmortalWrt (procd)

`contrib/rns-blog.init` is a procd init script. It starts the daemon at
boot and restarts it whenever it exits, 10 seconds later, without giving up.
It has three paths at the top: `PROG`, the `rns-blog` command
(`/usr/bin/rns-blog`), `CONFIG_DIR` (`/root/.rns-blog`) and `RNS_CONFIG_DIR`
(`/root/.reticulum`). Edit them to match your install. To find the command,
run `command -v rns-blog` (with the virtual environment active, if you used
one).

```
cp contrib/rns-blog.init /etc/init.d/rns-blog
```

```
chmod +x /etc/init.d/rns-blog
```

```
/etc/init.d/rns-blog enable
```

```
/etc/init.d/rns-blog start
```

procd starts services in order of their `START` number. The script uses 99,
so it starts after `rnsd` only if the init script that runs `rnsd` has a
lower number; check it. If rns-blog starts first it exits with "no Reticulum
shared instance is running" and procd restarts it, so it still comes up,
after a delay.

### systemd

`contrib/rns-blog.service` is a unit that starts after `rnsd.service` and
restarts the daemon whenever it exits (`Restart=always`: RNS ends the process
with exit code 0 when it loses the shared instance). Edit `User=` and the
four paths: `HOME` in `Environment=`, and in `ExecStart=` the `rns-blog`
command, the config directory and Reticulum's config directory. For a
virtual environment the command is `<venv>/bin/rns-blog`.

```
cp contrib/rns-blog.service /etc/systemd/system/rns-blog.service
```

```
systemctl daemon-reload
```

```
systemctl enable --now rns-blog
```

Logs go to the journal (`journalctl -u rns-blog`). On OpenWrt there is no
persistent log by default; use `logread`.

## Writing

Open the author address in NomadNet. The dashboard lists drafts, then
published posts, newest first. Posts are written in micron, NomadNet's markup.

- **New post** asks for a title and a body. Saving makes a draft. Drafts are
  never written to the pages folder.
- **Publish** gives the post its address (a short name made from the title,
  fixed from then on) and writes its page. **Unpublish** removes the page and
  turns the post back into a draft, keeping the address. **Delete** asks first
  and removes the post for good.
- **Edit** shows the title in a field and the body line by line, each line
  with Edit, Delete and "Insert after" links, plus "Insert at top". There is
  also a field to append several lines at the end and one to replace the whole
  body. Each edit page shows the body only as literal text, so what you see is
  what is stored.
- A change to a published post is live as soon as you save it. There is no
  separate draft copy of a published post.
- Published posts are sorted and dated by the day they were first published.
  Editing or republishing does not move them. Drafts are dated by their last
  change.

Editing one line opens a field. If the line is plain enough, the field is
pre-filled with it and you change it in place. A line or title is pre-filled
unless it contains `>`. NomadNet ends a field's pre-filled text at the first
`>`, so such a line cannot be shown in the field. Instead the screen shows the
line as written above an empty field, and you retype it. The same applies to a
title containing `>`.

Pressing Enter inside a field adds a line break. A multi-line value saved into
a line field replaces that one line with those lines. Titles are single-line;
line breaks in a title become spaces, backticks are removed and `[` and `]`
become `(` and `)`, because they would break links.

Every author link and the cache header (`#!c=0`) keep NomadNet from showing a
stale author screen.

### Known limits when editing

NomadNet removes some characters from the whole page before it shows it:
combining marks, invisible format characters (such as the soft hyphen and
the zero-width joiner), emoji variation selectors and skin-tone modifiers.
So when a line or a title holding them is pre-filled into a field, the field
arrives without them, and saving it saves them lost.

rns-blog stores text in Unicode NFC, so an accent typed as a letter plus a
combining mark is stored as one composed letter (for example `é`), which
NomadNet leaves alone. What is still at risk when you edit a line, or the
title, in place:

- a combining mark with no composed form (for example `q̃`, and many
  letters in scripts that depend on combining marks);
- soft hyphens and zero-width joiners (joined emoji such as 👩‍💻 fall
  apart);
- emoji variation selectors (❤️ becomes ❤) and skin-tone modifiers.

Check such lines and titles after editing them. Writing a post with the New
post screen, "Insert", "Append" or "Replace whole body" is not affected,
because those fields start empty.

## Rebuilding the files

To regenerate every file from the database, for example after editing the
database by hand or wiping the pages folder:

```
rns-blog rebuild
```

This does not need Reticulum to be running, and refuses to run while the
daemon is running (stop the daemon first; starting the daemon rebuilds
anyway). It writes every published post and the index, and deletes files
rns-blog wrote that no longer belong to a published post. The index lists
only posts whose `listing_delay` has passed. If `pages_dir` or `blog_dir`
changed since the last run, it moves the blog as described under
"Configuration keys".

The lock is per config directory. A second config directory with its own
`blog.db` pointed at the same folder refuses to start, because the first
one's `index.mu` is not its own. A copy of the config directory, database
included, is not caught: it would write over the same pages. Do not run a
copy against a folder the original still uses.

rns-blog will not overwrite or delete a file in the pages folder that it did
not write. If `blog/index.mu` already exists and is not rns-blog's, the daemon
refuses to start and says which file. Move it or choose another `blog_dir`. If
a post's page would land on a file that is not rns-blog's, the post gets the
next free address (the slug with a number added) instead.

## Adding an API later

There is no API yet. One can be added at the daemon's own address, under a
path such as `/api/`, calling the same `Blog` core the author screens call.
The daemon serialises every call into `Blog` and `Publisher` with one lock
(`BlogServer.lock`): requests arrive on RNS's threads, and neither the core
nor the publisher locks across an operation. API handlers must take that
same lock.

## Page servers other than NomadNet

rns-page-node serves a folder of pages the same way, so it should work.
It has not been tried. The same rescan caveat applies: check its documentation
for how it picks up new files.

## ReTiCaBrowser

ReTiCaBrowser (an iOS NomadNet-style browser) can read the public blog, but
cannot be used to write yet:

- It does not identify itself on a link, so the author screens show it the
  "not recognised" page.
- It ignores the cache header `#!c=` and keeps pages it fetched for as long as
  the app runs, so public pages can look stale until you reload.

Both are changes needed in the app, not here. The details are in
`docs/retica-browser-requirements.md`. The author screens are built so they
work once the app can identify.

## Troubleshooting

- **`no Reticulum shared instance is running`**: start `rnsd` or NomadNet, then
  `rns-blog run`.
- **`authors is empty`**: add an identity hash to `authors` (step 4).
- **`pages_dir ... does not exist`**: set `pages_dir` to your page server's
  pages folder, and create it if needed.
- **`... exists and was not written by rns-blog`**: a file with the same name
  is in the way. Move it or choose another `blog_dir`.
- **`another rns-blog ... is using <config dir>`**: the daemon (or a
  rebuild) is already running with this config directory. Stop it first.
- **`the blog folder moved from ... could not be removed`**: after a change
  of `pages_dir` or `blog_dir`, an old page could not be deleted. Delete it
  by hand and start again.
- **`... has database version ...`**: the database was written by a newer
  rns-blog. Use that version.
- **The author address times out right after first start**: the daemon may
  still be preparing the address (see step 5), or has just started and
  announced. Wait for `Address reachable:` in its output, then try again. After
  a restart, a client that already tried may need to wait up to about a minute
  before a retry works.
- **A new post is missing from the list**: it is listed `listing_delay`
  seconds after publishing. If it never appears, check that
  `page_refresh_interval = 1` is set under `[node]` and NomadNet has been
  restarted since.
- **A new post's page does not open**: NomadNet has not rescanned yet. Wait a
  minute, or check the same setting.
- **You get the "not recognised" page**: follow step 6, and check the hash
  shown on the page is in `authors`.

## Tests

```
pip install -e ".[dev]"
```

```
pytest
```

The suite starts real `rnsd` processes on temporary configs and takes about
two minutes. It never touches `~/.reticulum` or a real NomadNet. `pytest -m
"not rns"` skips the tests that start `rnsd` and runs in seconds.

`docs/release-check.md` is the manual pass to run against a real NomadNet node
and client before a release. `docs/known-gaps.md` lists what the tests do not
cover.

## Licence

MIT. See `LICENSE`.
