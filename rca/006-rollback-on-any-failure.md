# RCA-006: Pipeline would roll back a healthy app when tests failed (near miss)

| | |
|---|---|
| Severity | SEV-3 potential, caught before it happened |
| Status | Resolved |
| Area | Onboarding pipeline (onboard/app.Jenkinsfile) |
| Fixed in | 892d5ce |

## Summary
The `post { failure }` block of every app pipeline ran `kubectl rollout undo` on any failure, including
failures before the Deploy stage. A failing unit test would have taken the healthy live app back to an
older release. The check for "is there something to roll back to" also only matched revision number 2,
so after a few deploys it would never roll back at all. Found by reading the code before testing the
failure paths on Day 10, so it never hit a running app.

## Impact
None in practice. Potential: every red build (tests, quality gate, image build) silently downgrades the
live app; and real rollbacks stop working once revision 2 leaves the history (limit 5).

## Detection
Code review of the failure paths, done on purpose before testing them. Not by a test or an alert.

## Root cause
The rollback was written for the case it was meant for (a bad rollout) without asking what else can
reach `post { failure }`. In declarative pipelines, every stage failure reaches it.

5 whys:
1. Why would a test failure downgrade the app? `post failure` ran `rollout undo` unconditionally.
2. Why unconditionally? The block did not know whether this build had changed the deployment.
3. Why only revision 2? A quick check written for the first two deploys, never generalised.
4. Why not found earlier? The happy path was tested; the failure paths were not.
5. Why not tested? No test plan listed failure paths as "must pass" for Day 8.

## Fix
- Deploy stage sets `DEPLOY_STARTED=true` right before `kubectl apply`; the rollback runs only then.
- Rollback runs when the history has at least 2 revisions (any numbers), waits for the rollout and
  annotates the change cause `rollback after <build>`.

## Verification (Day 10)
| Test | Build | Result |
|---|---|---|
| Bug in code, unit test fails | #4 | build red, "live version not touched", live image unchanged |
| Healthy build | #3, #7 | green, smoke test passed |
| Wrong health path, pods never ready | #6 | rollout timed out, rolled back, the same old pod served the whole time |

## Prevention
| Action | Status |
|---|---|
| Failure paths are part of "done": each one tested once with a real broken commit | Done (Day 10) |
| Keep the demo commits in history as evidence of the tests | Done |

## Lessons
- A safety net that fires in the wrong case is worse than none: it makes good builds the victim.
