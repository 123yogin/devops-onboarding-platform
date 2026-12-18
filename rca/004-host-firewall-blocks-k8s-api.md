# RCA-004: Jenkins could not reach the Kubernetes API

| | |
|---|---|
| Severity | SEV-3 (deploy feature blocked) |
| Status | Resolved |
| Area | Network, host firewall |
| Fixed in | db2a751 |

## Summary
On Day 5, the `k8s-smoke` job could not connect to the k3s API (`https://10.200.0.185:6443`) from the
Jenkins container. kubectl on the host worked. The host's iptables `INPUT` chain ends with a catch-all
`REJECT`, and traffic from the Docker network `devops-net` (172.18.0.0/16) was not allowed.

## Impact
- Jenkins could not deploy to Kubernetes; Day 5 was blocked until fixed.
- No other service affected.

## Detection
- `kubectl` inside the container: connection refused / no route to host, while the same call from the
  host succeeded. That difference pointed at the host firewall rather than k3s or the credentials.
- `iptables -S INPUT` showed the final `REJECT` and no rule for 172.18.0.0/16.

## Timeline
1. Kubeconfig for `jenkins-deployer` mounted into Jenkins as a secret.
2. `k8s-smoke` fails at the first API call.
3. Same kubeconfig works from the host: credentials and RBAC are fine.
4. iptables `INPUT` reviewed: pods (10.42.0.0/16) are allowed, Docker bridges are not.
5. Narrow rule proposed and approved by the VM owner; applied live and saved to `/etc/iptables/rules.v4`.
6. `k8s-smoke` passes; deployer is still denied outside dp-apps.

## Root cause
Packets from a Docker container to the host's own IP enter through `INPUT`. The OCI Ubuntu image ships a
default-deny `INPUT` with `REJECT` at the end. The platform's design assumed "same VM = reachable".

5 whys:
1. Why no connection? The host rejected the packets.
2. Why? No `INPUT` rule matched traffic from 172.18.0.0/16 to 6443.
3. Why not? The OCI image is default-deny; only SSH and k3s pod traffic were opened.
4. Why not planned? Network paths between Docker and k3s were not listed in the design.
5. Why found late? There was no connectivity check before the first real job.

## Fix
`ansible/roles/k8s/tasks/main.yml` adds one rule, only port 6443, only from the devops-net subnet
(read from Docker, not hard-coded), inserted before the `REJECT`:
`-A INPUT -s 172.18.0.0/16 -p tcp --dport 6443 -m comment --comment devops-platform-jenkins-to-k8s-api -j ACCEPT`
It is idempotent (`iptables -C` first) and persisted in `rules.v4` so it survives a reboot.

## Prevention
| Action | Status |
|---|---|
| Rule managed by Ansible with a comment tag, so it is findable and removable | Done |
| Changes to a shared host's firewall need the owner's approval (was asked and given) | Done |
| Pre-flight check in the k8s role: a throw-away container on devops-net calls `/readyz` | Open |
| Draw the network paths (Docker <-> k3s <-> Prometheus) in the README | Open |

## Lessons
- "It works from the host" proves the service, not the path. Test from where the client really runs.
- Open the smallest hole: one source subnet, one port, one comment.
