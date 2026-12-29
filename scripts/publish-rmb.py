#!/usr/bin/env python3
"""Validate and publish the complete immutable rmb release asset set."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

TARGETS = (
    "x86_64-unknown-linux-musl",
    "aarch64-unknown-linux-musl",
    "x86_64-apple-darwin",
    "aarch64-apple-darwin",
)
REPO = "jmcvetta/daily-driver"


def run(*args: str) -> bytes:
    return subprocess.check_output(args)


def validate_identity(tag: str, sha: str) -> None:
    if not re.fullmatch(r"v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", tag):
        raise ValueError("expected an exact v<major>.<minor>.<patch> tag")
    version = json.loads(Path(".claude-plugin/plugin.json").read_text())["version"]
    if tag != "v" + version:
        raise ValueError("tag does not match plugin version")
    head = run("git", "rev-parse", "HEAD^{commit}").decode().strip()
    tagged = run("git", "rev-parse", f"refs/tags/{tag}^{{commit}}").decode().strip()
    if head != sha or tagged != sha:
        raise ValueError("checkout, exact tag and release commit differ")


def assets(directory: Path) -> dict[str, bytes]:
    expected = {}
    for target in TARGETS:
        name = "rmb-" + target
        binary = (directory / name).read_bytes()
        if not binary:
            raise ValueError(f"empty executable: {name}")
        checksum = f"{hashlib.sha256(binary).hexdigest()}  {name}\n".encode()
        if (directory / (name + ".sha256")).read_bytes() != checksum:
            raise ValueError(f"invalid checksum: {name}")
        expected[name] = binary
        expected[name + ".sha256"] = checksum
    return expected


def inventory(tag: str) -> dict:
    release = json.loads(run("gh", "api", f"repos/{REPO}/releases/tags/{tag}"))
    if release.get("tag_name") != tag or release.get("draft") or release.get("prerelease"):
        raise ValueError("release identity or state mismatch")
    pages = run("gh", "api", "--paginate", "--slurp", f"repos/{REPO}/releases/{release['id']}/assets?per_page=100")
    found = {}
    for page in json.loads(pages):
        for item in page:
            name = item["name"]
            if name in found:
                raise ValueError(f"duplicate asset: {name}")
            found[name] = item
    return found


def verify_existing(found: dict, expected: dict[str, bytes]) -> None:
    for name, data in expected.items():
        if name in found:
            item = found[name]
            if item.get("state") != "uploaded":
                raise ValueError(f"asset is not uploaded: {name}")
            actual = run("gh", "api", "-H", "Accept: application/octet-stream", f"repos/{REPO}/releases/assets/{item['id']}")
            if actual != data:
                raise ValueError(f"released asset differs: {name}; never overwrite it")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    validate_identity(args.tag, args.sha)
    expected = assets(args.directory)
    if not args.publish:
        print("Identity and complete checksum set validated; no release writes")
        return
    found = inventory(args.tag)
    verify_existing(found, expected)
    for name in expected:
        if name not in found:
            run("gh", "release", "upload", args.tag, str(args.directory / name), "--repo", REPO)
    found = inventory(args.tag)
    if not set(expected).issubset(found):
        raise ValueError("published release inventory is incomplete")
    verify_existing(found, expected)
    print("Published inventory and bytes verified")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError, KeyError) as error:
        print(f"rmb publication failed: {error}", file=sys.stderr)
        sys.exit(1)
