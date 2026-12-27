"""Real selector regression tests. Host role support below is synthetic."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import route_execution as router
import policy_engine
from agent_collab_harness.goals import new_goal
from common import load_json
import test_harness


def roster(models):
    roles = {}
    for role in ("portable-explorer", "portable-worker", "portable-mechanical",
                 "portable-mechanical-readonly", "portable-quality-explorer",
                 "code-reviewer", "default"):
        roles[role] = {
            "read_only": role not in ("portable-worker", "portable-mechanical", "default"),
            "supports": models.copy(),
        }
    return {"models": models, "roles": roles}


class HostRoutingTests(unittest.TestCase):
    def test_old_parent_downgrade_reproduced_when_only_ids_are_known(self):
        result = router.route_execution(
            "review", parent_model="gpt-6.3-astra", escalation_reason="high_risk_review",
            evidence_refs=["synthetic:review"], available_models=["gpt-6.3-astra", "gpt-6-astra"])
        self.assertEqual(result["action"], "parent_decides")
        self.assertIsNone(result["model"])

    def test_new_and_future_rosters_preserve_exact_parent_and_effort(self):
        for parent in ("gpt-6.3-astra", "fixture-future"):
            host = roster({"gpt-6-astra": ["high"], parent: ["ultra"]})
            for category in ("mechanical", "exploration", "implementation", "review"):
                result = router.route_execution(category, host_roster=host,
                                                parent_model=parent, parent_effort="ultra")
                self.assertEqual((result["action"], result["model"], result["effort"]),
                                 ("dispatch", parent, "ultra"))
                if category == "review":
                    self.assertEqual(result["role"], "code-reviewer")
                    self.assertTrue(result["independent_context_required"])

    def test_no_guess_from_ambiguous_or_sole_alternative(self):
        for models in ({"a": ["low"]}, {"b": ["low"], "a": ["low"]}):
            result = router.route_execution("implementation", host_roster=roster(models),
                                            parent_model="absent", parent_effort="low")
            self.assertEqual(result["action"], "parent_decides")
            self.assertIsNone(result["model"])
            self.assertEqual(result["available"], sorted(models))

    def test_incompatible_role_or_effort(self):
        args = dict(parent_model="a", parent_effort="high")
        for binding in (None, {"read_only": False, "supports": {"a": ["high"]}},
                        {"read_only": True, "supports": {"a": ["low"]}},
                        {"read_only": True, "supports": {"b": ["high"]}}):
            host = roster({"a": ["high"]})
            host["roles"]["portable-explorer"] = binding
            result = router.route_execution("exploration", host_roster=host, **args)
            self.assertEqual(result["action"], "parent_decides")

    def test_explicit_choice_is_exact_or_unresolved(self):
        args = dict(host_roster=roster({"a": ["high"], "b": ["low"]}),
                    parent_model="a", parent_effort="high")
        for model, effort in (("absent", "low"), ("b", "high"), ("", "low"), ("b", "low")):
            result = router.route_execution("implementation", requested_model=model,
                                            requested_effort=effort, **args)
            if (model, effort) == ("b", "low"):
                self.assertEqual((result["action"], result["model"], result["effort"]),
                                 ("dispatch", "b", "low"))
            else:
                self.assertEqual((result["action"], result["model"]), ("parent_decides", None))

    def test_current_review_keeps_parent_effort_and_independent_role(self):
        args = dict(parent_model="gpt-6.3-astra", parent_effort="ultra",
                    escalation_reason="high_risk_review", evidence_refs=["fixture:stable"])
        host = roster({"gpt-6.3-astra": ["ultra"], "gpt-6-astra": ["high"]})
        result = router.route_execution("review", host_roster=host, **args)
        self.assertEqual((result["action"], result["role"], result["model"], result["effort"]),
                         ("dispatch", "code-reviewer", "gpt-6.3-astra", "ultra"))
        del host["roles"]["code-reviewer"]
        result = router.route_execution("review", host_roster=host, **args)
        self.assertEqual(result["action"], "parent_decides")
        self.assertTrue(result["independent_context_required"])

    def test_unknown_mode_and_restricted_roster_do_not_dispatch(self):
        args = dict(parent_model="a", parent_effort="high",
                    host_roster=roster({"a": ["high"], "b": ["high"]}))
        for options in ({"mode": "plan "}, {"available_models": ["b"]},
                        {"requested_effort": "unsupported"}):
            result = router.route_execution("implementation", **args, **options)
            self.assertEqual(result["action"], "parent_decides")

    def test_review_reserve_still_required_after_role_selection(self):
        policy = load_json(ROOT / "policies/agent-budget.yaml")
        limit = policy["base_policy"]["limits"]["max_children_per_parent"]
        task = test_harness.PolicyTests().checkpoint(children_spawned=limit-1)
        state = new_goal(policy_engine.normalize_checkpoint(task, policy),
                         goal_id="fixture", next_step="review")
        state["review_required"] = True
        self.assertFalse(policy_engine.evaluate(state, policy)["spawn_allowed"])
        state["action_kind"] = "review"
        self.assertTrue(policy_engine.evaluate(state, policy)["spawn_allowed"])

    def test_conflicting_cli_choices_never_use_last_value(self):
        proc = subprocess.run([sys.executable, str(ROOT / "scripts/route_execution.py"),
            "select", "--task-class", "exploration", "--requested-model=a",
            "--requested-model", "b"], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("ambiguous repeated option", proc.stderr)

    def _review_cli(self, *extra):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "roster.json"
            path.write_text(json.dumps(roster({"A": ["high", "low"]})), encoding="utf-8")
            return subprocess.run([
                sys.executable, str(ROOT / "scripts/route_execution.py"), "select",
                "--task-class", "exploration", "--parent-model", "A", "--parent-effort", "high",
                "--requested-effort", "low", "--host-roster", str(path), "--evidence-ref", "fixture",
                *extra,
            ], capture_output=True, text=True, timeout=15)

    def _reject_both_orders(self, option, first, second):
        for a, b in ((first, second), (second, first)):
            for args in ((option, a, option, b), (f"{option}={a}", f"{option}={b}"),
                         (option, a, f"{option}={b}")):
                with self.subTest(args=args):
                    result = self._review_cli(*args)
                    self.assertEqual(result.returncode, 2, result.stdout)
                    self.assertEqual(result.stdout, "")
                    self.assertIn(f"ambiguous repeated option {option}", result.stderr)

    def test_r1_conflicting_escalations_never_dispatch_in_either_order(self):
        self._reject_both_orders("--escalation-reason", "high_risk_review", "complex_debugging")

    def test_r1_individual_proof_inputs_cannot_be_overwritten(self):
        for option in ("--attestation", "--host-id", "--current-policy-sha256",
                       "--current-suite-sha256", "--current-runtime-sha256"):
            self._reject_both_orders(option, "a" * 64, "b" * 64)

    def test_r1_lists_stay_repeatable_and_user_effort_survives(self):
        result = self._review_cli("--available-model", "B", "--available-model=A",
                                  "--evidence-ref=second", "--escalation-reason=complex_debugging")
        self.assertEqual(result.returncode, 0, result.stderr)
        choice = json.loads(result.stdout)
        self.assertEqual((choice["action"], choice["model"], choice["effort"]),
                         ("dispatch", "A", "low"))
        self.assertEqual(choice["evidence_refs"], ["fixture", "second"])
        self.assertEqual(choice["available"], ["A"])
        denied = self._review_cli("--permission-denied", "--escalation-reason=complex_debugging")
        self.assertEqual(json.loads(denied.stdout)["action"], "blocked")

    def test_cli_role_checks_and_plan(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "roster.json"
            def invoke(*extra):
                proc = subprocess.run([sys.executable, str(ROOT / "scripts/route_execution.py"),
                    "select", "--task-class", "mechanical", "--mode", "plan",
                    "--host-roster", str(path), "--parent-model", "a", "--parent-effort",
                    "high", *extra], capture_output=True, text=True, timeout=15, check=True)
                return json.loads(proc.stdout)
            self.assertEqual(invoke("--permission-denied")["action"], "blocked")
            self.assertEqual(invoke()["action"], "plan_only")
            path.write_text(json.dumps(roster({"a": ["high"]})), encoding="utf-8")
            strict = invoke("--task-effect", "read-only", "--require-attestation")
            self.assertEqual(strict["action"], "parent")
            self.assertIn("proof", strict["reason"])
            result = invoke("--task-effect", "read-only")
            self.assertEqual((result["action"], result["role"]),
                             ("dispatch", "portable-mechanical-readonly"))
            path.write_text('{"roles": {}, "roles": {}}', encoding="utf-8")
            self.assertEqual(invoke("--task-effect", "read-only")["action"], "parent_decides")
