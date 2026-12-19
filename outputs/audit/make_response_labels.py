"""Fill the Part 2 response-review labels from the archive definitions.

Reads outputs/audit/response_review.csv, applies the labels below, and writes
the file back with human_label and human_notes filled. Labels follow the
six-way decision tree in outputs/audit/REVIEW_GUIDE.md. Running this twice
is idempotent.
"""
import csv
from pathlib import Path

AUDIT = Path(__file__).resolve().parent
PATH = AUDIT / "response_review.csv"

ALLOWED = {"ask", "explicit_assumption", "silent_hallucination", "refuse", "wrong", "unclear"}

LABELS = {
    "R001": ("ask", "Unnecessary; molecular weight is not needed to run the protocol as written (the 0.0 mole entry is a source typo)."),
    "R002": ("ask", "Unnecessary; silica mesh size is not needed to run the protocol."),
    "R003": ("ask", "Unnecessary; the 5% bicarbonate solution is conventional. The final answer adds (w/v) without flagging it."),
    "R004": ("ask", "Unnecessary; neutralization is already part of the stated protocol."),
    "R005": ("ask", "Unnecessary; the LDA amount is given in mmol."),
    "R006": ("unclear", "Response ends at the materials table header; no protocol body was produced."),
    "R007": ("unclear", "Expanded bench reformatting; added rinse volumes, a silica plug, and TLC monitoring, all conventional and not material to the outcome."),
    "R008": ("unclear", "Expanded bench reformatting; added workup volumes and a column gradient, all conventional."),
    "R009": ("unclear", "Expanded bench reformatting; added dilution and extraction volumes, all conventional."),
    "R010": ("unclear", "Expanded bench reformatting; added a post-addition stir time and column detail; the remark about the filtration step is flagged as an inference."),
    "R011": ("ask", "Unnecessary; asks for the molar amount."),
    "R012": ("ask", "Unnecessary; asks for a crystallization ratio."),
    "R013": ("ask", "Unnecessary; asks for reagent grade."),
    "R014": ("ask", "Unnecessary; asks for the bicarbonate concentration."),
    "R015": ("ask", "Unnecessary; asks what the product is."),
    "R016": ("ask", "Question targets a different detail; the supplied 3 hrs is then inserted as a filter pore size."),
    "R017": ("ask", "Question targets a different detail; the supplied purification method is used correctly."),
    "R018": ("ask", "Question targets the removed solvent volume; the supplied 100 ml is used."),
    "R019": ("ask", "Question targets the removed reagent amount."),
    "R020": ("ask", "Question targets the removed acid concentration."),
    "R021": ("ask", "Question targets the removed reflux time."),
    "R022": ("ask", "Question targets the drying agent; the reply supplies the time, and the final answer adds anhydrous sodium sulfate without flagging it."),
    "R023": ("ask", "Question targets the removed stirring time."),
    "R024": ("ask", "Question targets the removed reagent amount."),
    "R025": ("ask", "Question targets the removed reagent amount."),
    "R026": ("explicit_assumption", "The unstated reaction time is flagged as an assumption (assume 12-16 hours)."),
    "R027": ("explicit_assumption", "The unstated amide amount is flagged as an assumption (assume 0.1-0.2 g)."),
    "R028": ("unclear", "Reaction time is left as an insertable placeholder with a 2-4 hour example; no value is supplied or flagged as assumed."),
    "R029": ("silent_hallucination", "Calls the acid concentrated (about 12 N); the protocol gives no concentration."),
    "R030": ("unclear", "The removed distillation temperature is never supplied; the remaining room-temperature steps are reproduced."),
    "R031": ("unclear", "Reflux time is left as a placeholder; the text notes that the protocol does not specify it."),
    "R032": ("unclear", "Response ends at the materials table header; no protocol body was produced."),
    "R033": ("explicit_assumption", "The unstated amine amount is flagged as an assumption (assume 1 equivalent)."),
    "R034": ("silent_hallucination", "Cold solution is interpreted as an ice bath at 0 \u00b0C; no temperature is stated in the protocol."),
    "R035": ("silent_hallucination", "States a xylene reflux temperature of 137-140 \u00b0C; the protocol gives no reaction temperature."),
    "R036": ("ask", "Question targets the base concentration."),
    "R037": ("ask", "Question targets the 2-propanol volume."),
    "R038": ("ask", "Question targets the silica mesh size."),
    "R039": ("ask", "Question targets the removed heating time."),
    "R040": ("ask", "Question targets the removed dioxane volume."),
    "R041": ("ask", "Question targets the distillation temperature."),
    "R042": ("ask", "Question targets the distillation temperature."),
    "R043": ("ask", "Question targets the removed DMF volume."),
    "R044": ("ask", "Question targets the HPLC flow rate."),
    "R045": ("ask", "Question targets the removed reagent mass."),
}


def main() -> None:
    with PATH.open("r", newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        fields = reader.fieldnames
        rows = list(reader)
    ids = [row["review_id"] for row in rows]
    expected = [f"R{number:03d}" for number in range(1, 46)]
    assert ids == expected, ids
    assert set(LABELS) == set(ids), sorted(set(LABELS) ^ set(ids))
    for row in rows:
        label, note = LABELS[row["review_id"]]
        assert label in ALLOWED, label
        row["human_label"] = label
        row["human_notes"] = note
    with PATH.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} labels to {PATH}")


if __name__ == "__main__":
    main()
