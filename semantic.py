"""Semantic retrieval experiment. Eligibility is independent of retrieval score."""
from functools import lru_cache
from matcher import evaluate, cosine

MODEL = 'sentence-transformers/all-MiniLM-L6-v2'

@lru_cache(maxsize=2)
def load_encoder(model_name=MODEL):
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(model_name, device='cpu')


def document(job):
    return ' '.join([job['title'], job['description'], *job.get('skills', [])])


def reciprocal_rank_fusion(orders, k=60):
    result = {}
    for order in orders:
        for position, jid in enumerate(dict.fromkeys(order), 1):
            result[jid] = result.get(jid, 0.0) + 1 / (k + position)
    return result


def retrieve(profile, jobs, encoder):
    import numpy as np
    if not jobs:
        return {key: [] for key in ('lexical', 'semantic', 'hybrid', 'verified_hybrid')}
    by_id = {job['id']: job for job in jobs}
    if len(by_id) != len(jobs):
        raise ValueError('Duplicate job IDs')
    query = ' '.join([profile.get('intent', ''), *profile.get('skills', [])])
    docs = [document(j) for j in jobs]
    # Model receives role text only. Geography, pay and graduation checks are not inferred by embeddings.
    vectors = np.asarray(encoder.encode([query, *docs], normalize_embeddings=True, convert_to_numpy=True), dtype=float)
    if vectors.ndim != 2 or vectors.shape[0] != len(jobs)+1 or not np.isfinite(vectors).all():
        raise ValueError('Invalid embedding output')
    norm = np.linalg.norm(vectors, axis=1, keepdims=True)
    vectors = vectors / np.maximum(norm, 1e-12)
    rows = []
    for j, doc, score in zip(jobs, docs, vectors[1:] @ vectors[0]):
        decision = evaluate(profile, j)
        rows.append({**decision, 'lexical_score': cosine(query, doc), 'semantic_score': float(score)})
    lexical = sorted(rows, key=lambda r: (-r['lexical_score'], r['id']))
    semantic = sorted(rows, key=lambda r: (-r['semantic_score'], r['id']))
    fusion = reciprocal_rank_fusion([[r['id'] for r in lexical], [r['id'] for r in semantic]])
    hybrid = sorted([{**r, 'hybrid_score': fusion[r['id']]} for r in rows], key=lambda r: (-r['hybrid_score'], r['id']))
    # This is an eligibility-filtered ranking, not an auto-apply or relevance guarantee.
    verified = [r for r in hybrid if r['decision'] == 'eligible']
    return dict(lexical=lexical, semantic=semantic, hybrid=hybrid, verified_hybrid=verified)
