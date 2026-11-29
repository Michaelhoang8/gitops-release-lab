# Runbook

## Prerequisites and isolation

Use an AMD64 host with Python 3.10+, Git and a running Linux Docker engine. The local capture used the already installed Docker Desktop application. This repository does not install Docker, change global PATH, choose a cloud account or operate an existing Kubernetes cluster.

`scripts/bootstrap.py` downloads locked kind/kubectl binaries into `.runtime`, verifies their SHA-256 values before execution and validates the vendored Argo manifest. The lock file supports Windows and Linux AMD64. Initial execution needs internet access to official release endpoints and container registries.

The default Docker context is `desktop-linux` on Windows and `default` on Linux. Supply `--docker-context NAME` to use a different existing Linux engine context. The runner passes that context explicitly to Docker and through the subprocess environment to kind; it does not mutate the global Docker setting.

## Execute and verify

```sh
python scripts/bootstrap.py
python scripts/lab.py
python scripts/verify_evidence.py
python -m unittest discover -s tests -p 'test_*.py' -v
```

The default experiment creates `.runtime/run-<random-id>`, a correspondingly named kind cluster and a dedicated kubeconfig. Every kubectl call names that file and context. Normal completion and handled errors run scoped cleanup. The final successful record must show cleanup requested, owned containers absent and global kubeconfig unchanged.

The experiment exports:

- `evidence/experiment.json`: revisions, manifest intent, observations, measured HTTP responses, admission/RBAC results and assertions.
- `evidence/commands.json`: bounded public command output; token creation and raw kubeconfig reads are excluded.
- `evidence/snapshots/*.json`: raw Application, Deployment, Pod and EndpointSlice states at phase boundaries.
- `evidence/release-fixture.bundle`: actual local Git objects, including both real revert commits.
- `evidence/verification.json`: independent Git-object and API-outcome consistency checks.

The fixture Git identity is `Release Lab <release-lab@example.invalid>`, with real execution-time commits. It is not the public repository's author identity or contribution history.

## Observe a recorded run

```sh
python scripts/serve_inspector.py
```

Open `http://127.0.0.1:8453`. The server allows only the public inspector, lock file and evidence paths; ignored runtime credentials are not exposed. Stop with Ctrl+C. Opening `index.html` through `file://` will not load the JSON correctly.

```sh
python -m pip install -r requirements-browser.txt
python -m playwright install chromium
python scripts/capture_inspector.py --no-media
```

For screenshots/MP4, install FFmpeg and ffprobe on PATH and omit `--no-media`. Windows defaults to installed Edge; `--channel chromium` chooses the Playwright browser. The capture script owns and terminates its preview server. Use `--port 8454` if the default port is occupied.

## Debugging a retained cluster

`python scripts/lab.py --keep-cluster` intentionally retains the owned cluster after the experiment. Its exact name, Docker context and kubeconfig path are recorded in that run directory's `owner.json`. A retained debug run does not pass the verifier's final teardown gate.

Use only the identifiers from the owned run record. For example, after replacing the placeholders with that record's exact values:

```sh
kubectl --kubeconfig <owned-run-kubeconfig> --context kind-<owned-cluster-name> get pods -A
kubectl --kubeconfig <owned-run-kubeconfig> --context kind-<owned-cluster-name> get application release-probe -n argocd -o yaml
docker --context <recorded-docker-context> inspect <owned-cluster-name>-git
docker --context <recorded-docker-context> rm -f <owned-cluster-name>-git
kind delete cluster --name <owned-cluster-name> --kubeconfig <owned-run-kubeconfig>
```

Use the checkout-local binaries in `.runtime` if they are not on PATH. Pass `DOCKER_CONTEXT` only for that kind subprocess when the engine context is not default. Verify the Git container's `lab.gitops/owner` label and node's `io.x-k8s.kind.cluster` label before manual deletion. Do not run global Docker prune or remove unrelated clusters.

The optional `--reuse` path supports debugging only an owned run that has not progressed beyond its single initial Git commit. For later-stage failures, clean up the owned run and execute a fresh experiment; the runner does not try to invent or splice a successful release history.

## Diagnosis

| Symptom | Evidence to inspect | Action |
| --- | --- | --- |
| Docker engine unavailable | `docker --context NAME version` | Start the existing Linux engine or choose the correct context. No Kubernetes result exists until the actual engine runs. |
| Tool or vendor checksum mismatch | `tools.lock.json` and the exact download | Stop before execution; investigate the source/lock change. Do not bypass verification. |
| Argo comparison error | Application conditions and repo-server logs | Confirm the read-only Git daemon is running on the owned Docker bridge and the exact source URL matches AppProject. |
| Synced but Degraded | Deployment conditions and Pod probes | Sync means desired objects were applied. Readiness/rollout health must be assessed separately. |
| Admission rejection | Actual API error text and the selected policy | Correct the manifest in Git, then reconcile. Do not disable the policy to pass a test. |
| Drift corrected too quickly to sample | Atomic patch response and later resource version | Use the acknowledged write as evidence of drift; do not assume a GET will catch the transient state. |
| Recovery remains unready | Git revision, Deployment generation and Pod states | Confirm the new revert commit, then investigate actual probes and events; a Git commit alone is not successful recovery. |

## CI

The workflow uses Ubuntu 24.04 with its actual Docker engine, downloads verified local tools, creates the disposable cluster and uploads public experiment artifacts. It does not use a mocked Kubernetes API. Browser checks use Playwright 1.58 on the explicitly pinned OS image. Remote CI status is separate from the committed local evidence.
