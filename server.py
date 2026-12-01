"""
Knowledge Base MCP Server

A local MCP server that provides read/write access to markdown knowledge base files.
Designed to be used across all workspaces, worktrees, and MCP-compatible IDEs.

Safety features:
- Rejects filenames that escape the knowledge directory (no '/', '\\', '..', absolute paths)
- Automatic backups before destructive writes (overwrite, section replace, delete)
- Refuses to replace h1 headings (prevents accidental full-file overwrite)
- Refuses to replace sections spanning >80% of file content
- Keeps 5 most recent backups per file, auto-pruned
- list_backups and restore_backup tools for recovery
"""

import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastmcp import FastMCP
from markdown_it import MarkdownIt

# Knowledge files location. Override per-user/per-machine with the KNOWLEDGE_DIR
# environment variable (set it in your MCP config's "env" block); otherwise falls
# back to ~/Documents/projects/knowledge. The directory is created if it doesn't exist.
KNOWLEDGE_DIR = Path(
    os.environ.get("KNOWLEDGE_DIR", Path.home() / "Documents" / "projects" / "knowledge")
).expanduser()
KNOWLEDGE_DIR.mkdir(parents=True, exist_ok=True)

BACKUP_DIR = KNOWLEDGE_DIR / ".backups"
BACKUP_DIR.mkdir(parents=True, exist_ok=True)
MAX_BACKUPS_PER_FILE = 5
_MARKDOWN = MarkdownIt("commonmark").disable("inline")


def _section_source(content: str) -> str:
    """Hide heading markers inside fenced blocks while preserving source offsets."""
    # Inspect the whole source because fences can start inside lists or quotes.
    if "```" not in content and "~~~" not in content:
        return content

    lines = content.split("\n")
    for token in _MARKDOWN.parse(content):
        if token.type == "fence":
            start, end = token.map
            for index in range(start, end):
                if lines[index].startswith("#"):
                    lines[index] = "\0" + lines[index][1:]
    return "\n".join(lines)


def _safe_name(filename: str) -> Optional[str]:
    """Return an error string if `filename` is not a safe bare `.md` name within KNOWLEDGE_DIR.

    Rejects path separators, parent refs, absolute paths, and non-`.md` names so a tool
    call cannot read or write outside KNOWLEDGE_DIR (e.g. '../../.ssh/id_rsa') or create
    files the glob-based tools would never surface. Returns None when the name is safe.
    """
    err = (
        "Error: '" + str(filename) + "' is not a valid filename. "
        "Use a bare '.md' file name (no '/', '\\', or '..') — files live directly in the knowledge directory."
    )
    if not filename or filename in (".", ".."):
        return err
    if filename != Path(filename).name:
        return err
    if os.sep in filename or (os.altsep and os.altsep in filename):
        return err
    if not filename.endswith(".md"):
        return err
    # Defense in depth: the resolved target must stay inside KNOWLEDGE_DIR.
    try:
        resolved = (KNOWLEDGE_DIR / filename).resolve()
        resolved.relative_to(KNOWLEDGE_DIR.resolve())
    except (ValueError, OSError):
        return err
    return None


def _create_backup(path: Path) -> str:
    if not path.exists():
        return ""
    # Microsecond precision so rapid successive writes to the same file do not
    # collapse onto one backup filename (second-resolution would overwrite).
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_name = path.stem + "_" + timestamp + path.suffix
    backup_path = BACKUP_DIR / backup_name
    shutil.copy2(path, backup_path)
    existing = sorted(
        BACKUP_DIR.glob(path.stem + "_*" + path.suffix),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old_backup in existing[MAX_BACKUPS_PER_FILE:]:
        old_backup.unlink()
    return str(backup_path)

mcp = FastMCP(
    "knowledge-base",
    instructions=(
        "Knowledge base for persistent, cross-workspace reference documents. "
        "Use list_knowledge_files to discover available docs, read_knowledge_file to load one, "
        "update_knowledge_file to modify content, and search_knowledge to find information across all files."
    ),
)


@mcp.tool()
def list_knowledge_files() -> str:
    """List all knowledge base files with their sizes and last-modified dates."""
    files = sorted(KNOWLEDGE_DIR.glob("*.md"))
    if not files:
        return "No knowledge base files found in " + str(KNOWLEDGE_DIR)

    lines = ["# Knowledge Base Files", ""]
    for f in files:
        stat = f.stat()
        modified = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M")
        size_kb = stat.st_size / 1024
        lines.append(f"- **{f.name}** ({size_kb:.1f} KB, modified {modified})")

    return "\n".join(lines)


@mcp.tool()
def read_knowledge_file(filename: str, section: Optional[str] = None) -> str:
    """Read a knowledge base file. Optionally extract a specific section by heading.

    Section matching tries an EXACT heading first (the whole heading text equals
    `section`, case-insensitive); if nothing matches exactly, it falls back to the
    first heading that CONTAINS `section` (case-insensitive substring). So an exact
    heading always wins over a prefix-overlapping one — e.g. section="Setup" returns
    "## Setup", not "## Setup Notes", even if the latter appears first.

    Args:
        filename: The markdown filename (e.g. 'gpuaas-zuora-billing.md')
        section: Optional heading text to extract (returns that section and its content
                 until the next same-or-higher-level heading)
    """
    bad = _safe_name(filename)
    if bad:
        return bad
    path = KNOWLEDGE_DIR / filename
    if not path.exists():
        available = [f.name for f in KNOWLEDGE_DIR.glob("*.md")]
        return "File not found: " + filename + "\nAvailable files: " + (", ".join(available) or "none")

    content = path.read_text(encoding="utf-8")

    if not section:
        return content

    source = _section_source(content)
    # Exact heading first (whole heading equals `section`), then substring fallback.
    exact = re.compile(
        r"^(#{1,6})\s+" + re.escape(section) + r"\s*$", re.MULTILINE | re.IGNORECASE
    )
    match = exact.search(source)
    if not match:
        substr = re.compile(
            r"^(#{1,6})\s+.*" + re.escape(section) + r".*$", re.MULTILINE | re.IGNORECASE
        )
        match = substr.search(source)
    if not match:
        return "Section '" + section + "' not found in " + filename

    heading_level = len(match.group(1))
    start = match.start()

    next_heading = re.compile(
        r"^#{1," + str(heading_level) + r"}\s+", re.MULTILINE
    )
    next_match = next_heading.search(source, match.end())
    end = next_match.start() if next_match else len(content)

    return content[start:end].rstrip()


@mcp.tool()
def update_knowledge_file(filename: str, content: str) -> str:
    """Write or overwrite a knowledge base file with the provided content.

    Args:
        filename: The markdown filename (e.g. 'gpuaas-zuora-billing.md')
        content: The full markdown content to write
    """
    bad = _safe_name(filename)
    if bad:
        return bad

    path = KNOWLEDGE_DIR / filename
    existed = path.exists()
    if existed:
        _create_backup(path)
    path.write_text(content, encoding="utf-8")

    action = "Updated" if existed else "Created"
    size_kb = path.stat().st_size / 1024
    return action + " " + filename + " (" + f"{size_kb:.1f}" + " KB)"


@mcp.tool()
def append_to_knowledge_file(filename: str, content: str) -> str:
    """Append content to an existing knowledge base file.

    Args:
        filename: The markdown filename (e.g. 'gpuaas-zuora-billing.md')
        content: The markdown content to append (will be preceded by a newline)
    """
    bad = _safe_name(filename)
    if bad:
        return bad
    path = KNOWLEDGE_DIR / filename
    if not path.exists():
        return "Error: " + filename + " does not exist. Use update_knowledge_file to create it."

    existing = path.read_text(encoding="utf-8")
    separator = "\n" if existing.endswith("\n") else "\n\n"
    path.write_text(existing + separator + content, encoding="utf-8")

    size_kb = path.stat().st_size / 1024
    return "Appended to " + filename + " (" + f"{size_kb:.1f}" + " KB total)"


@mcp.tool()
def replace_knowledge_section(filename: str, section_heading: str, new_content: str) -> str:
    """Replace a specific section in a knowledge base file, identified by its heading.

    The section includes everything from the heading until the next heading at the same
    or higher level. The heading itself is preserved; only the body is replaced.
    A replacement that would put the next section heading inside a code fence is refused.

    Args:
        filename: The markdown filename
        section_heading: The exact heading text, without the # prefix ("Status" for
            "## Status"). If no heading matches, the error lists headings that
            contain the text. If several headings match, nothing is changed and the
            error lists their line numbers.
        new_content: New body content for that section (the heading is kept
            automatically; a copy of the same heading on its first line is dropped)
    """
    bad = _safe_name(filename)
    if bad:
        return bad
    path = KNOWLEDGE_DIR / filename
    if not path.exists():
        return "Error: " + filename + " does not exist."

    content = path.read_text(encoding="utf-8")
    source = _section_source(content)

    # Only spaces/tabs around the heading text: `\s` also matches newlines, so the
    # match swallowed the blank lines after the heading and every replace added one.
    pattern = re.compile(
        r"^(#{1,6})[ \t]+" + re.escape(section_heading) + r"[ \t]*$", re.MULTILINE
    )
    matches = list(pattern.finditer(source))
    if not matches:
        msg = "Section '" + section_heading + "' not found in " + filename + "."
        if section_heading.lstrip().startswith("#"):
            msg += " Pass the heading text without the leading '#' characters."
        text = section_heading.strip().lstrip("#").strip().lower()
        near = [
            m.group(0).strip()
            for m in re.finditer(r"^#{2,6}[ \t]+.+$", source, re.MULTILINE)
            if text and text in m.group(0).lstrip("#").lower()
        ]
        if near:
            msg += " Headings containing it: " + "; ".join("'" + h + "'" for h in near[:5])
        return msg

    # Ambiguous heading: replacing the first match silently overwrote the wrong
    # section when a file repeated a subsection name under different parents.
    if len(matches) > 1:
        lines = ", ".join(str(content.count("\n", 0, m.start()) + 1) for m in matches)
        return (
            "Error: refusing to replace section '" + section_heading + "': "
            + str(len(matches)) + " headings in " + filename + " have that text (lines "
            + lines + "), so the target is ambiguous. Rename the headings so each is "
            "unique (e.g. prefix the parent name), or use update_knowledge_file."
        )

    match = matches[0]
    heading_level = len(match.group(1))
    if heading_level == 1:
        return (
            "Error: refusing to replace an h1 heading ('" + section_heading + "'). "
            "Replacing a top-level heading would overwrite the entire file body. "
            "Use update_knowledge_file for full rewrites, or target an h2+ heading."
        )
    heading_line = match.group(0)
    body_start = match.end()

    next_heading = re.compile(
        r"^#{1," + str(heading_level) + r"}\s+", re.MULTILINE
    )
    next_match = next_heading.search(source, body_start)
    body_end = next_match.start() if next_match else len(content)

    replaced_size = body_end - match.start()
    if replaced_size > len(content) * 0.8:
        return (
            "Error: refusing to replace section '" + section_heading + "' because it spans "
            + str(int(replaced_size / len(content) * 100)) + "% of the file. "
            "Use update_knowledge_file for full rewrites instead."
        )
    # The heading is kept, so a copy of it at the start of new_content would leave the
    # file with the heading twice (and read_knowledge_file would return the empty
    # first copy). Drop it. Match it loosely (CRLF line endings, trailing spaces, any
    # casing) so a near-copy is not written as a second heading, but only at the SAME
    # level: a `### Notes` subsection under `## Notes` is content and is kept.
    body = new_content.replace("\r\n", "\n").replace("\r", "\n").strip()
    first_line, _, rest = body.partition("\n")
    same_heading = re.compile(
        r"#{" + str(heading_level) + r"}[ \t]+" + re.escape(section_heading.strip())
        + r"[ \t]*",
        re.IGNORECASE,
    )
    if same_heading.fullmatch(first_line.strip()):
        body = rest.strip()

    before = content[:match.start()]
    after = content[body_end:]
    new_section = heading_line + "\n\n" + body + "\n\n"
    replacement = before + new_section + after
    if next_match and not next_heading.match(
        _section_source(replacement), len(before) + len(new_section)
    ):
        return (
            "Error: refusing to replace section '" + section_heading
            + "' because a code fence would cover the next section heading. "
            "Close the code fence before replacing the section."
        )

    _create_backup(path)
    path.write_text(replacement, encoding="utf-8")
    return "Replaced section '" + section_heading + "' in " + filename


@mcp.tool()
def search_knowledge(query: str, case_sensitive: bool = False) -> str:
    """Search across all knowledge base files for a text pattern (regex supported).

    Args:
        query: Text or regex pattern to search for
        case_sensitive: Whether the search is case-sensitive (default: False)
    """
    files = sorted(KNOWLEDGE_DIR.glob("*.md"))
    if not files:
        return "No knowledge base files to search."

    flags = 0 if case_sensitive else re.IGNORECASE
    try:
        pattern = re.compile(query, flags)
    except re.error as e:
        return "Invalid regex pattern: " + str(e)

    results = []
    for f in files:
        content = f.read_text(encoding="utf-8")
        lines = content.splitlines()
        matches = []
        for i, line in enumerate(lines, 1):
            if pattern.search(line):
                start = max(0, i - 2)
                end = min(len(lines), i + 1)
                context_lines = lines[start:end]
                matches.append("  L" + str(i) + ": " + "  |  ".join(context_lines))

        if matches:
            results.append("**" + f.name + "** (" + str(len(matches)) + " matches):")
            for m in matches[:20]:
                results.append(m)
            if len(matches) > 20:
                results.append("  ... and " + str(len(matches) - 20) + " more matches")
            results.append("")

    if not results:
        return "No matches for '" + query + "' across " + str(len(files)) + " files."

    return "\n".join(results)


@mcp.tool()
def delete_knowledge_file(filename: str) -> str:
    """Delete a knowledge base file.

    Args:
        filename: The markdown filename to delete
    """
    bad = _safe_name(filename)
    if bad:
        return bad
    path = KNOWLEDGE_DIR / filename
    if not path.exists():
        return "Error: " + filename + " does not exist."

    _create_backup(path)
    path.unlink()
    return "Deleted " + filename + " (backup saved)"



@mcp.tool()
def list_backups(filename: Optional[str] = None) -> str:
    """List available backups, optionally filtered to a specific file.

    Args:
        filename: Optional — filter backups for this file only
    """
    if filename and (filename != Path(filename).name or filename in (".", "..")):
        return (
            "Error: '" + str(filename) + "' is not a valid filename filter. "
            "Pass a bare file name (no '/', '\\', or '..')."
        )
    if filename:
        stem = Path(filename).stem
        backups = sorted(BACKUP_DIR.glob(stem + "_*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    else:
        backups = sorted(BACKUP_DIR.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not backups:
        return "No backups found."
    lines = ["# Available Backups", ""]
    for b in backups:
        stat = b.stat()
        modified = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        size_kb = stat.st_size / 1024
        lines.append("- **" + b.name + "** (" + f"{size_kb:.1f}" + " KB, " + modified + ")")
    return "\n".join(lines)


@mcp.tool()
def restore_backup(backup_filename: str, target_filename: Optional[str] = None) -> str:
    """Restore a knowledge file from a backup.

    Args:
        backup_filename: The backup filename (e.g. 'gpuaas-zuora-billing_20260806_152100.md')
        target_filename: Optional — restore to this filename. Defaults to original name.
    """
    bad = _safe_name(backup_filename)
    if bad:
        return bad
    if target_filename is not None:
        bad = _safe_name(target_filename)
        if bad:
            return bad
    backup_path = BACKUP_DIR / backup_filename
    if not backup_path.exists():
        available = [b.name for b in BACKUP_DIR.glob("*.md")]
        return "Backup not found: " + backup_filename + "\nAvailable: " + (", ".join(available) or "none")
    if target_filename:
        target_path = KNOWLEDGE_DIR / target_filename
    else:
        original_stem = re.sub(r"_\d{8}_\d{6}(?:_\d{1,6})?$", "", backup_path.stem)
        target_path = KNOWLEDGE_DIR / (original_stem + ".md")
    if target_path.exists():
        _create_backup(target_path)
    shutil.copy2(backup_path, target_path)
    size_kb = target_path.stat().st_size / 1024
    return "Restored " + target_path.name + " from " + backup_filename + " (" + f"{size_kb:.1f}" + " KB)"


if __name__ == "__main__":
    mcp.run()
