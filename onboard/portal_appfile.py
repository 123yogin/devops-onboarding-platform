#!/usr/bin/env python3
"""Writes an app.yaml from the portal-app job parameters (environment variables)."""
import os, yaml
e = os.environ
print(yaml.safe_dump({
    "name": e["APP"], "team": e.get("TEAM") or "portal", "owner": e["OWNER"],
    "port": int(e["PORT"]), "replicas": int(e["REPLICAS"]), "health_path": e["HEALTH"],
    "resources": {"cpu": "50m", "memory": "64Mi"},
}, sort_keys=False), end="")
