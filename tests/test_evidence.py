"""The verifier must reject plausible altered claims while accepting the real execution."""

import copy
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.verify_evidence import verify

ROOT = Path(__file__).resolve().parents[1]


class EvidenceIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = json.loads((ROOT / "evidence/experiment.json").read_bytes())

    def rejects(self, mutate):
        altered = copy.deepcopy(self.source)
        mutate(altered)
        with tempfile.TemporaryDirectory(
            prefix="altered-evidence-", dir=ROOT / ".runtime"
        ) as folder:
            target = Path(folder) / "altered.json"
            target.write_text(json.dumps(altered), encoding="utf-8")
            with self.assertRaises(AssertionError):
                verify(ROOT, target)

    def test_original_evidence_passes(self):
        self.assertTrue(verify(ROOT)["passed"])

    def test_forged_manifest_is_rejected_against_git_object(self):
        self.rejects(
            lambda data: data["revisions"][0]["manifest"]["items"][2]["spec"].update(
                replicas=9
            )
        )

    def test_forged_manifest_fingerprint_is_rejected(self):
        self.rejects(lambda data: data["revisions"][0].update(manifest_sha256="0" * 64))

    def isolated_evidence(self, target):
        for relative in (
            "tools.lock.json",
            "vendor/argocd-core-install.yaml",
            "evidence/experiment.json",
            "evidence/release-fixture.bundle",
        ):
            output = target / relative
            output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, output)
        shutil.copytree(ROOT / "evidence/snapshots", target / "evidence/snapshots")

    def test_corrupted_actual_git_bundle_is_rejected(self):
        with tempfile.TemporaryDirectory(
            prefix="corrupt-bundle-", dir=ROOT / ".runtime"
        ) as folder:
            target = Path(folder)
            self.isolated_evidence(target)
            bundle = target / "evidence/release-fixture.bundle"
            payload = bytearray(bundle.read_bytes())
            payload[payload.index(b"PACK") + 20] ^= 0xFF
            bundle.write_bytes(payload)
            with self.assertRaises((AssertionError, subprocess.CalledProcessError)):
                verify(target)

    def test_altered_raw_readiness_snapshot_is_rejected(self):
        with tempfile.TemporaryDirectory(
            prefix="altered-snapshot-", dir=ROOT / ".runtime"
        ) as folder:
            target = Path(folder)
            self.isolated_evidence(target)
            path = target / "evidence/snapshots/baseline-v1.json"
            snapshot = json.loads(path.read_bytes())
            snapshot["deployment"]["status"]["readyReplicas"] = 99
            path.write_text(json.dumps(snapshot), encoding="utf-8")
            with self.assertRaises(AssertionError):
                verify(target)

    def test_forged_revert_parent_is_rejected(self):
        self.rejects(lambda data: data["revisions"][3].update(parents=[]))

    def test_fake_drift_acknowledgement_is_rejected(self):
        self.rejects(
            lambda data: data["drift"]["patch_response"]["spec"].update(replicas=2)
        )

    def test_claiming_ready_broken_pod_is_rejected(self):
        def alter(data):
            failed = [
                row
                for row in data["observations"]
                if row["phase"] == "failed-readiness-rollout"
            ][-1]
            next(pod for pod in failed["pods"] if pod["release"] == "v3-broken")[
                "ready"
            ] = True

        self.rejects(alter)

    def test_false_service_release_is_rejected(self):
        self.rejects(
            lambda data: data["traffic"][2]["responses"][0].update(release="v3-broken")
        )

    def test_unauthorized_write_cannot_be_reported_as_allowed(self):
        self.rejects(lambda data: data["rbac"][1].update(http_status=200))

    def test_kept_cluster_cannot_pass_final_teardown_gate(self):
        self.rejects(lambda data: data.update(cleanup_requested=False))


if __name__ == "__main__":
    unittest.main()
