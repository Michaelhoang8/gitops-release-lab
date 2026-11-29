# Sources, versions and licences

The project is based on public role descriptions and official tool documentation. Its release objects and HTTP traffic are generated test fixtures, not a downloaded business dataset.

| Source | Use |
| --- | --- |
| [Affirm continuous-delivery role](https://job-boards.greenhouse.io/affirm/jobs/8181185003) | Primary early-career Canadian job reference; live page/application verified November 29, 2026. |
| [GitLab Cloud Platform Engineer](https://job-boards.greenhouse.io/gitlab/jobs/8889193002) | Secondary production-platform stretch reference. |
| [kind quick start](https://kind.sigs.k8s.io/docs/user/quick-start/) and [v0.33.0 release](https://github.com/kubernetes-sigs/kind/releases/tag/v0.33.0) | Local cluster creation, image digest and platform binaries. |
| [Kubernetes ValidatingAdmissionPolicy](https://kubernetes.io/docs/reference/access-authn-authz/validating-admission-policy/) | Actual CEL policy and binding model. |
| [Argo CD installation](https://argo-cd.readthedocs.io/en/stable/operator-manual/installation/) and [v3.6.3 release](https://github.com/argoproj/argo-cd/releases/tag/v3.6.3) | Core controller installation and versioned manifest. |
| [Official kubectl downloads](https://kubernetes.io/docs/tasks/tools/) | Versioned platform binaries and official checksum endpoints. |

`tools.lock.json` records all executable URLs and SHA-256 values. The kind binary checksums came from official GitHub release-asset metadata. Kubectl checksums came from the versioned `dl.k8s.io` `.sha256` endpoints. The Kubernetes node digest is published in the kind release notes. Python, Redis and Argo image digests were resolved through actual pulls from the named official registries on November 29, 2026.

Image references include both a readable version and a content digest. This pins exact content identity; it does not establish independent signature verification. No cosign verification is claimed.

The original Argo CD Core manifest is vendored unchanged as `vendor/argocd-core-install.yaml`, with its [Apache-2.0 notice](../vendor/ARGO-CD-LICENSE) and [provenance record](../vendor/provenance.json). Runtime preparation replaces only exact image references with their locked digests. Referenced container images and tools retain their upstream licences; their image files are not committed here.

Original Python orchestration, workload, verification code and the inspector are MIT licensed. The inspector uses no external JavaScript, fonts, analytics or CDN dependencies. Its screenshots and MP4 are direct browser captures of exported local execution, tied to the experiment fingerprint in `evidence/media-manifest.json`.
