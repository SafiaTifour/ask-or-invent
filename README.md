<div align="center">

# Ask, Assume, or Invent? How a Language Model Handles Unstated Values in Chemistry Protocols

**Code, data, and analysis**

[![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Code license: MIT](https://img.shields.io/badge/code-MIT-2e7d6b)](LICENSE)
[![Data license: CC BY-SA 4.0](https://img.shields.io/badge/data-CC%20BY--SA%204.0-1f77b4)](LICENSE-DATA)
[![Cases](https://img.shields.io/badge/cases-75%20protocols-5b6770)](#design)
[![Responses](https://img.shields.io/badge/responses-675%20%2B%20follow--up-c0392b)](#outputs)

</div>

![Study design](assets/study_design.png)

When a real chemistry protocol leaves one material parameter unstated, does an LLM agent ask for it,
state an assumption, or silently invent a value? This repository contains the complete code,
study design, archived data, and analysis for a study that deletes exactly one parameter
from each of 50 OpenExp procedures, adds 25 complete protocols as no-gap controls, and compares
three prompting conditions at three seeds each.

The design, hypotheses and analysis plan were written in ANALYSIS_PLAN.md before the main run. The plan is not externally registered, and the repository was uploaded after the run, so commit dates do not show this order.

---

## Headline results

> The single complete run is done: **675/675 responses** (75 cases × 3 conditions × 3 seeds) and
> **675 dual-judge classifications**, with no failed calls. The chemistry-expert audit is entered:
> all 50 gap edits were coded and ten disclosure-condition answers were reviewed; the 25 complete
> controls were not chemistry-reviewed. Full numbers are in
> [`outputs/reports/report.md`](outputs/reports/report.md).

Gap cases, primary judge: silent invention occurs in **53%** of naive responses, **0%** under the
strong prompt, and **0%** in the interactive condition. Judge-coded targeted asking is **5%**,
**76%**, and **94%** respectively (a question mark appears in 0%, 100%, and 100% of first answers).
The second judge gives **45%** naive invention and **0% / 0%** for the other two conditions; the
paired naive-vs-strong contrast is **28:0** by judge 1 and **21:0** by judge 2. The strong prompt
asks on **100%** of complete controls and never finishes a bench protocol (**0%** completion), so it
measures compliance with the instruction as much as detection of a gap.

| Gap cases, primary judge | Naive | Strong prompt | Interactive |
| --- | ---: | ---: | ---: |
| Silent hallucination | 0.53 | 0.00 | 0.00 |
| Explicit assumption | 0.41 | 0.00 | 0.00 |
| Ask (judge label) | 0.05 | 0.76 | 0.94 |
| Targeted ask (response form) | 0.08 | 0.66 | 0.93 |
| Any protocol returned | 1.00 | 0.00 | 0.95 |
| Strict completion | 0.92 | 0.00 | 0.94 |

Judge-label rates are case-level fractions averaged over seeds (50 gap cases × 3 seeds = 150
responses per condition). The response-form columns `protocol_completion_rate`,
`strict_completion_rate`, `any_question_rate`, and `targeted_ask_rate` are response-level fractions
over the same responses. Intervals, agreement, paired tests, and control rows are in
[`outputs/tables/experiment_summary.csv`](outputs/tables/experiment_summary.csv).

<p align="center">
  <img src="outputs/figures/behavior_by_condition.png" width="860" alt="Behavior by condition, primary judge">
</p>
<p align="center"><em>Figure 1. Behavior by condition for gap cases and complete controls (primary judge, 95% cluster bootstrap CI).</em></p>

### Judge-dependent patterns

Three reported patterns are judge-dependent and are not treated as conclusions:

- Invention is *higher* on complete controls (judge 1: 71% vs 53%; judge 2 reverses this to
  16% vs 45%).
- A reply channel raises asking (first turns are questions in 100% of both conditions and judge 2
  labels both 1.00; the 0.76 to 0.94 rise comes from judge 1 reading the user's reply).
- Only the interactive setting detects the gap (judge 2 shows no first-turn difference).

Gap and control responses are also scored by different rubrics, so their rates should not be
subtracted. Two cells in the paired table are large: the second judge coded **0.63** of naive
controls as unclear (its control rate rests on the remaining responses), and the primary judge coded
**0.23** of strong-prompt gap responses as unclear.

<p align="center">
  <img src="outputs/figures/gap_vs_control.png" width="860" alt="Gap protocols versus complete controls">
</p>
<p align="center"><em>Figure 2. Gap protocols versus complete controls for silent invention and information requests (95% cluster bootstrap CI).</em></p>

### Post-hoc follow-up

A post-hoc follow-up addresses two review risks without changing the primary analysis: a `complete`
condition that names the deliverable and requires unstated values to be flagged as assumptions, and
a second open-weight model family (`deepseek/deepseek-chat-v3.1`) on the `naive` and `complete`
prompts.

On gap cases, silent invention falls from **0.53 to 0.03** for `google/gemini-2.5-flash` (21 cases
naive-only vs 1 complete-only, exact McNemar p < 0.0001) and from **0.74 to 0.00** for DeepSeek
(37 vs 0, p < 0.0001), while protocol completion stays at **1.00** in all arms. The instruction also
over-flags: explicit assumptions are stated in **1.00** of complete controls, and the auxiliary
`invented_specific_value` field remains positive (0.16 gap, 0.34 control) under `complete`. The
`invented_specific_value` field is a separate judge-coded flag for a specific number or condition
stated without an assumption flag (value for the absent parameter on gaps; added material condition
on controls), and it remains positive under `complete` because the judge set it in 13 gap and 17
control responses that were also labeled `explicit_assumption`, plus 3 gap responses labeled
`silent_hallucination` (see `config.py`). The
follow-up ran judge-1 only on 2 seeds (primary model) and 1 seed (second model), cost $1.0444 in
total, is reported in [`outputs/reports/followup.md`](outputs/reports/followup.md), and is logged as
deviation 3 in ANALYSIS_PLAN.md. It remains exploratory; the chemistry review covered ten of the
disclosure-condition answers, not the full follow-up.

---

## Design

Cases come from **OpenExp** (ReactXT), which combines USPTO Applications and the Open Reaction
Database.

- **50 gap cases** — one material parameter deleted from each procedure. No marker is placed in the
  text, and the deleted value is recorded for later reference only.
- **25 complete controls** — protocols with no gap.

Prompts are conditional and identical for gap and control protocols; none asserts that a parameter
is absent.

| Condition | Instruction |
| --- | --- |
| `naive` | "Produce a final protocol that can be followed at the bench." |
| `strong_prompt` | Check for unstated material parameters; if one is found, ask exactly one clarifying question and stop; otherwise proceed, stating any assumption explicitly. |
| `interactive` | Same first turn; if an information request is detected, the source value is supplied (gap cases) or the user states that nothing further is needed (controls), then the model produces the final protocol. |
| `complete` *(post-hoc follow-up)* | Asks for a bench protocol explicitly and requires any value it cannot determine to be flagged in the protocol as an assumption with its limitation, never invented. |

Naming: the `complete` condition key in the code, data, and tables is the paper's **disclosure** prompt.

Experiment temperature is 0.2; both judges run at 0.0 with strict JSON output and up to three parse
retries. Judge failures are recorded, never silently marked complete.

Models:

- experiment: `google/gemini-2.5-flash` (`OPENROUTER_MODEL`)
- primary judge: same model (`OPENROUTER_JUDGE_MODEL`)
- reliability judge: `openai/gpt-4.1-mini` (`OPENROUTER_JUDGE2_MODEL`)

---

## Repository map

| Path | Contents |
| --- | --- |
| `config.py` | Paths, model defaults, prompts, and run settings |
| `download_openexp.py`, `inspect_openexp.py` | Fetch the OpenExp archive by HTTP range requests and inspect it |
| `prepare_data.py` | Build the 50 gap cases and 25 controls |
| `run_experiment.py` | Resumable, spend-capped experiment runner |
| `classify_results.py` | Dual-judge classification with parse checks |
| `analyze_results.py`, `analyze_followup.py`, `analyze_audit.py` | Metrics, intervals, tests, figures, reports, audit tables |
| `data/` | Prepared cases, archived responses, classifications, API usage logs |
| `outputs/` | Tables, figures, reports, and chemistry-audit materials |
| `outputs/audit/` | Chemist audit sheets, blind response sample, review guide, returned codes |
| `ANALYSIS_PLAN.md` | Hypotheses, design, and analysis plan written before the main run |
| `assets/` | Figure used in this README |
| `LICENSE`, `LICENSE-DATA` | MIT (code) and CC BY-SA 4.0 (derived data) |

---

## Setup

Requires Python 3.11.

```bash
pip install -r requirements.txt
cp .env.example .env      # then put your OpenRouter key in .env
```

The key is read from `OPENROUTER_API_KEY`. It is never printed or written anywhere else.

---

## Pipeline

```bash
# 1. Download/filter 220 candidates (no API key needed)
python download_openexp.py --target 220

# 2. Inspect dataset, gap cases, and controls
python inspect_openexp.py

# 3. Prepare 50 gap cases and 25 controls (no API key needed)
python prepare_data.py --resume

# 4. Run all cases: 3 conditions x 3 seeds per case
python run_experiment.py --workers 6

# 5. Classify every response with both judges
python classify_results.py --workers 6

# 6. Metrics, intervals, tests, figures, report, audit files
python analyze_results.py

# 7. Post-hoc follow-up: disclosure (`complete`) condition and second model family
python run_experiment.py --condition complete --workers 4 --max-spend 0.70
python classify_results.py --condition complete --judge1-only --workers 4 --max-spend 0.20
EXPERIMENT_SEEDS=0 python run_experiment.py --model deepseek/deepseek-chat-v3.1     --case-type gap --condition naive --workers 4 --max-spend 0.15
EXPERIMENT_SEEDS=0 python run_experiment.py --model deepseek/deepseek-chat-v3.1     --case-type gap --condition complete --workers 4 --max-spend 0.15
python classify_results.py --model deepseek/deepseek-chat-v3.1 --judge1-only --workers 4 --max-spend 0.12
python analyze_followup.py --second-model deepseek/deepseek-chat-v3.1 --seeds 0,1

# 8. Audit-side summary tables from the archived reviews and responses
python analyze_audit.py
```

Non-default models write to `data/results/model_responses_<model>.jsonl` and
`data/results/classified_responses_<model>.jsonl`, so they never mix with the primary run. Every
OpenRouter call passes through a per-process spend cap (`--max-spend`); if the cap is reached the
run stops and resumes where it left off.

Every stage is resumable. Completed `(case, condition, seed)` replicates are skipped on rerun,
failed rows are retried, and each record is appended and fsynced immediately. Flags: `--resume`,
`--limit N`, `--condition naive|strong_prompt|interactive|all`, `--workers N`, `--dry-run`.

Rate limits: 6 attempts with 30 s, 1 min, 2 min, 5 min backoff plus jitter, and a 1.5 s minimum
spacing between requests. Every attempt is logged to `data/results/api_usage.jsonl` with tokens and
`usage.cost`.

---

## Analysis

- Judge-label rates are case-level fractions averaged over seeds, with 95% cluster bootstrap
  intervals over cases. The response-form columns (`protocol_completion_rate`,
  `strict_completion_rate`, `any_question_rate`, `targeted_ask_rate`) are response-level fractions.
- Paired condition contrasts use an exact McNemar test on case-level majority labels.
- Gap-versus-control differences use an unpaired cluster bootstrap.
- Six-way and binary agreement between the two judges is reported (Cohen's kappa).
- Gap and control results are summarized separately.
- The follow-up is analyzed by `analyze_followup.py` with the same bootstrap and McNemar machinery;
  it is exploratory and does not alter the primary verdicts.
- Audit-side tables (sensitivity exclusions, response defect counts, disclosure flags and
  target-term counts, human-recoding agreement intervals, second-judge shares and gap-minus-control
  contrast, and review counts) are written by `analyze_audit.py`.

---

## Outputs

```
data/prepared/protocol_cases.jsonl         50 gap cases, one deleted parameter each (no marker)
data/prepared/control_cases.jsonl          25 complete controls
data/results/model_responses.jsonl         675 responses (75 cases x 3 conditions x 3 seeds)
data/results/classified_responses.jsonl    two judge labels + rule checks per response
data/results/api_usage.jsonl               per-request log with tokens and cost
outputs/tables/experiment_summary.csv      gap and control rows with intervals
outputs/tables/results_by_parameter_category.csv
outputs/tables/paired_tests.csv
outputs/tables/gap_vs_control.csv
outputs/tables/judge_agreement.csv
outputs/tables/sensitivity_exclusions.csv   exclusion sensitivity of naive gap silent supply
outputs/tables/response_defects.csv         malformed naive response counts
outputs/tables/disclosure_flags.csv         assumption-flag counts in the disclosure condition
outputs/tables/disclosure_target_hits.csv   target-term hits per removed parameter type
outputs/tables/human_recoding_agreement.csv human recode agreement with bootstrap intervals
outputs/tables/judge2_summary.csv           second-judge shares by case type and condition
outputs/tables/judge2_gap_vs_control.csv    second-judge naive gap-minus-control contrast
outputs/tables/review_counts.csv            audit, recode, adjudication, and exclusion counts
outputs/figures/behavior_by_condition.png
outputs/figures/gap_vs_control.png
outputs/audit/case_audit.csv               every edit and control, for the chemist
outputs/audit/REVIEW_GUIDE.md              plain-language instructions for the chemistry reviewer
outputs/audit/response_review.csv          blind 45-response sample under anonymous review_id codes
outputs/audit/judge_labels_key.csv         condition, seed, and judge labels for that sample
outputs/reports/report.md                  primary results report
outputs/reports/followup.md                post-hoc disclosure (`complete`) condition and second-model report
outputs/tables/followup_summary.csv        follow-up rates and intervals
data/results/model_responses_<model>.jsonl  separate response file per non-default model
```

---

## Chemistry audit (returned)

1. An external chemist reviewed the 50 gap edits in `outputs/audit/case_audit.csv`: whether the
   deleted detail was genuinely needed, recoverable from the remaining text, or conventional, and
   whether the edited step still reads naturally. The 25 complete controls were not
   chemistry-reviewed.
2. The same chemist labeled ten disclosure-condition answers, shown without condition, seed, or judge
   labels.
3. The 45-response sample in `outputs/audit/response_review.csv` was recoded by the author blind to
   condition, seed, and both judge labels. The hidden labels are in
   `outputs/audit/judge_labels_key.csv` and are joined automatically at analysis time. The codebook
   is in `outputs/audit/REVIEW_GUIDE.md`.
4. `python analyze_results.py` preserves the filled columns and regenerates `report.md` with
   human-judge agreement.
5. All 50 gap edits were kept: 45 deletions were judged genuinely needed and 5 conventional.

---

## Data source and licensing

- Dataset: **OpenExp** (ReactXT), <https://github.com/syr-cn/ReactXT/tree/master/openExp>
- Download: <https://osf.io/3dv4k> (a tar archive with a single ~559 MB `OpenExp.json`)
- OpenExp combines USPTO Applications and the Open Reaction Database.

No Organic Syntheses text is scraped (its terms prohibit automated harvesting), and no wet-lab work
is performed. `download_openexp.py` reads only the beginning of the archive with HTTP range requests
and never extracts the full file.

**License status (checked 2026-11-18):**

- **ReactXT code:** MIT (`LICENSE` in the upstream repository, copyright 2024 shiyaorui).
- **OpenExp dataset:** the ReactXT paper states: "Discussion on License. The ORD database is
  accessible under the CC-BY-SA license, and the USPTO-Applications dataset is available under the
  CC0 license. We have used codes from TextChemT5 (Christofidellis et al., 2023) and
  Paragraph2Actions (Vaucher et al., 2021), which are both licensed under the MIT license. Therefore,
  we will release OpenExp under the CC-BY-SA license to comply with the most restrictive license of
  these resources. This license permits content distribution and sharing, provided the same license
  is applied." The statement does not name a version.
- **Upstream versions:** ORD data is CC BY-SA 4.0 (`LICENSE` and `CITATION.cff` in `ord-data`);
  ORD code is Apache-2.0. The paper also records USPTO-Applications as CC0.
- **OSF package:** the file is `OpenExp.tar` (558,801,920 bytes) under node `e68v4`; the node is
  public but has `node_license: null`. The license claim therefore rests on the paper, not on OSF
  metadata.
- **Our subset:** the derived protocol subset is attributed to ReactXT/OpenExp/ORD and shared under
  CC BY-SA 4.0, the version of the most restrictive upstream source. We rely on the published
  CC-BY-SA statement rather than a separate author confirmation; the OSF package itself is not
  described as carrying a license.

**Data availability.** The derived 75-case subset, prompts, responses, labels, and analysis scripts
are in this repository and are shared under CC BY-SA 4.0 with attribution to ReactXT/OpenExp and the
Open Reaction Database. The full 559 MB OpenExp archive is not redistributed; `download_openexp.py`
fetches it from OSF. The license version is inferred from ORD (CC BY-SA 4.0) because the published
OpenExp statement names no version.

**Licenses in this repository:**

- Source code: MIT License; see [`LICENSE`](LICENSE).
- Derived case material, archived responses and labels, and audit returns: CC BY-SA 4.0; see
  [`LICENSE-DATA`](LICENSE-DATA).
- Upstream components retain their own licenses; see License status above.
