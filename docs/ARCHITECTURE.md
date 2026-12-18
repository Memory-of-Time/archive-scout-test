# Architecture

Archive Scout is a project-oriented desktop application. The UI is deliberately separated from the indexing, downloading, scanning, media and database engines so long-running work can persist independently of what is currently displayed.

## Project storage

Each project contains `archive_scout.sqlite3`, downloaded captures, downloaded media, reports, backups, and derived exports. SQLite is the authoritative work-state store. The current schema version is 13.

Project connections use WAL mode, normal synchronous behavior, disk-backed temporary storage, a bounded cache, memory mapping, busy timeouts, and foreign keys. Large queues are read with keyset pagination rather than large OFFSET scans.

## Indexing

The CDX layer builds request signatures from target/date/settings and persists work by target and time window. Broad requests can use numbered pages; resume-key requests are used where appropriate. The engine retains fixed shared request-start pacing while allowing bounded overlap so slow Wayback responses do not serialize otherwise independent work.

Transient failures can rotate transport backends/endpoints and subdivide the failed date window. Permanent archive-policy failures are recorded as site issues rather than retried indefinitely.

## Text downloading and scanning

Pending captures are selected from SQLite, with known smaller downloads scheduled first. Network workers retain validated raw bytes. A bounded local scanner independently decodes/parses them, persists score-zero coverage and evaluates the selected keyword set. Explicit rescans reconstruct parsed content from validated bytes. Optional domain extraction shares these inputs but owns separate source coverage and hostname tables.

Literal rule prefiltering uses an Aho-Corasick automaton. Full scoring retains required, excluded, exact, regular-expression, whole-word, field, weight, and proximity semantics.

## External media

External media is intentionally a second-stage pipeline after text download and scan. Page content is mined for direct, lazy, CSS, social-metadata, legacy-player, and other embedded image/video references. Candidates are persisted in `media_discovery_queue`; unchanged source documents are tracked by content hash in `media_discovery_documents`.

Exact Wayback lookups are bounded and rate-limited. Resolved captures enter the normal media capture table and are streamed directly to disk. Excluded/robots-blocked hosts can be short-circuited at discovery/index/download stages.

## Desktop interface

The interface (since 1.4.0) is built with Qt for Python (PySide6, Qt Widgets) and split by responsibility:

- `archive_scout/ui/` holds toolkit-free modules: `preferences.py` (per-computer preferences in `preferences.json`, with a one-time read of 1.3.x `settings.json`), `project_state.py` (new-project defaults, dates, readiness checks), `operations_catalog.py` (which operation appears on which page, in plain language), `progress_model.py` (progress snapshots and the bounded activity feed), `queries.py` (read-only browsing queries and the few review/maintenance writes), `keyword_sets.py`, `worker.py` (worker bodies and outcome wording) and the existing `event_queue.py`, `dashboard.py` and `dashboard_refresh.py`. These modules import no GUI toolkit and are tested without a display.
- `archive_scout/ui/qt/` holds the widgets: `app.py` (entry point), `shell.py` (main window, navigation, project lifecycle, notifications), `theme.py` (light/dark tokens, palette and stylesheet), `widgets.py` (shared components), `controller.py` (the engine adapter), `tasks.py` (background reads), `pages/` (one module per page) and `dialogs/`.

Qt owns the interface thread. `EngineController` runs `run_project` (or media-list discovery) on one worker thread and receives its events through the bounded, coalescing event queue used since 1.2; a timer drains the queue on the interface thread. Each worker body ends with exactly one terminal item. Stop sets the engine's stop event; the worker is never killed, and closing the window during an operation waits for the worker to save progress. Report snapshots use their own worker and cancellation token.

Browsing reads (results, history, errors, totals) run on a small thread pool with per-request generation tokens, so a slow query never blocks the window and stale results are discarded. Reads use read-only SQLite connections; review, rename, delete, ignore and resolve writes open their own short connection. Databases from an older schema are not migrated when a project is opened: the window offers an explicit, backed-up upgrade. Database connections used by workers are opened inside their owning thread.

Archived content is shown only as plain text. The interface has no web engine; it opens only `https://web.archive.org` links (after a check) and project files inside the project folder.

## Safety

Repair, backup, restore, migration, import, export, and diagnostic operations use path containment and atomic-write patterns where applicable. The program never intentionally bypasses Wayback exclusions or robots restrictions.

## Derived work and operation ownership

Selected saved-page scopes use one shared site/signature/membership/date predicate. Optional media indexing follows admitted text work. Replay clients and health observations live for the operation, surviving recovery batches. Retry decisions are current per-capture state; older category history cannot revive a newer non-retryable failure.

Domain extraction uses bundled, pinned IANA active/retired endings and public-suffix rules, with full-hostname IDNA normalization. It does not reduce hosts to site roots, query DNS, contact discovered domains or create match rows. `reports/domains.txt` is a sorted unique export of the current saved-input selection; its status file discloses missing processing independently of acquisition.

## Retired in 1.4.0

Archive analysis (forum rebuilding, duplicate clusters, timelines, snapshot differences, regex extraction, provenance), Research Intelligence, AI relevance and project merging were removed. `RETIRED_MODES` in `operations.py` and `RETIRED_COMMANDS` in `cli.py` refuse them with an explanation before a project is opened for writing. Their settings sections are kept verbatim in `ProjectConfig.retired_settings` and excluded from resume identity; their database tables are left untouched in schema 13.
