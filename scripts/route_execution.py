from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from common import REPO_ROOT

POLICY_PATH = REPO_ROOT / "policies" / "model-routing.json"
HASH = re.compile(r"^[a-f0-9]{64}$")
ATTESTATION_FIELDS = {
    "host_id",
    "issued_at",
    "routing_policy_sha256",
    "suite_sha256",
    "runtime_sha256",
    "selection",
    "paired_runs",
    "quality_checks",
    "cost_improvement_percent",
    "comparable_token_improvement_percent",
    "wall_time_regression_percent",
}


def canonical_policy_sha256(policy: dict[str, Any]) -> str:
    payload = json.dumps(
        policy,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _issued_at(value: Any, now: datetime, lifetime_days: int) -> bool:
    if not isinstance(value, str) or not value.endswith("Z"):
        return False
    try:
        issued = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        return False
    age = now - issued
    return (
        issued.tzinfo is not None
        and age.total_seconds() >= 0
        and age.total_seconds() <= lifetime_days * 86400
    )


def valid_attestation(
    value: dict[str, Any] | None,
    policy: dict[str, Any],
    *,
    host_id: str | None,
    current_policy_sha256: str | None,
    current_suite_sha256: str | None,
    current_runtime_sha256: str | None,
    selection: dict[str, str] | None = None,
    now: datetime | None = None,
) -> bool:
    if not isinstance(value, dict) or set(value) != ATTESTATION_FIELDS:
        return False
    if not selection or value["selection"] != selection:
        return False
    fingerprints = (current_policy_sha256, current_suite_sha256, current_runtime_sha256)
    if (
        not host_id
        or not HASH.fullmatch(host_id)
        or not all(
            isinstance(item, str) and HASH.fullmatch(item) for item in fingerprints
        )
    ):
        return False
    if current_policy_sha256 != canonical_policy_sha256(policy):
        return False
    if value["host_id"] != host_id or any(
        value[key] != actual
        for key, actual in zip(
            ("routing_policy_sha256", "suite_sha256", "runtime_sha256"), fingerprints
        )
    ):
        return False
    minimum = policy["minimum_attestation"]
    checks = value["quality_checks"]
    checks_valid = (
        isinstance(checks, list)
        and len(checks) == minimum["quality_checks"]
        and all(
            isinstance(item, dict)
            and set(item) == {"id", "passed"}
            and isinstance(item["id"], str)
            and item["id"].strip()
            and item["passed"] is True
            for item in checks
        )
        and len({item["id"] for item in checks}) == len(checks)
    )
    paired = value["paired_runs"]
    gains = (
        value["cost_improvement_percent"],
        value["comparable_token_improvement_percent"],
    )
    finite_gains = [item for item in gains if _finite_number(item)]
    gains_valid = all(item is None or _finite_number(item) for item in gains)
    wall = value["wall_time_regression_percent"]
    return bool(
        isinstance(paired, int)
        and not isinstance(paired, bool)
        and paired >= minimum["paired_runs"]
        and checks_valid
        and gains_valid
        and finite_gains
        and max(finite_gains)
        >= minimum["minimum_cost_or_comparable_token_improvement_percent"]
        and _finite_number(wall)
        and wall <= minimum["maximum_wall_time_regression_percent"]
        and _issued_at(
            value["issued_at"],
            now or datetime.now(timezone.utc),
            minimum["lifetime_days"],
        )
    )


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key in host input")
        result[key] = value
    return result


def _read_input(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_object)
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    return data


def _supported(models, model, effort):
    if not isinstance(models, dict):
        return False
    efforts = models.get(model)
    return (isinstance(efforts, list) and effort in efforts
            and all(isinstance(e, str) and e.strip() == e and e for e in efforts)
            and len(efforts) == len(set(efforts)))


def _resolve(roster, role, read_only, available, model, effort):
    """Intersect host model support and effective role constraints, never rank IDs."""
    if not isinstance(roster, dict) or set(roster) != {"models", "roles"}:
        return "current host model and role capabilities required"
    roles = roster["roles"]
    binding = roles.get(role) if isinstance(roles, dict) else None
    if not isinstance(binding, dict) or set(binding) != {"read_only", "supports"}:
        return "required host role is missing or invalid"
    if binding["read_only"] is not read_only:
        return "host role does not match the task effect"
    if any(not isinstance(x, str) or not x or x.strip() != x for x in (model, effort)):
        return "exact parent or requested model and effort required, no inferred selection"
    if available and model not in available:
        return "model excluded by current availability"
    if not _supported(roster["models"], model, effort):
        return "host does not advertise the selected model and effort"
    if not _supported(binding["supports"], model, effort):
        return "role cannot use the selected model and effort, no automatic substitution"
    return None


def route_execution(
    category: str,
    *,
    mode: str = "default",
    task_effect: str | None = None,
    available_models: Iterable[str] = (),
    experimental: bool = False,
    permission_denied: bool = False,
    parent_model: str | None = None,
    escalation_reason: str | None = None,
    evidence_refs: Iterable[str] = (),
    computer_use_available: bool = False,
    host_id: str | None = None,
    attestation: dict[str, Any] | Path | None = None,
    current_policy_sha256: str | None = None,
    current_suite_sha256: str | None = None,
    current_runtime_sha256: str | None = None,
    host_roster: dict[str, Any] | Path | None = None,
    parent_effort: str | None = None,
    requested_model: str | None = None,
    requested_effort: str | None = None,
    require_attestation: bool = False,
    policy: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    available = sorted(set(available_models))
    # Preserve legacy callers: mechanical/implementation may write unless a
    # mechanical task is explicitly scoped to read-only output.
    effect = task_effect if task_effect is not None else {
        "mechanical": "write", "implementation": "write",
        "exploration": "read-only", "review": "read-only",
    }.get(category, "unknown")
    direct = {
        "model": None,
        "effort": None,
        "role": "parent",
        "service_tier": "unchanged",
        "available": available,
        "task_effect": effect,
        "read_only_required": effect == "read-only",
        "routing_only_not_execution_authorization": True,
        "independent_context_required": category == "review",
    }
    if permission_denied:
        return {
            **direct,
            "action": "blocked",
            "reason": "permission denied; model fallback and parent bypass are prohibited",
        }
    if not isinstance(mode, str) or mode.lower() not in {"plan", "default", "execute"}:
        return {**direct, "action": "parent_decides", "reason": "unknown execution mode"}
    if policy is None:
        try:
            policy = _read_input(POLICY_PATH)
        except (ValueError, OSError):
            return {**direct, "action": "parent_decides", "reason": "unreadable routing policy"}
    if task_effect not in (None, "read-only", "write"):
        return {**direct, "action": "parent_decides", "reason": "task effect must be read-only or write"}
    if mode.lower() == "plan" and (effect == "write" or category == "implementation"):
        planned = policy.get("routes", {}).get(category, {})
        return {
            **direct,
            "action": "plan_only",
            "reason": "plan mode prohibits write-task dispatch",
            "planned_role": planned.get("role"),
            "planned_task_class": category,
            "reselect_on_execution": True,
        }
    if (category in {"exploration", "review"} and effect == "write") or (
        category == "implementation" and effect == "read-only"
    ):
        return {**direct, "action": "parent_decides", "reason": "task class conflicts with its effect; reclassify the bounded task"}
    if category in {"trivial", "governance", "security"}:
        return {**direct, "action": "parent", "reason": f"{category} ownership remains with parent"}
    if category not in {"mechanical", "exploration", "implementation", "review"}:
        return {**direct, "action": "parent_decides", "reason": "unknown task class"}
    if policy.get("schema_version") != 2:
        return {**direct, "action": "parent_decides", "reason": "host routing policy v2 required"}

    if category in policy.get("direct_categories", ()):
        if category == "review":
            return {**direct, "action": "parent_decides", "reason": "independent reviewer required"}
        return {**direct, "action": "parent", "reason": "direct category"}
    escalation = policy.get("quality_escalation", {})
    evidence = list(evidence_refs)
    if escalation_reason is not None:
        allowed = escalation.get("reasons", {}).get(escalation_reason, ())
        missing = None
        if escalation.get("enabled") is not True:
            missing = "quality escalation is not enabled"
        elif not isinstance(allowed, list) or category not in allowed:
            missing = "escalation reason does not permit this task class"
        elif not isinstance(parent_model, str) or not parent_model.strip():
            missing = "quality escalation requires the actual parent model"
        elif not evidence or any(not isinstance(ref, str) or not ref.strip() for ref in evidence):
            missing = "quality escalation requires bounded evidence references"
        elif escalation_reason == "complex_computer_use" and computer_use_available is not True:
            missing = "computer-use tools and the intended surface must be available to the child"
        if missing:
            return {**direct, "action": "parent_decides", "reason": missing}
    daily = category != "review" and escalation_reason is None
    if category == "review":
        role = escalation.get("review_role")
        if role != "code-reviewer" or policy.get("independent_reviewer") != "inherit-parent":
            return {**direct, "action": "parent_decides", "reason": "independent reviewer required"}
    elif escalation_reason is not None:
        role = escalation.get("exploration_role" if category == "exploration" else "role")
    else:
        route = policy.get("routes", {}).get(category, {})
        role = route.get("read_only_role" if category == "mechanical" and effect == "read-only" else "role")
    if not isinstance(role, str) or not role.strip():
        return {**direct, "action": "parent_decides", "reason": "missing policy role"}

    strict = require_attestation is not False or policy.get("economical_routing_require_attestation") is not False
    explicit = requested_model is not None or requested_effort is not None
    unavailable = "parent_decides" if explicit else "parent"
    if daily and not experimental and policy.get("economical_routing_default_enabled") is not True:
        return {**direct, "action": unavailable, "reason": "daily rollout disabled"}
    model = parent_model if requested_model is None else requested_model
    effort = parent_effort if requested_effort is None else requested_effort
    selection = {"task_class": category, "role": role, "model": model, "effort": effort}
    proof = False
    if daily:
        if isinstance(attestation, Path):
            try:
                attestation = _read_input(attestation)
            except (ValueError, OSError):
                return {**direct, "action": "parent_decides", "reason": "unreadable attestation"}
        proof = valid_attestation(
            attestation, policy, host_id=host_id, current_policy_sha256=current_policy_sha256,
            current_suite_sha256=current_suite_sha256, current_runtime_sha256=current_runtime_sha256,
            selection=selection, now=now,
        )
        if not experimental and strict and not proof:
            return {**direct, "action": unavailable, "reason": "missing current proof for this exact selection"}

    if isinstance(host_roster, Path):
        try:
            host_roster = _read_input(host_roster)
        except (ValueError, OSError):
            return {**direct, "action": "parent_decides", "reason": "unreadable or ambiguous host roster"}
    if isinstance(host_roster, dict) and isinstance(host_roster.get("models"), dict):
        direct["available"] = sorted(
            key for key in host_roster["models"]
            if isinstance(key, str) and (not available or key in available)
        )
    issue = _resolve(host_roster, role, effect == "read-only", available, model, effort)
    if issue:
        return {**direct, "action": "parent_decides", "reason": issue, "required_role": role}
    if (escalation_reason is not None and category != "review"
            and (model, effort) == (parent_model, parent_effort)):
        return {**direct, "action": "parent", "reason": "parent already uses the selected model and effort"}

    source = "explicit selection" if explicit else "parent inheritance"
    return {
        **direct, **selection,
        "action": "evaluation_only" if experimental else "dispatch",
        "reason": ("evaluation only, " if experimental else "") + source + " verified against supplied host role",
        "attestation_valid": proof,
        "promotion_active": False,
        "escalation_reason": escalation_reason,
        "evidence_refs": evidence if escalation_reason else [],
    }


class _StoreOnce(argparse.Action):
    """Reject duplicate scalar options before any roster or proof is read."""

    def __call__(self, parser, namespace, values, option_string=None):
        if option_string is not None:
            seen = vars(namespace).setdefault("_seen_scalars", set())
            if self.dest in seen:
                parser.error(f"ambiguous repeated option {option_string}")
            seen.add(self.dest)
        setattr(namespace, self.dest, values)


def main() -> int:
    parser = argparse.ArgumentParser(
        allow_abbrev=False,
        description="Select a bounded portable execution route."
    )
    # Only replace the default scalar action. Lists and switches keep their own actions.
    parser.register("action", None, _StoreOnce)
    choices = [
        "mechanical",
        "exploration",
        "implementation",
        "trivial",
        "governance",
        "security",
        "review",
    ]
    parser.add_argument("command_or_category", nargs="?")
    parser.add_argument("--task-class", dest="task_class", choices=choices)
    parser.add_argument("--mode", default="default")
    parser.add_argument("--task-effect", choices=("read-only", "write"),
                        help="Scope task effects separately from model class; read-only forbids file, tool and external mutations.")
    parser.add_argument("--available-model", action="append", default=[],
                        help="Optional additional availability filter. IDs alone cannot establish role support.")
    parser.add_argument(
        "--experimental",
        action="store_true",
        help="Select an evaluation-only route; never authorizes dispatch.",
    )
    parser.add_argument("--permission-denied", action="store_true")
    parser.add_argument("--host-roster", type=Path, help="Fresh host model and effective role capabilities")
    parser.add_argument("--parent-model")
    parser.add_argument("--parent-effort")
    parser.add_argument("--requested-model", help="Exact explicit user choice for this child")
    parser.add_argument("--requested-effort", help="Exact explicit user choice for this child")
    parser.add_argument("--escalation-reason")
    parser.add_argument("--evidence-ref", action="append", default=[])
    parser.add_argument("--computer-use-available", action="store_true",
                        help="Assert the child has the required tools and intended surface; does not grant access.")
    parser.add_argument("--require-attestation", action="store_true",
                        help="Apply a stricter project proof requirement to daily routing")
    parser.add_argument("--attestation", type=Path)
    parser.add_argument("--host-id")
    parser.add_argument("--current-policy-sha256")
    parser.add_argument("--current-suite-sha256")
    parser.add_argument("--current-runtime-sha256")
    args = parser.parse_args()
    positional = args.command_or_category
    if positional == "select":
        category = args.task_class
    else:
        category = args.task_class or positional
    if (
        not category
        or category not in choices
        or (
            positional not in (None, "select")
            and args.task_class
            and args.task_class != positional
        )
    ):
        parser.error("provide one task class (positional or --task-class)")
    result = route_execution(
        category,
        mode=args.mode,
        task_effect=args.task_effect,
        available_models=args.available_model,
        experimental=args.experimental,
        permission_denied=args.permission_denied,
        parent_model=args.parent_model,
        escalation_reason=args.escalation_reason,
        evidence_refs=args.evidence_ref,
        computer_use_available=args.computer_use_available,
        attestation=args.attestation,
        require_attestation=args.require_attestation,
        host_roster=args.host_roster,
        parent_effort=args.parent_effort,
        requested_model=args.requested_model,
        requested_effort=args.requested_effort,
        host_id=args.host_id,
        current_policy_sha256=args.current_policy_sha256,
        current_suite_sha256=args.current_suite_sha256,
        current_runtime_sha256=args.current_runtime_sha256,
    )
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
