#!/usr/bin/env bash
# GitOps pull loop (systemd timer, every 5 min): fast-forward the VM checkout to origin/main and,
# when access/ changed, apply access. Other changes are only pulled; run the full playbook by hand.
set -euo pipefail
REPO=/opt/devops-platform/repo
exec 9>/tmp/devops-platform-sync.lock
flock -n 9 || { echo "another sync is running"; exit 0; }
cd "$REPO"
git fetch -q origin main
old=$(git rev-parse HEAD); new=$(git rev-parse origin/main)
[ "$old" = "$new" ] && exit 0
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "local uncommitted changes, not pulling (old=$old new=$new)"; exit 1
fi
git merge -q --ff-only origin/main || { echo "main has diverged from the VM checkout, fix by hand"; exit 1; }
echo "pulled $old..$new"
git --no-pager log --oneline "$old..$new"
if git diff --name-only "$old" "$new" | grep -q '^access/'; then
  echo "access/ changed: applying"
  cd ansible && ansible-playbook site.yml --tags access 2>&1 | grep -E 'CHANGED|fatal|FAILED|PLAY RECAP|devops-vm  '
fi
