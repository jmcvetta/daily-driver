#!/usr/bin/env python3
"""Exercise release-catalog URLs and pinned revisions with a real, isolated Omp CLI."""

import functools
import hashlib
import http.server
import json
import os
from pathlib import Path
import runpy
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest


SCRIPTS = Path(__file__).resolve().parent
REPO = "fixture/catalog-plugin"
PLUGIN = "daily-driver@daily-driver"
VERSIONS = ("1.0.0", "1.1.0")
TARGETS = ("x86_64-unknown-linux-musl", "aarch64-unknown-linux-musl")


class ReleaseHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.partition("?")[0]
        if path == f"/{REPO}/releases/latest/download/marketplace.json" and self.server.latest:
            if self.server.latest_requests == 0:
                self.send_error(404)
                return
            if self.server.latest_requests is not None:
                self.server.latest_requests -= 1
            self.redirect(f"/{REPO}/releases/download/v{self.server.latest}/marketplace.json")
            return
        prefix = f"/{REPO}/releases/download/v"
        if path.startswith(prefix):
            version, _, asset = path[len(prefix):].partition("/")
            if version in self.server.published and asset in self.server.releases[version]:
                self.redirect(f"https://localhost:{self.server.server_port}/assets/{version}/{asset}?token=fixture")
                return
        if path.startswith("/assets/"):
            version, _, asset = path.removeprefix("/assets/").partition("/")
            if version in self.server.published and asset in self.server.releases[version]:
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.end_headers()
                self.wfile.write(self.server.releases[version][asset])
                return
        self.send_error(404)

    def redirect(self, location):
        self.send_response(302)
        self.send_header("Location", location)
        self.end_headers()

    def log_message(self, *_args):
        pass


def source_catalog(version):
    return {
        "name": "daily-driver",
        "owner": {"name": "Fixture"},
        "plugins": [
            {"name": "daily-driver", "version": version, "source": "./"},
            {"name": "worktrunk", "source": {"source": "github", "repo": "fixture/worktrunk"}},
        ],
    }


class OmpReleaseCatalogTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="dd-omp-catalog-")))
        self.omp = shutil.which("omp")
        self.assertIsNotNone(self.omp, "Omp CLI is required")
        self.home = self.root / "home"
        self.home.mkdir()
        self.project = self.root / "project"
        self.project.mkdir()
        self.repo = self.root / "source"
        self.repo.mkdir()
        self.env = {
            "PATH": os.environ["PATH"], "HOME": str(self.home), "NO_COLOR": "1",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_COUNT": "3",
            "GIT_CONFIG_KEY_0": f"url.{self.repo.as_uri()}.insteadOf",
            "GIT_CONFIG_VALUE_0": f"https://github.com/{REPO}.git",
            "GIT_CONFIG_KEY_1": f"url.{self.repo.as_uri()}.insteadOf",
            "GIT_CONFIG_VALUE_1": f"https://github.com/{REPO}/",
            "GIT_CONFIG_KEY_2": f"url.{self.repo.as_uri()}.insteadOf",
            "GIT_CONFIG_VALUE_2": f"git@github.com:{REPO}.git",
        }
        git = functools.partial(self.command, "git", cwd=self.repo)
        git("init", "-q")
        git("config", "user.name", "Fixture")
        git("config", "user.email", "fixture@example.test")
        manifest_dir = self.repo / ".omp-plugin"
        manifest_dir.mkdir()
        claude = self.repo / ".claude-plugin"
        claude.mkdir()
        (manifest_dir / "marketplace.json").write_text(json.dumps(source_catalog(VERSIONS[0])))
        self.releases = {}
        self.revisions = {}
        generate = runpy.run_path(str(SCRIPTS / "publish-rmb.py"))["marketplace"]
        generate.__globals__["REPO"] = REPO
        for version in VERSIONS:
            manifest = json.dumps({"name": "daily-driver", "version": version})
            (manifest_dir / "plugin.json").write_text(manifest)
            (claude / "plugin.json").write_text(manifest)
            (claude / "marketplace.json").write_text(json.dumps(source_catalog(version)))
            (self.repo / "revision.txt").write_text(version)
            git("add", "--", ".omp-plugin", ".claude-plugin", "revision.txt")
            git("commit", "-qm", f"Fixture {version}")
            revision = git("rev-parse", "HEAD").stdout.strip()
            self.revisions[version] = revision
            cwd = Path.cwd()
            try:
                os.chdir(self.repo)
                marketplace = generate(f"v{version}", revision)
            finally:
                os.chdir(cwd)
            assets = self.releases[version] = {"marketplace.json": marketplace}
            for target in TARGETS:
                name = f"rmb-{target}"
                binary = f"{revision} {target}\n".encode()
                assets[name] = binary
                assets[f"{name}.sha256"] = f"{hashlib.sha256(binary).hexdigest()}  {name}\n".encode()
        cert = self.root / "cert.pem"
        key = self.root / "key.pem"
        self.command("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                     "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1",
                     "-keyout", str(key), "-out", str(cert))
        self.env["NODE_EXTRA_CA_CERTS"] = str(cert)
        self.env["SSL_CERT_FILE"] = str(cert)
        self.server = self.enterContext(http.server.ThreadingHTTPServer(("127.0.0.1", 0), ReleaseHandler))
        self.server.latest = None
        self.server.latest_requests = None
        self.server.published = set()
        self.server.releases = {}
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        self.server.socket = tls.wrap_socket(self.server.socket, server_side=True)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.shutdown)
        self.origin = f"https://127.0.0.1:{self.server.server_port}/{REPO}/releases"
        self.url = f"{self.origin}/latest/download/marketplace.json"

    def command(self, *args, cwd=None, ok=True):
        result = subprocess.run(args, cwd=cwd or self.project, env=self.env, text=True,
                                capture_output=True, timeout=25, check=False)
        if ok:
            self.assertEqual(result.returncode, 0, f"{args}: {result.stdout}{result.stderr}")
        return result

    def plugin(self, *args, profile="fixture", ok=True):
        return self.command(self.omp, "--profile", profile, "plugin", *args, ok=ok)

    def entries(self, profile="fixture"):
        listing = json.loads(self.plugin("list", "--json", profile=profile).stdout)
        return {entry["scope"]: entry for item in listing["marketplace"] if item["id"] == PLUGIN
                for entry in item["entries"]}

    def assert_installed(self, version, *, profile="fixture", scopes=("user",)):
        entries = self.entries(profile)
        self.assertEqual(set(entries), set(scopes))
        for entry in entries.values():
            self.assertEqual(entry["version"], version)
            self.assertEqual((Path(entry["installPath"]) / "revision.txt").read_text(), version)

    def assert_assets(self, version, profile="fixture"):
        path = self.entries(profile)["user"]["installPath"]
        result = self.command(
            sys.executable, "-c",
            """
from pathlib import Path
import runpy, sys
module = runpy.run_path(sys.argv[1])
def download(url, limit):
    return module["_fetch"](sys.argv[3] + "/download/" + url.split("/download/")[1], limit)
data, _, _ = module["acquire"](Path(sys.argv[2]), download)
print(data.decode().strip())
""",
            str(SCRIPTS / "rmb_release.py"), path, self.origin,
        )
        revision, target = result.stdout.split()
        self.assertEqual(revision, self.revisions[version])
        self.assertIn(target, TARGETS)

    def setup_plugin(self, action, profile="fixture", ok=True, fail_verification=False):
        return self.command(
            sys.executable, "-c",
            """
import runpy, sys
module = runpy.run_path(sys.argv[1])
update = module["update_plugin"]
run_omp = module["run_omp"]
added = False
injected = False
def run_fixture_omp(omp, args, *, echo=True):
    global added, injected
    if sys.argv[7] == "True" and added and not injected and args == ["plugin", "marketplace", "list"]:
        injected = True
        raise module["SetupError"]("fixture verification failure")
    result = run_omp(omp, ["--profile", sys.argv[6], *args], echo=echo)
    added = added or args == ["plugin", "marketplace", "add", sys.argv[4]]
    return result
env = update.__globals__
env.update(MARKETPLACE_REPO=sys.argv[3], MARKETPLACE_SOURCE=sys.argv[4],
           LEGACY_MARKETPLACE_SOURCES={sys.argv[3]}, run_omp=run_fixture_omp)
try:
    update(sys.argv[2], sys.argv[5])
except module["SetupError"] as error:
    sys.exit(str(error))
""",
            str(SCRIPTS / "setup-omp-daily-driver.py"), self.omp, REPO, self.url, action, profile,
            str(fail_verification), ok=ok,
        )

    def publish(self, version):
        self.server.releases[version] = self.releases[version].copy()
        self.server.published.add(version)
        self.server.latest = version

    def test_redirects_pinned_upgrades_and_cached_catalog(self):
        old, new = VERSIONS
        missing = self.setup_plugin("install", ok=False)
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("first complete catalog release", missing.stderr)
        self.assertFalse(self.entries())
        self.publish(old)
        self.plugin("marketplace", "add", self.url)
        self.plugin("marketplace", "add", self.url, profile="cached")
        self.plugin("install", PLUGIN)
        self.assert_installed(old)
        for scenario, incomplete in (
            ("draft before either build", {}),
            ("x86 build failed", {k: v for k, v in self.releases[new].items() if "aarch64" in k}),
            ("arm build failed", {k: v for k, v in self.releases[new].items() if "x86_64" in k}),
            ("partial upload", {"marketplace.json": self.releases[new]["marketplace.json"]}),
            ("checksum mismatch", {**self.releases[new], f"rmb-{TARGETS[0]}.sha256": b"wrong"}),
        ):
            with self.subTest(scenario=scenario):
                self.server.releases[new] = incomplete
                self.plugin("marketplace", "update", "daily-driver")
                self.assertIn(f"daily-driver@{old}", self.plugin("discover", "daily-driver").stdout)
        self.publish(new)
        self.plugin("marketplace", "update", "daily-driver")
        self.plugin("upgrade", PLUGIN)
        self.assert_installed(new)
        self.assert_assets(new)
        self.setup_plugin("install", profile="fresh")
        self.assert_installed(new, profile="fresh")
        self.assert_assets(new, profile="fresh")
        self.plugin("install", PLUGIN, profile="cached")
        self.assert_installed(old, profile="cached")
        self.assert_assets(old, profile="cached")
        print(f"Omp followed the HTTPS release redirects and installed {self.revisions[old]} then {self.revisions[new]}; cached catalog kept {old}")

    def test_setup_preserves_scopes_and_repeats_migration(self):
        old, new = VERSIONS
        self.plugin("marketplace", "add", REPO)
        self.plugin("install", PLUGIN)
        self.plugin("install", PLUGIN, "--scope", "project")
        self.plugin("disable", PLUGIN, "--scope", "project")
        before = self.entries()
        missing = self.setup_plugin("upgrade", ok=False)
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("first complete catalog release", missing.stderr)
        self.assertEqual(self.entries(), before)
        self.assertIn(REPO, self.plugin("marketplace", "list").stdout)

        self.publish(old)
        self.assertNotEqual(self.plugin("marketplace", "add", self.url, ok=False).returncode, 0)
        self.setup_plugin("upgrade")
        self.assertIn(self.url, self.plugin("marketplace", "list").stdout)
        self.assert_installed(old, scopes=("user", "project"))
        self.assertFalse(self.entries()["project"]["enabled"])

        self.publish(new)
        self.setup_plugin("upgrade")
        self.assert_installed(new, scopes=("user", "project"))
        self.assertFalse(self.entries()["project"]["enabled"])

    def test_failed_registration_restores_repository(self):
        old, _ = VERSIONS
        self.plugin("marketplace", "add", REPO)
        self.plugin("install", PLUGIN)
        before = self.entries()
        self.publish(old)
        self.server.latest_requests = 1
        failed = self.setup_plugin("upgrade", ok=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("marketplace add", failed.stderr)
        self.assertNotIn("could not restore", failed.stderr)
        registration = self.plugin("marketplace", "list").stdout
        self.assertIn(REPO, registration)
        self.assertNotIn(self.url, registration)
        self.assertEqual(self.entries(), before)

    def test_failed_verification_rolls_back_successful_registration(self):
        self.publish(VERSIONS[0])
        for profile, action, previous in (("fixture", "upgrade", REPO), ("fresh", "install", None)):
            with self.subTest(action=action):
                if previous is not None:
                    self.plugin("marketplace", "add", previous, profile=profile)
                    self.plugin("install", PLUGIN, profile=profile)
                before = self.entries(profile)
                failed = self.setup_plugin(action, profile, ok=False, fail_verification=True)
                self.assertNotEqual(failed.returncode, 0)
                self.assertIn("fixture verification failure", failed.stderr)
                self.assertNotIn("could not restore", failed.stderr)
                registration = self.plugin("marketplace", "list", profile=profile).stdout
                self.assertNotIn(self.url, registration)
                self.assertIn(previous or "No marketplaces configured", registration)
                self.assertEqual(self.entries(profile), before)

    def test_legacy_marketplace_source_spellings(self):
        module = runpy.run_path(str(SCRIPTS / "setup-omp-daily-driver.py"))
        canonical = module["canonical_github_repo"]
        is_legacy = module["is_legacy_marketplace_source"]
        for source in (
            "jmcvetta/daily-driver",
            "https://github.com/jmcvetta/daily-driver",
            "https://github.com/jmcvetta/daily-driver/",
            "https://github.com/jmcvetta/daily-driver.git",
            "https://github.com/Jmcvetta/Daily-Driver/",
            "git@github.com:jmcvetta/daily-driver.git",
            "git@github.com:jmcvetta/daily-driver",
            "ssh://git@github.com/jmcvetta/daily-driver.git",
            "  git@github.com:jmcvetta/daily-driver.git  ",
        ):
            with self.subTest(source=source):
                self.assertTrue(is_legacy(source))
        for source in (
            "https://github.com/someone-else/daily-driver",
            "git@github.com:jmcvetta/daily-driver-fork.git",
            "/home/jmcvetta/projects/daily-driver",
            "git@gitlab.com:jmcvetta/daily-driver.git",
        ):
            with self.subTest(source=source):
                self.assertFalse(is_legacy(source))
        self.assertIsNone(canonical("https://github.com/jmcvetta"))
        self.assertIsNone(canonical("/home/jmcvetta/projects/daily-driver"))

    def test_equivalent_repository_urls_migrate(self):
        old, _ = VERSIONS
        self.publish(old)
        for profile, source in (
            ("https-slash", f"https://github.com/{REPO}/"),
            ("ssh-url", f"git@github.com:{REPO}.git"),
        ):
            with self.subTest(source=source):
                self.plugin("marketplace", "add", source, profile=profile)
                self.plugin("install", PLUGIN, profile=profile)
                self.setup_plugin("upgrade", profile=profile)
                self.assertIn(self.url, self.plugin("marketplace", "list", profile=profile).stdout)
                self.assert_installed(old, profile=profile)

    def test_custom_registration_is_untouched(self):
        old, _ = VERSIONS
        self.publish(old)
        self.plugin("marketplace", "add", str(self.repo))
        self.plugin("install", PLUGIN)
        before = self.entries()
        custom = self.setup_plugin("upgrade", ok=False)
        self.assertNotEqual(custom.returncode, 0)
        self.assertIn("custom marketplace source", custom.stderr)
        self.assertIn(str(self.repo), custom.stderr)
        self.assertIn("omp plugin marketplace update daily-driver", custom.stderr)
        self.assertIn("omp plugin upgrade daily-driver@daily-driver", custom.stderr)
        self.assertIn("omp plugin marketplace remove daily-driver", custom.stderr)
        self.assertIn("marketplace add", custom.stderr)
        self.assertIn(str(self.repo), self.plugin("marketplace", "list").stdout)
        self.assertEqual(self.entries(), before)


if __name__ == "__main__":
    unittest.main()
