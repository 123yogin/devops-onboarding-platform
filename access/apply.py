#!/usr/bin/env python3
"""Applies access/users.yaml to Jenkins, SonarQube and Nexus. Idempotent: prints CHANGED lines only when
something was really changed. Run by Ansible (role access) as root, because it reads data/secrets.

Per user it keeps (in data/secrets/users/): <login>.password (initial password, shared by the three tools)
and <login>.jbcrypt (Jenkins hash, so the generated Jenkins config is stable between runs).
System accounts (admin, jenkins, prometheus) are never touched."""
import base64, http.cookiejar, json, os, secrets, sys, urllib.error, urllib.parse, urllib.request
import bcrypt, yaml

ROOT = os.environ.get("PLATFORM_ROOT", "/opt/devops-platform")
SECRETS = f"{ROOT}/data/secrets"
USERS_DIR = f"{SECRETS}/users"
STATE = f"{ROOT}/data/access-state.json"
CASC_OUT = f"{ROOT}/data/jenkins_casc_generated/security.yaml"
JENKINS, SONAR, NEXUS = "http://127.0.0.1:8080", "http://127.0.0.1:9000", "http://127.0.0.1:8081"
SYSTEM = {"admin", "jenkins", "prometheus", "anonymous", "portal"}
PORTAL_PERMS = ["Overall/Read", "Job/Read", "Job/Build", "Job/Cancel", "View/Read"]  # the deploy portal's own login

JENKINS_PERMS = {
    "viewer": ["Overall/Read", "Job/Read", "View/Read"],
    "developer": ["Overall/Read", "Job/Read", "Job/Build", "Job/Cancel", "Job/Workspace", "Run/Replay", "View/Read"],
    "admin": ["Overall/Administer"],
}
NEXUS_ROLES = {
    "dp-viewer": ["nx-repository-view-*-*-browse", "nx-repository-view-*-*-read", "nx-search-read"],
    "dp-developer": ["nx-repository-view-*-*-*", "nx-search-read", "nx-component-upload"],
}
NEXUS_ROLE_FOR = {"viewer": ["dp-viewer"], "developer": ["dp-developer"], "admin": ["nx-admin"]}
changes = []


def changed(msg):
    changes.append(msg)
    print(f"CHANGED {msg}")


def read(path):
    with open(path) as f:
        return f.read().strip()


def env_value(path, key):
    for line in open(path):
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip()


class Api:
    def __init__(self, base, user, pw):
        self.base, self.auth = base, "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.extra = {}

    def call(self, method, path, data=None, json_body=None, ok=(200, 201, 204), raw=None):
        headers = {"Authorization": self.auth, **self.extra}
        body = None
        if json_body is not None:
            body, headers["Content-Type"] = json.dumps(json_body).encode(), "application/json"
        elif data is not None:
            body, headers["Content-Type"] = urllib.parse.urlencode(data).encode(), "application/x-www-form-urlencoded"
        elif raw is not None:
            body, headers["Content-Type"] = raw.encode(), "text/plain"
        req = urllib.request.Request(self.base + path, data=body, method=method, headers=headers)
        try:
            with self.opener.open(req, timeout=30) as r:
                text = r.read().decode() or "null"
                return r.status, (json.loads(text) if text[:1] in "[{n" else text)
        except urllib.error.HTTPError as e:
            if e.code in ok:
                return e.code, None
            raise SystemExit(f"{method} {self.base}{path} -> HTTP {e.code}: {e.read()[:300]!r}")


# ---------- users, passwords ----------
def load_users():
    with open(f"{ROOT}/repo/access/users.yaml") as f:
        users = (yaml.safe_load(f) or {}).get("users") or []
    return {u["login"]: u for u in users}


def ensure_password(login):
    os.makedirs(USERS_DIR, mode=0o700, exist_ok=True)
    pw_file, hash_file = f"{USERS_DIR}/{login}.password", f"{USERS_DIR}/{login}.jbcrypt"
    if not os.path.exists(pw_file):
        with open(os.open(pw_file, os.O_WRONLY | os.O_CREAT, 0o600), "w") as f:
            f.write(secrets.token_hex(12) + "Aa1!")  # SonarQube wants upper, lower, digit and symbol
        changed(f"password created for {login} (in {pw_file})")
    pw = read(pw_file)
    if not os.path.exists(hash_file):
        h = bcrypt.hashpw(pw.encode(), bcrypt.gensalt(10)).decode().replace("$2b$", "$2a$", 1)
        with open(os.open(hash_file, os.O_WRONLY | os.O_CREAT, 0o600), "w") as f:
            f.write(h)
    return pw, read(hash_file)


# ---------- Jenkins ----------
def jenkins_config(users, hashes):
    realm_users = [{"id": "admin", "password": "${jenkins_admin_password}"}]
    entries = [{"user": {"name": "admin", "permissions": ["Overall/Administer"]}}]
    realm_users.append({"id": "portal", "name": "Deploy portal (service account)", "password": "#jbcrypt:" + hashes["portal"]})
    entries.append({"user": {"name": "portal", "permissions": PORTAL_PERMS}})
    for login, u in sorted(users.items()):
        realm_users.append({"id": login, "name": u["name"], "password": "#jbcrypt:" + hashes[login],
                            "properties": [{"mailer": {"emailAddress": u["email"]}}]})
        entries.append({"user": {"name": login, "permissions": JENKINS_PERMS[u["role"]]}})
    return ("# Generated by access/apply.py from access/users.yaml - do not edit.\n" +
            yaml.safe_dump({"jenkins": {"securityRealm": {"local": {"allowsSignup": False, "users": realm_users}},
                                        "authorizationStrategy": {"globalMatrix": {"entries": entries}}}},
                           sort_keys=False))


def jenkins_apply(users, hashes, removed):
    text = jenkins_config(users, hashes)
    old = read(CASC_OUT) if os.path.exists(CASC_OUT) else None
    os.makedirs(os.path.dirname(CASC_OUT), exist_ok=True)
    os.chown(os.path.dirname(CASC_OUT), 1000, 1000)
    if old != text.strip():
        with open(CASC_OUT + ".tmp", "w") as f:
            f.write(text)
        os.chown(CASC_OUT + ".tmp", 1000, 1000); os.chmod(CASC_OUT + ".tmp", 0o400)
        os.replace(CASC_OUT + ".tmp", CASC_OUT)
        changed("Jenkins security config rendered")
    if not os.path.exists(f"{SECRETS}/jenkins_admin_password"):
        print("Jenkins is not installed yet; it will read the config when it starts")
        return
    api = Api(JENKINS, "admin", read(f"{SECRETS}/jenkins_admin_password"))
    try:
        _, crumb = api.call("GET", "/crumbIssuer/api/json")
    except (urllib.error.URLError, ConnectionError, SystemExit) as e:
        print(f"Jenkins not reachable yet ({e}); it will read the config when it starts")
        return
    api.extra = {crumb["crumbRequestField"]: crumb["crumb"]}
    if old != text.strip() and old is not None:
        api.call("POST", "/configuration-as-code/reload")
        changed("Jenkins config reloaded")
    for login in removed:
        code, _ = api.call("GET", f"/user/{login}/api/json", ok=(404,))
        if code == 200:
            api.call("POST", f"/user/{login}/doDelete")
            changed(f"Jenkins user {login} deleted")


# ---------- SonarQube ----------
def sonar_apply(users, pws, removed):
    api = Api(SONAR, "admin", read(f"{SECRETS}/sonar_admin_password"))

    def exists(login):
        _, r = api.call("GET", "/api/users/search?" + urllib.parse.urlencode({"q": login}))
        return any(x["login"] == login for x in r["users"])

    def in_admins(login):
        _, r = api.call("GET", "/api/user_groups/users?" + urllib.parse.urlencode(
            {"name": "sonar-administrators", "q": login, "ps": 50}))
        return any(x["login"] == login for x in r.get("users", []))

    for login, u in sorted(users.items()):
        if not exists(login):
            api.call("POST", "/api/users/create", data={"login": login, "name": u["name"], "email": u["email"],
                                                         "password": pws[login], "local": "true"})
            changed(f"SonarQube user {login} created")
        want_admin, is_admin = u["role"] == "admin", in_admins(login)
        if want_admin and not is_admin:
            api.call("POST", "/api/user_groups/add_user", data={"name": "sonar-administrators", "login": login})
            changed(f"SonarQube {login} added to sonar-administrators")
        if is_admin and not want_admin:
            api.call("POST", "/api/user_groups/remove_user", data={"name": "sonar-administrators", "login": login})
            changed(f"SonarQube {login} removed from sonar-administrators")
    for login in removed:
        if exists(login):
            api.call("POST", "/api/users/deactivate", data={"login": login})
            changed(f"SonarQube user {login} deactivated")


# ---------- Nexus ----------
def nexus_apply(users, pws, removed):
    api = Api(NEXUS, "admin", read(f"{SECRETS}/nexus_admin_password"))
    for rid, privs in NEXUS_ROLES.items():
        code, _ = api.call("GET", f"/service/rest/v1/security/roles/{rid}", ok=(404,))
        if code == 404:
            api.call("POST", "/service/rest/v1/security/roles",
                     json_body={"id": rid, "name": rid, "description": "devops-platform access role",
                                "privileges": privs, "roles": []})
            changed(f"Nexus role {rid} created")
    _, all_users = api.call("GET", "/service/rest/v1/security/users")
    current = {x["userId"]: x for x in all_users}
    for login, u in sorted(users.items()):
        first, _, last = u["name"].partition(" ")
        want = {"userId": login, "firstName": first, "lastName": last or "-", "emailAddress": u["email"],
                "source": "default", "status": "active", "readOnly": False,
                "roles": NEXUS_ROLE_FOR[u["role"]], "externalRoles": []}
        if login not in current:
            api.call("POST", "/service/rest/v1/security/users", json_body={**want, "password": pws[login]})
            changed(f"Nexus user {login} created")
        else:
            have = current[login]
            if sorted(have.get("roles", [])) != sorted(want["roles"]) or have.get("emailAddress") != want["emailAddress"] \
                    or have.get("status") != "active":
                api.call("PUT", f"/service/rest/v1/security/users/{login}", json_body=want)
                changed(f"Nexus user {login} updated")
    for login in removed:
        if login in current:
            api.call("DELETE", f"/service/rest/v1/security/users/{login}")
            changed(f"Nexus user {login} deleted")


def main():
    users = load_users()
    bad = set(users) & SYSTEM
    if bad:
        raise SystemExit(f"refusing to manage system accounts: {sorted(bad)}")
    state = json.load(open(STATE)) if os.path.exists(STATE) else {"managed": []}
    removed = sorted(set(state["managed"]) - set(users) - SYSTEM)
    pws, hashes = {}, {}
    for login in users:
        pws[login], hashes[login] = ensure_password(login)
    _, hashes["portal"] = ensure_password("portal")
    nexus_apply(users, pws, removed)
    sonar_apply(users, pws, removed)
    jenkins_apply(users, hashes, removed)
    for login in removed:
        for ext in ("password", "jbcrypt"):
            p = f"{USERS_DIR}/{login}.{ext}"
            if os.path.exists(p):
                os.remove(p)
        changed(f"{login} removed everywhere")
    new_state = {"managed": sorted(users)}
    if new_state != state:
        with open(STATE, "w") as f:
            json.dump(new_state, f, indent=1)
    print(f"done: {len(users)} managed user(s), {len(changes)} change(s)")


if __name__ == "__main__":
    main()
