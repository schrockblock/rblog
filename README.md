# rns-blog

rns-blog adds a blog to a NomadNet node. You log in with your Reticulum
identity, write posts from a NomadNet client, and publish them as ordinary
pages on the address your node already announces.

A published post is a `.mu` file in NomadNet's pages folder. NomadNet serves
it like any other page, so readers need nothing new, and the blog stays up if
rns-blog is stopped. Drafts stay in a database that NomadNet never sees.

Version 0.1.0 runs on the author's own node: an aarch64 router with ImmortalWrt
25.12.1, Python 3.13, RNS 1.6.0 and NomadNet 1.5.0. The test suite runs against
RNS 1.6.2 and NomadNet 1.5.2. It has not been measured over a LoRa link.

## Two addresses

Your node ends up with two addresses, and mixing them up is the easiest
mistake to make.

| Address | Who uses it | What it shows |
|---|---|---|
| Your NomadNet node | Readers | The blog, at `/page/blog/index.mu` |
| The author address, created by rns-blog | You | Drafts, published posts and the editing screens |

rns-blog announces the author address under your blog's title when it starts
and every 6 hours after that, so strangers will see it in their node lists.
Anyone who opens it without being on your author list gets a page saying they
are not recognised.

## Requirements

- Python 3.11 or later, with the `sqlite3` module.
- `rnsd` (or another shared Reticulum instance) running on the same machine,
  RNS 1.4 or later.
- NomadNet on the same machine with `enable_node = yes` under `[node]` in its
  config.

On OpenWrt and ImmortalWrt, pip and `sqlite3` are separate packages. From
release 25.12:

```
apk add python3-pip python3-sqlite3
```

On older releases:

```
opkg install python3-pip python3-sqlite3
```

## Install

Install rns-blog into the same Python that runs `rnsd`. `--no-deps` stops pip
from replacing the copy of `rns` you already have.

```
pip3 install --no-deps https://github.com/schrockblock/rblog/archive/refs/heads/main.zip
```

If pip answers `externally-managed-environment`, as it does on Debian and
Ubuntu, use a virtual environment. Leave out `--no-deps` this time, because the
new environment has no `rns` yet:

```
python3 -m venv ~/rns-blog-venv
```

```
~/rns-blog-venv/bin/pip install https://github.com/schrockblock/rblog/archive/refs/heads/main.zip
```

The command is then `~/rns-blog-venv/bin/rns-blog`.

pip downloads `setuptools` to build the package. For a node with no internet
access, build the wheel on another computer with `pip wheel --no-deps` and the
same URL, copy the `.whl` file over, and install that file with
`pip3 install --no-deps`.

## Set up

### 1. Create the config

```
rns-blog init
```

This creates `~/.rns-blog/` with a config file, a private key and an empty
database, then prints your author address. To keep the files somewhere else, put
`--config` before the command, and use it every time:

```
rns-blog --config /data/rns-blog init
```

### 2. Edit config.toml

Three settings need your attention:

```toml
title = "Notes from the hill"
authors = ["00000000000000000000000000000000"]
pages_dir = "~/.nomadnetwork/storage/pages"
```

`pages_dir` must be the folder your NomadNet serves. If you start NomadNet with
`--config /data/nomadnet`, that is `/data/nomadnet/storage/pages`.

rns-blog will not start with an empty `authors` list. The 32 zeros are a
stand-in until step 5 shows you your own hash.

### 3. Make NomadNet rescan its pages

By default NomadNet looks for page files only when it starts, so a new post
would not be served until the next restart. In NomadNet's config, under
`[node]`, set:

```
page_refresh_interval = 1
```

Restart NomadNet once. It now rescans every minute.

### 4. Start rns-blog

```
rns-blog run
```

Add `--rnsconfig DIR` after `run` if Reticulum's config is not in the default
place. Wait for this line:

```
Address reachable: <your author address>
```

Newer RNS releases ask each address for a one-time proof of work. On RNS 1.6.2
it took 16 seconds on a desktop, and a router will need longer. RNS 1.6.0 did
not ask for it. The result is saved, so later starts skip it.

### 5. Add yourself as an author

NomadNet sends your identity only to saved nodes where you have allowed it.

1. In NomadNet, press Ctrl+U and open the author address. You get the "not
   recognised" page.
2. Press Ctrl+S to save the address as a node.
3. Open Network, then Saved Nodes. Select the node and choose Info.
4. Tick "Identify when connecting" and choose Save.
5. Disconnect and open the address again. The page now shows your identity hash.

Put that hash in `authors` in place of the zeros, and restart rns-blog. The next
time you connect, you get the dashboard. Copy the hash from this page: an LXMF
address is also 32 characters long, but it will not work here.

[ReTiCaBrwsr](https://github.com/schrockblock/retica-brwsr) on iOS can be used
for writing too, in versions that identify themselves to a node.

### 6. Link to the blog from your home page

Add this line to your node's `index.mu`:

```
`[Read my blog`:/page/blog/index.mu]
```

## Run it as a service

On OpenWrt and ImmortalWrt, download the init script:

```
wget -O /etc/init.d/rns-blog https://raw.githubusercontent.com/schrockblock/rblog/main/contrib/rns-blog.init
```

Open it and set the three paths near the top: the `rns-blog` command (find it
with `command -v rns-blog`), your rns-blog config directory, and Reticulum's
config directory. Then:

```
chmod +x /etc/init.d/rns-blog
```

```
/etc/init.d/rns-blog enable
```

```
/etc/init.d/rns-blog start
```

Read its output with `logread`. If it starts before `rnsd` at boot, it exits and
is started again 10 seconds later. The author's router runs an adapted copy of
this script.

For systemd, copy [`contrib/rns-blog.service`](contrib/rns-blog.service) to
`/etc/systemd/system/`, set `User=` and the four paths in it, and run
`systemctl enable --now rns-blog`. This unit has not been tested on a real
machine yet.

## Write and publish

The dashboard lists your drafts, then your published posts.

**New post** takes a title and a body, and saves a draft. **View** shows the
draft as readers will see it. **Publish** writes the page, and the post appears
in the public list 90 seconds later, once NomadNet has had time to find the
file. Clients do not cache the list while a post is waiting to join it, but one
that saved the list before you published may need a reload. **Unpublish** takes
the page down and turns the post back into a draft.

Editing works line by line. Each line has Edit, Delete and "Insert after"
links, and you can also append lines or replace the whole body. Long text wraps
in the edit box but is still one line of the post. Pressing Return starts a new
line, which you then edit separately: a NomadNet page cannot fill in a box with
several lines, so the blog cannot offer a whole post for editing.

Saving a change to a published post changes the public page at once. A reader's
client can keep showing its cached copy for up to 5 minutes.

The post's address comes from its title when you first publish it, and stays the
same if you rename the post.

Posts are written in micron, NomadNet's markup:

```
>>A heading
Some `!bold`! text and some `*italic`* text.
`[Another page on this node`:/page/index.mu]
```

Start your headings at `>>`, because the post title uses `>`.

### Write in Markdown instead

The scripts in [`tools/`](tools/) convert Markdown to micron and send posts to
your node as drafts. They run on your own computer, from a copy of this
repository, and need key-based `ssh` access to the node.

```
python3 tools/push_drafts.py --host root@192.0.2.1 --config /data/rns-blog my-post.md
```

Check the draft in your client, then publish it from the dashboard. Sending the
file again replaces the draft with the same title and leaves published posts
alone. To see how your client draws each kind of formatting, send
[`tools/sample.md`](tools/sample.md).

Web links become plain text with the address beside it. Images become their alt
text, and tables become aligned plain text.

### Limits

- Every author can edit and delete every post.
- There are no images, comments, tags or search, and the public list shows all
  posts on one page.
- A line or title containing `>` has to be retyped to edit it, because NomadNet
  cuts a pre-filled field off at that character.
- Editing a line in place can lose some characters: skin-tone and joined emoji,
  soft hyphens, and accents that have no single-character form. NomadNet removes
  them before the field is shown.
- Post dates come from the node's clock. If a router publishes before it has set
  its clock, the post keeps the wrong date.

## Configuration

Restart rns-blog after changing `config.toml`.

| Key | Default | Meaning |
|---|---|---|
| `title` | `"My blog"` | Name shown on the blog and used in announces |
| `authors` | `[]` | Identity hashes allowed to write |
| `pages_dir` | `"~/.nomadnetwork/storage/pages"` | NomadNet's pages folder |
| `blog_dir` | `"blog"` | Folder for the blog inside `pages_dir` |
| `home_link` | `":/page/index.mu"` | Target of the blog's Home link; `""` removes it |
| `cache_seconds` | `300` | How long clients may cache a public page |
| `listing_delay` | `90` | Seconds before a new post joins the public list |

If you set `page_refresh_interval` above 1 minute, raise `listing_delay` to
match, or the list will link to pages NomadNet has not found yet.

Changing `pages_dir` or `blog_dir` moves the blog at the next start, and links to
the old addresses stop working. rns-blog refuses to overwrite files it did not
write.

## Back up and upgrade

Everything rns-blog needs is in its config directory. Stop the service and copy
the whole directory: `blog.db` holds your posts, and `identity` is the private
key behind your author address. Keep the copy private.

`rns-blog rebuild` writes all the public pages again from the database. Stop the
service before you run it. Starting the service does the same thing.

To upgrade, run this and restart the service. In a virtual environment, use that
environment's `pip`.

```
pip3 install --no-deps --force-reinstall --no-cache-dir https://github.com/schrockblock/rblog/archive/refs/heads/main.zip
```

## Troubleshooting

| What you see | What to do |
|---|---|
| `no Reticulum shared instance is running` | Start `rnsd`, then rns-blog. |
| `authors is empty` | Add a hash to `authors`, or the 32 zeros from step 2. |
| `pages_dir ... does not exist` | Set `pages_dir` to the folder NomadNet serves. |
| `... was not written by rns-blog` | Another file is using that name. Move it, or choose another `blog_dir`. |
| `another rns-blog ... is using` | The service is already running. Stop it first. |
| "No identity was presented" | Repeat step 5 and reconnect. |
| "You presented the identity hash" | Compare that hash with `authors`, and restart rns-blog if you changed it. |
| The author address times out | Wait for `Address reachable:` in the log, then a minute more, and try again. |
| A new post does not open, or is not listed | Wait 2 minutes. If that fails, check `page_refresh_interval` and restart NomadNet. |
| A deleted post times out | Expected. NomadNet forgets the address at its next restart. |

[`docs/known-gaps.md`](docs/known-gaps.md) lists the known bugs and what has not
been tested. Report anything else in the
[issue tracker](https://github.com/schrockblock/rblog/issues).

## Development

From a copy of the repository:

```
pip install -e ".[dev]"
```

```
pytest
```

The full suite takes about two minutes and starts temporary `rnsd` processes. It
does not touch `~/.reticulum` or your NomadNet. Use `pytest -m "not rns"` for the
tests that finish in seconds.

## Licence

MIT. See [`LICENSE`](LICENSE).
