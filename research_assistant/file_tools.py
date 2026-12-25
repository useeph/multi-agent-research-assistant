"""Sandboxed local-file access for the `read_local_file` MCP tool.

All paths are resolved relative to a corpus root directory. Anything that
resolves outside that root (``..`` traversal, absolute paths, drive letters,
symlinks pointing elsewhere) is rejected.
"""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_CORPUS_DIR = Path(__file__).resolve().parent.parent / "corpus"
MAX_FILE_BYTES = 200_000
ALLOWED_SUFFIXES = {".md", ".txt", ".rst", ".csv", ".json"}


class SandboxError(ValueError):
    """Raised when a requested path is not allowed."""


def corpus_root() -> Path:
    return Path(os.environ.get("RA_CORPUS_DIR") or DEFAULT_CORPUS_DIR).resolve()


def resolve_in_sandbox(relative_path: str, root: Path | None = None) -> Path:
    """Resolve ``relative_path`` inside ``root`` or raise SandboxError."""
    root = (root or corpus_root()).resolve()
    if not relative_path or not relative_path.strip():
        raise SandboxError("Empty path.")
    if "\x00" in relative_path:
        raise SandboxError("Null byte in path.")
    candidate = Path(relative_path)
    # Reject absolute paths and Windows drive/UNC paths outright.
    if candidate.is_absolute() or candidate.drive or relative_path.startswith(("/", "\\")):
        raise SandboxError("Absolute paths are not allowed; use a path relative to corpus/.")
    resolved = (root / candidate).resolve()  # follows symlinks
    if not resolved.is_relative_to(root):
        raise SandboxError("Path escapes the corpus directory.")
    return resolved


def read_local_file(relative_path: str, root: Path | None = None) -> str:
    path = resolve_in_sandbox(relative_path, root)
    if not path.is_file():
        raise SandboxError(f"File not found in corpus: {relative_path}")
    if path.suffix.lower() not in ALLOWED_SUFFIXES:
        raise SandboxError(f"File type not allowed: {path.suffix}")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise SandboxError(f"File too large (> {MAX_FILE_BYTES} bytes).")
    return path.read_text(encoding="utf-8", errors="replace")


def list_corpus_files(root: Path | None = None) -> list[str]:
    root = (root or corpus_root()).resolve()
    if not root.is_dir():
        return []
    out = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix.lower() in ALLOWED_SUFFIXES:
            rp = p.resolve()
            if rp.is_relative_to(root):
                out.append(p.relative_to(root).as_posix())
    return out
