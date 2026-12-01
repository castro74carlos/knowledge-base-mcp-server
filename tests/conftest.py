"""Pytest configuration for the Knowledge Base MCP server tests.

- Adds the repo root to sys.path so `import server` works from tests/.
- Sets a throwaway KNOWLEDGE_DIR BEFORE anything imports server, so importing
  the module never touches a real knowledge base. Individual tests override
  KNOWLEDGE_DIR to a per-test tmp_path and reload the module (see test_unit.py).
"""
import os
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

# Guard: if a KNOWLEDGE_DIR is already set in the environment, don't let tests
# scribble in it — point at a temp dir for the import-time default.
os.environ["KNOWLEDGE_DIR"] = tempfile.mkdtemp(prefix="kb-test-import-")
