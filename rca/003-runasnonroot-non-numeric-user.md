# RCA-003: First app deploy stuck in CreateContainerConfigError

| | |
|---|---|
| Severity | SEV-3 (one app, first deploy) |
| Status | Resolved |
| Area | Kubernetes, onboarding pipeline |
| Fixed in | b9cfb77 |

## Summary
The first `app-hello-api` build passed validation, SonarQube, tests and the image push, then failed at
rollout. The pod stayed in `CreateContainerConfigError`:
`container has runAsNonRoot and image has non-numeric user (nonroot), cannot verify user is non-root`.
The pipeline's rollback ran and the build was marked failed.

## Impact
- hello-api was not deployed for one build (about 4 minutes of pipeline time).
- No running version existed yet, so nothing user-facing was lost. Rollback behaved correctly.

## Detection
- The pipeline's `kubectl rollout status` timed out, so the build went red.
- `kubectl describe pod` gave the exact reason in the events.

## Timeline
1. Build 1 pushes image `5ef931ae-1` (distroless `static:nonroot`, `USER nonroot`).
2. `render.py` produces a Deployment with `runAsNonRoot: true` and no `runAsUser`.
3. kubelet cannot prove a user *name* is not root, so it refuses to create the container.
4. Rollout times out; post-failure rollback runs.
5. Fix: numeric user in both the Deployment and the Dockerfile. Build 2 (`b9cfb771-2`) green, smoke test passes.

## Root cause
`runAsNonRoot` is enforced by the kubelet by reading the image's numeric UID. A user name such as
`nonroot` cannot be checked without the image's `/etc/passwd`, so the kubelet refuses to start it.

5 whys:
1. Why did the pod not start? kubelet refused the container config.
2. Why? `runAsNonRoot` was set but the user was a name, not a number.
3. Why a name? The base image declares `USER nonroot` and the template did not set `runAsUser`.
4. Why did the template not set it? The hardening was written as policy, without a real image to test against.
5. Why was this found only at deploy? Nothing checks the image user before rollout.

## Fix
- `onboard/render.py`: pod `securityContext` now sets `runAsUser: 65532` and `runAsGroup: 65532`
  next to `runAsNonRoot: true`.
- `apps/hello-api/Dockerfile`: `USER 65532:65532`.

## Prevention
| Action | Status |
|---|---|
| Platform always sets a numeric UID, so any app image works with `runAsNonRoot` | Done |
| Document in the onboarding README: images must run as a numeric non-root user | Open |
| Validate step that reads the image config after the build and fails early if the user is root or non-numeric | Open |

## Lessons
- Security defaults are only real once a real workload runs with them.
- The rollback path worked on its first real use; that is the value of writing it before it is needed.
