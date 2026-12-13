# What rns-blog needs from ReTiCaBrowser

Date: 2026-12-13
For: the session working on `/Users/ell/development/ios/apps/ReTiCaBrowser`

## Why

`rns-blog` is a Reticulum blog. Its author screens are micron pages served by
a daemon at its own `nomadnetwork.node` destination. Login is by Reticulum
identity only: the daemon reads the `remote_identity` the client presented
with `link.identify()` and checks it against an allow-list in its config. An
unidentified or unknown visitor gets one "not recognised" page and nothing
else. Public posts are static `.mu` files served by NomadNet.

The design is in
`/Users/ell/development/python/rns-blog/docs/superpowers/specs/2026-12-12-rns-blog-design.md`.
The NomadNet text UI is the supported author client. ReTiCaBrowser should
work too, and today it cannot.

## What was found

From a read-only survey of the source on 2026-12-12. The app was not run, so
confirm each point against the code before designing.

Works already:

- Field syntax `` `<WxR|name`value> `` is parsed, including rows, masked,
  checkbox and radio (`ReTiCaBrowserCore/Sources/ReTiCaBrowserCore/Micron.swift`,
  `parseField`, around lines 385-421).
- Rows above 1 render as a vertical-axis `TextField`
  (`ReTiCaBrowser/PageView.swift`, around lines 148-166).
- Request data is built as `field_<name>` and `var_<name>`
  (`FormState.swift`, around lines 42-85) and large bodies go out as a
  Resource via the pod.

Gaps:

1. **The browser never identifies.** Nothing in the app or
   `ReTiCaBrowserCore` creates, stores or presents a user identity. Links are
   opened anonymously with `.openLink(destinationHash:)`
   (`BrowserFeature.swift`, around line 596). The pod at
   `/Users/ell/development/ios/pods/ReTiCA` already supports it:
   `TransportEndpoint.Action.identifyOverLink(linkID:identity:)`
   (`Sources/ReTiCANode/TransportEndpoint.swift`, around line 216) and
   `LinkSession` `case identify(Identity)`.
2. **`#!c=` is ignored.** `Micron.swift` reads only `#!bg=` and `#!fg=`
   (around lines 183-184) and drops other `#` lines as comments (233-234).
   `State.cache` in `BrowserFeature.swift` (around lines 98-99, 559-562, 716)
   is an in-memory dictionary with no expiry, so a page fetched without
   request data is served from cache for the life of the process.

Not determined without running the app:

- Whether Return inserts a line break in the rows-above-1 field, and whether
  the value arrives with `\n`.
- Whether `lineLimit(rows...rows)` scrolls or clips text longer than the row
  count. Blog posts will be longer than the field.

## What is needed

### 1. Identify on link (blocks login)

- A persistent user identity, created on first use and stored securely.
- A per-node "identify on connect" setting, off by default, that the user
  can reach from the browser for the node being viewed.
- When it is on for a destination, identify once the link is established and
  before the first page request is sent. The blog decides what to show from
  the identity present on that first request.
- Never identify to a node where the setting is off.
- Somewhere the user can see and copy their own identity hash. A blog owner
  has to paste it into the blog's `authors` list.

NomadNet's behaviour to match: in `nomadnet/ui/textui/Browser.py`,
`link_established` calls `self.link.identify(self.app.identity)` when
`self.app.directory.should_identify_on_connect(destination_hash)` is true.
That was read from a partial view of the file; check it.

### 2. Honour the cache header

- `#!c=<seconds>` as the very first line of a page sets how long it may be
  served from cache. `#!c=0` means do not cache. With no header NomadNet's
  default is 12 hours (`DEFAULT_CACHE_TIME = 12*60*60`).
- Reload must still always refetch, and requests carrying data must still
  never be cached.

rns-blog sends `#!c=0` on author screens and `#!c=300` by default on public
pages. As a stopgap the blog puts a link variable on every author-screen
link so those requests are never cached by the current app; public pages
stay stale in the app until this is done.

### 3. Worth checking while there

- A pre-filled field value is cut at the first `>` and the remainder spills
  onto the page. NomadNet behaves the same, and rns-blog avoids pre-filling
  such lines, so no change is needed; just don't make it stricter.
- A long multi-line value must be editable and submitted whole (see "not
  determined" above).

## How to check against the blog

Once rns-blog exists, the end-to-end check is: turn on identify for the
blog's author address, open it, and get the dashboard rather than the "not
recognised" page; create a draft with a multi-line body and see the line
breaks preserved on the edit screen; publish, then see the new post on the
public list after its cache time without restarting the app. Until then, any
NomadNet node with a page protected by an `.allowed` file exercises
identify.
