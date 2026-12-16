# devops-onboarding-platform

Self-service app onboarding platform: Ansible, Jenkins, SonarQube, Nexus, Docker, Kubernetes, Prometheus/Grafana.

Work in progress (week 1).

## Where it runs
- Shares one VM with other workloads, so it lives in its own space:
  - code: /opt/devops-platform/repo, data: /opt/devops-platform/data
  - every container runs in the systemd slice devops-platform.slice (MemoryMax 7G, 2 CPUs), set with cgroup_parent in compose
  - ports bind to 127.0.0.1 only; UIs are opened through an SSH tunnel
