# Job mapping and interview guide

## Primary reference

[Affirm — Software Engineer I, Backend (Continuous Delivery)](https://job-boards.greenhouse.io/affirm/jobs/8181185003) was verified live on November 29, 2026. It is a Remote Canada role explicitly including Alberta. Its requested backend internship/work experience still matters; this project is technical portfolio evidence, not a substitute claim of employment.

| Responsibility | Concrete evidence |
| --- | --- |
| Python/Kotlin backend engineering | Python orchestration, an actual HTTP probe workload, independent verification and structured failure handling |
| Kubernetes delivery systems | Real kind cluster, Argo CD Core, Git revision reconciliation, probes and bounded rolling updates |
| Release recovery | A failed readiness rollout, explicit Git revert, and observed healthy reconciliation |
| Reliable automation | Checksummed tools, pinned images, exact context selection, bounded waits and scoped teardown |
| Developer productivity | One-command reproducible experiments, reviewable Git bundle, API evidence and a focused release inspector |

The secondary [GitLab Cloud Platform Engineer role](https://job-boards.greenhouse.io/gitlab/jobs/8889193002) is a stretch reference requiring production Kubernetes/cloud experience. This local lab does not supply that professional experience.

## Conversational explanation

“I built a release lab to understand what a delivery system should do when a change is accepted by Kubernetes but isn't actually healthy. Python creates a disposable Kubernetes cluster and installs Argo CD. I make real Git commits, let Argo reconcile them, and then deliberately break readiness. The interesting result is that the release can be Synced while still Degraded: the manifest was applied, but the new Pod can't serve. I keep the old ready replicas available, commit a Git revert, and verify that the controller reaches the new recovery revision. I also test real admission and service-account restrictions, then save the Git objects and API observations so the outcome is reviewable.”

Read the implementation and reproduce the experiment before using that explanation. Describe it as a portfolio implementation, and be transparent about assistance when discussing how it was created. Do not imply production employment, employer affiliation or unmeasured business impact.

## Questions worth preparing for

**Why can a release be Synced and Degraded at the same time?**

Sync compares desired Git objects with live resources. Health asks whether those resources are functioning. The failed revision is applied successfully, so it is Synced. The new Pod never passes readiness, so the Deployment eventually reports `ProgressDeadlineExceeded` and Argo marks it Degraded.

**Did Kubernetes roll back automatically?**

No. A progress deadline reports failed progress; it does not automatically revert the desired manifest. The experiment performs `git revert`, pushes that new commit to the fixture source, and waits until Argo reports that exact new SHA as Synced and Healthy.

**How did you verify drift if Argo corrects it quickly?**

I retain the API server's patch response showing replicas=3 and its resource version. Then I compare that with a later observed replicas=2 under the unchanged Git SHA and a new resource version. An early test assumed a follow-up GET would always catch three replicas; actual fast self-healing exposed that race, so the evidence now uses the correct write-acknowledgement boundary.

**How do you know the Git revisions are real?**

The repository includes an exported Git bundle from the disposable fixture. The independent verifier clones it, runs `git fsck --strict`, checks parent IDs, and reads the exact committed manifests. It compares those objects to the claimed revisions and the recorded Kubernetes state.

**Were the policy tests just linting YAML?**

No. The negative manifests are submitted to the actual API server using server-side dry run. A mutable-image revision is also committed to Git and attempted by Argo, producing a real failed synchronization. A separate policy covers the scale subresource because checking Deployment writes alone would leave an alternate mutation path.

**How did you test access control?**

I created a short-lived reader service-account token and used it for real HTTPS API requests with the cluster CA verified. Listing Pods returned 200. Patching the Deployment and listing Secrets returned 403. The token is not included in public artifacts.

**Can you claim zero downtime?**

No. I observed the two old ready endpoints and measured successful v2 responses during the failed rollout. Those are sampled checks, not a continuous traffic or latency-SLO test. The lab is single-node and stateless, so it does not cover availability zones, database migrations or disaster recovery.

**What would change for production?**

Authenticated and signed release sources, scoped controller credentials, an enforcing network-policy implementation, secret management, production metrics and continuous traffic validation, multi-node failure testing, staged promotion, and a database-compatible rollback strategy. Those are design extensions, not features demonstrated here.

## Resume wording

- Built a Python-driven Kubernetes/Argo CD release lab that reconciled six real Git revisions and verified drift correction, failed-rollout detection and Git-based recovery.
- Exercised actual admission controls and authenticated RBAC, rejecting eight unsafe manifest cases and verifying read-only service-account behavior.
- Exported Git objects, Kubernetes snapshots and 72 measured Service responses; created independent verification and a recorded release-history inspector with reproducible CI.

Avoid production HA, zero-downtime, cloud-deployment, network-isolation or business-impact claims. Be ready to explain why Synced differs from Healthy and why a stateless Git revert is simpler than a production data rollback.
