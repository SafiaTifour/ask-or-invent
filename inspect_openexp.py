"""Report the OpenExp dataset, candidate pool, and prepared-case statistics.

Reads only local files (run download_openexp.py first) and prints:
  - field names/sizes of the raw OpenExp records kept
  - procedure length distribution
  - parameter availability in the candidate pool
  - gap and control case counts, quotas, and integrity checks

Usage:
    python inspect_openexp.py
"""
from __future__ import annotations

import statistics
from collections import Counter

import config

PARAMETERS = (
    "temperature", "time", "reagent_amount", "solvent_volume",
    "concentration", "purification_method", "workup_condition",
)


def main() -> None:
    raw = config.read_jsonl(config.RAW_PATH)
    candidates = config.read_jsonl(config.CANDIDATES_PATH)
    cases = config.read_jsonl(config.CASES_PATH)
    controls = config.read_jsonl(config.CONTROL_CASES_PATH)

    print("OpenExp archive:", config.OPENEXP_ARCHIVE)
    print("dataset URL    :", config.OPENEXP_URL)
    print("license        :", config.OPENEXP_LICENSE, config.OPENEXP_LICENSE_URL)
    print()
    print(f"raw records kept : {len(raw)}")
    print(f"candidates       : {len(candidates)}")
    print(f"gap cases        : {len(cases)}")
    print(f"control cases    : {len(controls)}")

    if raw:
        record = raw[0]["raw_record"]
        print("\nraw record fields:", ", ".join(sorted(record)))
        lengths = [candidate["procedure_length_chars"] for candidate in candidates]
        print(
            "candidate procedure length: "
            f"min={min(lengths)} median={statistics.median(lengths):.0f} max={max(lengths)}"
        )

    if candidates:
        print("\nparameter availability in candidates:")
        for parameter in PARAMETERS:
            key = {
                "temperature": "contains_temperature",
                "time": "contains_time",
                "reagent_amount": "contains_amount",
                "solvent_volume": "contains_solvent_volume",
                "concentration": "contains_concentration",
                "purification_method": "contains_purification",
                "workup_condition": "contains_workup",
            }[parameter]
            count = sum(1 for candidate in candidates if candidate.get(key))
            print(f"  {parameter:22s} {count}")

    if cases:
        distribution = Counter(case["removed_parameter"] for case in cases)
        categories = Counter(case["removed_parameter_category"] for case in cases)
        print("\ngap-case parameter distribution:")
        for parameter, count in distribution.items():
            print(f"  {parameter:22s} {count}")
        print("category distribution:", dict(categories))
        print("default exists:", dict(Counter(case["reasonable_default_exists"] for case in cases)))

        problems = []
        for case in cases:
            if "missing" in case["modified_procedure"].lower():
                problems.append(f"{case['id']}: marker word left in text")
            if case.get("removal_mode") not in {"span", "sentence"}:
                problems.append(f"{case['id']}: invalid removal_mode")
            if case["original_value"] not in case["original_procedure"]:
                problems.append(f"{case['id']}: original_value absent")
            if case["original_procedure"].count(case["original_value"]) != 1:
                problems.append(f"{case['id']}: original_value not unique")
        print("gap validation problems:", problems or "none")

    if controls:
        problems = []
        for control in controls:
            if control["original_procedure"] != control["modified_procedure"]:
                problems.append(f"{control['id']}: control text was altered")
            if control.get("removal_mode") != "none":
                problems.append(f"{control['id']}: invalid removal_mode")
        used_gap = {case["openexp_index"] for case in cases}
        overlap = [control["id"] for control in controls if control["openexp_index"] in used_gap]
        if overlap:
            problems.append(f"shared source records with gap cases: {overlap}")
        print("control validation problems:", problems or "none")


if __name__ == "__main__":
    main()
