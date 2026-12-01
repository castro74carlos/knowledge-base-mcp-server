"""End-to-end tests: spawn server.py as a real subprocess over MCP stdio and
drive it through an actual fastmcp Client (initialize handshake + tool calls).

This exercises the full path a real IDE uses — the schema FastMCP advertises,
argument validation, and the stdio transport — not just the Python functions.

Run: pytest -q tests/test_e2e.py   (inside the venv)
"""
import sys
from pathlib import Path

import pytest

from fastmcp import Client
from fastmcp.client.transports import PythonStdioTransport

REPO_ROOT = Path(__file__).resolve().parent.parent
SERVER = REPO_ROOT / "server.py"


def _client(kb_dir: Path) -> Client:
    transport = PythonStdioTransport(
        script_path=str(SERVER),
        env={"KNOWLEDGE_DIR": str(kb_dir), "FASTMCP_LOG_LEVEL": "ERROR"},
        python_cmd=sys.executable,  # the venv's python (pytest runs under it)
    )
    return Client(transport)


def _text(result):
    """Extract text payload from a CallToolResult across fastmcp return shapes."""
    content = getattr(result, "content", result)
    if isinstance(content, list) and content:
        return getattr(content[0], "text", str(content[0]))
    return str(content)


@pytest.mark.anyio
async def test_initialize_and_list_tools(tmp_path):
    async with _client(tmp_path) as client:
        tools = await client.list_tools()
        names = {t.name for t in tools}
        assert {
            "list_knowledge_files", "read_knowledge_file", "update_knowledge_file",
            "append_to_knowledge_file", "replace_knowledge_section", "search_knowledge",
            "delete_knowledge_file", "list_backups", "restore_backup",
        } <= names


@pytest.mark.anyio
async def test_create_read_search_roundtrip(tmp_path):
    async with _client(tmp_path) as client:
        r = await client.call_tool("update_knowledge_file",
                                   {"filename": "e2e.md", "content": "# E2E\nhello world\n"})
        assert "Created" in _text(r)

        r = await client.call_tool("read_knowledge_file", {"filename": "e2e.md"})
        assert "hello world" in _text(r)

        r = await client.call_tool("search_knowledge", {"query": "hello"})
        assert "e2e.md" in _text(r)


@pytest.mark.anyio
async def test_read_with_no_section_arg_works(tmp_path):
    # Regression: the Optional[str]=None hint must let a no-section call validate.
    async with _client(tmp_path) as client:
        await client.call_tool("update_knowledge_file",
                               {"filename": "n.md", "content": "# N\nbody\n"})
        r = await client.call_tool("read_knowledge_file", {"filename": "n.md"})
        assert "body" in _text(r)


@pytest.mark.anyio
async def test_replace_section_over_stdio_is_stable(tmp_path):
    # (#2) Repeated replaces over real MCP calls leave the file byte-identical.
    expected = "# R\n\n## Status\n\nnew\n\n## Next\n\nkeep\n"
    async with _client(tmp_path) as client:
        await client.call_tool("update_knowledge_file", {
            "filename": "r.md", "content": "# R\n\n## Status\n\nold\n\n## Next\n\nkeep\n"})
        for _ in range(3):
            r = await client.call_tool("replace_knowledge_section", {
                "filename": "r.md", "section_heading": "Status", "new_content": "new"})
            assert "Replaced" in _text(r)
        assert (tmp_path / "r.md").read_text(encoding="utf-8") == expected


@pytest.mark.anyio
async def test_path_traversal_rejected(tmp_path):
    # Contract: tools RETURN an error string (they do not raise), so the client
    # receives the message as normal tool output. If a tool is ever changed to
    # raise instead, this assertion — and the error-string UX — must change too.
    async with _client(tmp_path) as client:
        r = await client.call_tool("read_knowledge_file", {"filename": "../../etc/hosts"})
        assert "not a valid filename" in _text(r)


@pytest.mark.anyio
async def test_non_md_filename_rejected(tmp_path):
    async with _client(tmp_path) as client:
        r = await client.call_tool("update_knowledge_file",
                                   {"filename": "notes", "content": "x"})
        assert "not a valid filename" in _text(r)


@pytest.mark.anyio
async def test_empty_list_message_names_configured_dir(tmp_path):
    async with _client(tmp_path) as client:
        r = await client.call_tool("list_knowledge_files", {})
        assert str(tmp_path) in _text(r)
