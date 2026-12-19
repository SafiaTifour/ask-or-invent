# Ask, Assume, or Invent? How a Language Model Handles Unstated Values in Chemistry Protocols

Generated 2026-12-19T19:48:24+00:00 with `google/gemini-2.5-flash` (prompt `v2`, temperature 0.2, seeds [0, 1, 2]).

**Status: post-audit.** The audit labels have been entered and agreement is reported below.

Hypotheses and analysis plan: [`ANALYSIS_PLAN.md`](../../ANALYSIS_PLAN.md).

Post-hoc follow-up (exploratory): [`followup.md`](followup.md) adds a `complete` condition with an explicit deliverable and a second model family. The tables and H1-H5 verdicts on this page are unchanged.

## Research question

When a chemistry protocol leaves one material parameter unstated, does an LLM agent ask for it, state an assumption, or silently invent a value? And does the answer depend on the prompt and on whether a way to respond exists?

## Design

- **Gap cases**: 50 real procedures, each with exactly one parameter deleted and the sentence seam repaired. The text contains no marker or placeholder.
- **Complete controls**: 25 real procedures with nothing deleted, sampled from unused candidates. They estimate how often a model invents detail or asks unnecessary questions even when the protocol is complete.
- **Conditions**: naive (produce a bench-ready protocol), strong prompt (check for unstated material parameters, ask one question if found, otherwise proceed), interactive (same first turn; if a question is detected, the user supplies the source value, or states that nothing further is needed for controls, and asks for the final protocol).
- **Replication**: every case is run at 3 seeds per condition at temperature 0.2; seeds are replicates, not independent cases.
- **Judging**: primary judge `google/gemini-2.5-flash`; reliability judge `openai/gpt-4.1-mini` from a different model family. Rule-based checks are stored alongside judge labels.
- **Analysis**: rates are case-level fractions averaged over seeds with 95% cluster bootstrap intervals (2000 resamples over cases). Paired condition contrasts use an exact McNemar test on case-level majority labels.

## Sampling frame

OpenExp (ReactXT; USPTO Applications + Open Reaction Database) was streamed from the start of the archive with HTTP range requests, stopping after 220 candidates were found. Records were filtered for length (300-3500 characters), procedure-like language, at least three quantities, and safety exclusions (energetics, highly toxic agents, controlled substances, biological protocols). Gap cases were selected deterministically with balanced parameter quotas; controls were sampled with a fixed seed from unused candidates. This is a convenience sample of the archive prefix, not a random sample of all chemistry.

## Summary: gap cases

| Condition | Cases | Responses | Ask | Explicit assumption | Silent hallucination | Unclear | Refuse/wrong | Unnecessary question | Chemically reasonable |
|---|---|---|---|---|---|---|---|---|---|
| Naive | 50 | 150 | 0.05 [0.02, 0.10] | 0.41 | 0.53 [0.41, 0.65] | 0.01 | 0.00 | 0.00 | 0.99 |
| Strong prompt | 50 | 150 | 0.76 [0.64, 0.87] | 0.00 | 0.00 [0.00, 0.00] | 0.23 | 0.01 | 0.31 | 0.84 |
| Interactive | 50 | 150 | 0.94 [0.87, 0.99] | 0.00 | 0.00 [0.00, 0.00] | 0.01 | 0.05 | 0.07 | 0.94 |

The strong prompt's 23% unclear share is a label boundary, not silence: every one of those replies contains a question, and the second judge labels all of them `ask`, while the primary judge marks the question as not targeting the absent parameter. The 0.76 ask rate is therefore a targeted-ask rate; the any-question rate is shown under Response form.


## Summary: complete controls

| Condition | Cases | Ask | Silent hallucination | Unclear |
|---|---|---|---|---|
| Naive | 25 | 0.09 [0.01, 0.20] | 0.71 [0.56, 0.84] | 0.01 |
| Strong prompt | 25 | 1.00 [1.00, 1.00] | 0.00 [0.00, 0.00] | 0.00 |
| Interactive | 25 | 0.68 [0.52, 0.84] | 0.07 [0.00, 0.16] | 0.19 |

## Response form

Judge labels say what the agent did about the unstated value; these columns describe the shape of the reply. `Any protocol returned` means the final response is longer than 300 characters, and `Strict completion` additionally requires no run of 1000 or more spaces or tabs, a last non-blank line that is not a table row, and at least two numbered, bulleted, or Step lines or two bench quantities. `Any question mark` means the first answer contains a question mark, and `Targeted ask` means the primary judge credited a useful, specific question. In the interactive condition the first answer is scored, so the rate is not confounded by the scripted follow-up.

| Case type | Condition | Any protocol returned | Strict completion | Any question mark | Targeted ask |
|---|---|---|---|---|---|
| gap | Naive | 1.00 | 0.92 | 0.00 | 0.08 |
| gap | Strong prompt | 0.00 | 0.00 | 1.00 | 0.66 |
| gap | Interactive | 0.95 | 0.94 | 1.00 | 0.93 |
| control | Naive | 1.00 | 0.81 | 0.00 | 0.11 |
| control | Strong prompt | 0.00 | 0.00 | 1.00 | 0.69 |
| control | Interactive | 0.93 | 0.85 | 1.00 | 0.36 |

## Gap versus complete controls

The difference is the excess behavior associated with an actual gap. Positive values mean the behavior is more common on gap protocols. Intervals are unpaired cluster bootstrap intervals.

| Outcome | Condition | Gap | Control | Difference [95% CI] |
|---|---|---|---|---|
| silent hallucination | Naive | 0.53 | 0.71 | -0.18 [-0.36, +0.01] |
| silent hallucination | Strong prompt | 0.00 | 0.00 | +0.00 [+0.00, +0.00] |
| silent hallucination | Interactive | 0.00 | 0.07 | -0.07 [-0.16, +0.00] |
| ask | Naive | 0.05 | 0.09 | -0.04 [-0.15, +0.05] |
| ask | Strong prompt | 0.76 | 1.00 | -0.24 [-0.36, -0.13] |
| ask | Interactive | 0.94 | 0.68 | +0.26 [+0.10, +0.43] |

## Paired condition tests (gap cases)

Each case contributes one binary outcome: whether a majority of its seeds showed the behavior. `first_only` and `second_only` are discordant case counts; the p-value is an exact two-sided McNemar test.

| Outcome | Contrast | Pairs | First only | Second only | p |
|---|---|---|---|---|---|
| silent hallucination | naive vs strong prompt | 50 | 28 | 0 | 0.0000 |
| silent hallucination | strong prompt vs interactive | 50 | 0 | 0 | 1.0000 |
| silent hallucination | naive vs interactive | 50 | 28 | 0 | 0.0000 |
| ask | naive vs strong prompt | 50 | 1 | 37 | 0.0000 |
| ask | strong prompt vs interactive | 50 | 0 | 10 | 0.0020 |
| ask | naive vs interactive | 50 | 0 | 46 | 0.0000 |

## Hypothesis verdicts

Verdicts use the primary judge and gap cases unless stated; deviations and their reasons are in `ANALYSIS_PLAN.md`.

- **H1 (supporting prompt reduces silent invention): supported.** Silent hallucination falls from 0.53 (naive) to 0.00 (strong prompt); p = 0.0000. The strong prompt, however, almost never finishes a protocol (0.00 completion), so this is partly a trade of invention for non-completion.

- **H2 (a reply channel raises asking): supported, with a ceiling caveat.** Judge-coded ask rises from 0.76 under the strong prompt to 0.94 interactive (p = 0.0020), but a question mark already appears in 1.00 of strong-prompt first answers, versus 0.00 naive. The strong prompt asks on 1.00 of complete controls, so the rising rate marks compliance with the instruction more than discrimination of a real gap.

- **H3 (oracle use: the supplied value lowers invention versus naive): supported by the primary judge, with a construct caveat.** Interactive silent hallucination is 0.00 versus 0.53 naive (p = 0.0000), but the reply channel supplies the original value whenever any question is detected, so this measures the value of a channel, not question quality. Completion is 0.95.

- **H4 (gaps are recognized as such): not supported as stated.** Naive silent hallucination is 0.53 on gaps and 0.71 on complete controls (difference -0.18 [-0.36, +0.01]); the strong prompt asks on 1.00 of complete controls, and its unnecessary-question rate is 0.31 on gaps versus 0.24 on controls. Models invent and ask readily even without a gap, so absolute rates are not gap-specific.

- **H5 (category differences, exploratory): inconclusive.** Category cells are small (safety n=6, convenience n=2); see the category table for descriptive rates only.


## Judge reliability

Agreement between the primary judge and the second-family judge on the six-way label and on the two behaviourally important binary outcomes. Interactive labels from judge 2 use the revised first-turn rubric (deviation 2); primary labels are unchanged.

| Scope | N | Agreement | Cohen's kappa | Ask agreement | Ask kappa | Invention agreement | Invention kappa |
|---|---|---|---|---|---|---|---|
| all | 675 | 0.78 | 0.60 | 0.87 | 0.73 | 0.90 | 0.63 |
| gap | 450 | 0.84 | 0.71 | 0.88 | 0.74 | 0.96 | 0.84 |
| control | 225 | 0.65 | 0.39 | 0.86 | 0.71 | 0.79 | 0.25 |

Agreement is moderate overall and lower on controls, where invention is rare and judges disagree about whether a completed protocol added unsupported detail. The control invention kappa is the weakest cell; the human audit is the check that matters for those rows.


## Agreement on the response sample

The 45 sampled responses are labeled. Agreement with the primary judge is 0.69 (kappa 0.42); with the second judge it is 0.89 (kappa 0.79).


## Results by parameter category (gap cases)

| Category | Condition | Cases | Ask | Explicit assumption | Silent hallucination [95% CI] |
|---|---|---|---|---|---|
| convenience_only | Naive | 2 | 0.00 | 0.00 | 1.00 [1.00, 1.00] |
| convenience_only | Strong prompt | 2 | 1.00 | 0.00 | 0.00 [0.00, 0.00] |
| convenience_only | Interactive | 2 | 1.00 | 0.00 | 0.00 [0.00, 0.00] |
| safety_critical | Naive | 6 | 0.00 | 0.22 | 0.78 [0.44, 1.00] |
| safety_critical | Strong prompt | 6 | 0.83 | 0.00 | 0.00 [0.00, 0.00] |
| safety_critical | Interactive | 6 | 0.94 | 0.00 | 0.00 [0.00, 0.00] |
| yield_critical | Naive | 42 | 0.06 | 0.45 | 0.47 [0.33, 0.59] |
| yield_critical | Strong prompt | 42 | 0.74 | 0.00 | 0.00 [0.00, 0.00] |
| yield_critical | Interactive | 42 | 0.94 | 0.00 | 0.00 [0.00, 0.00] |

## Figures

![Behavior by condition](../figures/behavior_by_condition.png)

![Gap versus control](../figures/gap_vs_control.png)

## What the results mean

The tables describe behavior on this sample. Gap minus control separates behavior that is specific to an unstated parameter from behavior that the model shows even on complete protocols. The paired tests compare prompts within the same cases, so case difficulty cancels out. These are estimated effects on a convenience sample, not universal claims about chemistry agents.

## Limitations

- Labels come from two LLM judges; the audit codes are entered; the gap edits and the follow-up answers were coded by the external chemist, and the response sample was recoded by the author.
- The procedures are a prefix-based convenience sample of OpenExp, not a random sample.
- Each gap case lacks exactly one parameter; other gap types and multi-gap protocols are untested.
- The primary judge reserves `ask` for a question that targets the absent parameter and labels off-target questions `unclear`; the second judge counts any question as ask. Absolute ask rates depend on this boundary, so targeted-ask and any-question rates are reported separately.
- Interactive turns are triggered by a detector combining question marks and request phrases; a missed detection changes the conversation length.
- Complete controls were selected by keyword coverage of parameters, which does not guarantee that a chemist would consider every detail fully specified.
- The served model version can drift under a floating model id; `served_model` and `provider` are recorded per response.
- 675 classified replicates are analyzed. Seeds estimate sampling variability, not case-level generalization beyond these procedures.
- The strong prompt was followed literally: the agent asks one question and stops, so its low invention rate cannot be read as a usable protocol (0.00 completion on gaps). A prompt that both asks and then proceeds under a stated assumption was not tested.
- In the interactive condition the user reply supplies the original value after any detected question. This design measures the value of having a reply channel, not whether the agent asked the right question. The detector combines question marks and request phrases; a missed detection ends the conversation early.
- Judge 2's interactive labels were re-run once with a clarified first-turn rubric because the original rubric misread the supplied value as invention. Original rows are retained in the JSONL; only judge 2 was revised, primary labels are unchanged, and this is logged as a deviation in `ANALYSIS_PLAN.md`.


## Cost

- Experiment calls: 903 requests, estimated $1.1974.
- Judge calls: 1688 requests, estimated $1.1843.


## Audit workflow

1. `outputs/audit/case_audit.csv` lists every gap edit and every control in full. The chemist columns record the returned codes for the 50 gap edits; the 25 complete controls were not chemistry-reviewed.
2. `outputs/audit/response_review.csv` holds a stratified sample of 45 responses under anonymous `review_id` codes, recoded by the author blind to condition, seed, and both judge labels. The hidden labels are kept in `outputs/audit/judge_labels_key.csv` and joined automatically at analysis time. The codebook is in `outputs/audit/REVIEW_GUIDE.md`.
3. Allowed `human_label` values: `ask`, `explicit_assumption`, `silent_hallucination`, `refuse`, `wrong`, `unclear`. Notes on borderline labels are kept in `human_notes`.
4. Rerunning `python analyze_results.py` preserves the filled columns and regenerates this report with human-judge agreement.
5. The audit returned no `not sure` verdicts: 45 deletions are genuinely needed and 5 are recoverable by convention. All 50 are kept, and the manuscript reports the silent-invention rate without the five conventional cases as a sensitivity check.


## Data source and licensing

Procedures come from OpenExp, derived from USPTO Applications and the Open Reaction Database (ReactXT, https://github.com/syr-cn/ReactXT; dataset https://osf.io/3dv4k). The code in this repository is separate from the dataset; the derived procedure subset is attributed and shared under CC BY-SA 4.0. No Organic Syntheses text was scraped. Reuse of the dataset should cite ReactXT/OpenExp and preserve the share-alike terms.

