# December 2026 campaign allocation agent

The scored run covers 500 requests. The published CSV has one row per request. The code archive contains the recorded API decisions, compiler, optimizer, creative inspection data, evaluator and reports. The challenge dataset stays outside the archive.

## Reproduce the recorded run

Extract the code archive into a clean directory. Put the original kickoff `dataset/` beside `code/` and `problem_statement.md`. Use Python 3.11 or newer on Linux. Install the core dependency once with `python3 -m pip install -r code/requirements.txt`.

Run this command from the extraction root.

```bash
python3 code/reproduce.py
```

It reconstructs `output.csv` atomically without a key or additional provider calls. The scored run originally used OpenAI Responses with `gpt-5.4-mini-2026-03-17`. Reproduction uses the live-origin extraction and synthesis checkpoints, checks their digests, rebuilds the evidence packs from the supplied data, recompiles the cited selections, reruns planning and verifies funded placements. No prewritten allocation rows are inputs to this command.

The recorded CSV has SHA-256 `7b8adb816db418efec877b9108870571de72ce5a0d541613e8b03b1abec5f696`.

## Evaluation

Run `python3 code/evaluation/main.py --report evaluation/evaluation.md` after reproduction. The evaluator checks the header, coverage, JSON arrays, eligibility, historical metric operands, caps, budget arithmetic, comparison evidence and placement authority. It reloads original evidence at each request cutoff and compares every serialized decision with a reconstructed plan. The evaluator shares planning code with the agent. It cannot independently certify every interpretation of natural language or every sampled frame.

The archive includes `evaluation/evaluation.md`, `evaluation/usage_report.md` and `evaluation/sample_comparison.md`. Five of 37 published examples were tested during calibration. All six placement triples, all five unallocated balances and 154 structured checks matched. Nonintegral displayed ratios allowed an absolute difference of 0.005. One worked example has unresolved capacity units. These sample results do not measure unseen performance.

## Evidence and planning

The agent joins client ads and deliveries to case-specific scopes. It selects cutoff-visible signed revisions and keeps pending values distinct from zero. Direct historical estimates stay within the recorded eligible scope, with client ownership, target, region, qualifying event and measurement checks. Where audience fit remains uncertain, the planner can withhold a candidate and fund a separately supported alternative. It checks reservations, shared and individual caps, the secondary limit and test costs using decimal amounts and exact ratios.

Completed comparisons retain both arm results, changed elements and controls. The agent distinguishes assignment evidence from deduplication, avoids causal claims without support and keeps incompatible treatment batches separate. The six test schedules with missing years retain a null absolute deadline check. They include relative delivery and review durations, costs and inventory requirements under a same-month assumption. Absolute timing requires confirmation.

Creative evidence includes a portable observation registry and supplementary visual inspection notes keyed by asset SHA-256 in `code/resources/visual_details.json`. Targeted notes apply only within the relevant playback interval. Sampled footage cannot establish continuous coverage. Some decisions depend on interpreting product language, the signed handoff or the advertised audience. These judgments remain reviewable in the cited evidence. Optional media regeneration uses `code/requirements-media.txt`.

## Live operation and costs

The archive preserves provider traces under `work/final_run/traces/`, targeted questions under `work/final_run/clarifications/`, and the final live-origin selections under `work/final_run/cases/`. The usage report includes the full scored run and other project scopes. Across all phases 1,378 attempts accrued USD 5.94318450 in settled charges. One dispatched response had unavailable usage. Its USD 0.304608 reservation remains held against the USD 20 ceiling. The remaining guarded amount is USD 13.75220750.

A new paid run can differ from the recorded one. The original live entry point is `python3 code/main.py final-run --publish`. It requires the additional tokenizer dependency in `code/requirements-token-fit.txt`, a private configuration based on `.env.example`, and a compatible persistent wallet. Never start fresh against an existing project budget without its original wallet. The archive intentionally excludes credentials and the private wallet. The recorded-run command above is the supported way to regenerate this submission.
