# devops-onboarding-platform

Self-service app onboarding platform: Ansible, Jenkins, SonarQube, Nexus, Docker, Kubernetes, Prometheus/Grafana.

Work in progress (week 1).

## Where it runs
- Shares one VM with other workloads, so it lives in its own space:
  - code: /opt/devops-platform/repo, data: /opt/devops-platform/data
  - every container runs in the systemd slice devops-platform.slice (MemoryMax 7G, 2 CPUs), set with cgroup_parent in compose
  - ports bind to 127.0.0.1 only; UIs are opened through an SSH tunnel

## Progress
- Day 1: Ansible inventory (local), ping OK.
- Day 2: roles base + docker. Second run shows changed=0 (idempotent).
  - base: JDK 21, Maven, kernel limits for SonarQube (only raised, never lowered), swap, capped slice, project folders
  - docker: Docker + compose plugin, project network devops-net, smoke test that containers land in the capped slice
  - no Docker restart / daemon.json change, so other containers on the host are untouched

- Day 3: Jenkins (role jenkins). Second run shows changed=0.
  - custom image: Jenkins LTS (JDK 21) with plugins baked in (jenkins/plugins.txt)
  - all settings as code (JCasC, jenkins/casc): admin user, no signup, no anonymous access, smoke pipeline platform-smoke
  - admin password generated once into data/secrets (Docker secret, never in git)
  - capped: 2 GB memory, 1.5 CPU, inside devops-platform.slice; listens on 127.0.0.1:8080 only
  - open the UI: ssh -N -L 8080:127.0.0.1:8080 craft-test, then http://localhost:8080

- Day 4: SonarQube + Nexus (roles sonarqube, nexus), wired into Jenkins. Second run shows changed=0.
  - SonarQube with its own Postgres on a private network; default admin/admin replaced; anonymous gets 401
  - Jenkins gets an analysis-only SonarQube token (credential sonar-token, server "sonarqube" in JCasC)
  - Nexus: first-start password replaced, anonymous off, private Docker registry docker-hosted on 127.0.0.1:8082
  - Nexus user jenkins with role ci-deployer (read/publish only, admin API gives 403); Jenkins credential nexus-jenkins
  - Nexus Community Edition licence: accepted by the owner (run with -e nexus_accept_eula=true; the play stops otherwise)
  - checked: token valid from inside Jenkins, docker login + push to 127.0.0.1:8082 works, whole project uses ~3.4 GB of its 7 GB cap
  - UIs: tunnel 9000 (SonarQube) and 8081 (Nexus) the same way as Jenkins

- Day 5: Kubernetes (role k8s). Second run shows changed=0.
  - uses the k3s cluster already on this VM (shared with argocd, monitoring, showcase); nothing outside dp-apps is touched
  - namespace dp-apps: quota (2 CPU, 2 GiB, 20 pods, no NodePort/LoadBalancer), default container limits,
    deny-by-default ingress (same namespace + monitoring allowed)
  - ServiceAccount jenkins-deployer: deploy rights in dp-apps only (checked: denied in argocd/default/monitoring, nodes, namespaces)
  - kubeconfig + Nexus image pull secret generated on the VM, never in git
  - firewall: one rule lets devops-net (Docker) reach the API on 6443 only (live + /etc/iptables/rules.v4), owner-approved
  - Jenkins image v2 has kubectl; credential kubeconfig-dp-apps; job k8s-smoke deploys an image from Nexus, waits for rollout, removes it

- Day 6: monitoring (role monitoring). Second run shows changed=0.
  - reuses the Prometheus + Grafana already in the cluster (namespace monitoring); no second copy
  - ScrapeConfigs in namespace dp-platform: Jenkins (/prometheus/), SonarQube (passcode), Nexus (metrics-only user)
  - Docker services are also published on the devops-net gateway (VM-local, not routable from outside) so Prometheus pods can reach them
  - Nexus filtered from ~2,100 series to the 8 we use (shared Prometheus has a 768 MiB limit)
  - 9 alert rules (monitoring/alerts.yaml): service down, Jenkins queue/failed builds, heap, SonarQube health/disk, Nexus 5xx, dp-apps quota and restarts
  - Grafana dashboard "DevOps onboarding platform" (16 panels), built by monitoring/dashboard_gen.py
  - Grafana: kubectl -n monitoring port-forward svc/kps-grafana 3000:80

- Day 7: access by pull request (role access, tag access).
  - access/users.yaml is the only source of truth: login, name, email, role (viewer/developer/admin), reason
  - PR check (.github/workflows/access-pr.yml) runs access/validate.py and prints the plan (+ add / - remove / ~ change)
  - after merge, a systemd timer on the VM (ops/sync-main.sh, every 5 min) fast-forwards to origin/main and applies access
  - access/apply.py creates/updates/removes accounts in Jenkins (matrix auth via generated JCasC), SonarQube and Nexus
  - initial password per person in data/secrets/users/<login>.password (hand it over privately; never in git)
  - checked: developer can build, viewer gets 403 on build, removed user gets 401 everywhere, re-runs change nothing

- Day 8: self-service onboarding.
  - a team adds apps/<name>/ (code + Dockerfile + app.yaml) by pull request; the PR check runs onboard/validate_app.py
    (owner must be in access/users.yaml, no secret-looking env vars)
  - Jenkins job onboard-seed polls main and creates one job app-<name> per app (removing the folder removes the job)
  - app-<name> runs on a throw-away pod in dp-apps (Jenkins kubernetes plugin), not on the controller:
    validate -> SonarQube scan + quality gate -> Kaniko build (app tests run inside the build) + push to Nexus
    -> render Deployment/Service/ServiceMonitor (onboard/render.py) -> rollout -> smoke test -> rollback on failure
  - apps run hardened: numeric non-root user, read-only root FS, no capabilities, seccomp, probes, resource limits
  - checked with apps/hello-api: build 2 green in ~3.5 min, app answers, Prometheus scrapes it, images tagged <commit>-<build> in Nexus

- Day 9: root-cause analyses (rca/).
  - 5 blameless RCAs from real incidents in this build: Jenkins boot failure (Job DSL), jobs invisible on first boot,
    runAsNonRoot with a non-numeric user, host firewall blocking the Kubernetes API, Ansible false changes
  - each has impact, detection, timeline, 5 whys, fix (with commit) and prevention items (done / open)
  - rca/TEMPLATE.md for new incidents

- Day 10: failure paths tested with real broken commits, plus offboarding.
  - fixed first (RCA-006): rollback now runs only if this build started a deploy, so failed tests never touch the live app
  - failing unit test (build #4): image build stops, nothing deployed, live version unchanged
  - unhealthy release (build #6, wrong health path): rollout times out, automatic rollback, the old pod served the whole time
  - offboarding: when apps/<name>/ is removed, onboard-seed deletes the job and the app's Deployment, Service and
    ServiceMonitor (only objects labelled managed-by=devops-platform); checked with a dummy orphan app
  - images in Nexus and the SonarQube project are kept on offboarding (history/audit)

Run: cd ansible && ansible-playbook site.yml
