# Experiments

Everything here ran on my Mac (Ollama for Qwen, CPU for MiniLM) in December 2026. The cases are ones I wrote myself, so treat the numbers as development results. They aren't accuracy on real traffic.

## Can a small local model extract preferences?

Qwen 2.5 3B through Ollama with structured outputs, on 32 cases in four groups of eight (policy, job duties, feedback, listing facts). `llm_evaluation.py` records the dataset hash with every report so runs stay comparable.

| | First prompt | Revised | Notes |
|---|---:|---:|---|
| Semantic exact match (24 cases) | 4/24 | 13/24 | Compact schema plus evidence references, same model |
| Valid structured output | 16/24 | 23/24 | Valid isn't the same as correct |
| Duties | 0/8 | 6/8 | |
| Policy | 2/8 | 3/8 | |
| Feedback | 2/8 | 4/8 | |
| Facts, valid | 0/8 | 8/8 | Model picks numbered source spans |
| Facts, exact | 0/8 | 1/8 | Still often picks the wrong span |
| Facts, median latency | 2524 ms | 1128 ms | |
| Deterministic fact parser | | 8/8, 0.06 ms | Written with these eight cases in view |

The first version kept dropping required evidence keys. Letting the model choose source spans fixed validity but not correctness, so explicit facts (pay, remote, deadline, status) moved to a narrow deterministic parser (`grounded_facts.py`, `fact_control.py`). A later 16-case stress set caught four false "eligible" results where a qualification was ignored. A coverage check (`fact_review_gate.py`) brought that to zero, at the cost of keeping only one of the two truly eligible roles. I'd rather be conservative there.

Takeaway: at 13/24 the model can suggest a change, but the candidate has to approve it. That's why nothing in the layer depends on a model.

To rerun:

```bash
ollama pull qwen2.5:3b
python llm_evaluation.py --provider ollama --model qwen2.5:3b
python llm_grounded_eval.py --model qwen2.5:3b --baseline data/llm_eval_ollama_qwen2.5_3b.json
```

## Lexical vs semantic retrieval

`semantic_benchmark.py`: 18 synthetic jobs and 8 queries, comparing lexical, MiniLM (all-MiniLM-L6-v2) cosine, reciprocal rank fusion and fusion filtered by eligibility. Results go to `data/semantic_results.json`. Needs `requirements-semantic.txt`.

The useful lesson was that relevance and eligibility have to be separate: a perfect topical match with unknown pay still can't be a send.

## Host replay

`integration_replay.py` pushes six synthetic host picks through the review endpoint with temporary databases, applies a salary rule and a sales exclusion, reopens the stores and records an application.

| | Before rules | After rules | After applying |
|---|---:|---:|---:|
| Send | 4 | 2 | 1 |
| Verify | 1 | 1 | 1 |
| Exclude | 0 | 1 | 1 |
| Suppress | 1 | 2 | 3 |

All ten assertions pass. The "before" column already uses my initial policy, so this shows the rules working, not a comparison with any real agent.

## Missed goals

From one of my recorded conversations: I asked for quantization, GPU inference, distributed training or computer vision, and none of the five roles shown supported any of them (`goal_recovery.py`). One older role was a lead worth checking. On the synthetic set the audit found 3 supported matches and 2 leads. In the salary counterfactual, lowering the software floor from ₹20k to ₹15k took sendable roles from 2 to 3 out of 6; lowering research from ₹10k to ₹8k changed nothing.

## Rule audit

`audit_benchmark.py` runs 432 combinations of remote mode, country permission, pay, graduation year and start date against expected decisions, plus nDCG@5 and Recall@5 on three hand-labelled relevant jobs. The fixture is deliberately full of conflicts. Perfect scores there mean the rules do what I specified, nothing more.
