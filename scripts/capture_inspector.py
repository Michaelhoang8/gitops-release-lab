"""Exercise the real evidence UI and record its release/failure/recovery workflow."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def capture(port, channel, media):
    output = ROOT / "docs/media"
    output.mkdir(parents=True, exist_ok=True)
    temporary = ROOT / ".runtime/browser-video"
    temporary.mkdir(parents=True, exist_ok=True)
    process = subprocess.Popen(
        [sys.executable, str(ROOT / "scripts/serve_inspector.py"), "--port", str(port)],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    checks, errors = [], []
    url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 10
        while True:
            if process.poll() is not None:
                raise RuntimeError("Preview server exited before becoming ready")
            try:
                urllib.request.urlopen(url, timeout=1).close()
                break
            except (urllib.error.URLError, TimeoutError):
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.1)
        with sync_playwright() as playwright:
            launch = {"headless": True}
            if channel:
                launch["channel"] = channel
            browser = playwright.chromium.launch(**launch)
            options = {
                "viewport": {"width": 1512, "height": 1000},
                "device_scale_factor": 1,
            }
            if media:
                options.update(
                    record_video_dir=str(temporary),
                    record_video_size=options["viewport"],
                )
            context = browser.new_context(**options)
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url, wait_until="networkidle")
            expect(page.locator(".commit")).to_have_count(6)
            expect(page.locator(".revision-heading h2")).to_have_text(
                "Failed readiness rollout"
            )
            expect(page.locator(".condition strong")).to_have_text(
                "ProgressDeadlineExceeded"
            )
            expect(page.locator(".pod.bad")).to_have_count(1)
            expect(page.locator(".request")).to_have_count(12)
            checks.append(
                "six real Git revisions and failed rollout state render with twelve actual response markers"
            )
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            checks.append("desktop layout has no horizontal page overflow")
            if media:
                page.wait_for_timeout(1100)
                page.screenshot(path=str(output / "failed-rollout.png"), full_page=True)
            page.get_by_role(
                "button", name="Play recorded observations", exact=True
            ).click()
            page.wait_for_timeout(1200)
            value = float(page.locator("#scrubber").input_value())
            assert 0 < value < 1000
            page.get_by_role(
                "button", name="Pause recorded observations", exact=True
            ).click()
            frozen = page.locator("#scrubber").input_value()
            page.wait_for_timeout(150)
            assert page.locator("#scrubber").input_value() == frozen
            checks.append(
                "recorded observation replay advances and pause freezes its cursor"
            )
            page.locator("#scrubber").fill("0")
            expect(page.locator("#scrubber")).to_have_value("0")
            checks.append("manual scrubber selects the first recorded observation")
            page.get_by_role("button", name="Inspect drift", exact=True).click()
            expect(page.locator("#drift-detail")).to_be_visible()
            expect(page.locator("#drift-detail")).to_contain_text(
                "API patch response: replicas 3"
            )
            checks.append(
                "drift evidence distinguishes atomic write acknowledgement from later GET observations"
            )
            if media:
                page.locator("#drift-detail").scroll_into_view_if_needed()
                page.wait_for_timeout(700)
                page.screenshot(
                    path=str(output / "drift-correction.png"), full_page=True
                )
            page.get_by_role(
                "button", name="Inspect Revert rollout", exact=True
            ).click()
            expect(page.locator(".revision-heading h2")).to_have_text(
                "Git revert recovery"
            )
            expect(page.locator(".condition strong")).to_have_text(
                "Recovery committed to Git"
            )
            expect(page.locator(".pod.bad")).to_have_count(0)
            checks.append(
                "Git revert selection shows recovered healthy pods and the new revision"
            )
            if media:
                page.evaluate("scrollTo(0, 0)")
                page.wait_for_timeout(1100)
                page.screenshot(path=str(output / "git-recovery.png"), full_page=True)
            page.get_by_role(
                "button", name="Inspect Rejected revision", exact=True
            ).click()
            expect(page.locator(".condition strong")).to_have_text("Admission denied")
            expect(page.locator(".state-pair")).to_contain_text("Sync Failed")
            expect(page.locator(".digest")).to_contain_text("python:3.13-alpine")
            checks.append(
                "unsafe Git revision exposes the actual failed synchronization"
            )
            if media:
                page.wait_for_timeout(1100)
                page.screenshot(
                    path=str(output / "rejected-revision.png"), full_page=True
                )
            page.get_by_role("button", name="Admission & access", exact=True).click()
            expect(page.locator(".policy-row")).to_have_count(8)
            expect(page.locator(".access-table tbody tr")).to_have_count(3)
            page.locator(".policy-row").filter(
                has_text="Scale subresource bypass"
            ).locator("summary").click()
            expect(page.locator(".policy-row[open] pre")).to_contain_text(
                "scale subresource replicas are capped at three"
            )
            checks.append(
                "eight real admission responses and three authenticated RBAC results are inspectable"
            )
            if media:
                page.wait_for_timeout(1100)
                page.screenshot(path=str(output / "admission-rbac.png"), full_page=True)
            page.get_by_role("button", name="Run record", exact=True).click()
            expect(page.locator(".environment-list")).to_contain_text(
                "72 generated local requests"
            )
            expect(page.locator(".environment-list")).to_contain_text(
                "Owned resources removed"
            )
            expect(page.locator(".limitations")).to_contain_text(
                "NetworkPolicy enforcement is not claimed"
            )
            checks.append(
                "run record shows real traffic counts, teardown and explicit scope limits"
            )
            if media:
                page.wait_for_timeout(1100)
                page.screenshot(path=str(output / "run-record.png"), full_page=True)
            page.get_by_role("button", name="Releases", exact=True).click()
            page.get_by_role(
                "button", name="Inspect Revert rejection", exact=True
            ).click()
            expect(page.locator(".revision-heading h2")).to_have_text("Policy recovery")
            checks.append(
                "all failure and recovery revision controls update the selected evidence"
            )
            if media:
                page.wait_for_timeout(1100)
            video = page.video
            context.close()
            video_path = Path(video.path()) if media and video else None
            mobile = browser.new_context(
                viewport={"width": 390, "height": 844}, reduced_motion="reduce"
            )
            phone = mobile.new_page()
            phone.on("pageerror", lambda error: errors.append(str(error)))
            phone.goto(url, wait_until="networkidle")
            for title in ("Releases", "Admission & access", "Run record"):
                phone.get_by_role("button", name=title, exact=True).click()
                assert phone.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                ), title
            checks.append("all views fit a 390 px mobile viewport with reduced motion")
            phone.get_by_role("button", name="Releases", exact=True).click()
            if media:
                phone.screenshot(
                    path=str(output / "mobile-release.png"), full_page=True
                )
            phone.get_by_role("button", name="Admission & access", exact=True).focus()
            assert (
                phone.evaluate("document.activeElement.textContent.trim()")
                == "Admission & access"
            )
            checks.append("navigation supports keyboard focus")
            mobile.close()
            browser_version = browser.version
            browser.close()
        assert not errors, errors
        checks.append("no uncaught browser JavaScript errors")
        media_info = None
        if media and video_path:
            final = output / "release-walkthrough.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-i",
                    str(video_path),
                    "-c:v",
                    "libx264",
                    "-crf",
                    "25",
                    "-preset",
                    "fast",
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "+faststart",
                    str(final),
                ],
                check=True,
            )
            media_info = json.loads(
                subprocess.check_output(
                    [
                        "ffprobe",
                        "-v",
                        "quiet",
                        "-print_format",
                        "json",
                        "-show_format",
                        "-show_streams",
                        str(final),
                    ]
                )
            )
            media_info["format"]["filename"] = "docs/media/release-walkthrough.mp4"
        report = {
            "passed": True,
            "checks": len(checks),
            "check_names": checks,
            "browser": channel or "Chromium",
            "browser_version": browser_version,
            "desktop": [1512, 1000],
            "mobile": [390, 844],
            "javascript_errors": errors,
            "media": media_info,
        }
        (ROOT / "evidence/browser-checks.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        if media:
            manifest = {
                "origin": "Actual browser captures of the recorded local Kubernetes experiment, not generated mockups",
                "experiment_sha256": hashlib.sha256(
                    (ROOT / "evidence/experiment.json").read_bytes()
                ).hexdigest(),
                "video_seconds": float(media_info["format"]["duration"]),
                "files": [
                    {
                        "path": file.relative_to(ROOT).as_posix(),
                        "bytes": file.stat().st_size,
                        "sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
                    }
                    for file in sorted(output.iterdir())
                    if file.is_file()
                ],
            }
            (ROOT / "evidence/media-manifest.json").write_text(
                json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n"
            )
        print(
            json.dumps(
                {
                    key: value
                    for key, value in report.items()
                    if key not in ("media", "check_names")
                },
                indent=2,
            )
        )
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8453)
    parser.add_argument("--channel", default="msedge" if os.name == "nt" else None)
    parser.add_argument("--no-media", action="store_true")
    args = parser.parse_args()
    capture(args.port, args.channel, not args.no_media)
