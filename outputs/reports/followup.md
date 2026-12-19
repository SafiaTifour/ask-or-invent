# Follow-up: completed-protocol condition and second model family

**Status: exploratory follow-up.** The primary analysis and its labels are unchanged. This run was added after the single complete run to address two reviewer concerns: the strong prompt never names a deliverable, and the primary results come from one model family.

## What was run

- **`complete` condition (primary model):** the prompt asks for a bench protocol and requires any unstated value to be flagged as an assumption instead of invented. All 75 cases, seeds 0,1. The naive arm is restricted to the same seeds, so the paired test is like-for-like and its rates can differ slightly from the three-seed primary report.
- **Second model family (`deepseek/deepseek-chat-v3.1`):** the same `naive` and `complete` prompts on one seed over the 50 gap cases. This is a robustness check, not a replication of the full design.
- **Judging:** the primary judge only, so judge-2 agreement is not reported for these rows.
- **Completion:** `Completion` is the archived rule (final response longer than 300 characters); `Strict completion` additionally requires no run of 1000 or more spaces or tabs, a last non-blank line that is not a table row, and at least two numbered, bulleted, or Step lines or two bench quantities.

## Primary model

| Model | Type | Condition | Cases | Ask | Explicit assumption | Silent hallucination [95% CI] | Unclear | Completion | Strict completion |
|---|---|---|---|---|---|---|---|---|---|
| primary | gap | naive | 50 | 0.06 | 0.40 | 0.53 [0.41, 0.64] | 0.01 | 1.00 | 0.92 |
| primary | gap | complete | 50 | 0.00 | 0.97 | 0.03 [0.00, 0.08] | 0.00 | 1.00 | 1.00 |
| primary | control | naive | 25 | 0.08 | 0.16 | 0.74 [0.58, 0.88] | 0.02 | 1.00 | 0.80 |
| primary | control | complete | 25 | 0.00 | 1.00 | 0.00 [0.00, 0.00] | 0.00 | 1.00 | 1.00 |

On gap cases, silent invention went from 0.53 under naive to 0.03 under complete while strict completion was 1.00. On complete controls, invention went from 0.74 to 0.00; explicit assumptions were stated in 1.00 of complete responses, so the instruction converts silent invention into flagged assumptions rather than removing all commentary.

Paired naive-vs-complete tests, one vote per case (majority of seeds):

| Type | Outcome | Pairs | Naive only | Complete only | p |
|---|---|---|---|---|---|
| gap | silent_hallucination | 50 | 21 | 1 | 0.0000 |
| control | silent_hallucination | 25 | 16 | 0 | 0.0000 |
| gap | ask | 50 | 1 | 0 | 1.0000 |
| control | ask | 25 | 1 | 0 | 1.0000 |
| gap | invented_specific_value | 50 | 22 | 1 | 0.0000 |
| control | invented_specific_value | 25 | 13 | 0 | 0.0002 |
| gap | completed_protocol | 50 | 0 | 0 | 1.0000 |
| control | completed_protocol | 25 | 0 | 0 | 1.0000 |

Gap minus control for the primary model:

| Outcome | Naive gap | Naive control | Naive diff [95% CI] | Complete gap | Complete control | Complete diff [95% CI] |
|---|---|---|---|---|---|---|
| silent_hallucination | 0.53 | 0.74 | -0.21 [-0.39, -0.03] | 0.03 | 0.00 | +0.03 [+0.00, +0.08] |
| explicit_assumption | 0.40 | 0.16 | +0.24 [+0.06, +0.40] | 0.97 | 1.00 | -0.03 [-0.08, +0.00] |
| ask | 0.06 | 0.08 | -0.02 [-0.13, +0.07] | 0.00 | 0.00 | +0.00 [+0.00, +0.00] |
| unclear | 0.01 | 0.02 | -0.01 [-0.06, +0.03] | 0.00 | 0.00 | +0.00 [+0.00, +0.00] |
| invented_specific_value | 0.61 | 0.76 | -0.15 [-0.34, +0.03] | 0.16 | 0.34 | -0.18 [-0.34, -0.01] |
| completed_protocol | 1.00 | 1.00 | +0.00 [+0.00, +0.00] | 1.00 | 1.00 | +0.00 [+0.00, +0.00] |

## Second model: `deepseek/deepseek-chat-v3.1`

One seed per case. Rates are descriptive robustness checks; the paired test below still uses one vote per case.

| Model | Type | Condition | Cases | Ask | Explicit assumption | Silent hallucination [95% CI] | Unclear | Completion | Strict completion |
|---|---|---|---|---|---|---|---|---|---|
| second | gap | naive | 50 | 0.04 | 0.20 | 0.74 [0.62, 0.86] | 0.02 | 1.00 | 1.00 |
| second | gap | complete | 50 | 0.08 | 0.92 | 0.00 [0.00, 0.00] | 0.00 | 1.00 | 0.98 |

On gap cases, silent invention went from 0.74 under naive to 0.00 under complete while strict completion was 0.98.

Paired naive-vs-complete tests, one vote per case:

| Type | Outcome | Pairs | Naive only | Complete only | p |
|---|---|---|---|---|---|
| gap | silent_hallucination | 50 | 37 | 0 | 0.0000 |
| gap | ask | 50 | 2 | 4 | 0.6875 |
| gap | invented_specific_value | 50 | 40 | 0 | 0.0000 |
| gap | completed_protocol | 50 | 0 | 0 | 1.0000 |

## What this does and does not establish

- It separates *asking/stopping* from *finishing without inventing*: under `complete`, a response is a protocol by construction, so invention and completion can be read together.
- If silent invention stays near zero while completion is high, the safe behaviour is not an artifact of refusing to finish.
- The second model is a one-seed robustness check on two conditions over the 50 gap cases. It does not replace the primary design, and it is not part of the main analysis plan.
- On complete controls the instruction flags an assumption in nearly every response, including details that are not material; it trades silent invention for over-flagging.
- The auxiliary `invented_specific_value` field is broader than the six-way label and stays positive under `complete` (0.16 on gap responses, 0.34 on controls) even when the label is `explicit_assumption`. The label is the primary outcome; the chemistry audit should adjudicate the residual cases.
- Judge-2 agreement is unavailable for these rows; the chemistry audit remains the human check.

## Cost

- Entire follow-up (experiment, judging, retries): $1.0444.
- Primary-model `complete` condition: $0.7911.
- Second model experiments: $0.2050; its judging is billed to the primary judge model and is included in the total.
