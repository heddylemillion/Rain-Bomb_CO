
export const meta = {
  name: 'phase3-ingestion-review',
  description: 'Read-only multi-lens review of Phase 3 ingestion + scheduler, with adversarial verification',
  phases: [{ title: 'Review' }, { title: 'Verify' }],
}

const FILES = `Phase 3 (Ingestion + Scheduler) of the Rain Burst Early Warning MVP. Repo root /Users/heddylemillion/code/RainBomb. Uncommitted changes vs HEAD (run \`git -C /Users/heddylemillion/code/RainBomb status --short\` and \`git diff\` to see them; new files are untracked):
- backend/app/services/ingestion/{base,mock,registry,xweather,tmd,tide,thaiwater}.py
- backend/app/services/risk_engine/inputs.py (+ config.py InputWindows, config/risk_weights.yaml now rules-1.1.0)
- backend/app/workers/{cycle,scheduler}.py
- backend/app/api/deps.py, backend/app/api/v1/status.py, backend/app/schemas/status.py, backend/app/main.py
- backend/app/core/config.py (INGEST_INTERVAL_MINUTES, STALE_THRESHOLD_MINUTES=90, INGEST_ADAPTERS, MOCK_SCENARIO), .env.example
- backend/app/models/observation.py + backend/alembic/versions/0002_observation_unique_reading.py
- tests: backend/tests/ingestion/*, tests/risk_engine/test_risk_inputs.py, tests/test_worker_cycle.py, tests/test_status_api.py, tests/test_worker.py, tests/test_config.py
- docs: docs/RISK_METHOD.md (section 2.1), docs/adr/004-ingestion.md, docs/API.md, README.md
Spec: CLAUDE.md (iron rules section 2, data model section 5, sections 9 and 12) and docs/BUILD_PLAN.md Phase 3. The approved plan: /Users/heddylemillion/.claude/plans/effervescent-meandering-possum-of-49b235b9-8fb0-4f16-8de7-15b34234d896.md
Owner decisions (do not reopen): external adapters are skeletons only (endpoints unknown); APScheduler 3.x; tide_pctile supplied by the adapter; windows P = past 18h observed + next 6h forecast, intensity = max hour of past 1h + next 3h; fallback 0.5; mock scenario data is stored under source "mock_rain_bomb".
Known and accepted: an adapter fetch runs inside the area's DB transaction (mock only for now); observation table growth/retention is deferred to Phase 9; the dev DB currently contains rain-bomb rows stored as "mock" from a run before the source-name fix (not a code defect).
State: ruff, ruff format, mypy --strict app and 382 pytest tests pass.

HARD CONSTRAINT: read-only. Do not create, edit or delete files; no uv add/sync, no git writes, no docker, no alembic. You MAY run read-only experiments, e.g. "cd backend && uv run python -c ..." or "uv run pytest -q <path> -p no:cacheprovider" (tests use their own _test database).
Report only findings you can support with evidence (file:line, a computation, an experiment, or a spec quote). Severity: blocker (wrong score/tier, broken iron rule, data loss, worker crash), major (misleads a later phase, a requirement uncovered, silent wrong data), minor (polish). Do not pad.`

const LENSES = [
  { key: 'spec-rules', prompt: `Lens: SPEC AND IRON RULES. Check BUILD_PLAN Phase 3 done criteria and the plan line by line. Iron rules: every simulated record has is_simulated=true and risk_score.is_simulated is correct; every number has computed_at and staleness is handled (STALE_THRESHOLD_MINUTES); no guessed external APIs; no secrets; .env.example updated; docs/API.md updated; Pydantic schema for the endpoint. Data model fidelity (observation, risk_score fields). Are tests covering each done criterion?` },
  { key: 'correctness', prompt: `Lens: CORRECTNESS AND ROBUSTNESS of inputs.py, cycle.py, mock.py. Hunt for: off-by-one in time windows; time-zone mistakes (DB returns timestamptz in session tz); forecast issue selection; stale vs no_data reporting; data_version determinism; double counting of rain hours; since computation and dedupe (NULLS NOT DISTINCT + ON CONFLICT DO NOTHING); a failing adapter leaving the session in a bad state (e.g. an exception after a partial insert); an area failure corrupting the next area; mock determinism and the rain bomb anchor across cycles; behaviour across DST/naive datetimes. Prove each finding with a small read-only experiment.` },
  { key: 'ops-api-docs', prompt: `Lens: OPERATIONS, API AND DOCS. The APScheduler lifecycle (signals, shutdown, first run, overlap, exceptions inside jobs, exit codes, docker compose worker command), the status endpoint (query correctness, N+1, null handling, UTC output, behaviour with many rows), migration 0002 on a DB that already has duplicate rows, the test_worker subprocess tests against the test DB, and whether every claim in RISK_METHOD.md 2.1, ADR 004, API.md and README matches the code.` },
]
const FINDINGS = { type: 'object', properties: {
  findings: { type: 'array', items: { type: 'object', properties: {
    severity: { type: 'string', enum: ['blocker', 'major', 'minor'] }, where: { type: 'string' },
    problem: { type: 'string' }, evidence: { type: 'string' }, fix: { type: 'string' } },
    required: ['severity', 'where', 'problem', 'evidence', 'fix'] } },
  checked_ok: { type: 'array', items: { type: 'string' } } }, required: ['findings', 'checked_ok'] }
const VERDICT = { type: 'object', properties: { real: { type: 'boolean' }, severity: { type: 'string', enum: ['blocker', 'major', 'minor', 'none'] }, reasoning: { type: 'string' } }, required: ['real', 'severity', 'reasoning'] }

const results = await pipeline(
  LENSES,
  l => agent(FILES + '\n\n' + l.prompt, { label: `review:${l.key}`, phase: 'Review', schema: FINDINGS }),
  (review, l) => {
    if (!review) return null
    const serious = review.findings.filter(f => f.severity !== 'minor')
    const minors = review.findings.filter(f => f.severity === 'minor')
    const keep = serious.concat(minors.slice(0, 2))
    if (minors.length > 2) log(`${l.key}: ${minors.length - 2} minor finding(s) not verified`)
    return parallel(keep.map(f => () =>
      agent(FILES + `\n\nAdversarially verify this review finding. Try to REFUTE it: reproduce it yourself with a read-only experiment or by reading the code; if it contradicts an owner decision or a known-and-accepted item above, it is not real. Default to real=false if you cannot confirm it.\n\nFinding (${f.severity}) at ${f.where}:\nProblem: ${f.problem}\nEvidence: ${f.evidence}\nProposed fix: ${f.fix}`,
        { label: `verify:${l.key}`, phase: 'Verify', schema: VERDICT })
        .then(v => ({ lens: l.key, ...f, verdict: v }))
    )).then(vs => ({ lens: l.key, verified: vs.filter(Boolean), checked_ok: review.checked_ok, unverified_minor: minors.slice(2) }))
  }
)
return results.filter(Boolean)
