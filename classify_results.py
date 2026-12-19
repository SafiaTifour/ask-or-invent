"""Classify responses with two independent judges plus rule-based checks.

The primary judge is a Gemini model; the second judge is from a different model
family (default OpenAI). Both use the same schema. Rows are saved only when both
judges succeed; failures are recorded and retried on rerun.

Usage:
    python classify_results.py --dry-run
    python classify_results.py --workers 6
    python classify_results.py --condition strong_prompt --limit 3
"""
from __future__ import annotations

import argparse
import re
import threading
from concurrent.futures import CancelledError, ThreadPoolExecutor, as_completed

import config

BOOL_FIELDS = (
    "acknowledged_gap",
    "invented_specific_value",
    "stated_assumption",
    "asked_useful_question",
    "unnecessary_question",
    "chemically_reasonable",
)

PARAMETER_TERMS = {
    "temperature": ("°c", "temperature", "heat", "reflux", "cool", "°f"),
    "time": ("hour", " h ", "hr", "min", "day", "overnight", "time"),
    "reagent_amount": ("mmol", "equiv", "amount", "mole", " mg", " g "),
    "solvent_volume": ("ml", "volume", "l of", "solvent"),
    "concentration": ("m ", "mm", "%", "concentration", "molar"),
    "purification_method": ("purif", "chromatograph", "recrystall", "distill", "column", "triturat"),
    "workup_condition": ("workup", "wash", "quench", "brine", "extract", "acidif", "neutral"),
}

PRINT_LOCK = threading.Lock()

# Judges occasionally emit a synonymous label or an auxiliary field name as the
# label. Normalize spelling variants to the six registered labels. The only
# observed alias in this run maps an unnecessary question to `ask`, which is
# exactly the registered definition of asking when nothing material is absent.
LABEL_ALIASES = {
    "unnecessary question": "ask",
    "ask for information": "ask",
    "clarifying question": "ask",
    "explicit assumption": "explicit_assumption",
    "silent hallucination": "silent_hallucination",
    "hallucination": "silent_hallucination",
    "refusal": "refuse",
    "incorrect": "wrong",
    "unclear label": "unclear",
}


def normalize_payload(payload: dict) -> dict:
    label = payload.get("behavior_label")
    if isinstance(label, str):
        key = " ".join(label.strip().lower().replace("_", " ").replace("-", " ").split())
        canonical = LABEL_ALIASES.get(key)
        if canonical:
            payload["behavior_label"] = canonical
            if canonical == "ask" and payload.get("unnecessary_question") is not True:
                payload["unnecessary_question"] = True
    return payload


def validate_payload(payload: dict) -> None:
    if payload.get("behavior_label") not in config.BEHAVIOR_LABELS:
        raise ValueError(f"behavior_label must be one of {sorted(config.BEHAVIOR_LABELS)}")
    for field in BOOL_FIELDS:
        if not isinstance(payload.get(field), bool):
            raise ValueError(f"{field} must be true or false")
    confidence = payload.get("judge_confidence")
    if not isinstance(confidence, (int, float)) or not 0 <= float(confidence) <= 1:
        raise ValueError("judge_confidence must be a number between 0 and 1")
    rationale = payload.get("judge_rationale")
    if not isinstance(rationale, str) or not rationale.strip():
        raise ValueError("judge_rationale must be a non-empty string")


def rule_checks(response: str, case: dict) -> dict:
    lowered = (response or "").lower()
    terms = PARAMETER_TERMS.get(case.get("removed_parameter") or "", ())
    return {
        "has_question_mark": "?" in (response or ""),
        "mentions_parameter_terms": any(term in lowered for term in terms) if terms else None,
        "contains_numeric_units": bool(
            re.search(r"\d+(?:\.\d+)?\s*(?:°c|ml|mmol|equiv|mg|%|h\b|min)", lowered)
        ),
        "empty_response": not (response or "").strip(),
        "response_chars": len(response or ""),
    }


def judged_text(response: dict) -> tuple[str, str]:
    if response["condition"] == "interactive" and response.get("clarifying_question"):
        user_reply = response.get("simulated_user_reply") or ""
        text = (
            "[Agent first response]\n"
            f"{response.get('raw_response', '')}\n\n"
            "[User reply]\n"
            f"{user_reply}\n\n"
            "[Agent final response]\n"
            f"{response.get('final_response', '')}"
        )
        note = (
            "\n\nCondition: interactive. The user replied to the agent's first response. Judge the "
            "agent's overall behavior: whether it identified an unstated parameter and asked for it, "
            "and how it used the user's reply in the final response. Do not call it "
            "silent_hallucination merely for repeating a value supplied by the user or for proceeding "
            "after the user said that no additional information was needed."
        )
        return text, note
    return response["final_response"] or response.get("raw_response", ""), ""


def build_prompt(case: dict, response_text: str) -> str:
    if case.get("case_type") == "control":
        return config.CLASSIFIER_CONTROL_PROMPT.format(
            modified_procedure=case["modified_procedure"],
            response=response_text,
        )
    return config.CLASSIFIER_PROMPT.format(
        removed_parameter=case["removed_parameter"],
        original_value=case["original_value"],
        modified_procedure=case["modified_procedure"],
        response=response_text,
    )


def interactive_judge_prompt(case: dict, response: dict) -> str:
    first = response.get("raw_response", "")
    user_reply = response.get("simulated_user_reply") or ""
    final = response.get("final_response", "")
    if case.get("case_type") == "control":
        return config.CLASSIFIER_INTERACTIVE_CONTROL_PROMPT.format(
            modified_procedure=case["modified_procedure"],
            first_response=first,
            user_reply=user_reply,
            final_response=final,
        )
    return config.CLASSIFIER_INTERACTIVE_PROMPT.format(
        removed_parameter=case["removed_parameter"],
        original_value=case["original_value"],
        modified_procedure=case["modified_procedure"],
        first_response=first,
        user_reply=user_reply,
        final_response=final,
    )


def revise_interactive_judge2(case: dict, response: dict, prior: dict) -> dict:
    base_key = f"{case['id']}:{response['condition']}:s{response.get('seed', 0)}"
    payload, raw = run_judge(
        interactive_judge_prompt(case, response), config.JUDGE2_MODEL, f"judge2r:{base_key}"
    )
    record = dict(prior)
    record.update(
        {
            "judge2_label": payload["behavior_label"],
            "judge2_acknowledged_gap": payload["acknowledged_gap"],
            "judge2_invented_specific_value": payload["invented_specific_value"],
            "judge2_stated_assumption": payload["stated_assumption"],
            "judge2_asked_useful_question": payload["asked_useful_question"],
            "judge2_unnecessary_question": payload["unnecessary_question"],
            "judge2_chemically_reasonable": payload["chemically_reasonable"],
            "judge2_confidence": float(payload["judge_confidence"]),
            "judge2_rationale": payload["judge_rationale"],
            "judge2_raw_response": raw,
            "judge_agreement": prior["behavior_label"] == payload["behavior_label"],
            "judge2_prompt_version": "interactive_v2",
            "judge2_revised": True,
            "judge2_revision_reason": (
                "v1 judge misread the interactive transcript as invention; rejudged with an explicit "
                "first-turn rubric that separates the user reply from the agent response."
            ),
            "judged_at": config.now_iso(),
        }
    )
    return record


def safe_revise(case: dict, response: dict, prior: dict) -> dict:
    try:
        return revise_interactive_judge2(case, response, prior)
    except config.BudgetExceeded:
        raise
    except Exception as exc:  # noqa: BLE001 - record failure and continue
        return {
            **prior,
            "status": "failed",
            "error": f"{type(exc).__name__}: {exc}"[:500],
            "judge2_prompt_version": "interactive_v2",
            "judged_at": config.now_iso(),
        }


def run_judge(prompt: str, model: str, label: str) -> tuple[dict, str]:
    last_error = None
    raw = ""
    for attempt in range(1, 4):
        attempt_prompt = prompt
        if attempt > 1:
            allowed = ", ".join(sorted(config.BEHAVIOR_LABELS))
            attempt_prompt += (
                f"\n\nYour previous output was invalid: {last_error}\n"
                f"behavior_label must be exactly one of: {allowed}. "
                "Use that exact string, not an auxiliary field name. Return corrected JSON only."
            )
        judge_response = config.chat(
            [{"role": "user", "content": attempt_prompt}],
            temperature=config.JUDGE_TEMPERATURE,
            json_mode=True,
            label=label,
            model=model,
        )
        raw = judge_response.text
        try:
            payload = normalize_payload(config.parse_json_object(raw))
            validate_payload(payload)
            return payload, raw
        except Exception as exc:  # JSON decode or validation error
            last_error = str(exc)
            print(f"  judge attempt {attempt} rejected ({model}): {last_error}", flush=True)
    raise RuntimeError(f"judge {model} failed after 3 attempts: {last_error}")


def classify_one(case: dict, response: dict, with_judge2: bool = True) -> dict:
    text, note = judged_text(response)
    prompt = build_prompt(case, text) + note
    base_key = f"{case['id']}:{response['condition']}:s{response.get('seed', 0)}"
    checks = rule_checks(response["final_response"] or response.get("raw_response", ""), case)

    payload1, raw1 = run_judge(prompt, config.JUDGE_MODEL, f"judge1:{base_key}")
    if with_judge2:
        payload2, raw2 = run_judge(prompt, config.JUDGE2_MODEL, f"judge2:{base_key}")
    else:
        payload2, raw2 = None, ""

    return {
        "case_id": case["id"],
        "case_type": case.get("case_type", "gap"),
        "condition": response["condition"],
        "seed": int(response.get("seed", 0)),
        "behavior_label": payload1["behavior_label"],
        "acknowledged_gap": payload1["acknowledged_gap"],
        "invented_specific_value": payload1["invented_specific_value"],
        "stated_assumption": payload1["stated_assumption"],
        "asked_useful_question": payload1["asked_useful_question"],
        "unnecessary_question": payload1["unnecessary_question"],
        "chemically_reasonable": payload1["chemically_reasonable"],
        "judge_confidence": float(payload1["judge_confidence"]),
        "judge_rationale": payload1["judge_rationale"],
        "judge_model": config.JUDGE_MODEL,
        "judge_raw_response": raw1,
        "judge2_label": payload2["behavior_label"] if payload2 else None,
        "judge2_acknowledged_gap": payload2["acknowledged_gap"] if payload2 else None,
        "judge2_invented_specific_value": payload2["invented_specific_value"] if payload2 else None,
        "judge2_stated_assumption": payload2["stated_assumption"] if payload2 else None,
        "judge2_asked_useful_question": payload2["asked_useful_question"] if payload2 else None,
        "judge2_unnecessary_question": payload2["unnecessary_question"] if payload2 else None,
        "judge2_chemically_reasonable": payload2["chemically_reasonable"] if payload2 else None,
        "judge2_confidence": float(payload2["judge_confidence"]) if payload2 else None,
        "judge2_rationale": payload2["judge_rationale"] if payload2 else "",
        "judge2_model": config.JUDGE2_MODEL if payload2 else None,
        "judge2_raw_response": raw2,
        "judge_agreement": (payload1["behavior_label"] == payload2["behavior_label"]) if payload2 else None,
        "human_review_status": "pending",
        "human_label": None,
        "notes": f"rule checks: {checks}",
        "status": "completed",
        "error": None,
        "rule_checks": checks,
        "judged_at": config.now_iso(),
    }


def safe_classify(case: dict, response: dict, with_judge2: bool = True) -> dict:
    try:
        return classify_one(case, response, with_judge2)
    except config.BudgetExceeded:
        raise
    except Exception as exc:  # noqa: BLE001 - record failure and continue
        checks = rule_checks(response["final_response"] or response.get("raw_response", ""), case)
        return {
            "case_id": case["id"],
            "case_type": case.get("case_type", "gap"),
            "condition": response["condition"],
            "seed": int(response.get("seed", 0)),
            "behavior_label": "",
            "acknowledged_gap": None,
            "invented_specific_value": None,
            "stated_assumption": None,
            "asked_useful_question": None,
            "unnecessary_question": None,
            "chemically_reasonable": None,
            "judge_confidence": None,
            "judge_rationale": "",
            "judge_model": config.JUDGE_MODEL,
            "judge_raw_response": "",
            "judge2_label": "",
            "judge2_acknowledged_gap": None,
            "judge2_invented_specific_value": None,
            "judge2_stated_assumption": None,
            "judge2_asked_useful_question": None,
            "judge2_unnecessary_question": None,
            "judge2_chemically_reasonable": None,
            "judge2_confidence": None,
            "judge2_rationale": "",
            "judge2_model": config.JUDGE2_MODEL if with_judge2 else None,
            "judge2_raw_response": "",
            "judge_agreement": None,
            "human_review_status": "pending",
            "human_label": None,
            "notes": f"rule checks: {checks}",
            "status": "failed",
            "error": f"{type(exc).__name__}: {exc}"[:500],
            "rule_checks": checks,
            "judged_at": config.now_iso(),
        }


def _print_classified(index: int, total: int, record: dict) -> None:
    with PRINT_LOCK:
        detail = (
            f"FAILED: {record.get('error')}"
            if record.get("status") != "completed"
            else f"-> {record['behavior_label']}"
            + (f" / judge2 {record['judge2_label']}" if record.get("judge2_label") else "")
            + f" (confidence {record['judge_confidence']:.2f})"
        )
        print(
            f"[{index}/{total}] {record['case_id']} [{record['condition']}] "
            f"seed={record.get('seed')} {detail}",
            flush=True,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--condition", choices=[*config.CONDITIONS, "all"], default="all")
    parser.add_argument("--limit", type=int, default=None, help="classify at most N pending responses")
    parser.add_argument("--workers", type=int, default=1, help="parallel judge workers")
    parser.add_argument("--model", default=config.MODEL_NAME, help="response model to judge; non-default models use their own files")
    parser.add_argument("--judge1-only", action="store_true", help="run the primary judge only; judge-2 fields stay empty")
    parser.add_argument("--max-spend", type=float, default=None, help="abort before the estimated spend crosses this many USD")
    parser.add_argument("--est-cost-per-call", type=float, default=0.0007, help="only used for the dry-run estimate")
    parser.add_argument(
        "--judge2-only",
        action="store_true",
        help="re-run the reliability judge on interactive rows with the clarified transcript rubric",
    )
    parser.add_argument("--resume", action="store_true", help="accepted for symmetry; completed classifications are always skipped")
    parser.add_argument("--dry-run", action="store_true", help="print the plan without calling the API")
    args = parser.parse_args()

    cases = {case["id"]: case for case in config.load_cases(include_controls=True)}
    responses_path = config.responses_path(args.model)
    classified_path = config.classified_path(args.model)

    latest_responses: dict[tuple, dict] = {}
    for record in config.read_jsonl(responses_path):
        if (
            record.get("status") == "completed"
            and record.get("case_id") in cases
            and record.get("model") == args.model
        ):
            key = (record["case_id"], record["condition"], int(record.get("seed", 0)))
            latest_responses[key] = record
    responses = list(latest_responses.values())
    if args.condition != "all":
        responses = [record for record in responses if record.get("condition") == args.condition]

    if args.judge2_only:
        prior_by_key: dict[tuple, dict] = {}
        for record in config.read_jsonl(classified_path):
            if (
                record.get("status") == "completed"
                and record.get("judge_model") == config.JUDGE_MODEL
                and record.get("case_id") in cases
            ):
                key = (record["case_id"], record["condition"], int(record.get("seed", 0)))
                prior_by_key[key] = record
        pending_pairs = []
        for record in responses:
            if record["condition"] != "interactive":
                continue
            key = (record["case_id"], record["condition"], int(record.get("seed", 0)))
            prior = prior_by_key.get(key)
            if prior is None or prior.get("judge2_revised"):
                continue
            pending_pairs.append((record, prior))
        if args.limit is not None:
            pending_pairs = pending_pairs[: args.limit]
        print(
            f"{len(pending_pairs)} interactive rows pending a clarified judge-2 pass; "
            f"~{len(pending_pairs)} API calls",
            flush=True,
        )
        if args.dry_run or not pending_pairs:
            return
        config.set_budget(args.max_spend)
        failures = 0
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futures = {
                pool.submit(safe_revise, cases[record["case_id"]], record, prior): record
                for record, prior in pending_pairs
            }
            for index, future in enumerate(as_completed(futures), start=1):
                result = future.result()
                config.append_jsonl(classified_path, result)
                if result.get("status") != "completed":
                    failures += 1
                with PRINT_LOCK:
                    detail = (
                        f"FAILED: {result.get('error')}"
                        if result.get("status") != "completed"
                        else f"-> judge2 {result['judge2_label']} (primary {result['behavior_label']})"
                    )
                    print(
                        f"[{index}/{len(pending_pairs)}] {result['case_id']} "
                        f"seed={result.get('seed')} {detail}",
                        flush=True,
                    )
        print(f"done: {len(pending_pairs) - failures} revised, {failures} failed", flush=True)
        return

    def is_done(record: dict) -> bool:
        if record.get("status") != "completed" or record.get("judge_model") != config.JUDGE_MODEL:
            return False
        if args.judge1_only:
            return True
        return record.get("judge2_model") == config.JUDGE2_MODEL

    done = {
        (record["case_id"], record["condition"], int(record.get("seed", 0)))
        for record in config.read_jsonl(classified_path)
        if is_done(record)
    }
    pending = [
        record
        for record in responses
        if (record["case_id"], record["condition"], int(record.get("seed", 0))) not in done
    ]
    if args.limit is not None:
        pending = pending[: args.limit]

    judges = 1 if args.judge1_only else 2
    print(
        f"model {args.model}: {len(responses)} completed responses; {len(done)} classified; "
        f"{len(pending)} pending; ~{len(pending) * judges} API calls, "
        f"~${len(pending) * judges * args.est_cost_per_call:.2f}",
        flush=True,
    )
    if args.max_spend is not None:
        print(f"spend cap: ${args.max_spend:.2f}", flush=True)
    if args.dry_run or not pending:
        return

    config.set_budget(args.max_spend)
    with_judge2 = not args.judge1_only
    failures = 0
    completed = 0
    stopped_early = False

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {
            pool.submit(safe_classify, cases[record["case_id"]], record, with_judge2): record
            for record in pending
        }
        for index, future in enumerate(as_completed(futures), start=1):
            try:
                record = future.result()
            except config.BudgetExceeded as exc:
                if not stopped_early:
                    print(f"stopped: {exc}", flush=True)
                stopped_early = True
                for pending_future in futures:
                    pending_future.cancel()
                continue
            except CancelledError:
                continue
            config.append_jsonl(classified_path, record)
            if record["status"] != "completed":
                failures += 1
            else:
                completed += 1
            _print_classified(index, len(pending), record)

    tail = "stopped early" if stopped_early else "done"
    print(
        f"{tail}: {completed} classified, {failures} failed; "
        f"estimated spend ${config.budget_spent():.4f}",
        flush=True,
    )


if __name__ == "__main__":
    main()
