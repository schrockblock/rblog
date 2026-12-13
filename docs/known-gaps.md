# Known gaps

What the tests do not cover, what is known to be wrong, and what the review
left open. Nothing here has been softened. Read it with `scenario-matrix.md`
(which lists every scenario) and `verified-constraints.md` (the evidence for
NomadNet and RNS behaviour, taken from NomadNet 1.5.2 and RNS 1.6.2 on a
desktop).

## 1. What the tests do not model

The tests run the real core, store, publisher, author screens and daemon
together, with real `rnsd` processes for the link tests. They fake the clock,
the pages folder (a temporary folder) and, for the screen tests, the RNS link.
They do not model:

- **NomadNet's page rescan.** Whether a new file is being served yet depends on
  NomadNet's `page_refresh_interval` and its 5-second job loop. The listing
  delay exists because of this, and is only reasoned from the NomadNet source,
  not measured against a running node. Checked by `release-check.md` 3.2 and
  3.4.
- **The client's cache.** Tests assert that author pages start `#!c=0` and that
  every author link carries a variable. They do not show that a real client
  then refetches. Checked by `release-check.md` 4.
- **The client's field parser and `strip_modifiers`.** The screen tests
  compare their own parser against NomadNet 1.5.2's parser, but only for the
  micron the screens produce. Other NomadNet versions are untested. NomadNet's
  `strip_modifiers`, which drops combining marks and control characters from
  the whole page, is not applied to pages in the screen tests (see 2.1).
- **Micron tables, partials, images, checkboxes and radio buttons** in the
  test client. No author screen uses them. A post body that uses them is
  emitted as written and not checked.
- **The RNS link.** Screen tests call the handlers directly with a dict and an
  identity hash string. The daemon tests use real links, but only between
  instances on one machine.
- **Real networks.** No radio, no multi-hop transport node, no router with
  `enable_transport = Yes`, no interface mode other than full, no packet loss
  or slow link. A 10 KB post over a slow interface is a manual step
  (`release-check.md` 7). A 20 000 byte field was tested over a local link only.
- **RNS versions.** Tested on RNS 1.6.2. The daemon detects stamp support by
  feature and was checked by reading RNS 1.4.1 and 1.6.2; it was not run on
  1.4.1 or any other version.
- **The router.** Nothing has run on an ImmortalWrt router. Not tested there:
  the aarch64 machine, Python 3.13, busybox, the procd script, the time the
  address preparation takes, and whether `sqlite3` is installed. The OpenWrt
  package list says `python3-light` lacks `sqlite3`; this was read from
  package definitions, not tried on a device (`release-check.md` 0.1).
- **The service files** `contrib/rns-blog.init` and `contrib/rns-blog.service`
  are examples. Neither was run.
- **rns-page-node.** Never tried. The README says "should work, untested".
- **ReTiCaBrowser.** Not run. It cannot identify itself, so it cannot log in
  to the author screens, and it ignores the `#!c=` cache header. Work for the
  app, listed in `retica-browser-requirements.md`. Whether Return inserts a
  line break in its multi-row field, and whether a long value scrolls or is
  clipped, were not determined.
- **Other NomadNet versions and other clients** (MeshChat, Sideband's page
  viewer, and so on) are untested.
- **Large numbers of posts.** There is no pagination and no test of a long
  list.
- **Concurrency under load.** A single lock serialises requests and the index
  timer. There is no test with many simultaneous authors.
- **Disk full, power loss mid-write, and a pages folder on a different
  filesystem from its temporary file.** Files are written by temporary name
  and rename; failure paths for an unwritable folder are tested, but not a
  full disk or a crash between steps.

## 2. Known issues recorded as expected failures

Each of these has a test marked `xfail(strict=True)` in the suite, so the
suite reports it and fails if the behaviour ever changes.

### 2.1 A combining mark in a pre-filled line is lost

`tests/test_author_screens.py::test_prefilled_line_with_combining_mark_loses_it_known_issue`

NomadNet's browser removes combining marks (Unicode category M) and control
characters from the whole page before it parses it. A line like `café` written
with a base `e` and a combining accent, shown in a pre-filled field, arrives
in the field without the accent. If the author saves the line without noticing,
the accent is gone from the stored line. Some emoji (those made of several
code points, with variation selectors, skin-tone modifiers or joiners) and
scripts that need combining marks are affected the same way. rns-blog cannot
see it happen: the loss is in the client.

What the test covers is the body line. Not covered by any test: the same loss
in a pre-filled title; invisible format characters (category Cf); variation
selectors; emoji modifiers.

Mitigation: precomposed letters (for example U+00E9) survive. The controller
ruled that the core would normalise incoming text to Unicode NFC so that most
accented text is safe, but the code does not do this yet; no source file
normalises text. Until it does, text typed with decomposed accents is at risk,
and the README lists this as a known limit. Adding a line through "Append",
"Replace whole body" or "Insert" is not affected (those fields are empty);
only editing in place a line that contains such characters is.

### 2.2 First contact from another Reticulum instance (documented fix, not a failure)

`tests/test_rns_assumptions.py::test_non_announcing_destination_answers_first_path_request_from_another_instance`

On RNS 1.6.2, a destination that has never announced cannot be reached on the
first path request from another instance (the author's machine reaching the
router). The router forwards the request to its local client, the client
answers, and the router drops the answer because it had no path entry for the
destination when the request arrived. A retry works, but only after 45
seconds, because the author's own `rnsd` batches repeats for that long.

rns-blog avoids this by always announcing at startup and every 6 hours
(`daemon.py`), and one announce makes the first request succeed (tested).
Three consequences remain:

- The author address appears in NomadNet clients' announce lists under the
  blog title. It shows nothing to anyone who is not an author. There is no way
  to switch announcing off.
- The test that proves the problem stays marked as expected to fail, because
  rns-blog does not fix it, it only avoids it.
- After a daemon restart, a client that tried before the announce arrived may
  need to wait up to about a minute.

## 3. Scenario matrix cells still `none`

From `scenario-matrix.md`:

- **Republishing a published post through a screen.** No screen offers
  Publish on a published post. A hand-made link would republish in place; the
  core tests cover that (`C::test_republish_keeps_slug_and_first_published`,
  `P::test_republish_is_listed_without_delay`), the screens do not.
- **Editing the only line of a body, in the core** (`Blog.edit_line` on a
  one-line body). The screen scenario `S::test_edit_only_line` covers it
  through the real core, so the path runs, but no core test names it.
- **Deleting the only line of a body, in the core.** Same:
  `S::test_delete_only_line` covers it, no core test does.

The matrix has no other `none` cell. Cells marked `n/a` carry their reason in
the matrix.

## 4. Deferred review findings

Found in review, judged not worth blocking the work, and not fixed. Grouped,
in plain words.

### Data and files

- **Files are recorded by name only.** The publisher records the file names it
  wrote, not the folder. If you change `pages_dir` or `blog_dir` after posts
  exist, `rns-blog rebuild` or a publish could overwrite a file of the same
  name in the new folder that rns-blog did not write. Do not change either
  after publishing; if you must, move the files and the database together.
- **Temporary files are opened without `O_NOFOLLOW` or `O_EXCL`.** Someone who
  can already write to the pages folder could plant a link at a temporary file
  name. It needs write access to that folder, which they would already have.
- **The read-only-folder test fails when run as root**, because root can write
  anywhere. Run the suite as a normal user.
- **A blog title containing a backtick followed by `<` loses its heading
  form** on the public index.
- **`delete` and `restore_post` are not revision-checked in SQL.** The core
  checks the revision first, so only a very narrow race between two writers
  could hit it. The daemon has one writer, serialised by a lock.
- **Only `\r\n` and `\r` count as line breaks.** Vertical tab, form feed,
  `U+0085` and `U+2028` pass through into text unchanged.
- **A suffixed slug can be longer than 60 characters.**
- **Duplicate entries in `authors` are not removed.** Harmless.
- **`check_runnable` creates `blog.db` as a side effect** if it is missing.
- **A body line that is exactly a backtick followed by `=`** is shown one
  character short in the edit screen's literal block.

### Daemon and shutdown

- **A signal can race the shutdown.** Setting the stop event inside the signal
  handler can in theory deadlock shutdown in a very small window.
- **Teardown failures are swallowed.** If detaching from Reticulum fails on
  exit, nothing is logged.
- **The store closes after Reticulum is taken down**, not before. Every write
  is committed at once, so no data is at risk.
- **`RNS.exit_called` is a private RNS name.** If a future RNS drops it, exit
  may behave differently, and the daemon does not warn.
- **A failed address preparation never prints "Address reachable".** It prints
  a line that it will try again at the next announce, up to 6 hours later.
- **Errors other than the expected ones** reaching the command line from the
  daemon are not all turned into one tidy line.
- **A daemon whose `rebuild` hits a file it did not write** at startup exits
  with an error; it does not try to continue with the other files.
- **No title-less announce test.** Whether a blog with an empty `title`
  announces correctly is not tested.

### Tests

- **A 2-second timing bound in a daemon test may flake** on a loaded machine.
- **A 52-second path-request gate test** is slow and wants a `slow` marker.
- **Two tests only fail under a broad mutation**, not a narrow one.
- **The link round-trip test bypasses `world.follow`**, and the micron parser
  used by the screen tests lives in `tests/conftest.py`. Some render tests live
  in `test_author_screens.py`. A few of the larger files (`pages.py`, 412
  lines; `test_author_screens.py`, about 1400 lines) want splitting.
- **A missing `r` on a delete link** is reported as a change and the message
  text is duplicated.
- **An unknown path requested by an author** is not tested.
- **The multi-line body test** asserts the store, not what is rendered.
- **The `xfail` markers** do not name the exception they expect
  (`raises=...`), so an unrelated failure in those tests would also count as
  expected.
- **A free-port race in the test harness.** A port found free can be taken
  before it is used.
- **The fixture identity under `tests/fixtures/stamped-node/`** has no README
  note saying it is a test key and not a secret.
- **The probe scripts** that produced `verified-constraints.md` were not
  committed.
- **`schema_version` in the database is written but never compared.** There is
  no migration path yet. An invalid status passed to the store returns an
  empty list.
- **`pytest.raises(Exception)` is too broad** in one store test.
- **`verified-constraints.md` has an out-of-date cross-reference** to a
  "Decisions needed" section at its end, which was renamed "Decisions made".

## 5. Other limits, by design

- Edits to a published post go live on save; there is no pending copy.
- Every author can change every post.
- No comments, tags, search, feeds, images, attachments or pagination.
- Titles are changed when saved: line breaks become spaces, backticks are
  removed and `[` `]` become `(` `)`.
- A post body is the author's micron, emitted as written. Authors are trusted.
- A deleted or unpublished post's address times out rather than showing "not
  found" until NomadNet restarts (NomadNet never deregisters a page).
- The author address is announced. Anyone can reach it, and sees only the
  "not recognised" page.
