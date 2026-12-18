# Interview demo (about 10 minutes)

Before the call: open the SSH tunnel (Jenkins 8080, SonarQube 9000, Nexus 8081, Grafana 3000),
log in to each UI, open the GitHub repo. Have one terminal on the VM.

## 1. The problem (1 min)
- Teams wait days for a CI job, a registry, a namespace and tool access, and each setup is different.
- Goal: one pull request gives a team access, and one pull request takes an app to production with
  quality, security and monitoring built in.

## 2. Architecture (1 min)
- Show the diagram in the README.
- Everything is built by Ansible from this repo; second run `changed=0`.
- Runs on a shared VM, so it is isolated: own systemd slice (7 GB / 2 CPU), localhost ports, own namespaces.

## 3. Access by PR (2 min)
- Open `access/users.yaml`, show a developer and a viewer.
- Show PR #1 on GitHub: the `validate` check prints the plan (`+ demo-viewer viewer`).
- After merge the timer applies it: show the user in Jenkins (People), SonarQube and Nexus.
- Point: one file is the audit trail of who has access and why (`reason` field).

## 4. Onboard an app (3 min)
- Open `apps/hello-api/app.yaml`: about 10 lines is all a team writes.
- Jenkins: `onboard-seed` created `app-hello-api`. Open a green build, walk the stages.
- SonarQube: project `app-hello-api`, quality gate passed.
- Trivy stage: image scanned before deploy; critical fixable CVEs stop it.
- Nexus: `apps/hello-api` tags `<commit>-<build>`.
- Terminal:
  ```bash
  kubectl -n dp-apps get deploy,pods,svc
  kubectl -n dp-apps get deploy hello-api -o yaml | grep -A8 securityContext
  kubectl -n dp-apps rollout history deploy/hello-api
  ```

## 5. Failure handling (2 min)
- Build #4: commit `demo: break the greeting`, the unit test failed inside the image build,
  log says "live version of hello-api not touched".
- Build #6: wrong health path, rollout timed out, automatic rollback; the old pod kept serving.
- RCA-006: the rollback guard bug found before it hurt anyone.

## 6. Monitoring (1 min)
- Grafana dashboard "DevOps onboarding platform": service up, Jenkins queue and builds, JVM heap,
  SonarQube, Nexus, dp-apps quota, app requests.
- 9 alert rules in `monitoring/alerts.yaml`.

## 7. What I would do next (30 s)
- Argo CD for app deploys (pull instead of push), Vault or External Secrets, image signing (cosign),
  a test boot of JCasC in CI, a staging namespace with promotion.

## Likely questions

| Question | Short answer |
|---|---|
| Why Kaniko, not Docker in Docker? | no privileged pod and no Docker socket in the cluster |
| Why build pods, not the controller? | controller stays small and safe; each build gets a clean, limited pod |
| How are secrets kept out of git? | generated on the VM, mounted as Docker / Kubernetes secrets; repo history scanned before going public |
| What if Jenkins dies? | everything is code: re-run the playbook; JCasC + seed job recreate all jobs |
| What if a bad version ships? | readiness gate + `maxUnavailable: 0` keep the old pod; pipeline rolls back automatically |
| How do you remove a team's access? | delete them from `users.yaml` by PR; apply disables them in all three tools |
| How do you stop one team hurting others? | namespace quota, limit range, network policy, RBAC limited to `dp-apps` |
| Why pollSCM, not webhooks? | the VM has no public inbound port; polling every 5 min needs no exposure |
| How do you know it is idempotent? | each day ends with a second run showing `changed=0`; RCA-005 covers when it was not |
