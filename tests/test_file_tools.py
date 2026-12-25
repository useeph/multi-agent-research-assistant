import os

import pytest

from research_assistant import file_tools
from research_assistant.file_tools import SandboxError, list_corpus_files, read_local_file


@pytest.fixture
def corpus(tmp_path):
    root = tmp_path / "corpus"
    (root / "sub").mkdir(parents=True)
    (root / "a.md").write_text("hello", encoding="utf-8")
    (root / "sub" / "b.txt").write_text("nested", encoding="utf-8")
    (root / "bad.exe").write_bytes(b"MZ")
    (tmp_path / "secret.txt").write_text("TOP SECRET", encoding="utf-8")
    return root


def test_reads_file_inside_corpus(corpus):
    assert read_local_file("a.md", corpus) == "hello"
    assert read_local_file("sub/b.txt", corpus) == "nested"
    assert read_local_file("sub/../a.md", corpus) == "hello"  # stays inside -> ok


@pytest.mark.parametrize("path", [
    "../secret.txt",
    "..\\secret.txt",
    "sub/../../secret.txt",
    "sub/../../../../etc/passwd",
])
def test_blocks_traversal(corpus, path):
    with pytest.raises(SandboxError):
        read_local_file(path, corpus)


def test_blocks_absolute_paths(corpus, tmp_path):
    with pytest.raises(SandboxError):
        read_local_file(str(tmp_path / "secret.txt"), corpus)
    with pytest.raises(SandboxError):
        read_local_file("/etc/passwd", corpus)
    with pytest.raises(SandboxError):
        read_local_file("C:\\Windows\\win.ini", corpus)


def test_blocks_empty_and_null(corpus):
    for p in ["", "   ", "a.md\x00.txt"]:
        with pytest.raises(SandboxError):
            read_local_file(p, corpus)


def test_blocks_disallowed_suffix_and_missing(corpus):
    with pytest.raises(SandboxError):
        read_local_file("bad.exe", corpus)
    with pytest.raises(SandboxError):
        read_local_file("nope.md", corpus)


def test_blocks_symlink_escape(corpus, tmp_path):
    link = corpus / "link.txt"
    try:
        os.symlink(tmp_path / "secret.txt", link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted on this system")
    with pytest.raises(SandboxError):
        read_local_file("link.txt", corpus)


def test_size_limit(corpus, monkeypatch):
    monkeypatch.setattr(file_tools, "MAX_FILE_BYTES", 3)
    with pytest.raises(SandboxError):
        read_local_file("a.md", corpus)


def test_list_corpus_files(corpus):
    assert list_corpus_files(corpus) == ["a.md", "sub/b.txt"]


def test_env_var_root(corpus, monkeypatch):
    monkeypatch.setenv("RA_CORPUS_DIR", str(corpus))
    assert read_local_file("a.md") == "hello"


def test_mcp_tool_returns_error_string(corpus, monkeypatch):
    from research_assistant import mcp_server

    monkeypatch.setenv("RA_CORPUS_DIR", str(corpus))
    assert mcp_server.read_local_file("../secret.txt").startswith("ERROR")
    assert mcp_server.read_local_file("a.md") == "hello"
