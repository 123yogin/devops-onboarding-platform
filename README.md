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

Run: cd ansible && ansible-playbook site.yml
