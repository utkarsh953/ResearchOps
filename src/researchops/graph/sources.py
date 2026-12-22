# src/researchops/graph/sources.py  (S3.1; chunks() added in Week 3, T3.3)
from researchops.tools.chunks import Chunk, chunk_text
from researchops.tools.search import Source


class SourceRegistry:
    """Owns all sources of one run. Citations [n] point to ids here; code can check them.
    Built from graph state, so it survives checkpoints (state holds a plain list)."""

    def __init__(self, sources: list[Source] | None = None):
        self.sources: dict[int, Source] = {}
        self._by_url: dict[str, int] = {}
        for s in sources or []:
            self.add(s)

    @classmethod
    def from_findings(cls, findings) -> "SourceRegistry":
        reg = cls()
        for f in sorted(findings, key=lambda f: f.subtask_id):   # deterministic numbering
            for s in f.sources:
                reg.add(s)
        return reg

    def as_list(self) -> list[Source]:
        return [self.sources[i] for i in sorted(self.sources)]

    def add(self, s: Source) -> int:
        if s.url not in self._by_url:
            sid = len(self.sources) + 1
            self.sources[sid], self._by_url[s.url] = s, sid
        return self._by_url[s.url]

    def chunks(self) -> list[Chunk]:
        return [Chunk(chunk_id=f"S{sid}#{i}", source_id=sid, url=s.url, text=t)
                for sid, s in self.sources.items()
                for i, t in enumerate(chunk_text(s.content), 1)]

    def format(self, ids: list[int] | None = None) -> str:
        ids = ids or list(self.sources)
        return "\n\n".join(f"[{i}] {self.sources[i].title} ({self.sources[i].url})\n"
                           f"{self.sources[i].content}" for i in ids if i in self.sources)
