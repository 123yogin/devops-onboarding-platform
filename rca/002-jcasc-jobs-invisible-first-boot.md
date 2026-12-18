# RCA-002: Jobs created on first boot were invisible (404)

| | |
|---|---|
| Severity | SEV-3 (jobs missing, controller up) |
| Status | Resolved, with automatic self-heal |
| Area | Jenkins, JCasC |
| Fixed in | 5ef931a |

## Summary
After a fresh Jenkins container start, JCasC-defined jobs (`platform-smoke`, `k8s-smoke`, `onboard-seed`)
sometimes returned 404 in the UI and API although their `config.xml` existed on disk. A "Reload from disk"
made them appear. It happened intermittently, only on first boot.

## Impact
- The seed job did not poll, so new apps would not get a build job until someone noticed.
- No data lost; job folders were on disk the whole time.

## Detection
- The Ansible check "admin can log in and the smoke job exists" failed with 404.
- Earlier (Day 5) the jobs list looked empty too; that one was a false alarm from curl globbing `[]`
  (fixed by using `curl -g`). Ruling it out first made the real race visible.
- `docker exec dp-jenkins ls /var/jenkins_home/jobs` showed the job folders, proving a load-order issue,
  not a config issue.

## Timeline
1. Container recreated with a new image tag.
2. Jenkins loads jobs from disk while JCasC applies the `jobs:` section in parallel.
3. JCasC writes the job, but the in-memory list was already built: job exists on disk, 404 in the API.
4. Manual `POST /reload` (with crumb) makes all three jobs visible.
5. Self-heal added to the Ansible role; re-runs pass.

## Root cause
A startup ordering race between Jenkins' job loading and JCasC's job creation on the first boot of a new
container. Jobs written after the item list is built are not registered until the next reload.

5 whys:
1. Why 404? The job was not in Jenkins' in-memory item list.
2. Why not? It was written to disk after the list was loaded.
3. Why after? JCasC job seeding and job loading overlap on first boot.
4. Why only sometimes? It depends on how fast the plugins and the disk load: timing.
5. Why did nothing notice? The only check was in Ansible; no runtime check that expected jobs exist.

## Fix
`ansible/roles/jenkins/tasks/main.yml`:
- check each expected job via the API (200 or 404);
- if any is 404, `POST /reload` with a CSRF crumb;
- wait until `onboard-seed` answers 200.
It runs on every play, changes nothing when all jobs are present, and keeps `changed=0` on healthy runs.

## Prevention
| Action | Status |
|---|---|
| Self-heal reload in the Jenkins role | Done |
| Alert `DPServiceDown` covers Jenkins being down, not missing jobs; add a check that the seed job ran in the last hour | Open |
| Move job seeding fully to the seed job, JCasC only creates the seed itself | Open |

## Lessons
- Check the obvious tooling first (the curl globbing false alarm cost time on Day 5).
- "Exists on disk" and "exists in the app" are different states; checks must test the app's API.
