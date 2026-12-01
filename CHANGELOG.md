# Changelog

All notable changes to the Knowledge Base MCP server (`server.py`) and its docs.
Add an entry here in the **same PR** as any behavior change (see the Contributing
section of the README). Format: reverse-chronological, dated `YYYY-MM-DD`.

## [Unreleased]

### Performance (2026-11-30, #3)
- Section lookups skip Markdown parsing when no fence marker is possible and use
  block parsing to locate fences in files that contain potential markers.

### Fixed (2026-11-30, #1)
- Section reads and replacements now ignore headings inside fenced code blocks.
  The `markdown-it-py` runtime dependency identifies fence boundaries, including
  those inside Markdown lists.

### Fixed (2026-11-30, #2)
- `replace_knowledge_section` added one blank line after the heading on every call.
  Its heading regex ended in `\s*$`, which under `re.MULTILINE` also matched the
  newlines after the heading, and the section was written back as that match plus
  `"\n\n"`. The pattern now allows only spaces/tabs around the heading text, so the
  match is exactly the heading line: the section is written as heading, blank line,
  body, blank line, and repeating the same replace leaves the file unchanged. Sections
  already padded by the bug are normalized on their next replace. Side effect: a `#`
  run alone on a line followed by the text on the next line is no longer taken as a
  heading. `read_knowledge_file` is unchanged.
- A `section_heading` passed with its `#` prefix (`"## Status"`) returned a bare
  "not found". It is still not accepted, but the error now says to pass the text
  without the `#` characters, and any not-found error lists up to 5 h2+ headings
  that contain the text (case-insensitive).
- `replace_knowledge_section` replaced the FIRST heading with the given text, so a
  file that repeated a subsection name (e.g. `### Tickets` under two customers)
  silently got the wrong section overwritten. It now refuses when more than one
  heading has the text, changes nothing, and lists their line numbers.
- `new_content` that started with the section's own heading line left the heading
  twice in the file, and `read_knowledge_file(section=...)` then returned the empty
  first copy. That leading copy is now dropped (a different heading, such as a
  subsection, is kept as content).
  The copy is recognized with CRLF line endings, trailing spaces or different casing
  (an exact-only match kept such a copy, leaving the heading twice and the section
  refused by the duplicate check from then on), and only at the section's own level:
  a same-named subsection heading (`### Notes` under `## Notes`) is kept.
- Tests: exact layout, repeated-replace stability (middle and last section, and over
  MCP stdio), normalization of padded sections, no cross-line match, the not-found
  hints, duplicate-heading refusal (same and different levels), and the repeated
  heading in `new_content`.

### Docs (2026-11-05)
- Fixed the Claude Code (CLI) config location: `~/.claude.json` (user scope) or `.mcp.json`
  (project scope), not `~/.claude/claude_desktop_config.json`. Added a Claude Code note with a
  `claude mcp add-json --scope user` command.
- Documented that Claude Code ignores `disabledTools`/`disabled`, and how to block
  `delete_knowledge_file` with a `permissions.deny` rule instead.
- Added troubleshooting rows: tools missing after adding the server mid-session (restart,
  `claude --continue`), and delete still callable under Claude Code.

### Added
- Repository scaffolding for public/shared use: `README.md` (canonical setup, usage,
  tools, design rationale, contributing), `requirements.txt` (pins `fastmcp==4.1.0`),
  `.gitignore`, `.gitattributes`, `.python-version`, `LICENSE`, this `CHANGELOG.md`.
- **Test suite**: `tests/test_unit.py` (tool logic against a temp KB — guard, create/read,
  exact-vs-substring section matching, append, replace h1/80%/happy, search, backup
  rotation, restore, delete), `tests/test_e2e.py` (real MCP stdio subprocess driven via a
  `fastmcp` client — handshake, tool schema, calls), `verify_install.py` (standalone
  post-install smoke check in an isolated temp KB), `requirements-dev.txt`, `pytest.ini`.
- **Test audit (follow-up):** replaced the misleading `_fn` unwrap helper with an explicit
  resolver that asserts a callable (fails loudly if a future fastmcp wraps tools
  differently); made `restore_backup` tests assert the file CONTENT actually reverts (not
  just the "Restored" string); added coverage for Updated-vs-Created, append separator
  branches, explicit restore target, "Backup not found", `list_backups` all/empty, and an
  e2e non-`.md` rejection; pinned the "tools return error strings, not raise" contract in
  the e2e tests. 45 tests pass.

### Changed
- `KNOWLEDGE_DIR` is now configurable via the `KNOWLEDGE_DIR` environment variable
  (`os.environ.get("KNOWLEDGE_DIR", <fallback>).expanduser()`), so the committed
  `server.py` is identical for every user — no per-user source edit. A leading `~`
  in the value is expanded. The old `~/Documents/projects/knowledge` path is now a
  last-resort fallback only.
- `read_knowledge_file(section=...)` now matches an **exact** heading first, then
  falls back to the previous substring behavior — so an exact heading always wins
  over a prefix-overlapping one (e.g. `"Setup"` returns `## Setup`, not `## Setup
  Notes`). `replace_knowledge_section` remains exact-only (read-vs-replace asymmetry
  is now documented).

### Fixed
- Backup timestamps now include microseconds (`%Y%m%d_%H%M%S_%f`). Previously the
  second-resolution name meant rapid successive writes to the same file collapsed onto
  one backup filename (each overwrote the last), so the "keep 5 backups" guarantee
  silently failed for sub-second edits. `restore_backup`'s stem-strip regex updated to
  match the new suffix. (Found by the new `test_backup_rotation_keeps_five` /
  `test_rapid_writes_produce_distinct_backups` tests.)
- `list_knowledge_files()` empty-state message now reports the actual resolved
  `KNOWLEDGE_DIR` instead of a hardcoded `~/Documents/projects/knowledge/` path
  (which was misleading when the env var pointed elsewhere).
- Optional parameters now typed `Optional[str] = None` (`read_knowledge_file.section`,
  `list_backups.filename`, `restore_backup.target_filename`) — the previous `str = None`
  hints could make a strict MCP client advertise the param as required or reject `None`.
- Added a filename-safety guard (`_safe_name`) to every file-addressing tool: rejects
  `/`, `\`, `..`, `.`, empty, non-`.md`, and absolute paths, and verifies the resolved
  path stays inside `KNOWLEDGE_DIR` — closes a path-traversal hole
  (e.g. `read_knowledge_file("../../.ssh/id_rsa")`) and enforces `.md` consistently
  across all write tools (previously only `update_knowledge_file` required `.md`, so
  `append`/`replace`/`delete` could target an extensionless file the glob-based `list`
  would never surface). `list_backups` gained a lighter bare-name filter guard.

### Docs
- Noted that the recommended config disables `delete_knowledge_file` (8 of 9 tools
  exposed by default); documented the read-vs-replace matching asymmetry; dropped the
  exact LOC claim; added a macOS-verified platform caveat; added a concurrent-write
  troubleshooting row and a "Roadmap / possible enhancements" note (optional file
  locking; soft-delete/deprecation for `delete_knowledge_file`; indexing/scale for
  large knowledge bases); smoke-test now unsets `FASTMCP_LOG_LEVEL` so the banner
  is visible.
- Added an **Automated / agent install** section (deterministic clone→venv→config-emit
  runbook); unified the config placeholder name to `<KNOWLEDGE_SERVER_DIR>`; added a
  `python` vs `python3` platform note.
- Added troubleshooting rows for a bad-`KNOWLEDGE_DIR` startup crash and for the
  long-lived-subprocess gotcha (edits to `server.py` need a client reconnect to take
  effect). Replaced the README's redundant inline changelog with a pointer to
  `CHANGELOG.md`. Removed a meaningless `*.backups/` glob from `.gitignore`. Noted the
  `.md`-only / bare-name constraint in the README overview.
- Strengthened the README **Testing** section and the guide's **Step 7** with an explicit
  first-run block (install dev deps → `pytest` → `verify_install.py`) and expected output,
  so `pytest`-before-dev-deps no longer surprises a newcomer with `No module named pytest`.

## History (pre-repo, from the knowledge-base operating guide)

- **2026-10-26** — Portability + docs reconciliation: env-configurable `KNOWLEDGE_DIR`;
  docs collapsed to ONE launch method (dedicated venv, not `uvx`); user explicitly
  chooses KB + server locations; config documents required `KNOWLEDGE_DIR` env block
  and `disabledTools`. De-duplication: the full `server.py` is no longer embedded in
  the operating guide — the repo is canonical; added Design Rationale + Contributing
  + a "keep the knowledge current on every change" mandate.
- **2026-08-20** — Synced guide with the live `server.py`; removed a stale embedded
  copy that lacked the safety features; removed a dead bootstrap script.
- **2026-08-06** — Safety release: automatic timestamped backups (`.backups/`, 5 per
  file), refuse-to-replace-h1 guard, >80%-of-file guard, `list_backups` /
  `restore_backup` tools. Root cause: a `replace_knowledge_section` on an h1 heading
  destroyed a ~50 KB file.
- **2026-08-06** — Made project-agnostic (multi-IDE config locations, cross-platform
  paths, generic issue-tracker / docs-platform references).
- **2026-08-06** — Initial creation: server, architecture, agent protocol, delta
  refresh, knowledge-file template, troubleshooting.
