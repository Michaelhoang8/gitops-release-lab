"""Cross-check the exported Kubernetes observations against actual Git objects and API responses."""

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def verify(root=ROOT, evidence=None):
    evidence = evidence or root / "evidence/experiment.json"
    data = json.loads(evidence.read_bytes())
    checks = []

    def check(condition, name):
        if not condition:
            raise AssertionError(name)
        checks.append(name)

    check(data["success"] is True, "experiment completed successfully")
    check(
        data["cleanup_requested"] is True,
        "final recorded run requested owned-resource teardown",
    )
    check(
        all(row["passed"] is True for row in data["checks"]),
        "every runtime assertion passed",
    )
    check(
        data["kubernetes_version"] == "v1.36.4",
        "actual Kubernetes version matches pinned version",
    )
    check(data["argocd_version"] == "v3.6.3", "Argo version recorded")
    revisions = data["revisions"]
    check(
        len(revisions) == 6 and len({row["sha"] for row in revisions}) == 6,
        "six distinct real Git revisions",
    )
    root.joinpath(".runtime").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="verify-bundle-", dir=root / ".runtime"
    ) as temporary:
        target = Path(temporary) / "fixture.git"
        subprocess.run(
            [
                "git",
                "clone",
                "--bare",
                str(root / "evidence/release-fixture.bundle"),
                str(target),
            ],
            check=True,
            capture_output=True,
            timeout=30,
        )
        subprocess.run(
            ["git", "--git-dir", str(target), "fsck", "--strict"],
            check=True,
            capture_output=True,
            timeout=30,
        )
        checks.append("Git bundle objects pass git fsck --strict")
        for index, row in enumerate(revisions):
            check(
                bool(re.fullmatch(r"[a-f0-9]{40}", row["sha"])),
                "full Git object ID: " + row["sha"][:12],
            )
            commit = (
                subprocess.check_output(
                    [
                        "git",
                        "--git-dir",
                        str(target),
                        "show",
                        "-s",
                        "--format=%P",
                        row["sha"],
                    ],
                    text=True,
                )
                .strip()
                .split()
            )
            check(commit == row["parents"], "actual commit parents: " + row["sha"][:12])
            check(
                commit == ([] if index == 0 else [revisions[index - 1]["sha"]]),
                "linear fixture history: " + row["sha"][:12],
            )
            payload = subprocess.check_output(
                [
                    "git",
                    "--git-dir",
                    str(target),
                    "show",
                    row["sha"] + ":release/workload.json",
                ]
            )
            check(
                hashlib.sha256(payload).hexdigest() == row["manifest_sha256"],
                "committed manifest fingerprint: " + row["sha"][:12],
            )
            check(
                json.loads(payload) == row["manifest"],
                "exported intent equals actual committed object: " + row["sha"][:12],
            )
    check(
        revisions[3]["reverts"] == revisions[2]["sha"],
        "failed-readiness recovery is the recorded Git revert",
    )
    check(
        revisions[5]["reverts"] == revisions[4]["sha"],
        "policy recovery is the recorded Git revert",
    )
    check(
        revisions[1]["manifest"]
        == revisions[3]["manifest"]
        == revisions[5]["manifest"],
        "both reverts restore identical healthy v2 intent",
    )
    observations = data["observations"]
    check(
        [row["sequence"] for row in observations]
        == list(range(1, len(observations) + 1)),
        "observation sequence is contiguous",
    )
    check(
        all(a["at_ms"] <= b["at_ms"] for a, b in zip(observations, observations[1:])),
        "monotonic observation timing",
    )

    def final(phase):
        rows = [row for row in observations if row["phase"] == phase]
        check(bool(rows), "phase has actual observations: " + phase)
        return rows[-1]

    for phase, revision_index in [
        ("baseline-v1", 0),
        ("release-v2", 1),
        ("git-revert-recovery", 3),
        ("policy-rejection-recovery", 5),
    ]:
        row = final(phase)
        check(
            row["git_revision"] == revisions[revision_index]["sha"]
            and row["sync"] == "Synced"
            and row["health"] == "Healthy",
            phase + ": exact Git revision reconciled healthy",
        )
        check(
            row["ready_replicas"] == row["updated_replicas"] == 2,
            phase + ": two current ready replicas",
        )
        snapshot = json.loads(
            (root / "evidence/snapshots" / (phase + ".json")).read_bytes()
        )
        check(
            snapshot["application"]["status"]["sync"]["revision"]
            == row["git_revision"],
            phase + ": raw Application snapshot agrees",
        )
        check(
            snapshot["deployment"]["status"]["readyReplicas"] == row["ready_replicas"],
            phase + ": raw Deployment snapshot agrees",
        )
    drift = [row for row in observations if row["phase"] == "drift-self-heal"]
    check(
        data["drift"]["patch_response"]["spec"]["replicas"] == 3
        and drift[-1]["desired_replicas"] == 2,
        "atomic API response acknowledged three replicas, later observation recovered two",
    )
    check(
        data["drift"]["patch_response"]["metadata"]["resourceVersion"]
        != data["drift"]["recovered_resource_version"],
        "reconciled Deployment has a new resource version after the drift write",
    )
    check(
        all(row["git_revision"] == revisions[1]["sha"] for row in drift),
        "drift self-heal did not use a new Git commit",
    )
    failed = final("failed-readiness-rollout")
    check(
        failed["git_revision"] == revisions[2]["sha"]
        and failed["health"] == "Degraded",
        "actual broken Git revision became Degraded",
    )
    check(
        any(
            condition.get("reason") == "ProgressDeadlineExceeded"
            for condition in failed["deployment_conditions"]
        ),
        "Kubernetes declared ProgressDeadlineExceeded",
    )
    ready_names = {
        pod["name"] for pod in failed["pods"] if pod["ready"] and pod["release"] == "v2"
    }
    check(
        len(ready_names) == 2 and set(failed["ready_endpoints"]) == ready_names,
        "failed rollout routes only to the two ready old v2 pods",
    )
    check(
        all(
            not pod["ready"] for pod in failed["pods"] if pod["release"] == "v3-broken"
        ),
        "broken replacement pods were not ready",
    )
    rejected = final("unsafe-git-revision")
    check(
        rejected["operation"] == "Failed"
        and "pinned by digest" in rejected["operation_message"],
        "unsafe Git revision failed actual controller synchronization",
    )
    check(rejected["ready_replicas"] == 2, "policy failure retained two ready replicas")
    check(
        len(data["admission"]) == 8
        and all(row["exit_code"] != 0 for row in data["admission"]),
        "eight real admission negatives were rejected",
    )
    check(
        {row["operation"]: row["http_status"] for row in data["rbac"]}
        == {"list-pods": 200, "patch-deployment": 403, "list-secrets": 403},
        "real service-account token has read-only authorization",
    )
    check(len(data["traffic"]) == 6, "six measured Service request batches")
    for batch in data["traffic"]:
        check(
            len(batch["responses"]) == 12,
            batch["phase"] + ": twelve actual HTTP responses",
        )
        check(
            all(
                row["release"] == batch["expected_release"]
                and row["traffic"] == "generated-local-test"
                for row in batch["responses"]
            ),
            batch["phase"] + ": measured release identity matches expectation",
        )
    lock = json.loads((root / "tools.lock.json").read_bytes())
    check(
        hashlib.sha256(
            (root / lock["argocd_manifest"]["path"]).read_bytes()
        ).hexdigest()
        == lock["argocd_manifest"]["sha256"],
        "vendored controller manifest checksum",
    )
    return {
        "passed": True,
        "checks": len(checks),
        "check_names": checks,
        "experiment_sha256": hashlib.sha256(evidence.read_bytes()).hexdigest(),
        "git_bundle_sha256": hashlib.sha256(
            (root / "evidence/release-fixture.bundle").read_bytes()
        ).hexdigest(),
        "method": "Actual Git object validation with git fsck and manifest comparison; independent Kubernetes observation/response consistency checks",
        "limits": "Recorded samples are not a proof of continuous availability or production security.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence", type=Path)
    args = parser.parse_args()
    report = verify(evidence=args.evidence)
    (ROOT / "evidence/verification.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        json.dumps(
            {key: value for key, value in report.items() if key != "check_names"},
            indent=2,
        )
    )
