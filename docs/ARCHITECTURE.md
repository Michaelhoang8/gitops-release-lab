# Architecture

## Control and data paths

```text
Python experiment runner
  ├── checkout-local kind + kubectl, explicit Docker context
  ├── one owned kind node / isolated kubeconfig
  ├── real Git worktree → bare fixture → read-only Git daemon
  │                                        │
  │                                   Argo repo-server
  │                                        │
  │                                Application controller
  │                                        │
  │                        Kubernetes admission + Deployment
  │                                        │
  └── observe API + real Service requests → Pods / EndpointSlices
                       │
              exported JSON + raw snapshots + Git bundle
                       │
               independent verifier → recorded inspector
```

All Kubernetes resources live in a uniquely named disposable kind cluster. The API server listens on host loopback. The fixture Git server is a separate labeled Docker container on the kind bridge with no published host port. It uses the Git daemon already present in the pinned Argo CD image; receive-pack is not enabled and the bare repository bind mount is read-only.

The application is a small Python HTTP release probe, with its source stored in a Git-managed ConfigMap and mounted read-only. `/ready` can deliberately return 503 while `/health` remains 200. This distinguishes failed readiness from a crashing process and allows the existing ready replicas to keep serving during a blocked rolling update.

## Git is the release input

The disposable fixture has six genuine commits, generated at execution time with a local test author:

1. Healthy v1 baseline.
2. Healthy v2 release.
3. v3 with deliberately failing readiness.
4. `git revert` of the failed-readiness commit.
5. A mutable-image policy violation.
6. `git revert` of the rejected revision.

These are experiment artifacts, not fabricated portfolio activity. The fixture worktree and bare repository live under ignored `.runtime`. A small Git bundle is exported so a reviewer can inspect the real objects without trusting a list of claimed revision IDs.

The Argo Application tracks `main`, enables automatic synchronization, pruning and self-healing, and uses a project that allows exactly the local source repository and the `release-lab` destination. Its namespaced resource whitelist contains only Deployment, Service and ConfigMap. The fixture does not create cluster-scoped resources through Argo.

## Deployment contract

The Deployment requests two replicas with `maxUnavailable: 0`, `maxSurge: 1`, a 35-second progress deadline and two seconds of minimum readiness. Startup, readiness and liveness probes are separate. The workload runs as nonroot, drops capabilities, disables privilege escalation, uses a read-only root filesystem, and does not mount a service-account token. Resource requests and limits are explicit.

A successful manifest apply is distinct from a healthy release. In the failed-readiness experiment, Argo reports the broken revision as `Synced` because the desired objects were applied, while application health becomes `Degraded` after Kubernetes reports `ProgressDeadlineExceeded`. Recovery is a new Git commit; the script never uses `kubectl rollout undo` as its release-recovery mechanism.

## Admission and authorization

The real API server evaluates ValidatingAdmissionPolicy CEL expressions for Deployment writes in the guarded namespace. Contracts require digest-pinned application/init images, readiness/liveness probes, resource requests/limits, read-only root filesystems and at most three desired replicas. A separate policy covers `deployments/scale`, so that API route cannot bypass the count limit. Restricted Pod Security Admission rejects a privileged Pod.

The resource Quantity maps required explicit `dyn(...)` field access to avoid type-checking warnings on this pinned Kubernetes version. The code verifies server-side type checking and exercises an actual missing-resource negative; it does not treat an offline string check as admission proof.

The reader service account receives only get/list/watch for selected workload resources. The test creates a short-lived token, loads the owned cluster CA into an in-memory TLS context, and sends actual authenticated HTTPS requests. Pod listing succeeds; Deployment patching and Secret listing receive 403. The token and raw kubeconfig are excluded from public command evidence.

## Observation model

The runner samples Application, Deployment, Pods and EndpointSlices through separate API calls. Each observation includes sequence, monotonic elapsed time, UTC, Git revision, health/sync/operation state, replica counts, Pod readiness and ready Service endpoint names. These multi-resource reads are not an atomic cluster snapshot.

Drift uses the atomic response from the Deployment patch to prove that the API accepted replicas=3. A subsequent observed state proves reconciliation back to replicas=2 under the same Git revision and a different resource version. This avoids a timing-dependent test that fails when Argo corrects the drift faster than a follow-up GET can observe it.

Six request batches execute inside a ready Pod and call the actual ClusterIP Service DNS name, returning 72 measured JSON responses. The batches are taken at phase boundaries; no claim of continuous traffic coverage is made.

## Verification and cleanup

The independent Python verifier clones the exported Git bundle into an ignored temporary bare repository, runs `git fsck --strict`, and compares each committed manifest and parent chain to the exported intent. It also checks raw Kubernetes snapshots, failure conditions, endpoint membership, admission results, authenticated access and Service response identities. Evidence-tampering tests ensure plausible altered claims are rejected.

Default cleanup removes only the owned Git container and uniquely named kind node, verifies they are absent, and checks that the global kubeconfig fingerprint is unchanged. The shared Docker engine, unrelated containers and image caches remain available. The UI is a read-only inspector of exported evidence; it cannot mutate the cluster or restart an experiment.
