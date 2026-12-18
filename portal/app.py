"""Deploy portal: a thin, mostly read-only UI over Jenkins and Kubernetes.
Anyone may look. Deploy, rollback and remove need a login with the developer or admin role."""
import base64, hmac, os, re, secrets, tempfile, time
from functools import wraps

import requests, yaml
from flask import Flask, Response, abort, redirect, render_template, request, session, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

JENKINS = os.environ.get("JENKINS_URL", "http://dp-jenkins:8080")
SONAR = os.environ.get("SONAR_URL", "http://dp-sonarqube:9000")
NEXUS = os.environ.get("NEXUS_URL", "http://dp-nexus:8081")
REPO_DIR = os.environ.get("REPO_DIR", "/repo")
NS = "dp-apps"
PORTAL_LABEL = "devops-portal"
SAMPLE_REPO = "https://github.com/123yogin/devops-onboarding-platform"


def secret(name):
    with open(f"/run/secrets/{name}") as f:
        return f.read().strip()


try:
    PROXY_KEY = secret("portal_proxy_key")
except OSError:
    PROXY_KEY = ""

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.secret_key = secret("portal_session_key")
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "1") == "1",
                  PERMANENT_SESSION_LIFETIME=8 * 3600, MAX_CONTENT_LENGTH=64 * 1024)

# ---------- small TTL cache (public page: never hammer Jenkins or the API server) ----------
_cache = {}


def cached(key, ttl, fn):
    hit = _cache.get(key)
    if hit and hit[0] > time.time():
        return hit[1]
    val = fn()
    _cache[key] = (time.time() + ttl, val)
    if len(_cache) > 500:
        for k in sorted(_cache, key=lambda k: _cache[k][0])[:200]:
            _cache.pop(k, None)
    return val


# ---------- Kubernetes (service account limited to dp-apps) ----------
class Kube:
    def __init__(self):
        cfg = yaml.safe_load(secret("kubeconfig_jenkins"))
        cluster, user = cfg["clusters"][0]["cluster"], cfg["users"][0]["user"]
        self.base = os.environ.get("K8S_API_URL") or cluster["server"]
        ca = tempfile.NamedTemporaryFile(delete=False, suffix=".crt")
        ca.write(base64.b64decode(cluster["certificate-authority-data"])); ca.close()
        self.s = requests.Session()
        self.s.verify = ca.name
        self.s.headers["Authorization"] = "Bearer " + user["token"]

    def get(self, path, **kw):
        r = self.s.get(self.base + path, timeout=8, **kw)
        r.raise_for_status()
        return r.json()


kube = Kube()


def k_apps():
    def load():
        out = []
        for d in kube.get(f"/apis/apps/v1/namespaces/{NS}/deployments").get("items", []):
            m, sp, stt = d["metadata"], d["spec"], d.get("status", {})
            labels, ann = m.get("labels", {}), m.get("annotations", {})
            if "app" not in labels:
                continue
            c = sp["template"]["spec"]["containers"][0]
            want, ready = sp.get("replicas", 1), stt.get("readyReplicas", 0)
            out.append({
                "name": m["name"], "owner": ann.get("devops-platform/owner", "-"), "team": labels.get("team", "-"),
                "via": "portal" if labels.get("app.kubernetes.io/managed-by") == PORTAL_LABEL else "pull request",
                "image": c["image"], "version": c["image"].rsplit(":", 1)[-1], "want": want, "ready": ready,
                "healthy": ready >= want and want > 0, "port": (c.get("ports") or [{}])[0].get("containerPort"),
                "health": ((c.get("readinessProbe") or {}).get("httpGet") or {}).get("path", "/"),
                "repo": ann.get("devops-platform/repo"), "branch": ann.get("devops-platform/branch"),
                "dir": ann.get("devops-platform/dir"), "revision": ann.get("deployment.kubernetes.io/revision"),
                "sec": sp["template"]["spec"].get("securityContext", {}), "csec": c.get("securityContext", {}),
                "limits": (c.get("resources") or {}).get("limits", {}),
            })
        return sorted(out, key=lambda a: a["name"])
    return cached("apps", 5, load)


def k_versions(name):
    def load():
        rs = kube.get(f"/apis/apps/v1/namespaces/{NS}/replicasets", params={"labelSelector": f"app={name}"})
        out = []
        for r in rs.get("items", []):
            ann = r["metadata"].get("annotations", {})
            img = r["spec"]["template"]["spec"]["containers"][0]["image"]
            out.append({"revision": int(ann.get("deployment.kubernetes.io/revision", 0)),
                        "version": img.rsplit(":", 1)[-1], "cause": ann.get("kubernetes.io/change-cause", ""),
                        "live": r.get("status", {}).get("replicas", 0) > 0})
        return sorted(out, key=lambda v: -v["revision"])
    return cached(f"versions:{name}", 5, load)


def k_quota():
    def load():
        items = kube.get(f"/api/v1/namespaces/{NS}/resourcequotas").get("items", [])
        if not items:
            return []
        hard, used = items[0]["status"].get("hard", {}), items[0]["status"].get("used", {})

        def num(v):
            m = re.match(r"^([0-9.]+)(m|Mi|Gi|Ki)?$", str(v))
            if not m:
                return 0.0
            return float(m.group(1)) * {"m": 0.001, "Ki": 1 / 1024, "Mi": 1, "Gi": 1024, None: 1}[m.group(2)]
        rows = []
        for key, label in (("pods", "Pods"), ("limits.cpu", "CPU limits"), ("limits.memory", "Memory limits"),
                           ("requests.cpu", "CPU requests"), ("requests.memory", "Memory requests")):
            if key in hard:
                h, u = num(hard[key]), num(used.get(key, 0))
                rows.append({"label": label, "used": used.get(key, "0"), "hard": hard[key],
                             "pct": 0 if not h else max(1, min(100, round(100 * u / h, 1)))})
        return rows
    return cached("quota", 10, load)


# ---------- Jenkins (service account "portal": read + build only) ----------
class Jenkins:
    def __init__(self):
        self.s = requests.Session()
        self.s.auth = ("portal", secret("portal_jenkins_password"))

    def get(self, path, text=False, **kw):
        r = self.s.get(JENKINS + path, timeout=10, **kw)
        r.raise_for_status()
        return r.text if text else r.json()

    def build(self, params):
        c = self.get("/crumbIssuer/api/json")
        r = self.s.post(JENKINS + "/job/portal-app/buildWithParameters", data=params,
                        headers={c["crumbRequestField"]: c["crumb"]}, timeout=10, allow_redirects=False)
        r.raise_for_status()
        queue = r.headers.get("Location", "")
        for _ in range(20):  # wait a little for the build number
            time.sleep(1)
            try:
                item = self.s.get(queue + "api/json", timeout=5).json()
            except Exception:
                continue
            if item.get("executable"):
                return item["executable"]["number"]
        return None


jenkins = Jenkins()
JOB_RE = re.compile(r"^(portal-app|app-[a-z][a-z0-9-]{1,28}[a-z0-9])$")
TREE = "builds[number,result,building,timestamp,duration,actions[parameters[name,value]]]{0,40}"


def j_jobs():
    def load():
        names = [j["name"] for j in jenkins.get("/api/json?tree=jobs[name]")["jobs"]]
        return [n for n in names if JOB_RE.match(n)]
    return cached("jobs", 30, load)


def outcome(b, params):
    if b["building"]:
        return ("run", "Running")
    r = b.get("result")
    action = params.get("ACTION", "deploy")
    if r == "SUCCESS":
        return ("ok", {"deploy": "Deployed", "rollback": "Rolled back to older version", "remove": "Removed"}[action])
    if r == "ABORTED":
        return ("neu", "Aborted")
    return ("bad", "Failed")


def j_builds():
    def load():
        out = []
        for job in j_jobs():
            try:
                data = jenkins.get(f"/job/{job}/api/json", params={"tree": TREE})
            except Exception:
                continue
            for b in data.get("builds", []):
                params = {}
                for a in b.get("actions", []):
                    for p in a.get("parameters", []) or []:
                        params[p["name"]] = p.get("value")
                appname = params.get("APP") if job == "portal-app" else job[4:]
                kind, label = outcome(b, params)
                out.append({"job": job, "n": b["number"], "app": appname or "-", "kind": kind, "label": label,
                            "action": params.get("ACTION", "deploy"), "ts": b["timestamp"] // 1000,
                            "secs": b["duration"] // 1000, "building": b["building"], "by": params.get("OWNER"),
                            "via": "portal" if job == "portal-app" else "pull request"})
        return sorted(out, key=lambda b: -b["ts"])
    return cached("builds", 5, load)


TS = re.compile(r"^\[\d{4}-\d\d-\d\dT[\d:.]+Z\] ?", re.M)
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def j_build(job, n):
    def load():
        info = jenkins.get(f"/job/{job}/{n}/api/json",
                           params={"tree": "number,result,building,timestamp,duration,displayName,actions[parameters[name,value]]"})
        try:
            stages = jenkins.get(f"/job/{job}/{n}/wfapi/describe").get("stages", [])
        except Exception:
            stages = []
        log = ANSI.sub("", TS.sub("", jenkins.get(f"/job/{job}/{n}/consoleText", text=True)))
        params = {p["name"]: p.get("value") for a in info.get("actions", []) for p in (a.get("parameters") or [])}
        facts = {}
        m = re.search(r"QUALITY GATE STATUS: (\w+)", log)
        if m:
            facts["gate"] = m.group(1)
        m = re.findall(r"Total: (\d+) \(HIGH: (\d+), CRITICAL: (\d+)\)", log)
        if m:
            facts["high"], facts["critical"] = sum(int(x[1]) for x in m[:1]), sum(int(x[2]) for x in m[:1])
        elif "Image scan" in log and re.search(r"│\s+0\s+│", log):
            facts["high"], facts["critical"] = 0, 0
        if "live version of" in log and "not touched" in log:
            facts["note"] = "Stopped before the deploy step. The live version was not touched."
        elif re.search(r"^rolling back ", log, re.M):
            facts["note"] = "The new version did not become healthy. The platform rolled back by itself."
        keep = [l for l in log.splitlines() if l.strip() and not l.startswith("[Pipeline]")]
        return {"info": info, "params": params, "facts": facts, "log": "\n".join(keep[-160:]),
                "stages": [{"name": s["name"], "status": s["status"], "secs": s.get("durationMillis", 0) // 1000}
                           for s in stages if not s["name"].startswith("Declarative")]}
    probe = cached(f"build:{job}:{n}", 4, load)
    if not probe["info"]["building"]:
        _cache[f"build:{job}:{n}"] = (time.time() + 3600, probe)  # finished builds never change
    return probe


# ---------- repo files (mounted read only) ----------
def users():
    def load():
        with open(f"{REPO_DIR}/access/users.yaml") as f:
            return (yaml.safe_load(f) or {}).get("users") or []
    return cached("users", 30, load)


def incidents():
    def load():
        rows = []
        with open(f"{REPO_DIR}/rca/README.md") as f:
            for line in f:
                m = re.match(r"\| \[(\d+)\]\(([^)]+)\) \| (.+?) \| (.+?) \| (.+?) \| (.+?) \|", line)
                if m:
                    rows.append({"id": m.group(1), "file": m.group(2), "title": m.group(3), "sev": m.group(4),
                                 "area": m.group(5), "fix": m.group(6)})
        return rows
    return cached("incidents", 300, load)


def alert_rules():
    def load():
        with open(f"{REPO_DIR}/monitoring/alerts.yaml") as f:
            doc = yaml.safe_load(f)
        out = []
        for g in doc["spec"]["groups"]:
            for r in g["rules"]:
                if "alert" in r:
                    out.append({"name": r["alert"], "severity": r.get("labels", {}).get("severity", "-"),
                                "summary": r.get("annotations", {}).get("summary", "")})
        return out
    return cached("alerts", 300, load)


def platform():
    def up(url, ok=(200,)):
        try:
            return requests.get(url, timeout=4).status_code in ok
        except Exception:
            return False

    def load():
        k8s = True
        try:
            kube.get(f"/api/v1/namespaces/{NS}/resourcequotas")
        except Exception:
            k8s = False
        return [("Jenkins", up(JENKINS + "/login")), ("SonarQube", up(SONAR + "/api/system/status")),
                ("Nexus registry", up(NEXUS + "/service/rest/v1/status")), ("Kubernetes", k8s)]
    return cached("platform", 15, load)


# ---------- auth ----------
_fails = {}


def client_ip():
    # behind the Pages front door the real visitor address arrives in X-Portal-Client, trusted only with the key
    key = request.headers.get("X-Portal-Key", "")
    if PROXY_KEY and key and hmac.compare_digest(key, PROXY_KEY) and request.headers.get("X-Portal-Client"):
        return request.headers["X-Portal-Client"]
    return request.headers.get("CF-Connecting-IP") or request.remote_addr or "?"


def current():
    login = session.get("login")
    if not login:
        return None
    u = next((u for u in users() if u["login"] == login), None)
    return u  # a user removed from users.yaml loses the session at once


def can_deploy(u):
    return bool(u) and u["role"] in ("developer", "admin")


def need_deployer(f):
    @wraps(f)
    def wrapper(*a, **kw):
        u = current()
        if not u:
            return redirect(url_for("login", next=request.path))
        if not can_deploy(u):
            abort(403)
        if not hmac.compare_digest(request.form.get("csrf", ""), session.get("csrf", "x")):
            abort(400)
        return f(u, *a, **kw)
    return wrapper


@app.context_processor
def inject():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(24)
    u = current()
    return {"me": u, "can_deploy": can_deploy(u), "csrf": session["csrf"], "now": time.time()}


@app.after_request
def headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault("Content-Security-Policy",
                            "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; "
                            "frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
    return resp


@app.template_filter("ago")
def ago(ts):
    d = int(time.time() - ts)
    for size, unit in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if d >= size:
            n = d // size
            return f"{n} {unit}{'s' if n != 1 else ''} ago"
    return "just now"


@app.template_filter("dur")
def dur(s):
    return f"{s // 60} min {s % 60} s" if s >= 60 else f"{s} s"


# ---------- pages ----------
@app.get("/healthz")
def healthz():
    return "ok\n", 200, {"Content-Type": "text/plain"}


@app.get("/")
def home():
    apps, builds = k_apps(), j_builds()
    return render_template("home.html", page="Apps", apps=apps, builds=builds[:8], total=len(builds),
                           blocked=sum(1 for b in builds if b["kind"] == "bad"), platform=platform(),
                           pods=next((q for q in k_quota() if q["label"] == "Pods"), None))


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        ip, now_ = client_ip(), time.time()
        recent = [t for t in _fails.get(ip, []) if now_ - t < 600]
        name, pw = request.form.get("login", "").strip(), request.form.get("password", "")
        if len(recent) >= 5:
            error = "Too many attempts. Wait 10 minutes."
        elif not re.match(r"^[a-z][a-z0-9-]{1,30}$", name) or not pw or len(pw) > 200:
            error = "Login or password is wrong."
        else:
            ok = False
            try:  # the tools are the source of truth for passwords: ask Jenkins
                r = requests.get(JENKINS + "/whoAmI/api/json", auth=(name, pw), timeout=8)
                ok = r.status_code == 200 and r.json().get("authenticated") and r.json().get("name") == name
            except Exception:
                error = "Jenkins did not answer. Try again."
            known = any(u["login"] == name for u in users())
            if ok and known:
                session.clear()
                session["login"], session["csrf"] = name, secrets.token_urlsafe(24)
                session.permanent = True
                nxt = request.args.get("next", "/")
                return redirect(nxt if re.match(r"^/[A-Za-z0-9/_-]*$", nxt) else "/")
            if not error:
                _fails[ip] = recent + [now_]
                error = "Login or password is wrong."
    return render_template("login.html", page="", error=error)


@app.post("/logout")
def logout():
    session.clear()
    return redirect("/")


FIELDS = {"app": r"[a-z][a-z0-9-]{1,28}[a-z0-9]", "branch": r"[A-Za-z0-9._/-]{1,80}",
          "repo": r"https://(github\.com|gitlab\.com|bitbucket\.org)/[A-Za-z0-9._/-]+",
          "subdir": r"[A-Za-z0-9._/-]{1,120}", "port": r"[0-9]{4,5}", "health": r"/[A-Za-z0-9._/-]{0,80}",
          "replicas": r"[1-3]", "team": r"[a-z][a-z0-9-]{1,30}"}
HELP = {"app": "App name: 3 to 30 characters, lower case letters, digits and dashes, starting with a letter.",
        "repo": "Repository: a public https link on github.com, gitlab.com or bitbucket.org.",
        "branch": "Branch: letters, digits, dot, dash, slash.", "subdir": "Folder: a path inside the repo, or a dot.",
        "port": "Port: a number from 1024 to 65535.", "health": "Health path: must start with a slash.",
        "replicas": "Copies: 1, 2 or 3.", "team": "Team: lower case letters, digits and dashes."}


@app.route("/deploy", methods=["GET"])
def deploy_form():
    pre = {"repo": SAMPLE_REPO, "branch": "main", "subdir": "samples/hello-web", "app": "hello-web",
           "port": "8080", "health": "/healthz", "replicas": "1", "team": "portal"}
    src = request.args.get("from")
    if src:
        a = next((a for a in k_apps() if a["name"] == src and a["via"] == "portal"), None)
        if a:
            pre.update(app=a["name"], repo=a["repo"] or "", branch=a["branch"] or "main", subdir=a["dir"] or ".",
                       port=str(a["port"]), health=a["health"], replicas=str(a["want"]), team=a["team"])
    return render_template("deploy.html", page="Deploy an app", v=pre, errors=[])


@app.post("/deploy")
@need_deployer
def deploy_post(u):
    v = {k: request.form.get(k, "").strip() for k in FIELDS}
    v["repo"] = v["repo"].removesuffix(".git").rstrip("/")
    errors = [HELP[k] for k, rx in FIELDS.items() if not re.fullmatch(rx, v[k])]
    if ".." in v["subdir"] or v["subdir"].startswith("/"):
        errors.append(HELP["subdir"])
    if v["port"].isdigit() and not 1024 <= int(v["port"]) <= 65535:
        errors.append(HELP["port"])
    existing = next((a for a in k_apps() if a["name"] == v["app"]), None)
    if existing and existing["via"] != "portal":
        errors.append(f"{v['app']} is managed by pull request. Pick another name.")
    if any(b["building"] and b["job"] == "portal-app" for b in j_builds()):
        errors.append("Another portal deployment is running. Wait until it finishes.")
    if errors:
        return render_template("deploy.html", page="Deploy an app", v=v, errors=sorted(set(errors))), 400
    n = jenkins.build({"ACTION": "deploy", "APP": v["app"], "REPO": v["repo"], "BRANCH": v["branch"],
                       "SUBDIR": v["subdir"], "PORT": v["port"], "HEALTH": v["health"], "REPLICAS": v["replicas"],
                       "OWNER": u["login"], "TEAM": v["team"]})
    _cache.pop("builds", None)
    return redirect(url_for("build", job="portal-app", n=n) if n else url_for("deployments"))


def portal_app_or_404(name):
    a = next((a for a in k_apps() if a["name"] == name), None)
    if not a:
        abort(404)
    return a


@app.post("/apps/<name>/rollback")
@need_deployer
def rollback(u, name):
    a = portal_app_or_404(name)
    rev = request.form.get("revision", "")
    if a["via"] != "portal" or not re.fullmatch(r"[0-9]{1,6}", rev):
        abort(400)
    if not any(str(v["revision"]) == rev and not v["live"] for v in k_versions(name)):
        abort(400)
    n = jenkins.build({"ACTION": "rollback", "APP": name, "REVISION": rev, "OWNER": u["login"]})
    _cache.pop("builds", None)
    return redirect(url_for("build", job="portal-app", n=n) if n else url_for("deployments"))


@app.post("/apps/<name>/remove")
@need_deployer
def remove(u, name):
    a = portal_app_or_404(name)
    if a["via"] != "portal" or request.form.get("confirm", "") != name:
        abort(400)
    n = jenkins.build({"ACTION": "remove", "APP": name, "OWNER": u["login"]})
    _cache.pop("builds", None)
    return redirect(url_for("build", job="portal-app", n=n) if n else url_for("deployments"))


@app.get("/apps/<name>")
def app_detail(name):
    if not re.fullmatch(FIELDS["app"], name):
        abort(404)
    a = portal_app_or_404(name)
    return render_template("app.html", page="Apps", a=a, versions=k_versions(name),
                           builds=[b for b in j_builds() if b["app"] == name][:8])


@app.get("/deployments")
def deployments():
    builds = j_builds()
    counts = {k: sum(1 for b in builds if b["kind"] == k) for k in ("ok", "bad", "neu", "run")}
    return render_template("deployments.html", page="Deployments", builds=builds, counts=counts)


@app.get("/deployments/<job>/<int:n>")
def build(job, n):
    if not JOB_RE.match(job):
        abort(404)
    try:
        b = j_build(job, n)
    except requests.HTTPError:
        abort(404)
    appname = b["params"].get("APP") if job == "portal-app" else job[4:]
    return render_template("build.html", page="Deployments", job=job, n=n, b=b, appname=appname,
                           out=outcome(b["info"], b["params"]),
                           exists=any(a["name"] == appname for a in k_apps()))


@app.get("/security")
def security():
    rows = []
    for b in j_builds():
        if b["action"] != "deploy" or b["building"] or len(rows) >= 12:
            continue
        try:
            f = j_build(b["job"], b["n"])["facts"]
        except Exception:
            continue
        if "gate" in f or "high" in f:
            rows.append({**b, **f})
    return render_template("security.html", page="Security", rows=rows)


@app.get("/monitoring")
def monitoring():
    return render_template("monitoring.html", page="Monitoring", platform=platform(), quota=k_quota(),
                           rules=alert_rules(), apps=k_apps())


@app.get("/access")
def access():
    return render_template("access.html", page="Access", people=users())


@app.get("/incidents")
def incidents_page():
    return render_template("incidents.html", page="Incidents", rows=incidents())


# ---------- open a deployed app (GET only, through the API server proxy, sandboxed) ----------
@app.get("/open/<name>/", defaults={"path": ""})
@app.get("/open/<name>/<path:path>")
def open_app(name, path):
    if not re.fullmatch(FIELDS["app"], name) or not re.fullmatch(r"[A-Za-z0-9._/-]{0,200}", path) or ".." in path:
        abort(404)
    a = portal_app_or_404(name)
    try:
        r = kube.s.get(f"{kube.base}/api/v1/namespaces/{NS}/services/{name}:{a['port']}/proxy/{path}",
                       timeout=8, stream=True)
    except Exception:
        abort(502)
    body = r.raw.read(2 * 1024 * 1024, decode_content=True)
    resp = Response(body, status=r.status_code if r.status_code < 500 else 502)
    resp.headers["Content-Type"] = r.headers.get("Content-Type", "text/plain").split(",")[0]
    # the app's page must not act as the portal: no scripts, unique origin
    resp.headers["Content-Security-Policy"] = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:"
    return resp


@app.errorhandler(404)
def not_found(e):
    return render_template("error.html", page="", title="Not found", text="That page does not exist."), 404


@app.errorhandler(403)
def forbidden(e):
    return render_template("error.html", page="", title="Not allowed",
                           text="Your role can look, but not change. Ask for the developer role by pull request."), 403


@app.errorhandler(Exception)
def crash(e):
    if hasattr(e, "code") and isinstance(getattr(e, "code"), int) and e.code < 500:
        return e
    app.logger.exception("unhandled")
    return render_template("error.html", page="", title="Something went wrong",
                           text="The portal could not reach Jenkins or Kubernetes. Try again in a moment."), 502
