# Source-grounded facts experiment

A targeted alternative to the original nested facts + quotation generator. The LLM chooses numbered source spans; a conservative deterministic parser converts explicit statements into typed facts. Unknown, conflicting or unsupported claims abstain. The parser is deliberately narrow and not a general semantic entailment model. Review is still mandatory. No changes to the existing production/demo endpoints or baseline report.

Run in the existing WEMATCH_EVALUATION/wematch directory (active venv):

```
python -m pytest -q
python llm_grounded_eval.py --model qwen2.5:3b --baseline data/llm_eval_ollama_qwen2.5_3b.json
```

The comparison uses the identical dataset hash, existing evaluator and same model. Other tasks are rerun with original adapters. `data/llm_eval_grounded.json` records raw model output for the facts adapter, span selections, rejected evidence and metrics. No actual inference was run in the development environment. The original 32 cases are now a development benchmark, not held-out evidence of generalization; use a fresh independently annotated dataset for final claims. The baseline may be nondeterministic despite temperature zero. Timing comparisons may be affected by model warm-up and hardware state. The original baseline report is never overwritten.

Supported forms are limited to explicit standalone clauses. This does not establish source authenticity, semantic validity across arbitrary text, current vacancy availability or hiring eligibility. In particular, cross-sentence contextual contradictions may escape the parser. A future deadline or accessible page never establishes application acceptance. The role field captures explicit role labels, not proof of research responsibilities. The original policy schema does not support per-role pay floors; the existing P06 test expects clarification rather than the requested update. This experiment does not resolve that integration gap.
