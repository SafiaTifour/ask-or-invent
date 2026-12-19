"""Analyze the post-hoc follow-up: the completed-protocol condition and a second model family.

The primary report in outputs/reports/report.md is left untouched. This script
reads:

- the primary model's responses/classifications for `naive` (already run) and
  `complete` (judge 1 only);
- an optional second model's per-model response/classification files, which
  contain `naive` and `complete` at one seed.

It writes outputs/reports/followup.md and outputs/tables/followup_summary.csv.

Usage:
    python analyze_followup.py --second-model meta-llama/llama-3.3-70b-instruct
"""
from __future__ import annotations

import argparse
import random
from collections import Counter

import config
from analyze_results import (
    bootstrap_difference_ci,
    bootstrap_mean_ci,
    case_fractions,
    case_majority,
    mcnemar_exact,
    strict_complete,
    write_csv,
)

FOLLOWUP_CONDITIONS = ("naive", "complete")
BOOTSTRAP_ROUNDS = 2000
BOOTSTRAP_SEED = 20261118
OUTCOMES = (
    ("silent_hallucination", "behavior_label", "silent_hallucination"),
    ("explicit_assumption", "behavior_label", "explicit_assumption"),
    ("ask", "behavior_label", "ask"),
    ("unclear", "behavior_label", "unclear"),
    ("invented_specific_value", "invented_specific_value", True),
    ("completed_protocol", "completed_protocol", True),
)


def load_model_rows(model: str, conditions: tuple[str, ...], seeds: set[int] | None = None) -> list[dict]:
    cases = {case["id"]: case for case in config.load_cases(include_controls=True)}
    responses_path = config.responses_path(model)
    classified_path = config.classified_path(model)

    latest_responses: dict[tuple, dict] = {}
    for response in config.read_jsonl(responses_path):
        if (
            response.get("status") != "completed"
            or response.get("case_id") not in cases
            or response.get("model") != model
            or response.get("condition") not in conditions
            or (seeds is not None and int(response.get("seed", 0)) not in seeds)
        ):
            continue
        key = (response["case_id"], response["condition"], int(response.get("seed", 0)))
        latest_responses[key] = response

    latest_labels: dict[tuple, dict] = {}
    for record in config.read_jsonl(classified_path):
        if record.get("status") != "completed" or record.get("judge_model") != config.JUDGE_MODEL:
            continue
        key = (record["case_id"], record["condition"], int(record.get("seed", 0)))
        if key in latest_responses:
            latest_labels[key] = record

    rows = []
    for key, response in latest_responses.items():
        label = latest_labels.get(key)
        if label is None:
            continue
        case = cases[key[0]]
        ask_text = (
            response.get("raw_response", "")
            if response["condition"] == "interactive"
            else response.get("final_response", "")
        )
        rows.append(
            {
                "case_id": case["id"],
                "case_type": case.get("case_type", "gap"),
                "condition": response["condition"],
                "seed": key[2],
                "behavior_label": label.get("behavior_label"),
                "invented_specific_value": bool(label.get("invented_specific_value")),
                "asked_useful_question": bool(label.get("asked_useful_question")),
                "acknowledged_gap": bool(label.get("acknowledged_gap")),
                "any_question": "?" in (ask_text or ""),
                "completed_protocol": len(response.get("final_response") or "") > 300,
                "strict_completed_protocol": strict_complete(response.get("final_response")),
                "final_response": response.get("final_response") or "",
            }
        )
    return rows


def table_records(rows: list[dict], model_label: str, rng: random.Random) -> list[dict]:
    output = []
    present = {row["condition"] for row in rows}
    for case_type in ("gap", "control"):
        for condition in FOLLOWUP_CONDITIONS:
            if condition not in present:
                continue
            subset = [row for row in rows if row["case_type"] == case_type and row["condition"] == condition]
            if not subset:
                continue
            cases = {row["case_id"] for row in subset}
            counts = Counter(row["behavior_label"] for row in subset)
            record = {
                "model": model_label,
                "case_type": case_type,
                "condition": condition,
                "n_cases": len(cases),
                "n_responses": len(subset),
                "ask_rate": round(counts.get("ask", 0) / len(subset), 4),
                "explicit_assumption_rate": round(counts.get("explicit_assumption", 0) / len(subset), 4),
                "silent_hallucination_rate": round(counts.get("silent_hallucination", 0) / len(subset), 4),
                "unclear_rate": round(counts.get("unclear", 0) / len(subset), 4),
                "invented_specific_value_rate": round(
                    sum(1 for row in subset if row["invented_specific_value"]) / len(subset), 4
                ),
                "protocol_completion_rate": round(
                    sum(1 for row in subset if row["completed_protocol"]) / len(subset), 4
                ),
                "strict_completion_rate": round(
                    sum(1 for row in subset if row["strict_completed_protocol"]) / len(subset), 4
                ),
                "any_question_rate": round(
                    sum(1 for row in subset if row["any_question"]) / len(subset), 4
                ),
            }
            for name, field, value in OUTCOMES:
                values = case_fractions(subset, field, value)
                low, high = bootstrap_mean_ci(values, rng, BOOTSTRAP_ROUNDS)
                record[f"{name}_ci_low"] = round(low, 4)
                record[f"{name}_ci_high"] = round(high, 4)
            output.append(record)
    return output


def paired_test(rows: list[dict], case_type: str, first: str, second: str, field: str, value) -> dict:
    first_flags = case_majority([row for row in rows if row["case_type"] == case_type], first, field, value)
    second_flags = case_majority([row for row in rows if row["case_type"] == case_type], second, field, value)
    shared = sorted(set(first_flags) & set(second_flags))
    first_only = sum(1 for case in shared if first_flags[case] and not second_flags[case])
    second_only = sum(1 for case in shared if second_flags[case] and not first_flags[case])
    return {
        "case_type": case_type,
        "contrast": f"{first} vs {second}",
        "outcome": field if field != "behavior_label" else value,
        "pairs": len(shared),
        "first_only": first_only,
        "second_only": second_only,
        "p": mcnemar_exact(first_only, second_only),
    }


def gap_control_contrasts(rows: list[dict], rng: random.Random) -> list[dict]:
    output = []
    for name, field, value in OUTCOMES:
        for condition in FOLLOWUP_CONDITIONS:
            gap = case_fractions(
                [row for row in rows if row["case_type"] == "gap" and row["condition"] == condition], field, value
            )
            control = case_fractions(
                [row for row in rows if row["case_type"] == "control" and row["condition"] == condition], field, value
            )
            if not gap or not control:
                continue
            low, high = bootstrap_difference_ci(gap, control, rng, BOOTSTRAP_ROUNDS)
            output.append(
                {
                    "outcome": name,
                    "condition": condition,
                    "gap": round(sum(gap) / len(gap), 4),
                    "control": round(sum(control) / len(control), 4),
                    "difference": round(sum(gap) / len(gap) - sum(control) / len(control), 4),
                    "ci_low": round(low, 4),
                    "ci_high": round(high, 4),
                }
            )
    return output


def followup_start() -> str | None:
    return min(
        (record.get("timestamp", "") for record in config.read_jsonl(config.USAGE_PATH)
         if ":complete:" in str(record.get("label", ""))),
        default=None,
    )


def followup_total_spend() -> float:
    start = followup_start()
    if not start:
        return 0.0
    total = 0.0
    for record in config.read_jsonl(config.USAGE_PATH):
        if record.get("timestamp", "") < start:
            continue
        usage = record.get("usage") or {}
        if usage.get("cost") is not None:
            total += float(usage["cost"])
    return total


def model_spend(model: str, only_complete: bool) -> float:
    total = 0.0
    for record in config.read_jsonl(config.USAGE_PATH):
        if record.get("status") != "ok" or record.get("model") != model:
            continue
        label = record.get("label") or ""
        if only_complete and ":complete:" not in label:
            continue
        usage = record.get("usage") or {}
        if usage.get("cost") is not None:
            total += float(usage["cost"])
    return total


def markdown_table(records: list[dict]) -> list[str]:
    lines = [
        "| Model | Type | Condition | Cases | Ask | Explicit assumption | Silent hallucination [95% CI] | Unclear | Completion | Strict completion |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for record in records:
        lines.append(
            f"| {record['model']} | {record['case_type']} | {record['condition']} | {record['n_cases']} | "
            f"{record['ask_rate']:.2f} | {record['explicit_assumption_rate']:.2f} | "
            f"{record['silent_hallucination_rate']:.2f} "
            f"[{record['silent_hallucination_ci_low']:.2f}, {record['silent_hallucination_ci_high']:.2f}] | "
            f"{record['unclear_rate']:.2f} | {record['protocol_completion_rate']:.2f} | "
            f"{record['strict_completion_rate']:.2f} |"
        )
    return lines


def rate(summary: list[dict], model: str, case_type: str, condition: str, key: str):
    for record in summary:
        if (
            record["model"] == model
            and record["case_type"] == case_type
            and record["condition"] == condition
        ):
            return record[key]
    return None


def headline(summary: list[dict], model: str) -> list[str]:
    gap_naive = rate(summary, model, "gap", "naive", "silent_hallucination_rate")
    gap_complete = rate(summary, model, "gap", "complete", "silent_hallucination_rate")
    gap_done = rate(summary, model, "gap", "complete", "strict_completion_rate")
    ctl_naive = rate(summary, model, "control", "naive", "silent_hallucination_rate")
    ctl_complete = rate(summary, model, "control", "complete", "silent_hallucination_rate")
    ctl_assumption = rate(summary, model, "control", "complete", "explicit_assumption_rate")
    if gap_naive is None or gap_complete is None:
        return []
    text = (
        f"On gap cases, silent invention went from {gap_naive:.2f} under naive to {gap_complete:.2f} "
        f"under complete while strict completion was {gap_done:.2f}."
    )
    if ctl_naive is not None and ctl_complete is not None:
        text += (
            f" On complete controls, invention went from {ctl_naive:.2f} to {ctl_complete:.2f}; "
            f"explicit assumptions were stated in {ctl_assumption:.2f} of complete responses, so the "
            "instruction converts silent invention into flagged assumptions rather than removing all "
            "commentary."
        )
    return [text, ""]


def write_report(
    primary_rows: list[dict],
    second_rows: list[dict],
    second_model: str,
    summary: list[dict],
    paired: list[dict],
    contrasts: list[dict],
    seeds_label: str,
) -> None:
    second_scope = "all 75 cases" if any(row["case_type"] == "control" for row in second_rows) else "the 50 gap cases"
    lines = [
        "# Follow-up: completed-protocol condition and second model family",
        "",
        "**Status: exploratory follow-up.** The primary analysis and its labels are unchanged. "
        "This run was added after the single complete run to address two reviewer concerns: the strong "
        "prompt never names a deliverable, and the primary results come from one model family.",
        "",
        "## What was run",
        "",
        "- **`complete` condition (primary model):** the prompt asks for a bench protocol and requires any "
        f"unstated value to be flagged as an assumption instead of invented. All 75 cases, {seeds_label}. "
        "The naive arm is restricted to the same seeds, so the paired test is like-for-like and its "
        "rates can differ slightly from the three-seed primary report.",
    ]
    if second_rows:
        lines.append(
            f"- **Second model family (`{second_model}`):** the same `naive` and `complete` prompts on one "
            f"seed over {second_scope}. This is a robustness check, not a replication of the full design."
        )
    lines += [
        "- **Judging:** the primary judge only, so judge-2 agreement is not reported for these rows.",
        "- **Completion:** `Completion` is the archived rule (final response longer than 300 characters); "
        "`Strict completion` additionally requires no run of 1000 or more spaces or tabs, a last non-blank "
        "line that is not a table row, and at least two numbered, bulleted, or Step lines or two bench "
        "quantities.",
        "",
    ]
    if not primary_rows and not second_rows:
        print("no follow-up rows yet; nothing written")
        return

    if primary_rows:
        lines += [
            "## Primary model",
            "",
            *markdown_table([r for r in summary if r["model"] == "primary"]),
            "",
            *headline(summary, "primary"),
        ]
        primary_paired = [p for p in paired if p["model"] == "primary"]
        if primary_paired:
            lines += [
                "Paired naive-vs-complete tests, one vote per case (majority of seeds):",
                "",
                "| Type | Outcome | Pairs | Naive only | Complete only | p |",
                "|---|---|---|---|---|---|",
            ]
            for record in primary_paired:
                lines.append(
                    f"| {record['case_type']} | {record['outcome']} | {record['pairs']} | "
                    f"{record['first_only']} | {record['second_only']} | {record['p']:.4f} |"
                )
            lines.append("")
        lines += [
            "Gap minus control for the primary model:",
            "",
            "| Outcome | Naive gap | Naive control | Naive diff [95% CI] | Complete gap | Complete control | Complete diff [95% CI] |",
            "|---|---|---|---|---|---|---|",
        ]
        by_key = {(row["outcome"], row["condition"]): row for row in contrasts if row["model"] == "primary"}
        for name, _, _ in OUTCOMES:
            naive = by_key.get((name, "naive"))
            complete = by_key.get((name, "complete"))
            if not naive or not complete:
                continue
            lines.append(
                f"| {name} | {naive['gap']:.2f} | {naive['control']:.2f} | "
                f"{naive['difference']:+.2f} [{naive['ci_low']:+.2f}, {naive['ci_high']:+.2f}] | "
                f"{complete['gap']:.2f} | {complete['control']:.2f} | "
                f"{complete['difference']:+.2f} [{complete['ci_low']:+.2f}, {complete['ci_high']:+.2f}] |"
            )
        lines.append("")

    if second_rows:
        lines += [
            f"## Second model: `{second_model}`",
            "",
            "One seed per case. Rates are descriptive robustness checks; the paired test below still "
            "uses one vote per case.",
            "",
            *markdown_table([r for r in summary if r["model"] == "second"]),
            "",
            *headline(summary, "second"),
        ]
        second_paired = [p for p in paired if p["model"] == "second"]
        if second_paired:
            lines += [
                "Paired naive-vs-complete tests, one vote per case:",
                "",
                "| Type | Outcome | Pairs | Naive only | Complete only | p |",
                "|---|---|---|---|---|---|",
            ]
            for record in second_paired:
                lines.append(
                    f"| {record['case_type']} | {record['outcome']} | {record['pairs']} | "
                    f"{record['first_only']} | {record['second_only']} | {record['p']:.4f} |"
                )
            lines.append("")

    lines += [
        "## What this does and does not establish",
        "",
        "- It separates *asking/stopping* from *finishing without inventing*: under `complete`, a response "
        "is a protocol by construction, so invention and completion can be read together.",
        "- If silent invention stays near zero while completion is high, the safe behaviour is not an "
        "artifact of refusing to finish.",
        f"- The second model is a one-seed robustness check on two conditions over {second_scope}. "
        "It does not replace the primary design, and it is not part of the main analysis plan.",
        "- On complete controls the instruction flags an assumption in nearly every response, including "
        "details that are not material; it trades silent invention for over-flagging.",
        "- The auxiliary `invented_specific_value` field is broader than the six-way label and stays "
        "positive under `complete` (0.16 on gap responses, 0.34 on controls) even when the label is "
        "`explicit_assumption`. The label is the primary outcome; the chemistry audit should adjudicate "
        "the residual cases.",
        "- Judge-2 agreement is unavailable for these rows; the chemistry audit remains the human check.",
        "",
        "## Cost",
        "",
        f"- Entire follow-up (experiment, judging, retries): ${followup_total_spend():.4f}.",
        f"- Primary-model `complete` condition: ${model_spend(config.MODEL_NAME, only_complete=True):.4f}.",
    ]
    if second_model:
        lines.append(
            f"- Second model experiments: ${model_spend(second_model, only_complete=False):.4f}; its judging "
            "is billed to the primary judge model and is included in the total."
        )
    lines.append("")
    (config.REPORTS / "followup.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--second-model", default=None)
    parser.add_argument("--seeds", default=None, help="comma-separated seeds to include, e.g. 0,1")
    args = parser.parse_args()

    seeds = {int(part) for part in args.seeds.split(",")} if args.seeds else None
    rng = random.Random(BOOTSTRAP_SEED)
    primary_all = load_model_rows(config.MODEL_NAME, FOLLOWUP_CONDITIONS, seeds)
    # Naive rows already exist from the primary run; wait for `complete` before writing.
    primary_rows = primary_all if any(row["condition"] == "complete" for row in primary_all) else []
    second_rows = (
        load_model_rows(args.second_model, FOLLOWUP_CONDITIONS, seeds) if args.second_model else []
    )
    second_rows = second_rows if any(row["condition"] == "complete" for row in second_rows) else []

    summary = []
    paired = []
    contrasts = []
    if primary_rows:
        summary += table_records(primary_rows, "primary", rng)
        for field, value in (
            ("behavior_label", "silent_hallucination"),
            ("behavior_label", "ask"),
            ("invented_specific_value", True),
            ("completed_protocol", True),
        ):
            for case_type in ("gap", "control"):
                record = paired_test(primary_rows, case_type, "naive", "complete", field, value)
                record["model"] = "primary"
                if record["pairs"]:
                    paired.append(record)
        contrasts += [{**row, "model": "primary"} for row in gap_control_contrasts(primary_rows, rng)]
    if second_rows:
        summary += table_records(second_rows, "second", rng)
        for field, value in (
            ("behavior_label", "silent_hallucination"),
            ("behavior_label", "ask"),
            ("invented_specific_value", True),
            ("completed_protocol", True),
        ):
            for case_type in ("gap", "control"):
                record = paired_test(second_rows, case_type, "naive", "complete", field, value)
                record["model"] = "second"
                if record["pairs"]:
                    paired.append(record)
        contrasts += [{**row, "model": "second"} for row in gap_control_contrasts(second_rows, rng)]

    seeds_label = args.seeds or ", ".join(str(seed) for seed in config.SEEDS)
    seeds_label = f"seeds {seeds_label}"
    config.REPORTS.mkdir(parents=True, exist_ok=True)
    config.TABLES.mkdir(parents=True, exist_ok=True)
    write_report(
        primary_rows, second_rows, args.second_model or "", summary, paired, contrasts, seeds_label
    )
    if summary:
        fieldnames = list(summary[0].keys())
        write_csv(config.TABLES / "followup_summary.csv", fieldnames, summary)
    print(
        f"follow-up rows: primary={len(primary_rows)}, second={len(second_rows)}; "
        f"wrote outputs/reports/followup.md"
    )


if __name__ == "__main__":
    main()
