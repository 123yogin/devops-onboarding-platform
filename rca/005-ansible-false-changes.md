# RCA-005: Playbook reported changes on every run

| | |
|---|---|
| Severity | SEV-4 (no outage; idempotency guarantee broken) |
| Status | Resolved |
| Area | Ansible |
| Fixed in | b7ee651 (SonarQube), 2fa6dfa (monitoring) |

## Summary
The project's rule is that a second `ansible-playbook site.yml` run shows `changed=0`. Twice that broke:
- Day 4: the SonarQube compose task reported `changed` on every run.
- Day 6: the `dp-platform` namespace flip-flopped between two definitions on every run.

## Impact
- No outage. But with false changes, a real drift is hidden in noise, and the timer-driven runs
  (Day 7 sync) would look like they always change something.
- The namespace flip-flop also rewrote labels on every run.

## Detection
The second run of each day is part of the definition of done; both showed `changed=1`. Found the same day.

## Timeline
Day 4:
1. `community.docker.docker_compose_v2` up for SonarQube + Postgres.
2. Second run: `changed=1` with no change to the containers.
3. Module output showed actions with status `Waiting` (from `depends_on`), counted as a change.

Day 6:
1. Namespace `dp-platform` created by a role task (with a project label) and also inside the rendered
   ScrapeConfig template (without the label).
2. Each run, one apply added the label and the other removed it: always `configured`, never `unchanged`.

## Root cause
- SonarQube: the module treats any reported action as a change, and `depends_on` health waiting is
  reported as an action.
- Monitoring: one object declared in two places with different content. Two owners for one resource.

5 whys (both):
1. Why `changed`? The task output differed from "nothing to do".
2. Why? A wait was reported as an action / two definitions fought.
3. Why not caught by the module? Modules report what the tool says, not what the outcome means.
4. Why was a duplicate possible? No rule that each Kubernetes object has exactly one source.
5. Why noticed only by hand? The `changed=0` check is manual.

## Fix
- `ansible/roles/sonarqube/tasks/main.yml`:
  `changed_when: sonar_compose.actions | rejectattr('status','in',['Waiting','Healthy','Running']) | list | length > 0`
- Removed the namespace from `scrape.yaml.j2`; only the role task creates `dp-platform`
  (`kubectl create --dry-run | kubectl label --local | kubectl apply`).
- All `kubectl apply` tasks count a change only when a line is not `unchanged`.

## Prevention
| Action | Status |
|---|---|
| Second run with `changed=0` is part of "done" for every day | Done |
| One owner per Kubernetes object (one file or one task) | Done |
| CI job: run the playbook twice in a test VM and fail on `changed>0` in the second run | Open |

## Lessons
- `changed_when` is part of the contract of a task; write it on purpose for shell and API tasks.
- Two sources of truth for one object always end up fighting.
