"""Unit tests for the Knowledge Base MCP server tool logic.

These import server.py directly and call the tool functions. server.py resolves
KNOWLEDGE_DIR at import time, so conftest.py sets a throwaway KNOWLEDGE_DIR before
the first import, and the `srv` fixture overrides it to a per-test tmp_path and
reloads the module so every test gets a clean, isolated knowledge directory.

Run: pytest -q   (from the repo root, inside the venv — see README "Testing")
"""
import importlib

import pytest


@pytest.fixture()
def srv(tmp_path, monkeypatch):
    """Import (or reload) server.py pointed at a fresh temp KNOWLEDGE_DIR."""
    kb = tmp_path / "kb"
    monkeypatch.setenv("KNOWLEDGE_DIR", str(kb))
    import server as _server
    importlib.reload(_server)
    return _server


def _fn(tool):
    """Return the plain callable for a tool.

    In fastmcp 4.1.0 `@mcp.tool()` leaves the module-level name a plain function,
    so `tool` is already callable. If a future fastmcp returns a Tool wrapper
    instead, unwrap the common `.fn`/`.func` attribute. Either way we assert the
    result is callable, so a wrapping change fails loudly here rather than making
    every test silently test the wrong object.
    """
    fn = getattr(tool, "fn", None) or getattr(tool, "func", None) or tool
    assert callable(fn), f"tool {tool!r} did not resolve to a callable"
    return fn


# ---- _safe_name ---------------------------------------------------------------

@pytest.mark.parametrize("name,ok", [
    ("notes.md", True),
    ("a-b_c.md", True),
    ("notes", False),            # no .md
    ("notes.txt", False),        # wrong ext
    ("../../x.md", False),       # traversal
    ("sub/dir.md", False),       # separator
    ("/etc/passwd", False),      # absolute
    ("..", False),
    (".", False),
    ("", False),
])
def test_safe_name(srv, name, ok):
    assert (srv._safe_name(name) is None) == ok


# ---- create / read ------------------------------------------------------------

def test_create_and_read_roundtrip(srv):
    update = _fn(srv.update_knowledge_file)
    read = _fn(srv.read_knowledge_file)
    out = update("topic.md", "# Title\n\nbody\n")
    assert "Created" in out
    assert read("topic.md") == "# Title\n\nbody\n"


def test_update_existing_says_updated(srv):
    update = _fn(srv.update_knowledge_file)
    update("topic.md", "v1")
    out = update("topic.md", "v2")
    assert "Updated" in out
    assert _fn(srv.read_knowledge_file)("topic.md") == "v2"


def test_read_missing_file_lists_available(srv):
    read = _fn(srv.read_knowledge_file)
    _fn(srv.update_knowledge_file)("a.md", "# A\n")
    out = read("missing.md")
    assert "File not found" in out and "a.md" in out


def test_read_rejects_bad_name(srv):
    out = _fn(srv.read_knowledge_file)("../secrets.md")
    assert "not a valid filename" in out


def test_update_rejects_non_md(srv):
    out = _fn(srv.update_knowledge_file)("notes", "x")
    assert "not a valid filename" in out


# ---- section matching: exact-first, then substring ----------------------------

def test_read_section_exact_wins_over_prefix(srv):
    body = "# T\n## Setup\nA\n## Setup Notes\nB\n"
    _fn(srv.update_knowledge_file)("s.md", body)
    read = _fn(srv.read_knowledge_file)
    sec = read("s.md", section="Setup")
    assert sec.startswith("## Setup")
    assert "A" in sec and "Setup Notes" not in sec


def test_read_section_substring_fallback(srv):
    _fn(srv.update_knowledge_file)("s.md", "# T\n## Installation Steps\nX\n")
    out = _fn(srv.read_knowledge_file)("s.md", section="Installation")
    assert "## Installation Steps" in out and "X" in out


def test_read_section_not_found(srv):
    _fn(srv.update_knowledge_file)("s.md", "# T\n## A\nx\n")
    assert "not found" in _fn(srv.read_knowledge_file)("s.md", section="Nope")


# ---- append -------------------------------------------------------------------

def test_append(srv):
    _fn(srv.update_knowledge_file)("a.md", "# A\nline1\n")
    out = _fn(srv.append_to_knowledge_file)("a.md", "line2")
    assert "Appended" in out
    assert "line2" in _fn(srv.read_knowledge_file)("a.md")


def test_append_missing_file(srv):
    assert "does not exist" in _fn(srv.append_to_knowledge_file)("nope.md", "x")


def test_append_separator_when_no_trailing_newline(srv):
    # Existing content without a trailing newline => separator is "\n\n" so the
    # appended block starts on its own line with a blank line before it.
    _fn(srv.update_knowledge_file)("a.md", "no-newline-end")
    _fn(srv.append_to_knowledge_file)("a.md", "added")
    content = _fn(srv.read_knowledge_file)("a.md")
    assert content == "no-newline-end\n\nadded"


def test_append_separator_when_trailing_newline(srv):
    # Existing content already ends with "\n" => separator is "\n", so together
    # with the existing newline there is one blank line before the appended block.
    _fn(srv.update_knowledge_file)("a.md", "ends-with-newline\n")
    _fn(srv.append_to_knowledge_file)("a.md", "added")
    content = _fn(srv.read_knowledge_file)("a.md")
    assert content == "ends-with-newline\n\nadded"


# ---- replace_knowledge_section ------------------------------------------------

def test_replace_section_happy(srv):
    _fn(srv.update_knowledge_file)("r.md", "# T\n## S1\nold\n## S2\nkeep\n")
    out = _fn(srv.replace_knowledge_section)("r.md", "S1", "new")
    assert "Replaced" in out
    content = _fn(srv.read_knowledge_file)("r.md")
    assert "new" in content and "keep" in content and "old" not in content


@pytest.mark.parametrize("opening_fence", ["```text", "~~~~"])
def test_replace_section_refuses_fence_covering_next_heading(srv, opening_fence):
    update = _fn(srv.update_knowledge_file)
    read = _fn(srv.read_knowledge_file)
    replace = _fn(srv.replace_knowledge_section)
    prefix = "# Title\n\n" + "Earlier content.\n" * 30
    tail = "## End\n\nKeep this section.\n"
    doc = f"{prefix}\n## Setup\n\nOld setup.\n\n{tail}"
    update("r.md", doc)

    result = replace("r.md", "Setup", f"{opening_fence}\nExample")

    assert "Error:" in result and "code fence" in result
    assert read("r.md") == doc
    assert not list(srv.BACKUP_DIR.iterdir())
    assert read("r.md", section="End") == tail.rstrip()
    assert "Replaced" in replace("r.md", "Setup", "New setup.")
    assert read("r.md") == f"{prefix}\n## Setup\n\nNew setup.\n\n{tail}"


@pytest.mark.parametrize(("body", "tail"), [
    ("```text\n## Example\n```", "## End\n\nKeep this section.\n"),
    ("- Item\n  ```text\n  ## Example", "## End\n\nKeep this section.\n"),
    ("```text\n## Example", ""),
])
def test_replace_section_accepts_fence_confined_to_section(srv, body, tail):
    update = _fn(srv.update_knowledge_file)
    read = _fn(srv.read_knowledge_file)
    replace = _fn(srv.replace_knowledge_section)
    prefix = "# Title\n\n" + "Earlier content.\n" * 30
    update("r.md", f"{prefix}\n## Setup\n\nOld setup.\n\n{tail}")

    assert "Replaced" in replace("r.md", "Setup", body)
    assert read("r.md") == f"{prefix}\n## Setup\n\n{body}\n\n{tail}"
    assert read("r.md", section="Setup") == f"## Setup\n\n{body}"


def test_section_source_skips_parsing_without_fence_markers(srv, monkeypatch):
    def unexpected_parse(*args, **kwargs):
        pytest.fail("Markdown parser called without a possible fence marker")

    monkeypatch.setattr(srv._MARKDOWN, "parse", unexpected_parse)
    content = "## Setup\n\nA ``code span``, ~~strikethrough~~, and [link](https://example.com)."
    assert srv._section_source(content) == content


def test_section_source_skips_inline_parsing_with_fences(srv, monkeypatch):
    def unexpected_parse(*args, **kwargs):
        pytest.fail("Inline parser called while finding fence boundaries")

    monkeypatch.setattr(srv._MARKDOWN.inline, "parse", unexpected_parse)
    content = "## Setup\n\n[link](https://example.com)\n\n```\n## Hidden\n```\n"
    assert srv._section_source(content) == content.replace("## Hidden", "\0# Hidden")


@pytest.mark.parametrize("fenced_example", [
    "```sh\n# install deps\n```",
    "   ~~~~markdown\n~~~\n## Setup\n```\n## Example\n   ~~~~",
    "  ````markdown\n```sh\n# install deps\n```\n  `````",
])
def test_read_and_replace_section_ignore_fenced_boundaries(srv, fenced_example):
    update = _fn(srv.update_knowledge_file)
    read = _fn(srv.read_knowledge_file)
    replace = _fn(srv.replace_knowledge_section)
    tail = "## End\n\n" + "Keep this content.\n" * 10
    original_section = f"## Setup\n\n{fenced_example}\n\nAfter code."
    update("r.md", f"# Title\n\n{original_section}\n\n{tail}")

    assert read("r.md", section="Setup") == original_section
    assert "Replaced" in replace("r.md", "Setup", "new")
    assert read("r.md") == f"# Title\n\n## Setup\n\nnew\n\n{tail}"


def test_fenced_headings_are_excluded_from_lookup_and_suggestions(srv):
    update = _fn(srv.update_knowledge_file)
    read = _fn(srv.read_knowledge_file)
    replace = _fn(srv.replace_knowledge_section)
    doc = "# Title\n\n```markdown\n## Setup\n## Example\n```\n\n## Setup Notes\n\nreal\n"
    update("r.md", doc)

    assert read("r.md", section="Setup") == "## Setup Notes\n\nreal"
    assert "not found" in read("r.md", section="Example")
    assert replace("r.md", "Example", "new") == "Section 'Example' not found in r.md."
    assert read("r.md") == doc


def test_unclosed_list_fence_ends_at_container_boundary(srv):
    update = _fn(srv.update_knowledge_file)
    read = _fn(srv.read_knowledge_file)
    replace = _fn(srv.replace_knowledge_section)
    section = "## Setup\n\n- item\n  ```sh\n  # install deps"
    tail = "## End\n\nKeep this content and its heading.\n"
    update("r.md", f"# Title\n\n{section}\n\n{tail}")

    assert read("r.md", section="Setup") == section
    assert "Replaced" in replace("r.md", "Setup", "new")
    assert read("r.md") == f"# Title\n\n## Setup\n\nnew\n\n{tail}"


def test_replace_section_refuses_h1(srv):
    _fn(srv.update_knowledge_file)("r.md", "# Title\nbody\n")
    assert "h1" in _fn(srv.replace_knowledge_section)("r.md", "Title", "x")


def test_replace_section_refuses_80pct(srv):
    # One tiny h1 then a huge h2 section => the h2 body is >80% of the file.
    big = "# T\n## Big\n" + ("x\n" * 5000)
    _fn(srv.update_knowledge_file)("r.md", big)
    out = _fn(srv.replace_knowledge_section)("r.md", "Big", "small")
    assert "spans" in out and "%" in out


def test_replace_section_missing(srv):
    _fn(srv.update_knowledge_file)("r.md", "# T\n## A\nx\n")
    assert "not found" in _fn(srv.replace_knowledge_section)("r.md", "Zzz", "x")


DOC = "# T\n\n## S1\n\nold\n\n## S2\n\nkeep\n"


def test_replace_section_exact_layout(srv):
    # Heading, one blank line, body, one blank line, next heading.
    _fn(srv.update_knowledge_file)("r.md", DOC)
    _fn(srv.replace_knowledge_section)("r.md", "S1", "new")
    assert _fn(srv.read_knowledge_file)("r.md") == "# T\n\n## S1\n\nnew\n\n## S2\n\nkeep\n"


def test_replace_section_repeated_is_stable(srv):
    # Regression (#2): the heading regex ended in `\s*$`, which also matched the
    # newlines after the heading, so every replace added one blank line.
    _fn(srv.update_knowledge_file)("r.md", DOC)
    replace, read = _fn(srv.replace_knowledge_section), _fn(srv.read_knowledge_file)
    replace("r.md", "S1", "new")
    first = read("r.md")
    for _ in range(5):
        replace("r.md", "S1", "new")
    assert read("r.md") == first


def test_replace_last_section_repeated_is_stable(srv):
    # The last section has no next heading; it must not grow either.
    _fn(srv.update_knowledge_file)("r.md", "# T\n\n## A\n\n" + "a\n" * 20 + "\n## Last\n\nold\n")
    replace, read = _fn(srv.replace_knowledge_section), _fn(srv.read_knowledge_file)
    replace("r.md", "Last", "new")
    first = read("r.md")
    for _ in range(3):
        replace("r.md", "Last", "new")
    assert read("r.md") == first
    assert first.endswith("## Last\n\nnew\n\n")


def test_replace_section_collapses_existing_blank_lines(srv):
    # Files padded by the old bug are normalized on the next replace.
    _fn(srv.update_knowledge_file)("r.md", "# T\n\n## S1\n\n\n\n\n\n\nold\n\n## S2\n\nkeep\n")
    _fn(srv.replace_knowledge_section)("r.md", "S1", "new")
    assert _fn(srv.read_knowledge_file)("r.md") == "# T\n\n## S1\n\nnew\n\n## S2\n\nkeep\n"


def test_replace_section_does_not_match_across_lines(srv):
    # With `\s+`, "##" alone on a line followed by "S1" could be taken as "## S1".
    _fn(srv.update_knowledge_file)("r.md", "# T\n\n##\nS1\n\n## S2\n\nkeep\n")
    assert "not found" in _fn(srv.replace_knowledge_section)("r.md", "S1", "x")


def test_replace_section_hash_prefixed_argument_explains(srv):
    # (#2) "## S1" is not accepted, but the error says what to pass instead.
    _fn(srv.update_knowledge_file)("r.md", DOC)
    out = _fn(srv.replace_knowledge_section)("r.md", "## S1", "new")
    assert "not found" in out
    assert "without the leading '#'" in out and "'## S1'" in out
    assert _fn(srv.read_knowledge_file)("r.md") == DOC


def test_replace_section_refuses_duplicate_headings(srv):
    # The same subsection name under two parents: replacing "the first one" silently
    # overwrote the wrong customer's section. Now nothing is written.
    doc = "# C\n\n## Acme\n\n### Tickets\n\nacme-1\n\n## Globex\n\n### Tickets\n\nglobex-1\n"
    _fn(srv.update_knowledge_file)("r.md", doc)
    out = _fn(srv.replace_knowledge_section)("r.md", "Tickets", "new")
    assert "refusing" in out and "2 headings" in out and "lines 5, 11" in out
    assert _fn(srv.read_knowledge_file)("r.md") == doc


def test_replace_section_refuses_duplicates_at_different_levels(srv):
    _fn(srv.update_knowledge_file)("r.md", "# T\n\n## Notes\n\na\n\n### Notes\n\nb\n\n## End\n\ne\n")
    assert "2 headings" in _fn(srv.replace_knowledge_section)("r.md", "Notes", "x")


def test_replace_section_drops_repeated_heading_from_new_content(srv):
    # Passing the heading inside new_content used to leave it twice in the file, and
    # read(section=...) then returned the empty first copy.
    _fn(srv.update_knowledge_file)("r.md", DOC)
    replace, read = _fn(srv.replace_knowledge_section), _fn(srv.read_knowledge_file)
    replace("r.md", "S1", "## S1\n\nnew")
    assert read("r.md") == "# T\n\n## S1\n\nnew\n\n## S2\n\nkeep\n"
    assert read("r.md", section="S1") == "## S1\n\nnew"
    replace("r.md", "S1", "## S1\n\nnew")
    assert read("r.md") == "# T\n\n## S1\n\nnew\n\n## S2\n\nkeep\n"


def test_replace_section_keeps_other_heading_at_start_of_new_content(srv):
    # Only a copy of the SAME heading is dropped; a subsection heading is content.
    _fn(srv.update_knowledge_file)("r.md", DOC)
    _fn(srv.replace_knowledge_section)("r.md", "S1", "### Sub\n\nx")
    assert _fn(srv.read_knowledge_file)("r.md") == "# T\n\n## S1\n\n### Sub\n\nx\n\n## S2\n\nkeep\n"


def test_replace_section_drops_repeated_heading_with_crlf_or_other_case(srv):
    # A near-copy (CRLF line endings, different casing, trailing spaces) used to be
    # kept, leaving the heading twice and the section locked by the duplicate check.
    replace, read = _fn(srv.replace_knowledge_section), _fn(srv.read_knowledge_file)
    for new_content in ("## S1\r\n\r\nnew", "## s1  \n\nnew", "##  S1\r\nnew"):
        _fn(srv.update_knowledge_file)("r.md", DOC)
        assert "Replaced" in replace("r.md", "S1", new_content)
        assert read("r.md") == "# T\n\n## S1\n\nnew\n\n## S2\n\nkeep\n"
        assert "Replaced" in replace("r.md", "S1", "again")


def test_replace_section_keeps_same_named_subsection_heading(srv):
    # The drop compares the heading level: `### S1` under `## S1` is a subsection.
    _fn(srv.update_knowledge_file)("r.md", DOC)
    _fn(srv.replace_knowledge_section)("r.md", "S1", "### S1\n\nsub detail")
    assert _fn(srv.read_knowledge_file)("r.md") == (
        "# T\n\n## S1\n\n### S1\n\nsub detail\n\n## S2\n\nkeep\n"
    )


def test_replace_section_not_found_lists_near_matches(srv):
    _fn(srv.update_knowledge_file)(
        "r.md", "# T\n\n## Status (2026)\n\nx\n\n### old status\n\ny\n\n## Other\n\nz\n"
    )
    out = _fn(srv.replace_knowledge_section)("r.md", "Status", "new")
    assert "'## Status (2026)'" in out and "'### old status'" in out
    assert "Other" not in out and "without the leading" not in out


def test_replace_section_not_found_without_near_matches(srv):
    _fn(srv.update_knowledge_file)("r.md", DOC)
    out = _fn(srv.replace_knowledge_section)("r.md", "Zzz", "x")
    assert "not found" in out and "Headings containing" not in out


# ---- search -------------------------------------------------------------------

def test_search_finds_matches(srv):
    _fn(srv.update_knowledge_file)("one.md", "# One\napple pie\n")
    _fn(srv.update_knowledge_file)("two.md", "# Two\nbanana split\n")
    out = _fn(srv.search_knowledge)("apple")
    assert "one.md" in out and "two.md" not in out


def test_search_invalid_regex(srv):
    _fn(srv.update_knowledge_file)("one.md", "# One\n")
    assert "Invalid regex" in _fn(srv.search_knowledge)("[unclosed")


def test_search_no_matches(srv):
    _fn(srv.update_knowledge_file)("one.md", "# One\n")
    assert "No matches" in _fn(srv.search_knowledge)("zzznotthere")


# ---- backups + restore + delete ----------------------------------------------

def test_update_creates_backup_on_overwrite(srv):
    _fn(srv.update_knowledge_file)("b.md", "v1")
    _fn(srv.update_knowledge_file)("b.md", "v2")
    out = _fn(srv.list_backups)("b.md")
    assert "b_" in out  # a timestamped backup exists


def test_backup_rotation_keeps_five(srv):
    # Microsecond-stamped backups stay distinct even for rapid successive writes,
    # so 8 overwrites leave exactly MAX_BACKUPS_PER_FILE (5) after pruning.
    for i in range(8):
        _fn(srv.update_knowledge_file)("b.md", "v" + str(i))
    kept = list((srv.BACKUP_DIR).glob("b_*.md"))
    assert len(kept) == srv.MAX_BACKUPS_PER_FILE == 5


def test_delete_backs_up_then_removes(srv):
    _fn(srv.update_knowledge_file)("d.md", "data")
    out = _fn(srv.delete_knowledge_file)("d.md")
    assert "Deleted" in out
    assert not (srv.KNOWLEDGE_DIR / "d.md").exists()
    assert "d_" in _fn(srv.list_backups)("d.md")


def test_rapid_writes_produce_distinct_backups(srv):
    # Regression: second-resolution timestamps collapsed rapid writes onto one
    # backup name. Microsecond precision keeps them distinct.
    _fn(srv.update_knowledge_file)("b.md", "v0")
    for i in range(1, 4):
        _fn(srv.update_knowledge_file)("b.md", "v" + str(i))
    kept = list((srv.BACKUP_DIR).glob("b_*.md"))
    assert len(kept) == 3  # three overwrites of an existing file => three backups


def test_restore_backup_reverts_content(srv):
    # The core recovery guarantee: restoring a backup brings the OLD content back,
    # not just a "Restored" string.
    _fn(srv.update_knowledge_file)("c.md", "original")
    _fn(srv.update_knowledge_file)("c.md", "changed")  # backs up 'original'
    backups = sorted((srv.BACKUP_DIR).glob("c_*.md"))
    assert backups, "expected a backup of the original"
    out = _fn(srv.restore_backup)(backups[-1].name)
    assert "Restored" in out
    assert _fn(srv.read_knowledge_file)("c.md") == "original"


def test_restore_backup_to_explicit_target(srv):
    _fn(srv.update_knowledge_file)("src.md", "payload")
    _fn(srv.update_knowledge_file)("src.md", "payload2")  # make a backup of 'payload'
    backups = sorted((srv.BACKUP_DIR).glob("src_*.md"))
    out = _fn(srv.restore_backup)(backups[-1].name, "restored-copy.md")
    assert "Restored" in out and "restored-copy.md" in out
    assert _fn(srv.read_knowledge_file)("restored-copy.md") == "payload"


def test_restore_backup_not_found(srv):
    out = _fn(srv.restore_backup)("does-not-exist_20260101_120000_000000.md")
    assert "Backup not found" in out


def test_list_backups_all(srv):
    _fn(srv.update_knowledge_file)("x.md", "1")
    _fn(srv.update_knowledge_file)("x.md", "2")  # 1 backup
    _fn(srv.update_knowledge_file)("y.md", "1")
    _fn(srv.update_knowledge_file)("y.md", "2")  # 1 backup
    out = _fn(srv.list_backups)()  # no filter => all backups
    assert "x_" in out and "y_" in out


def test_list_backups_empty(srv):
    assert "No backups" in _fn(srv.list_backups)()


def test_list_backups_rejects_bad_filter(srv):
    assert "not a valid" in _fn(srv.list_backups)("../x")
