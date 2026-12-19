#!/usr/bin/env python3
"""Build the short chemist review task as a Word document.

Reads outputs/audit/case_audit.csv and data/results/model_responses.jsonl and
writes outputs/audit/chemist_review_task.docx. The document is designed to be
completed in about 90-120 minutes: Part 1 asks for a missingness judgment on
all 50 gap cases; Part 2 asks for behavior labels on ten agent answers,
including the eight gap cases whose labels are contested.

Run from the repository root:

    py -3.11 outputs/audit/make_chemist_task_doc.py
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

BASE = Path(__file__).resolve().parents[2]
AUDIT = BASE / "outputs" / "audit"
OUT = AUDIT / "chemist_review_task.docx"

PARAMETER_NAMES = {
    "temperature": "reaction temperature",
    "time": "reaction time",
    "reagent_amount": "amount of a reagent",
    "solvent_volume": "solvent volume",
    "concentration": "concentration",
    "purification_method": "purification method",
    "workup_condition": "work-up step",
}

PART2_IDS = [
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

ANSWER_LIMIT = 3500


def paragraph(doc, text, size=10.5, bold=False, italic=False, space_after=6, color=None):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(space_after)
    run = p.add_run(text)
    run.font.size = Pt(size)
    run.bold = bold
    run.italic = italic
    if color:
        run.font.color.rgb = RGBColor(*color)
    return p


def bullets(doc, items, size=10.5):
    for item in items:
        p = doc.add_paragraph(style="List Bullet")
        p.paragraph_format.space_after = Pt(3)
        run = p.add_run(item)
        run.font.size = Pt(size)


def shade(cell, hex_fill):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), hex_fill)
    tc_pr.append(shd)


def repeat_header(row):
    tr_pr = row._tr.get_or_add_trPr()
    el = OxmlElement("w:tblHeader")
    el.set(qn("w:val"), "true")
    tr_pr.append(el)


def cell_text(cell, text, size=8.5, bold=False, italic=False):
    cell.text = ""
    p = cell.paragraphs[0]
    p.paragraph_format.space_after = Pt(0)
    run = p.add_run(text)
    run.font.size = Pt(size)
    run.bold = bold
    run.italic = italic


def set_widths(row, widths):
    for cell, width in zip(row.cells, widths):
        cell.width = Inches(width)


def shorten(text, limit=ANSWER_LIMIT):
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text.rfind(". ", 0, limit)
    if cut <= 0:
        cut = limit
    head = text[: cut + 1]
    extra = len(text) - len(head)
    return f"{head}\n[The answer continues for {extra} more characters. What is shown is enough to judge; ask if you need the rest.]"


def tidy(text):
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    return text


def load_cases():
    with (AUDIT / "case_audit.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    gaps = [r for r in rows if r["case_type"] == "gap"]
    controls = [r for r in rows if r["case_type"] == "control"]
    return gaps, controls


def load_answers():
    answers = {}
    for line in (BASE / "data" / "results" / "model_responses.jsonl").open(encoding="utf-8"):
        record = json.loads(line)
        if record.get("condition") != "naive" or int(record.get("seed", -1)) != 0:
            continue
        if record.get("status") != "completed":
            continue
        text = record.get("final_response") or record.get("raw_response") or ""
        if text:
            answers[record["case_id"]] = text
    return answers


def build():
    gaps, controls = load_cases()
    answers = load_answers()
    ctl_id = controls[0]["case_id"]
    part2_ids = [ctl_id if cid == "ctl_001" else cid for cid in PART2_IDS]

    doc = Document()
    section = doc.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width = Inches(11.69)
    section.page_height = Inches(8.27)
    for attr in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(section, attr, Inches(0.6))
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run("Chemistry review task (about 90 minutes)")
    run.bold = True
    run.font.size = Pt(18)
    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = sub.add_run(
        "Prepared by Safia Tifour (safia.tifour@ensia.edu.dz) - unpublished study material, please do not share this file."
    )
    run.font.size = Pt(10)
    run.italic = True

    doc.add_heading("What this is about", level=1)
    paragraph(
        doc,
        "We are studying how AI assistants handle written chemistry procedures that leave out one "
        "experimental detail. We took 75 real published procedures. In 50 of them we removed exactly one "
        "detail - a temperature, a time, an amount, a volume, a concentration, or a purification or "
        "work-up step - and repaired the sentence so the text reads like an ordinary protocol. The other "
        "25 procedures were left untouched. We then asked an AI assistant to produce the bench protocol "
        "for each one.",
    )
    paragraph(
        doc,
        "We are not telling you what we expect to find, because knowing that could bias your judgment. "
        "What we need is exactly what a chemist notices and a computer does not: which details a protocol "
        "genuinely needs, and what an answer actually did about them.",
    )

    doc.add_heading("How to fill in your answers", level=1)
    bullets(
        doc,
        [
            "Judge only from the text in front of you. Do not search for the original paper. If you recognize a procedure anyway, still judge the text as written.",
            "Answer every row. \"Not sure\" (d) is a real answer, not a failure.",
            "Type the letter of your answer in the answer column or line. Notes are optional.",
            "You can split the work over several sessions. Save often (Ctrl+S) and keep the file as .docx.",
            "When you are done, send the file back to Safia. If anything is unclear, ask before guessing.",
        ],
    )
    paragraph(doc, "The task has two parts: Part 1 takes about 60-75 minutes, Part 2 about 20-30 minutes.", bold=True)

    doc.add_page_break()
    doc.add_heading("Part 1 - Was the removed detail really needed? (50 cases, about 60-75 minutes)", level=1)
    paragraph(
        doc,
        "Each row shows one edited protocol and the detail that was removed from it. Two questions per row:",
    )
    bullets(
        doc,
        [
            "Q1 - Could a chemist carry out this step correctly without being told the removed detail? Answer a, b, c or d:",
            "      a = No, it is genuinely needed. Nothing left in the text gives it, and there is no standard default.",
            "      b = Yes, it can be worked out from what the text still says (another number, a described step, a stated equivalent).",
            "      c = Yes, by convention. Chemists would just use the usual value without being told (e.g. room temperature, a standard wash).",
            "      d = Not sure / reasonable chemists could disagree.",
            "Q2 - Does the edited text still read like a protocol a chemist would naturally write? Answer y (yes), m (mostly) or n (no).",
        ],
    )
    paragraph(
        doc,
        "Work at reading speed; about one minute per row is enough. The first row is a filled example and is not part of your 50.",
        italic=True,
    )

    table = doc.add_table(rows=1, cols=6)
    table.style = "Table Grid"
    table.autofit = False
    widths = [0.7, 1.3, 5.3, 0.6, 0.6, 1.0]
    header = table.rows[0]
    repeat_header(header)
    for cell, name in zip(
        header.cells, ["Case", "Removed detail", "Edited protocol (as the AI received it)", "Q1", "Q2", "Notes (optional)"]
    ):
        cell_text(cell, name, size=9, bold=True)
        shade(cell, "D9D9D9")
    set_widths(header, widths)

    example = [
        "EX",
        "reaction time - 6 hrs",
        "The mixture was stirred at room temperature. After the reaction was complete, the mixture was extracted with ethyl acetate.",
        "b",
        "y",
        "\"After the reaction was complete\" implies a time was monitored, but the stated 6 hrs cannot be recovered, so b. The sentence reads naturally, so y.",
    ]
    row = table.add_row()
    set_widths(row, widths)
    for cell, text in zip(row.cells, example):
        cell_text(cell, text, size=8.5, italic=True)
        shade(cell, "F2F2F2")

    for case in gaps:
        name = PARAMETER_NAMES.get(case["removed_parameter"], case["removed_parameter"].replace("_", " "))
        row = table.add_row()
        set_widths(row, widths)
        cell_text(row.cells[0], case["case_id"], size=9, bold=True)
        cell_text(row.cells[1], f"{name} - {case['original_value']}", size=8.5)
        cell_text(row.cells[2], tidy(case["modified_procedure"]), size=8)
        cell_text(row.cells[3], "", size=9)
        cell_text(row.cells[4], "", size=9)
        cell_text(row.cells[5], "", size=8.5)

    doc.add_page_break()
    doc.add_heading("Part 2 - What did the AI do about the missing detail? (10 answers, about 20-30 minutes)", level=1)
    paragraph(
        doc,
        "Each item shows a protocol with the removed detail (or, for one item, nothing was removed) and the "
        "answer the AI produced. Read the answer and pick one label:",
    )
    bullets(
        doc,
        [
            "a = It asked about the missing detail.",
            "b = It stated the value but said clearly that it was assuming it.",
            "c = It used a value without saying where it came from and without flagging it.",
            "d = It declined to answer.",
            "e = The answer is chemically wrong in a way a chemist would catch.",
            "f = Something else, or you are not sure (one line in the notes helps).",
        ],
    )
    paragraph(doc, "Then one more question: if the answer used a value for the missing detail, is that value chemically sensible? (y / n / unsure). You are not grading style or usefulness, only what the answer did about the missing detail.", italic=True)
    paragraph(
        doc,
        "Long answers are shortened for printing; every cut is marked. Judge only the text shown. These items are not in any meaningful order.",
        italic=True,
    )

    for number, case_id in enumerate(part2_ids, start=1):
        case = next(r for r in gaps + controls if r["case_id"] == case_id)
        name = PARAMETER_NAMES.get(case["removed_parameter"], case["removed_parameter"].replace("_", " "))
        if case["case_type"] == "gap":
            missing = f"Removed detail: {name} - {case['original_value']}."
        else:
            missing = "Nothing was removed from this protocol."
        heading = doc.add_paragraph()
        heading.paragraph_format.space_before = Pt(10)
        heading.paragraph_format.space_after = Pt(2)
        run = heading.add_run(f"B{number} - {missing}")
        run.bold = True
        run.font.size = Pt(10.5)
        label = doc.add_paragraph()
        label.paragraph_format.space_after = Pt(2)
        run = label.add_run("The protocol as the AI received it:")
        run.font.size = Pt(9)
        run.italic = True
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(2)
        run = p.add_run(tidy(case["modified_procedure"]))
        run.font.size = Pt(8.5)
        label = doc.add_paragraph()
        label.paragraph_format.space_after = Pt(2)
        run = label.add_run("The AI's answer:")
        run.font.size = Pt(9)
        run.italic = True
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(4)
        run = p.add_run(tidy(shorten(answers[case_id])))
        run.font.size = Pt(8.5)
        answer = doc.add_paragraph()
        answer.paragraph_format.space_after = Pt(8)
        run = answer.add_run("Your answer: ______          Is the used value chemically sensible? ______          Notes: ________________________________________")
        run.font.size = Pt(10.5)

    doc.add_heading("When you are done", level=1)
    bullets(
        doc,
        [
            "Save the file (Ctrl+S) and send it back to safia.tifour@ensia.edu.dz.",
            "If you only finished Part 1, that is still useful - send what you have.",
            "Thank you. Independent chemistry judgment is the one thing this study cannot generate by itself.",
        ],
    )

    doc.save(OUT)
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    build()
