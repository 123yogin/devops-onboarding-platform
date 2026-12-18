#!/usr/bin/env python3
"""Turns apps/<name>/app.yaml into Kubernetes objects for namespace dp-apps.
Usage: render.py apps/<name>/app.yaml --image REGISTRY/apps/<name>:<tag>  > rendered.yaml"""
import sys, yaml


def render(a, image, managed_by="devops-platform", source=None):
    name, port = a["name"], a["port"]
    labels = {"app": name, "team": a["team"], "app.kubernetes.io/managed-by": managed_by}
    res = a.get("resources") or {}
    cpu, mem = str(res.get("cpu", "50m")), str(res.get("memory", "64Mi"))
    env = [{"name": "PORT", "value": str(port)}] + [{"name": k, "value": str(v)} for k, v in (a.get("env") or {}).items()]
    probe = {"httpGet": {"path": a["health_path"], "port": "http"}, "periodSeconds": 10}
    pod_annotations = {"devops-platform/owner": a["owner"]}
    deployment = {
        "apiVersion": "apps/v1", "kind": "Deployment",
        "metadata": {"name": name, "namespace": "dp-apps", "labels": labels,
                     "annotations": {"devops-platform/owner": a["owner"], **(source or {})}},
        "spec": {
            "replicas": a["replicas"], "revisionHistoryLimit": 5,
            "selector": {"matchLabels": {"app": name}},
            "strategy": {"type": "RollingUpdate", "rollingUpdate": {"maxUnavailable": 0, "maxSurge": 1}},
            "template": {
                "metadata": {"labels": labels, "annotations": pod_annotations},
                "spec": {
                    "automountServiceAccountToken": False,
                    "imagePullSecrets": [{"name": "nexus-pull"}],
                    "securityContext": {"runAsNonRoot": True, "runAsUser": 65532, "runAsGroup": 65532,
                                        "seccompProfile": {"type": "RuntimeDefault"}},  # numeric: kubelet can verify non-root
                    "containers": [{
                        "name": name, "image": image, "imagePullPolicy": "IfNotPresent",
                        "ports": [{"name": "http", "containerPort": port}],
                        "env": env,
                        "readinessProbe": {**probe, "initialDelaySeconds": 2},
                        "livenessProbe": {**probe, "initialDelaySeconds": 10, "failureThreshold": 3},
                        "resources": {"requests": {"cpu": cpu, "memory": mem},
                                      "limits": {"cpu": "250m", "memory": mem if mem.endswith("Gi") else f"{int(mem[:-2]) * 2}Mi"}},
                        "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True,
                                            "capabilities": {"drop": ["ALL"]}},
                    }],
                },
            },
        },
    }
    service = {"apiVersion": "v1", "kind": "Service",
               "metadata": {"name": name, "namespace": "dp-apps", "labels": labels},
               "spec": {"selector": {"app": name}, "ports": [{"name": "http", "port": port, "targetPort": "http"}]}}
    docs = [deployment, service]
    if a.get("metrics_path"):
        docs.append({"apiVersion": "monitoring.coreos.com/v1", "kind": "ServiceMonitor",
                     "metadata": {"name": name, "namespace": "dp-apps", "labels": {**labels, "release": "kps"}},
                     "spec": {"selector": {"matchLabels": {"app": name}},
                              "endpoints": [{"port": "http", "path": a["metrics_path"], "interval": "60s"}]}})
    return docs


def main(argv):
    path, image = argv[0], argv[argv.index("--image") + 1]
    managed_by = argv[argv.index("--managed-by") + 1] if "--managed-by" in argv else "devops-platform"
    source = None
    if "--source" in argv:  # repo|branch|dir, shown by the portal
        repo, branch, folder = argv[argv.index("--source") + 1].split("|")
        source = {"devops-platform/repo": repo, "devops-platform/branch": branch, "devops-platform/dir": folder}
    with open(path) as f:
        a = yaml.safe_load(f)
    print(yaml.safe_dump_all(render(a, image, managed_by, source), sort_keys=False), end="")


if __name__ == "__main__":
    main(sys.argv[1:])
