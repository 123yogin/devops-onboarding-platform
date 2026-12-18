#!/usr/bin/env bash
# One-command install of the whole demo on a fresh Ubuntu 22.04/24.04 machine (arm64 or amd64).
# Needs: sudo, about 8 GB free memory, 20 GB free disk, internet. Safe to run again.
#   curl -fsSL https://raw.githubusercontent.com/123yogin/devops-onboarding-platform/main/install.sh | bash
set -euo pipefail
REPO_URL=${REPO_URL:-https://github.com/123yogin/devops-onboarding-platform.git}
ROOT=${PLATFORM_ROOT:-/opt/devops-platform}
say() { printf '\n== %s\n' "$*"; }

[ "$(id -u)" -ne 0 ] || { echo "run as a normal user with sudo, not as root"; exit 1; }
. /etc/os-release; [ "${ID:-}" = ubuntu ] || { echo "Ubuntu only (found ${ID:-unknown})"; exit 1; }
mem=$(awk '/MemAvailable/{print int($2/1024/1024)}' /proc/meminfo)
[ "$mem" -ge 6 ] || echo "warning: only ${mem} GB memory available; SonarQube, Nexus and Jenkins need about 6 GB"

say "Base packages and Ansible"
sudo apt-get update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git curl ansible python3-yaml python3-bcrypt python3-docker >/dev/null
ansible-galaxy collection list 2>/dev/null | grep -q community.docker || ansible-galaxy collection install community.docker

if ! command -v k3s >/dev/null; then
  say "Kubernetes (k3s, single node)"
  curl -sfL https://get.k3s.io | sudo sh -s - --write-kubeconfig-mode 600
fi
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
sudo k3s kubectl wait --for=condition=Ready node --all --timeout=180s

if ! command -v helm >/dev/null; then
  say "Helm"
  curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | sudo bash
fi
if ! sudo KUBECONFIG=$KUBECONFIG helm status kps -n monitoring >/dev/null 2>&1; then
  say "Prometheus and Grafana (kube-prometheus-stack, release kps)"
  sudo KUBECONFIG=$KUBECONFIG helm repo add prometheus-community https://prometheus-community.github.io/helm-charts >/dev/null
  sudo KUBECONFIG=$KUBECONFIG helm repo update >/dev/null
  sudo KUBECONFIG=$KUBECONFIG helm install kps prometheus-community/kube-prometheus-stack -n monitoring --create-namespace \
    --set alertmanager.enabled=false --set prometheus.prometheusSpec.retention=2d \
    --set prometheus.prometheusSpec.resources.requests.memory=400Mi --wait --timeout 10m
fi

say "Project code in $ROOT/repo"
sudo mkdir -p "$ROOT" && sudo chown "$USER" "$ROOT"
if [ -d "$ROOT/repo/.git" ]; then git -C "$ROOT/repo" pull -q --ff-only || true; else git clone -q "$REPO_URL" "$ROOT/repo"; fi

say "Platform (SonarQube, Nexus, Jenkins, access, monitoring, portal): first run takes about 15 minutes"
cd "$ROOT/repo/ansible"
ansible-playbook site.yml -e nexus_accept_eula=true

cat <<DONE

Done. Everything listens on this machine only (127.0.0.1):
  Deploy portal  http://127.0.0.1:8090     Jenkins    http://127.0.0.1:8080
  SonarQube      http://127.0.0.1:9000     Nexus      http://127.0.0.1:8081
From your laptop:  ssh -N -L 8090:127.0.0.1:8090 -L 8080:127.0.0.1:8080 <this-machine>   then open http://localhost:8090
Portal login:      demo-dev, password:  sudo cat $ROOT/data/secrets/users/demo-dev.password
Admin passwords:   sudo ls $ROOT/data/secrets/
Try it:            sign in, "Deploy an app", keep the pre-filled sample (samples/hello-web), press Deploy.
Remove it all:     $ROOT/repo/uninstall.sh
DONE
