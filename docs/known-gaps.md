# Known gaps

What the tests do not cover, what is known to be wrong, and what the review
left open. Nothing here has been softened. Read it with `scenario-matrix.md`
(which lists every scenario) and `verified-constraints.md` (the evidence for
NomadNet and RNS behaviour, taken from NomadNet 1.5.2 and RNS 1.6.2 on a
desktop). Last updated 2026-12-16, after the first install on a router.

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
  micron the screens produce. Other NomadNet versions are untested. The
  pre-fill tests in 2.1 apply NomadNet's real `strip_modifiers` to the page;
  the other screen tests do not.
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
- **RNS versions.** The test suite runs on RNS 1.6.2, and one router runs
  the daemon on RNS 1.6.0. `pyproject.toml` asks for `rns>=1.4` because the
  daemon was checked against RNS 1.4.1 by reading its source; it was not run
  on 1.4.1 or any other version. Stamp support is detected by feature.
- **The router.** rns-blog 0.1.0 has run on one router since 2026-12-13:
  aarch64, ImmortalWrt 25.12.1, Python 3.13.9, RNS 1.6.0, NomadNet 1.5.0. It
  was installed with `pip3 install --no-deps` from a wheel, with the
  `python3-sqlite3` package present. The daemon starts under procd, prepares
  its address, and stops and starts cleanly. The blog index, a home page
  linking to it and the author address's "not recognised" page were fetched
  there over real RNS links. Not done on a router: the test suite, the full
  `release-check.md`, a reboot, a restart of `rnsd` under a running daemon,
  measuring how long the address preparation takes, and installing straight
  from the GitHub link (tried on a desktop only). No other router or OpenWrt
  release was tried.
- **The service files** `contrib/rns-blog.init` and `contrib/rns-blog.service`
  are examples. The router above runs a script adapted from the first, with
  its own paths, output sent to a log file, and the same `respawn` and
  `term_timeout` settings; the file as shipped was not run. The systemd unit
  was not run at all. That procd's plain `respawn` restarts the daemon
  whatever its exit code, and that a retry limit of 0 means "never give up",
  was read from procd's `service/instance.c` (current master); no crash or
  early exit has been provoked on the router to check it.
- **The device clock.** Post dates, and the listing delay, use the machine's
  clock at the moment of publishing. A router without a real-time clock that
  publishes before it has synced stores and shows that wrong date for good.
  The index no longer empties when the clock is behind (a post is withheld
  only while `0 <= now - first_published_at < listing_delay`, tested on both
  sides of each boundary), but nothing corrects a wrong date.
- **rns-page-node.** Never tried as the page server in place of NomadNet.
- **ReTiCaBrowser.** A version that identifies itself has logged in to the
  author address on the router above, as reported by its user; versions that
  do not identify get the "not recognised" page. `release-check.md` was not
  worked through in it. When its source was read, before it could identify,
  it ignored the `#!c=` cache header; that was not checked again. In a
  simulator, its multi-row line box wraps a pre-filled paragraph, and Return
  adds a line break that saves as a new line of the post. A line too long for
  the box's 12 rows was not tried; its source says the box scrolls.
  `retica-browser-requirements.md` lists what the app needs, as of that
  reading.
- **The Markdown tools.** The converter and the import step have unit tests.
  `tools/push_drafts.py` has none, because it needs a real host: it was run
  twice by hand against the router above, once creating a draft and once
  replacing it.
- **Other NomadNet versions and other clients** (MeshChat, Sideband's page
  viewer, and so on) are untested.
- **Large numbers of posts.** There is no pagination and no test of a long
  list.
- **Concurrency under load.** One lock (`BlogServer.lock`) serialises every
  request and the index timer, and a lock file stops a second `run` or a
  `rebuild` on the same config directory. There is no test with many
  simultaneous authors.
- **Disk full, power loss mid-write, and a pages folder on a different
  filesystem from its temporary file.** Files are written by temporary name
  and rename; failure paths for an unwritable folder are tested, but not a
  full disk or a crash between steps.

## 2. Known issues recorded as expected failures

Each of these has a test marked `xfail(strict=True)` in the suite, so the
suite reports it and fails if the behaviour ever changes.

### 2.1 Characters NomadNet strips are lost from a pre-filled line or title

`tests/test_author_screens.py::test_prefilled_line_loses_characters_nomadnet_strips_known_issue`
and `::test_prefilled_title_loses_characters_nomadnet_strips_known_issue`,
each with five cases, marked `xfail(strict=True, raises=AssertionError)`.

NomadNet's browser runs the whole page through `strip_modifiers`
(`nomadnet/util.py`) before it parses it. That drops combining marks
(category M), format characters (category Cf, such as the soft hyphen U+00AD
and the zero-width joiner U+200D), variation selectors (U+FE00 to U+FE0F)
and emoji skin-tone modifiers (U+1F3FB to U+1F3FF). A line or title shown in
a pre-filled field arrives in the field without them; if the author saves it
unchanged, they are gone from the stored text. rns-blog cannot see it
happen: the loss is in the client.

What rns-blog does about it: the core stores every title, body and line in
Unicode NFC (`core._normalise_text`). An accent typed as a base letter plus
a combining mark is stored as one composed letter where Unicode has one
(`e` + U+0301 becomes U+00E9), and that survives
(`test_prefilled_line_with_decomposed_accent_keeps_it`, and the same for
titles). Still lost, one test case each, for lines and for titles:

- a combining mark with no composed form (`q` + U+0303; also many letters
  in scripts that rely on combining marks);
- the soft hyphen;
- the zero-width joiner (joined emoji fall apart into their parts);
- variation selectors (a red heart emoji becomes the text heart);
- emoji skin-tone modifiers.

Adding text through New post, "Insert", "Append" or "Replace whole body" is
not affected (those fields start empty); only editing in place a line or a
title that holds such characters is.

NFC itself changes a few characters the author may not expect: a handful of
"singleton" code points are replaced by their canonical equivalent, for
example U+2126 OHM SIGN becomes U+03A9 GREEK CAPITAL LETTER OMEGA, U+212B
ANGSTROM SIGN becomes U+00C5, and the CJK compatibility ideographs
(U+F900 onwards) become the unified ideographs. They look the same.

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
  rns-blog does not fix it, it only avoids it. On a heavily overloaded
  machine the first request can succeed, and the suite then reports the test
  as failed (`XPASS(strict)`): seen in three runs at a load average of about
  650, and not on the same machine at a load of 4. Why the load changes the
  outcome was not traced.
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
- **A signal racing the stop.** The signal handler now only sets a plain
  attribute the loop checks every second, which cannot deadlock the way
  `threading.Event.set` could; no test reproduces the old timing window.

The matrix has no other `none` cell. Cells marked `n/a` carry their reason in
the matrix.

## 4. Deferred review findings

Found in review, judged not worth blocking the work, and not fixed. Grouped,
in plain words.

### Data and files

- **Temporary files are opened without `O_NOFOLLOW` or `O_EXCL`.** Someone who
  can already write to the pages folder could plant a link at a temporary file
  name. It needs write access to that folder, which they would already have.
- **A blog title containing a backtick followed by `<` loses its heading
  form** on the public index.
- **`delete` and `restore_post` are not revision-checked in SQL.** The core
  checks the revision first, so only a very narrow race between two writers
  could hit it. The daemon has one writer, serialised by a lock.
- **Only `\r\n` and `\r` count as line breaks.** Vertical tab, form feed,
  `U+0085` and `U+2028` pass through into text unchanged.
- **A suffixed slug can be longer than 60 characters.**
- **`check_runnable` creates `blog.db` as a side effect** if it is missing.
- **A body line that is exactly a backslash, a backtick and `=`** (`` \`= ``)
  is shown one character short in the edit screen's literal block: inside a
  literal block NomadNet shows `` \`= `` as `` `= ``, which is how the screen
  escapes a line that is exactly `` `= ``.
- **Creating a post is not idempotent.** If the author's client times out on a
  slow link after the daemon saved the draft, and the author sends it again,
  there are two drafts. Delete the extra one.
- **Every edit action answers with the whole edit screen**: the whole post,
  plus about 190 bytes of links per body line. On LoRa, a long post makes
  every action slow (a 100-line post is about 19 KB of links on each
  answer).
- **Moving the blog deletes by name.** When `pages_dir` or `blog_dir`
  changes, rns-blog deletes from the old folder every file name it recorded
  writing there. If someone replaced one of those files by hand after
  rns-blog wrote it, that file is deleted too. Unpublish has always behaved
  the same way.
- **A version 1 database's files are taken to be in the configured folder.**
  The first release recorded file names but not their folder. On the first
  start after upgrading, rns-blog assumes they are in the folder configured
  at that moment. If the config was changed in the same step as the upgrade,
  the old pages are not removed from the old folder, and an `index.mu` in the
  new folder counts as rns-blog's own. Upgrade first, start once, then change
  the folder.
- **The instance lock does not catch a copy of the config directory.** A copy
  with its database points at the same folder with the same records and
  would write over the original's pages. A second config directory with its
  own database refuses to start instead (the first one's `index.mu` is
  foreign to it).

### Daemon and shutdown

- **A failed address preparation never prints "Address reachable".** It says
  it will try again: the daemon announces at once, which starts preparing the
  address again, and then every 6 hours with each announce.
- **Errors other than the expected ones** reaching the command line from the
  daemon are not all turned into one tidy line.
- **A daemon whose startup finds a file it did not write** in the way of the
  index or a published post exits with an error naming the first such file;
  it does not continue with the others.
- **No title-less announce test.** Whether a blog with an empty `title`
  announces correctly is not tested.

### Tests

- **A 2-second timing bound in a daemon test fails on an overloaded machine.**
  `test_new_post_reaches_index_after_listing_delay` took 8 to 17 seconds to
  publish at a load average of about 650, and passes at normal load. Tests
  that start `rnsd` can also time out under that load.
- **Two tests only fail under a broad mutation**, not a narrow one.
- **The link round-trip test bypasses `world.follow`**, and the micron parser
  used by the screen tests lives in `tests/conftest.py`. Some render tests live
  in `test_author_screens.py`. A few of the larger files (`pages.py`, about
  410 lines; `test_author_screens.py`, about 1450 lines) want splitting.
- **A missing `r` on a delete link** is reported as a change and the message
  text is duplicated.
- **An unknown path requested by an author** is not tested.
- **The multi-line body test** asserts the store, not what is rendered.
- **The `xfail` marker on the first-contact RNS test** (2.2) does not name the
  exception it expects (`raises=...`), so an unrelated failure in that test
  would also count as expected. The 2.1 markers name `AssertionError`.
- **A free-port race in the test harness.** A port found free can be taken
  before it is used.
- **The probe scripts** that produced `verified-constraints.md` were one-off
  scripts and were not kept; their output is quoted there.
- **An invalid status passed to the store returns an empty list.**
- **`pytest.raises(Exception)` is too broad** in one store test.
- **Two clock rows needed their own mutation run.**
  `P::test_listing_when_clock_steps_while_running[30-days-behind]` and
  `[1s-behind]` fail when the tick ignores a clock that moved back, but in
  the batch that also inverts the listing rule the two mutations cancel out;
  they were shown to fail with the first mutation alone.

## 5. Other limits, by design

- Edits to a published post go live on save; there is no pending copy.
- Every author can change every post.
- No comments, tags, search, feeds, images, attachments or pagination.
- Titles are changed when saved: line breaks become spaces, backticks are
  removed and `[` `]` become `(` `)`. Titles and bodies are stored in NFC.
- A post body is the author's micron, emitted as written. Authors are trusted.
- A deleted or unpublished post's address times out rather than showing "not
  found" until NomadNet restarts (NomadNet never deregisters a page).
- The author address is announced. Anyone can reach it, and sees only the
  "not recognised" page.
- Changing `pages_dir` or `blog_dir` moves the blog at the next start: pages
  are removed from the old folder and written to the new one. Links to the
  old addresses stop working.
