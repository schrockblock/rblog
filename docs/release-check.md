# Release check

A person runs this before each release, against a real NomadNet node and a
real NomadNet client. The test suite does not model NomadNet's rescan, the
client's cache, or the client's field parser (see `known-gaps.md`); this
pass covers them.

Record the date, the rns-blog version, the NomadNet version and the RNS
version at the top of your notes. Tick a step only if the expected result
happened. If it did not, stop and write down what you saw: it is a known gap
or a new defect.

## Setup

You need:

- The node: a machine running `rnsd` and NomadNet as a node, with
  `enable_node = yes` and `page_refresh_interval = 1` under `[node]` in
  NomadNet's config, and NomadNet restarted since.
- A client: NomadNet on another device or another Reticulum instance, so the
  author's request travels the way it does for real, not on the same
  instance.
- A fresh config directory for rns-blog, a clean `blog` folder in the node's
  pages folder, and your client's identity hash on the author list.

| # | Action | Expected |
|---|---|---|
| 0.1 | On the node, run `python3 -c "import sqlite3"` (on OpenWrt, on the router itself). | It prints nothing. An `ImportError` means `opkg install python3-sqlite3` is missing. |
| 0.2 | On the node, run `pip show rns` and `pip show nomadnet`. Note both versions. | Versions noted. On RNS 1.6 or later, expect step 1.3. |
| 0.3 | Run `rns-blog init`. | Prints the config directory, an author address (32 hex characters) and next steps. |
| 0.4 | Put your hash in `authors` (use the placeholder trick in the README if you do not have it yet). | The file saves and loads. |

## 1. Start, announce, first contact

| # | Action | Expected |
|---|---|---|
| 1.1 | Start the daemon with `rns-blog run` (or the service). | It prints `Author address:` and does not exit. |
| 1.2 | With RNS 1.6 or later and a first start, watch the output. | It prints `Preparing the address (a one-time proof of work)...`. Note how long it takes on this device: that number goes into the README. When done it prints `Address reachable:`. |
| 1.3 | Stop and start the daemon again. | No preparing message this time; `Address reachable:` appears straight away. |
| 1.4 | On the client, open the Network screen and look at the announce list. | The author address appears as a node named after the blog `title`. |
| 1.5 | On the client, open the author address (Ctrl+U) before turning on identify. | The "not recognised" page loads, with the instructions and "No identity was presented." It shows no posts. |
| 1.6 | Press Ctrl+S, then Network, Saved Nodes, select the node, Info, tick "Identify when connecting", Save. Reconnect. | The dashboard loads. |
| 1.7 | Untick "Identify when connecting", Save, and reconnect. | The "not recognised" page again, showing "No identity was presented." and no posts. |
| 1.8 | Tick it again, and reconnect. | The dashboard loads. |
| 1.9 | Remove your hash from `authors`, restart the daemon, reconnect. | The "not recognised" page shows your hash. Put it back and restart. |

## 2. Writing

| # | Action | Expected |
|---|---|---|
| 2.1 | New post. Type a title. In the body field press Enter between lines to type three lines. Save draft. | The edit screen opens. The body is listed as Line 1, Line 2, Line 3, one per line. Nothing is in the node's `blog` folder (no post file, no index entry). |
| 2.2 | Open the post's page address from a second client or a browser that is not the author's. | No page. A draft is never served. |
| 2.3 | Edit line 2. | A field at least 3 rows high, pre-filled with line 2, under a note on wrapping and Return. Text longer than a row wraps. Change it, Save. The edit screen shows the new line. |
| 2.4 | Edit a line containing a backtick or a `\|`. | The field is pre-filled with it exactly. Save without change; the line is unchanged. |
| 2.5 | Edit a line containing `>`. | The line is shown as text above an empty field, with the message that it contains `>` and must be retyped. Type a replacement, Save; it replaces the line. |
| 2.6 | Edit the title so it contains `>`. | The title is shown above an empty field, with the retype message. |
| 2.7 | Insert a new line containing each of these in turn, then open it with Edit: a backtick, a `\|`, a `>`. Then insert one line and press Enter inside the field to type two lines. | Backtick and `\|`: pre-filled. `>`: retype screen. Enter in the field: the saved value becomes two lines. (The old design also listed backtick and `\|` as unfit for pre-fill; NomadNet 1.5.2 handles them, see `verified-constraints.md`. Confirm that on this client version.) |
| 2.8 | Insert at top, insert after the last line, delete the first line, delete the last line. | Each does what it says and numbering updates. |
| 2.9 | Append two lines with the Append field; replace the whole body with the Replace field. | Lines appended; body replaced. |
| 2.10 | Edit a line containing an accented letter written as a base letter plus a combining mark (for example paste `e` followed by U+0301). Save without changing. | The accent survives: rns-blog stored it composed (U+00E9). |
| 2.11 | Edit a line, then the title, containing `q` followed by U+0303 and a skin-toned emoji. Save without changing. | Known issue: the tilde and the skin tone are lost (NomadNet's `strip_modifiers`). Note it if they survive: the known issue may be gone in this NomadNet version. |

## 3. Publishing and the rescan

| # | Action | Expected |
|---|---|---|
| 3.1 | Publish the draft. Start a stopwatch. | The post view says "Published." and that it joins the home page in about 90 seconds. The file `<pages>/blog/<slug>.mu` exists with mode 0644. No `index.mu` entry for it yet. |
| 3.2 | From the client, on the node's own address, open `/page/blog/<slug>.mu`, retrying every 10 seconds. | Within about 70 seconds it loads. Note the time. |
| 3.3 | At `listing_delay` (90 seconds) after publishing, reload `/page/blog/index.mu` from the client. | The post is listed, with the date and title as a link. Opening the link works. |
| 3.4 | Open `/page/blog/index.mu` before 90 seconds on a second post. | The new post is not yet listed. The list never links to a page that does not load. |
| 3.5 | With `page_refresh_interval` unset (0) and NomadNet restarted, publish a third post. | Its page does not load until NomadNet is restarted. This confirms the setting is needed. Restore the setting afterwards. |
| 3.6 | Edit a line of the published post from the author screens. Reload the post from the reader's client. | The change is visible on reload (after the client's cache time, see 4.2). |

## 4. The client cache

| # | Action | Expected |
|---|---|---|
| 4.1 | Open a public post from the reader's client. Edit the post. Open it again straight away. | With `cache_seconds = 300` the client may show the old copy. After 5 minutes (or after Reload) it shows the new one. |
| 4.2 | Set `cache_seconds = 0` and restart the daemon (the running daemon keeps the value it started with; `rns-blog rebuild` refuses while it runs). Repeat 4.1. | The new text appears on the next open. Restore the setting and restart the daemon again. |
| 4.3 | Open the author dashboard, publish something from another client, then go back to the dashboard on the first one. | The dashboard shows the change; it is never served from the client's cache. |

## 5. Unpublish and delete

| # | Action | Expected |
|---|---|---|
| 5.1 | Unpublish a post. | "Unpublished." The file is gone from `blog/`; the index no longer lists it; the post is a draft again. |
| 5.2 | From a reader's client, open the unpublished post's address. | No "not found" page; the request times out until NomadNet is restarted. This is expected and accepted. |
| 5.3 | Publish it again. | The same address as before. |
| 5.4 | Delete a post. | A confirmation screen first. After confirming, the post and its file are gone. |

## 6. Files that are not ours

| # | Action | Expected |
|---|---|---|
| 6.1 | Create `<pages>/blog/<slug>.mu` by hand with other content, then publish a post with that title. | The post is published under a different address (a numbered suffix). The hand-made file is untouched. |
| 6.2 | Stop the daemon. Set `blog_dir` to a new name, create that folder under the pages folder, put a hand-made `index.mu` in it, and start the daemon. | It refuses to start and names the file. The old `blog` folder and the hand-made `index.mu` are unchanged. Restore `blog_dir` afterwards. |
| 6.3 | Stop the daemon. Set `blog_dir` to a new name whose folder holds only a hand-made `about.mu`, and start the daemon. Then restore `blog_dir` and start it again. | The published pages and the index move to the new folder; the old folder keeps only files rns-blog did not write; `about.mu` is untouched. After restoring, they move back the same way. |
| 6.4 | While the daemon runs, run `rns-blog rebuild` and a second `rns-blog run` with the same `--config`. | Each refuses with one line saying another rns-blog is using the config directory. The running daemon keeps serving. |

## 7. A larger post over a slow link

| # | Action | Expected |
|---|---|---|
| 7.1 | Connect the client to the node over a slow interface (for example LoRa or a rate-limited link). Create a post with a body of about 10 KB using the Replace whole body field. | The request is sent and the edit screen comes back with the whole body. It may take a while. Note the time. |
| 7.2 | Publish it and open it from a reader's client. | The post loads complete, with the last line present. |
| 7.3 | Edit one line in the middle. | Only that line changes. |

## 8. Shutdown and restart

| # | Action | Expected |
|---|---|---|
| 8.1 | Stop the service. | It stops within a few seconds, with no error in the log. |
| 8.2 | Publish a post, stop the daemon within `listing_delay`, wait past it, and start the daemon again. | After the restart the index lists the post. |
| 8.3 | On OpenWrt, reboot the router. | `rnsd` starts, then rns-blog (or rns-blog first, exits, and procd restarts it); the dashboard loads after `Address reachable:`. The index still lists every post, even if the router's clock starts behind until it syncs. |
| 8.4 | With the service running, make the daemon lose its shared instance (restart `rnsd`). | The daemon exits and the service manager starts it again within about 10 seconds. |

## 9. Optional: ReTiCaBrowser

Only if you have the app. It is expected to fail at 9.2 until the app can
identify (see `retica-browser-requirements.md`).

| # | Action | Expected |
|---|---|---|
| 9.1 | Open `/page/blog/index.mu` on your node. | The list loads and the links work. A just-published post may not appear until you reload, because the app ignores `#!c=`. |
| 9.2 | Open the author address. | The "not recognised" page ("No identity was presented."), since the app never identifies. If the app has since gained identify, repeat steps 1.6 to 2.9 in it. |
| 9.3 | If you could write: in a multi-row field, press Return. | A line break is typed and the value arrives with `\n`. |

## Sign-off

Record: date, rns-blog version, NomadNet version, RNS version, device, the
times noted in 1.2, 3.2 and 7.1, and any step that did not give its expected
result.
