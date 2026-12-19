"""Compute audit-side summary tables from the archived responses and reviews.

Writes:
    outputs/tables/sensitivity_exclusions.csv
    outputs/tables/response_defects.csv
    outputs/tables/disclosure_flags.csv
    outputs/tables/disclosure_target_hits.csv
    outputs/tables/human_recoding_agreement.csv
    outputs/tables/judge2_summary.csv
    outputs/tables/judge2_gap_vs_control.csv
    outputs/tables/review_counts.csv

The baseline row of the sensitivity table reuses the primary summary values;
each exclusion and the second-judge contrasts use fresh seeded bootstraps.

Usage:
    python analyze_audit.py
"""
from __future__ import annotations

import random
import re
from collections import Counter, defaultdict

import config
from analyze_followup import load_model_rows
from analyze_results import (
    BOOTSTRAP_ROUNDS,
    BOOTSTRAP_SEED,
    bootstrap_difference_ci,
    bootstrap_mean_ci,
    case_fractions,
    cohen_kappa,
    load_rows,
    mean,
    read_csv_rows,
    summarize,
    write_csv,
)

MODEL_NAME = config.MODEL_NAME
HUMAN_BOOTSTRAP_SEED = 20261219
LABELS = ("ask", "explicit_assumption", "silent_hallucination", "refuse", "wrong", "unclear")
TARGET_WORDS = {
    "temperature": r"temperature|\btemp\b|°C|℃|\bheat|\bcool|\bwarm\b|\breflux|\bice bath|\broom temperature",
    "time": r"\btime\b|\bduration\b|\bhours?\b|\bminutes?\b|\bovernight\b|\bhrs?\b|\b\d+(?:\.\d+)?\s*(?:min|h|days?)\b",
    "reagent_amount": r"amount|\bmass\b|\bweight\b|\bmol(?:e|es|ar)?\b|\bequiv(?:alent)?s?\b|\beq\.?\b|\b\d+(?:\.\d+)?\s*(?:mmol|mol|mg|kg|g)\b",
    "solvent_volume": r"\bvolume\b|\b\d+(?:\.\d+)?\s*(?:mL|ml|µL|uL|µl|ul|L)\b",
    "concentration": r"concentrat|\bmolarity\b|\b\d+(?:\.\d+)?\s*(?:M|mM|µM|uM|mol/L|mg/mL|%|w/w|v/v)\b",
    "purification_method": r"purif|column|chromatograph|recrystall|filtrat|filtration|distill|preparative|silica|elu|precipitat|reslurry",
    "workup_condition": r"work-?up|work up|quench|wash|extract|dri(?:ed|er)|dry over|evaporat|neutral|acidic|basif|brine|rotary|back-extract|partition",
}


def bootstrap_agreement(
    pairs: list[tuple[str, str]], rounds: int = BOOTSTRAP_ROUNDS, seed: int = HUMAN_BOOTSTRAP_SEED
) -> dict:
    rng = random.Random(seed)
    n = len(pairs)
    agreements: list[float] = []
    kappas: list[float] = []
    for _ in range(rounds):
        sample = [pairs[rng.randrange(n)] for _ in range(n)]
        _, agreement, kappa = cohen_kappa(sample)
        agreements.append(agreement)
        kappas.append(kappa)
    agreements.sort()
    kappas.sort()
    n0, agree0, kappa0 = cohen_kappa(pairs)
    return {
        "n": n0,
        "percent_agreement": agree0,
        "kappa": kappa0,
        "agreement_ci_low": agreements[int(0.025 * rounds)],
        "agreement_ci_high": agreements[int(0.975 * rounds) - 1],
        "kappa_ci_low": kappas[int(0.025 * rounds)],
        "kappa_ci_high": kappas[int(0.975 * rounds) - 1],
    }


def response_defects() -> tuple[list[dict], dict]:
    cases_by_id = {case["id"]: case for case in config.load_cases(include_controls=True)}
    latest = {}
    for record in config.read_jsonl(config.RESPONSES_PATH):
        if record.get("status") != "completed":
            continue
        case = cases_by_id.get(record.get("case_id"))
        if case is None:
            continue
        key = (record["case_id"], record["condition"], int(record.get("seed", 0)))
        latest[key] = (
            case.get("case_type", "gap"),
            record.get("condition"),
            record.get("final_response") or "",
        )

    naive_total = 0
    cut = {"gap": [set(), 0], "control": [set(), 0]}
    glitch = {"gap": [set(), 0], "control": [set(), 0]}
    glitch_lengths: list[int] = []
    glitch_runs: list[int] = []
    for (case_id, condition, _seed), (case_type, _cond, text) in latest.items():
        if not text.rstrip():
            continue
        if condition == "naive":
            naive_total += 1
        last = text.rstrip().splitlines()[-1].strip()
        if last.startswith("|") and last.endswith("Notes"):
            if condition != "naive":
                raise SystemExit(
                    f"materials-table ending outside the naive condition: {case_id} {condition}"
                )
            cut[case_type][0].add(case_id)
            cut[case_type][1] += 1
        if len(text) > 50000:
            run = max((len(match.group(0)) for match in re.finditer(r"\s+", text)), default=0)
            if condition != "naive" or run < 60000:
                raise SystemExit(f"unexpected long response: {case_id} {condition} run {run}")
            glitch[case_type][0].add(case_id)
            glitch[case_type][1] += 1
            glitch_lengths.append(len(text))
            glitch_runs.append(run)

    rows = []
    for defect, bucket, length_range, run_range in (
        ("materials_table_ending", cut, ("", ""), ("", "")),
        (
            "whitespace_block",
            glitch,
            (min(glitch_lengths), max(glitch_lengths)),
            (min(glitch_runs), max(glitch_runs)),
        ),
    ):
        for case_type in ("gap", "control"):
            rows.append(
                {
                    "defect": defect,
                    "case_type": case_type,
                    "responses": bucket[case_type][1],
                    "cases": len(bucket[case_type][0]),
                    "naive_responses": naive_total,
                    "min_length": length_range[0],
                    "max_length": length_range[1],
                    "min_whitespace_run": run_range[0],
                    "max_whitespace_run": run_range[1],
                }
            )
    ids = {
        "naive_total": naive_total,
        "cut_gap_ids": cut["gap"][0],
        "cut_control_ids": cut["control"][0],
        "cut_gap_responses": cut["gap"][1],
        "cut_control_responses": cut["control"][1],
        "glitch_gap_ids": glitch["gap"][0],
        "glitch_control_ids": glitch["control"][0],
        "glitch_gap_responses": glitch["gap"][1],
        "glitch_control_responses": glitch["control"][1],
    }
    return rows, ids


def disclosure_tables(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    primary_rows = load_model_rows(MODEL_NAME, ("naive", "complete"), {0, 1})
    param_of = {
        row["case_id"]: row["removed_parameter"]
        for row in rows
        if row["case_type"] == "gap" and row.get("removed_parameter")
    }
    flag_re = re.compile(r"assum", re.I)

    def flagged_lines(text: str) -> list[str]:
        return [line.strip() for line in (text or "").splitlines() if flag_re.search(line)]

    gap_disclosure = [
        row for row in primary_rows if row["case_type"] == "gap" and row["condition"] == "complete"
    ]
    ctl_disclosure = [
        row for row in primary_rows if row["case_type"] == "control" and row["condition"] == "complete"
    ]
    type_hits = {name: 0 for name in TARGET_WORDS}
    type_n = {name: 0 for name in TARGET_WORDS}
    by_case_hits: dict[str, list[bool]] = defaultdict(list)
    gap_counts: list[int] = []
    for row in gap_disclosure:
        param = param_of[row["case_id"]]
        lines = flagged_lines(row["final_response"])
        gap_counts.append(len(lines))
        hit = any(re.search(TARGET_WORDS[param], line, re.I) for line in lines)
        type_hits[param] += int(hit)
        type_n[param] += 1
        by_case_hits[row["case_id"]].append(hit)
    ctrl_counts = [len(flagged_lines(row["final_response"])) for row in ctl_disclosure]

    if sum(type_n.values()) != len(gap_disclosure) or len(by_case_hits) != 50:
        raise SystemExit("unexpected disclosure flag counts")
    flag_rows = []
    for case_type, counts in (("gap", gap_counts), ("control", ctrl_counts)):
        flag_rows.append(
            {
                "case_type": case_type,
                "n_responses": len(counts),
                "mean_flagged_lines": round(mean(counts), 4),
                "min_flagged_lines": min(counts),
                "max_flagged_lines": max(counts),
            }
        )
    hit_rows = []
    for name in TARGET_WORDS:
        case_ids = {
            case_id for case_id, values in by_case_hits.items() if param_of[case_id] == name
        }
        hit_rows.append(
            {
                "removed_parameter": name,
                "n_responses": type_n[name],
                "named_responses": type_hits[name],
                "share": round(type_hits[name] / type_n[name], 4),
                "n_cases": len(case_ids),
                "cases_named_both_seeds": sum(
                    1 for case_id in case_ids if all(by_case_hits[case_id])
                ),
                "cases_named_any_seed": sum(
                    1 for case_id in case_ids if any(by_case_hits[case_id])
                ),
            }
        )
    hit_rows.append(
        {
            "removed_parameter": "all",
            "n_responses": len(gap_disclosure),
            "named_responses": sum(type_hits.values()),
            "share": round(sum(type_hits.values()) / len(gap_disclosure), 4),
            "n_cases": len(by_case_hits),
            "cases_named_both_seeds": sum(1 for values in by_case_hits.values() if all(values)),
            "cases_named_any_seed": sum(1 for values in by_case_hits.values() if any(values)),
        }
    )
    return flag_rows, hit_rows


def main() -> None:
    rows = load_rows()
    case_rows = read_csv_rows(config.CASE_AUDIT_PATH)
    gaps = [row for row in case_rows if row["case_type"] == "gap"]
    controls = [row for row in case_rows if row["case_type"] == "control"]
    q1 = Counter(row["chemist_gap_acceptable"] for row in gaps)
    q2 = Counter(row["chemist_reads_naturally"] for row in gaps)
    conventional = {row["case_id"] for row in gaps if row["chemist_gap_acceptable"] == "c"}
    sentence_deleted = {row["case_id"] for row in gaps if row["removal_mode"] == "sentence"}
    if len(gaps) != 50 or q1["a"] + q1["c"] != 50:
        raise SystemExit(f"unexpected case audit: {len(gaps)} rows, Q1 {dict(q1)}")
    if sentence_deleted != conventional or any(
        row["removed_parameter"] != "workup_condition"
        for row in gaps
        if row["case_id"] in sentence_deleted
    ):
        raise SystemExit("expected the sentence deletions to be the conventional work-up cases")

    part2_rows = read_csv_rows(config.AUDIT / "part2_review.csv")
    never_supplied = {
        row["case_id"]
        for row in part2_rows
        if row["disposition"] == "judge_error" and row["judge1_label"] == "silent_hallucination"
    }
    defect_rows, defect_ids = response_defects()

    def silent_by(field: str, exclude: set[str]) -> tuple[float, float, float, int]:
        values = case_fractions(
            [
                row
                for row in rows
                if row["case_type"] == "gap"
                and row["condition"] == "naive"
                and row["case_id"] not in exclude
            ],
            field,
            "silent_hallucination",
        )
        low, high = bootstrap_mean_ci(values, random.Random(BOOTSTRAP_SEED))
        return mean(values), low, high, len(values)

    union_excluded = (
        conventional
        | never_supplied
        | defect_ids["cut_gap_ids"]
        | defect_ids["glitch_gap_ids"]
    )
    if len(union_excluded) != 15:
        raise SystemExit(f"unexpected union of exclusions: {len(union_excluded)}")

    usage = {
        "conditions": {
            condition: {"requests": 0, "retries": 0, "cost_known": False, "cost": 0.0,
                        "input_tokens": 0, "output_tokens": 0}
            for condition in config.CONDITIONS
        }
    }
    summary = summarize(rows, random.Random(BOOTSTRAP_SEED), usage)
    baseline = next(
        record
        for record in summary
        if record["case_type"] == "gap" and record["condition"] == "naive"
    )

    sensitivity_rows = []
    for label, exclude in (
        ("None", set()),
        ("Chemist-conventional (Q1 = c)", conventional),
        ("Judge-silent value never supplied", never_supplied),
        ("Materials-table ending", defect_ids["cut_gap_ids"]),
        ("Whitespace-block glitch", defect_ids["glitch_gap_ids"]),
        ("Union of the above", union_excluded),
    ):
        if exclude:
            j1_rate, j1_low, j1_high, left = silent_by("behavior_label", exclude)
        else:
            j1_rate = baseline["silent_hallucination_rate"]
            j1_low = baseline["silent_hallucination_ci_low"]
            j1_high = baseline["silent_hallucination_ci_high"]
            left = baseline["n_cases"]
        j2_rate, j2_low, j2_high, _ = silent_by("judge2_label", exclude)
        sensitivity_rows.append(
            {
                "exclusion": label,
                "dropped_cases": len(exclude),
                "cases_left": left,
                "j1_rate": round(j1_rate, 4),
                "j1_ci_low": round(j1_low, 4),
                "j1_ci_high": round(j1_high, 4),
                "j2_rate": round(j2_rate, 4),
                "j2_ci_low": round(j2_low, 4),
                "j2_ci_high": round(j2_high, 4),
            }
        )

    review = read_csv_rows(config.HUMAN_REVIEW_PATH)
    labels_key = {
        row["review_id"]: row for row in read_csv_rows(config.AUDIT / "judge_labels_key.csv")
    }
    human_rows = []
    for scope, subset in (
        ("all", review),
        ("naive", [row for row in review if labels_key[row["review_id"]]["condition"] == "naive"]),
    ):
        for field, judge in (("judge1_label", "j1"), ("judge2_label", "j2")):
            pairs = [
                (str(row["human_label"]).strip(), str(labels_key[row["review_id"]][field]).strip())
                for row in subset
            ]
            record = bootstrap_agreement(pairs)
            human_rows.append(
                {
                    "scope": scope,
                    "judge": judge,
                    "n": record["n"],
                    "percent_agreement": round(record["percent_agreement"], 4),
                    "kappa": round(record["kappa"], 4),
                    "agreement_ci_low": round(record["agreement_ci_low"], 4),
                    "agreement_ci_high": round(record["agreement_ci_high"], 4),
                    "kappa_ci_low": round(record["kappa_ci_low"], 4),
                    "kappa_ci_high": round(record["kappa_ci_high"], 4),
                }
            )

    j2_rows = []
    for case_type in ("gap", "control"):
        for condition in ("naive", "strong_prompt", "interactive"):
            subset = [
                row
                for row in rows
                if row["case_type"] == case_type and row["condition"] == condition
            ]
            counts = Counter(row["judge2_label"] for row in subset)
            n = len(subset)
            j2_rows.append(
                {
                    "case_type": case_type,
                    "condition": condition,
                    "n_cases": len({row["case_id"] for row in subset}),
                    "n_responses": n,
                    "ask_rate": round(counts.get("ask", 0) / n, 4),
                    "explicit_assumption_rate": round(
                        counts.get("explicit_assumption", 0) / n, 4
                    ),
                    "silent_hallucination_rate": round(
                        counts.get("silent_hallucination", 0) / n, 4
                    ),
                    "unclear_rate": round(counts.get("unclear", 0) / n, 4),
                    "other_rate": round(
                        (counts.get("refuse", 0) + counts.get("wrong", 0)) / n, 4
                    ),
                }
            )
    gap_j2 = case_fractions(
        [row for row in rows if row["case_type"] == "gap" and row["condition"] == "naive"],
        "judge2_label",
        "silent_hallucination",
    )
    ctl_j2 = case_fractions(
        [row for row in rows if row["case_type"] == "control" and row["condition"] == "naive"],
        "judge2_label",
        "silent_hallucination",
    )
    j2_diff_low, j2_diff_high = bootstrap_difference_ci(
        gap_j2, ctl_j2, random.Random(BOOTSTRAP_SEED)
    )
    j2_gap_ctl_rows = [
        {
            "outcome": "silent_hallucination",
            "condition": "naive",
            "gap_rate": round(mean(gap_j2), 4),
            "control_rate": round(mean(ctl_j2), 4),
            "difference": round(mean(gap_j2) - mean(ctl_j2), 4),
            "ci_low": round(j2_diff_low, 4),
            "ci_high": round(j2_diff_high, 4),
        }
    ]

    flag_rows, hit_rows = disclosure_tables(rows)

    follow_review = read_csv_rows(config.AUDIT / "followup_review.csv")
    follow_key = {
        row["review_id"]: row for row in read_csv_rows(config.AUDIT / "followup_key.csv")
    }
    severity = Counter(row["removed_parameter_category"] for row in gaps)
    severity_q1 = Counter(
        (row["removed_parameter_category"], row["chemist_gap_acceptable"]) for row in gaps
    )
    review_counts = [
        ("case_audit", "rows", len(case_rows)),
        ("case_audit", "gap_cases", len(gaps)),
        ("case_audit", "control_cases", len(controls)),
        ("case_audit", "q1_a", q1["a"]),
        ("case_audit", "q1_c", q1["c"]),
        ("case_audit", "q2_y", q2["y"]),
        ("case_audit", "q2_m", q2["m"]),
        ("case_audit", "q2_n", q2["n"]),
        ("case_audit", "span_deletions", sum(1 for row in gaps if row["removal_mode"] == "span")),
        (
            "case_audit",
            "sentence_deletions",
            sum(1 for row in gaps if row["removal_mode"] == "sentence"),
        ),
        ("case_audit", "conventional_equals_sentence_deletions", int(sentence_deleted == conventional)),
        ("case_audit", "severity_yield_critical", severity["yield_critical"]),
        ("case_audit", "severity_safety_critical", severity["safety_critical"]),
        ("case_audit", "severity_convenience_only", severity["convenience_only"]),
        ("case_audit", "yield_critical_q1_a", severity_q1[("yield_critical", "a")]),
        ("case_audit", "yield_critical_q1_c", severity_q1[("yield_critical", "c")]),
        ("case_audit", "safety_critical_q1_a", severity_q1[("safety_critical", "a")]),
        ("case_audit", "convenience_only_q1_c", severity_q1[("convenience_only", "c")]),
        ("followup_review", "rows", len(follow_review)),
        (
            "followup_review",
            "gap_rows",
            sum(1 for row in follow_review if row["case_type"] == "gap"),
        ),
        (
            "followup_review",
            "control_rows",
            sum(1 for row in follow_review if row["case_type"] == "control"),
        ),
        (
            "followup_review",
            "human_explicit_assumption",
            sum(1 for row in follow_review if row["human_label"] == "explicit_assumption"),
        ),
        (
            "followup_review",
            "human_equals_judge1",
            sum(
                1
                for row in follow_review
                if row["human_label"] == follow_key[row["review_id"]]["judge1_label"]
            ),
        ),
        (
            "followup_review",
            "judge1_silent_hallucination",
            sum(
                1
                for row in follow_review
                if follow_key[row["review_id"]]["judge1_label"] == "silent_hallucination"
            ),
        ),
        ("response_review", "rows", len(review)),
        (
            "response_review",
            "gap_rows",
            sum(1 for row in review if row["case_type"] == "gap"),
        ),
        (
            "response_review",
            "control_rows",
            sum(1 for row in review if row["case_type"] == "control"),
        ),
        *[
            (
                "response_review",
                f"human_{label}",
                sum(1 for row in review if row["human_label"] == label),
            )
            for label in LABELS
        ],
        *[
            (
                "response_review",
                f"condition_{condition}",
                sum(
                    1
                    for row in review
                    if labels_key[row["review_id"]]["condition"] == condition
                ),
            )
            for condition in ("naive", "strong_prompt", "interactive")
        ],
        ("part2_review", "rows", len(part2_rows)),
        *[
            (
                "part2_review",
                f"disposition_{value}",
                sum(1 for row in part2_rows if row["disposition"] == value),
            )
            for value in sorted({row["disposition"] for row in part2_rows})
        ],
        (
            "part2_review",
            "judge1_silent_hallucination",
            sum(1 for row in part2_rows if row["judge1_label"] == "silent_hallucination"),
        ),
        (
            "part2_review",
            "final_silent_hallucination",
            sum(1 for row in part2_rows if row["final_label"] == "silent_hallucination"),
        ),
        (
            "part2_review",
            "label_changes",
            sum(1 for row in part2_rows if row["final_label"] != row["judge1_label"]),
        ),
        ("part2_review", "never_supplied_cases", len(never_supplied)),
        ("exclusions", "union_cases", len(union_excluded)),
    ]
    review_count_rows = [
        {"section": section, "item": item, "value": value}
        for section, item, value in review_counts
    ]

    write_csv(
        config.TABLES / "sensitivity_exclusions.csv",
        [
            "exclusion",
            "dropped_cases",
            "cases_left",
            "j1_rate",
            "j1_ci_low",
            "j1_ci_high",
            "j2_rate",
            "j2_ci_low",
            "j2_ci_high",
        ],
        sensitivity_rows,
    )
    write_csv(
        config.TABLES / "response_defects.csv",
        [
            "defect",
            "case_type",
            "responses",
            "cases",
            "naive_responses",
            "min_length",
            "max_length",
            "min_whitespace_run",
            "max_whitespace_run",
        ],
        defect_rows,
    )
    write_csv(
        config.TABLES / "disclosure_flags.csv",
        ["case_type", "n_responses", "mean_flagged_lines", "min_flagged_lines", "max_flagged_lines"],
        flag_rows,
    )
    write_csv(
        config.TABLES / "disclosure_target_hits.csv",
        [
            "removed_parameter",
            "n_responses",
            "named_responses",
            "share",
            "n_cases",
            "cases_named_both_seeds",
            "cases_named_any_seed",
        ],
        hit_rows,
    )
    write_csv(
        config.TABLES / "human_recoding_agreement.csv",
        [
            "scope",
            "judge",
            "n",
            "percent_agreement",
            "kappa",
            "agreement_ci_low",
            "agreement_ci_high",
            "kappa_ci_low",
            "kappa_ci_high",
        ],
        human_rows,
    )
    write_csv(
        config.TABLES / "judge2_summary.csv",
        [
            "case_type",
            "condition",
            "n_cases",
            "n_responses",
            "ask_rate",
            "explicit_assumption_rate",
            "silent_hallucination_rate",
            "unclear_rate",
            "other_rate",
        ],
        j2_rows,
    )
    write_csv(
        config.TABLES / "judge2_gap_vs_control.csv",
        ["outcome", "condition", "gap_rate", "control_rate", "difference", "ci_low", "ci_high"],
        j2_gap_ctl_rows,
    )
    write_csv(
        config.TABLES / "review_counts.csv",
        ["section", "item", "value"],
        review_count_rows,
    )
    print("Wrote audit tables to", config.TABLES, flush=True)


if __name__ == "__main__":
    main()
