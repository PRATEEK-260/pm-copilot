"""SOW search (RAG): Gemini embeddings in a Chroma vector store. Scores are cosine similarity, 0..1."""

import chromadb

from . import config, llm

TOP_K = 5
# Below this best-match score no clause really covers the request, so the verdict becomes unclear.
# Scores depend on wording, so keep this a floor for "nothing relevant", not a confidence score.
MIN_MATCH_SCORE = 0.5

_client = None


def _chroma():
    global _client
    if _client is None:
        _client = chromadb.PersistentClient(path=str(config.CHROMA_DIR))
    return _client


def _collection(project_id: int):
    return _chroma().get_or_create_collection(f"sow_project_{project_id}", metadata={"hnsw:space": "cosine"})


def clause_doc(c: dict) -> str:
    return f"[{c['clause_no']}] {c['section']}: {c['text']}"


def index_sow(project_id: int, clauses: list[dict], trace: list | None = None) -> int:
    """Embed and store every clause. Re-indexing is idempotent (upsert by clause number)."""
    docs = [clause_doc(c) for c in clauses]
    vectors = llm.embed(docs, "RETRIEVAL_DOCUMENT", trace=trace)
    col = _collection(project_id)
    stale = set(col.get()["ids"]) - {c["clause_no"] for c in clauses}
    if stale:  # a reloaded SOW with fewer clauses must not keep the old ones searchable
        col.delete(ids=sorted(stale))
    col.upsert(
        ids=[c["clause_no"] for c in clauses],
        embeddings=vectors,
        documents=docs,
        metadatas=[{"type": c["type"], "text": c["text"]} for c in clauses],
    )
    return len(clauses)


def search_sow(project_id: int, queries: list[str], k: int = TOP_K, trace: list | None = None) -> list[list[dict]]:
    """For each query, the k best clauses: [{clause_no, type, text, score}], best first."""
    col = _collection(project_id)
    if col.count() == 0:
        raise RuntimeError("SOW is not indexed yet")
    res = col.query(query_embeddings=llm.embed(queries, "RETRIEVAL_QUERY", trace=trace), n_results=min(k, col.count()))
    out = []
    for ids, dists, metas in zip(res["ids"], res["distances"], res["metadatas"]):
        out.append([
            {"clause_no": i, "type": m["type"], "text": m["text"], "score": round(1 - d, 3)}
            for i, d, m in zip(ids, dists, metas)
        ])
    return out


def candidates(project_id: int, queries: list[str], exclusions: list[dict], trace: list | None = None) -> list[list[dict]]:
    """Top-k matches plus every exclusion clause: a missed exclusion is lost money, so the agent always sees them all."""
    out = []
    for hits in search_sow(project_id, queries, trace=trace):
        seen = {h["clause_no"] for h in hits}
        out.append(hits + [{**e, "score": None} for e in exclusions if e["clause_no"] not in seen])
    return out
