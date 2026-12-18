#!/usr/bin/env python3
"""Checks access/users.yaml. Used by the PR check and by Ansible before applying.
Usage: validate.py [users.yaml] [--base old-users.yaml]   (--base prints what the PR changes)"""
import re, sys, yaml

ROLES = {"viewer", "developer", "admin"}
RESERVED = {"admin", "jenkins", "prometheus", "anonymous", "system", "root", "sonar", "nexus", "portal"}
LOGIN_RE = re.compile(r"^[a-z][a-z0-9-]{2,31}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", re.I)
FIELDS = {"login", "name", "email", "role", "reason"}


def load(path):
    with open(path) as f:
        data = yaml.safe_load(f) or {}
    return data.get("users") or []


def check(users):
    errors, seen = [], set()
    if not isinstance(users, list):
        return ["'users' must be a list"]
    for i, u in enumerate(users, 1):
        where = f"entry {i}"
        if not isinstance(u, dict):
            errors.append(f"{where}: must be a mapping"); continue
        login = u.get("login", "")
        where = f"entry {i} ({login or 'no login'})"
        missing = FIELDS - u.keys()
        extra = u.keys() - FIELDS
        if missing: errors.append(f"{where}: missing {sorted(missing)}")
        if extra: errors.append(f"{where}: unknown fields {sorted(extra)}")
        if not LOGIN_RE.match(str(login)): errors.append(f"{where}: login must be 3-32 chars, a-z 0-9 -, start with a letter")
        if login in RESERVED: errors.append(f"{where}: '{login}' is a reserved system account")
        if login in seen: errors.append(f"{where}: duplicate login")
        seen.add(login)
        if u.get("role") not in ROLES: errors.append(f"{where}: role must be one of {sorted(ROLES)}")
        if not EMAIL_RE.match(str(u.get("email", ""))): errors.append(f"{where}: email looks wrong")
        if len(str(u.get("reason", "")).strip()) < 10: errors.append(f"{where}: give a real reason (10+ chars)")
    admins = [u.get("login") for u in users if isinstance(u, dict) and u.get("role") == "admin"]
    if len(admins) > 3: errors.append(f"too many admins ({len(admins)}): keep it to 3 or fewer")
    return errors


def plan(old, new):
    o = {u["login"]: u["role"] for u in old}
    n = {u["login"]: u["role"] for u in new}
    lines = [f"+ add    {l} ({n[l]})" for l in sorted(n.keys() - o.keys())]
    lines += [f"- remove {l} (was {o[l]})" for l in sorted(o.keys() - n.keys())]
    lines += [f"~ change {l}: {o[l]} -> {n[l]}" for l in sorted(n.keys() & o.keys()) if o[l] != n[l]]
    return lines or ["(no access changes)"]


def main(argv):
    path = "access/users.yaml"; base = None
    args = list(argv)
    if "--base" in args:
        base = args[args.index("--base") + 1]; del args[args.index("--base"):args.index("--base") + 2]
    if args: path = args[0]
    users = load(path)
    errors = check(users)
    for e in errors: print(f"ERROR: {e}")
    if errors: return 1
    print(f"OK: {len(users)} user(s) valid")
    if base:
        try: old = load(base)
        except FileNotFoundError: old = []
        print("Plan:"); [print("  " + l) for l in plan(old, users)]
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
