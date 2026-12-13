# Verified constraints

Checked on 2026-12-13 against **NomadNet 1.5.2** and **RNS 1.6.2** (installed
from PyPI into `.venv`, Python 3.14 on macOS). This is the reference for later
tasks. Paths are relative to `.venv/lib/python3.14/site-packages/`.

Three kinds of evidence are used:

- **source**: read in the installed package (file and line given);
- **probe**: the real NomadNet parser and browser code run with only the app
  singleton stubbed (a one-off probe script, not kept; its output is quoted
  below);
- **test**: `tests/test_rns_assumptions.py`, real `rnsd` and real clients.

## Summary

| # | Constraint (from the spec) | Result |
|---|---|---|
| 1 | `page_refresh_interval`, `[node]` section, minutes, default 0 | TRUE |
| 2 | First line `#!c=<seconds>` sets cache time, `0` disables | TRUE (must be the very first bytes) |
| 3 | Browser identifies only with "identify on connect", set per node | TRUE |
| 4 | A field with rows above 1 takes Enter as a line break, value has `\n` | TRUE, and so does a 1-row field |
| 5 | Pre-filled value breaks on backtick, `>`, `\|`, line break | **FALSE in detail**: only `>` and line break break it |
| 6 | Link syntax `` `[label`:/page/x.mu`*\|k=v\|k2=v2] `` | TRUE |
| 7 | Literal block and formatting reset syntax | TRUE (below) |
| 8 | Several kilobytes of field data arrive intact | TRUE (20 000 bytes, test) |
| 9 | A non-announcing destination on a shared instance is reachable | TRUE on the same instance; **FALSE on first contact from another instance** |
| 10 | `RNS.Destination.hash(identity, "nomadnetwork", "node")` works with no Reticulum running | TRUE (test) |
| 11 | `import sqlite3` on OpenWrt without `python3-sqlite3` | FALSE per package list; **check on device** |
| 12 | (new) RNS 1.6 needs a destination stamp before it answers a path request or announces | New constraint |

Items 5 and 9 change the design; see "Decisions made" at the end.

---

## 1. `page_refresh_interval` — TRUE

- `nomadnet/NomadNetworkApp.py:143` default `self.page_refresh_interval  = 0`.
- `nomadnet/NomadNetworkApp.py:1212-1218`, inside `if "node" in self.config:` (line 1142):
  `value = self.config["node"].as_int("page_refresh_interval")`, negative values clamp to 0.
- `nomadnet/NomadNetworkApp.py:1653-1658` default config text: "interval in minutes for rescanning the hosted pages path".
- `nomadnet/Node.py:360-363`: `if self.page_refresh_interval > 0: if now > self.last_page_refresh + self.page_refresh_interval*60: self.register_pages()`.
  The job loop sleeps `JOB_INTERVAL = 5` s (`Node.py:15`, `:376`), so with `page_refresh_interval = 1` a new file is served 60-65 s after it is written.

Also confirmed in `Node.py`:

- `Node.py:103`: files and folders whose names start with `.` are skipped (`file[:1] != "."`), and `Node.py:107` skips `*.allowed`.
- `Node.py:156-158`: a non-executable page is read from disk on every request.
- `Node.py:139-154`: **a page file with the executable bit is run as a program** and its stdout served. The publisher must write files without the x bit.
- `Node.py:65-67` "TODO: Deregister previously registered pages that no longer exist": a deleted page's handler stays registered until NomadNet restarts. A request for it then fails in `open()` and `serve_page` returns `None` (`Node.py:163-166`), so the visitor gets no response (a timeout), not a "not found" page.

**For builders:** README step "set `page_refresh_interval = 1` under `[node]`" is right. Keep `listing_delay = 90` (covers 65 s). Write published files with mode 0644. Expect a deleted post's URL to time out rather than 404.

## 2. Cache header `#!c=` — TRUE, with a strict position rule

- `nomadnet/ui/textui/Browser.py:249` `DEFAULT_CACHE_TIME = 12*60*60`.
- `Browser.py:2102-2109`:
  ```python
  cache_time = Browser.DEFAULT_CACHE_TIME
  if self.markup[:4] == "#!c=":
      endpos = self.markup.find("\n") ...
      cache_time = int(self.markup[4:endpos])
  ```
- `Browser.py:2120-2124`: `if cache_time == 0:` "not caching due to header", else `self.cache_page(cache_time)`.
- `Browser.py:1814-1815`: the cache is read only when the request has no data: `if self.request_data == None: cached = self.get_cached(...) else: cached = None`. Any link with a link variable or field sets `request_data` to a dict (`Browser.py:398-400`, `:1466`), so it is never served from cache.
- The header line itself is not shown: lines starting with `#` are comments (`MicronParser.py:508-513`; probe: `'#!c=300' -> (nothing rendered)`).

**For builders:** the response must start with exactly `#!c=` as its first four bytes (no BOM, no blank line, no leading space), then the integer, then `\n`. Author pages: `#!c=0\n`. Published pages: `#!c=300\n`.

## 3. Identify on connect — TRUE

- `nomadnet/ui/textui/Browser.py:2028-2033`:
  ```python
  def link_established(self, link):
      self.status = Browser.LINK_ESTABLISHED
      if self.app.directory.should_identify_on_connect(self.destination_hash):
          self.link.identify(self.app.identity)
  ```
- `nomadnet/Directory.py:377-382`: `should_identify_on_connect` returns `entry.identify` for a saved node and `False` for any hash not in the directory.
- Where the user sets it: `nomadnet/ui/textui/Network.py:766` checkbox `"Identify when connecting"` in the node info view of the **Saved Nodes** list; saved by `Network.py:792` (`identify_on_connect=connect_identify_checkbox.get_state()`). `nomadnet/ui/textui/Guide.py:528` tells users the same.
- A node must be saved first. A non-announcing destination can be saved from the browser while connected with **Ctrl+S** (or Ctrl+B): `Browser.py:44-47` and `save_node_dialog` `Browser.py:1761-1775`. With no announce its name is `None` and the list shows the hash (`Directory.py:280-300`).
- The identity sent is `self.app.identity`, the user's NomadNet identity. The server sees `remote_identity.hash`, the 16-byte **identity hash**, which is not the LXMF address NomadNet shows the user. Authors cannot read their identity hash from NomadNet's own UI, which is why the "not recognised" page must show the hash presented.
- Ordering: the browser sets `LINK_ESTABLISHED` before calling `identify` (`Browser.py:2029-2033`) and its loader thread polls status every 0.1 s before sending the request (`Browser.py:1989-1990`), so the identify packet is sent first on the same link. The handler saw the identity in every test run (`test_identity_is_seen_by_handler`).

**For builders:** README instructions: open the blog address (Ctrl+U), press Ctrl+S to save it, then Network > Saved Nodes > select it > Info > tick "Identify when connecting" > Save, then reconnect.

## 4. Enter in a multi-row field — TRUE (and in single-row fields)

- `nomadnet/ui/textui/MicronParser.py:642`: every text field is built as
  `MicronField(caption="", edit_text=fd, align=state["align"], multiline=True, mask=fmask, min_rows=frows)`.
  `multiline=True` is unconditional; rows only set the minimum height (`MicronParser.py:387-401`).
- No browser key binding takes Enter first (`Browser.py:28-82`, `ReadlineEdit.py:54-71`).
- `Browser.py:427-428`: the submitted value is `w.edit_text`, unchanged.
- Probe: `` `<40x4|body`first> `` after Enter and typing → `'first\nsecond'`; `` `<40|title`first> `` → `'first\nsecond'`.

**For builders:** the body field arrives with `\n` line breaks. A **title** field accepts Enter too, so the core must reject or collapse line breaks in titles.

## 5. Characters that break a pre-filled field — FALSE in detail

The spec says a pre-filled value cannot contain a line break, backtick, `>` or `|`. In NomadNet 1.5.2 only `>` and a line break do.

- `MicronParser.py:953`: `backtick_pos = line.find('`', field_start)`: the **first** backtick after `<` ends the field *header* (flags and name). The value starts after it.
- `MicronParser.py:968-971`: `|` is split only inside the header (`field_content = line[field_start:backtick_pos]`), never in the value.
- `MicronParser.py:1016-1020`: `field_end = line.find('>', backtick_pos)`; `field_data = line[backtick_pos+1:field_end]`: the **first `>`** ends the value. No escape is applied.
- `MicronParser.py:129`: the page is split into lines first, so a line break ends the line.
- Probe output:
  ```
  'back`tick' -> [('body', 'back`tick')] intact
  'pi|pe' -> [('body', 'pi|pe')] intact
  'gt>here' -> [('body', 'gt')] BROKEN
  'a`!bold`!b' -> [('body', 'a`!bold`!b')] intact
  '[x]' -> [('body', '[x]')] intact
  'back\\slash' -> intact, 'tab\there' -> intact
  ```
- Characters changed rather than broken: the whole page passes through `strip_modifiers` (`nomadnet/util.py:92-126`, called at `Browser.py:2091`), which drops combining marks (Unicode category M), format characters (category Cf, such as the soft hyphen and the zero-width joiner), variation selectors, emoji skin-tone modifiers, and control characters except tab and newline, and strips leading and trailing whitespace from the page. A pre-filled value with a decomposed accent loses the accent. (rns-blog now stores text in NFC, so an accent with a composed form survives; see `known-gaps.md` 2.1.)

This matches the spec's note on ReTiCaBrowser (breaks only on `>` and line break), so both target clients have the same rule.

**For builders:** a value can be pre-filled if it contains no `>` and no line break. Micron formatting with backticks can be pre-filled. Titles: stripping backticks does **not** make a title pre-fillable; `>` does. See "Decisions made".

## 6. Link variables and fields — TRUE

Exact syntax: `` `[Label`:/page/path.mu`field1|field2|key=value|key2=value2] ``

- `MicronParser.py:1049-1055`: the link runs from `` `[ `` to the **first `]`** on the line.
- `MicronParser.py:1057-1073`: split on backtick into label, URL, fields (1 part: URL only; 2: label, URL; 3: label, URL, fields; more: link dropped).
- `MicronParser.py:1101-1104`: the fields part is split on `|`.
- `Browser.py:401`: `*` submits every field on the page.
- `Browser.py:403-409`: an entry with `=` is a link variable, sent as `var_<key>`, kept only if it splits into exactly two parts (`len(c) == 2`); an entry without `=` names a field.
- `Browser.py:425-428`: fields go in as `field_<name>` with the field's text.
- `Browser.py:1483-1504`: `:/page/x.mu` (empty hash before `:`) means the current node.
- Probe:
  ```
  :/page/x.mu ['*', 'k=v', 'k2=v2'] -> {'var_k': 'v', 'var_k2': 'v2', 'field_body': 'hello'}
  :/page/y.mu ['id=3', 'rev=7'] -> {'var_id': '3', 'var_rev': '7'}
  :/page/z.mu ['body', 'id=3'] -> {'var_id': '3', 'field_body': 'hello'}
  :/page/w.mu ['a=b=c', 'ok=1'] -> {'var_ok': '1'}          (a=b=c silently dropped)
  ```
- Link variable values are always strings.

Limits for builders:

- A link **label** cannot contain `]` or a backtick. Probe: `` `[Title [draft]`:/page/p.mu`id=1] `` renders as `Title [draft/page/p.mud=1]`, a broken link. Titles shown as link labels (dashboard, public index) need `]` removed or replaced.
- A link variable value cannot contain `=`, `|`, `]` or a backtick. Use ids and integers only.
- A link with no fields part and no variables sends `data = None` and the page can be served from cache for 12 hours (item 2). Every author link carries at least one variable, as the spec says.

## 7. Micron syntax reference — TRUE

All from `MicronParser.py`, confirmed by probe.

| What | Syntax | Source |
|---|---|---|
| Cache header | first line `#!c=0` | `Browser.py:2103` |
| Comment (not shown) | line starting `#` | `MicronParser.py:508-513` |
| Heading level 1/2/3 | `>Title`, `>>Sub`, `>>>Subsub` | `MicronParser.py:559-599` |
| End section indent | line starting `<` | `MicronParser.py:554-556` |
| Divider | `-` alone, or `-` and one character, e.g. `-=` | `MicronParser.py:602-613` |
| Bold, italic, underline toggles | `` `! `` `` `* `` `` `_ `` | `MicronParser.py:889-894` |
| Reset all formatting, colours and alignment | ` `` ` (two backticks) | `MicronParser.py:919-925` |
| Literal block | a line that is exactly `` `= `` opens it, the next such line closes it | `MicronParser.py:482-484` |
| `` `= `` shown inside a literal block | `` \`= `` | `MicronParser.py:874-875` |
| Escape a line start (`#`, `>`, `-`, `<`) | prefix the line with `\` | `MicronParser.py:503-505` |
| Literal backtick in text | `` \` `` | `MicronParser.py:1115-1124` |
| Text field | `` `<name`value> ``, `` `<W\|name`value> ``, `` `<WxR\|name`value> `` (W ≤ 256, R ≤ 256) | `MicronParser.py:947-1044`, `x` split at `:986` |
| Link | `` `[Label`:/page/x.mu`fields\|k=v] `` | item 6 |

Probe output for line starts:

```
'>Heading' -> ['Heading']          '>>Sub' -> ['  Sub'] (indented)
'-' / '-=' / '- item' -> Divider   (any line starting with '-' is a divider)
'<back to top' -> ['back to top']
'\\# not a comment' -> ['# not a comment']
'\\>not heading' -> ['>not heading']
'\\- not divider' -> ['- not divider']
'plain `!bold`! and `*italic`* reset``after' -> ['plain bold and italic resetafter']
literal: '`=\n`!not bold`! [not a link]\n#not comment\n>not heading\n\\`=\n`=\n`!bold again`!'
      -> ['`!not bold`! [not a link]', '#not comment', '>not heading', '`=', 'bold again']
```

Things a builder will trip on:

- A body line starting with `-` becomes a divider and its text is lost; one starting with `#` disappears; one starting with `>` becomes a heading. That is micron, and authors are trusted, but the **edit screen** must show body lines inside a literal block, and must write a line that is exactly `` `= `` as `` \`= `` there.
- A line starting with `>` that contains `` `< `` loses its heading (`MicronParser.py:497-500`), so do not put a field on a heading line.
- Formatting state carries over to following lines until reset (state is per page, `MicronParser.py:121`). End generated blocks with ` `` `.
- A lone `\` in text is consumed as an escape (`MicronParser.py:1115-1120`): `a\b` renders `ab`. Titles placed in text lose backslashes unless written as `\\`.

## 8. Large field data — TRUE

- `RNS/Link.py:605-622`: a packed request larger than the link MDU is sent as a Resource automatically.
- Test `test_large_field_arrives_intact`: `{"field_body": "x" * 20000}` → handler saw length `20000`.

**For builders:** no special handling for long bodies.

## 9. Non-announcing destination reachable — TRUE on one instance, FALSE on first contact from another

Tests (real `rnsd` processes, echo node attached as a client, not announcing):

| Test | Topology | Result |
|---|---|---|
| `test_non_announcing_destination_is_reachable` | requester and server are both clients of one `rnsd` | passes |
| `test_non_announcing_destination_answers_first_path_request_from_another_instance` | requester on a second `rnsd` joined by TCP (the real case: author's machine → router) | **fails**, recorded `xfail(strict=True)` |
| `test_non_announcing_destination_answers_retried_path_request_from_another_instance` | same, path request repeated after 50 s | passes |
| `test_announced_destination_answers_first_request_from_another_instance` | same, server announces once at start | passes |

Why the first request from another instance fails, `RNS/Transport.py` 1.6.2:

- `:4005-4014`: the router records a pending request for its local client only `if destination_hash in Transport.path_table`. A destination that never announced is not in the table, so nothing is recorded.
- `:4165-4177`: the router forwards the path request to its local clients; the blog answers with a path response.
- `:2722`: path responses are not rebroadcast (`packet.context != RNS.Packet.PATH_RESPONSE`).
- `:2748-2755`: a path response from a local client is sent out only to an interface in `pending_local_path_requests`, which is empty. The answer reaches the router (its log shows "now 0 hops away") and goes no further.
- A retry succeeds because the router now has the path. But the author's own `rnsd` batches a repeat request for the same destination into the first for `PATH_REQUEST_GATE_TIMEOUT = 45` s (`:178`, `:2237-2246`, log "already in-flight, batching to existing"); a retry 5 s later failed in testing, one at 50 s succeeded.
- NomadNet's browser sends one path request and gives up after `max(10 s + first hop timeout, medium path timeout)` (`Browser.py:1539-1540`, `:1963-1971`). So the author sees "path request timed out" on first contact after every daemon restart, and a manual retry works only after 45 s.

This is the spec's stated fallback (brief, Step 6): **Task 8 announces at startup and every 6 hours regardless of the `announce` setting.** The announce test above shows one announce makes the first request from another instance succeed. Side effect: NomadNet clients that hear the announce list the author address as a node in their announce stream (`Directory.py:42`, aspect filter `nomadnetwork.node`). Announcing with the blog title as app data gives it a readable name there.

What the harness does not model: real radio and multi-hop transport nodes, a router with `enable_transport = Yes`, interface modes other than full, and older RNS versions on the router.

## 10. Destination hash without a running Reticulum — TRUE

- `RNS/Destination.py:117-132`: `Destination.hash` is a `@staticmethod` that hashes the name and `identity.hash`; it touches no Transport or Reticulum state.
- Test `test_destination_hash_is_computable_without_reticulum`: in the test process (`RNS.Reticulum.get_instance() is None` before and after), `RNS.Destination.hash(identity, "nomadnetwork", "node")` equals the hash the echo node prints after attaching with that identity.

**For builders (Task 7):** `rns-blog init` and `rns-blog address` compute the address with `RNS.Destination.hash(RNS.Identity.from_file(path), "nomadnetwork", "node").hex()`, without starting Reticulum. `RNS.Identity()`, `.to_file()` and `.from_file()` also need no running instance.

## 11. `sqlite3` on OpenWrt — FALSE without `python3-sqlite3`; check on device

From OpenWrt's package definitions (github.com/openwrt/packages, `lang/python/python3`):

- `files/python3-package-sqlite3.mk`: package `python3-sqlite3`, `DEPENDS:=+python3-light +libsqlite3`, ships `lib-dynload/_sqlite3.*` and the `sqlite3` package directory.
- `Makefile`: `python3-light` depends only on `python3-base +libbz2 +zlib +libzstd`; the `python3` meta-package depends on `python3-light` plus every base subpackage (`PYTHON3_PACKAGES_DEPENDS`), which includes `python3-sqlite3`.

So `import sqlite3` works after `opkg install python3` and fails after `opkg install python3-light` alone until `opkg install python3-sqlite3`. ImmortalWrt uses the same package feed. **Check on device:** `python3 -c "import sqlite3"` on the router. The README should name `python3-sqlite3`.

## 12. New: RNS 1.6 destination stamps

Not in the spec. Found because the first test runs timed out.

- `RNS/Transport.py:194` `STAMP_DESTINATIONS = True`, `:201` `DESTINATION_VALUE = 25.0`.
- `RNS/Destination.py:313-317`: `announce()` with no stamp queues the announce until a stamp is generated; `:366-369` `_announce` calls `_await_stamp()`, which generates a proof-of-work stamp worth 25 (`:268-286`). Path responses (`Transport.py:4022`) go through the same code.
- The stamp is stored in `<rns config dir>/storage/stamps/<destination hash>.dstamp` (`RNS/Stamps.py:961-997`) and reloaded next start (`Destination.py:211-215`), so the cost is paid once per identity per RNS config directory.
- Measured here: 16 s and over 15 s on a desktop CPU (single core on macOS, `Stamps.py:344-347`; about 690 000 rounds/s, expected ~33 million rounds). On Linux it uses several cores. On an aarch64 router expect minutes. Until it finishes, the destination answers no path request, so the author's first connection times out.
- `destination.announce(send=False)` generates and persists the stamp without sending anything (`Destination.py:299`, `:318-321`, `:396-397`), verified with a one-off probe script, not kept ("announce(send=False) returned Packet after 16.3 s", stamp file written).

**For builders:** Task 8: generate the stamp in a background thread at startup (`announce(send=False)`) before the first announce, and log that the address becomes reachable when it finishes. Consider doing it in `rns-blog init` so the wait happens once at setup. Tests reuse `tests/fixtures/stamped-node/` (identity plus its `.dstamp`, destination `4ab48ab123cc7fc2c1eeccd804cd5bd7`) through `rns_harness.install_stamped_node(env)`; Task 8 can copy that identity in as the daemon identity to skip the wait.

---

## Request handler contract (confirmed)

- `RNS/Link.py:941-946`: a handler with 6 parameters is called `(path, data, request_id, link_id, remote_identity, requested_at)`; 5 parameters drops `link_id`.
- `RNS/Link.py:957-965`: a `None` return sends nothing (the client times out); bytes are packed and sent, as a Resource if large.
- `Link.py:917-946`: handlers run synchronously on the RNS receive path; keep them short.
- `data` is whatever the client sent: `None`, or a dict of `var_*` and `field_*` string values.

## Decisions made

The controller ruled on these on 2026-12-13. They are settled; see also "Amendments after confirming the constraints" in the spec.

1. **Pre-fill rule (item 5).** A value is pre-fillable unless it contains `>` or a line break. Backtick and `|` are allowed.
2. **Titles (items 5 and 6).** Stored titles have line breaks turned into spaces, backticks removed, and `[` and `]` replaced by `(` and `)`. `>` is kept; a title containing `>` is simply not pre-filled.
3. **Announcing (items 9 and 12).** The daemon always announces at startup and every 6 hours, with the blog title as app data. The `announce` config key is removed. Task 8 prepares the RNS 1.6 stamp at startup, feature-detected so that older RNS still works.
