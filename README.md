# GitOps release lab

A Python-orchestrated release experiment on **real Kubernetes and Argo CD Core**. It creates a disposable kind cluster, reconciles six actual Git revisions, tests admission and service-account access, injects drift and a failed rollout, recovers through Git reverts, and removes its owned infrastructure.

![Actual failed rollout: committed intent, live pods and measured Service responses](docs/media/failed-rollout.png)

[Watch the recorded walkthrough](docs/media/release-walkthrough.mp4) · [Read the measured experiment](evidence/experiment.json) · [Inspect the actual Git fixture bundle](evidence/release-fixture.bundle)

## What happened in the recorded run

| Experiment | Actual outcome |
| --- | --- |
| Baseline and v2 release | Argo CD reconciled the exact Git revisions to two ready replicas; real ClusterIP Service requests returned the expected release. |
| Live drift | The API server acknowledged a patch to three replicas. Argo restored two without a new Git commit. The write response and later resource version are retained. |
| Failed readiness rollout | The new Pod remained unready and the Deployment reached `ProgressDeadlineExceeded`. Two old v2 Pods remained the ready Service endpoints. |
| Git recovery | A new `git revert` commit restored the healthy v2 manifest; Argo reconciled it to `Synced` and `Healthy`. |
| Unsafe Git revision | A mutable-image Deployment update was denied by the actual admission policy; the healthy workload kept running. A second Git revert recovered synchronization. |
| Admission controls | Eight actual server-side dry-run negatives were rejected, including mutable init images, missing resource/probe contracts, privileged Pods and a scale-subresource bypass attempt. |
| Authenticated access | A real short-lived reader token received HTTP 200 for Pod listing and HTTP 403 for Deployment patching and Secret listing. |

The final local run completed in **143.08 seconds**, recording **35 live assertions, 37 API observations and 72 actual Service responses**. An independent verifier passes **89 checks**, including `git fsck --strict`, commit-parent verification, committed-manifest comparisons and raw Kubernetes snapshot checks. The run ended with the owned Git server and kind node absent and the global kubeconfig unchanged.

The workload is an explicitly labeled local release probe. All traffic, release names and Git author identities are test fixtures; there is no customer dataset, employer code or production traffic.

## Inspect without starting Kubernetes

```sh
python scripts/serve_inspector.py
```

Open `http://127.0.0.1:8453`. The inspector reads committed evidence and does not connect to a live cluster. Select a Git revision, inspect its intent and observed Pods, replay sampled rollout observations, expand real admission errors, or review the complete run.

| Capture | What it shows |
| --- | --- |
| [Git recovery](docs/media/git-recovery.png) | A new revert commit and the recovered workload |
| [Drift correction](docs/media/drift-correction.png) | Atomic API acknowledgement followed by reconciled GET observations |
| [Rejected revision](docs/media/rejected-revision.png) | Actual failed synchronization from the unsafe manifest |
| [Admission and RBAC](docs/media/admission-rbac.png) | API rejection messages and authenticated access results |
| [Run record](docs/media/run-record.png) | Executed phases, environment, teardown and scope |
| [Mobile release inspector](docs/media/mobile-release.png) | The same recorded evidence at a 390 px viewport |

## Reproduce the actual lab

Requires Python 3.10+, Git, an AMD64 host and a running Linux Docker engine. Bootstrap downloads checksum-pinned `kind` and `kubectl` into the ignored `.runtime` directory. No global tool installation, cloud account or paid API is required.

```sh
python scripts/bootstrap.py
python -m unittest discover -s tests -p 'test_manifests.py' -v
python -m unittest discover -s tests -p 'test_workload.py' -v
python scripts/lab.py
python scripts/verify_evidence.py
python -m unittest discover -s tests -p 'test_evidence.py' -v
```

On Windows, the default Docker context is `desktop-linux`; on Linux it is `default`. Use `--docker-context NAME` to choose an existing context explicitly. The lab does not switch the global Docker context or Kubernetes current context. Every Kubernetes command includes a checkout-local kubeconfig and the uniquely named owned context.

The default run tears down its own Git server and kind cluster even after an experiment error. `--keep-cluster` is for deliberate debugging; [the runbook](docs/RUNBOOK.md) gives scoped cleanup commands. Docker Desktop itself, unrelated containers, downloaded image caches and the shared kind network are not removed.

## Verification and implementation

- **20 local Python tests:** manifest/API-probe contracts and rejection of altered Git bundles, manifests, drift, raw readiness snapshots, traffic, access and cleanup evidence.
- **35 live experiment assertions:** actual controller, admission, authentication and Service outcomes.
- **89 independent evidence checks:** real Git bundle objects, raw manifests, raw resource snapshots and measured response consistency.
- **13 browser checks:** revision selection, replay/pause/scrubbing, drift details, rejection responses, desktop/mobile layout and JavaScript errors.
- **CI:** Ubuntu 24.04 runs the real kind cluster, Argo CD, failure/recovery experiments and browser checks. A workflow definition is not a remote pass; check Actions for executed CI results.

The pinned stack is kind `v0.33.0`, Kubernetes `v1.36.4`, Argo CD `v3.6.3` and digest-pinned Python/Redis/controller images. [The tool lock](tools.lock.json) records official download URLs and SHA-256 values. The recorded local run used Docker Engine 29.0.1 through Docker Desktop on Windows/WSL2.

[Architecture](docs/ARCHITECTURE.md) · [Threat model and limits](docs/THREAT-MODEL.md) · [Runbook](docs/RUNBOOK.md) · [Job mapping and interview guide](docs/INTERVIEW.md) · [Source provenance](docs/SOURCES.md)

## Job alignment

The primary reference is [Affirm — Software Engineer I, Backend (Continuous Delivery)](https://job-boards.greenhouse.io/affirm/jobs/8181185003), verified live on November 29, 2026. It is a Remote Canada role that explicitly includes Alberta and emphasizes backend engineering, Kubernetes, release automation, recovery and developer productivity. This project demonstrates those technical areas; it does not imply employment or replace the posting's requested experience.

[GitLab — Cloud Platform Engineer](https://job-boards.greenhouse.io/gitlab/jobs/8889193002) is a secondary stretch reference requiring production Kubernetes/cloud experience. Exact role metadata and boundaries are in [the job-source record](docs/job-source.json).

**Scope:** this is a single-node local lab, not production HA, a cloud deployment, an availability SLO result or a network-isolation demonstration. The Git fixture is unsigned and read-only over `git://` inside the Docker network. Argo CD Core retains its upstream controller privileges. Measured traffic is sampled, so successful responses do not establish continuous zero-downtime service.
