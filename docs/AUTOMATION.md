# Archive Scout automation interface

The preferred CLI is `archive-scout` (or the bundled `ArchiveScoutCLI` executable). `scout` is retained as a compatibility alias. JSON/JSONL output is intended for scripts and integrations; progress diagnostics must go to stderr.

```bash
scout --help
scout init project.json --output-dir ./research --target "example.com/*" --keyword video --format json
scout run project.json --mode all --format jsonl
scout status project.json --format json
scout results project.json --limit 500 --format jsonl
scout errors project.json --format json
```

Other operations, including resumable Hitlist, media, repair, and backups, are described by `scout --help`. Retain CLI argument compatibility when modifying commands.

The commands `ai-review`, `research`, `research-index` and `search`, the `init` options for AI and research settings, and the run modes `analysis`, `forum_rebuild`, `research_index` and `merge_project` were retired in 1.4.0. They exit with status 2 and a message saying the feature was discontinued; nothing in the project is changed.
