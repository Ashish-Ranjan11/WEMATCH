# Semantic retrieval experiment

Install optional dependencies: `python -m pip install -r requirements-semantic.txt`.
Run `python -m pytest -q`, then `python semantic_benchmark.py`.
The first real benchmark downloads all-MiniLM-L6-v2. CPU inference is used.
The added automated tests use a deterministic test encoder; they do not establish real model quality. The benchmark CLI uses a genuine SentenceTransformer and writes its measured results to data/semantic_results.json.

The fixture contains 18 synthetic jobs and eight manually constructed queries. Lexical, dense cosine, reciprocal rank fusion and eligibility-filtered fusion all use the same corpus and relevance targets. No independent holdout or Elip outputs are included. Unknown or conflicting eligibility cannot enter the verified list. Eligibility does not imply topical relevance, so this list is not an automatic recommendation policy.

No existing application files are replaced; this experiment does not yet change the UI or existing API. Evaluate results before integrating.
