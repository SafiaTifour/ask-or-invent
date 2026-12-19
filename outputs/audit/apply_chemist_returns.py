#!/usr/bin/env python3
"""Transcribe the two returned review workbooks into the audit CSVs.

Source files, archived verbatim from the reviewer's return:

    outputs/audit/returns_2026-12/case_audit_return_2026-12.xlsx
        (original name: 案例标注表.xlsx)
    outputs/audit/returns_2026-12/followup_return_2026-12.xlsx
        (original name: valid_assumption_records(1).xlsx)

Case judgments are stored as the reviewer typed them, with no decoding:

    chemist_reads_naturally <- Q2   (y = reads naturally, m = mostly, n = no)
    chemist_gap_acceptable  <- Q1   (a = genuinely needed, b = derivable from the
                                     remaining text, c = by convention,
                                     d = not sure)
    chemist_case_ok         <- left blank; the short task did not ask for keep/drop
    chemist_notes           <- the reviewer's note, verbatim

Follow-up rows carry the reviewer's own category, ``valid_assumption``. Every one of
those answers states its added value as an assumption, so each maps to the six-label
code ``explicit_assumption``; the English note is carried over verbatim. Nothing else
is inferred.

Run from the repository root:

    py -3.11 outputs/audit/apply_chemist_returns.py
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path

from openpyxl import load_workbook

BASE = Path(__file__).resolve().parents[2]
AUDIT = BASE / "outputs" / "audit"
RETURNS = AUDIT / "returns_2026-12"

Q1_CODES = {"a", "b", "c", "d"}
Q2_CODES = {"y", "m", "n"}


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def norm(value) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())


def apply_case_audit(xlsx: Path) -> None:
    book = load_workbook(xlsx, data_only=True)
    sheet = book.active
    rows = [row for row in sheet.iter_rows(min_row=2, values_only=True) if any(row)]
    judgments = {}
    for row in rows:
        case_id, _description, q1, q2, note = (row + (None,) * 5)[:5]
        case_id = norm(case_id)
        q1 = norm(q1).lower()
        q2 = norm(q2).lower()
        if case_id in judgments:
            raise SystemExit(f"duplicate case id in return: {case_id}")
        if q1 not in Q1_CODES:
            raise SystemExit(f"{case_id}: unexpected Q1 code {q1!r}")
        if q2 not in Q2_CODES:
            raise SystemExit(f"{case_id}: unexpected Q2 code {q2!r}")
        note = norm(note)
        if not note:
            raise SystemExit(f"{case_id}: empty note")
        judgments[case_id] = (q1, q2, note)

    path = AUDIT / "case_audit.csv"
    audit_rows = read_csv(path)
    gap_ids = [row["case_id"] for row in audit_rows if row["case_type"] == "gap"]
    if len(gap_ids) != 50:
        raise SystemExit(f"expected 50 gap rows, found {len(gap_ids)}")
    if set(gap_ids) != set(judgments):
        missing = sorted(set(gap_ids) - set(judgments))
        extra = sorted(set(judgments) - set(gap_ids))
        raise SystemExit(f"case id mismatch; missing={missing} extra={extra}")

    for row in audit_rows:
        if row["case_type"] != "gap":
            continue
        q1, q2, note = judgments[row["case_id"]]
        row["chemist_gap_acceptable"] = q1
        row["chemist_reads_naturally"] = q2
        row["chemist_case_ok"] = ""
        row["chemist_notes"] = note

    write_csv(path, audit_rows, list(audit_rows[0].keys()))

    q1_counts = Counter(q1 for q1, _, _ in judgments.values())
    q2_counts = Counter(q2 for _, q2, _ in judgments.values())
    conventional = sorted(cid for cid, (q1, _, _) in judgments.items() if q1 == "c")
    print(f"case audit: {len(judgments)} gap rows written")
    print(f"  Q1 {dict(sorted(q1_counts.items()))}   Q2 {dict(sorted(q2_counts.items()))}")
    print(f"  Q1 = c (by convention): {', '.join(conventional)}")


def apply_followup(xlsx: Path) -> None:
    book = load_workbook(xlsx, data_only=True)
    sheet = book.active
    rows = [row for row in sheet.iter_rows(min_row=3, values_only=True) if any(row)]
    records = {}
    for row in rows:
        review_id, category, _chinese, english = (row + (None,) * 4)[:4]
        review_id = norm(review_id)
        category = norm(category)
        english = norm(english)
        if review_id in records:
            raise SystemExit(f"duplicate follow-up id in return: {review_id}")
        if category != "valid_assumption":
            raise SystemExit(f"{review_id}: unexpected category {category!r}")
        if not english:
            raise SystemExit(f"{review_id}: empty English note")
        records[review_id] = english

    path = AUDIT / "followup_review.csv"
    review_rows = read_csv(path)
    review_ids = [row["review_id"] for row in review_rows]
    if set(review_ids) != set(records):
        raise SystemExit(
            f"follow-up id mismatch; csv={sorted(review_ids)} return={sorted(records)}"
        )

    for row in review_rows:
        row["human_label"] = "explicit_assumption"
        row["human_notes"] = records[row["review_id"]]

    write_csv(path, review_rows, list(review_rows[0].keys()))
    print(f"follow-up review: {len(records)} rows written, all explicit_assumption")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--case-xlsx",
        type=Path,
        default=RETURNS / "case_audit_return_2026-12.xlsx",
    )
    parser.add_argument(
        "--followup-xlsx",
        type=Path,
        default=RETURNS / "followup_return_2026-12.xlsx",
    )
    args = parser.parse_args()
    apply_case_audit(args.case_xlsx)
    apply_followup(args.followup_xlsx)


if __name__ == "__main__":
    main()
