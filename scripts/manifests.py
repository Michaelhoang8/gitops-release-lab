"""Declarative local-lab manifests. JSON is accepted directly by Kubernetes and Argo CD."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAMESPACE = "release-lab"


def workload(image, release="v1", fail_readiness=False):
    labels = {"app": "release-probe", "lab.gitops/traffic": "generated-local-test"}
    return {
        "apiVersion": "v1",
        "kind": "List",
        "items": [
            {
                "apiVersion": "v1",
                "kind": "ConfigMap",
                "metadata": {"name": "release-probe-code", "namespace": NAMESPACE},
                "data": {
                    "server.py": (ROOT / "workload/server.py").read_text(
                        encoding="utf-8"
                    )
                },
            },
            {
                "apiVersion": "v1",
                "kind": "Service",
                "metadata": {"name": "release-probe", "namespace": NAMESPACE},
                "spec": {
                    "selector": {"app": "release-probe"},
                    "ports": [{"name": "http", "port": 8080, "targetPort": "http"}],
                },
            },
            {
                "apiVersion": "apps/v1",
                "kind": "Deployment",
                "metadata": {"name": "release-probe", "namespace": NAMESPACE},
                "spec": {
                    "replicas": 2,
                    "revisionHistoryLimit": 3,
                    "progressDeadlineSeconds": 35,
                    "minReadySeconds": 2,
                    "strategy": {
                        "type": "RollingUpdate",
                        "rollingUpdate": {"maxSurge": 1, "maxUnavailable": 0},
                    },
                    "selector": {"matchLabels": {"app": "release-probe"}},
                    "template": {
                        "metadata": {"labels": labels},
                        "spec": {
                            "automountServiceAccountToken": False,
                            "terminationGracePeriodSeconds": 8,
                            "securityContext": {
                                "runAsNonRoot": True,
                                "runAsUser": 10001,
                                "runAsGroup": 10001,
                                "seccompProfile": {"type": "RuntimeDefault"},
                            },
                            "containers": [
                                {
                                    "name": "probe",
                                    "image": image,
                                    "imagePullPolicy": "IfNotPresent",
                                    "command": ["python", "-B", "/app/server.py"],
                                    "env": [
                                        {"name": "RELEASE_ID", "value": release},
                                        {
                                            "name": "FAIL_READINESS",
                                            "value": (
                                                "true" if fail_readiness else "false"
                                            ),
                                        },
                                    ],
                                    "ports": [{"name": "http", "containerPort": 8080}],
                                    "readinessProbe": {
                                        "httpGet": {"path": "/ready", "port": "http"},
                                        "periodSeconds": 2,
                                        "failureThreshold": 2,
                                    },
                                    "livenessProbe": {
                                        "httpGet": {"path": "/health", "port": "http"},
                                        "periodSeconds": 5,
                                        "failureThreshold": 3,
                                    },
                                    "startupProbe": {
                                        "httpGet": {"path": "/health", "port": "http"},
                                        "periodSeconds": 1,
                                        "failureThreshold": 30,
                                    },
                                    "resources": {
                                        "requests": {"cpu": "20m", "memory": "24Mi"},
                                        "limits": {"cpu": "200m", "memory": "64Mi"},
                                    },
                                    "securityContext": {
                                        "allowPrivilegeEscalation": False,
                                        "readOnlyRootFilesystem": True,
                                        "capabilities": {"drop": ["ALL"]},
                                    },
                                    "volumeMounts": [
                                        {
                                            "name": "code",
                                            "mountPath": "/app",
                                            "readOnly": True,
                                        }
                                    ],
                                }
                            ],
                            "volumes": [
                                {
                                    "name": "code",
                                    "configMap": {"name": "release-probe-code"},
                                }
                            ],
                        },
                    },
                },
            },
        ],
    }


def guardrails():
    policy = {
        "apiVersion": "admissionregistration.k8s.io/v1",
        "kind": "ValidatingAdmissionPolicy",
        "metadata": {"name": "release-lab-contract"},
        "spec": {
            "failurePolicy": "Fail",
            "matchConstraints": {
                "resourceRules": [
                    {
                        "apiGroups": ["apps"],
                        "apiVersions": ["v1"],
                        "operations": ["CREATE", "UPDATE"],
                        "resources": ["deployments"],
                    }
                ]
            },
            "validations": [
                {
                    "expression": "object.spec.template.spec.containers.all(c, c.image.matches('^.+@sha256:[a-f0-9]{64}$'))",
                    "message": "release images must be pinned by digest",
                },
                {
                    "expression": "object.spec.template.spec.containers.all(c, has(c.readinessProbe) && has(c.livenessProbe))",
                    "message": "readiness and liveness probes are required",
                },
                {
                    "expression": "object.spec.template.spec.containers.all(c, has(c.resources) && has(dyn(c.resources).requests) && has(dyn(c.resources).limits))",
                    "message": "resource requests and limits are required",
                },
                {
                    "expression": "object.spec.template.spec.containers.all(c, has(c.securityContext) && has(c.securityContext.readOnlyRootFilesystem) && c.securityContext.readOnlyRootFilesystem)",
                    "message": "root filesystems must be read-only",
                },
                {
                    "expression": "object.spec.replicas <= 3",
                    "message": "local release replicas are capped at three",
                },
                {
                    "expression": "!has(object.spec.template.spec.initContainers) || object.spec.template.spec.initContainers.all(c, c.image.matches('^.+@sha256:[a-f0-9]{64}$'))",
                    "message": "init-container images must be pinned by digest",
                },
            ],
        },
    }
    binding = {
        "apiVersion": "admissionregistration.k8s.io/v1",
        "kind": "ValidatingAdmissionPolicyBinding",
        "metadata": {"name": "release-lab-contract"},
        "spec": {
            "policyName": "release-lab-contract",
            "validationActions": ["Deny"],
            "matchResources": {
                "namespaceSelector": {"matchLabels": {"lab.gitops/guarded": "true"}}
            },
        },
    }
    scale_policy = {
        "apiVersion": "admissionregistration.k8s.io/v1",
        "kind": "ValidatingAdmissionPolicy",
        "metadata": {"name": "release-lab-scale-contract"},
        "spec": {
            "failurePolicy": "Fail",
            "matchConstraints": {
                "resourceRules": [
                    {
                        "apiGroups": ["apps"],
                        "apiVersions": ["v1"],
                        "operations": ["UPDATE"],
                        "resources": ["deployments/scale"],
                    }
                ]
            },
            "validations": [
                {
                    "expression": "object.spec.replicas <= 3",
                    "message": "scale subresource replicas are capped at three",
                }
            ],
        },
    }
    scale_binding = {
        "apiVersion": "admissionregistration.k8s.io/v1",
        "kind": "ValidatingAdmissionPolicyBinding",
        "metadata": {"name": "release-lab-scale-contract"},
        "spec": {
            "policyName": "release-lab-scale-contract",
            "validationActions": ["Deny"],
            "matchResources": {
                "namespaceSelector": {"matchLabels": {"lab.gitops/guarded": "true"}}
            },
        },
    }
    return {
        "apiVersion": "v1",
        "kind": "List",
        "items": [
            {
                "apiVersion": "v1",
                "kind": "Namespace",
                "metadata": {
                    "name": NAMESPACE,
                    "labels": {
                        "lab.gitops/guarded": "true",
                        "pod-security.kubernetes.io/enforce": "restricted",
                        "pod-security.kubernetes.io/enforce-version": "v1.36",
                    },
                },
            },
            policy,
            binding,
            scale_policy,
            scale_binding,
            {
                "apiVersion": "v1",
                "kind": "ServiceAccount",
                "metadata": {"name": "release-reader", "namespace": NAMESPACE},
                "automountServiceAccountToken": False,
            },
            {
                "apiVersion": "rbac.authorization.k8s.io/v1",
                "kind": "Role",
                "metadata": {"name": "release-reader", "namespace": NAMESPACE},
                "rules": [
                    {
                        "apiGroups": ["", "apps", "discovery.k8s.io"],
                        "resources": [
                            "pods",
                            "deployments",
                            "events",
                            "endpointslices",
                        ],
                        "verbs": ["get", "list", "watch"],
                    }
                ],
            },
            {
                "apiVersion": "rbac.authorization.k8s.io/v1",
                "kind": "RoleBinding",
                "metadata": {"name": "release-reader", "namespace": NAMESPACE},
                "subjects": [
                    {
                        "kind": "ServiceAccount",
                        "name": "release-reader",
                        "namespace": NAMESPACE,
                    }
                ],
                "roleRef": {
                    "apiGroup": "rbac.authorization.k8s.io",
                    "kind": "Role",
                    "name": "release-reader",
                },
            },
        ],
    }


def application(repo_url):
    return {
        "apiVersion": "v1",
        "kind": "List",
        "items": [
            {
                "apiVersion": "argoproj.io/v1alpha1",
                "kind": "AppProject",
                "metadata": {"name": "release-lab", "namespace": "argocd"},
                "spec": {
                    "sourceRepos": [repo_url],
                    "destinations": [
                        {
                            "namespace": NAMESPACE,
                            "server": "https://kubernetes.default.svc",
                        }
                    ],
                    "clusterResourceWhitelist": [],
                    "namespaceResourceWhitelist": [
                        {"group": "", "kind": "ConfigMap"},
                        {"group": "", "kind": "Service"},
                        {"group": "apps", "kind": "Deployment"},
                    ],
                },
            },
            {
                "apiVersion": "argoproj.io/v1alpha1",
                "kind": "Application",
                "metadata": {"name": "release-probe", "namespace": "argocd"},
                "spec": {
                    "project": "release-lab",
                    "source": {
                        "repoURL": repo_url,
                        "targetRevision": "main",
                        "path": "release",
                    },
                    "destination": {
                        "server": "https://kubernetes.default.svc",
                        "namespace": NAMESPACE,
                    },
                    "syncPolicy": {
                        "automated": {
                            "prune": True,
                            "selfHeal": True,
                            "allowEmpty": False,
                        },
                        "retry": {
                            "limit": 1,
                            "backoff": {
                                "duration": "3s",
                                "factor": 2,
                                "maxDuration": "10s",
                            },
                        },
                    },
                },
            },
        ],
    }
