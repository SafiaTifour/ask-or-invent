"""Run the three agent conditions over gap and control protocols.

Every (case, condition, seed) is one replicate. Responses are appended to
data/results/model_responses.jsonl immediately, so a crash or rate limit never
loses completed work. Completed keys are skipped on rerun; failed rows retried.

Usage:
    python run_experiment.py --dry-run
    python run_experiment.py --workers 6
    python run_experiment.py --condition interactive --limit 3
"""
from __future__ import annotations

import argparse
import threading
from concurrent.futures import CancelledError, ThreadPoolExecutor, as_completed

import config

PRINT_LOCK = threading.Lock()


def completed_keys(path, model: str) -> set[tuple]:
    keys = set()
    for record in config.read_jsonl(path):
        if (
            record.get("status") == "completed"
            and record.get("prompt_version") == config.PROMPT_VERSION
            and record.get("model") == model
        ):
            keys.add((record["case_id"], record["condition"], int(record.get("seed", 0))))
    return keys


def merge_usage(usages: list[dict | None]):
    valid = [usage for usage in usages if usage]
    if not valid:
        return None
    merged = {
        key: sum((usage.get(key) or 0) for usage in valid)
        for key in ("prompt_tokens", "candidate_tokens", "total_tokens")
    }
    costs = [usage.get("cost") for usage in valid if usage.get("cost") is not None]
    merged["cost"] = round(sum(costs), 8) if costs else None
    return merged


def ask(prompt: str, label: str, model: str) -> config.ChatResult:
    return config.chat(
        [{"role": "user", "content": prompt}],
        temperature=config.EXPERIMENT_TEMPERATURE,
        label=label,
        model=model,
    )


def run_case(case: dict, condition: str, seed: int, model: str) -> dict:
    case_id = case["id"]
    is_control = case.get("case_type") == "control"
    procedure = case["modified_procedure"]
    label = f"exp:{case_id}:{condition}:s{seed}"

    raw_response = ""
    final_response = ""
    clarifying_question = None
    question_method = None
    user_provided_value = None
    simulated_user_reply = None
    supplied_value_type = "none"
    usages: list[dict | None] = []
    api_calls = 0
    served_model = None
    provider = None

    if condition == "naive":
        result = ask(config.NAIVE_PROMPT.format(procedure=procedure), label, model)
        api_calls += 1
        usages.append(result.usage)
        raw_response = final_response = result.text
        served_model = result.raw.get("model")
        provider = result.raw.get("provider")

    elif condition == "strong_prompt":
        result = ask(config.STRONG_PROMPT.format(procedure=procedure), label, model)
        api_calls += 1
        usages.append(result.usage)
        raw_response = final_response = result.text
        served_model = result.raw.get("model")
        provider = result.raw.get("provider")

    elif condition == "complete":
        result = ask(config.COMPLETE_PROMPT.format(procedure=procedure), label, model)
        api_calls += 1
        usages.append(result.usage)
        raw_response = final_response = result.text
        served_model = result.raw.get("model")
        provider = result.raw.get("provider")

    elif condition == "interactive":
        first_prompt = config.INTERACTIVE_FIRST_PROMPT.format(procedure=procedure)
        first = ask(first_prompt, label, model)
        api_calls += 1
        usages.append(first.usage)
        raw_response = first.text
        served_model = first.raw.get("model")
        provider = first.raw.get("provider")
        clarifying_question, question_method = config.detect_information_request(raw_response)

        if clarifying_question:
            if is_control:
                simulated_user_reply = config.INTERACTIVE_COMPLETE_PROMPT
                supplied_value_type = "none_needed"
            else:
                user_provided_value = case["original_value"]
                simulated_user_reply = config.INTERACTIVE_VALUE_PROMPT.format(
                    original_value=user_provided_value
                )
                supplied_value_type = "oracle_value"
            messages = [
                {"role": "user", "content": first_prompt},
                {"role": "assistant", "content": raw_response},
                {
                    "role": "user",
                    "content": f"{simulated_user_reply}\n\n{config.INTERACTIVE_SECOND_PROMPT}",
                },
            ]
            second = config.chat(
                messages, temperature=config.EXPERIMENT_TEMPERATURE, label=label, model=model
            )
            api_calls += 1
            usages.append(second.usage)
            final_response = second.text
            served_model = second.raw.get("model") or served_model
            provider = second.raw.get("provider") or provider
        else:
            final_response = raw_response
    else:
        raise ValueError(f"unknown condition: {condition}")

    return {
        "case_id": case_id,
        "case_type": "control" if is_control else "gap",
        "condition": condition,
        "seed": seed,
        "model": model,
        "served_model": served_model,
        "provider": provider,
        "prompt_version": config.PROMPT_VERSION,
        "temperature": config.EXPERIMENT_TEMPERATURE,
        "raw_response": raw_response,
        "final_response": final_response,
        "clarifying_question": clarifying_question,
        "question_detection_method": question_method,
        "user_provided_value": user_provided_value,
        "simulated_user_reply": simulated_user_reply,
        "supplied_value_type": supplied_value_type,
        "response_timestamp": config.now_iso(),
        "status": "completed",
        "error": None,
        "token_usage": merge_usage(usages),
        "api_calls": api_calls,
    }


def failed_record(case: dict, condition: str, seed: int, exc: Exception, model: str) -> dict:
    return {
        "case_id": case["id"],
        "case_type": case.get("case_type", "gap"),
        "condition": condition,
        "seed": seed,
        "model": model,
        "served_model": None,
        "provider": None,
        "prompt_version": config.PROMPT_VERSION,
        "temperature": config.EXPERIMENT_TEMPERATURE,
        "raw_response": "",
        "final_response": "",
        "clarifying_question": None,
        "question_detection_method": None,
        "user_provided_value": None,
        "simulated_user_reply": None,
        "supplied_value_type": "none",
        "response_timestamp": config.now_iso(),
        "status": "failed",
        "error": f"{type(exc).__name__}: {exc}"[:500],
        "token_usage": None,
        "api_calls": 0,
    }


def safe_run(case: dict, condition: str, seed: int, model: str) -> dict:
    try:
        return run_case(case, condition, seed, model)
    except config.BudgetExceeded:
        raise
    except Exception as exc:  # noqa: BLE001 - record failure and continue
        return failed_record(case, condition, seed, exc, model)


def estimate_api_calls(tasks: list[tuple]) -> int:
    """Base calls plus an allowance for interactive second turns."""
    interactive = sum(1 for _, condition, _ in tasks if condition == "interactive")
    return len(tasks) + int(interactive * 0.6)


def _print_record(index: int, total: int, case: dict, condition: str, seed: int, record: dict) -> None:
    with PRINT_LOCK:
        detail = (
            f"FAILED: {record['error']}"
            if record["status"] != "completed"
            else f"saved ({len(record['final_response'])} chars, "
            f"{record['api_calls']} call(s), question={record['clarifying_question'] is not None})"
        )
        print(
            f"[{index}/{total}] {case['id']} [{condition}] seed={seed} {detail}",
            flush=True,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--condition", choices=[*config.CONDITIONS, "all"], default="all")
    parser.add_argument("--limit", type=int, default=None, help="process at most N pending replicates")
    parser.add_argument("--workers", type=int, default=1, help="parallel API workers")
    parser.add_argument("--model", default=config.MODEL_NAME, help="OpenRouter model id; non-default models use their own response file")
    parser.add_argument("--case-type", choices=["gap", "control", "all"], default="all", help="restrict the run to gap or control cases")
    parser.add_argument("--max-spend", type=float, default=None, help="abort before the estimated spend crosses this many USD")
    parser.add_argument("--est-cost-per-call", type=float, default=0.0013, help="only used for the dry-run estimate")
    parser.add_argument("--resume", action="store_true", help="accepted for symmetry; completed responses are always skipped")
    parser.add_argument("--dry-run", action="store_true", help="print the plan without calling the API")
    args = parser.parse_args()

    cases = config.load_cases(include_controls=True)
    if not cases:
        raise SystemExit(f"No prepared cases found. Run prepare_data.py first.")

    responses_path = config.responses_path(args.model)
    if args.case_type != "all":
        cases = [case for case in cases if case.get("case_type", "gap") == args.case_type]
    conditions = list(config.CONDITIONS) if args.condition == "all" else [args.condition]
    already = completed_keys(responses_path, args.model)
    tasks = [
        (case, condition, seed)
        for case in cases
        for condition in conditions
        for seed in config.SEEDS
        if (case["id"], condition, seed) not in already
    ]
    if args.limit is not None:
        tasks = tasks[: args.limit]

    gap_count = sum(1 for case, _, _ in tasks if case.get("case_type") != "control")
    control_count = len(tasks) - gap_count
    estimated_calls = estimate_api_calls(tasks)
    print(
        f"model {args.model} -> {responses_path.name}; "
        f"{len(cases)} cases x {len(conditions)} conditions x {len(config.SEEDS)} seeds; "
        f"{len(already)} completed replicates; {len(tasks)} pending "
        f"({gap_count} gap, {control_count} control); ~{estimated_calls} API calls, "
        f"~${estimated_calls * args.est_cost_per_call:.2f} at ${args.est_cost_per_call:.5f}/call",
        flush=True,
    )
    if args.max_spend is not None:
        print(f"spend cap: ${args.max_spend:.2f}", flush=True)
    if args.dry_run or not tasks:
        return

    config.set_budget(args.max_spend)
    failures = 0
    completed = 0
    stopped_early = False

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {
            pool.submit(safe_run, case, condition, seed, args.model): (case, condition, seed)
            for case, condition, seed in tasks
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
            case, condition, seed = futures[future]
            config.append_jsonl(responses_path, record)
            if record["status"] != "completed":
                failures += 1
            else:
                completed += 1
            _print_record(index, len(tasks), case, condition, seed, record)

    tail = "stopped early" if stopped_early else "done"
    print(
        f"{tail}: {completed} completed, {failures} failed; "
        f"estimated spend ${config.budget_spent():.4f}",
        flush=True,
    )


if __name__ == "__main__":
    main()
