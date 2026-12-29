#!/usr/bin/env python3
"""Preview or publish one verified mechanical conflict for the bound Omp owner."""
from contextlib import contextmanager, nullcontext
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import select
import shutil
import stat
import subprocess
import sys
from urllib.parse import quote
import uuid

from pr_conflict_git import ConflictGit


def load(filename):
    """Load a shipped supervisor component by its installed path."""
    spec = importlib.util.spec_from_file_location(filename, Path(__file__).with_name(filename + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


POLICY = Path("/etc/daily-driver/pr-conflicts.json")
REPO = r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+"
SHA = r"[0-9a-f]{40}"
TOKEN = r"[0-9a-f]{32}"


class Refusal(ValueError):
    """Carry a nonsecret refusal safe to return to the owner."""


class Unresolved(Refusal):
    """Report a persisted write whose remote delivery has not been proved."""


def operator_file(path):
    """Read a file only from a root-owned path outside worker write access."""
    if os.geteuid() == 0:
        raise Refusal("the publisher must run without root privileges")
    path = Path(path)
    if not path.is_absolute() or path != path.resolve():
        raise Refusal("operator policy and Git configuration need absolute, symlink-free paths")
    for entry in (path, *path.parents):
        info = entry.stat()
        if info.st_uid != 0 or info.st_mode & 0o022:
            raise Refusal("operator policy and Git configuration must not be writable by workers")
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor) as reader:
        info = os.fstat(reader.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or info.st_size > 65536:
            raise Refusal("operator policy and Git configuration must be regular operator-owned files")
        return reader.read()


def operator_grant(identity, login, head=None):
    """Read the independent grant on every admission; deny absent or unknown policy."""
    try:
        entry = json.loads(operator_file(POLICY))[identity]
        if set(entry) != {"owners", "heads", "gitConfig"} or login not in entry["owners"]:
            raise ValueError
        if not all(isinstance(entry[field], list) for field in ("owners", "heads")):
            raise ValueError
        if head is not None and head not in entry["heads"]:
            raise ValueError
        path = Path(entry["gitConfig"])
        config = operator_file(path)
        return path, hashlib.sha256(config.encode()).hexdigest()
    except (OSError, KeyError, TypeError, ValueError):
        raise Refusal("repository conflict publication is disabled, revoked, or not authorized for this owner and destination") from None


class GitHubConflict:
    """Observe one PR and return it to draft without granting branch authority."""

    def __init__(self, url):
        match = re.fullmatch(rf"https://(github\.com)/({REPO})/pull/([1-9][0-9]*)", url)
        if not match:
            raise Refusal("an exact github.com PR URL is required")
        self.host, self.repo, self.number = match.groups()
        self.repo = self.repo.lower()
        self.identity = f"{self.host}/{self.repo}/{self.number}"
        self.endpoint = f"/repos/{self.repo}/pulls/{self.number}"

    def api(self, *args):
        """Call fixed GitHub routes without displaying server or credential output."""
        try:
            return json.loads(subprocess.check_output(["gh", "api", "--hostname", self.host, *args],
                                                      stderr=subprocess.DEVNULL, timeout=15))
        except (OSError, ValueError, subprocess.SubprocessError):
            raise Refusal("GitHub evidence or draft transition unavailable") from None

    def login(self):
        """Read the GitHub identity for the existing publication route."""
        login = self.api("--method", "GET", "user").get("login")
        if not isinstance(login, str) or not re.fullmatch(r"[A-Za-z0-9-]+", login):
            raise Refusal("GitHub publisher identity is unavailable")
        return login.lower()

    def observe(self):
        """Resolve the actual head destination, live base tip and open conflict."""
        pr = self.api("--method", "GET", self.endpoint)
        scope = {}
        try:
            if pr["state"] != "open" or pr["merged"] is not False:
                raise Refusal("PR is not open")
            if pr["mergeable"] is not False or pr["mergeable_state"] != "dirty":
                raise Refusal("no confirmed PR conflict; clean updates stay server-side")
            for side in ("head", "base"):
                end = pr[side]
                repo = end["repo"]["full_name"].lower()
                if not re.fullmatch(REPO, repo) or any(part in (".", "..") for part in repo.split("/")):
                    raise ValueError
                if side == "base" and repo != self.repo:
                    raise ValueError
                ref = end["ref"]
                tip = self.api("--method", "GET", f"/repos/{repo}/branches/{quote(ref, safe='')}")["commit"]["sha"]
                if not re.fullmatch(SHA, tip) or (side == "head" and tip != end["sha"]):
                    raise Refusal(f"live PR {side} changed or is unavailable")
                scope.update({f"{side}_repo": f"{self.host}/{repo}", f"{side}_ref": f"refs/heads/{ref}",
                              f"{side}_url": f"https://{self.host}/{repo}.git", f"{side}_sha": tip})
            second = self.api("--method", "GET", self.endpoint)
            if type(pr["draft"]) is not bool or not re.fullmatch(r"[A-Za-z0-9_=-]+", pr["node_id"]):
                raise ValueError
            if any(second.get(field) != pr[field] for field in ("state", "merged", "mergeable", "mergeable_state", "draft", "node_id", "user")):
                raise Refusal("PR changed during inspection")
            for side in ("head", "base"):
                if any(second[side][field] != pr[side][field] for field in ("ref", "sha")) or second[side]["repo"]["id"] != pr[side]["repo"]["id"]:
                    raise Refusal("PR refs changed during inspection")
            if scope["head_url"] == scope["base_url"] and scope["head_ref"] == scope["base_ref"]:
                raise Refusal("PR head is the base destination")
            return scope, pr["draft"], pr["node_id"], pr["user"]["login"].lower()
        except Refusal:
            raise
        except (AttributeError, TypeError, KeyError, ValueError):
            raise Refusal("incomplete or inconsistent PR ref evidence") from None

    def draft(self, node):
        """Confirm GitHub accepted a ready-to-draft transition for the exact PR."""
        result = self.api("graphql", "-f", "query=mutation($id:ID!){convertPullRequestToDraft(input:{pullRequestId:$id}){pullRequest{id isDraft}}}",
                          "-f", f"id={node}")
        try:
            if result.get("errors") or result["data"]["convertPullRequestToDraft"]["pullRequest"] != {"id": node, "isDraft": True}:
                raise ValueError
        except (AttributeError, TypeError, KeyError, ValueError):
            raise Refusal("ready PR could not be verified as draft; no push") from None


def private_dir(path):
    """Create or verify one private, symlink-free publisher-owned directory."""
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if path.resolve() != path or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise Refusal("publisher state needs a private directory outside the task checkout")
    return path


def git_scope(scope):
    """Pass only the pinned ref targets, not repository or PR policy metadata."""
    return {f"{side}_{field}": scope[f"{side}_{field}"] for side in ("head", "base") for field in ("url", "ref", "sha")}


class Publisher:
    """Serialize previews and reconcile the durable exact-head publication receipt."""

    def __init__(self, source, state, authority, request_admission, grant=operator_grant, git=ConflictGit):
        self.source, self.state, self.authority = source, state, authority
        self.request_admission, self.grant, self.git = request_admission, grant, git
        self.record = state / "preview.json"

    def read(self):
        """Read the current attempt; refuse damaged state instead of starting over."""
        try:
            with self.record.open() as reader:
                record = json.load(reader)
            if not re.fullmatch(TOKEN, record["id"]) or record["phase"] not in ("preview", "writing", "published", "refused"):
                raise ValueError
            return record
        except FileNotFoundError:
            return None

    def record_attempt(self, record):
        """Persist admission before the push and retain the exact SHA across failures."""
        pending = self.state / (uuid.uuid4().hex + ".tmp")
        try:
            fd = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w") as writer:
                json.dump(record, writer)
                writer.flush()
                os.fsync(writer.fileno())
            os.replace(pending, self.record)
            fd = os.open(self.state, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            pending.unlink(missing_ok=True)

    def remove_scratch(self, preview):
        """Delete only the scratch path generated for this preview."""
        path = self.state / preview["id"]
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)

    def verify(self, login, expected=None):
        """Read the current remote, repository grant, bound branch and controls."""
        scope, draft, node, creator = self.source.observe()
        config, version = self.grant(scope["base_repo"], login, scope["head_repo"])
        authority = self.authority.verify(scope, login, creator)
        binding = {"scope": scope, "config": version, "authority": authority, "node": node}
        if expected is not None and binding != expected:
            raise Refusal("preview is stale: the owner, grant, PR refs or tips changed")
        return binding, draft, config

    def settle(self, record, config, push=None):
        """Identify confirmed success, confirmed refusal, or unresolved delivery without replay."""
        scope = record["binding"]["scope"]
        try:
            git = self.git(self.state / record["id"], config)
            observed = git.tip(scope["head_url"], scope["head_ref"])
            published = observed == record["commit"] or (observed and observed != scope["head_sha"]
                and git.contains(scope["head_url"], scope["head_ref"], record["commit"], observed))
        except (ValueError, OSError, subprocess.SubprocessError):
            published = False
        if published:
            self.authority.account(record)
            record["phase"] = "published"
            self.record_attempt(record)
            self.remove_scratch(record)
            return {"status": "published", "head": record["commit"], "reviewAndCI": True}
        if push == "refused":
            self.authority.account(record)
            record["phase"] = "refused"
            self.record_attempt(record)
            self.remove_scratch(record)
            raise Refusal("remote refused the expected-head update; no publication was observed")
        raise Unresolved("push delivery unresolved; retry only completion to reconcile the recorded SHA")

    @contextmanager
    def guard(self):
        """Fence replay and share active/shadow publication exclusion where configured."""
        with self.authority.guard(), os.fdopen(os.open(self.state / "mutation", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "r+") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Refusal("a publisher is already running for this PR") from None
            yield

    def execute(self, operation, resolutions=None, preview_id=None, message=None):
        """Execute preview or exact completion under the sole publisher fence."""
        login = self.source.login()
        config, _ = self.grant(f"{self.source.host}/{self.source.repo}", login)
        with self.guard():
            prior = self.read()
            if operation == "complete":
                if prior is None or preview_id != prior["id"]:
                    raise Refusal("unknown or replaced preview")
                recorded = prior["binding"]["authority"]
                if any(recorded.get(field) != self.authority.owner[field]
                       for field in ("session", "registrationId", "issue", "worktree", "branch")):
                    raise Refusal("preview belongs to another PR owner")
                if prior["phase"] == "published":
                    return {"status": "published", "head": prior["commit"], "reviewAndCI": True}
                if prior["phase"] == "writing":
                    return self.settle(prior, config)
                if prior["phase"] != "preview":
                    raise Refusal("preview was refused; inspect a fresh candidate")
                try:
                    binding, draft, config = self.verify(login, prior["binding"])
                    git = self.git(self.state / prior["id"], config)
                    commit = git.commit(prior["parents"], prior["tree"], message)
                except (ValueError, OSError, subprocess.SubprocessError):
                    self.record_attempt({**prior, "phase": "refused"})
                    self.remove_scratch(prior)
                    raise
                binding, draft, config = self.verify(login, binding)
                if not draft:
                    self.request_admission(binding["authority"], "draft")
                    self.source.draft(binding["node"])
                binding, draft, config = self.verify(login, binding)
                if not draft:
                    raise Refusal("PR is not confirmed draft; no push")
                scope = binding["scope"]
                for side in ("base", "head"):
                    if git.tip(scope[f"{side}_url"], scope[f"{side}_ref"]) != scope[f"{side}_sha"]:
                        raise Refusal(f"preview is stale: the live {side} tip changed")
                self.verify(login, binding)
                # A controlling stop commits its own fence without the mutation lock.
                # Recheck after recording intent, then distinguish refusal from a lost reply.
                self.request_admission(binding["authority"], "push")
                _, version = self.grant(scope["base_repo"], login, scope["head_repo"])
                if version != binding["config"]:
                    raise Refusal("publisher configuration changed before publication")
                with self.authority.admission(binding["authority"], scope, commit):
                    self.record_attempt({**prior, "phase": "writing", "commit": commit})
                outcome = git.push(git_scope(scope), commit)
                return self.settle({**prior, "phase": "writing", "commit": commit}, config, outcome)
            if operation != "preview":
                raise Refusal("unknown conflict publication operation")
            if prior and prior["phase"] == "writing":
                raise Refusal("reconcile the outstanding push before preparing another preview")
            binding, _, config = self.verify(login)
            token = uuid.uuid4().hex
            root = private_dir(self.state / token)
            retained = False
            try:
                prepared = self.git(root, config).prepare(git_scope(binding["scope"]), resolutions)
                self.verify(login, binding)
                self.request_admission(binding["authority"], "preview")
                if resolutions is None:
                    return {"status": "conflicts", **prepared}
                if prior:
                    self.remove_scratch(prior)
                self.record_attempt({"id": token, "phase": "preview", "binding": binding,
                                     "parents": prepared["parents"], "tree": prepared["tree"]})
                retained = True
                return {"status": "preview", "previewId": token, **prepared}
            finally:
                if not retained:
                    self.remove_scratch({"id": token})


class OwnerAuthority:
    """Bind legacy or managed work to its existing exact owner and branch."""

    def __init__(self, identity, owner, actor):
        self.identity, self.owner, self.actor = identity, owner, actor
        self.session = owner["session"]
        self.epoch = None

    def guard(self):
        """Share the controller's per-PR exclusion without installing another watch."""
        return self.actor.mutation_guard(self.identity, timeout=2) if self.actor else nullcontext()

    def check_control(self):
        """Observe the existing stop, hold, transfer and expected-head fence."""
        if not self.actor:
            return None
        state = self.actor.ledger.get(self.identity)
        context = json.loads(state["context"])
        control = self.actor.db.execute("SELECT * FROM authorities WHERE identity=?", (self.identity,)).fetchone()
        if (not control or state["held"] or state["stopped"] or control["state"] not in ("active", "shadow")
                or context["session"] != self.session or context["worktree"] != self.owner["worktree"]
                or context["branch"] != self.owner["branch"]
                or control["state"] != self.owner.get("route") or control["epoch"] != self.owner.get("epoch")):
            raise Refusal("PR authority was stopped, held, transferred, or has another owner")
        if control["update_head"] and json.loads(control["update_evidence"] or "{}").get("response") != "conflict":
            raise Refusal("a server update is unresolved")
        current = [control["state"], control["epoch"]]
        if self.epoch is not None and current != self.epoch:
            raise Refusal("PR authority changed during the publisher call")
        return current

    def verify(self, scope, login, creator):
        """Require the existing task branch to push to the exact observed head."""
        self.epoch = self.check_control()
        branch, worktree = self.owner["branch"], self.owner["worktree"]
        try:
            def git(*args):
                return subprocess.check_output(["git", "-C", worktree, *args], timeout=5,
                                               stderr=subprocess.DEVNULL, text=True).rstrip("\n")
            root = Path(worktree)
            metadata = git("rev-parse", "--absolute-git-dir")
            common = git("rev-parse", "--path-format=absolute", "--git-common-dir")
            rows = git("worktree", "list", "--porcelain", "-z").split("\0\0")
            if (root != root.resolve() or metadata == common or not any(
                    {f"worktree {root}", f"branch refs/heads/{branch}"} <= set(row.split("\0")) for row in rows)
                    or f"refs/heads/{branch}" != scope["head_ref"]):
                raise ValueError
            dest = git("rev-parse", "--symbolic-full-name", "@{push}")
            match = re.fullmatch(rf"refs/remotes/([^/]+)/{re.escape(branch)}", dest)
            # Newly published worktrees without a usable upstream do not establish push authority.
            if not match:
                raise ValueError
            remote = git("remote", "get-url", "--push", "--all", match[1])
            prefix = r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
            repo = re.fullmatch(prefix + f"({REPO})", remote)
            if not repo or f"github.com/{repo[1].removesuffix('.git').lower()}" != scope["head_repo"]:
                raise ValueError
            if self.actor:
                state = self.actor.ledger.get(self.identity)
                registered = json.loads(state["context"])
                if (state["owner"].lower() != login or registered.get("worktreeGitDir") != metadata
                        or registered.get("repositoryGitDir") != common):
                    raise ValueError
            elif login != creator or type(self.owner.get("issue")) is not int:
                raise ValueError
        except (AttributeError, ValueError, OSError, subprocess.SubprocessError):
            raise Refusal("task worktree, owner or push branch does not authorize the observed PR head") from None
        return {**self.owner, "store": self.epoch, "gitdir": metadata, "login": login}

    @contextmanager
    def admission(self, expected, scope, commit):
        """Linearize admission with managed stop/hold; an admitted request drains."""
        old_head = scope["head_sha"]
        with self.actor.ledger.transaction() if self.actor else nullcontext():
            if self.check_control() != expected["store"]:
                raise Refusal("PR authority changed before push")
            if self.actor:
                self.actor.db.execute("""UPDATE authorities SET update_head=?,update_started=?,update_evidence=?
                    WHERE identity=?""", (old_head, self.actor.clock(), json.dumps({
                    "expected_head": old_head, "expected_commit": commit, "outcome": "admitted",
                    "head_repo": scope["head_repo"], "head_ref": scope["head_ref"]
                }), self.identity))
            yield

    def account(self, record):
        """Settle only this known exact-head request in the managed drain ledger."""
        if not self.actor:
            return
        with self.actor.ledger.transaction():
            evidence = self.actor.db.execute("SELECT update_evidence FROM authorities WHERE identity=?", (self.identity,)).fetchone()
            if evidence and json.loads(evidence[0] or "{}").get("expected_commit") == record["commit"]:
                self.actor.db.execute("UPDATE authorities SET update_head=NULL,update_started=NULL WHERE identity=?", (self.identity,))


def main():
    """Run only the installed owner's bounded stdin protocol, never caller Git arguments."""
    os.umask(0o077)
    actor = None
    try:
        request = json.loads(sys.stdin.readline(4 * 1024 * 1024))
        source = GitHubConflict(request["url"])
        # Check opt-in before opening the supervisor store or allocating scratch.
        if not POLICY.is_file():
            raise Refusal("repository conflict publication is disabled; no operator policy")
        operator_grant(f"{source.host}/{source.repo}", source.login())
        database = os.environ.get("DAILY_DRIVER_PR_SUPERVISOR")
        if database:
            actor = load("pr-active-supervisor").ActiveSupervisor(database)
        owner = OwnerAuthority(source.identity, request["owner"], actor)
        base = Path.home().resolve() / ".local" / "state"
        records = subprocess.check_output(["git", "-C", owner.owner["worktree"], "worktree", "list", "--porcelain", "-z"],
                                          stderr=subprocess.DEVNULL, timeout=5)
        worktrees = [Path(os.fsdecode(row[len(b"worktree "):])).resolve()
                     for row in records.split(b"\0") if row.startswith(b"worktree ")]
        if not worktrees or any(base.resolve().is_relative_to(worktree) for worktree in worktrees):
            raise Refusal("publisher state overlaps a registered worktree")
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
        parent = private_dir(base / "daily-driver-conflicts")
        state = private_dir(parent / hashlib.sha256(source.identity.encode()).hexdigest())

        def admission(binding, phase):
            print(json.dumps({"admission": binding, "phase": phase}), flush=True)
            if not select.select([sys.stdin], [], [], 20)[0] or sys.stdin.readline(16) != "allow\n":
                raise Refusal("owner admission changed, was held, or stopped")

        publisher = Publisher(source, state, owner, admission)
        print(json.dumps({"result": publisher.execute(request["operation"], request.get("resolutions"),
                                                        request.get("previewId"), request.get("message"))}), flush=True)
    except Unresolved as error:
        print(json.dumps({"refused": str(error), "unresolved": True}), flush=True)
    except ValueError as error:
        print(json.dumps({"refused": str(error)}), flush=True)
    except (OSError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError):
        print(json.dumps({"refused": "publisher could not verify authority, prepare Git state, or account for delivery"}), flush=True)
    finally:
        if actor:
            actor.close()


if __name__ == "__main__":
    main()
