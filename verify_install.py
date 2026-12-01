#!/usr/bin/env python3
"""Post-install verification for the Knowledge Base MCP server.

Runs AFTER you build the venv and (optionally) wire up the MCP config. It boots
server.py as a real MCP subprocess over stdio, lists its tools, and round-trips a
temp file in an isolated throwaway KNOWLEDGE_DIR — so it never touches your real
knowledge base. Exits 0 on success, non-zero on failure, and prints a readable
report. Safe to run in CI or by an agent immediately after `uv pip install`.

Usage (from the repo root, inside the venv):
    .venv/bin/python verify_install.py
"""
import asyncio
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
SERVER = REPO_ROOT / "server.py"

EXPECTED_TOOLS = {
    "list_knowledge_files", "read_knowledge_file", "update_knowledge_file",
    "append_to_knowledge_file", "replace_knowledge_section", "search_knowledge",
    "delete_knowledge_file", "list_backups", "restore_backup",
}


def _text(result):
    content = getattr(result, "content", result)
    if isinstance(content, list) and content:
        return getattr(content[0], "text", str(content[0]))
    return str(content)


async def _run() -> list[str]:
    try:
        from fastmcp import Client
        from fastmcp.client.transports import PythonStdioTransport
    except Exception as e:  # pragma: no cover
        return [f"FAIL: cannot import fastmcp ({e}). Did you install into the venv?"]

    if not SERVER.exists():
        return [f"FAIL: server.py not found at {SERVER}"]

    failures: list[str] = []
    with tempfile.TemporaryDirectory(prefix="kb-verify-") as tmp:
        transport = PythonStdioTransport(
            script_path=str(SERVER),
            env={"KNOWLEDGE_DIR": tmp, "FASTMCP_LOG_LEVEL": "ERROR"},
            python_cmd=sys.executable,
        )
        try:
            async with Client(transport) as client:
                # 1. handshake + tool surface
                tools = {t.name for t in await client.list_tools()}
                missing = EXPECTED_TOOLS - tools
                if missing:
                    failures.append(f"FAIL: missing tools: {sorted(missing)}")
                else:
                    print(f"  ok  server booted; {len(tools)} tools advertised")

                # 2. create + read round-trip
                await client.call_tool("update_knowledge_file",
                                       {"filename": "verify.md", "content": "# Verify\nok\n"})
                r = await client.call_tool("read_knowledge_file", {"filename": "verify.md"})
                if "ok" not in _text(r):
                    failures.append("FAIL: create/read round-trip did not return written content")
                else:
                    print("  ok  create + read round-trip")

                # 3. safety guard reachable
                r = await client.call_tool("read_knowledge_file", {"filename": "../../etc/hosts"})
                if "not a valid filename" not in _text(r):
                    failures.append("FAIL: path-traversal guard did not reject '../../etc/hosts'")
                else:
                    print("  ok  path-traversal guard active")

                # 4. empty-dir message names the configured dir
                await client.call_tool("delete_knowledge_file", {"filename": "verify.md"})
                r = await client.call_tool("list_knowledge_files", {})
                if tmp not in _text(r):
                    failures.append("FAIL: list message does not name the configured KNOWLEDGE_DIR")
                else:
                    print("  ok  KNOWLEDGE_DIR wired through correctly")
        except Exception as e:
            failures.append(f"FAIL: server did not run cleanly over stdio: {e!r}")
    return failures


def main() -> int:
    print("Verifying Knowledge Base MCP server install...")
    failures = asyncio.run(_run())
    if failures:
        print("\n".join(failures))
        print("\nVERIFY FAILED")
        return 1
    print("\nVERIFY OK — the server installs, boots, and its tools work.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
