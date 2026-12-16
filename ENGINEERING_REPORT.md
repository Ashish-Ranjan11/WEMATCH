# Wematch — engineering evidence

## Problem and approach

During an internship search, the candidate tested an existing career agent using natural-language preferences, feedback and source verification requests. The agent understood many of them accurately but explicitly described limits on persisting them. This project is an independently implemented prototype of a reliability layer, not a claim about the vendor's private architecture or a production integration.

| Observed response in supplied Elip conversations | Implemented capability | Verification |
|---|---|---|
| Cannot save two role-specific salary floors as formal search settings | Approved per-role INR monthly rules, revision history, operational reranking | Conversation and salary policy tests |
| Cannot save individual rejection reasons as permanent filters | Role-level feedback ledger; distinct hard and soft actions | Feedback and conversation tests |
| Cannot guarantee rejected external listings stay excluded | Reviewed canonical vacancy aliases, candidate-specific lifecycle and reason | Lifecycle and workspace tests |
| Cannot verify changes without change history | Versioned source captures and reviewable changes | Timeline and capture tests |
| Cannot monitor listings or send automatic alerts | Registered Greenhouse polling worker and persisted event inbox | Seven mocked monitoring integration tests passed on candidate Mac |
| Cannot guarantee conflicting source values stay saved | Multi-source evidence preservation and disputed-state routing | Feedback and operational tests |
| Cannot provide exact timestamped preference audit trail | Persist original approved messages, event revisions and recorded timestamps | Pay policy and conversation tests |
| Remote immediate and overseas June 2027 requirements are distinct; an onsite constraint appeared in a remote explanation | Independent policy branches | Track policy regression tests; overseas discovery not implemented |
| Generic development jobs appeared in a targeted research search | Reviewed duty classification and research-oriented preferences | Semantic benchmark and operational tests; no proven production ranking error |

## Real local inference measurements

The following are aggregate benchmark outputs provided by the candidate from their Mac, December 16, 2026. Raw per-case reports were not uploaded; the figures are not independently reproduced here. All cases are authored synthetic development cases, not production or independently labelled data.

| Experiment | Original Qwen 2.5 3B | Revised | Interpretation |
|---|---:|---:|---|
| Semantic exact matches, 24 cases | 4/24 (16.67%) | 13/24 (54.17%) | Compact schema and evidence-reference prompts, same model |
| Semantic valid outputs | 16/24 | 23/24 | Validity is not factual correctness |
| Duties exact matches | 0/8 | 6/8 | Still imperfect |
| Policy exact matches | 2/8 | 3/8 | Approval essential |
| Feedback exact matches | 2/8 | 4/8 | Approval essential |
| Facts structured validity | 0/8 | 8/8 | Grounded source-selection variant |
| Facts exact matches | 0/8 | 1/8 | Grounded source selection remains weak |
| Facts median latency | 2524.165 ms | 1128.314 ms | Same eight cases, local runs |
| Deterministic facts control | — | 8/8; 0.061 ms median | Parser developed with knowledge of these eight cases; not independent |

The initial LLM omitted required evidence keys; source selection improved validity but frequently chose the wrong passage. Explicit facts were therefore moved toward deterministic extraction. A subsequent 16-case synthetic stress test exposed four false positives caused by ignored qualifications; the coverage gate reduced these to zero on those same cases, but retained only one of two truly eligible roles. This is a conservative development result, not a generalization claim.

## Consolidated workflow

The conversation orchestrator calls existing pay and feedback proposal functions. Approval applies an exact stored proposal and current revision, then runs the actual registry-backed engine. The result reports decision transitions. Candidate decisions use the canonical vacancy ID, not a job title. Source updates invalidate stale evidence until review. Chat and policy history remain stored in SQLite. The local UI uses real API responses, not predetermined outcome cards.

Consolidated conversation build: 192 tests passed in the build environment. Five new conversation tests cover approval, persistence, dismissal, superseded proposals and model failure. Browser-to-TestClient checks exercised the implemented UI at desktop and mobile widths. Direct browser network navigation was blocked, so this is a local bridge test, not deployed browser validation. Existing developer tests also cover the underlying capture/review and monitoring paths.

## Limits and next verification

The live semantic model is not reliable enough for autonomous updates; supported explicit commands use bounded parsing and other feedback uses reviewable LLM proposals. The conversation is a narrow orchestration interface, not a general-purpose career chatbot. Source import and change review still use the advanced workspace. Synthetic fixtures are visibly labelled. No live job search, automated cross-portal discovery, production authentication, deployed alerts, or integration with Elip has been demonstrated. Polling requires registered supported sources and a running worker. Current results do not prove the vendor would see the same improvements. A production pilot should measure violations, recall, duplicate suppression, false merges, review workload and latency against independently labelled real listings and approved policies.

## Proposed host integration

The subsequent integration build passed 196 automated tests and ten synthetic host batch replay assertions. See INTEGRATION_PROPOSAL.md.
