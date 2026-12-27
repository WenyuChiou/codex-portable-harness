# Primary work and bounded quality escalation

The routing policy assigns roles. Current host capabilities constrain model and effort.
`primary_preference` inherits the actual Codex session model. It never pins a
model or rewrites host configuration.

The primary model owns coordination and coherent small tasks. When delegation
is useful, automatically classify each bounded task and use the policy's route:
`mechanical` for stable testable transformations, `exploration` for read-only
investigation, and `implementation` for independent changes with clear acceptance.
Keep trivial work local; never create a child merely to use a different model.

Task class and effect are separate. `mechanical --task-effect read-only` can
organize supplied facts in Plan or execution mode: sort, group by explicit keys,
deduplicate exact repeats, or populate a fixed response template. Preserve source
references and flag omissions. New investigation uses exploration; priorities,
conflicting interpretations and substantive planning remain with the parent.
For example, grouping by a supplied priority field is mechanical; deciding that
priority is not. A small coherent organization task stays local.

```text
python scripts/route_execution.py select --mode plan --task-class mechanical --task-effect read-only --host-roster HOST.json --parent-model MODEL --parent-effort EFFORT
```

Read-only mechanical work selects `portable-mechanical-readonly`, which has a
native read-only sandbox. Escalated read-only exploration selects the dedicated
`portable-quality-explorer` role with a
read-only sandbox. The host must also copy
`task_effect` and `read_only_required` into the focused packet and enforce
response-only output with no writable paths or mutating tools. Routing metadata
alone is not a sandbox configuration.
File edits, UI changes, API mutations and other state changes use `write` and
remain blocked in Plan. Mechanical calls omitting the effect conservatively
retain their old write classification. Implementation cannot be relabeled read-only
to bypass Plan; conflicting classes/effects require reclassification. Permission,
model availability, checkpoint and experimental-only guards remain unchanged.

### Host input and selection

At each child boundary, the trusted caller supplies the current native model/effort
listing and effective capabilities of the exact available roles via
`--host-roster HOST.json`, plus `--parent-model` and `--parent-effort`.
A minimal schematic example follows. Replace the placeholders with actual host data.

```json
{
  "models": {"MODEL": ["EFFORT"]},
  "roles": {
    "portable-explorer": {"read_only": true, "supports": {"MODEL": ["EFFORT"]}}
  }
}
```

Populate `supports` only with verified combinations for that role, including any
host pins. Omit unknown roles. A read-only task requires verified read-only
enforcement. A false flag does not grant a write. The caller owns freshness and
provenance. This offline selector cannot authenticate an inventory or launch agents.
`--available-model` remains an optional additional filter. IDs alone do not establish
role support. Missing support, ambiguous data or unsupported effort returns
`parent_decides`.

### CLI and Python migration

Each scalar option is accepted once, including `--escalation-reason`,
`--attestation`, `--host-id` and each `--current-*-sha256` fingerprint.
A repeat in either order, even with the same value or `--option=value` syntax,
exits 2 before input files are read. No routing JSON is emitted. Only
`--available-model` and `--evidence-ref` accumulate values. Boolean switches
remain idempotent. Use one positional class or `select --task-class CLASS`.

Legacy clients supplying only IDs must add a fresh role roster and the
actual parent pair. For direct Python callers the corresponding keyword
arguments are `host_roster`, `parent_model` and `parent_effort`. Pass
`requested_model` or `requested_effort` only for explicit user choices.
Remove `promotion_attestation`, `promotion_environment`, `promotion_suite_hash`
and `candidate_deployed` from calls to `route_execution`. Those keywords now
raise `TypeError`. The result omits `promotion_status`. Check admission
separately through `model_promotion` and never infer it from a daily decision.

A visible role name, reviewer instructions or a list of supported model IDs
cannot establish that the role accepts an override or enforces read-only
execution. Exclude unverified bindings. Missing reviewer support leaves the
independent review outstanding, even when the parent uses the requested model.

The active model and effort are inherited exactly. Pass `--requested-model` or
`--requested-effort` only for an explicit user choice for that child. Omitted
fields still inherit. Never rank versions or infer which model is stronger.
An evidence-backed escalation changes role eligibility, with no automatic
model change. When the parent already has the selected pair, it handles the
escalation directly except for independent review. Review always needs a separate
read-only `code-reviewer` context. Missing reviewer support leaves review pending.

Strict proof applies to ordinary daily routes only. Use `--require-attestation`
(or `require_attestation=True`) for a stricter daily project rule. This
switch does not gate review or explicit quality escalation. For a project
requiring proof for every child, the host must enforce that separate gate
before dispatch, including for reviews and escalations. Without the required
evidence, leave the action pending.
There is no flag to relax a strict policy. In strict mode the existing fingerprints, freshness,
quality and usage checks also require an exact `selection` object with
`task_class`, `role`, `model` and `effort`. Old unbound evidence cannot qualify.
`--experimental` is evaluation-only. A successful CLI exit only means a decision
was printed. Dispatch requires `action=dispatch` and independent host gates.

Apply this allocation throughout a single task, including during and after Plan.
For each future write subtask, the plan records its provisional class, effect,
role, dependencies, deliverable and acceptance check, **not** a fixed model. A future
mechanical edit can be assigned in the plan while its execution remains deferred.
Use the actual Plan mode for live dispatch; read the canonical map to plan future
assignments, never pass execution mode merely to evade a Plan restriction.
Intended assignments do not establish dispatch readiness. Missing inputs or an
escalation's future evidence remain pending until they actually exist.

When execution begins or a task resumes in a new session, reselect the model and
effort against current policy, availability, permissions and any required proof.
Do not re-run accepted work with unchanged relevant inputs or switch a running
child midway. Re-evaluate only affected task boundaries when scope, difficulty,
dependencies or model availability change. Straightforward mechanical steps remain eligible for their route even
though the parent created the plan. Missing facts go to investigation; substantive
decisions return to the parent or a justified escalation. Do not exhaust retries
on the wrong task class. The parent integrates and accepts the result.

## Candidate role promotion

Pinned baseline and candidate IDs under `role_promotion` belong to the
separate admission experiment. They never supply a daily route. Explicitly
authorized evaluations use `scripts/benchmark_role_promotion.py --task-class CLASS`
for `mechanical`, `exploration`, or `implementation`. Each role uses eight paired
measurements per role, randomized within-pair order, two excluded warmups,
identical service tier and byte-identical fixture starts. Mechanical and
exploration roles repeat two distinct fixtures four times; implementation uses
four fixtures twice. Each fixture is an isolated temporary Git repo under the
active Codex home. The verifier is trusted static/JSON code outside the agent
fixture and never executes model-edited Python. All candidate answers must pass;
control quality failures are recorded and may be rescued, but both arms still
need complete usage and no sandbox violation. Candidate failures/retries/timeouts
cannot increase, and median end-to-end model-call wall time and comparable token-priced
API cost proxy must each stay within 15% of baseline. The proxy is **not** an
actual ChatGPT subscription bill or proof of cheaper total project cost.
Both arms disable Python bytecode writes to avoid sandbox-owned cache files;
an unreadable fixture entry fails integrity verification instead of being skipped.

Passing creates a 30-day host-local attestation, tied to a hash of a local salt
and independent OS machine identity, OS, Python and Codex versions, active tier,
policy, complete benchmark/verifier source hash, raw evidence hash and current
price snapshot. Suite text is hashed with LF-normalized line endings so a clean
Git checkout on a CRLF host does not invalidate equivalent benchmark code;
substantive source changes still invalidate it. Copying CODEX_HOME alone does not
transfer admission. Bootstrap
then deploys only the admitted candidate agent definitions and revokes exact,
unchanged, manifest-owned candidate files when admission expires. Deployment and evidence are checked separately by `doctor --diff`.
Neither can change an existing daily selection. Raw JSON events, host ID and attestations stay
under the local Codex home; never commit them. The benchmark does not change the
primary model, service tier or approval policy. A newer candidate requires its
own policy update and a fresh per-host eight-pair evaluation.

### Anonymous local evaluation snapshot (2026-09-23 UTC)

One host ran role evaluations with identical service tier and fixtures per
pair. Mechanical and implementation failed quality before the line-ending hash
correction; exploration was rerun with the corrected hash. These results are
host-specific, not a cross-platform or real-billing claim:

| Role | Candidate quality | Gate | Median wall change | API price-proxy change |
|---|---:|---|---:|---:|
| Mechanical | Failed on formal call 12/16 | Not admitted; baseline retained | Not calculated | Not calculated |
| Exploration | 8/8 pairs passed; no extra retries, timeouts or sandbox violations | Not admitted; cost regression exceeded 15% | +11.4% | +16.0% |
| Implementation | Failed on formal call 10/16 | Not admitted; baseline retained | Not calculated | Not calculated |

The exploration run was repeated after the line-ending hash correction because
the earlier attestation used the nonportable suite hash. Its new API cost proxy
exceeded the approved ceiling, so **no candidate role is active on this host**.
Failed roles are not retested merely to seek a lucky pass; they require an
evidence-backed change and a fresh complete evaluation. Other hosts start from
the baseline and must produce their own valid attestation before using any
candidate.

For example, a feature task may use read-only exploration to locate interfaces,
mechanical organization to tabulate the findings, parent judgment to choose the
design, then mechanical edits and independent implementation after Plan. A hard
architectural question or important review may justify escalation. No task needs
all models, and a small coherent step can remain inline.

Use a stronger child only for a concrete independent task:

- `research_methodology`: conflicting assumptions, measurement validity or hard derivation.
- `architecture_tradeoff`: consequential cross-system choices with competing constraints.
- `complex_debugging`: evidence-backed multi-component ambiguity beyond routine diagnosis.
- `high_risk_review`: an independent review of a stable important candidate.
- `complex_computer_use`: difficult visual interpretation or multi-step UI state.

These are routing preferences, not performance benchmarks. Routine browser use
alone is not a trigger. A repository requiring stronger independence or review
still takes precedence. Governance/security ownership and final judgment remain
with the parent; advice can use a scoped review task.

```text
python scripts/route_execution.py select --task-class review --parent-model <actual-parent> --escalation-reason high_risk_review --evidence-ref <stable-diff-reference> --host-roster HOST.json --parent-effort EFFORT
```

For computer use, also pass `--computer-use-available` only after checking the
child's tools and intended surface. Read-only UI inspection uses `exploration`;
state-changing interaction uses `implementation` and is not allowed in Plan mode.
Prefer a suitable API/CLI, supply observed tab/window references, and assign one
operator to a shared surface. If tool/surface access cannot be transferred,
retain execution with the capable parent and delegate read-only advice only.

`dispatch` selects a model; the host must separately evaluate the checkpoint,
permissions, task scope, budget and any action approval. A denial never permits
switching models. `parent_decides` is explicit unavailability or missing routing
evidence, not permission to silently try another model. A parent already using
the escalation model needs no extra escalation; required review still uses a
separate context. `--experimental` remains evaluation-only.

Use one focused packet with relevant facts, exact ownership, expected evidence
and a stop condition. Read the current checkpoint and its referenced on-disk
evidence first; stale summaries must not reopen approved decisions or completed work.
For native `spawn_agent`, pass the selected model/effort with `fork_turns="none"`
and the focused packet, or a bounded positive history count. Full-history forks
inherit the parent and cannot apply those overrides.
Resume the primary workflow after delivery. Reuse accepted
evidence when its inputs remain unchanged; do not launch redundant agents or
re-read whole histories merely to populate a packet. Daily agent templates leave model and effort unset.
The doctor checks for stale pins, role drift and missing read-only constraints.
