# Scenario matrix

The promise: **an author can write, publish, unpublish and delete posts from a
NomadNet client, nobody else can see or change anything, and the pages folder
holds exactly the published posts.**

Written before the screen tests (Task 5), following
`/Users/ell/development/ios/pods/ReTiCA/docs/testing-philosophy.md`. Every cell
is a test, `none` (a gap, written down), `Task N` (owned by a later task) or
`n/a` with its reason.

Test files: `S` = `tests/test_author_screens.py` (scenario tests through
`AuthorPages`, navigating with `world.follow`), `C` = `tests/test_core.py`
(the `Blog` rules on their own), `P` = `tests/test_publisher.py` (real
`Blog` and `Publisher` writing into a temporary pages folder), `St` =
`tests/test_store.py`.

`S:not-recognised` below means
`S::test_stranger_and_anonymous_get_not_recognised_on_every_path_and_action`,
which is parametrised over every path in `pages.PATHS`, every action name
(Task 5's and Task 6's, plus no action and an unknown one), a stranger's hash
and `None`. It asserts the page, that it shows no title, body or link, and
that no post and no file changed.

## What the harness does not model

- NomadNet's page rescan, so whether a new file is served yet (the listing
  delay exists for this; see the family table).
- The client's cache. Every author page starts `#!c=0` and every author link
  carries a variable, both asserted; the client's reaction to them is not.
- `strip_modifiers` (`nomadnet/util.py`), which the browser applies to the
  whole page before parsing. It drops combining marks and control characters.
- Micron tables, partials, images, checkboxes and radio buttons in
  `world.follow`. Lines inside a table are skipped, so a link in a table is
  not found. No author screen uses them.
- The RNS link itself: handlers are called directly with a `data` dict and an
  identity hash string. Task 8 wires `remote_identity` to that string.
- `S::test_follow_parses_pages_as_nomadnet_does` checks `world.follow`'s
  parser against the installed NomadNet 1.5.2 parser and
  `Browser.handle_link` on the screens' real pages; it is skipped if
  NomadNet is not installed.

## Operations

Columns: **author**, **unknown identity**, **no identity**, **on a draft**,
**on a published post**, **stale revision**, **missing or garbage
variables**, **public files before**, **public files after**.

### View dashboard (`/page/index.mu`)

| Column | Cell |
|---|---|
| author | `S::test_dashboard_lists_drafts_then_published`, `S::test_dashboard_with_no_posts_says_so` |
| unknown identity | `S:not-recognised` (`/page/index.mu`, every action, stranger) |
| no identity | `S:not-recognised` (`/page/index.mu`, every action, `None`) |
| on a draft | `S::test_draft_date_on_dashboard_is_last_updated`, `S::test_untitled_draft_is_listed_as_untitled` |
| on a published post | `S::test_published_date_on_dashboard_is_first_published` |
| stale revision | n/a: viewing takes no revision |
| missing or garbage variables | `S::test_missing_or_garbage_variables_show_a_message_and_change_nothing[index-unknown-action]` |
| public files before | `S::test_viewing_screens_changes_nothing` |
| public files after | `S::test_viewing_screens_changes_nothing` (identical) |

### Create (`/page/new.mu`, `a=create`)

| Column | Cell |
|---|---|
| author | `S::test_new_post_form_has_title_and_multirow_body`, `S::test_new_post_flow_creates_draft_and_no_public_file`, `S::test_multiline_body_keeps_line_breaks`; core `C::test_create_draft_and_set_title_clean_the_title` |
| unknown identity | `S:not-recognised` (`/page/new.mu`, `create`); core `C::test_only_authors_may_call[create_draft]` |
| no identity | `S:not-recognised` (`/page/new.mu`, `create`, `None`) |
| on a draft | n/a: create makes a new post, it acts on no existing one |
| on a published post | n/a: as above |
| stale revision | n/a: a new post has no revision to compare |
| missing or garbage variables | `S::test_create_without_fields_makes_an_empty_untitled_draft` |
| public files before | `S::test_new_post_flow_creates_draft_and_no_public_file` (none) |
| public files after | `S::test_new_post_flow_creates_draft_and_no_public_file` (still none) |

### View post (`/page/post.mu`, no `a`)

| Column | Cell |
|---|---|
| author | `S::test_post_view_shows_status_title_and_body`, `S::test_post_view_closes_open_blocks_so_links_survive` |
| unknown identity | `S:not-recognised` (`/page/post.mu`, no action) |
| no identity | `S:not-recognised` (`/page/post.mu`, no action, `None`) |
| on a draft | `S::test_post_view_shows_status_title_and_body` |
| on a published post | `S::test_publish_from_post_view_writes_file` (the responding post view) |
| stale revision | n/a: viewing takes no revision |
| missing or garbage variables | `S::test_missing_or_garbage_variables_show_a_message_and_change_nothing` (`post-no-id`, `post-bad-id`, `post-unknown-id`, `post-unknown-action`) |
| public files before | `S::test_viewing_screens_changes_nothing` |
| public files after | `S::test_viewing_screens_changes_nothing` |

### Set title, replace body, append, edit line, insert line, delete line

Screens for these are Task 6 (`/page/edit.mu`, `/page/line.mu`). The core
and publisher cells are filled already.

| Column | set title | replace body | append | edit line | insert line | delete line |
|---|---|---|---|---|---|---|
| author | Task 6; core `C::test_create_draft_and_set_title_clean_the_title` | Task 6; core `P::test_edit_of_published_post_rewrites_file` | Task 6; core `C::test_append_adds_lines_after_the_last` | Task 6; core `C::test_edit_first_and_last_line` | Task 6; core `C::test_insert_at_top_and_after_last_line` | Task 6; core `C::test_delete_first_and_last_line` |
| unknown identity | `S:not-recognised` (`edit.mu`, `title`); core `C::test_only_authors_may_call[set_title]` | `S:not-recognised` (`edit.mu`, `replace`); `C::...[replace_body]` | `S:not-recognised` (`edit.mu`, `append`); `C::...[append_body]` | `S:not-recognised` (`line.mu`, `save`); `C::...[edit_line]` | `S:not-recognised` (`line.mu`, `save`); `C::...[insert_line]` | `S:not-recognised` (`edit.mu`, `delline`); `C::...[delete_line]` |
| no identity | `S:not-recognised` (`None`) | same | same | same | same | same |
| on a draft | Task 6; core `C::test_edit_of_draft_never_calls_output`, `C::test_draft_may_have_an_empty_title` | Task 6; core `C::test_edit_of_draft_never_calls_output` | Task 6; same | Task 6; same | Task 6; same | Task 6; same |
| on a published post | Task 6; core `C::test_published_post_cannot_lose_its_title`, `C::test_edit_of_published_post_calls_post_changed` | Task 6; `P::test_edit_of_published_post_rewrites_file` | Task 6; `C::test_edit_of_published_post_calls_post_changed` | Task 6; same | Task 6; same | Task 6; same |
| stale revision | Task 6; core `C::test_stale_revision_is_refused_and_writes_nothing[set_title]` | Task 6; `C::...[replace_body]` | Task 6; `C::...[append_body]` | Task 6; `C::...[edit_line]` | Task 6; `C::...[insert_line]` | Task 6; `C::...[delete_line]` |
| missing or garbage variables | Task 6 | Task 6 | Task 6 | Task 6; core out of range `C::test_edit_line_out_of_range_is_invalid` | Task 6; core `C::test_insert_out_of_range_is_invalid` | Task 6; core `C::test_delete_line_out_of_range_is_invalid` |
| public files before / after (draft) | Task 6; core `C::test_edit_of_draft_never_calls_output`, `P::test_draft_text_never_reaches_pages_folder` | same | same | same | same | same |
| public files before / after (published) | Task 6; `P::test_edit_of_published_post_rewrites_file`, failure `P::test_failed_edit_restores_the_previous_post_file` | same | same | same | same | same |

### Publish (`/page/post.mu`, `a=publish`)

| Column | Cell |
|---|---|
| author | `S::test_publish_from_post_view_writes_file`, `S::test_publish_from_dashboard_shows_post_view` |
| unknown identity | `S:not-recognised` (`/page/post.mu`, `publish`); core `C::test_only_authors_may_call[publish]` |
| no identity | `S:not-recognised` (`/page/post.mu`, `publish`, `None`) |
| on a draft | `S::test_publish_from_post_view_writes_file`; no title: `S::test_publish_without_title_shows_reason_and_stays_draft` |
| on a published post | core `C::test_republish_keeps_slug_and_first_published`, `P::test_republish_is_listed_without_delay`; screens: none (no screen offers Publish on a published post; a hand-made link republishes in place, which the core tests cover) |
| stale revision | `S::test_stale_publish_link_shows_changed_message_and_does_nothing`; core `C::test_stale_revision_is_refused_and_writes_nothing[publish]` |
| missing or garbage variables | `S::test_missing_or_garbage_variables_show_a_message_and_change_nothing` (`publish-no-revision`, `publish-bad-revision`, `publish-deleted-post`) |
| public files before | `S::test_publish_from_post_view_writes_file` (no post file) |
| public files after | `S::test_publish_from_post_view_writes_file` (post file written, index does not list it yet); write refused: `S::test_publish_blocked_by_foreign_index_shows_reason_and_stays_draft`, `P::test_foreign_index_refused`, `P::test_unwritable_folder_leaves_post_draft` |

### Unpublish (`/page/post.mu`, `a=unpublish`)

| Column | Cell |
|---|---|
| author | `S::test_unpublish_from_post_view_removes_file` |
| unknown identity | `S:not-recognised` (`/page/post.mu`, `unpublish`); core `C::test_only_authors_may_call[unpublish]` |
| no identity | `S:not-recognised` (`/page/post.mu`, `unpublish`, `None`) |
| on a draft | `S::test_unpublish_of_a_draft_shows_reason_and_changes_nothing` |
| on a published post | `S::test_unpublish_from_post_view_removes_file` |
| stale revision | `S::test_stale_unpublish_and_delete_links_show_changed_message_and_do_nothing[unpublish]`; core `C::...[unpublish]` |
| missing or garbage variables | `S::test_missing_or_garbage_variables_show_a_message_and_change_nothing` (`unpublish-no-id`) |
| public files before | `S::test_unpublish_from_post_view_removes_file` (post file, index lists it) |
| public files after | `S::test_unpublish_from_post_view_removes_file` (post file gone, index without it); removal fails: `P::test_failed_unpublish_keeps_the_page` |

### Delete (`/page/delete.mu`, confirm screen, then `a=confirm`)

| Column | Cell |
|---|---|
| author | `S::test_delete_asks_first_then_deletes` |
| unknown identity | `S:not-recognised` (`/page/delete.mu`, no action and `confirm`); core `C::test_only_authors_may_call[delete]` |
| no identity | `S:not-recognised` (`/page/delete.mu`, `None`) |
| on a draft | `S::test_delete_asks_first_then_deletes` |
| on a published post | `S::test_delete_of_published_post_removes_its_file` |
| stale revision | `S::test_stale_unpublish_and_delete_links_show_changed_message_and_do_nothing[delete]` (confirm link stale); `S::test_delete_link_from_an_old_screen_warns_and_confirms_what_is_shown` (Delete link stale: the confirm screen warns and shows the post as it is now); core `C::...[delete]` |
| missing or garbage variables | `S::test_missing_or_garbage_variables_show_a_message_and_change_nothing` (`delete-no-id`, `confirm-no-revision`, `confirm-deleted-post`) |
| public files before | `S::test_delete_of_published_post_removes_its_file` |
| public files after | `S::test_delete_of_published_post_removes_its_file` (post file gone, index without it); `P::test_delete_deletes_file_and_delists_at_once`; removal fails: `C::test_failed_removal_on_delete_keeps_the_post` |

### Cross-cutting screen rules

| Rule | Cell |
|---|---|
| every author page starts `#!c=0` | `S::test_every_page_starts_with_cache_zero` |
| every link carries `c`, and no two links share one | `S::test_every_link_has_counter_and_counters_differ` |
| a message appears at the top of the responding screen | asserted in every action test above (second line of the page) |
| a draft's text never reaches the pages folder | `P::test_draft_text_never_reaches_pages_folder`; through screens `S::test_new_post_flow_creates_draft_and_no_public_file`, `S::test_unpublish_from_post_view_removes_file` |
| the links the screens render are the links NomadNet follows | `S::test_follow_parses_pages_as_nomadnet_does`, `S::test_link_with_variables_and_star_round_trips_through_follow`, `S::test_link_without_variables_or_fields_sends_no_data` |
| `render.literal_block` shows text exactly, including a line equal to the marker | `S::test_literal_block_shows_marker_line_and_hides_links` |

## Families

### Listing delay

| Value | Cell |
|---|---|
| before the threshold | `P::test_new_post_not_on_index_before_delay` |
| at the threshold | `P::test_new_post_on_index_at_delay` |
| after the threshold | `P::test_tick_returns_false_when_nothing_crossed` (index written once past it, not again) |
| restart, before the threshold | `P::test_listing_delay_survives_restart` (first half) |
| restart, at or after the threshold | `P::test_listing_delay_survives_restart` (second half) |
| republish of a previously listed post | `P::test_republish_is_listed_without_delay` |
| publishing through a screen does not list at once | `S::test_publish_from_post_view_writes_file` |
| the daemon's timer rewrites the index when a delay runs out | Task 8 |

### Pre-fill (rule: a value is pre-filled unless it contains `>` or a line break)

| Value | Expected | Cell |
|---|---|---|
| plain line | pre-filled | `P::test_prefillable`; screen Task 6 |
| line with a backtick | pre-filled | `P::test_prefillable`; screen Task 6 |
| line with `\|` | pre-filled | `P::test_prefillable`; screen Task 6 |
| line with `>` | not pre-filled: shown in a literal block above an empty field | `P::test_prefillable`; screen Task 6 |
| empty line | pre-filled (empty field) | screen Task 6 |
| title with `>` | not pre-filled | Task 6 |

Note for Task 6: the plan's names `test_line_with_backtick_is_not_prefilled`
and `..._with_pipe_...` predate the ruling; backtick and `|` lines are
pre-filled.

### Line position (edit, insert, delete)

| Value | edit | insert | delete |
|---|---|---|---|
| first line | `C::test_edit_first_and_last_line`; screen Task 6 | `C::test_insert_at_top_and_after_last_line` (top); screen Task 6 | `C::test_delete_first_and_last_line`; screen Task 6 |
| last line | `C::test_edit_first_and_last_line`; screen Task 6 | `C::test_insert_at_top_and_after_last_line`; screen Task 6 | `C::test_delete_first_and_last_line`; screen Task 6 |
| only line | none in core; screen Task 6 | n/a: insert after the only line is "after last" | none in core; screen Task 6 |
| empty body | `C::test_empty_body_has_no_lines_and_accepts_insert_at_zero` (refused); screen Task 6 | same (at 0 accepted, at 1 refused); screen Task 6 | n/a: an empty body has no line to delete, the edit screen offers none; out of range `C::test_delete_line_out_of_range_is_invalid` |
| out of range | `C::test_edit_line_out_of_range_is_invalid` | `C::test_insert_out_of_range_is_invalid` | `C::test_delete_line_out_of_range_is_invalid` |

### Slug

| Value | Cell |
|---|---|
| unique | `C::test_publish_sets_slug_and_dates_once` |
| duplicate title | `C::test_same_title_twice_gets_a_suffix`, `C::test_unpublished_post_keeps_its_slug_reserved` |
| empty (title has no letters or digits) | `C::test_slug_of_punctuation_only_title_is_post` |
| non-ASCII | `C::test_slug_of_non_ascii_title_is_plain_ascii` |
| `index` | `C::test_slug_index_is_renamed` |
| foreign file at the slug's path | `P::test_foreign_file_at_slug_is_not_overwritten`, `C::test_blocked_file_moves_slug_to_next_suffix`, `C::test_republish_onto_foreign_file_raises_file_conflict` |
| foreign `index.mu` | `P::test_foreign_index_refused`; through a screen `S::test_publish_blocked_by_foreign_index_shows_reason_and_stays_draft` |
| suffixes exhausted | `C::test_slug_search_gives_up_after_suffix_50`, `C::test_slug_suffix_50_is_still_tried` |

## Gaps

- Republishing a published post through a screen: none (see Publish).
- Editing the only line of a body, in the core: none (Task 6 adds it on the
  screen).
- Everything the harness does not model, listed above; the manual check
  against a real NomadNet node before release covers the rescan, the cache
  and the client's field parser on screen.
