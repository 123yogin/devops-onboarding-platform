#!/usr/bin/env bash
# Removes everything this project created on the machine. Leaves Docker, k3s, Helm and Prometheus/Grafana alone.
#   ./uninstall.sh            keeps the data folder (passwords, Jenkins history, images)
#   ./uninstall.sh --purge    also deletes the data folder and the code checkout: cannot be undone
set -uo pipefail
ROOT=${PLATFORM_ROOT:-/opt/devops-platform}
PURGE=${1:-}
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
say() { printf '== %s\n' "$*"; }

say "GitOps timer"
sudo systemctl disable --now devops-platform-sync.timer 2>/dev/null
sudo rm -f /etc/systemd/system/devops-platform-sync.timer /etc/systemd/system/devops-platform-sync.service

say "Containers (portal, Jenkins, SonarQube, Nexus)"
for c in $(sudo docker ps -aq --filter label=project=devops-onboarding-platform); do sudo docker rm -f "$c" >/dev/null; done
sudo docker network rm devops-net >/dev/null 2>&1
sudo docker images --format '{{.Repository}}:{{.Tag}}' | grep '^devops-platform/' | xargs -r sudo docker rmi >/dev/null 2>&1

say "Kubernetes namespaces dp-apps and dp-platform"
sudo -E kubectl delete namespace dp-apps dp-platform --ignore-not-found --timeout=180s
sudo -E kubectl delete prometheusrule,scrapeconfig,servicemonitor,configmap -A -l project=devops-onboarding-platform --ignore-not-found 2>/dev/null

say "Firewall rule and resource slice"
while sudo iptables -S INPUT | grep -q devops-platform-jenkins-to-k8s-api; do
  rule=$(sudo iptables -S INPUT | grep devops-platform-jenkins-to-k8s-api | head -1 | sed 's/^-A INPUT //')
  eval "sudo iptables -D INPUT $rule" || break
done
[ -f /etc/iptables/rules.v4 ] && sudo sed -i '/devops-platform-jenkins-to-k8s-api/d' /etc/iptables/rules.v4
sudo rm -f /etc/systemd/system/devops-platform.slice
sudo systemctl daemon-reload

if [ "$PURGE" = "--purge" ]; then
  say "Data and code in $ROOT"
  sudo rm -rf "$ROOT"
else
  say "Kept $ROOT (data and code). Run again with --purge to delete it."
fi
say "Done"
