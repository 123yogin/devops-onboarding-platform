#!/usr/bin/env python3
"""Checks apps/<name>/app.yaml. Used by the PR check and by the Jenkins pipeline.
Usage: validate_app.py apps/<name>/app.yaml [--users access/users.yaml]"""
import os, re, sys, yaml

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,28}[a-z0-9]$")
CPU_RE, MEM_RE = re.compile(r"^\d+m$|^[0-9.]+$"), re.compile(r"^\d+(Mi|Gi)$")
ENV_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
REQUIRED = {"name", "team", "owner", "port", "replicas", "health_path"}
OPTIONAL = {"metrics_path", "resources", "env"}
SECRETISH = re.compile(r"(PASS|SECRET|TOKEN|KEY)", re.I)


def check(path, users_file):
    errors = []
    with open(path) as f:
        a = yaml.safe_load(f) or {}
    folder = os.path.basename(os.path.dirname(os.path.abspath(path)))
    missing, extra = REQUIRED - a.keys(), a.keys() - REQUIRED - OPTIONAL
    if missing: errors.append(f"missing fields {sorted(missing)}")
    if extra: errors.append(f"unknown fields {sorted(extra)}")
    name = str(a.get("name", ""))
    if not NAME_RE.match(name): errors.append("name: 3-30 chars, a-z 0-9 -, start with a letter")
    if name != folder: errors.append(f"name '{name}' must match the folder '{folder}'")
    if not isinstance(a.get("port"), int) or not 1024 <= a["port"] <= 65535: errors.append("port: number 1024-65535")
    if not isinstance(a.get("replicas"), int) or not 1 <= a["replicas"] <= 3: errors.append("replicas: 1-3")
    for key in ("health_path", "metrics_path"):
        if key in a and not str(a[key]).startswith("/"): errors.append(f"{key} must start with /")
    res = a.get("resources") or {}
    if "cpu" in res and not CPU_RE.match(str(res["cpu"])): errors.append("resources.cpu like 50m")
    if "memory" in res and not MEM_RE.match(str(res["memory"])): errors.append("resources.memory like 64Mi")
    for k, v in (a.get("env") or {}).items():
        if not ENV_RE.match(str(k)): errors.append(f"env {k}: use UPPER_SNAKE_CASE")
        if SECRETISH.search(str(k)): errors.append(f"env {k}: no secrets in git (use a Kubernetes secret)")
    if users_file and os.path.exists(users_file):
        with open(users_file) as f:
            logins = {u["login"] for u in (yaml.safe_load(f) or {}).get("users") or []}
        if a.get("owner") not in logins: errors.append(f"owner '{a.get('owner')}' is not in {users_file}")
    return a, errors


def main(argv):
    users = "access/users.yaml"
    if "--users" in argv:
        i = argv.index("--users"); users = argv[i + 1]; del argv[i:i + 2]
    rc = 0
    for path in argv:
        _, errors = check(path, users)
        for e in errors: print(f"ERROR {path}: {e}")
        if errors: rc = 1
        else: print(f"OK {path}")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
