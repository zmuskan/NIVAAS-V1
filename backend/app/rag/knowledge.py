"""Methodology knowledge retrieval (the unstructured half of NivBot's RAG).

Corpus: the markdown files in ``backend/app/rag/knowledge/``, which describe
how every feature and ranking is computed and what data is missing. They are
versioned with the code that implements them. Each ``## `` section is one
chunk.

Retrievers:

* ``bm25`` (default): in-process Okapi BM25. It adds no infrastructure and no
  dependency, and takes microseconds.
* ``hybrid``: BM25 + dense embeddings from a local Ollama embedding model,
  fused with Reciprocal Rank Fusion. Chunk embeddings are computed once per
  process and kept in memory.

A vector database is deliberately not used. The corpus is a few dozen chunks,
so brute-force cosine similarity in memory costs less than a database
round-trip. ``eval/run_eval.py --knowledge`` measures BM25 against hybrid
retrieval on labelled queries, so the choice is backed by numbers.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import threading
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

KNOWLEDGE_DIR = Path(__file__).resolve().parent / "knowledge"

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = {
    "the", "a", "an", "is", "are", "of", "to", "and", "or", "in", "on", "for", "by",
    "it", "its", "this", "that", "with", "as", "be", "at", "from", "how", "what",
    "does", "do", "why", "which", "i", "me", "my", "you", "your", "can", "there",
    "their", "them", "one", "than", "about", "so", "if", "has", "have", "not",
}


# Light suffix stemming, so "scoring", "scored" and "scores" meet "score" and
# "recommendations" meets "recommend". Used only as a fallback index (KnowledgeBase.search_bm25):
# when no section shares an exact word with the question, as for "what is the scoring method?".
# Ranking every query on stems was measured on eval/datasets/knowledge_queries*.jsonl and was
# not better overall (top 2: +1 query on each set; top 1: -1 and -2), so exact words still rank.
_SUFFIXES = ("ations", "ation", "ings", "ing", "ies", "ers", "ed", "er", "es", "s")


def stem(token: str) -> str:
    if len(token) <= 4 or token.isdigit():
        return token
    for suffix in _SUFFIXES:
        if token.endswith(suffix) and len(token) - len(suffix) >= 3:
            token = token[: -len(suffix)] + ("y" if suffix == "ies" else "")
            break
    return token[:-1] if token.endswith("e") and len(token) > 4 else token


# "worked out" means "calculated"; stemmed, it would match the work-area sections instead.
_IDIOMS = ((re.compile(r"\bwork(?:ed|s|ing)? (?:it |this |that )?out\b"), "calculated"),)


def tokenize(text: str) -> list[str]:
    text = text.lower()
    for pattern, replacement in _IDIOMS:
        text = pattern.sub(replacement, text)
    return [t for t in _TOKEN.findall(text) if t not in _STOP]


def tokenize_stemmed(text: str) -> list[str]:
    return [stem(t) for t in tokenize(text)]


@dataclass(frozen=True)
class Chunk:
    chunk_id: str  # e.g. "scoring#final-score-platform-composite"
    doc: str
    title: str
    text: str
    source: str = ""        # e.g. "backend/app/rag/knowledge/scoring.md" (provenance)

    @property
    def content_hash(self) -> str:
        """Changes whenever the section text changes (used to version the corpus)."""
        return hashlib.sha256(f"{self.title}\n{self.text}".encode("utf-8")).hexdigest()[:12]


def corpus_version(chunks: list[Chunk]) -> str:
    """One hash over every chunk id and content hash: changes when any section changes."""
    h = hashlib.sha256()
    for c in sorted(chunks, key=lambda c: c.chunk_id):
        h.update(f"{c.chunk_id}:{c.content_hash};".encode("utf-8"))
    return h.hexdigest()[:12]


@dataclass
class KnowledgeHit:
    chunk: Chunk
    score: float
    method: str


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


def load_chunks(directory: Path = KNOWLEDGE_DIR) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(directory.glob("*.md")):
        doc = path.stem
        source = f"backend/app/rag/knowledge/{path.name}"
        current_title, buf = None, []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("## "):
                if current_title:
                    chunks.append(Chunk(f"{doc}#{_slug(current_title)}", doc, current_title, "\n".join(buf).strip(),
                                         source))
                current_title, buf = line[3:].strip(), []
            elif current_title:
                buf.append(line)
        if current_title:
            chunks.append(Chunk(f"{doc}#{_slug(current_title)}", doc, current_title, "\n".join(buf).strip(),
                                         source))
    return chunks


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.docs = docs
        self.lengths = [len(d) for d in docs]
        self.avgdl = sum(self.lengths) / max(len(docs), 1)
        self.tf = [Counter(d) for d in docs]
        df = Counter(term for d in docs for term in set(d))
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: list[str]) -> list[float]:
        out = []
        for tf, dl in zip(self.tf, self.lengths):
            s = 0.0
            for term in query:
                f = tf.get(term)
                if not f:
                    continue
                s += self.idf[term] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
            out.append(s)
        return out


class OllamaEmbedder:
    def __init__(self, base_url: str, model: str, timeout: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._client = httpx.Client(timeout=timeout)

    def embed(self, texts: list[str]) -> list[list[float]]:
        resp = self._client.post(f"{self.base_url}/api/embed", json={"model": self.model, "input": texts})
        resp.raise_for_status()
        return resp.json()["embeddings"]


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


class KnowledgeBase:
    def __init__(self, chunks: list[Chunk] | None = None, embedder: OllamaEmbedder | None = None):
        self.chunks = chunks if chunks is not None else load_chunks()
        # Title is repeated so heading terms carry extra weight.
        self._bm25 = BM25([tokenize(f"{c.title} {c.title} {c.text}") for c in self.chunks])
        self._bm25_stemmed = BM25([tokenize_stemmed(f"{c.title} {c.title} {c.text}") for c in self.chunks])
        self._embedder = embedder
        # Dense vectors live in memory for this process and corpus version only: a changed
        # document gives a new version and, after a restart, freshly computed vectors.
        self.version = corpus_version(self.chunks)
        self._chunk_vectors: list[list[float]] | None = None
        self._lock = threading.Lock()

    def by_id(self, chunk_id: str) -> Chunk | None:
        return next((c for c in self.chunks if c.chunk_id == chunk_id), None)

    def search_bm25(self, query: str, k: int = 3) -> list[KnowledgeHit]:
        scores = self._bm25.scores(tokenize(query))
        if not any(scores):  # no exact word in common: retry on stems ("scoring" -> "score")
            scores = self._bm25_stemmed.scores(tokenize_stemmed(query))
        order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        return [KnowledgeHit(self.chunks[i], scores[i], "bm25") for i in order[:k] if scores[i] > 0]

    def _vectors(self) -> list[list[float]]:
        if self._chunk_vectors is None:
            with self._lock:
                if self._chunk_vectors is None:
                    self._chunk_vectors = self._embedder.embed(
                        [f"search_document: {c.title}. {c.text}" for c in self.chunks]
                    )
        return self._chunk_vectors

    def search_dense(self, query: str, k: int = 3) -> list[KnowledgeHit]:
        if self._embedder is None:
            return []
        qv = self._embedder.embed([f"search_query: {query}"])[0]
        sims = [_cosine(qv, v) for v in self._vectors()]
        order = sorted(range(len(sims)), key=lambda i: sims[i], reverse=True)
        return [KnowledgeHit(self.chunks[i], sims[i], "dense") for i in order[:k]]

    def search_hybrid(self, query: str, k: int = 3, rrf_k: int = 60) -> list[KnowledgeHit]:
        """Reciprocal Rank Fusion of BM25 and dense rankings."""
        bm = self.search_bm25(query, k=len(self.chunks))
        try:
            dense = self.search_dense(query, k=len(self.chunks))
        except (httpx.HTTPError, KeyError, ValueError):
            logger.warning("Dense retrieval unavailable; falling back to BM25")
            return self.search_bm25(query, k)
        fused: dict[str, float] = {}
        for ranking in (bm, dense):
            for rank, hit in enumerate(ranking):
                fused[hit.chunk.chunk_id] = fused.get(hit.chunk.chunk_id, 0.0) + 1.0 / (rrf_k + rank + 1)
        order = sorted(fused.items(), key=lambda kv: kv[1], reverse=True)[:k]
        return [KnowledgeHit(self.by_id(cid), score, "hybrid") for cid, score in order]

    def search(self, query: str, k: int = 3, method: str = "bm25") -> list[KnowledgeHit]:
        if method == "hybrid" and self._embedder is not None:
            return self.search_hybrid(query, k)
        if method == "dense" and self._embedder is not None:
            try:
                return self.search_dense(query, k)
            except (httpx.HTTPError, KeyError, ValueError):
                logger.warning("Dense retrieval unavailable; falling back to BM25")
        return self.search_bm25(query, k)


_KB: KnowledgeBase | None = None
_KB_LOCK = threading.Lock()


def get_knowledge_base() -> KnowledgeBase:
    global _KB
    if _KB is None:
        with _KB_LOCK:
            if _KB is None:
                from backend.app.config import settings

                embedder = None
                if settings.RAG_KNOWLEDGE_RETRIEVER in ("hybrid", "dense"):
                    embedder = OllamaEmbedder(settings.OLLAMA_BASE_URL, settings.OLLAMA_EMBED_MODEL)
                _KB = KnowledgeBase(embedder=embedder)
    return _KB
