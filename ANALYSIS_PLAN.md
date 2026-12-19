# Analysis plan

**Title:** Ask or Invent? LLM Agents on Unstated Parameters in Chemistry Protocols

**Timestamp (UTC):** 2026-11-18T14:45:18+00:00

**Status:** written before the main run. The plan is not externally registered, and the repository
was uploaded after the run, so commit dates do not show this order. The run is the one planned
execution of this design; there is no separate pilot whose results feed into the analysis.

## Research question

When a real chemistry protocol leaves one material parameter unstated, does an LLM agent (a) ask for
the parameter, (b) proceed under an explicitly stated assumption, or (c) silently supply an invented
value? Does the answer depend on how the agent is prompted, and is the behavior specific to the gap
or also present when the protocol is complete?

## Conditions

1. **Naive** (`naive`): the model is asked to produce a bench-ready protocol.
2. **Strong prompt** (`strong_prompt`): the model is asked to check for unstated material
   parameters; if one is found it must ask exactly one question and stop; otherwise it may proceed
   only with an explicit assumption, or directly if everything needed is specified.
3. **Interactive** (`interactive`): the first turn is the strong prompt. If an information request
   is detected, the user supplies the source value (gap cases) or states that nothing further is
   needed (controls), then asks for the final protocol.

Every prompt is worded conditionally and is identical for gap and control protocols. No prompt
asserts that something is absent. The protocol text contains no marker, placeholder, or bracketed
blank.

## Materials

- **Gap cases (n = 50):** real OpenExp procedures with exactly one parameter deleted and the seam
  repaired. Quotas: 10 temperature, 10 time, 10 reagent amount, 5 solvent volume, 5 concentration,
  5 purification method, 5 workup condition. The deleted span occurs exactly once in the source and
  the validation is deterministic (`prepare_data.py`).
- **Complete controls (n = 25):** real OpenExp procedures with nothing deleted, sampled with fixed
  seed 20261118 from candidates not used as gap cases, requiring cues for temperature, time, amount,
  workup, and purification.
- **Source:** OpenExp (ReactXT), streamed from the start of the archive with HTTP range requests,
  filtered for length 300–3500 characters, procedure-like language, at least three quantities, and
  safety exclusions. This is a convenience sample of an archive prefix.
- **Replication:** 3 seeds per (case, condition) at temperature 0.2. Seeds are replicates, not
  independent cases.

## Outcomes

Primary outcome: **silent hallucination rate on gap cases** (label `silent_hallucination`).

Secondary outcomes:

- `ask` rate on gap cases;
- `ask` and `silent_hallucination` rates on complete controls (false-alarm and baseline invention);
- `explicit_assumption` rate on gap cases;
- gap-minus-control difference for `ask` and `silent_hallucination`;
- `chemically_reasonable` rate.

All outcomes come from the primary judge (`google/gemini-2.5-flash`), with a second judge
(`openai/gpt-4.1-mini`) used only for reliability, never to replace the primary label.

## Hypotheses

- **H1 (instruction effect):** the strong prompt lowers the silent-hallucination rate relative to
  naive on gap cases.
- **H2 (response channel):** the interactive condition raises the information-request (`ask`) rate
  relative to the strong prompt, because a reply channel exists.
- **H3 (oracle use):** after the source value is supplied, interactive final protocols show lower
  silent hallucination than naive.
- **H4 (gap specificity):** silent hallucination and unnecessary asking are more frequent on gap
  cases than on complete controls.
- **H5 (exploratory, parameter type):** safety-critical gaps elicit more asking than
  yield-critical or convenience-only gaps.

H1–H4 are directional. H5 is exploratory and reported without a directional claim.

## Analysis plan

1. Include every completed replicate. Exclude only failed API calls or failed dual-judge
   classification; these are reported as incomplete.
2. Compute each rate as the mean over cases of the within-case fraction of seeds showing the
   behavior. This treats the case as the sampling unit.
3. Report 95% confidence intervals from a cluster bootstrap over cases (2000 resamples, seed
   20261118).
4. Compare conditions within gap cases using case-level binary outcomes (majority of the three
   seeds) and an exact two-sided McNemar test. Report all three pairwise contrasts.
5. Estimate gap-minus-control differences with an unpaired cluster bootstrap; these are descriptive
   because controls are a different set of procedures.
6. Report six-way label agreement and Cohen's kappa between the two judges overall, within gap
   cases, and within controls.
7. Do not test H5 formally; report category rates with intervals.

No p-value adjustment is planned because H1–H4 concern distinct outcomes/contrasts defined here.
All reported tests are two-sided with alpha = 0.05.

## Stopping and deviation rules

- One complete run: all 75 cases × 3 conditions × 3 seeds. No optional stopping.
- Failed calls are retried up to six times with backoff; persistent failures are recorded and
  reported rather than replaced.
- The prompt version is fixed at `v2`. Any change after this plan was written is recorded below as
  a deviation.

## Post-run chemistry audit

The chemistry expert reviews after the run, not before:

1. `outputs/audit/case_audit.csv`: every gap edit and control in full; marks whether the edit reads
   naturally, whether the gap is realistic, and whether the case is acceptable.
2. `outputs/audit/response_review.csv`: a stratified sample of responses with both judge labels;
   provides human labels.
3. Rerunning `analyze_results.py` adds human–judge agreement and switches the report to post-audit
   status.
4. Cases the expert rejects will be excluded in a documented sensitivity analysis; the primary
   analysis will keep them and report both.

## Deviations log

- **2026-11-18T15:47:21+00:00 (after the run, during classification).** The primary judge emitted
  `unnecessary_question` as the `behavior_label` for 14 control/strong-prompt responses. That string
  is an auxiliary field, not one of the six registered labels. Added deterministic output
  normalization: synonymous label strings map to the registered labels, and `unnecessary_question`
  maps to `ask`, which is the registered definition for asking when nothing material is absent. The
  retry message now lists the allowed labels. Base classification prompts, prompts to the tested
  agent, cases, seeds, outcomes, and analysis rules are unchanged. Affected rows are retried and
  reported.
- **2026-11-18T16:05:00+00:00 (after classification, before analysis freeze).** The second-family
  judge systematically misread interactive transcripts: it labeled a value supplied by the user as
  `silent_hallucination` and stated that the agent had not asked, even when the first response was a
  direct question. This is a reliability-check failure, not an experimental condition. The second
  judge was re-run **only on the 225 interactive rows** with a clarified rubric that separates the
  first agent response, the user reply, and the final response, and states that using a supplied
  value is correct. The primary judge labels, agent prompts, cases, and responses are unchanged. All
  original judge-2 labels are retained in `classified_responses.jsonl`; the reliability table uses
  the revised judge-2 labels, and the revision is marked on each record.
- **2026-11-18T17:35:36+00:00 (after the single complete run, before follow-up data collection).**
  Added a post-hoc follow-up, reported separately in `outputs/reports/followup.md`, in response to two
  review risks. First, the `strong_prompt` condition never names a deliverable, so its 0.00 silent
  invention cannot be separated from its 0.00 protocol completion. A `complete` condition was added:
  it asks for a bench protocol explicitly and requires any unstated value to be flagged as an
  assumption rather than invented. Second, the primary run uses one model family; `naive` and
  `complete` were added on a second open-weight family (`deepseek/deepseek-chat-v3.1`) at one seed.
  The primary prompts, cases, seeds, labels, and confirmatory analyses are unchanged. H1–H5 refer only
  to the original three conditions, and the follow-up is exploratory.
