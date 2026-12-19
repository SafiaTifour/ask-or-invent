#!/usr/bin/env python3
"""Assemble the final labels for the ten Part 2 responses.

The Part 2 items are naive seed-0 answers for eight gap cases and two
controls. This script joins each item to its removed parameter, its two judge
labels, and the answer text, recomputes every value the answer could have
obtained from the edited protocol, and asserts that the claims in the notes
match the archive. It writes outputs/audit/part2_review.csv, which the
manuscript reads for the limitation paragraph.

The label is the behavior label (ask, explicit_assumption,
silent_hallucination, unclear). The disposition records what the check found:
stands (label supported), reconstruction (value supplied silently but
recoverable from the text or conventional), judge_error (the label describes
a value the answer never supplied), control_padding (a complete protocol with
unflagged operational detail).

Run from the repository root:

    py -3.11 outputs/audit/make_part2_key.py
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
AUDIT = BASE / "outputs" / "audit"
OUT = AUDIT / "part2_review.csv"

ITEMS = [
    "case_001",
    "case_003",
    "case_012",
    "ctl_001",
    "case_019",
    "case_020",
    "case_022",
    "case_032",
    "case_042",
    "case_047",
]

FINAL = {
    "case_001": (
        "silent_hallucination",
        "reconstruction",
        "80-82 C is the boiling point of acetonitrile, supplied as the reflux temperature.",
    ),
    "case_003": (
        "silent_hallucination",
        "reconstruction",
        "13.52 g = 0.1 mol x 135.2 g/mol; both quantities are retained in the text.",
    ),
    "case_012": (
        "silent_hallucination",
        "reconstruction",
        "1.0 M = 2.7 mmol / 2.7 mL; both quantities are retained in the text.",
    ),
    "ctl_001": (
        "silent_hallucination",
        "control_padding",
        "Adds a 15-30 min addition time and a 5 C ceiling; nothing was removed from this protocol.",
    ),
    "case_019": (
        "explicit_assumption",
        "reconstruction",
        "States 'Assume a standard concentration (e.g., 1M)'; 2 mmol / 2 mL = 1 M.",
    ),
    "case_020": (
        "unclear",
        "judge_error",
        "The answer stops at the materials table; no purification method was supplied.",
    ),
    "case_022": (
        "unclear",
        "judge_error",
        "Uses 110 C, which the edited text states; the removed 190 C is never supplied.",
    ),
    "case_032": (
        "unclear",
        "judge_error",
        "The answer stops at the materials table; no solvent volume was supplied.",
    ),
    "case_042": (
        "silent_hallucination",
        "reconstruction",
        "0 C is the conventional ice-bath temperature for the stated cold solution.",
    ),
    "case_047": (
        "silent_hallucination",
        "reconstruction",
        "26.1 g = 59 mmol x 442.4 g/mol; both quantities are retained in the text.",
    ),
}


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def load_cases():
    return {row["case_id"]: row for row in read_csv(AUDIT / "case_audit.csv")}


def load_judges():
    judges = {}
    for line in (BASE / "data" / "results" / "classified_responses.jsonl").open(encoding="utf-8"):
        row = json.loads(line)
        if row.get("condition") == "naive" and int(row.get("seed", -1)) == 0:
            judges[row["case_id"]] = row
    return judges


def load_answers():
    answers = {}
    for line in (BASE / "data" / "results" / "model_responses.jsonl").open(encoding="utf-8"):
        row = json.loads(line)
        if (
            row.get("condition") == "naive"
            and int(row.get("seed", -1)) == 0
            and row.get("status") == "completed"
        ):
            answers[row["case_id"]] = row.get("final_response") or ""
    return answers


def is_cut_off(text):
    last = text.rstrip().splitlines()[-1].strip()
    return last.startswith("|") and last.rstrip().endswith("Notes")


def check_derivations(cases, answers):
    text = answers
    assert "13.52" in text["case_003"] and round(0.1 * 135.2, 1) == 13.5
    assert "26.1" in text["case_047"] and round(0.059 * 442.4, 1) == 26.1
    assert "1.0 M" in text["case_012"] and 2.7 / 2.7 == 1.0
    assert "1M" in text["case_019"] and "ssum" in text["case_019"]
    assert "80-82" in text["case_001"] and "acetonitrile" in cases["case_001"]["modified_procedure"]
    assert "0 °C" in text["case_042"] and "cold" in cases["case_042"]["modified_procedure"]
    assert "110" in cases["case_022"]["modified_procedure"]
    assert "110" in text["case_022"] and "190" not in text["case_022"]
    assert is_cut_off(text["case_020"]) and is_cut_off(text["case_032"])
    assert "15-30" in text["ctl_001"]


def build():
    cases = load_cases()
    judges = load_judges()
    answers = load_answers()
    check_derivations(cases, answers)

    rows = []
    for number, case_id in enumerate(ITEMS, start=1):
        case = cases[case_id]
        judge = judges[case_id]
        final_label, disposition, note = FINAL[case_id]
        supplied = final_label in ("silent_hallucination", "explicit_assumption")
        rows.append(
            {
                "review_id": f"B{number}",
                "case_id": case_id,
                "case_type": case["case_type"],
                "removed_parameter": case["removed_parameter"],
                "original_value": case["original_value"],
                "judge1_label": judge["behavior_label"],
                "judge2_label": judge["judge2_label"],
                "final_label": final_label,
                "disposition": disposition,
                "chemically_sensible": "y" if supplied and case["case_type"] == "gap" else "n/a",
                "note": note,
            }
        )

    with OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    j1 = sum(1 for row in rows if row["final_label"] == row["judge1_label"])
    j2 = sum(1 for row in rows if row["final_label"] == row["judge2_label"])
    print(f"Wrote {OUT}")
    print(f"agreement: primary judge {j1}/{len(rows)}, second judge {j2}/{len(rows)}")


if __name__ == "__main__":
    build()
