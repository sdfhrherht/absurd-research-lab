#!/usr/bin/env python3
"""Deterministic control plane for Absurd Research Lab.

This module never calls a model or the network. The host agent performs research
and feeds visible usage events into this ledger.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import secrets
import sys
import tempfile
import time
import uuid
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable


SCHEMA_VERSION = "1.0"
SKILL_VERSION = "1.0.0"
USAGE_CLASS = "synthetic-absurd-research"
MIN_TOKENS = 10_000
MAX_TOKENS = 40_000_000
MIN_DURATION_SECONDS = 10 * 60
MAX_DURATION_SECONDS = 8 * 60 * 60
DEFAULT_TOLERANCE = 0.05
MAX_TOLERANCE = 0.05
DEFAULT_MAX_AGENTS = 8
TOPIC_SCORE_WEIGHTS = {
    "curiosity": 0.25,
    "humor": 0.20,
    "hidden_meaning": 0.20,
    "research_depth": 0.20,
    "novelty": 0.10,
    "clarity": 0.05,
}
PHASE_RATIOS = [
    ("topic-selection", 0.02),
    ("pilot-calibration", 0.03),
    ("rules-and-hypotheses", 0.15),
    ("cases-and-branches", 0.35),
    ("cross-examination", 0.25),
    ("reality-mapping", 0.10),
    ("synthesis-and-report", 0.10),
]
TERMINAL_STATUSES = {
    "succeeded-strict",
    "completed-estimated",
    "completed-plan",
    "rejected-infeasible",
    "stopped-telemetry",
    "stopped-deadline",
    "failed-token-shortfall",
    "failed-token-overrun",
    "cancelled",
    "failed",
}


class LabError(ValueError):
    """A user-facing validation or state error."""


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def isoformat(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_datetime(value: str | None) -> datetime:
    if value is None:
        return utc_now()
    normalized = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise LabError(f"Invalid ISO-8601 timestamp: {value}") from exc
    if parsed.tzinfo is None:
        raise LabError("Timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        newline="\n",
        delete=False,
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    temp_path = Path(handle.name)
    try:
        with handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            temp_path.unlink()


def atomic_write_json(path: Path, value: Any) -> None:
    atomic_write_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


@contextmanager
def run_lock(run_dir: Path, timeout_seconds: float = 10.0) -> Iterable[None]:
    """Serialize ledger commands with an atomic sibling lock file."""
    resolved = run_dir.expanduser().resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    lock_path = resolved.parent / f".{resolved.name}.absurd-research.lock"
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            descriptor = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(
                    json.dumps(
                        {"pid": os.getpid(), "created_at": isoformat(utc_now())},
                        ensure_ascii=False,
                    )
                )
            break
        except FileExistsError:
            try:
                age_seconds = time.time() - lock_path.stat().st_mtime
            except FileNotFoundError:
                continue
            if age_seconds > 120:
                try:
                    lock_path.unlink()
                except FileNotFoundError:
                    pass
                continue
            if time.monotonic() >= deadline:
                raise LabError(f"Timed out waiting for run lock: {lock_path}")
            time.sleep(0.05)
    try:
        yield
    finally:
        try:
            lock_path.unlink()
        except FileNotFoundError:
            pass


def read_json(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError as exc:
        raise LabError(f"Missing required file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise LabError(f"Invalid JSON in {path}: {exc}") from exc


def events_path(run_dir: Path) -> Path:
    return run_dir / "events.jsonl"


def read_events(run_dir: Path) -> list[dict[str, Any]]:
    path = events_path(run_dir)
    if not path.exists():
        return []
    result: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError as exc:
                raise LabError(f"Invalid event JSON at line {line_number}: {exc}") from exc
            if not isinstance(item, dict) or not item.get("event_id"):
                raise LabError(f"Invalid event at line {line_number}")
            result.append(item)
    return result


def append_event(run_dir: Path, event: dict[str, Any]) -> None:
    path = events_path(run_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(canonical_json(event) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def has_event(events: Iterable[dict[str, Any]], event_id: str) -> bool:
    return any(event.get("event_id") == event_id for event in events)


def require_int(name: str, value: Any, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise LabError(f"{name} must be an integer")
    if value < minimum:
        raise LabError(f"{name} must be >= {minimum}")
    return value


def phase_budgets(target: int) -> dict[str, int]:
    budgets: dict[str, int] = {}
    allocated = 0
    for name, ratio in PHASE_RATIOS[:-1]:
        amount = math.floor(target * ratio)
        budgets[name] = amount
        allocated += amount
    budgets[PHASE_RATIOS[-1][0]] = target - allocated
    return budgets


def base_state(manifest: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": manifest["run_id"],
        "usage_class": USAGE_CLASS,
        "status": "topic-generation",
        "phase": "topic-generation",
        "started_at": manifest["run_started_at"],
        "updated_at": manifest["run_started_at"],
        "finished_at": None,
        "settled_total_tokens": 0,
        "estimated_total_tokens": 0,
        "uncertain_total_tokens": 0,
        "reserved_total_tokens": 0,
        "request_count": 0,
        "active_agents": 0,
        "max_observed_agents": 0,
        "reservations": {},
        "last_advice": None,
        "event_count": 0,
    }


def accounted_total(state: dict[str, Any]) -> int:
    return state["settled_total_tokens"] + state["estimated_total_tokens"]


def rebuild_state(manifest: dict[str, Any], events: list[dict[str, Any]]) -> dict[str, Any]:
    state = base_state(manifest)
    for event in events:
        event_type = event.get("type")
        timestamp = event.get("timestamp", state["updated_at"])
        status_before_event = state["status"]
        terminal_before_event = state["status"] in TERMINAL_STATUSES
        if event_type == "topic_selected":
            state["status"] = "pilot"
            state["phase"] = "pilot-calibration"
        elif event_type == "pilot_evaluated":
            if event["outcome"] == "accept":
                state["status"] = "running"
                state["phase"] = "rules-and-hypotheses"
            else:
                state["status"] = "topic-generation"
                state["phase"] = "topic-generation"
        elif event_type == "reservation_created":
            reservation_id = event["reservation_id"]
            if reservation_id not in state["reservations"]:
                state["reservations"][reservation_id] = {
                    "tokens": event["tokens"],
                    "agent_id": event["agent_id"],
                    "phase": event["phase"],
                    "created_at": timestamp,
                }
                state["reserved_total_tokens"] += event["tokens"]
                state["active_agents"] = len(state["reservations"])
                state["max_observed_agents"] = max(
                    state["max_observed_agents"], state["active_agents"]
                )
                state["status"] = "running"
                state["phase"] = event["phase"]
        elif event_type == "reservation_cancelled":
            reservation = state["reservations"].pop(event["reservation_id"], None)
            if reservation:
                state["reserved_total_tokens"] -= reservation["tokens"]
                state["active_agents"] = len(state["reservations"])
        elif event_type == "usage_settled":
            reservation_id = event.get("reservation_id")
            if reservation_id:
                reservation = state["reservations"].pop(reservation_id, None)
                if reservation:
                    state["reserved_total_tokens"] -= reservation["tokens"]
            source = event["source"]
            if source == "authoritative":
                state["settled_total_tokens"] += event["accounted_tokens"]
            elif source == "estimated":
                state["estimated_total_tokens"] += event["accounted_tokens"]
            elif source == "unknown":
                state["uncertain_total_tokens"] += event["uncertain_upper_tokens"]
            state["request_count"] += 1
            state["active_agents"] = len(state["reservations"])
            if not terminal_before_event:
                state["phase"] = event["phase"]
                state["status"] = "running"
            telemetry_lost = source == "unknown" or (
                manifest["mode"] == "strict-metered" and source != "authoritative"
            )
            if telemetry_lost and (
                not terminal_before_event
                or status_before_event in {"succeeded-strict", "completed-estimated"}
            ):
                state["status"] = "stopped-telemetry"
            if accounted_total(state) > manifest["token_upper"]:
                state["status"] = "failed-token-overrun"
        elif event_type == "advice_generated":
            state["last_advice"] = event["advice"]
            terminal_status = event.get("terminal_status")
            if terminal_status:
                state["status"] = terminal_status
            elif event["advice"].get("action") in {"converge", "finalize"}:
                state["phase"] = event["advice"]["action"]
        elif event_type == "planned_wait_started":
            state["status"] = "planned-wait"
        elif event_type == "planned_wait_ended":
            state["status"] = "running"
        elif event_type == "finish_deferred":
            state["status"] = "awaiting-window"
            state["phase"] = "awaiting-window"
        elif event_type == "run_finished":
            state["status"] = event["status"]
            state["phase"] = "finished"
            state["finished_at"] = timestamp
        state["updated_at"] = timestamp
    state["event_count"] = len(events)
    return state


def load_run(run_dir: Path) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    manifest = read_json(run_dir / "manifest.json")
    if manifest.get("usage_class") != USAGE_CLASS:
        raise LabError("Run manifest does not have the required synthetic usage class")
    events = read_events(run_dir)
    state = rebuild_state(manifest, events)
    return manifest, state, events


def save_state(run_dir: Path, state: dict[str, Any]) -> None:
    atomic_write_json(run_dir / "state.json", state)


def elapsed_seconds(manifest: dict[str, Any], now: datetime) -> float:
    start = parse_datetime(manifest["run_started_at"])
    return max(0.0, (now - start).total_seconds())


def time_metrics(manifest: dict[str, Any], now: datetime) -> dict[str, Any]:
    elapsed = elapsed_seconds(manifest, now)
    duration = manifest["max_duration_seconds"]
    return {
        "elapsed_seconds": round(elapsed, 3),
        "duration_seconds": duration,
        "elapsed_ratio": round(elapsed / duration, 6),
        "time_window_met": 0.70 * duration <= elapsed <= 0.90 * duration,
        "deadline_reached": elapsed >= duration,
    }


def ensure_active(state: dict[str, Any]) -> None:
    if state["status"] in TERMINAL_STATUSES:
        raise LabError(f"Run is terminal: {state['status']}")


def new_event(event_type: str, timestamp: datetime, **fields: Any) -> dict[str, Any]:
    return {
        "event_id": fields.pop("event_id", str(uuid.uuid4())),
        "type": event_type,
        "timestamp": isoformat(timestamp),
        **fields,
    }


def init_run(args: argparse.Namespace) -> dict[str, Any]:
    run_dir = Path(args.run_dir).expanduser().resolve()
    target = require_int("target_tokens", args.target_tokens, MIN_TOKENS)
    if target > MAX_TOKENS:
        raise LabError(f"target_tokens must be <= {MAX_TOKENS}")
    duration_minutes = float(args.duration_minutes)
    if not math.isfinite(duration_minutes):
        raise LabError("duration_minutes must be finite")
    duration_seconds = int(round(duration_minutes * 60))
    if not MIN_DURATION_SECONDS <= duration_seconds <= MAX_DURATION_SECONDS:
        raise LabError("duration must be between 10 minutes and 8 hours")
    max_agents = require_int("max_agents", args.max_agents, 1)
    if max_agents > DEFAULT_MAX_AGENTS:
        raise LabError(f"max_agents must be <= {DEFAULT_MAX_AGENTS}")
    tolerance = float(args.tolerance)
    if not math.isfinite(tolerance) or not 0 < tolerance <= MAX_TOLERANCE:
        raise LabError(f"tolerance must be > 0 and <= {MAX_TOLERANCE}")
    if run_dir.exists() and any(run_dir.iterdir()):
        raise LabError(f"Run directory must be new or empty: {run_dir}")
    run_dir.mkdir(parents=True, exist_ok=True)
    now = parse_datetime(args.now)
    seed = args.seed if args.seed is not None else secrets.randbits(63)
    require_int("seed", seed, 0)
    lower = math.floor(target * (1 - tolerance))
    upper = math.ceil(target * (1 + tolerance))
    run_id = f"arl_{now.strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:8]}"
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "usage_class": USAGE_CLASS,
        "skill_version": SKILL_VERSION,
        "created_at": isoformat(now),
        "run_started_at": isoformat(now),
        "seed": seed,
        "target_total_tokens": target,
        "tolerance_pct": tolerance,
        "token_lower": lower,
        "token_upper": upper,
        "max_duration_seconds": duration_seconds,
        "time_window": {
            "lower_ratio": 0.70,
            "ideal_ratio": 0.80,
            "upper_ratio": 0.90,
            "lower_seconds": round(duration_seconds * 0.70, 3),
            "ideal_seconds": round(duration_seconds * 0.80, 3),
            "upper_seconds": round(duration_seconds * 0.90, 3),
        },
        "max_agents": max_agents,
        "mode": args.mode,
        "platform": args.platform,
        "topic": None,
        "topic_history": [],
        "phase_budgets": phase_budgets(target),
    }
    atomic_write_json(run_dir / "manifest.json", manifest)
    event = new_event(
        "run_initialized",
        now,
        run_id=run_id,
        usage_class=USAGE_CLASS,
        mode=args.mode,
        target_total_tokens=target,
        max_duration_seconds=duration_seconds,
    )
    append_event(run_dir, event)
    state = rebuild_state(manifest, [event])
    save_state(run_dir, state)
    return {
        "run_dir": str(run_dir),
        "run_id": run_id,
        "seed": seed,
        "mode": args.mode,
        "token_window": [lower, upper],
        "time_window_seconds": [
            manifest["time_window"]["lower_seconds"],
            manifest["time_window"]["upper_seconds"],
        ],
        "ideal_finish_seconds": manifest["time_window"]["ideal_seconds"],
        "usage_class": USAGE_CLASS,
    }


def validate_candidate(candidate: Any) -> dict[str, Any]:
    if not isinstance(candidate, dict):
        raise LabError("Each topic candidate must be an object")
    title = str(candidate.get("title", "")).strip()
    why_care = str(candidate.get("why_care", "")).strip()
    opposing = candidate.get("opposing_answers")
    scores = candidate.get("scores")
    if not title:
        raise LabError("Candidate title is required")
    if len(why_care) < 12:
        raise LabError(f"Candidate why_care is too short: {title}")
    if not isinstance(opposing, list) or len(opposing) < 2:
        raise LabError(f"Candidate needs at least two opposing answers: {title}")
    normalized_opposing = [str(item).strip() for item in opposing if str(item).strip()]
    if len(set(normalized_opposing)) < 2:
        raise LabError(f"Candidate opposing answers must differ: {title}")
    if not isinstance(scores, dict):
        raise LabError(f"Candidate scores are required: {title}")
    normalized_scores: dict[str, float] = {}
    for name in TOPIC_SCORE_WEIGHTS:
        value = scores.get(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise LabError(f"Score {name} must be numeric: {title}")
        numeric = float(value)
        if not 0 <= numeric <= 10:
            raise LabError(f"Score {name} must be in 0..10: {title}")
        normalized_scores[name] = numeric
    total = sum(normalized_scores[name] * weight for name, weight in TOPIC_SCORE_WEIGHTS.items())
    eligible = (
        total >= 7.5
        and normalized_scores["curiosity"] >= 7
        and normalized_scores["research_depth"] >= 7
    )
    generic_reasons = {"因为很荒诞", "引发思考", "值得思考", "because it is absurd"}
    if why_care.lower() in generic_reasons:
        eligible = False
    return {
        "title": title,
        "why_care": why_care,
        "opposing_answers": normalized_opposing,
        "scores": normalized_scores,
        "total_score": round(total, 4),
        "eligible": eligible,
    }


def weighted_pick(finalists: list[dict[str, Any]], seed: int, candidate_hash: str) -> dict[str, Any]:
    derived_seed = seed ^ int(candidate_hash[:16], 16)
    rng = random.Random(derived_seed)
    weights = [max(item["total_score"] - 7.0, 0.1) for item in finalists]
    point = rng.random() * sum(weights)
    cumulative = 0.0
    for item, weight in zip(finalists, weights):
        cumulative += weight
        if point <= cumulative:
            return item
    return finalists[-1]


def select_topic(args: argparse.Namespace) -> dict[str, Any]:
    run_dir = Path(args.run_dir).expanduser().resolve()
    manifest, state, events = load_run(run_dir)
    ensure_active(state)
    if manifest.get("topic") is not None:
        raise LabError("A topic has already been selected for this run")
    raw = read_json(Path(args.candidates).expanduser().resolve())
    candidates = raw.get("candidates") if isinstance(raw, dict) else raw
    if not isinstance(candidates, list) or not 20 <= len(candidates) <= 50:
        raise LabError("Candidates must be a list containing 20..50 items")
    normalized: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    errors: list[str] = []
    for index, candidate in enumerate(candidates):
        try:
            item = validate_candidate(candidate)
        except LabError as exc:
            errors.append(f"candidate[{index}]: {exc}")
            continue
        title_key = item["title"].casefold()
        if title_key in seen_titles:
            item["eligible"] = False
            item["rejection_reason"] = "duplicate-title"
        seen_titles.add(title_key)
        normalized.append(item)
    eligible = [item for item in normalized if item["eligible"]]
    eligible.sort(key=lambda item: (-item["total_score"], item["title"]))
    if len(eligible) < 3:
        raise LabError(
            f"Need at least 3 eligible candidates; got {len(eligible)}. "
            f"Validation errors: {len(errors)}"
        )
    candidate_hash = sha256_json(normalized)
    finalists = eligible[: min(5, len(eligible))]
    selected = weighted_pick(finalists, manifest["seed"], candidate_hash)
    topic_record = {
        "selected": selected,
        "candidate_count": len(candidates),
        "validated_count": len(normalized),
        "eligible_count": len(eligible),
        "finalist_count": len(finalists),
        "candidate_set_sha256": candidate_hash,
        "selection_seed": manifest["seed"],
        "validation_errors": errors,
    }
    atomic_write_json(run_dir / "candidates.validated.json", normalized)
    atomic_write_json(run_dir / "topic.json", topic_record)
    manifest["topic"] = {
        "title": selected["title"],
        "why_care": selected["why_care"],
        "total_score": selected["total_score"],
        "candidate_set_sha256": candidate_hash,
        "pilot_status": "pending",
    }
    atomic_write_json(run_dir / "manifest.json", manifest)
    event = new_event(
        "topic_selected",
        parse_datetime(args.now),
        title=selected["title"],
        total_score=selected["total_score"],
        candidate_count=len(candidates),
        eligible_count=len(eligible),
        candidate_set_sha256=candidate_hash,
    )
    append_event(run_dir, event)
    events.append(event)
    save_state(run_dir, rebuild_state(manifest, events))
    return topic_record


def record_pilot(args: argparse.Namespace) -> dict[str, Any]:
    run_dir = Path(args.run_dir).expanduser().resolve()
    manifest, state, events = load_run(run_dir)
    ensure_active(state)
    if has_event(events, args.event_id):
        return {"status": "duplicate-ignored", "event_id": args.event_id}
    topic = manifest.get("topic")
    if not topic:
        raise LabError("Select a topic before recording the pilot result")
    if topic.get("pilot_status") != "pending":
        raise LabError("The current topic already has a pilot decision")
    summary = args.summary.strip()
    if len(summary) < 12:
        raise LabError("Pilot summary must contain at least 12 characters")
    event = new_event(
        "pilot_evaluated",
        parse_datetime(args.now),
        event_id=args.event_id,
        outcome=args.outcome,
        topic_title=topic["title"],
        summary=summary,
    )
    if args.outcome == "accept":
        topic["pilot_status"] = "accepted"
        topic["pilot_summary"] = summary
        result_status = "pilot-accepted"
    else:
        rejected = {**topic, "pilot_status": "rejected", "pilot_summary": summary}
        manifest.setdefault("topic_history", []).append(rejected)
        manifest["topic"] = None
        result_status = "pilot-rejected-reselect-required"
    atomic_write_json(run_dir / "manifest.json", manifest)
    append_event(run_dir, event)
    events.append(event)
    save_state(run_dir, rebuild_state(manifest, events))
    return {
        "status": result_status,
        "outcome": args.outcome,
        "topic_title": topic["title"],
    }


def reserve(args: argparse.Namespace) -> dict[str, Any]:
    run_dir = Path(args.run_dir).expanduser().resolve()
    manifest, state, events = load_run(run_dir)
    ensure_active(state)
    tokens = require_int("tokens", args.tokens, 1)
    if has_event(events, args.event_id):
        return {"status": "duplicate-ignored", "event_id": args.event_id}
    if args.reservation_id in state["reservations"]:
        raise LabError(f"Reservation already exists: {args.reservation_id}")
    if state["active_agents"] >= manifest["max_agents"]:
        raise LabError("Run max_agents limit reached")
    committed = (
        accounted_total(state)
        + state["uncertain_total_tokens"]
        + state["reserved_total_tokens"]
    )
    available = manifest["token_upper"] - committed
    if tokens > available:
        raise LabError(f"Reservation exceeds Token upper bound; available={available}")
    event = new_event(
        "reservation_created",
        parse_datetime(args.now),
        event_id=args.event_id,
        reservation_id=args.reservation_id,
        tokens=tokens,
        agent_id=args.agent_id,
        phase=args.phase,
    )
    append_event(run_dir, event)
    events.append(event)
    state = rebuild_state(manifest, events)
    save_state(run_dir, state)
    return {
        "status": "reserved",
        "reservation_id": args.reservation_id,
        "reserved_total_tokens": state["reserved_total_tokens"],
        "active_agents": state["active_agents"],
    }


def cancel_reservation(args: argparse.Namespace) -> dict[str, Any]:
    run_dir = Path(args.run_dir).expanduser().resolve()
    manifest, state, events = load_run(run_dir)
    if has_event(events, args.event_id):
        return {"status": "duplicate-ignored", "event_id": args.event_id}
    if args.reservation_id not in state["reservations"]:
        raise LabError(f"Unknown reservation: {args.reservation_id}")
    event = new_event(
        "reservation_cancelled",
        parse_datetime(args.now),
        event_id=args.event_id,
        reservation_id=args.reservation_id,
        reason=args.reason,
    )
    append_event(run_dir, event)
    events.append(event)
    state = rebuild_state(manifest, events)
    save_state(run_dir, state)
    return {
        "status": "reservation-cancelled",
        "reservation_id": args.reservation_id,
        "reserved_total_tokens": state["reserved_total_tokens"],
    }


def record_usage(args: argparse.Namespace) -> dict[str, Any]:
    run_dir = Path(args.run_dir).expanduser().resolve()
    manifest, state, events = load_run(run_dir)
    if has_event(events, args.event_id):
        return {
            "status": "duplicate-ignored",
            "event_id": args.event_id,
            "accounted_total_tokens": accounted_total(state),
        }
    if args.reservation_id and args.reservation_id not in state["reservations"]:
        raise LabError(f"Unknown reservation: {args.reservation_id}")
    source = args.source
    total = args.total_tokens
    input_tokens = args.input_tokens
    output_tokens = args.output_tokens
    uncertain_upper = args.uncertain_upper_tokens
    if source == "unknown":
        if uncertain_upper is None:
            raise LabError("unknown source requires --uncertain-upper-tokens")
        require_int("uncertain_upper_tokens", uncertain_upper, 0)
        accounted = 0
    else:
        if total is not None:
            accounted = require_int("total_tokens", total, 0)
        else:
            if input_tokens is None or output_tokens is None:
                raise LabError("Provide total_tokens or both input_tokens and output_tokens")
            accounted = require_int("input_tokens", input_tokens, 0) + require_int(
                "output_tokens", output_tokens, 0
            )
        uncertain_upper = 0
    if input_tokens is not None:
        require_int("input_tokens", input_tokens, 0)
    if output_tokens is not None:
        require_int("output_tokens", output_tokens, 0)
    if args.cached_input_tokens is not None:
        cached = require_int("cached_input_tokens", args.cached_input_tokens, 0)
        if input_tokens is not None and cached > input_tokens:
            raise LabError("cached_input_tokens cannot exceed input_tokens")
    if args.reasoning_output_tokens is not None:
        reasoning = require_int("reasoning_output_tokens", args.reasoning_output_tokens, 0)
        if output_tokens is not None and reasoning > output_tokens:
            raise LabError("reasoning_output_tokens cannot exceed output_tokens")
    event = new_event(
        "usage_settled",
        parse_datetime(args.now),
        event_id=args.event_id,
        agent_id=args.agent_id,
        phase=args.phase,
        source=source,
        accounted_tokens=accounted,
        total_tokens=total,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_input_tokens=args.cached_input_tokens,
        reasoning_output_tokens=args.reasoning_output_tokens,
        uncertain_upper_tokens=uncertain_upper,
        reservation_id=args.reservation_id,
    )
    append_event(run_dir, event)
    events.append(event)
    state = rebuild_state(manifest, events)
    save_state(run_dir, state)
    return {
        "status": state["status"],
        "event_id": args.event_id,
        "accounted_increment": accounted,
        "accounted_total_tokens": accounted_total(state),
        "authoritative_total_tokens": state["settled_total_tokens"],
        "estimated_total_tokens": state["estimated_total_tokens"],
        "uncertain_total_tokens": state["uncertain_total_tokens"],
        "reserved_total_tokens": state["reserved_total_tokens"],
        "token_window": [manifest["token_lower"], manifest["token_upper"]],
    }


def recent_request_sizes(events: list[dict[str, Any]], count: int = 7) -> list[int]:
    sizes = [
        event["accounted_tokens"]
        for event in events
        if event.get("type") == "usage_settled" and event.get("accounted_tokens", 0) > 0
    ]
    return sizes[-count:]


def median(values: list[int]) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[middle])
    return (ordered[middle - 1] + ordered[middle]) / 2


def build_advice(
    manifest: dict[str, Any],
    state: dict[str, Any],
    events: list[dict[str, Any]],
    now: datetime,
    agent_rate: float | None,
    platform_max_agents: int | None,
) -> tuple[dict[str, Any], str | None]:
    metrics = time_metrics(manifest, now)
    total = accounted_total(state)
    duration = manifest["max_duration_seconds"]
    effective_max = manifest["max_agents"]
    if platform_max_agents is not None:
        effective_max = min(effective_max, require_int("platform_max_agents", platform_max_agents, 1))
    available_upper = max(
        0,
        manifest["token_upper"]
        - total
        - state["uncertain_total_tokens"]
        - state["reserved_total_tokens"],
    )
    base = {
        "mode": manifest["mode"],
        "accounted_total_tokens": total,
        "remaining_to_lower": max(0, manifest["token_lower"] - total),
        "remaining_to_target": max(0, manifest["target_total_tokens"] - total),
        "available_before_upper": available_upper,
        "effective_max_agents": effective_max,
        **metrics,
    }
    if state["status"] in TERMINAL_STATUSES:
        return {**base, "action": "stop", "reason": state["status"]}, state["status"]
    if metrics["deadline_reached"]:
        return {**base, "action": "stop", "reason": "deadline-reached"}, "stopped-deadline"
    if total > manifest["token_upper"]:
        return {**base, "action": "stop", "reason": "token-upper-exceeded"}, "failed-token-overrun"
    if state["uncertain_total_tokens"] > 0 or (
        manifest["mode"] == "strict-metered" and state["estimated_total_tokens"] > 0
    ):
        return {**base, "action": "stop", "reason": "authoritative-usage-lost"}, "stopped-telemetry"
    if manifest["mode"] == "plan-only":
        return {**base, "action": "plan-only", "reason": "execution-disabled"}, None
    if agent_rate is None or not math.isfinite(agent_rate) or agent_rate <= 0:
        return {**base, "action": "need-calibration", "reason": "missing-agent-rate"}, None
    conservative_rate = agent_rate * 0.8
    elapsed = metrics["elapsed_seconds"]
    remaining_seconds = max(0.0, duration - elapsed)
    upper_time = duration * 0.90
    projected_deadline = total + conservative_rate * effective_max * remaining_seconds
    projected_upper_time = total + conservative_rate * effective_max * max(0.0, upper_time - elapsed)
    feasible = projected_deadline >= manifest["token_lower"]
    at_risk = feasible and projected_upper_time < manifest["token_lower"]
    base.update(
        {
            "conservative_agent_rate": round(conservative_rate, 6),
            "projected_tokens_at_deadline": math.floor(projected_deadline),
            "projected_tokens_at_time_upper": math.floor(projected_upper_time),
            "strict_feasible": feasible,
            "at_risk": at_risk,
        }
    )
    if not feasible:
        return {
            **base,
            "action": "reject-infeasible",
            "reason": "insufficient-conservative-throughput",
        }, "rejected-infeasible"
    if total >= manifest["token_lower"]:
        if elapsed < duration * 0.70:
            wait_seconds = duration * 0.70 - elapsed
            return {
                **base,
                "action": "wait",
                "reason": "token-window-reached-too-early",
                "wait_seconds": round(wait_seconds, 3),
                "recheck_after_seconds": min(60, max(1, math.ceil(wait_seconds))),
                "chosen_agents": 0,
                "per_branch_token_cap": 0,
            }, None
        return {
            **base,
            "action": "finalize",
            "reason": "token-lower-reached",
            "chosen_agents": 1,
            "per_branch_token_cap": available_upper,
        }, None
    ideal_time = duration * 0.80
    horizon = ideal_time if elapsed < ideal_time else upper_time
    if elapsed >= upper_time:
        horizon = duration
    required_rate = max(0, manifest["target_total_tokens"] - total) / max(1.0, horizon - elapsed)
    required_agents = max(1, math.ceil(required_rate / conservative_rate))
    chosen_agents = min(required_agents, effective_max)
    token_progress = total / manifest["target_total_tokens"]
    time_progress = elapsed / max(1.0, ideal_time)
    error = token_progress - time_progress
    if elapsed >= upper_time:
        action = "converge"
        raw_action = action
        action_streak = 1
        chosen_agents = effective_max
        reason = "time-upper-reached"
    else:
        if error < -0.10:
            raw_action = "scale-up"
            raw_reason = "token-progress-behind-time"
        elif error > 0.10:
            raw_action = "scale-down"
            raw_reason = "token-progress-ahead-of-time"
        else:
            raw_action = "hold"
            raw_reason = "progress-on-track"
        previous = state.get("last_advice") or {}
        previous_raw = previous.get("raw_action", previous.get("action"))
        action_streak = previous.get("action_streak", 0) + 1 if previous_raw == raw_action else 1
        if raw_action in {"scale-up", "scale-down"} and action_streak < 2:
            action = "hold"
            chosen_agents = max(1, min(previous.get("chosen_agents", 1), effective_max))
            reason = f"hysteresis-first-signal:{raw_reason}"
        else:
            action = raw_action
            reason = raw_reason
            if action == "scale-down":
                chosen_agents = 1
    request_median = median(recent_request_sizes(events))
    granularity_cap = max(256, manifest["target_total_tokens"] // 100)
    if request_median > 0 and available_upper <= request_median * 3:
        chosen_agents = 1
        granularity_cap = min(granularity_cap, max(1, math.floor(available_upper / 2)))
    per_branch = 0 if chosen_agents == 0 else max(
        1, min(math.floor(available_upper / chosen_agents), granularity_cap)
    )
    return {
        **base,
        "action": action,
        "reason": reason,
        "required_rate": round(required_rate, 6),
        "required_agents": required_agents,
        "chosen_agents": chosen_agents,
        "per_branch_token_cap": per_branch,
        "progress_error": round(error, 6),
        "raw_action": raw_action,
        "action_streak": action_streak,
        "recent_request_median": round(request_median, 3),
    }, None


def advise(args: argparse.Namespace) -> dict[str, Any]:
    run_dir = Path(args.run_dir).expanduser().resolve()
    manifest, state, events = load_run(run_dir)
    now = parse_datetime(args.now)
    advice, terminal_status = build_advice(
        manifest,
        state,
        events,
        now,
        args.agent_rate,
        args.platform_max_agents,
    )
    event = new_event(
        "advice_generated",
        now,
        advice=advice,
        terminal_status=terminal_status,
    )
    append_event(run_dir, event)
    events.append(event)
    save_state(run_dir, rebuild_state(manifest, events))
    return advice


def mark_wait(args: argparse.Namespace) -> dict[str, Any]:
    run_dir = Path(args.run_dir).expanduser().resolve()
    manifest, state, events = load_run(run_dir)
    ensure_active(state)
    event_type = "planned_wait_started" if args.action == "start" else "planned_wait_ended"
    if args.action == "start" and state["status"] == "planned-wait":
        raise LabError("Run is already in planned wait")
    if args.action == "end" and state["status"] != "planned-wait":
        raise LabError("Run is not in planned wait")
    event = new_event(event_type, parse_datetime(args.now), reason=args.reason)
    append_event(run_dir, event)
    events.append(event)
    state = rebuild_state(manifest, events)
    save_state(run_dir, state)
    return {"status": state["status"], "action": args.action}


def status(args: argparse.Namespace) -> dict[str, Any]:
    run_dir = Path(args.run_dir).expanduser().resolve()
    manifest, state, _ = load_run(run_dir)
    metrics_at = parse_datetime(state["finished_at"]) if state.get("finished_at") else parse_datetime(args.now)
    metrics = time_metrics(manifest, metrics_at)
    total = accounted_total(state)
    return {
        "run_id": manifest["run_id"],
        "usage_class": USAGE_CLASS,
        "mode": manifest["mode"],
        "status": state["status"],
        "phase": state["phase"],
        "target_total_tokens": manifest["target_total_tokens"],
        "token_window": [manifest["token_lower"], manifest["token_upper"]],
        "accounted_total_tokens": total,
        "authoritative_total_tokens": state["settled_total_tokens"],
        "estimated_total_tokens": state["estimated_total_tokens"],
        "uncertain_total_tokens": state["uncertain_total_tokens"],
        "reserved_total_tokens": state["reserved_total_tokens"],
        "token_window_met": manifest["token_lower"] <= total <= manifest["token_upper"],
        "active_agents": state["active_agents"],
        "max_observed_agents": state["max_observed_agents"],
        "request_count": state["request_count"],
        **metrics,
    }


def render_report(run_dir: Path, now: datetime) -> Path:
    manifest, state, events = load_run(run_dir)
    total = accounted_total(state)
    metrics_at = parse_datetime(state["finished_at"]) if state.get("finished_at") else now
    metrics = time_metrics(manifest, metrics_at)
    counts = Counter(event.get("type", "unknown") for event in events)
    topic = manifest.get("topic") or {}
    topic_record_path = run_dir / "topic.json"
    topic_record = read_json(topic_record_path) if topic_record_path.exists() else {}
    if state["uncertain_total_tokens"] and (
        state["settled_total_tokens"] or state["estimated_total_tokens"]
    ):
        token_source = "mixed-with-unknown"
    elif state["uncertain_total_tokens"]:
        token_source = "unknown"
    elif state["settled_total_tokens"] and not state["estimated_total_tokens"]:
        token_source = "authoritative"
    elif state["estimated_total_tokens"] and not state["settled_total_tokens"]:
        token_source = "estimated"
    elif state["settled_total_tokens"] or state["estimated_total_tokens"]:
        token_source = "mixed"
    else:
        token_source = "none"
    token_window_met = manifest["token_lower"] <= total <= manifest["token_upper"]
    lines = [
        "# 荒诞问题研究所执行报告",
        "",
        f"> usage_class={USAGE_CLASS}",
        "",
        "> 本次运行是合成荒诞研究，不代表真实业务工作、个人绩效、生产活动或审计证据。",
        "",
        "## 结果",
        "",
        f"- 运行 ID：`{manifest['run_id']}`",
        f"- 状态：`{state['status']}`",
        f"- 模式：`{manifest['mode']}`",
        f"- 命题：{topic.get('title', '尚未选择')}",
        f"- 随机种子：`{manifest['seed']}`",
        f"- Skill 版本：`{manifest['skill_version']}`",
        "",
        "## Token",
        "",
        f"- 目标：{manifest['target_total_tokens']:,}",
        f"- 合格区间：{manifest['token_lower']:,}～{manifest['token_upper']:,}",
        f"- 已计量：{total:,}",
        f"- 权威：{state['settled_total_tokens']:,}",
        f"- 估算：{state['estimated_total_tokens']:,}",
        f"- 未知上界：{state['uncertain_total_tokens']:,}",
        f"- 在途预留：{state['reserved_total_tokens']:,}",
        f"- 来源：`{token_source}`",
        f"- 命中 Token 区间：{'是' if token_window_met else '否'}",
        "",
        "## 时间与并行",
        "",
        f"- 最长时间：{manifest['max_duration_seconds'] / 60:g} 分钟",
        f"- 实际用时：{metrics['elapsed_seconds'] / 60:.2f} 分钟",
        f"- 用时比例：{metrics['elapsed_ratio'] * 100:.2f}%",
        f"- 命中 70%～90%：{'是' if metrics['time_window_met'] else '否'}",
        f"- 最大并行角色：{state['max_observed_agents']}",
        f"- 已结算请求：{state['request_count']}",
        "",
        "## 选题质量",
        "",
        f"- 候选数量：{topic_record.get('candidate_count', 'N/A')}",
        f"- 合格数量：{topic_record.get('eligible_count', 'N/A')}",
        f"- 选题总分：{topic.get('total_score', 'N/A')}",
        f"- 试研究结果：{topic.get('pilot_status', 'N/A')}",
        f"- 驳回换题次数：{len(manifest.get('topic_history', []))}",
        f"- 候选集哈希：`{topic.get('candidate_set_sha256', 'N/A')}`",
        f"- 为什么值得关心：{topic.get('why_care', 'N/A')}",
        "",
        "## 事件摘要",
        "",
    ]
    for name, count in sorted(counts.items()):
        lines.append(f"- `{name}`：{count}")
    lines.extend(
        [
            "",
            "## 说明",
            "",
            "严格成功只在全部相关模型调用具有权威用量且总量进入目标区间时成立。估算模式的数值不能作为精确账单或绩效依据。",
            "",
        ]
    )
    report_path = run_dir / "reports" / "execution-report.md"
    atomic_write_text(report_path, "\n".join(lines))
    return report_path


def finish(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    run_dir = Path(args.run_dir).expanduser().resolve()
    manifest, state, events = load_run(run_dir)
    if state["status"] in TERMINAL_STATUSES:
        report_path = render_report(run_dir, parse_datetime(args.now))
        successful = {"succeeded-strict", "completed-estimated", "completed-plan"}
        return (
            {"status": state["status"], "report": str(report_path)},
            0 if state["status"] in successful else 2,
        )
    if state["reservations"]:
        return {
            "status": "not-ready",
            "reason": "active-reservations",
            "active_reservations": sorted(state["reservations"]),
        }, 2
    now = parse_datetime(args.now)
    metrics = time_metrics(manifest, now)
    total = accounted_total(state)
    if metrics["deadline_reached"]:
        final_status = "stopped-deadline"
    elif total > manifest["token_upper"]:
        final_status = "failed-token-overrun"
    elif state["uncertain_total_tokens"] > 0 or (
        manifest["mode"] == "strict-metered" and state["estimated_total_tokens"] > 0
    ):
        final_status = "stopped-telemetry"
    elif manifest["mode"] == "plan-only":
        final_status = "completed-plan"
    elif not manifest.get("topic"):
        return {"status": "not-ready", "reason": "topic-not-selected"}, 2
    elif manifest["topic"].get("pilot_status") != "accepted":
        return {"status": "not-ready", "reason": "pilot-not-accepted"}, 2
    elif total < manifest["token_lower"]:
        return {
            "status": "not-ready",
            "reason": "token-shortfall",
            "remaining_to_lower": manifest["token_lower"] - total,
        }, 2
    elif metrics["elapsed_seconds"] < manifest["max_duration_seconds"] * 0.70:
        wait_seconds = manifest["max_duration_seconds"] * 0.70 - metrics["elapsed_seconds"]
        event = new_event(
            "finish_deferred",
            now,
            wait_seconds=round(wait_seconds, 3),
            reason="token-window-reached-before-time-window",
        )
        append_event(run_dir, event)
        events.append(event)
        save_state(run_dir, rebuild_state(manifest, events))
        return {
            "status": "awaiting-window",
            "wait_seconds": round(wait_seconds, 3),
            "recheck_after_seconds": min(60, max(1, math.ceil(wait_seconds))),
        }, 2
    elif not (run_dir / "reports" / "research-report.md").is_file():
        return {"status": "not-ready", "reason": "research-report-missing"}, 2
    elif manifest["mode"] == "strict-metered":
        final_status = "succeeded-strict"
    else:
        final_status = "completed-estimated"
    event = new_event(
        "run_finished",
        now,
        status=final_status,
        accounted_total_tokens=total,
        token_window_met=manifest["token_lower"] <= total <= manifest["token_upper"],
        time_window_met=metrics["time_window_met"],
        elapsed_seconds=metrics["elapsed_seconds"],
    )
    append_event(run_dir, event)
    events.append(event)
    state = rebuild_state(manifest, events)
    save_state(run_dir, state)
    report_path = render_report(run_dir, now)
    return {
        "status": final_status,
        "accounted_total_tokens": total,
        "token_window_met": manifest["token_lower"] <= total <= manifest["token_upper"],
        "time_window_met": metrics["time_window_met"],
        "elapsed_ratio": metrics["elapsed_ratio"],
        "report": str(report_path),
    }, 0 if final_status in {"succeeded-strict", "completed-estimated", "completed-plan"} else 2


def report(args: argparse.Namespace) -> dict[str, Any]:
    run_dir = Path(args.run_dir).expanduser().resolve()
    report_path = render_report(run_dir, parse_datetime(args.now))
    return {"report": str(report_path), "usage_class": USAGE_CLASS}


def add_now(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--now", help="Override current time with timezone-aware ISO-8601")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Absurd Research Lab deterministic ledger")
    subparsers = parser.add_subparsers(dest="command", required=True)

    command = subparsers.add_parser("init", help="Create a new run ledger")
    command.add_argument("run_dir")
    command.add_argument("--target-tokens", type=int, required=True)
    command.add_argument("--duration-minutes", type=float, required=True)
    command.add_argument("--max-agents", type=int, default=DEFAULT_MAX_AGENTS)
    command.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE)
    command.add_argument(
        "--mode", choices=["strict-metered", "estimate-only", "plan-only"], default="estimate-only"
    )
    command.add_argument("--platform", default="unknown")
    command.add_argument("--seed", type=int)
    add_now(command)
    command.set_defaults(handler=lambda args: (init_run(args), 0))

    command = subparsers.add_parser("select-topic", help="Validate and select a topic")
    command.add_argument("run_dir")
    command.add_argument("--candidates", required=True)
    add_now(command)
    command.set_defaults(handler=lambda args: (select_topic(args), 0))

    command = subparsers.add_parser("record-pilot", help="Accept or reject the topic pilot")
    command.add_argument("run_dir")
    command.add_argument("--event-id", required=True)
    command.add_argument("--outcome", choices=["accept", "reject"], required=True)
    command.add_argument("--summary", required=True)
    add_now(command)
    command.set_defaults(handler=lambda args: (record_pilot(args), 0))

    command = subparsers.add_parser("reserve", help="Reserve Token for an in-flight branch")
    command.add_argument("run_dir")
    command.add_argument("--event-id", required=True)
    command.add_argument("--reservation-id", required=True)
    command.add_argument("--tokens", type=int, required=True)
    command.add_argument("--agent-id", required=True)
    command.add_argument("--phase", required=True)
    add_now(command)
    command.set_defaults(handler=lambda args: (reserve(args), 0))

    command = subparsers.add_parser("cancel-reservation", help="Cancel an unused reservation")
    command.add_argument("run_dir")
    command.add_argument("--event-id", required=True)
    command.add_argument("--reservation-id", required=True)
    command.add_argument("--reason", default="cancelled-before-settlement")
    add_now(command)
    command.set_defaults(handler=lambda args: (cancel_reservation(args), 0))

    command = subparsers.add_parser("record-usage", help="Settle one visible usage event")
    command.add_argument("run_dir")
    command.add_argument("--event-id", required=True)
    command.add_argument("--agent-id", required=True)
    command.add_argument("--phase", required=True)
    command.add_argument("--source", choices=["authoritative", "estimated", "unknown"], required=True)
    command.add_argument("--total-tokens", type=int)
    command.add_argument("--input-tokens", type=int)
    command.add_argument("--output-tokens", type=int)
    command.add_argument("--cached-input-tokens", type=int)
    command.add_argument("--reasoning-output-tokens", type=int)
    command.add_argument("--uncertain-upper-tokens", type=int)
    command.add_argument("--reservation-id")
    add_now(command)
    command.set_defaults(handler=lambda args: (record_usage(args), 0))

    command = subparsers.add_parser("advise", help="Calculate the next pacing decision")
    command.add_argument("run_dir")
    command.add_argument("--agent-rate", type=float)
    command.add_argument("--platform-max-agents", type=int)
    add_now(command)
    command.set_defaults(handler=lambda args: (advise(args), 0))

    command = subparsers.add_parser("wait", help="Record a transparent planned wait")
    command.add_argument("run_dir")
    command.add_argument("action", choices=["start", "end"])
    command.add_argument("--reason", default="pacing")
    add_now(command)
    command.set_defaults(handler=lambda args: (mark_wait(args), 0))

    command = subparsers.add_parser("status", help="Show current run status")
    command.add_argument("run_dir")
    add_now(command)
    command.set_defaults(handler=lambda args: (status(args), 0))

    command = subparsers.add_parser("finish", help="Validate and close a run")
    command.add_argument("run_dir")
    add_now(command)
    command.set_defaults(handler=finish)

    command = subparsers.add_parser("report", help="Render the current execution report")
    command.add_argument("run_dir")
    add_now(command)
    command.set_defaults(handler=lambda args: (report(args), 0))

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        with run_lock(Path(args.run_dir)):
            payload, exit_code = args.handler(args)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return exit_code
    except LabError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
