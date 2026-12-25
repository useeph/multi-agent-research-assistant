"""Citation handling.

During research every tool result is registered as a Source with a stable id
(S1, S2, ...). The writer cites sources inline as [S3]. `finalize_report`
renumbers citations to [1], [2], ... in order of first appearance, drops ids
that don't exist, and appends a References section with links.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

CITE_RE = re.compile(r"\[(S\d+(?:\s*,\s*S\d+)*)\]")


@dataclass
class Source:
    id: str
    title: str
    location: str  # URL or corpus/relative/path
    snippet: str = ""

    @property
    def is_url(self) -> bool:
        return self.location.startswith(("http://", "https://"))

    def to_dict(self) -> dict:
        return asdict(self)


class SourceRegistry:
    def __init__(self) -> None:
        self._by_id: dict[str, Source] = {}
        self._by_loc: dict[str, str] = {}

    def add(self, title: str, location: str, snippet: str = "") -> Source:
        if location in self._by_loc:
            return self._by_id[self._by_loc[location]]
        sid = f"S{len(self._by_id) + 1}"
        src = Source(sid, title.strip() or location, location, snippet[:500])
        self._by_id[sid] = src
        self._by_loc[location] = sid
        return src

    def get(self, sid: str) -> Source | None:
        return self._by_id.get(sid)

    def all(self) -> list[Source]:
        return list(self._by_id.values())

    @classmethod
    def from_dicts(cls, items: list[dict]) -> "SourceRegistry":
        reg = cls()
        for d in items:
            src = Source(**d)
            reg._by_id[src.id] = src
            reg._by_loc[src.location] = src.id
        return reg


def format_reference(n: int, src: Source) -> str:
    if src.is_url:
        return f"[{n}] [{src.title}]({src.location})"
    return f"[{n}] {src.title} (local file: `{src.location}`)"


def finalize_report(draft: str, sources: list[Source]) -> tuple[str, list[Source]]:
    """Renumber [S#] citations to [n] and append a References section.

    Returns (report_markdown, cited_sources_in_order).
    """
    by_id = {s.id: s for s in sources}
    order: list[str] = []

    def repl(match: re.Match) -> str:
        ids = [i.strip() for i in match.group(1).split(",")]
        nums = []
        for sid in ids:
            if sid not in by_id:
                continue
            if sid not in order:
                order.append(sid)
            n = order.index(sid) + 1
            nums.append(n)
        if not nums:
            return ""
        return "".join(f"[{n}]" for n in sorted(set(nums)))

    body = CITE_RE.sub(repl, draft)
    # Strip any References section the model wrote itself; we generate our own.
    body = re.split(r"\n#{1,3}\s*(References|Sources)\s*\n", body, maxsplit=1)[0].rstrip()
    body = re.sub(r"[ \t]+([.,;:])", r"\1", body)  # tidy spaces left by removed cites
    cited = [by_id[s] for s in order]
    if cited:
        refs = "\n\n".join(format_reference(i + 1, s) for i, s in enumerate(cited))
        body += "\n\n## References\n\n" + refs + "\n"
    return body, cited
