import copy
import json
import unittest
from pathlib import Path

from scripts.manifests import application, guardrails, workload

ROOT = Path(__file__).resolve().parents[1]
IMAGE = json.loads((ROOT / "tools.lock.json").read_bytes())["images"]["python"]


class ManifestContractTests(unittest.TestCase):
    def deployment(self, **kwargs):
        return workload(IMAGE, **kwargs)["items"][2]

    def test_rollout_keeps_available_replicas_and_bounds_surge(self):
        spec = self.deployment()["spec"]
        self.assertEqual(spec["replicas"], 2)
        self.assertEqual(
            spec["strategy"]["rollingUpdate"], {"maxSurge": 1, "maxUnavailable": 0}
        )
        self.assertLessEqual(spec["progressDeadlineSeconds"], 60)

    def test_probe_failure_changes_readiness_not_liveness(self):
        healthy = self.deployment(release="v2")
        broken = self.deployment(release="v3-broken", fail_readiness=True)
        a, b = (
            healthy["spec"]["template"]["spec"]["containers"][0],
            broken["spec"]["template"]["spec"]["containers"][0],
        )
        self.assertEqual(a["readinessProbe"], b["readinessProbe"])
        self.assertEqual(a["livenessProbe"], b["livenessProbe"])
        self.assertEqual(b["env"][1]["value"], "true")

    def test_workload_has_no_mounted_api_identity(self):
        spec = self.deployment()["spec"]["template"]["spec"]
        self.assertFalse(spec["automountServiceAccountToken"])
        self.assertTrue(spec["securityContext"]["runAsNonRoot"])
        self.assertEqual(
            spec["containers"][0]["securityContext"]["capabilities"]["drop"], ["ALL"]
        )
        self.assertTrue(
            spec["containers"][0]["securityContext"]["readOnlyRootFilesystem"]
        )

    def test_application_project_has_exact_source_and_destination(self):
        url = "http://192.0.2.10:8080/release.git"
        project, app = application(url)["items"]
        self.assertEqual(project["spec"]["sourceRepos"], [url])
        self.assertEqual(project["spec"]["clusterResourceWhitelist"], [])
        self.assertEqual(project["spec"]["destinations"][0]["namespace"], "release-lab")
        self.assertTrue(app["spec"]["syncPolicy"]["automated"]["selfHeal"])
        self.assertFalse(app["spec"]["syncPolicy"]["automated"]["allowEmpty"])

    def test_reader_role_never_grants_mutation_or_secrets(self):
        role = next(item for item in guardrails()["items"] if item["kind"] == "Role")
        for rule in role["rules"]:
            self.assertEqual(set(rule["verbs"]), {"get", "list", "watch"})
            self.assertNotIn("secrets", rule["resources"])
            self.assertNotIn("*", rule["resources"])

    def test_scale_subresource_has_its_own_admission_contract(self):
        policy = next(
            item
            for item in guardrails()["items"]
            if item["kind"] == "ValidatingAdmissionPolicy"
            and item["metadata"]["name"].endswith("scale-contract")
        )
        self.assertEqual(
            policy["spec"]["matchConstraints"]["resourceRules"][0]["resources"],
            ["deployments/scale"],
        )
        self.assertEqual(policy["spec"]["failurePolicy"], "Fail")

    def test_manifest_builds_are_independent(self):
        initial = workload(IMAGE)
        snapshot = copy.deepcopy(initial)
        workload(IMAGE, release="other")["items"][2]["spec"]["replicas"] = 99
        self.assertEqual(initial, snapshot)


if __name__ == "__main__":
    unittest.main()
