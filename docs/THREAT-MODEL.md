# Threat model and measurement limits

## What is trusted

The developer controls the local machine, Docker engine, experiment code and pinned tool lock. The cluster is disposable and contains only test identities and a release probe. The Argo controller is installed from an official versioned manifest with image digests substituted before apply. The manifest's original bytes and licence are retained under `vendor`.

The primary fault sources are an unsafe application manifest, accidental live drift, an unready release and an application reader attempting unauthorized operations. Tests exercise those boundaries through the real Kubernetes API. This is not a hostile multi-tenant platform or a production controller-hardening exercise.

| Boundary | Implemented and exercised | Remaining scope |
| --- | --- | --- |
| Desired application objects | Exact Git source/destination and resource-kind allowlist in AppProject | Controller compromise is outside this boundary; the controller retains upstream installation privileges. |
| Workload update | Real CEL admission rejects tested image/probe/resource/root/replica violations | The policy is specific to this Deployment contract, not a complete organization-wide policy framework. |
| Alternate scale API | Separate `deployments/scale` policy rejects replicas=4 | Arbitrary privileged administrators can change/remove the policies. |
| Privileged Pod | Restricted Pod Security Admission rejects the actual server-side dry-run request | No escape testing or kernel-hardening claim. |
| Reader identity | Real TLS-verified service-account requests allow Pod listing and deny patch/Secrets | No SSO, external OIDC, long-lived secret rotation or production tenancy. |
| Source identity | Tool bytes checked against official hashes; container references pinned by digest | Digest identity is not independent signature verification. Cosign and signed Git commits were not verified. |
| Networking | API/preview bind host loopback; Git has no published host port | The default kind CNI does not enforce NetworkPolicy. No pod-to-pod isolation claim. |

## Secrets and source transport

The short-lived reader token is kept in memory and omitted from command logging. The raw kubeconfig is read privately to create a TLS context and remains only in ignored `.runtime`. Public artifacts contain local test identities, resource metadata, image references and controlled response bodies.

Git transport is intentionally local, unsigned and unauthenticated over `git://` on the Docker network. The bind mount is read-only and Git receive-pack is not enabled. This is adequate for a disposable test source, not a production source-authentication design. Use authenticated HTTPS/SSH and an explicit trust/signature policy for real release repositories.

## Availability limits

The failed-readiness case observed two old ready endpoints and measured successful v2 responses while the new Pod remained unready. It does not prove that no requests could fail between samples. There is no load test, latency percentile, multi-node failure, availability-zone failover, database migration, destructive schema change, stateful recovery or disaster-recovery exercise.

The sample workload has no database or durable application state. Reverting a stateless manifest is materially simpler than rolling back an incompatible production data migration. Kubernetes progress deadlines report failed progress; they do not automatically undo a Deployment. This lab performs an explicit Git revert and waits for its reconciliation.

## Timing and reproducibility

The recorded run used local Docker Desktop/WSL2. Downloads, cached images, host load, API sampling intervals and controller timing affect elapsed time. The 143.08-second result is one observed run, not a benchmark or recovery SLO. CI executes the same real experiment independently and can produce different observation counts and durations.

Each observation is assembled from separate API requests and can span a state transition. The drift write acknowledgement is preserved separately from later GET observations to avoid implying atomicity. The inspector connects sampled replica values for readability; changes between samples are not resolved.

## Teardown

Only the uniquely named owned cluster and labeled fixture Git server are teardown targets. The runner does not switch global contexts or remove unrelated containers. Docker Desktop may automatically resume its previously configured containers when started; the lab leaves them untouched. Cached images, fixture files and the shared kind Docker network can remain after a run; they are not running lab workloads.
