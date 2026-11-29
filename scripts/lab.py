"""Execute actual GitOps failures in one disposable kind cluster with an explicit kubeconfig."""

import argparse
import base64
import copy
import hashlib
import json
import os
import ssl
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

from bootstrap import ROOT, bootstrap
from manifests import NAMESPACE, application, guardrails, workload


def utc():
    return datetime.now(timezone.utc).isoformat()


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    temporary.replace(path)


class Lab:
    def __init__(self, docker_context=None, reuse=None):
        self.tools, self.lock = bootstrap()
        self.docker_context = docker_context or (
            "desktop-linux" if os.name == "nt" else "default"
        )
        self.env = dict(os.environ, DOCKER_CONTEXT=self.docker_context)
        self.started = time.monotonic()
        self.phase = "setup"
        self.commands, self.observations, self.checks, self.revisions, self.phases = (
            [],
            [],
            [],
            [],
            [],
        )
        self.directory = (
            Path(reuse).resolve()
            if reuse
            else ROOT / ".runtime" / ("run-" + uuid.uuid4().hex[:10])
        )
        if self.directory.parent != (
            ROOT / ".runtime"
        ).resolve() or not self.directory.name.startswith("run-"):
            raise ValueError("Run directory must be an owned .runtime/run-* directory")
        self.directory.mkdir(exist_ok=True)
        self.cluster = "gitops-release-" + self.directory.name[4:]
        self.context = "kind-" + self.cluster
        self.kubeconfig = self.directory / "kubeconfig.yaml"
        self.git_container = self.cluster + "-git"
        self.worktree = self.directory / "worktree"
        self.bare_root = self.directory / "git"
        self.bare = self.bare_root / "release.git"
        self.output = ROOT / "evidence"
        self.output.mkdir(exist_ok=True)
        self.global_config = Path.home() / ".kube/config"
        self.global_hash_before = self.global_fingerprint()
        save(
            self.directory / "owner.json",
            {
                "project": "gitops-release-lab",
                "cluster": self.cluster,
                "created_at": utc(),
                "kubeconfig": str(self.kubeconfig),
                "docker_context": self.docker_context,
            },
        )

    def global_fingerprint(self):
        return (
            hashlib.sha256(self.global_config.read_bytes()).hexdigest()
            if self.global_config.exists()
            else None
        )

    def command(
        self,
        args,
        *,
        input_text=None,
        timeout=90,
        allow_failure=False,
        private=False,
        quiet=False,
    ):
        started = time.monotonic()
        completed = subprocess.run(
            [str(arg) for arg in args],
            cwd=ROOT,
            env=self.env,
            input=input_text,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if not private and not quiet:
            self.commands.append(
                {
                    "at_ms": round((started - self.started) * 1000, 2),
                    "phase": self.phase,
                    "argv": [str(arg).replace(str(ROOT), "<repo>") for arg in args],
                    "exit_code": completed.returncode,
                    "elapsed_ms": round((time.monotonic() - started) * 1000, 2),
                    "stdout": completed.stdout[:24000],
                    "stderr": completed.stderr[:12000],
                }
            )
        if completed.returncode and not allow_failure:
            raise RuntimeError(
                f"Command failed ({completed.returncode}): {args[0]} {args[1:3]}\n{completed.stderr[-3000:]}"
            )
        return completed

    def docker(self, *args, **kwargs):
        return self.command(
            ["docker", "--context", self.docker_context, *args], **kwargs
        )

    def kube(self, *args, **kwargs):
        return self.command(
            [
                self.tools["kubectl"],
                "--kubeconfig",
                self.kubeconfig,
                "--context",
                self.context,
                *args,
            ],
            **kwargs,
        )

    def apply(self, obj, *, dry_run=False, allow_failure=False):
        args = ["apply", "-f", "-"]
        if dry_run:
            args.append("--dry-run=server")
        return self.kube(*args, input_text=json.dumps(obj), allow_failure=allow_failure)

    def check(self, condition, name, details=None):
        entry = {
            "name": name,
            "passed": bool(condition),
            "phase": self.phase,
            "details": details,
        }
        self.checks.append(entry)
        if not condition:
            raise AssertionError(name)

    def begin(self, name):
        self.phase = name
        self.phases.append(
            {
                "name": name,
                "started_at_ms": round((time.monotonic() - self.started) * 1000, 2),
            }
        )
        print(f"[{utc()}] {name}", flush=True)

    def git(self, *args):
        return self.command(
            [
                "git",
                "-c",
                "core.autocrlf=false",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "user.name=Release Lab",
                "-c",
                "user.email=release-lab@example.invalid",
                "-C",
                self.worktree,
                *args,
            ]
        )

    def setup(self, reuse=False):
        self.begin("cluster-bootstrap")
        server = self.docker("version", "--format", "{{json .Server}}")
        self.engine = json.loads(server.stdout)
        self.check(self.engine["Os"] == "linux", "Docker is an actual Linux engine")
        if not reuse:
            config = {
                "kind": "Cluster",
                "apiVersion": "kind.x-k8s.io/v1alpha4",
                "nodes": [{"role": "control-plane"}],
                "networking": {"apiServerAddress": "127.0.0.1"},
            }
            save(self.directory / "kind.json", config)
            self.command(
                [
                    self.tools["kind"],
                    "create",
                    "cluster",
                    "--name",
                    self.cluster,
                    "--image",
                    self.lock["images"]["node"],
                    "--config",
                    self.directory / "kind.json",
                    "--kubeconfig",
                    self.kubeconfig,
                    "--wait",
                    "180s",
                ],
                timeout=600,
            )
        identity = self.kube("config", "current-context").stdout.strip()
        self.check(
            identity == self.context,
            "All Kubernetes commands target the explicit owned context",
        )
        self.kube(
            "wait",
            "--for=condition=Ready",
            "nodes",
            "--all",
            "--timeout=180s",
            timeout=190,
        )
        self.cluster_version = json.loads(self.kube("version", "-o", "json").stdout)[
            "serverVersion"
        ]["gitVersion"]
        self.check(
            self.global_fingerprint() == self.global_hash_before,
            "Global kubeconfig was not changed by cluster creation",
        )
        self.begin("controller-install")
        self.kube("create", "namespace", "argocd", allow_failure=True)
        raw = (ROOT / self.lock["argocd_manifest"]["path"]).read_text(encoding="utf-8")
        raw = raw.replace(
            "quay.io/argoproj/argocd:v3.6.3", self.lock["images"]["argocd"]
        )
        raw = raw.replace(
            "public.ecr.aws/docker/library/redis:8.10.1-alpine",
            self.lock["images"]["redis"],
        )
        self.kube(
            "apply",
            "--server-side",
            "--force-conflicts",
            "-n",
            "argocd",
            "-f",
            "-",
            input_text=raw,
            timeout=120,
        )
        self.kube(
            "patch",
            "configmap",
            "argocd-cm",
            "-n",
            "argocd",
            "--type",
            "merge",
            "-p",
            json.dumps(
                {
                    "data": {
                        "timeout.reconciliation": "10s",
                        "timeout.reconciliation.jitter": "0s",
                    }
                }
            ),
        )
        for resource in (
            "deployment/argocd-redis",
            "deployment/argocd-repo-server",
            "statefulset/argocd-application-controller",
        ):
            self.kube(
                "rollout",
                "status",
                resource,
                "-n",
                "argocd",
                "--timeout=240s",
                timeout=250,
            )
        self.apply(guardrails())
        policy_generation = json.loads(
            self.kube(
                "get", "validatingadmissionpolicy/release-lab-contract", "-o", "json"
            ).stdout
        )["metadata"]["generation"]
        self.kube(
            "wait",
            f"--for=jsonpath={{.status.observedGeneration}}={policy_generation}",
            "validatingadmissionpolicy/release-lab-contract",
            "--timeout=30s",
        )
        self.policy = json.loads(
            self.kube(
                "get", "validatingadmissionpolicy/release-lab-contract", "-o", "json"
            ).stdout
        )
        self.check(
            not self.policy.get("status", {})
            .get("typeChecking", {})
            .get("expressionWarnings"),
            "Admission policy CEL expressions passed server type checking",
        )

    def setup_git(self):
        self.begin("git-source-bootstrap")
        if (self.worktree / ".git").exists():
            previous = json.loads((self.directory / "result.json").read_bytes())
            if len(previous.get("revisions", [])) != 1:
                raise RuntimeError(
                    "Debug reuse supports only a single initial fixture commit; use a fresh run after release mutations"
                )
            self.revisions = previous["revisions"]
            self.repo_url = json.loads(
                self.kube(
                    "get", "application/release-probe", "-n", "argocd", "-o", "json"
                ).stdout
            )["spec"]["source"]["repoURL"]
            return
        self.worktree.mkdir(exist_ok=True)
        self.bare_root.mkdir(exist_ok=True)
        self.command(["git", "init", "--bare", "--initial-branch=main", self.bare])
        self.git("init", "--initial-branch=main")
        self.git("remote", "add", "origin", str(self.bare))
        self.commit("v1", "Initial healthy release")
        self.docker(
            "run",
            "-d",
            "--name",
            self.git_container,
            "--label",
            "lab.gitops/owner=" + self.cluster,
            "--network",
            "kind",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--mount",
            f"type=bind,source={self.bare_root},target=/srv,readonly",
            "--workdir",
            "/srv",
            "--entrypoint",
            "git",
            self.lock["images"]["argocd"],
            "-c",
            "safe.directory=/srv/release.git",
            "daemon",
            "--export-all",
            "--base-path=/srv",
            "--reuseaddr",
            "--listen=0.0.0.0",
            "--port=9418",
            "--verbose",
            timeout=180,
        )
        inspection = json.loads(self.docker("inspect", self.git_container).stdout)[0]
        address = inspection["NetworkSettings"]["Networks"]["kind"]["IPAddress"]
        self.repo_url = f"git://{address}:9418/release.git"
        self.apply(application(self.repo_url))

    def commit(self, release, message, fail_readiness=False, unsafe=False):
        manifest = workload(self.lock["images"]["python"], release, fail_readiness)
        if unsafe:
            manifest["items"][2]["spec"]["template"]["spec"]["containers"][0][
                "image"
            ] = "python:3.13-alpine"
        path = self.worktree / "release/workload.json"
        save(path, manifest)
        self.git("add", "release/workload.json")
        self.git("commit", "-m", message)
        revision = self.git("rev-parse", "HEAD").stdout.strip()
        parent = (
            self.git("rev-list", "--parents", "-n", "1", "HEAD")
            .stdout.strip()
            .split()[1:]
        )
        self.git("push", "origin", "main")
        self.command(["git", "--git-dir", self.bare, "update-server-info"])
        self.revisions.append(
            {
                "sha": revision,
                "parents": parent,
                "message": message,
                "release": release,
                "fail_readiness": fail_readiness,
                "unsafe": unsafe,
                "created_at": utc(),
                "manifest_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "manifest": manifest,
            }
        )
        return revision

    def revert(self, revision):
        self.git("revert", "--no-edit", revision)
        head = self.git("rev-parse", "HEAD").stdout.strip()
        self.git("push", "origin", "main")
        self.command(["git", "--git-dir", self.bare, "update-server-info"])
        manifest = json.loads((self.worktree / "release/workload.json").read_bytes())
        self.revisions.append(
            {
                "sha": head,
                "parents": [revision],
                "message": "Git revert of " + revision[:12],
                "release": manifest["items"][2]["spec"]["template"]["spec"][
                    "containers"
                ][0]["env"][0]["value"],
                "reverts": revision,
                "created_at": utc(),
                "manifest": manifest,
                "manifest_sha256": hashlib.sha256(
                    (self.worktree / "release/workload.json").read_bytes()
                ).hexdigest(),
            }
        )
        return head

    def refresh(self):
        self.kube(
            "annotate",
            "application/release-probe",
            "-n",
            "argocd",
            "argocd.argoproj.io/refresh=hard",
            "--overwrite",
        )

    def observe(self):
        app = json.loads(
            self.kube(
                "get",
                "application/release-probe",
                "-n",
                "argocd",
                "-o",
                "json",
                quiet=True,
            ).stdout
        )
        dep_result = self.kube(
            "get",
            "deployment/release-probe",
            "-n",
            NAMESPACE,
            "-o",
            "json",
            allow_failure=True,
            quiet=True,
        )
        deployment = json.loads(dep_result.stdout) if dep_result.returncode == 0 else {}
        pods = json.loads(
            self.kube(
                "get",
                "pods",
                "-n",
                NAMESPACE,
                "-l",
                "app=release-probe",
                "-o",
                "json",
                quiet=True,
            ).stdout
        )
        endpoints = json.loads(
            self.kube(
                "get",
                "endpointslices",
                "-n",
                NAMESPACE,
                "-l",
                "kubernetes.io/service-name=release-probe",
                "-o",
                "json",
                quiet=True,
            ).stdout
        )
        status = app.get("status", {})
        item = {
            "sequence": len(self.observations) + 1,
            "at_ms": round((time.monotonic() - self.started) * 1000, 2),
            "phase": self.phase,
            "utc": utc(),
            "git_revision": status.get("sync", {}).get("revision"),
            "sync": status.get("sync", {}).get("status", "Unknown"),
            "health": status.get("health", {}).get("status", "Unknown"),
            "operation": status.get("operationState", {}).get("phase"),
            "operation_message": status.get("operationState", {}).get("message"),
            "desired_replicas": deployment.get("spec", {}).get("replicas", 0),
            "ready_replicas": deployment.get("status", {}).get("readyReplicas", 0),
            "updated_replicas": deployment.get("status", {}).get("updatedReplicas", 0),
            "available_replicas": deployment.get("status", {}).get(
                "availableReplicas", 0
            ),
            "deployment_conditions": deployment.get("status", {}).get("conditions", []),
            "pods": [
                {
                    "name": pod["metadata"]["name"],
                    "phase": pod.get("status", {}).get("phase"),
                    "ready": any(
                        condition["type"] == "Ready" and condition["status"] == "True"
                        for condition in (pod.get("status", {}).get("conditions") or [])
                    ),
                    "release": next(
                        (
                            env["value"]
                            for env in (pod["spec"]["containers"][0].get("env") or [])
                            if env["name"] == "RELEASE_ID"
                        ),
                        None,
                    ),
                    "image_ids": [
                        container.get("imageID")
                        for container in (
                            pod.get("status", {}).get("containerStatuses") or []
                        )
                    ],
                }
                for pod in pods["items"]
            ],
            "ready_endpoints": [
                endpoint.get("targetRef", {}).get("name")
                for group in endpoints["items"]
                for endpoint in (group.get("endpoints") or [])
                if endpoint.get("conditions", {}).get("ready")
            ],
        }
        self.observations.append(item)
        self.last_raw = {
            "application": app,
            "deployment": deployment,
            "pods": pods,
            "endpoints": endpoints,
        }
        return item

    def wait_for(self, predicate, timeout=150):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            item = self.observe()
            if predicate(item):
                save(self.output / "snapshots" / (self.phase + ".json"), self.last_raw)
                return item
            time.sleep(2)
        save(self.output / "snapshots" / (self.phase + "-timeout.json"), self.last_raw)
        raise TimeoutError(
            f"{self.phase} did not meet its observable state within {timeout}s"
        )

    def healthy_revision(self, revision):
        self.refresh()
        return self.wait_for(
            lambda item: item["git_revision"] == revision
            and item["sync"] == "Synced"
            and item["health"] == "Healthy"
            and item["ready_replicas"] == item["updated_replicas"] == 2
        )

    def sample_service(self, expected_release):
        # Requests originate inside an existing ready workload pod and traverse the actual ClusterIP Service.
        ready = next(
            pod["name"] for pod in self.observations[-1]["pods"] if pod["ready"]
        )
        program = (
            "import json,urllib.request; "
            "print(json.dumps([json.load(urllib.request.urlopen('http://release-probe.release-lab.svc.cluster.local:8080/',timeout=3)) for _ in range(12)]))"
        )
        responses = json.loads(
            self.kube(
                "exec", "-n", NAMESPACE, ready, "--", "python", "-c", program
            ).stdout
        )
        self.check(
            len(responses) == 12
            and all(
                row["release"] == expected_release
                and row["traffic"] == "generated-local-test"
                for row in responses
            ),
            f"Twelve actual Service requests returned {expected_release} in {self.phase}",
        )
        if not hasattr(self, "traffic"):
            self.traffic = []
        self.traffic.append(
            {
                "phase": self.phase,
                "at_ms": round((time.monotonic() - self.started) * 1000, 2),
                "expected_release": expected_release,
                "source_pod": ready,
                "responses": responses,
            }
        )

    def policy_checks(self):
        self.begin("admission-and-rbac")
        valid = workload(self.lock["images"]["python"])["items"][2]
        accepted = self.apply(valid, dry_run=True, allow_failure=True)
        self.check(
            accepted.returncode == 0,
            "Known-safe Deployment passes actual server-side admission",
        )
        mutations = [
            (
                "mutable-image",
                lambda obj: obj["spec"]["template"]["spec"]["containers"][0].update(
                    image="python:latest"
                ),
                "pinned by digest",
            ),
            (
                "missing-readiness",
                lambda obj: obj["spec"]["template"]["spec"]["containers"][0].pop(
                    "readinessProbe"
                ),
                "probes are required",
            ),
            (
                "missing-resource-bounds",
                lambda obj: obj["spec"]["template"]["spec"]["containers"][0].pop(
                    "resources"
                ),
                "resource requests and limits",
            ),
            (
                "writable-root",
                lambda obj: obj["spec"]["template"]["spec"]["containers"][0][
                    "securityContext"
                ].update(readOnlyRootFilesystem=False),
                "read-only",
            ),
            (
                "excess-replicas",
                lambda obj: obj["spec"].update(replicas=4),
                "capped at three",
            ),
            (
                "mutable-init-image",
                lambda obj: obj["spec"]["template"]["spec"].update(
                    initContainers=[{"name": "init", "image": "python:latest"}]
                ),
                "init-container images",
            ),
        ]
        self.admission = []
        for name, mutate, expected in mutations:
            obj = copy.deepcopy(valid)
            mutate(obj)
            response = self.apply(obj, dry_run=True, allow_failure=True)
            self.check(
                response.returncode != 0 and expected in response.stderr,
                "Admission rejects " + name,
            )
            self.admission.append(
                {
                    "mutation": name,
                    "exit_code": response.returncode,
                    "response": response.stderr,
                }
            )
        scale = self.kube(
            "scale",
            "deployment/release-probe",
            "-n",
            NAMESPACE,
            "--replicas=4",
            "--dry-run=server",
            allow_failure=True,
        )
        self.check(
            scale.returncode != 0 and "scale subresource" in scale.stderr,
            "Scale subresource cannot bypass the replica admission cap",
        )
        self.admission.append(
            {
                "mutation": "scale-subresource-bypass",
                "exit_code": scale.returncode,
                "response": scale.stderr,
            }
        )
        unsafe_pod = {
            "apiVersion": "v1",
            "kind": "Pod",
            "metadata": {"name": "unsafe-privileged", "namespace": NAMESPACE},
            "spec": copy.deepcopy(valid["spec"]["template"]["spec"]),
        }
        unsafe_pod["spec"]["containers"][0]["securityContext"]["privileged"] = True
        privilege = self.apply(unsafe_pod, dry_run=True, allow_failure=True)
        self.check(
            privilege.returncode != 0 and "privileged" in privilege.stderr,
            "Pod Security Admission rejects a privileged Pod",
        )
        self.admission.append(
            {
                "mutation": "privileged-pod",
                "exit_code": privilege.returncode,
                "response": privilege.stderr,
            }
        )
        token = self.kube(
            "create",
            "token",
            "release-reader",
            "-n",
            NAMESPACE,
            "--duration=10m",
            private=True,
        ).stdout.strip()
        configuration = json.loads(
            self.kube(
                "config", "view", "--raw", "--minify", "-o", "json", private=True
            ).stdout
        )
        cluster = configuration["clusters"][0]["cluster"]
        context = ssl.create_default_context(
            cadata=base64.b64decode(cluster["certificate-authority-data"]).decode()
        )
        self.rbac = []
        operations = [
            ("list-pods", "GET", f"/api/v1/namespaces/{NAMESPACE}/pods", None, 200),
            (
                "patch-deployment",
                "PATCH",
                f"/apis/apps/v1/namespaces/{NAMESPACE}/deployments/release-probe",
                {"spec": {"replicas": 3}},
                403,
            ),
            (
                "list-secrets",
                "GET",
                f"/api/v1/namespaces/{NAMESPACE}/secrets",
                None,
                403,
            ),
        ]
        for name, method, path, body, expected in operations:
            request = urllib.request.Request(
                cluster["server"] + path,
                data=json.dumps(body).encode() if body else None,
                method=method,
                headers={
                    "Authorization": "Bearer " + token,
                    "Content-Type": "application/merge-patch+json",
                },
            )
            try:
                with urllib.request.urlopen(
                    request, context=context, timeout=10
                ) as response:
                    code = response.status
                    payload = json.load(response)
            except urllib.error.HTTPError as error:
                code = error.code
                payload = json.load(error)
            self.check(
                code == expected, f"Authenticated reader {name}: HTTP {expected}"
            )
            self.rbac.append(
                {
                    "operation": name,
                    "http_status": code,
                    "identity": "system:serviceaccount:release-lab:release-reader",
                    "message": payload.get("message", "Pod list returned"),
                }
            )

    def exercise(self):
        self.begin("baseline-v1")
        baseline = self.healthy_revision(self.revisions[-1]["sha"])
        self.check(
            len(baseline["ready_endpoints"]) == 2,
            "Baseline has two ready service endpoints",
        )
        self.sample_service("v1")
        self.policy_checks()
        self.begin("release-v2")
        revision = self.commit("v2", "Release v2 with healthy probes")
        released = self.healthy_revision(revision)
        self.check(
            all(pod["release"] == "v2" for pod in released["pods"] if pod["ready"]),
            "Git v2 reconciles to ready v2 pods",
        )
        self.sample_service("v2")
        self.begin("drift-self-heal")
        acknowledged = json.loads(
            self.kube(
                "patch",
                "deployment/release-probe",
                "-n",
                NAMESPACE,
                "--type",
                "merge",
                "-p",
                '{"spec":{"replicas":3}}',
                "-o",
                "json",
            ).stdout
        )
        self.drift = {
            "patch_response": acknowledged,
            "acknowledged_at_ms": round((time.monotonic() - self.started) * 1000, 2),
        }
        self.check(
            acknowledged["spec"]["replicas"] == 3,
            "Kubernetes API acknowledged live replica drift to three",
        )
        healed = self.wait_for(
            lambda item: item["desired_replicas"] == 2
            and item["sync"] == "Synced"
            and item["ready_replicas"] == 2
        )
        self.check(
            healed["git_revision"] == revision,
            "Argo CD self-healed drift without a new Git revision",
        )
        self.drift["recovered_resource_version"] = self.last_raw["deployment"][
            "metadata"
        ]["resourceVersion"]
        self.begin("failed-readiness-rollout")
        broken = self.commit(
            "v3-broken", "Inject failed readiness release", fail_readiness=True
        )
        self.refresh()
        failed = self.wait_for(
            lambda item: item["git_revision"] == broken
            and item["health"] == "Degraded",
            timeout=160,
        )
        self.check(
            any(
                condition.get("reason") == "ProgressDeadlineExceeded"
                for condition in failed["deployment_conditions"]
            ),
            "Failed rollout reached Kubernetes ProgressDeadlineExceeded",
        )
        self.check(
            len(failed["ready_endpoints"]) == 2
            and all(pod["release"] == "v2" for pod in failed["pods"] if pod["ready"]),
            "Old v2 replicas remained the only ready endpoints during failed rollout",
        )
        self.check(
            any(
                pod["release"] == "v3-broken" and not pod["ready"]
                for pod in failed["pods"]
            ),
            "Broken release never became ready",
        )
        self.sample_service("v2")
        self.begin("git-revert-recovery")
        recovery = self.revert(broken)
        recovered = self.healthy_revision(recovery)
        self.check(
            all(pod["release"] == "v2" for pod in recovered["pods"] if pod["ready"]),
            "Recovery Git commit restored healthy v2",
        )
        self.check(
            recovery != revision and recovery != broken,
            "Recovery is a new Git revert commit, not a manual cluster rollback",
        )
        self.sample_service("v2")
        self.begin("unsafe-git-revision")
        unsafe = self.commit(
            "unsafe", "Inject mutable-image policy violation", unsafe=True
        )
        self.refresh()
        rejected = self.wait_for(
            lambda item: item["operation"] == "Failed"
            and "pinned by digest" in (item["operation_message"] or ""),
            timeout=150,
        )
        self.check(
            rejected["ready_replicas"] == 2,
            "Rejected Git revision left healthy workload replicas running",
        )
        self.sample_service("v2")
        self.begin("policy-rejection-recovery")
        safe_again = self.revert(unsafe)
        self.healthy_revision(safe_again)
        self.check(
            True, "Reverting the rejected Git revision restored Synced and Healthy"
        )
        self.sample_service("v2")

    def finish(self, error=None, cleanup=True):
        if error is not None:
            # Keep startup failure evidence before deleting the owned cluster. Never read Secrets.
            diagnostics = {}
            for namespace in ("argocd", "release-lab", "kube-system"):
                for resource in ("pods", "events"):
                    try:
                        response = self.kube("get", resource, "-n", namespace, "-o", "json", allow_failure=True, quiet=True, timeout=15)
                        if response.returncode:
                            diagnostics[namespace + "/" + resource] = {"exit_code": response.returncode, "error": response.stderr[-2000:]}
                            continue
                        items = json.loads(response.stdout).get("items", [])
                        diagnostics[namespace + "/" + resource] = [
                            {"name": item["metadata"]["name"], "status": item.get("status", {})}
                            if resource == "pods" else
                            {key: item.get(key) for key in ("reason", "message", "type", "count", "involvedObject")}
                            for item in items
                        ]
                    except Exception as diagnostic_error:
                        diagnostics[namespace + "/" + resource] = {"error_type": type(diagnostic_error).__name__}
            save(self.output / "startup-diagnostics.json", diagnostics)
        if (self.worktree / ".git").exists():
            self.git(
                "bundle", "create", str(self.output / "release-fixture.bundle"), "--all"
            )
        self.begin("cleanup")
        if cleanup:
            self.docker("rm", "-f", self.git_container, allow_failure=True)
            self.command(
                [
                    self.tools["kind"],
                    "delete",
                    "cluster",
                    "--name",
                    self.cluster,
                    "--kubeconfig",
                    self.kubeconfig,
                ],
                timeout=120,
                allow_failure=True,
            )
            git_absent = (
                self.docker(
                    "inspect", self.git_container, allow_failure=True, quiet=True
                ).returncode
                != 0
            )
            node_absent = (
                self.docker(
                    "inspect",
                    self.cluster + "-control-plane",
                    allow_failure=True,
                    quiet=True,
                ).returncode
                != 0
            )
            self.checks.append(
                {
                    "name": "Owned Git server and kind node are absent after cleanup",
                    "phase": "cleanup",
                    "passed": git_absent and node_absent,
                }
            )
        global_unchanged = self.global_fingerprint() == self.global_hash_before
        self.checks.append(
            {
                "name": "Global kubeconfig unchanged through final cleanup",
                "phase": "cleanup",
                "passed": global_unchanged,
            }
        )
        result = {
            "format_version": 1,
            "executed_at_utc": utc(),
            "platform": sys.platform,
            "cluster": self.cluster,
            "kubernetes_version": getattr(self, "cluster_version", None),
            "argocd_version": self.lock["argocd_version"],
            "docker_engine": getattr(self, "engine", {}).get("Version"),
            "elapsed_seconds": round(time.monotonic() - self.started, 2),
            "success": error is None
            and global_unchanged
            and all(check["passed"] for check in self.checks),
            "error": str(error) if error else None,
            "cleanup_requested": cleanup,
            "source_kind": "local disposable Git fixture, real commits and real Kubernetes reconciliation",
            "traffic_kind": "generated-local-test",
            "phases": self.phases,
            "revisions": self.revisions,
            "observations": self.observations,
            "checks": self.checks,
            "admission": getattr(self, "admission", []),
            "rbac": getattr(self, "rbac", []),
            "traffic": getattr(self, "traffic", []),
            "drift": getattr(self, "drift", {}),
            "limits": [
                "Single-node disposable kind cluster, not production HA or cloud deployment.",
                "Default kind CNI: NetworkPolicy enforcement is not claimed.",
                "Argo CD Core uses its upstream controller permissions; AppProject and workload admission are not a sandbox against controller compromise.",
                "Local unsigned Git fixture over read-only git:// inside the Docker network; no production Git authentication or commit-signature verification.",
                "Observed endpoints and readiness are samples, not a zero-downtime or production-SLO proof.",
            ],
        }
        save(self.output / "experiment.json", result)
        save(self.output / "commands.json", self.commands)
        save(self.directory / "result.json", result)
        return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--docker-context")
    parser.add_argument(
        "--keep-cluster",
        action="store_true",
        help="Keep only this owned cluster for debugging",
    )
    parser.add_argument(
        "--reuse",
        type=Path,
        help="Debug only: reuse an owned .runtime/run-* cluster before Git setup",
    )
    args = parser.parse_args()
    lab = Lab(args.docker_context, args.reuse)
    error = None
    try:
        lab.setup(reuse=bool(args.reuse))
        lab.setup_git()
        lab.exercise()
    except Exception as caught:
        error = caught
        traceback.print_exc()
        print(f"LAB FAILED: {caught}", file=sys.stderr, flush=True)
    finally:
        result = lab.finish(error, cleanup=not args.keep_cluster)
    print(
        json.dumps(
            {
                "success": result["success"],
                "checks": len(result["checks"]),
                "observations": len(result["observations"]),
                "run_directory": str(lab.directory),
                "elapsed_seconds": result["elapsed_seconds"],
            },
            indent=2,
        )
    )
    return 0 if result["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
