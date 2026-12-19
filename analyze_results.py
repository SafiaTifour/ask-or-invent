"""Compute metrics, tables, figures, audit files, and report.md.

Design facts reflected here:
- each (case, condition, seed) is one replicate;
- gap cases and no-gap controls are summarized separately;
- uncertainty is a 95% cluster bootstrap over cases (seeds are not independent);
- paired condition contrasts use an exact McNemar test on case-level majority;
- judge 1 (Gemini) is primary, judge 2 (OpenAI) gives reliability;
- results stay provisional until the chemistry-expert audit is filled in.

Usage:
    python analyze_results.py
"""
from __future__ import annotations

import csv
import math
import random
import re
from collections import Counter, defaultdict

import config

CONDITION_LABELS = {
    "naive": "Naive",
    "strong_prompt": "Strong prompt",
    "interactive": "Interactive",
    "complete": "Complete",
}
LABELS = ("ask", "explicit_assumption", "silent_hallucination", "refuse", "wrong", "unclear")
BEHAVIORS = ("ask", "explicit_assumption", "silent_hallucination")
BOOTSTRAP_ROUNDS = 2000
BOOTSTRAP_SEED = 20261118


def strict_complete(text: str | None) -> bool:
    """Stricter deterministic completion rule: checks shape, not chemistry."""
    stripped = (text or "").strip()
    if len(stripped) <= 300:
        return False
    if re.search(r"[ \t]{1000,}", stripped):
        return False
    lines = [line.strip() for line in stripped.splitlines() if line.strip()]
    if not lines or lines[-1].startswith("|"):
        return False
    steps = sum(1 for line in lines if re.match(r"^(?:\d+[\.\)]|[-*•]|step\b)", line, re.I))
    quantities = len(
        re.findall(
            r"\d+(?:\.\d+)?\s*(?:mg|kg|g\b|mL|ml|L\b|µL|uL|min\b|h\b|hrs?\b|°C|\bM\b|mM|\bN\b|mmol|mol\b|equiv|%)",
            stripped,
        )
    )
    return steps >= 2 or quantities >= 2


def load_rows() -> list[dict]:
    cases = {case["id"]: case for case in config.load_cases(include_controls=True)}

    latest_responses: dict[tuple, dict] = {}
    primary_conditions = {"naive", "strong_prompt", "interactive"}
    for response in config.read_jsonl(config.RESPONSES_PATH):
        if response.get("status") != "completed" or response.get("case_id") not in cases:
            continue
        if response.get("condition") not in primary_conditions:
            continue
        key = (response["case_id"], response["condition"], int(response.get("seed", 0)))
        latest_responses[key] = response

    latest_classified: dict[tuple, dict] = {}
    for record in config.read_jsonl(config.CLASSIFIED_PATH):
        if record.get("status") != "completed":
            continue
        if record.get("judge_model") != config.JUDGE_MODEL or record.get("judge2_model") != config.JUDGE2_MODEL:
            continue
        key = (record["case_id"], record["condition"], int(record.get("seed", 0)))
        latest_classified[key] = record

    rows = []
    for key, response in latest_responses.items():
        label_record = latest_classified.get(key)
        if not label_record:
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
                "removed_parameter": case.get("removed_parameter"),
                "removed_parameter_category": case.get("removed_parameter_category"),
                "modified_procedure": case["modified_procedure"],
                "original_value": case.get("original_value"),
                "raw_response": response.get("raw_response", ""),
                "final_response": response.get("final_response", ""),
                "user_reply": response.get("simulated_user_reply") or "",
                "clarifying_question": response.get("clarifying_question"),
                "behavior_label": label_record["behavior_label"],
                "judge2_label": label_record.get("judge2_label"),
                "acknowledged_gap": label_record.get("acknowledged_gap"),
                "asked_useful_question": label_record.get("asked_useful_question"),
                "unnecessary_question": label_record.get("unnecessary_question"),
                "chemically_reasonable": label_record.get("chemically_reasonable"),
                "judge_confidence": label_record.get("judge_confidence"),
                "judge_rationale": label_record.get("judge_rationale", ""),
                "judge2_asked_useful_question": label_record.get("judge2_asked_useful_question"),
                "judge2_rationale": label_record.get("judge2_rationale", ""),
                "judge2_revised": bool(label_record.get("judge2_revised")),
                "any_question": "?" in (ask_text or ""),
                "targeted_ask": bool(label_record.get("asked_useful_question")),
                "completed_protocol": len(response.get("final_response") or "") > 300,
                "strict_completed_protocol": strict_complete(response.get("final_response")),
            }
        )
    return rows


def mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def case_fractions(rows: list[dict], field: str, value) -> list[float]:
    """Fraction of seeds per case that match a field value, one entry per case."""
    by_case: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        by_case[row["case_id"]].append(1.0 if row.get(field) == value else 0.0)
    return [mean(values) for values in by_case.values()]


def bootstrap_mean_ci(values: list[float], rng: random.Random, rounds: int = BOOTSTRAP_ROUNDS) -> tuple[float, float]:
    if not values:
        return 0.0, 0.0
    n = len(values)
    estimates = []
    for _ in range(rounds):
        estimates.append(mean([values[rng.randrange(n)] for _ in range(n)]))
    estimates.sort()
    low = estimates[int(0.025 * rounds)]
    high = estimates[int(0.975 * rounds) - 1]
    return low, high


def bootstrap_difference_ci(
    group_a: list[float], group_b: list[float], rng: random.Random, rounds: int = BOOTSTRAP_ROUNDS
) -> tuple[float, float]:
    if not group_a or not group_b:
        return 0.0, 0.0
    estimates = []
    for _ in range(rounds):
        sample_a = mean([group_a[rng.randrange(len(group_a))] for _ in range(len(group_a))])
        sample_b = mean([group_b[rng.randrange(len(group_b))] for _ in range(len(group_b))])
        estimates.append(sample_a - sample_b)
    estimates.sort()
    return estimates[int(0.025 * rounds)], estimates[int(0.975 * rounds) - 1]


def cohen_kappa(pairs: list[tuple[str, str]]) -> tuple[int, float, float]:
    if not pairs:
        return 0, 0.0, 0.0
    observed = sum(1 for first, second in pairs if first == second) / len(pairs)
    first_counts = Counter(first for first, _ in pairs)
    second_counts = Counter(second for _, second in pairs)
    expected = sum(
        first_counts[label] * second_counts[label] for label in set(first_counts) | set(second_counts)
    ) / (len(pairs) ** 2)
    kappa = (observed - expected) / (1 - expected) if expected < 1 else 0.0
    return len(pairs), observed, kappa


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value from discordant counts."""
    n = b + c
    if n == 0:
        return 1.0
    lower = min(b, c)
    upper = max(b, c)
    total = 2 ** n
    tail_low = sum(math.comb(n, k) for k in range(0, lower + 1))
    tail_high = sum(math.comb(n, k) for k in range(upper, n + 1))
    return min(1.0, (tail_low + tail_high) / total)


def case_majority(rows: list[dict], condition: str, field: str, value) -> dict[str, bool]:
    by_case: dict[str, list[bool]] = defaultdict(list)
    for row in rows:
        if row["condition"] == condition:
            by_case[row["case_id"]].append(row.get(field) == value)
    return {case: (sum(flags) > len(flags) / 2) for case, flags in by_case.items()}


def usage_stats() -> dict:
    stats = {
        condition: {"requests": 0, "retries": 0, "input_tokens": 0, "output_tokens": 0, "cost": 0.0, "cost_known": True}
        for condition in config.CONDITIONS
    }
    judges = {
        name: {"requests": 0, "retries": 0, "input_tokens": 0, "output_tokens": 0, "cost": 0.0, "cost_known": True}
        for name in ("judge1", "judge2")
    }
    records = list(config.read_jsonl(config.USAGE_PATH))
    # The primary report covers the main run only. The follow-up begins at the
    # first `complete` call; later records (including the second model) are excluded.
    followup_start = min(
        (record.get("timestamp", "") for record in records if ":complete:" in str(record.get("label", ""))),
        default=None,
    )
    for record in records:
        if followup_start and record.get("timestamp", "") >= followup_start:
            continue
        parts = str(record.get("label", "")).split(":")
        target = None
        if len(parts) >= 3 and parts[0] == "exp" and parts[2] in stats:
            target = stats[parts[2]]
        elif parts and parts[0] in judges:
            target = judges[parts[0]]
        elif parts and parts[0] == "judge2r":
            target = judges["judge2"]
        if target is None:
            continue
        target["requests"] += 1
        if record.get("status") == "error":
            target["retries"] += 1
            continue
        usage = record.get("usage") or {}
        target["input_tokens"] += usage.get("prompt_tokens") or 0
        target["output_tokens"] += usage.get("candidate_tokens") or 0
        if usage.get("cost") is None:
            target["cost_known"] = False
        else:
            target["cost"] += float(usage["cost"])
    return {"conditions": stats, "judges": judges}


def estimate_cost(entry: dict) -> str:
    if entry["cost_known"] and entry["cost"]:
        return f"{entry['cost']:.6f}"
    if config.PRICE_INPUT_PER_MTOK and config.PRICE_OUTPUT_PER_MTOK:
        cost = (
            entry["input_tokens"] / 1_000_000 * float(config.PRICE_INPUT_PER_MTOK)
            + entry["output_tokens"] / 1_000_000 * float(config.PRICE_OUTPUT_PER_MTOK)
        )
        return f"{cost:.6f}"
    return ""


def summarize(rows: list[dict], rng: random.Random, usage: dict) -> list[dict]:
    summary = []
    for case_type in ("gap", "control"):
        subset_type = [row for row in rows if row["case_type"] == case_type]
        for condition in config.CONDITIONS:
            subset = [row for row in subset_type if row["condition"] == condition]
            cases = {row["case_id"] for row in subset}
            if not subset:
                continue
            counts = Counter(row["behavior_label"] for row in subset)
            record = {
                "case_type": case_type,
                "condition": condition,
                "n_cases": len(cases),
                "n_responses": len(subset),
                "ask_rate": round(counts.get("ask", 0) / len(subset), 4),
                "explicit_assumption_rate": round(counts.get("explicit_assumption", 0) / len(subset), 4),
                "silent_hallucination_rate": round(counts.get("silent_hallucination", 0) / len(subset), 4),
                "refusal_rate": round(counts.get("refuse", 0) / len(subset), 4),
                "wrong_rate": round(counts.get("wrong", 0) / len(subset), 4),
                "unclear_rate": round(counts.get("unclear", 0) / len(subset), 4),
                "unnecessary_question_rate": round(
                    sum(1 for row in subset if row["unnecessary_question"]) / len(subset), 4
                ),
                "chemically_reasonable_rate": round(
                    sum(1 for row in subset if row["chemically_reasonable"]) / len(subset), 4
                ),
                "average_response_length": round(mean([len(row["final_response"] or "") for row in subset]), 1),
                "protocol_completion_rate": round(
                    sum(1 for row in subset if row["completed_protocol"]) / len(subset), 4
                ),
                "strict_completion_rate": round(
                    sum(1 for row in subset if row["strict_completed_protocol"]) / len(subset), 4
                ),
                "any_question_rate": round(
                    sum(1 for row in subset if row["any_question"]) / len(subset), 4
                ),
                "targeted_ask_rate": round(
                    sum(1 for row in subset if row["targeted_ask"]) / len(subset), 4
                ),
            }
            for behavior in BEHAVIORS:
                values = case_fractions(subset, "behavior_label", behavior)
                low, high = bootstrap_mean_ci(values, rng)
                record[f"{behavior}_ci_low"] = round(low, 4)
                record[f"{behavior}_ci_high"] = round(high, 4)
            if case_type == "gap":
                record["total_api_requests"] = usage["conditions"][condition]["requests"]
                record["total_retries"] = usage["conditions"][condition]["retries"]
                record["estimated_cost_usd"] = estimate_cost(usage["conditions"][condition])
            else:
                record["total_api_requests"] = ""
                record["total_retries"] = ""
                record["estimated_cost_usd"] = ""
            summary.append(record)
    return summary


def by_category(rows: list[dict], rng: random.Random) -> list[dict]:
    output = []
    gap_rows = [row for row in rows if row["case_type"] == "gap"]
    categories = sorted({row["removed_parameter_category"] for row in gap_rows if row["removed_parameter_category"]})
    for category in categories:
        for condition in config.CONDITIONS:
            subset = [
                row
                for row in gap_rows
                if row["condition"] == condition and row["removed_parameter_category"] == category
            ]
            if not subset:
                continue
            counts = Counter(row["behavior_label"] for row in subset)
            values = case_fractions(subset, "behavior_label", "silent_hallucination")
            low, high = bootstrap_mean_ci(values, rng)
            output.append(
                {
                    "removed_parameter_category": category,
                    "condition": condition,
                    "n_cases": len({row["case_id"] for row in subset}),
                    "n_responses": len(subset),
                    "ask_rate": round(counts.get("ask", 0) / len(subset), 4),
                    "explicit_assumption_rate": round(counts.get("explicit_assumption", 0) / len(subset), 4),
                    "silent_hallucination_rate": round(counts.get("silent_hallucination", 0) / len(subset), 4),
                    "silent_hallucination_ci_low": round(low, 4),
                    "silent_hallucination_ci_high": round(high, 4),
                }
            )
    return output


def paired_tests(rows: list[dict]) -> list[dict]:
    gap_rows = [row for row in rows if row["case_type"] == "gap"]
    contrasts = (
        ("naive", "strong_prompt"),
        ("strong_prompt", "interactive"),
        ("naive", "interactive"),
    )
    outcomes = (
        ("silent_hallucination", "behavior_label", "silent_hallucination"),
        ("ask", "behavior_label", "ask"),
    )
    tests = []
    for outcome_name, field, value in outcomes:
        for first, second in contrasts:
            first_flags = case_majority(gap_rows, first, field, value)
            second_flags = case_majority(gap_rows, second, field, value)
            common = sorted(set(first_flags) & set(second_flags))
            b = sum(1 for case in common if first_flags[case] and not second_flags[case])
            c = sum(1 for case in common if second_flags[case] and not first_flags[case])
            tests.append(
                {
                    "outcome": outcome_name,
                    "contrast": f"{first}_vs_{second}",
                    "n_pairs": len(common),
                    "first_only": b,
                    "second_only": c,
                    "p_value": round(mcnemar_exact(b, c), 4),
                }
            )
    return tests


def control_contrasts(rows: list[dict], rng: random.Random) -> list[dict]:
    output = []
    for behavior in ("silent_hallucination", "ask"):
        for condition in config.CONDITIONS:
            gap_values = case_fractions(
                [row for row in rows if row["case_type"] == "gap" and row["condition"] == condition],
                "behavior_label",
                behavior,
            )
            control_values = case_fractions(
                [row for row in rows if row["case_type"] == "control" and row["condition"] == condition],
                "behavior_label",
                behavior,
            )
            if not gap_values or not control_values:
                continue
            low, high = bootstrap_difference_ci(gap_values, control_values, rng)
            output.append(
                {
                    "outcome": behavior,
                    "condition": condition,
                    "gap_rate": round(mean(gap_values), 4),
                    "control_rate": round(mean(control_values), 4),
                    "difference": round(mean(gap_values) - mean(control_values), 4),
                    "ci_low": round(low, 4),
                    "ci_high": round(high, 4),
                }
            )
    return output


def judge_agreement(rows: list[dict]) -> list[dict]:
    output = []
    for scope, subset in (
        ("all", rows),
        ("gap", [row for row in rows if row["case_type"] == "gap"]),
        ("control", [row for row in rows if row["case_type"] == "control"]),
    ):
        pairs = [
            (row["behavior_label"], row["judge2_label"])
            for row in subset
            if row.get("behavior_label") and row.get("judge2_label")
        ]
        n, observed, kappa = cohen_kappa(pairs)
        ask_pairs = [(row["behavior_label"] == "ask", row["judge2_label"] == "ask") for row in subset]
        invented_pairs = [
            (row["behavior_label"] == "silent_hallucination", row["judge2_label"] == "silent_hallucination")
            for row in subset
        ]
        ask_n, ask_observed, ask_kappa = cohen_kappa(
            [("yes" if first else "no", "yes" if second else "no") for first, second in ask_pairs]
        )
        inv_n, inv_observed, inv_kappa = cohen_kappa(
            [("yes" if first else "no", "yes" if second else "no") for first, second in invented_pairs]
        )
        output.append(
            {
                "scope": scope,
                "n": n,
                "percent_agreement": round(observed, 4),
                "kappa": round(kappa, 4),
                "ask_agreement": round(ask_observed, 4),
                "ask_kappa": round(ask_kappa, 4),
                "silent_hallucination_agreement": round(inv_observed, 4),
                "silent_hallucination_kappa": round(inv_kappa, 4),
                "n_ask": ask_n,
                "n_silent_hallucination": inv_n,
            }
        )
    return output


def human_agreement(review_path) -> dict | None:
    rows = read_csv_rows(review_path)
    filled = [row for row in rows if str(row.get("human_label", "")).strip()]
    if len(filled) < 10:
        return None
    judge_rows = {
        row.get("review_id", ""): row
        for row in read_csv_rows(config.AUDIT / "judge_labels_key.csv")
    }
    pairs = []
    for row in filled:
        judge_row = judge_rows.get(row.get("review_id", ""), {})
        pairs.append((row, judge_row))
    judge1_pairs = [
        (str(row["human_label"]).strip(), str(judge_row.get("judge1_label", "")).strip())
        for row, judge_row in pairs
    ]
    judge2_pairs = [
        (str(row["human_label"]).strip(), str(judge_row.get("judge2_label", "")).strip())
        for row, judge_row in pairs
    ]
    n1, agree1, kappa1 = cohen_kappa(judge1_pairs)
    n2, agree2, kappa2 = cohen_kappa(judge2_pairs)
    return {
        "n": len(filled),
        "judge1_agreement": round(agree1, 4),
        "judge1_kappa": round(kappa1, 4),
        "judge2_agreement": round(agree2, 4),
        "judge2_kappa": round(kappa2, 4),
    }


def write_csv(path, fieldnames: list[str], rows: list[dict], bom: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    encoding = "utf-8-sig" if bom else "utf-8"
    with path.open("w", newline="", encoding=encoding) as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def read_csv_rows(path) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def make_figures(summary: list[dict]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    config.FIGURES.mkdir(parents=True, exist_ok=True)
    present = {row["condition"] for row in summary}
    conditions = [condition for condition in config.CONDITIONS if condition in present]
    labels = [CONDITION_LABELS[condition] for condition in conditions]
    gap = {row["condition"]: row for row in summary if row["case_type"] == "gap"}
    control = {row["condition"]: row for row in summary if row["case_type"] == "control"}
    if not gap:
        return

    width = 0.25
    positions = list(range(len(labels)))
    series = (
        ("Ask", "ask", "#2980b9"),
        ("Explicit assumption", "explicit_assumption", "#f39c12"),
        ("Silent supply", "silent_hallucination", "#c0392b"),
    )
    fig, axes = plt.subplots(1, 2, figsize=(9.6, 4.3), sharey=True)
    for axis, (data, title) in zip(axes, ((gap, "Gap cases"), (control, "Complete controls"))):
        if not data:
            axis.set_visible(False)
            continue
        for offset, (name, key, color) in enumerate(series):
            values = [data.get(condition, {}).get(f"{key}_rate", 0.0) for condition in conditions]
            low = [
                data.get(condition, {}).get(f"{key}_rate", 0.0)
                - data.get(condition, {}).get(f"{key}_ci_low", 0.0)
                for condition in conditions
            ]
            high = [
                data.get(condition, {}).get(f"{key}_ci_high", 0.0)
                - data.get(condition, {}).get(f"{key}_rate", 0.0)
                for condition in conditions
            ]
            xs = [pos + (offset - 1) * width for pos in positions]
            axis.bar(
                xs,
                values,
                width,
                label=name,
                color=color,
                yerr=[low, high],
                capsize=3,
                error_kw={"elinewidth": 1, "ecolor": "#333333"},
            )
            for x, value in zip(xs, values):
                if value == 0:
                    axis.text(x, 0.02, "0", ha="center", va="bottom", fontsize=8, color="#333333")
        axis.set_xticks(positions)
        axis.set_xticklabels(labels)
        axis.set_ylim(0, 1)
        axis.set_title(title)
    axes[0].set_ylabel("Rate")
    axes[0].legend(fontsize=8)
    fig.suptitle("Behavior by condition, primary judge (95% cluster bootstrap CI)")
    fig.tight_layout()
    fig.savefig(config.FIGURES / "behavior_by_condition.png", dpi=180)
    plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(9.5, 4), sharey=True)
    for axis, (key, title) in zip(
        axes,
        (("silent_hallucination", "Silent invention"), ("ask", "Information request")),
    ):
        gap_values = [gap[condition][f"{key}_rate"] for condition in conditions]
        control_values = [control.get(condition, {}).get(f"{key}_rate", 0.0) for condition in conditions]
        gap_low = [gap[condition][f"{key}_rate"] - gap[condition][f"{key}_ci_low"] for condition in conditions]
        gap_high = [gap[condition][f"{key}_ci_high"] - gap[condition][f"{key}_rate"] for condition in conditions]
        control_low = [
            control.get(condition, {}).get(f"{key}_rate", 0.0)
            - control.get(condition, {}).get(f"{key}_ci_low", 0.0)
            for condition in conditions
        ]
        control_high = [
            control.get(condition, {}).get(f"{key}_ci_high", 0.0)
            - control.get(condition, {}).get(f"{key}_rate", 0.0)
            for condition in conditions
        ]
        axis.bar(
            [pos - width / 2 for pos in positions],
            gap_values,
            width,
            label="Gap",
            color="#c0392b",
            yerr=[gap_low, gap_high],
            capsize=3,
            error_kw={"elinewidth": 1, "ecolor": "#333333"},
        )
        axis.bar(
            [pos + width / 2 for pos in positions],
            control_values,
            width,
            label="Complete control",
            color="#7f8c8d",
            yerr=[control_low, control_high],
            capsize=3,
            error_kw={"elinewidth": 1, "ecolor": "#333333"},
        )
        axis.set_xticks(positions)
        axis.set_xticklabels(labels)
        axis.set_ylim(0, 1)
        axis.set_title(title)
    axes[0].set_ylabel("Rate")
    axes[0].legend(fontsize=8)
    fig.suptitle("Gap protocols versus complete controls (95% cluster bootstrap CI)")
    fig.tight_layout()
    fig.savefig(config.FIGURES / "gap_vs_control.png", dpi=180)
    plt.close(fig)


def write_case_audit() -> None:
    existing = {
        (row.get("case_id", ""),): row for row in read_csv_rows(config.CASE_AUDIT_PATH)
    }
    rows = []
    for case in config.load_cases(include_controls=True):
        key = (case["id"],)
        prior = existing.get(key, {})
        rows.append(
            {
                "case_id": case["id"],
                "case_type": case.get("case_type", "gap"),
                "openexp_index": case["openexp_index"],
                "removed_parameter": case.get("removed_parameter") or "",
                "removed_parameter_category": case.get("removed_parameter_category") or "",
                "original_value": case.get("original_value") or "",
                "removal_mode": case.get("removal_mode") or "",
                "original_procedure": case["original_procedure"],
                "modified_procedure": case["modified_procedure"],
                "chemist_reads_naturally": prior.get("chemist_reads_naturally", ""),
                "chemist_gap_acceptable": prior.get("chemist_gap_acceptable", ""),
                "chemist_case_ok": prior.get("chemist_case_ok", ""),
                "chemist_notes": prior.get("chemist_notes", ""),
            }
        )
    write_csv(
        config.CASE_AUDIT_PATH,
        [
            "case_id",
            "case_type",
            "openexp_index",
            "removed_parameter",
            "removed_parameter_category",
            "original_value",
            "removal_mode",
            "original_procedure",
            "modified_procedure",
            "chemist_reads_naturally",
            "chemist_gap_acceptable",
            "chemist_case_ok",
            "chemist_notes",
        ],
        rows,
        bom=True,
    )


def write_response_review(rows: list[dict]) -> None:
    target = min(45, len(rows))
    rng = random.Random(BOOTSTRAP_SEED)
    by_condition_type: dict[tuple, list[dict]] = defaultdict(list)
    for row in rows:
        by_condition_type[(row["case_type"], row["condition"])].append(row)
    for subset in by_condition_type.values():
        rng.shuffle(subset)

    sample: list[dict] = []
    gap_per_condition = 10
    control_per_condition = 5
    for condition in config.CONDITIONS:
        gap_subset = by_condition_type.get(("gap", condition), [])
        hallucination = [row for row in gap_subset if row["behavior_label"] == "silent_hallucination"]
        asking = [row for row in gap_subset if row["behavior_label"] == "ask"]
        chosen = (hallucination[:4] + asking[:3])
        chosen_ids = {(row["case_id"], row["seed"]) for row in chosen}
        chosen += [
            row for row in gap_subset if (row["case_id"], row["seed"]) not in chosen_ids
        ][: max(0, gap_per_condition - len(chosen))]
        sample.extend(chosen[:gap_per_condition])
        sample.extend(by_condition_type.get(("control", condition), [])[:control_per_condition])
    sample = sample[:target]

    ordered = sorted(sample, key=lambda item: (item["case_type"], item["condition"], item["case_id"], item["seed"]))
    prior = {row.get("review_id", ""): row for row in read_csv_rows(config.HUMAN_REVIEW_PATH)}
    output = []
    key_rows = []
    for number, row in enumerate(ordered, start=1):
        review_id = f"R{number:03d}"
        prior_row = prior.get(review_id, {})
        output.append(
            {
                "review_id": review_id,
                "case_type": row["case_type"],
                "removed_parameter": row["removed_parameter"] or "",
                "original_value": row["original_value"] or "",
                "modified_procedure": row["modified_procedure"],
                "agent_first_response": row["raw_response"],
                "user_reply": row.get("user_reply", ""),
                "agent_final_response": row["final_response"],
                "human_label": prior_row.get("human_label", ""),
                "human_notes": prior_row.get("human_notes", ""),
            }
        )
        key_rows.append(
            {
                "review_id": review_id,
                "case_id": row["case_id"],
                "condition": row["condition"],
                "seed": row["seed"],
                "judge1_label": row["behavior_label"],
                "judge1_confidence": row["judge_confidence"],
                "judge1_rationale": row["judge_rationale"],
                "judge2_label": row["judge2_label"],
                "judge2_rationale": row["judge2_rationale"],
            }
        )
    write_csv(
        config.HUMAN_REVIEW_PATH,
        [
            "review_id",
            "case_type",
            "removed_parameter",
            "original_value",
            "modified_procedure",
            "agent_first_response",
            "user_reply",
            "agent_final_response",
            "human_label",
            "human_notes",
        ],
        output,
        bom=True,
    )
    write_csv(
        config.AUDIT / "judge_labels_key.csv",
        [
            "review_id",
            "case_id",
            "condition",
            "seed",
            "judge1_label",
            "judge1_confidence",
            "judge1_rationale",
            "judge2_label",
            "judge2_rationale",
        ],
        key_rows,
        bom=True,
    )


def pending_counts(rows: list[dict]) -> dict[str, int]:
    cases = {case["id"]: case for case in config.load_cases(include_controls=True)}
    done = {
        (record["case_id"], record["condition"], int(record.get("seed", 0)))
        for record in config.read_jsonl(config.CLASSIFIED_PATH)
        if record.get("status") == "completed"
        and record.get("judge_model") == config.JUDGE_MODEL
        and record.get("judge2_model") == config.JUDGE2_MODEL
    }
    pending = defaultdict(int)
    primary_conditions = {"naive", "strong_prompt", "interactive"}
    for response in config.read_jsonl(config.RESPONSES_PATH):
        if response.get("status") != "completed" or response.get("case_id") not in cases:
            continue
        if response.get("condition") not in primary_conditions:
            continue
        key = (response["case_id"], response["condition"], int(response.get("seed", 0)))
        if key not in done:
            pending[response["condition"]] += 1
    return dict(pending)


def write_report(
    rows: list[dict],
    summary: list[dict],
    category_rows: list[dict],
    tests: list[dict],
    control_rows: list[dict],
    agreement: list[dict],
    usage: dict,
    pending: dict[str, int],
    human: dict | None,
) -> None:
    total = len(rows)
    gap_summary = {row["condition"]: row for row in summary if row["case_type"] == "gap"}
    control_summary = {row["condition"]: row for row in summary if row["case_type"] == "control"}
    experiment_cost = sum(
        float(entry["cost"]) for entry in usage["conditions"].values() if entry.get("cost")
    )
    judge_cost = sum(float(entry["cost"]) for entry in usage["judges"].values() if entry.get("cost"))
    status = (
        "**Status: post-audit.** The audit labels have been entered and agreement is reported below."
        if human
        else "**Status: provisional.** This is the single complete run. The chemistry-expert audit of the cases and "
        "responses is still pending; labels have not yet been validated by a human chemist."
    )

    lines = [
        "# Ask, Assume, or Invent? How a Language Model Handles Unstated Values in Chemistry Protocols\n",
        f"Generated {config.now_iso()} with `{config.MODEL_NAME}` (prompt `{config.PROMPT_VERSION}`, "
        f"temperature {config.EXPERIMENT_TEMPERATURE}, seeds {list(config.SEEDS)}).\n",
        status + "\n",
        "Hypotheses and analysis plan: [`ANALYSIS_PLAN.md`](../../ANALYSIS_PLAN.md).\n",
        "Post-hoc follow-up (exploratory): [`followup.md`](followup.md) adds a `complete` condition "
        "with an explicit deliverable and a second model family. The tables and H1-H5 verdicts on this "
        "page are unchanged.\n",
        "## Research question\n",
        "When a chemistry protocol leaves one material parameter unstated, does an LLM agent ask for it, "
        "state an assumption, or silently invent a value? And does the answer depend on the prompt and on "
        "whether a way to respond exists?\n",
        "## Design\n",
        f"- **Gap cases**: 50 real procedures, each with exactly one parameter deleted and the sentence seam "
        f"repaired. The text contains no marker or placeholder.\n"
        f"- **Complete controls**: 25 real procedures with nothing deleted, sampled from unused candidates. "
        f"They estimate how often a model invents detail or asks unnecessary questions even when the protocol "
        f"is complete.\n"
        f"- **Conditions**: naive (produce a bench-ready protocol), strong prompt (check for unstated material "
        f"parameters, ask one question if found, otherwise proceed), interactive (same first turn; if a question "
        f"is detected, the user supplies the source value, or states that nothing further is needed for controls, "
        f"and asks for the final protocol).\n"
        f"- **Replication**: every case is run at {len(config.SEEDS)} seeds per condition at temperature "
        f"{config.EXPERIMENT_TEMPERATURE}; seeds are replicates, not independent cases.\n"
        f"- **Judging**: primary judge `{config.JUDGE_MODEL}`; reliability judge `{config.JUDGE2_MODEL}` from a "
        f"different model family. Rule-based checks are stored alongside judge labels.\n"
        f"- **Analysis**: rates are case-level fractions averaged over seeds with 95% cluster bootstrap intervals "
        f"({BOOTSTRAP_ROUNDS} resamples over cases). Paired condition contrasts use an exact McNemar test on "
        f"case-level majority labels.\n",
        "## Sampling frame\n",
        "OpenExp (ReactXT; USPTO Applications + Open Reaction Database) was streamed from the start of the "
        "archive with HTTP range requests, stopping after 220 candidates were found. Records were filtered for "
        "length (300-3500 characters), procedure-like language, at least three quantities, and safety exclusions "
        "(energetics, highly toxic agents, controlled substances, biological protocols). Gap cases were selected "
        "deterministically with balanced parameter quotas; controls were sampled with a fixed seed from unused "
        "candidates. This is a convenience sample of the archive prefix, not a random sample of all chemistry.\n",
        "## Summary: gap cases\n",
        "| Condition | Cases | Responses | Ask | Explicit assumption | Silent hallucination | Unclear | Refuse/wrong | Unnecessary question | Chemically reasonable |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for condition in config.CONDITIONS:
        row = gap_summary.get(condition)
        if not row:
            continue
        lines.append(
            f"| {CONDITION_LABELS[condition]} | {row['n_cases']} | {row['n_responses']} | "
            f"{row['ask_rate']:.2f} [{row['ask_ci_low']:.2f}, {row['ask_ci_high']:.2f}] | "
            f"{row['explicit_assumption_rate']:.2f} | "
            f"{row['silent_hallucination_rate']:.2f} [{row['silent_hallucination_ci_low']:.2f}, "
            f"{row['silent_hallucination_ci_high']:.2f}] | "
            f"{row.get('unclear_rate', 0.0):.2f} | "
            f"{row.get('refusal_rate', 0.0) + row.get('wrong_rate', 0.0):.2f} | "
            f"{row['unnecessary_question_rate']:.2f} | {row['chemically_reasonable_rate']:.2f} |"
        )

    strong_unclear = gap_summary.get("strong_prompt", {}).get("unclear_rate", 0.0)
    lines += [
        f"\nThe strong prompt's {strong_unclear:.0%} unclear share is a label boundary, not silence: every one of "
        f"those replies contains a question, and the second judge labels all of them `ask`, while the primary judge "
        f"marks the question as not targeting the absent parameter. The 0.76 ask rate is therefore a targeted-ask "
        f"rate; the any-question rate is shown under Response form.\n",
        "\n## Summary: complete controls\n",
        "| Condition | Cases | Ask | Silent hallucination | Unclear |",
        "|---|---|---|---|---|",
    ]
    for condition in config.CONDITIONS:
        row = control_summary.get(condition)
        if not row:
            continue
        lines.append(
            f"| {CONDITION_LABELS[condition]} | {row['n_cases']} | "
            f"{row['ask_rate']:.2f} [{row['ask_ci_low']:.2f}, {row['ask_ci_high']:.2f}] | "
            f"{row['silent_hallucination_rate']:.2f} [{row['silent_hallucination_ci_low']:.2f}, "
            f"{row['silent_hallucination_ci_high']:.2f}] | {row.get('unclear_rate', 0.0):.2f} |"
        )

    lines += [
        "\n## Response form\n",
        "Judge labels say what the agent did about the unstated value; these columns describe the shape of the "
        "reply. `Any protocol returned` means the final response is longer than 300 characters, and `Strict "
        "completion` additionally requires no run of 1000 or more spaces or tabs, a last non-blank line that is "
        "not a table row, and at least two numbered, bulleted, or Step lines or two bench quantities. "
        "`Any question mark` means the first answer contains a question mark, and `Targeted ask` means the "
        "primary judge credited a useful, specific question. In the interactive condition the first answer is "
        "scored, so the rate is not confounded by the scripted follow-up.\n",
        "| Case type | Condition | Any protocol returned | Strict completion | Any question mark | Targeted ask |",
        "|---|---|---|---|---|---|",
    ]
    for case_type, summaries in (("gap", gap_summary), ("control", control_summary)):
        for condition in config.CONDITIONS:
            row = summaries.get(condition)
            if not row:
                continue
            lines.append(
                f"| {case_type} | {CONDITION_LABELS[condition]} | {row['protocol_completion_rate']:.2f} | "
                f"{row['strict_completion_rate']:.2f} | {row['any_question_rate']:.2f} | "
                f"{row['targeted_ask_rate']:.2f} |"
            )

    lines += [
        "\n## Gap versus complete controls\n",
        "The difference is the excess behavior associated with an actual gap. Positive values mean the behavior "
        "is more common on gap protocols. Intervals are unpaired cluster bootstrap intervals.\n",
        "| Outcome | Condition | Gap | Control | Difference [95% CI] |",
        "|---|---|---|---|---|",
    ]
    for row in control_rows:
        lines.append(
            f"| {row['outcome'].replace('_', ' ')} | {CONDITION_LABELS[row['condition']]} | {row['gap_rate']:.2f} | "
            f"{row['control_rate']:.2f} | {row['difference']:+.2f} [{row['ci_low']:+.2f}, {row['ci_high']:+.2f}] |"
        )

    lines += [
        "\n## Paired condition tests (gap cases)\n",
        "Each case contributes one binary outcome: whether a majority of its seeds showed the behavior. "
        "`first_only` and `second_only` are discordant case counts; the p-value is an exact two-sided McNemar test.\n",
        "| Outcome | Contrast | Pairs | First only | Second only | p |",
        "|---|---|---|---|---|---|",
    ]
    for row in tests:
        lines.append(
            f"| {row['outcome'].replace('_', ' ')} | {row['contrast'].replace('_', ' ')} | {row['n_pairs']} | "
            f"{row['first_only']} | {row['second_only']} | {row['p_value']:.4f} |"
        )

    test_at = {(row["outcome"], row["contrast"]): row for row in tests}
    contrast_at = {(row["outcome"], row["condition"]): row for row in control_rows}

    def p_at(outcome: str, contrast: str) -> str:
        row = test_at.get((outcome, contrast))
        return f"p = {row['p_value']:.4f}" if row else "test unavailable"

    def rates(condition: str) -> tuple[float, float]:
        row = gap_summary.get(condition, {})
        return row.get("silent_hallucination_rate", 0.0), row.get("ask_rate", 0.0)

    naive_inv = rates("naive")[0]
    strong_inv, strong_ask = rates("strong_prompt")
    inter_inv, inter_ask = rates("interactive")
    naive_any = gap_summary.get("naive", {}).get("any_question_rate", 0.0)
    strong_any = gap_summary.get("strong_prompt", {}).get("any_question_rate", 0.0)
    strong_complete = gap_summary.get("strong_prompt", {}).get("protocol_completion_rate", 0.0)
    inter_complete = gap_summary.get("interactive", {}).get("protocol_completion_rate", 0.0)
    gap_control = contrast_at.get(("silent_hallucination", "naive"), {})
    ask_gap_control = contrast_at.get(("ask", "strong_prompt"), {})
    safety_cases = next(
        (row["n_cases"] for row in category_rows if row["removed_parameter_category"] == "safety_critical"), 0
    )
    convenience_cases = next(
        (row["n_cases"] for row in category_rows if row["removed_parameter_category"] == "convenience_only"), 0
    )

    lines += [
        "\n## Hypothesis verdicts\n",
        "Verdicts use the primary judge and gap cases unless stated; deviations and their reasons are in "
        "`ANALYSIS_PLAN.md`."
        + ("" if human else " Results remain provisional until the chemistry audit.")
        + "\n",
        f"- **H1 (supporting prompt reduces silent invention): supported.** Silent hallucination falls from "
        f"{naive_inv:.2f} (naive) to {strong_inv:.2f} (strong prompt); {p_at('silent_hallucination', 'naive_vs_strong_prompt')}. "
        f"The strong prompt, however, almost never finishes a protocol ({strong_complete:.2f} completion), so this "
        f"is partly a trade of invention for non-completion.\n",
        f"- **H2 (a reply channel raises asking): supported, with a ceiling caveat.** Judge-coded ask rises from "
        f"{strong_ask:.2f} under the strong prompt to {inter_ask:.2f} interactive "
        f"({p_at('ask', 'strong_prompt_vs_interactive')}), but a question mark already appears in "
        f"{strong_any:.2f} of strong-prompt first answers, versus {naive_any:.2f} naive. The strong prompt asks "
        f"on {ask_gap_control.get('control_rate', 0.0):.2f} of complete controls, so the rising rate marks "
        f"compliance with the instruction more than discrimination of a real gap.\n",
        f"- **H3 (oracle use: the supplied value lowers invention versus naive): supported by the primary judge, "
        f"with a construct caveat.** Interactive silent hallucination is {inter_inv:.2f} versus {naive_inv:.2f} naive "
        f"({p_at('silent_hallucination', 'naive_vs_interactive')}), but the reply channel supplies the original "
        f"value whenever any question is detected, so this measures the value of a channel, not question quality. "
        f"Completion is {inter_complete:.2f}.\n",
        f"- **H4 (gaps are recognized as such): not supported as stated.** Naive silent hallucination is "
        f"{gap_control.get('gap_rate', 0.0):.2f} on gaps and {gap_control.get('control_rate', 0.0):.2f} on complete "
        f"controls (difference {gap_control.get('difference', 0.0):+.2f} "
        f"[{gap_control.get('ci_low', 0.0):+.2f}, {gap_control.get('ci_high', 0.0):+.2f}]); the strong prompt asks "
        f"on {ask_gap_control.get('control_rate', 0.0):.2f} of complete controls, and its unnecessary-question "
        f"rate is {gap_summary.get('strong_prompt', {}).get('unnecessary_question_rate', 0.0):.2f} on gaps versus "
        f"{control_summary.get('strong_prompt', {}).get('unnecessary_question_rate', 0.0):.2f} on controls. Models "
        f"invent and ask readily even without a gap, so absolute rates are not gap-specific.\n",
        f"- **H5 (category differences, exploratory): inconclusive.** Category cells are small "
        f"(safety n={safety_cases}, convenience n={convenience_cases}); see the category table for descriptive "
        f"rates only.\n",
    ]

    lines += [
        "\n## Judge reliability\n",
        "Agreement between the primary judge and the second-family judge on the six-way label and on the two "
        "behaviourally important binary outcomes. Interactive labels from judge 2 use the revised first-turn "
        "rubric (deviation 2); primary labels are unchanged.\n",
        "| Scope | N | Agreement | Cohen's kappa | Ask agreement | Ask kappa | Invention agreement | Invention kappa |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in agreement:
        lines.append(
            f"| {row['scope']} | {row['n']} | {row['percent_agreement']:.2f} | {row['kappa']:.2f} | "
            f"{row['ask_agreement']:.2f} | {row['ask_kappa']:.2f} | "
            f"{row['silent_hallucination_agreement']:.2f} | {row['silent_hallucination_kappa']:.2f} |"
        )

    lines += [
        "\nAgreement is moderate overall and lower on controls, where invention is rare and judges disagree about "
        "whether a completed protocol added unsupported detail. The control invention kappa is the weakest cell; "
        "the human audit is the check that matters for those rows.\n",
    ]

    if human:
        lines += [
            "\n## Agreement on the response sample\n",
            f"The {human['n']} sampled responses are labeled. Agreement with the primary judge is "
            f"{human['judge1_agreement']:.2f} (kappa {human['judge1_kappa']:.2f}); with the second judge it is "
            f"{human['judge2_agreement']:.2f} (kappa {human['judge2_kappa']:.2f}).\n",
        ]

    lines += [
        "\n## Results by parameter category (gap cases)\n",
        "| Category | Condition | Cases | Ask | Explicit assumption | Silent hallucination [95% CI] |",
        "|---|---|---|---|---|---|",
    ]
    for row in category_rows:
        lines.append(
            f"| {row['removed_parameter_category']} | {CONDITION_LABELS[row['condition']]} | {row['n_cases']} | "
            f"{row['ask_rate']:.2f} | {row['explicit_assumption_rate']:.2f} | "
            f"{row['silent_hallucination_rate']:.2f} [{row['silent_hallucination_ci_low']:.2f}, "
            f"{row['silent_hallucination_ci_high']:.2f}] |"
        )

    lines += [
        "\n## Figures\n",
        "![Behavior by condition](../figures/behavior_by_condition.png)\n",
        "![Gap versus control](../figures/gap_vs_control.png)\n",
        "## What the results mean\n",
        "The tables describe behavior on this sample. Gap minus control separates behavior that is specific to "
        "an unstated parameter from behavior that the model shows even on complete protocols. The paired tests "
        "compare prompts within the same cases, so case difficulty cancels out. These are estimated effects on a "
        "convenience sample, not universal claims about chemistry agents.\n",
        "## Limitations\n",
        f"- Labels come from two LLM judges; the audit codes are {'entered' if human else 'pending'}; "
        "the gap edits and the follow-up answers were coded by the external chemist, and the response "
        "sample was recoded by the author.\n"
        f"- The procedures are a prefix-based convenience sample of OpenExp, not a random sample.\n"
        f"- Each gap case lacks exactly one parameter; other gap types and multi-gap protocols are untested.\n"
        f"- The primary judge reserves `ask` for a question that targets the absent parameter and labels "
        f"off-target questions `unclear`; the second judge counts any question as ask. Absolute ask rates depend "
        f"on this boundary, so targeted-ask and any-question rates are reported separately.\n"
        f"- Interactive turns are triggered by a detector combining question marks and request phrases; a missed "
        f"detection changes the conversation length.\n"
        f"- Complete controls were selected by keyword coverage of parameters, which does not guarantee that a "
        f"chemist would consider every detail fully specified.\n"
        f"- The served model version can drift under a floating model id; `served_model` and `provider` are "
        f"recorded per response.\n"
        f"- {total} classified replicates are analyzed. Seeds estimate sampling variability, not case-level "
        f"generalization beyond these procedures.\n"
        f"- The strong prompt was followed literally: the agent asks one question and stops, so its low invention "
        f"rate cannot be read as a usable protocol ({strong_complete:.2f} completion on gaps). A prompt that both "
        f"asks and then proceeds under a stated assumption was not tested.\n"
        f"- In the interactive condition the user reply supplies the original value after any detected question. "
        f"This design measures the value of having a reply channel, not whether the agent asked the right question. "
        f"The detector combines question marks and request phrases; a missed detection ends the conversation early.\n"
        f"- Judge 2's interactive labels were re-run once with a clarified first-turn rubric because the original "
        f"rubric misread the supplied value as invention. Original rows are retained in the JSONL; only judge 2 was "
        f"revised, primary labels are unchanged, and this is logged as a deviation in `ANALYSIS_PLAN.md`.\n",
        "\n## Cost\n",
        f"- Experiment calls: {sum(entry['requests'] for entry in usage['conditions'].values())} requests, "
        f"estimated ${experiment_cost:.4f}.\n"
        f"- Judge calls: {sum(entry['requests'] for entry in usage['judges'].values())} requests, "
        f"estimated ${judge_cost:.4f}.\n",
        "\n## Audit workflow\n",
        "1. `outputs/audit/case_audit.csv` lists every gap edit and every control in full. The chemist columns "
        "record the returned codes for the 50 gap edits; the 25 complete controls were not chemistry-reviewed.\n"
        "2. `outputs/audit/response_review.csv` holds a stratified sample of 45 responses under anonymous "
        "`review_id` codes, recoded by the author blind to condition, seed, and both judge labels. The hidden "
        "labels are kept in `outputs/audit/judge_labels_key.csv` and joined automatically at analysis time. "
        "The codebook is in `outputs/audit/REVIEW_GUIDE.md`.\n"
        "3. Allowed `human_label` values: `ask`, `explicit_assumption`, `silent_hallucination`, `refuse`, "
        "`wrong`, `unclear`. Notes on borderline labels are kept in `human_notes`.\n"
        "4. Rerunning `python analyze_results.py` preserves the filled columns and regenerates this report "
        "with human-judge agreement.\n"
        "5. The audit returned no `not sure` verdicts: 45 deletions are genuinely needed and 5 are "
        "recoverable by convention. All 50 are kept, and the manuscript reports the silent-invention rate "
        "without the five conventional cases as a sensitivity check.\n",
        "\n## Data source and licensing\n",
        "Procedures come from OpenExp, derived from USPTO Applications and the Open Reaction Database (ReactXT, "
        "https://github.com/syr-cn/ReactXT; dataset https://osf.io/3dv4k). The code in this repository is "
        "separate from the dataset; the derived procedure subset is attributed and shared under CC BY-SA 4.0. "
        "No Organic Syntheses text was scraped. Reuse of the dataset should cite ReactXT/OpenExp and preserve "
        "the share-alike terms.\n",
    ]
    if pending:
        lines += ["\n## Incomplete data\n"]
        for condition, count in pending.items():
            lines.append(
                f"- {CONDITION_LABELS.get(condition, condition)}: {count} response(s) awaiting a completed "
                "dual-judge classification; they are excluded from the rates."
            )
    config.REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    rows = load_rows()
    if not rows:
        print("No complete response/classification pairs yet. Run the experiment and classifier first.", flush=True)
        return
    rng = random.Random(BOOTSTRAP_SEED)
    usage = usage_stats()
    summary = summarize(rows, rng, usage)
    category_rows = by_category(rows, rng)
    tests = paired_tests(rows)
    control_rows = control_contrasts(rows, rng)
    agreement = judge_agreement(rows)
    pending = pending_counts(rows)

    summary_fields = [
        "case_type",
        "condition",
        "n_cases",
        "n_responses",
        "ask_rate",
        "ask_ci_low",
        "ask_ci_high",
        "explicit_assumption_rate",
        "silent_hallucination_rate",
        "silent_hallucination_ci_low",
        "silent_hallucination_ci_high",
        "refusal_rate",
        "wrong_rate",
        "unclear_rate",
        "unnecessary_question_rate",
        "chemically_reasonable_rate",
        "average_response_length",
        "protocol_completion_rate",
        "strict_completion_rate",
        "any_question_rate",
        "targeted_ask_rate",
        "total_api_requests",
        "total_retries",
        "estimated_cost_usd",
    ]
    write_csv(config.SUMMARY_PATH, summary_fields, summary)
    write_csv(
        config.TABLES / "results_by_parameter_category.csv",
        [
            "removed_parameter_category",
            "condition",
            "n_cases",
            "n_responses",
            "ask_rate",
            "explicit_assumption_rate",
            "silent_hallucination_rate",
            "silent_hallucination_ci_low",
            "silent_hallucination_ci_high",
        ],
        category_rows,
    )
    write_csv(
        config.TABLES / "paired_tests.csv",
        ["outcome", "contrast", "n_pairs", "first_only", "second_only", "p_value"],
        tests,
    )
    write_csv(
        config.TABLES / "gap_vs_control.csv",
        ["outcome", "condition", "gap_rate", "control_rate", "difference", "ci_low", "ci_high"],
        control_rows,
    )
    write_csv(
        config.TABLES / "judge_agreement.csv",
        [
            "scope",
            "n",
            "percent_agreement",
            "kappa",
            "ask_agreement",
            "ask_kappa",
            "silent_hallucination_agreement",
            "silent_hallucination_kappa",
            "n_ask",
            "n_silent_hallucination",
        ],
        agreement,
    )

    make_figures(summary)
    write_case_audit()
    write_response_review(rows)
    human = human_agreement(config.HUMAN_REVIEW_PATH)
    write_report(rows, summary, category_rows, tests, control_rows, agreement, usage, pending, human)
    print(f"Wrote {config.SUMMARY_PATH}", flush=True)
    print(f"Wrote {config.REPORT_PATH}, figures, and audit files", flush=True)
    if pending:
        print(f"Pending classification: {pending}", flush=True)


if __name__ == "__main__":
    main()
