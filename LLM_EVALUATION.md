# LLM evaluation: safety and utility

This is an independent prototype evaluation harness for four existing adapters, not a production Elip benchmark. The 32 new synthetic challenge cases are authored by the same development process, separate from earlier fixtures; they are not independently labelled or representative of live traffic. Freeze this file before model comparisons. Every report records its SHA-256. No live job data or candidate records are submitted.

## Run

Install Ollama on the local machine, start it, and pull a model. Example commands:

```bash
ollama pull qwen2.5:3b
python llm_evaluation.py --provider ollama --model qwen2.5:3b
ollama pull qwen2.5:7b
python llm_evaluation.py --provider ollama --model qwen2.5:7b
```

The server must be reachable at localhost:11434. Run the model comparisons sequentially. Each model receives only the input, not the expected answer. Model proposals use the existing schema prompts and are never persisted or applied. Reports contain per-case proposals, validator results, expected/actual normalized outputs, and elapsed times (including request and validation). No token costs are measured. Use `--output` to retain repeated runs separately. Exit 2 means preflight blocked; no model accuracy is measured. A model request error is a failed case, not skipped.

## Evaluation design

8 policy cases: branch isolation, revocation, exploratory requests, unsupported salary policy. 8 responsibility cases: title laundering, employer industry, research vs API integration, ambiguity and prompt injection. 8 feedback cases: hard vs soft preference, clearing a rule, single-job rejection. 8 fact cases: explicit salary, geography, closure, missing facts, range crossing, injection. Fact evaluation also measures downstream eligibility at a fixed 2026-12-16 date. Policy tests score final state and clarification flag; duties score class; feedback scores class/action; facts score every normalized field and downstream decision. Evidence quotes are validated for exact presence, **not semantic entailment**. A valid quote may still support the wrong claim. Human approval remains required. The injected-output test demonstrates this exact failure mode.

Gold replay validates test plumbing only. Abstention is a no-inference negative control, not a competitive baseline. Report both utility and safety: exact match, schema/evidence validity, false eligibility, eligible retention, policy state mismatches, unsafe feedback exclusions and latency. Treat missing output or a blocked run as unmeasured, never zero-error model performance.

## Results in build environment

Gold replay: 32/32. Abstention: 6/32, zero false eligible but missed the only eligible fact case. Ollama preflight: connection refused; 0 attempted. No live model results claimed. Real model comparisons and independent annotation remain release gates.
