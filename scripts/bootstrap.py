"""Download checkout-local, checksum-pinned tools; never modify PATH or global contexts."""

import hashlib
import json
import os
import platform
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def bootstrap():
    if platform.machine().lower() not in ("amd64", "x86_64"):
        raise RuntimeError("The checked lock file currently supports AMD64 only")
    system = "windows" if os.name == "nt" else "linux"
    lock = json.loads((ROOT / "tools.lock.json").read_bytes())
    runtime = ROOT / ".runtime"
    runtime.mkdir(exist_ok=True)
    paths = {}
    for name, item in lock["binaries"][system].items():
        target = runtime / (name + (".exe" if system == "windows" else ""))
        if (
            not target.exists()
            or hashlib.sha256(target.read_bytes()).hexdigest() != item["sha256"]
        ):
            request = urllib.request.Request(
                item["url"], headers={"User-Agent": "gitops-release-lab"}
            )
            payload = urllib.request.urlopen(request, timeout=120).read()
            if hashlib.sha256(payload).hexdigest() != item["sha256"]:
                raise RuntimeError(f"Checksum mismatch for {name}; refusing to execute")
            target.write_bytes(payload)
        if system != "windows":
            target.chmod(0o755)
        paths[name] = str(target)
    source = lock["argocd_manifest"]
    if (
        hashlib.sha256((ROOT / source["path"]).read_bytes()).hexdigest()
        != source["sha256"]
    ):
        raise RuntimeError("Vendored Argo CD manifest checksum mismatch")
    return paths, lock


if __name__ == "__main__":
    paths, lock = bootstrap()
    print(
        json.dumps(
            {
                "verified_tools": list(paths),
                "kind": lock["kind_version"],
                "kubernetes": lock["kubernetes_version"],
            },
            indent=2,
        )
    )
