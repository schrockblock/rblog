# rns-blog design

Date: 2026-12-12
Status: awaiting approval

## Intent

A small blog for a Reticulum node. The node owner writes posts over the mesh
from a NomadNet-style client, keeps them as drafts, edits them, and publishes
them. Visitors read a list of posts and each post as ordinary NomadNet pages
on the node's existing address, next to the node's other pages.

Nothing found does this today. `micron-blog` (a Pelican plugin, archived)
builds static pages offline with no in-network authoring. `Node_App_Template`
has a "user blog" page with password login but no drafts and no editing.

The project will be published on GitHub, so someone else must be able to
install it on their own node with `pip` and a short config file.

## Goals

- Log in with a Reticulum identity; no passwords.
- Create a post, save it as a draft, edit it, publish it, unpublish it,
  delete it, all from a NomadNet client.
- Published posts appear as static `.mu` files served by the node's existing
  page server (NomadNet or rns-page-node), with a list page and one page per
  post, linkable from and to the node's other pages.
- A core that a later API can call without changes to it.
- Install with `pip`, configure with one file, run with one command.

## Non-goals (first version)

- The API itself, and any mobile app.
- Comments, tags, search, feeds, images or file attachments.
- Pagination of the post list.
- Password login, user registration, roles. Every allowed author can do
  everything to every post.
- A Markdown or rich-text editor. Posts are micron.
- Starting, configuring or restarting NomadNet or `rnsd`.

## Anti-goals

- Requiring NomadNet to be modified, or scripts to run inside it.
- A draft ever being readable by a visitor.
- Writing, changing or deleting any file in the pages folder that rns-blog
  did not create.

## Constraints

These were checked against the NomadNet source on 2026-12-11/12. Items marked
*unconfirmed* were read from a partial view of the source and must be
confirmed by the builder before the code relies on them (see "First task").

- **Shared RNS instance.** An `rnsd` (or other shared instance) is already
  running. The daemon attaches to it with `RNS.Reticulum()`; it never owns
  interfaces.
- **How NomadNet serves pages.** `Node.py` scans `<configdir>/storage/pages`
  recursively and registers one request handler per file at
  `/page/<relative path>`. Names starting with `.` are skipped. File content
  is read from disk on every request, so an edit to an existing file is live
  at once.
- **New files need a rescan.** The set of paths is a snapshot taken at
  startup. It is refreshed only if `page_refresh_interval` (minutes, in the
  `[node]` section; key name and section *unconfirmed*) is above 0. The
  default is 0, meaning a new file is not served until NomadNet restarts.
- **Client cache.** The NomadNet browser caches a page for 12 hours unless
  the page's first line is `#!c=<seconds>` (*unconfirmed*).
- **Client destination.** The NomadNet browser opens a hash-only address as
  the destination with app name `nomadnetwork` and aspect `node`. A page
  handler has the signature
  `(path, data, request_id, link_id, remote_identity, requested_at)` and
  returns the page as bytes. `data` is a dict, or `None`, with form fields
  under `field_<name>` and link variables under `var_<name>`.
- **Identifying.** The NomadNet browser calls `link.identify()` with the
  user's identity only when "identify on connect" is enabled for that node in
  the client (*unconfirmed*). Without it `remote_identity` is `None`.
- **Form fields.** A text field is written `` `<WxR|name`value> ``; with rows
  above 1 it accepts multi-line typing, and no length cap was found. A
  **pre-filled** value cannot contain a line break, a backtick, `>` or `|`:
  micron is parsed one line at a time, the first backtick ends the field
  header, and the first `>` after it ends the field (*unconfirmed* in
  detail; no escape was found).
- **Target machine.** The author's node is an ImmortalWrt router: aarch64,
  Python 3.13, busybox, procd init, small flash. Dependencies must be pure
  Python and few. Runtime dependency: `rns` only. Minimum Python: 3.11
  (for `tomllib`).

## Target clients and page server

- **Page server: NomadNet.** It is what the author's router runs and what
  every constraint above was checked against. rns-page-node is listed in the
  README as "should work, untested".
- **Author client: the NomadNet text UI.** The author screens are built and
  verified against it, and the release check runs against it.
- **Second client, best effort: ReTiCaBrowser** (the author's iOS browser,
  `/Users/ell/development/ios/apps/ReTiCaBrowser`). The author screens must
  not do anything that only NomadNet can handle when a common form exists.
  Read from its source on 2026-12-12, not run:
  - It parses the same field syntax including rows, and renders rows above 1
    as a multi-line field. Large form bodies are sent as a Resource.
  - A pre-filled value breaks only on `>` and a line break there; backtick
    and `|` are safe. The rule for pre-filling stays NomadNet's stricter one.
  - **It never identifies itself on a link**, so it cannot log in until the
    app gains that. This is work in the app, outside this project.
  - **It ignores `#!c=`** and caches any page fetched without request data
    for as long as the app runs. Requests that carry data are never cached.
    So every link on the author screens carries at least one link variable
    (the builder may use the revision or a counter), which makes each author
    request uncached there and costs nothing in NomadNet. Public pages will
    look stale in that app until reloaded; that too is the app's to fix.

## Approaches considered

1. **Standalone daemon that serves everything.** One process with its own
   page destination serves both the public pages and the author screens.
   Needs nothing else on the node and fits the future API. Rejected because
   the blog would sit at a second address, reached from the node's landing
   page by a cross-node link and a second connection, rather than being part
   of the node's own pages.
2. **Scripts inside NomadNet's pages folder.** Executable `.mu` files run per
   request. Least code. Rejected because a script can only return a page, so
   the API would be a separate project later, and because scripts must find
   the right Python and the database at request time, which is fragile on
   other people's installs.
3. **Plugin for rns-page-node.** Same trade as 2 with a third-party
   dependency whose extension points were not confirmed. Rejected.
4. **Hybrid: daemon for writing, static files for reading (chosen).** The
   daemon has its own address for the author screens and, later, the API.
   Publishing writes plain `.mu` files into the page server's folder. The
   reader side has nothing that can break at request time, and it lives at
   the node's normal address. Costs: a page server is required, and new
   posts wait for its rescan.

The user chose 4, identity-only login, and line-by-line editing (below).

## Design

### Parts

```
NomadNet client (author, identified) ──link──▶ rns-blog daemon
                                                 ├─ author pages (micron)
                                                 ├─ core: posts service
                                                 ├─ store: SQLite
                                                 └─ publisher ──writes──▶ <pages>/blog/*.mu
NomadNet client (visitor) ──link──▶ NomadNet / rns-page-node ──reads──▶ <pages>/blog/*.mu
```

- **Store.** One SQLite file. Owns the schema and nothing else.
- **Core.** The only place rules live: who may act, what a draft is, what
  publishing means, slug assignment, revision checks. Every operation takes
  the caller's identity hash and plain values, and returns plain values or
  raises a typed error. It knows nothing about micron, RNS requests or
  files. The future API calls exactly this.
- **Publisher.** Turns published posts into `.mu` files and keeps the output
  folder in step with the database.
- **Author pages.** Request handlers that read `data`, call the core, and
  render micron. No rules of their own.
- **Daemon.** Loads config and identity, attaches to RNS, creates the
  destination, registers handlers, runs the publisher's timer.

### Posts

| Field | Notes |
|---|---|
| `id` | integer |
| `title` | single line; required to publish |
| `body` | text, micron, lines separated by `\n` |
| `status` | `draft` or `published` |
| `slug` | set at first publish from the title; never changes afterwards, so a post's address is stable; unique |
| `revision` | integer, incremented on every change |
| `author` | identity hash of the creator |
| `created_at`, `updated_at`, `first_published_at`, `published_at` | UTC |

Operations: create draft, set title, replace body, append to body, edit line,
insert line, delete line, publish, unpublish, delete, list (by status), get.

Rules:

- Every operation requires the caller's identity hash to be in the configured
  author list. There is no other permission.
- Every change to an existing post carries the revision the caller last saw.
  If it does not match, the change is refused and nothing is written. This
  keeps a stale line number from editing the wrong line.
- **Saving a change to a published post updates the public page
  immediately.** There is no separate "pending changes" copy. *(Assistant's
  call.)*
- Unpublish returns the post to `draft` and keeps its slug.
- **Dates.** A published post shows and sorts by `first_published_at`, on
  the public list and on the dashboard, so editing or republishing never
  moves it. Drafts show and sort by `updated_at`. *(Assistant's call.)*
- Delete removes the post for good, after a confirmation screen.

### Author screens

Served at the daemon's own destination (`nomadnetwork.node`), so a NomadNet
client can open it by hash. The destination does not announce by default; the
author reaches it by its hash, which `rns-blog init` prints. Announcing is a
config option. *(Unconfirmed: that a non-announcing destination attached to a
shared instance is reachable by path request. If it is not, the daemon
announces once at startup and at a long interval, and the README says so.)*

A request with no identity, or one not on the author list, gets a single page
saying the blog is managed here, the visitor is not recognised, and how to
turn on "identify on connect" for this node. It shows the hash that was
presented, if any, so a new author can be added to the config. No post data
appears on it.

Screens (page names are the builder's to choose):

- **Dashboard.** Drafts, then published posts, newest first, each with its
  title and date and links to view, edit, publish or unpublish, delete. A
  "new post" link.
- **New post.** A title field and a multi-row body field. Saving creates a
  draft.
- **Post view.** The post rendered as visitors would see it, with its status
  and the action links.
- **Edit.** The title in a field, and the body listed line by line with line
  numbers. Each line has links: edit, delete, insert after. There is also
  "insert at top", an "append" field for adding several lines at the end,
  and a "replace whole body" field.
- **Edit line.** One field. It is pre-filled when the line contains no
  backtick, `>` or `|`. Otherwise the line is shown as literal text above an
  empty field and the author retypes it. Saving a multi-line value replaces
  the one line with those lines.
- **Confirm delete.**

Every action link carries the post id and revision as link variables. After
an action the response is the screen the author would want next (edit stays
on edit; publish goes to the post view).

Author pages carry `#!c=0` so the client never shows a stale dashboard.

Titles are single-line and are stripped of backticks before storing, so they
can always be pre-filled and can be placed in generated pages without
escaping. The body is the author's micron and is emitted as written; authors
are trusted.

### Published files

Written to `<pages_dir>/<blog_dir>/`, by default
`~/.nomadnetwork/storage/pages/blog/`:

- `index.mu`: the blog title, an optional link back to the node's home page,
  then every listed post, newest first, as date and linked title.
- `<slug>.mu`: the title, the date, the body, and a link back to the list.

Both start with `#!c=<cache_seconds>` (default 300).

Rules:

- Files are written to a temporary name beginning with `.` in the same
  folder and renamed into place, so the page server never serves half a file
  and never registers the temporary one.
- The publisher records every file it writes. It deletes only files it
  recorded, and it refuses to overwrite a file it did not write (publish
  fails with a clear message).
- **Listing delay.** A post is added to `index.mu` only once
  `first_published_at + listing_delay` has passed, where `listing_delay` is a
  config value in seconds (default 90, to cover a one-minute rescan). The
  post's own file is written at once. This keeps the list from linking to a
  page the server has not registered yet. A timer in the daemon rewrites the
  index when a delay expires, and the index is rebuilt at startup. Later
  edits and re-publishing a previously published slug are not delayed.
- Unpublish and delete remove the post from the index and delete its file
  at once.
- `rns-blog rebuild` regenerates every file from the database.

### Configuration and commands

Config directory `~/.rns-blog/` by default, overridable with `--config`:
`config.toml`, `identity`, `blog.db`.

```toml
title = "My blog"
authors = ["<identity hash>", "..."]
pages_dir = "~/.nomadnetwork/storage/pages"
blog_dir = "blog"
home_link = ":/page/index.mu"     # empty to omit
cache_seconds = 300
listing_delay = 90
announce = false
```

Commands:

- `rns-blog init` creates the directory, a commented config, the identity and
  the database, and prints the author-screen address.
- `rns-blog run` runs the daemon in the foreground. `--rnsconfig` passes a
  Reticulum config directory through.
- `rns-blog rebuild` regenerates the published files.
- `rns-blog address` prints the author-screen address.

`run` refuses to start with a clear message if the config is missing or
invalid, the author list is empty, or `pages_dir` does not exist or is not
writable.

### Install and README

The README must let a stranger go from nothing to a published post:

1. `pip install`, `rns-blog init`, edit the config, add their identity hash.
2. Set `page_refresh_interval = 1` in the page server's config and restart it
   once, with the reason.
3. Run it, with a procd init script for OpenWrt and a systemd unit as
   examples.
4. Turn on "identify on connect" for the blog's address in NomadNet.
5. Add a "read my blog" link (`` `[Read my blog`:/page/blog/index.mu] ``) to
   the node's own index page.

### Leaving the door open for the API

No API code is written. The door is kept open by three rules: the core is the
only holder of rules and takes an identity hash rather than a request; author
pages contain no logic the API would need to repeat; and the daemon's
destination is where API request handlers will be registered later (under a
path prefix such as `/api/`), authenticated by the same link identity.

## Testing

Follows the user's testing philosophy document
(`/Users/ell/development/ios/pods/ReTiCA/docs/testing-philosophy.md`) and
three-step test verification (pass, mutate so all fail, revert and pass).

- Scenario tests run the real core, store, publisher and author-page handlers
  together. Only the edges are faked: the RNS link (handlers are called
  directly with a `data` dict and an identity), the clock, and a temporary
  pages folder. Assertions are on what a person sees: the files in the pages
  folder and the micron returned.
- The scenario matrix is written before the tests. It must cover at least:
  each operation as author, as unknown identity and with no identity; draft
  versus published on each side of publish and unpublish; the listing delay
  on both sides of the threshold and across a restart; stale revision on
  every changing operation; pre-fillable and non-pre-fillable lines, one per
  forbidden character; a foreign file at a slug's path; first and last line
  for edit, insert and delete; an empty body.
- A guard scenario asserts that a draft's title and body never appear in any
  file under the pages folder.
- One manual check against a real NomadNet node and client before release,
  since the harness does not model NomadNet's rescan, the client cache or
  the client's field parser.

## First task for the builder

Before building on them, confirm the *unconfirmed* constraints against a real
NomadNet install and RNS: the `page_refresh_interval` key and section; the
`#!c=` header; identify-on-connect and where the user enables it; that Enter
in a multi-row field inserts a line break and the value arrives with `\n`;
the exact characters that break a pre-filled field; that Python's `sqlite3`
module is present on the router or installable with
`opkg install python3-sqlite3` (on OpenWrt it is a separate package, and the
README must say so); that a body of several
kilobytes arrives intact in a request; and whether a non-announcing
destination is reachable. If any is false, stop and report rather than work
around it.

## Amendments after confirming the constraints (2026-12-13)

Task 1 checked the constraints against NomadNet 1.5.2 and RNS 1.6.2; the
evidence is in `docs/verified-constraints.md`. Where this section and the
text above disagree, this section wins. *(Assistant's rulings.)*

- **Pre-fill rule.** A pre-filled field value breaks only on `>` and a line
  break. Backticks and `|` are safe. So a line, or a title, is pre-filled
  unless it contains `>`; otherwise it is shown as text above an empty field
  and retyped. Most formatted micron lines can now be pre-filled.
- **Titles.** A stored title has line breaks turned into spaces, backticks
  removed, and `[` and `]` replaced by `(` and `)`, because a link label
  ends at the first `]` or backtick. `>` is kept.
- **Announcing.** A destination that has never announced is not reachable
  on first contact from another instance. The daemon therefore always
  announces at startup and every 6 hours, with the blog title as the
  announce name. The `announce` config key is removed. The author address
  will appear in NomadNet clients' announce lists as a node; it still shows
  nothing to anyone who is not an author.
- **Address preparation.** RNS 1.6 requires a one-time proof-of-work stamp
  per destination before it answers path requests or announces: about 16
  seconds on a desktop, expected to be minutes on a router. The daemon
  prepares it at startup when the installed RNS needs one, says so, and says
  when the address becomes reachable. It must also run on older RNS that has
  no stamps.
- **Deleted pages.** NomadNet gives no "not found" for a deleted post's
  address until its next rescan; the request times out. Accepted.

## Left to the builder

Module layout, page names and link-variable names, the micron styling of
every page, the slug algorithm and collision suffix, the date format, the
SQLite schema details, logging, and the wording of messages.

## Calls made by the assistant, not the user

- Edits to a published post go live on save.
- Every allowed author can change every post.
- Titles are stripped of backticks.
- Listing delay of 90 seconds, cache time of 300 seconds.
- The author destination does not announce by default.
- TOML config, `~/.rns-blog/`, the four commands, Python 3.11 or later.
- No pagination in the first version.
- Name `rns-blog`.
