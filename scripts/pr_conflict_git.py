"""Isolated Git operations for exact, mechanical PR conflict repair."""

import json
import os
import re
import selectors
import signal
import stat
import subprocess
import tempfile
import time
from array import array
from collections import deque
from contextlib import nullcontext
from pathlib import Path
from urllib.parse import urlsplit


_OID = re.compile(r"[0-9a-f]{40}")
_EXECUTABLE = re.compile(r"/[a-zA-Z0-9_./+\-]+")
_MODES = {b"100644", b"100755"}
_MAX_PATHS = 64
_MAX_TEXT = 128 * 1024
_MAX_STAGE_TEXT = 512 * 1024
_MAX_OUTPUT = 1024 * 1024
_MAX_ALIGNMENT_CELLS = 1_000_000
_MAX_PREVIEW_CELLS = 2_000_000
_TIMEOUT = 45

_SAFE_SETTINGS = (
    ("core.attributesFile", os.devnull),
    ("core.hooksPath", os.devnull),
    ("core.protectHFS", "true"),
    ("core.protectNTFS", "true"),
    ("core.autocrlf", "false"),
    ("credential.interactive", "false"),
    ("http.followRedirects", "false"),
    ("maintenance.auto", "false"),
    ("fetch.fsckObjects", "true"),
    ("gc.auto", "0"),
    ("submodule.recurse", "false"),
    ("rerere.enabled", "false"),
    ("user.useConfigOnly", "true"),
)
_TRANSPORT_SETTINGS = {"credential.helper"}
_COMMIT_SETTINGS = {
    "user.name", "user.email", "user.signingkey", "commit.gpgsign", "gpg.format",
    "gpg.program", "gpg.openpgp.program", "gpg.ssh.program", "gpg.x509.program",
    "core.hookspath",
}
_HOOKS = (
    "pre-commit", "prepare-commit-msg", "commit-msg", "post-commit",
    "post-index-change", "reference-transaction", "pre-push",
)


def _text_bytes(value, limit):
    if not isinstance(value, str) or len(value) > limit or "\0" in value:
        raise ValueError("expected bounded UTF-8 text")
    try:
        raw = value.encode("utf-8")
    except UnicodeError:
        raise ValueError("expected bounded UTF-8 text") from None
    if len(raw) > limit:
        raise ValueError("expected bounded UTF-8 text")
    return raw


def _decode(raw):
    if b"\0" in raw:
        raise ValueError("Git data contains binary content")
    try:
        return raw.decode("utf-8")
    except UnicodeError:
        raise ValueError("Git data is not UTF-8") from None


def _oid(sha):
    if not isinstance(sha, str) or not _OID.fullmatch(sha):
        raise ValueError("invalid Git object ID")
    return sha


def _path(raw):
    path = _decode(raw)
    if (len(raw) > 4096 or "\\" in path or not path.isprintable()
            or any(part.casefold() in {"", ".", "..", ".git"} for part in path.split("/"))):
        raise ValueError(f"unsupported conflict path: {ascii(path)}")
    return path


def _preview(result):
    # Bound what crosses the JSON boundary, including escaped diff and stage text.
    if len(json.dumps(result, separators=(",", ":"))) > _MAX_OUTPUT:
        raise ValueError("Git preview exceeds the size limit")
    return result


def _lines(text):
    # Split only on Git's line separator; preserve CR, Unicode separators and EOF.
    parts = text.split("\n")
    return [line + "\n" for line in parts[:-1]] + (parts[-1:] if parts[-1] else [])


def _edits(original, changed, remaining):
    """Find gaps in the unique longest common subsequence of retained lines."""
    if original == changed:
        return [], remaining
    height, width = len(original), len(changed)
    cells = (height + 1) * (width + 1)
    if cells > min(_MAX_ALIGNMENT_CELLS, remaining):
        raise ValueError("conflict text exceeds the alignment limit")
    # A pair can occur in some optimal alignment exactly when its best prefix
    # and suffix, plus that pair, reach the overall optimum. If there are more
    # such pairs than the optimum length, their locations are ambiguous.
    stride = width + 1
    suffix = array("I", [0]) * ((height + 1) * stride)
    for i in range(height - 1, -1, -1):
        row = i * stride
        for j in range(width - 1, -1, -1):
            suffix[row + j] = (1 + suffix[row + stride + j + 1]
                               if original[i] == changed[j]
                               else max(suffix[row + stride + j], suffix[row + j + 1]))
    optimum = suffix[0]
    matches = []
    before, current = [0] * stride, [0] * stride
    for i, line in enumerate(original):
        for j, other in enumerate(changed):
            if line == other:
                length = before[j] + 1
                if length + suffix[(i + 1) * stride + j + 1] == optimum:
                    matches.append((i, j))
                    if len(matches) > optimum:
                        raise ValueError("conflict line alignment is ambiguous")
                current[j + 1] = length
            else:
                current[j + 1] = max(before[j + 1], current[j])
        before, current = current, before
    edits = []
    old, new = 0, 0
    matches.append((height, width))
    for i, j in matches:
        if (old, new) != (i, j):
            edits.append((old, i, changed[new:j]))
        old, new = i + 1, j + 1
    return edits, remaining - cells


def _mechanical(stages, remaining):
    original = _lines(stages["1"]["text"])
    head, remaining = _edits(original, _lines(stages["2"]["text"]), remaining)
    base, remaining = _edits(original, _lines(stages["3"]["text"]), remaining)
    edits = sorted(head + base, key=lambda edit: edit[:2])
    result = []
    cursor = 0
    insertion = -1
    for start, end, replacement in edits:
        if start < cursor or (start == end == insertion):
            raise ValueError("head and base text edits overlap")
        if start == end:
            insertion = start
        result.extend(original[cursor:start])
        result.extend(replacement)
        cursor = end
    result.extend(original[cursor:])
    return "".join(result), remaining


class ConflictGit:
    """Prepare and publish one bounded repair in an owner-private scratch root."""

    def __init__(self, root, config=None):
        try:
            root = Path(root)
            if root.is_symlink():
                raise ValueError("Git scratch root must not be a symbolic link")
            self.root = root.resolve(strict=True)
            info = self.root.stat()
        except (OSError, RuntimeError, TypeError):
            raise ValueError("Git scratch root is unavailable") from None
        if os.pathsep in str(self.root.parent):
            raise ValueError("Git scratch location is unsupported")
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Git scratch root must be an owner-private directory")
        self.repository = self.root / "objects.git"
        self.checkout = self.root / "checkout"
        self.environment = {
            "PATH": os.defpath,
            "HOME": str(self.root),
            "XDG_CONFIG_HOME": str(self.root),
            "LC_ALL": "C",
            "GIT_CEILING_DIRECTORIES": str(self.root.parent),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_ATTR_NOSYSTEM": "1",
            "GIT_NO_REPLACE_OBJECTS": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ALLOW_PROTOCOL": "file:https",
        }
        self.settings = self._operator_settings(config) if config is not None else {}

    def _run(self, command, *args, cwd=None, settings=(), data=None, limit=_MAX_OUTPUT):
        argv = ["git", "--literal-pathspecs"]
        for key, value in (*_SAFE_SETTINGS, *settings):
            argv.extend(("-c", f"{key}={value}"))
        argv.extend((command, *args))
        deadline = time.monotonic() + _TIMEOUT
        try:
            input_file = tempfile.TemporaryFile(dir=self.root) if data is not None else nullcontext(subprocess.DEVNULL)
            with input_file as source:
                if data is not None:
                    source.write(data)
                    source.seek(0)
                with subprocess.Popen(argv, cwd=cwd or self.root, env=self.environment,
                                      stdin=source, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, start_new_session=True) as process:
                    try:
                        output = bytearray()
                        with selectors.DefaultSelector() as selector:
                            selector.register(process.stdout, selectors.EVENT_READ)
                            while True:
                                remaining = deadline - time.monotonic()
                                if remaining <= 0 or not selector.select(remaining):
                                    raise ValueError(f"Git {command} timed out")
                                chunk = os.read(process.stdout.fileno(), min(65536, limit + 1 - len(output)))
                                if not chunk:
                                    break
                                output.extend(chunk)
                                if len(output) > limit:
                                    raise ValueError(f"Git {command} output exceeds the size limit")
                        return process.wait(timeout=max(0, deadline - time.monotonic())), bytes(output)
                    except (ValueError, OSError, subprocess.TimeoutExpired):
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        raise
        except (OSError, subprocess.TimeoutExpired):
            raise ValueError(f"Git {command} did not complete") from None

    def _git(self, command, *args, **kwargs):
        code, output = self._run(command, *args, **kwargs)
        if code:
            raise ValueError(f"Git {command} refused the operation")
        return output

    @staticmethod
    def _protected_path(path):
        # Do not resolve first: an intermediate symlink can traverse an
        # attacker-writable directory even if the final path looks protected.
        root = Path("/")
        current = root
        parts = deque(path.parts[1:])
        links = 0
        try:
            info = root.stat()
            if info.st_uid != 0 or info.st_mode & 0o022:
                raise ValueError("root-owned Git config requires root-protected paths")
            while parts:
                part = parts.popleft()
                if part == "..":
                    current = current.parent
                    continue
                candidate = current / part
                info = candidate.lstat()
                if info.st_uid != 0:
                    raise ValueError("root-owned Git config requires root-protected paths")
                if stat.S_ISLNK(info.st_mode):
                    links += 1
                    if links > 40:
                        raise ValueError("operator Git path has too many symbolic links")
                    target = Path(os.readlink(candidate))
                    if target.is_absolute():
                        current = root
                        parts.extendleft(reversed(target.parts[1:]))
                    else:
                        parts.extendleft(reversed(target.parts))
                else:
                    if info.st_mode & 0o022:
                        raise ValueError("root-owned Git config requires root-protected paths")
                    current = candidate
        except OSError:
            raise ValueError("root-protected Git path is unavailable") from None
        return current

    def _external_path(self, value, *, protected=False):
        try:
            path = Path(value)
        except (TypeError, ValueError):
            raise ValueError("operator Git path is unavailable") from None
        if not path.is_absolute():
            raise ValueError("operator Git paths must be absolute")
        if protected:
            path = self._protected_path(path)
        else:
            try:
                path = path.resolve(strict=True)
            except (OSError, RuntimeError, ValueError):
                raise ValueError("operator Git path is unavailable") from None
        if path.is_relative_to(self.root):
            raise ValueError("operator Git paths must be external to scratch")
        return path

    @staticmethod
    def _trusted_mode(info):
        return not info.st_mode & 0o022 and info.st_uid in {0, os.getuid()}

    def _operator_settings(self, config):
        source = self._external_path(config)
        try:
            info = source.stat()
        except OSError:
            raise ValueError("operator Git config is unavailable") from None
        if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_TEXT or not self._trusted_mode(info):
            raise ValueError("operator Git config is not a trusted regular file")
        protected = info.st_uid == 0 and os.getuid() != 0
        if protected:
            source = self._external_path(config, protected=True)
        raw = self._git("config", "--no-includes", "--file", str(source), "--null", "--list", limit=_MAX_TEXT)
        settings = {}
        for record in raw.split(b"\0")[:-1]:
            key, divider, value = _decode(record).partition("\n")
            if (not divider or not value or key in settings or not value.isprintable()
                    or key not in _TRANSPORT_SETTINGS | _COMMIT_SETTINGS):
                raise ValueError("unsupported or duplicate operator Git setting")
            if key == "core.hookspath":
                if not Path(value).is_absolute():
                    raise ValueError("operator Git hooks path must be absolute")
                path = self._external_path(value, protected=protected)
                self._check_hooks(path, protected)
                value = str(path)
            elif key == "credential.helper" or key.endswith(".program"):
                path = self._external_path(value, protected=protected)
                try:
                    info = path.stat()
                except OSError:
                    raise ValueError("operator Git executable is unavailable") from None
                if (not _EXECUTABLE.fullmatch(value) or not _EXECUTABLE.fullmatch(str(path))
                        or not stat.S_ISREG(info.st_mode) or not self._trusted_mode(info)
                        or not os.access(path, os.X_OK)):
                    raise ValueError("operator Git executable must be a fixed absolute path")
                value = str(path)
            elif key == "commit.gpgsign" and value.lower() not in {"true", "false"}:
                raise ValueError("operator Git signing flag must be true or false")
            elif key == "gpg.format" and value not in {"openpgp", "ssh", "x509"}:
                raise ValueError("unsupported operator Git signing format")
            settings[key] = value
        # An SSH key path must not be resolved relative to the untrusted checkout.
        key = settings.get("user.signingkey")
        if settings.get("gpg.format") == "ssh" and key and not key.startswith("key::"):
            settings["user.signingkey"] = str(self._external_path(key))
        return settings

    def _check_hooks(self, path, protected):
        try:
            info = path.stat()
            if not stat.S_ISDIR(info.st_mode) or not self._trusted_mode(info):
                raise ValueError("operator Git hooks path is not a trusted directory")
            for name in _HOOKS:
                hook = path / name
                try:
                    hook.lstat()
                except FileNotFoundError:
                    continue
                info = self._external_path(hook, protected=protected).stat()
                if not stat.S_ISREG(info.st_mode) or not self._trusted_mode(info):
                    raise ValueError("operator Git hook is not a trusted regular file")
        except OSError:
            raise ValueError("operator Git hooks path is unavailable") from None

    def _settings(self, keys):
        return [(key, value) for key, value in self.settings.items() if key in keys]

    def _target(self, url, ref):
        if (not isinstance(url, str) or len(url) > 4096 or not url.isprintable()
                or "\\" in url or "::" in url):
            raise ValueError("invalid Git target URL")
        if not url.startswith("/"):
            try:
                parsed = urlsplit(url)
                valid = (url.startswith("https://") and parsed.hostname and parsed.path.startswith("/")
                         and parsed.username is None and parsed.password is None
                         and not parsed.query and not parsed.fragment and not any(c.isspace() for c in url))
                _ = parsed.port  # Validate an explicitly supplied port.
            except ValueError:
                valid = False
            if not valid:
                raise ValueError("invalid Git target URL")
        if (not isinstance(ref, str) or not ref.startswith("refs/heads/") or len(ref) > 1024
                or not ref.isprintable()):
            raise ValueError("invalid Git target ref")
        _text_bytes(ref, 1024)
        _text_bytes(url, 4096)
        self._git("check-ref-format", ref, limit=0)

    def _scope(self, scope):
        if not isinstance(scope, dict) or set(scope) != {
            "head_url", "head_ref", "head_sha", "base_url", "base_ref", "base_sha",
        }:
            raise ValueError("invalid Git target scope")
        for side in ("head", "base"):
            self._target(scope[f"{side}_url"], scope[f"{side}_ref"])
            _oid(scope[f"{side}_sha"])
        return [scope["head_sha"], scope["base_sha"]]

    def _pin(self, scope, side):
        pin = f"refs/conflict/{side}"
        self._git("fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head", "--",
                  scope[f"{side}_url"], f"{scope[f'{side}_ref']}:{pin}", cwd=self.repository,
                  settings=self._settings(_TRANSPORT_SETTINGS))
        sha = self._rev(pin, cwd=self.repository)
        if sha != scope[f"{side}_sha"]:
            raise ValueError(f"observed {side} tip is stale")
        if self._git("cat-file", "-t", sha, cwd=self.repository, limit=16) != b"commit\n":
            raise ValueError("observed Git target is not a commit")

    def _rev(self, object_name, *, cwd=None):
        raw = self._git("rev-parse", "--verify", object_name, cwd=cwd or self.checkout, limit=41)
        return _oid(_decode(raw).removesuffix("\n"))

    def _changed(self, ancestor, side):
        raw = self._git("diff-tree", "-r", "-z", "--no-commit-id", "--no-renames", "--name-only",
                        ancestor, side, "--", cwd=self.checkout)
        return set(raw.split(b"\0")[:-1])

    def _check_attributes(self, snapshot, paths):
        raw = self._git("check-attr", "-z", f"--source={snapshot}", "--stdin", "merge", "diff",
                        data=b"\0".join(sorted(paths)) + b"\0", cwd=self.checkout)
        fields = raw.split(b"\0")[:-1]
        if len(fields) != len(paths) * 6:
            raise ValueError("unexpected Git attribute records")
        for i in range(0, len(fields), 3):
            _, kind, value = fields[i:i + 3]
            if kind == b"merge" and value not in {b"unspecified", b"set", b"text", b"unset", b"binary"}:
                raise ValueError("custom Git merge attributes are unsupported")
            if value == b"unset" or (kind == b"merge" and value == b"binary"):
                raise ValueError("both sides changed a path declared binary by Git attributes")

    def _inventory(self, ancestor, parents):
        raw = self._git("ls-files", "--unmerged", "-z", cwd=self.checkout)
        entries = {}
        for record in raw.split(b"\0")[:-1]:
            header, _, name = record.partition(b"\t")
            path = _path(name)
            if path.rsplit("/", 1)[-1] == ".gitattributes":
                raise ValueError(f"unsupported conflict at {ascii(path)}")
            fields = header.split(b" ")
            if len(fields) != 3 or fields[0] not in _MODES or fields[2] not in {b"1", b"2", b"3"}:
                raise ValueError(f"unsupported conflict stages at {ascii(path)}")
            mode, sha, stage = fields
            entry = entries.setdefault(path, {"path": path, "mode": mode.decode(), "stages": {}})
            if len(entries) > _MAX_PATHS:
                raise ValueError("too many Git conflict paths")
            stages = entry["stages"]
            if mode.decode() != entry["mode"] or stage.decode() in stages:
                raise ValueError(f"unsupported conflict stages at {ascii(path)}")
            stages[stage.decode()] = {"sha": _oid(_decode(sha))}
        if not entries:
            raise ValueError("observed merge has no unmerged entries")
        for path, entry in entries.items():
            if set(entry["stages"]) != {"1", "2", "3"}:
                raise ValueError(f"unsupported conflict stages at {ascii(path)}")
        # Reject synthetic and relocated stages, even if Git emitted three
        # regular stages at the same conflict path.
        total = 0
        for stage, snapshot in zip(("1", "2", "3"), (ancestor, *parents)):
            raw = self._git("ls-tree", "--full-tree", "-z", snapshot, "--", *entries, cwd=self.checkout)
            records = dict(record.split(b"\t", 1)[::-1] for record in raw.split(b"\0")[:-1])
            for path, entry in entries.items():
                blob = entry["stages"][stage]
                expected = f"{entry['mode']} blob {blob['sha']}".encode()
                if records.get(path.encode()) != expected:
                    raise ValueError(f"relocated or synthetic conflict stage at {ascii(path)}")
                try:
                    text = self._git("cat-file", "blob", blob["sha"], cwd=self.checkout, limit=_MAX_TEXT)
                    blob["text"] = _decode(text)
                except ValueError as error:
                    raise ValueError(f"unsupported conflict at {ascii(path)}: {error}") from None
                total += len(text)
                if total > _MAX_STAGE_TEXT:
                    raise ValueError("Git conflict stage text exceeds the size limit")
        return [entries[path] for path in sorted(entries)]

    def _merge_state(self, parents):
        if self._run("symbolic-ref", "-q", "HEAD", cwd=self.checkout)[0] != 1:
            raise ValueError("Git merge checkout is not detached")
        if self._rev("HEAD") != parents[0]:
            raise ValueError("Git merge head does not match the observed head")
        try:
            with (self.repository / "worktrees" / self.checkout.name / "MERGE_HEAD").open("rb") as file:
                actual = file.read(82)
        except OSError:
            raise ValueError("Git merge state is unavailable") from None
        if actual != (parents[1] + "\n").encode():
            raise ValueError("Git merge state does not match the observed base")

    def prepare(self, scope, resolutions):
        """Pin observed refs and return conflict stages or one exact resolved preview."""
        parents = self._scope(scope)
        if resolutions is not None:
            if not isinstance(resolutions, dict) or len(resolutions) > _MAX_PATHS:
                raise ValueError("invalid Git resolution map")
            total = 0
            for path, value in resolutions.items():
                _path(_text_bytes(path, 4096))
                total += len(_text_bytes(value, _MAX_TEXT))
                if total > _MAX_STAGE_TEXT:
                    raise ValueError("Git resolution text exceeds the size limit")
        try:
            with os.scandir(self.root) as contents:
                if next(contents, None) is not None:
                    raise ValueError("Git preview scratch root is not empty")
        except OSError:
            raise ValueError("Git preview scratch root is unavailable") from None
        self._git("init", "--bare", "--template=", "--object-format=sha1", "--initial-branch=unused",
                  str(self.repository))
        self._pin(scope, "head")
        self._pin(scope, "base")
        ancestors = self._git("merge-base", "--all", *parents, cwd=self.repository).splitlines()
        if len(ancestors) != 1:
            raise ValueError("Git targets do not have one merge ancestor")
        ancestor = _oid(_decode(ancestors[0]))
        self._git("worktree", "add", "--detach", "--", str(self.checkout), parents[0], cwd=self.repository)
        both = self._changed(ancestor, parents[0]) & self._changed(ancestor, parents[1])
        if both:
            for snapshot in (ancestor, *parents):
                self._check_attributes(snapshot, both)
        # Repository-controlled merge attributes cannot select union or any
        # other driver for a renamed path or from newly combined attributes.
        try:
            info = self.repository / "info" / "attributes"
            info.parent.mkdir(exist_ok=True)
            info.write_bytes(b"* !merge\n")
        except OSError:
            raise ValueError("isolated Git attributes are unavailable") from None
        code, _ = self._run("merge", "--no-commit", "--no-ff", "--no-edit", "--no-overwrite-ignore", parents[1],
                            cwd=self.checkout, settings=(("user.name", "Daily Driver preview"),
                                                         ("user.email", "preview@invalid")))
        if code == 0:
            raise ValueError("observed merge is clean")
        if code != 1:
            raise ValueError("Git did not produce a supported merge conflict")
        self._merge_state(parents)
        conflicts = self._inventory(ancestor, parents)
        if resolutions is None:
            return _preview({"parents": parents, "conflicts": conflicts})
        if set(resolutions) != {entry["path"] for entry in conflicts}:
            raise ValueError("Git resolution must cover exactly all conflict paths")
        index = bytearray()
        paths = bytearray()
        remaining = _MAX_PREVIEW_CELLS
        for entry in conflicts:
            path = entry["path"]
            try:
                expected, remaining = _mechanical(entry["stages"], remaining)
                if resolutions[path] != expected:
                    raise ValueError("resolution does not replay both independent edits exactly")
            except ValueError as error:
                raise ValueError(f"unsupported resolution at {ascii(path)}: {error}") from None
            name = path.encode()
            blob = self._git("hash-object", "-w", "--stdin", "--no-filters", cwd=self.checkout,
                             data=resolutions[path].encode(), limit=41).rstrip(b"\n")
            index.extend(b"0 " + b"0" * 40 + b"\t" + name + b"\0")
            index.extend(entry["mode"].encode() + b" " + blob + b"\t" + name + b"\0")
            paths.extend(name + b"\0")
        self._git("update-index", "-z", "--index-info", cwd=self.checkout, data=index)
        self._git("checkout-index", "--force", "-z", "--stdin", cwd=self.checkout, data=paths)
        tree = _oid(_decode(self._git("write-tree", cwd=self.checkout, limit=41)).removesuffix("\n"))
        diff = _decode(self._git("diff", "--binary", "--full-index", "--no-ext-diff", "--no-textconv",
                                 "--no-color", "--no-renames", "--src-prefix=a/", "--dst-prefix=b/",
                                 parents[0], tree, "--", cwd=self.checkout))
        if not diff:
            raise ValueError("Git resolution does not change the observed head tree")
        return _preview({"parents": parents, "tree": tree, "diff": diff})

    def _pins_match(self, parents):
        for side, sha in zip(("head", "base"), parents):
            if self._rev(f"refs/conflict/{side}", cwd=self.repository) != sha:
                raise ValueError("Git parents do not match the pinned targets")

    def _commit_object(self, commit):
        contents = self._git("cat-file", "commit", commit, cwd=self.checkout)
        headers, separator, message = contents.partition(b"\n\n")
        if not separator:
            raise ValueError("Git commit object has no message boundary")
        trees, parents = [], []
        for line in headers.split(b"\n"):
            if line.startswith(b"tree "):
                trees.append(_oid(_decode(line[5:])))
            elif line.startswith(b"parent "):
                parents.append(_oid(_decode(line[7:])))
        if len(trees) != 1:
            raise ValueError("Git commit object does not have one tree")
        return parents, trees[0], message

    def _trailers(self, message):
        return self._git("interpret-trailers", "--parse", "--no-divider", data=message, cwd=self.checkout)

    def commit(self, parents, tree, message):
        """Commit the prepared index as a normal merge and verify its object."""
        if not isinstance(parents, (list, tuple)) or len(parents) != 2:
            raise ValueError("Git merge requires two ordered parents")
        parents = [_oid(parent) for parent in parents]
        _oid(tree)
        prepared = _text_bytes(message, _MAX_TEXT)
        if not prepared.strip():
            raise ValueError("prepared Git message is empty")
        if not {"user.name", "user.email"} <= self.settings.keys():
            raise ValueError("operator Git config must supply a commit identity")
        self._pins_match(parents)
        trailers = self._trailers(prepared)
        sha = self._rev("HEAD")
        if sha == parents[0]:
            self._merge_state(parents)
            index = self._git("write-tree", cwd=self.checkout, limit=41)
            if index != (tree + "\n").encode():
                raise ValueError("Git index does not match the preview tree")
            self._git("commit", "--file=-", "--cleanup=verbatim", cwd=self.checkout, data=prepared,
                      settings=self._settings(_COMMIT_SETTINGS))
            sha = self._rev("HEAD")
        actual_parents, actual_tree, actual_message = self._commit_object(sha)
        if actual_parents != parents or actual_tree != tree:
            raise ValueError("Git commit does not match the preview parents and tree")
        if self._trailers(actual_message) != trailers:
            raise ValueError("Git commit did not preserve the prepared message trailers")
        return sha

    def tip(self, url, ref):
        """Return the exact branch tip, or None when the branch is absent."""
        self._target(url, ref)
        code, output = self._run("ls-remote", "--refs", "--exit-code", "--", url, ref,
                                 settings=self._settings(_TRANSPORT_SETTINGS))
        if code == 2 and not output:
            return None
        if code:
            raise ValueError("Git could not observe the target branch")
        if not output.endswith(b"\n"):
            raise ValueError("Git returned an invalid target branch observation")
        matches = []
        target = ref.encode()
        for line in output[:-1].split(b"\n"):
            sha, divider, name = line.partition(b"\t")
            if not divider or not name.startswith(b"refs/"):
                raise ValueError("Git returned an invalid target branch record")
            sha = _oid(_decode(sha))
            if name == target:
                matches.append(sha)
        if len(matches) > 1:
            raise ValueError("Git reported multiple tips for the target branch")
        return matches[0] if matches else None

    def contains(self, url, ref, old, observed):
        """Prove an already admitted commit remains in the exact observed branch tip."""
        self._target(url, ref)
        _oid(old)
        _oid(observed)
        target = "refs/conflict/observed"
        self._git("fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head", "--",
                  url, f"+{ref}:{target}", cwd=self.repository, settings=self._settings(_TRANSPORT_SETTINGS))
        if self._rev(target, cwd=self.repository) != observed:
            raise ValueError("Git branch moved during delivery reconciliation")
        code, _ = self._run("merge-base", "--is-ancestor", old, observed, cwd=self.repository)
        if code not in (0, 1):
            raise ValueError("Git could not verify the published commit's ancestry")
        return code == 0

    def push(self, scope, commit):
        """Compare-and-swap only the pinned branch with a verified fast-forward."""
        parents = self._scope(scope)
        _oid(commit)
        self._pins_match(parents)
        actual, _, _ = self._commit_object(commit)
        if actual != parents or self._rev("HEAD") != commit:
            raise ValueError("Git push is not the prepared two-parent fast-forward")
        try:
            for side, expected in zip(("head", "base"), parents):
                if self.tip(scope[f"{side}_url"], scope[f"{side}_ref"]) != expected:
                    return "refused"
            # The lease is an atomic assertion about the old value. Its force
            # permission cannot cause a non-fast-forward: the exact old value
            # is already verified as the first parent of the proposed commit.
            ref = scope["head_ref"]
            code, output = self._run("push", "--porcelain", "--no-follow-tags", "--recurse-submodules=no",
                                     f"--force-with-lease={ref}:{parents[0]}", "--", scope["head_url"],
                                     f"{commit}:{ref}", cwd=self.checkout,
                                     settings=self._settings(_TRANSPORT_SETTINGS | {"core.hookspath"}))
        except ValueError:
            return "unknown"
        refspec = f"{commit}:{ref}".encode()
        for line in output.split(b"\n"):
            fields = line.split(b"\t", 2)
            if len(fields) != 3 or fields[1] != refspec:
                continue
            flag, _, summary = fields
            if code == 0 and flag == b" ":
                return "accepted"
            if code and flag == b"!" and summary.startswith((b"[rejected] ", b"[remote rejected] ")):
                return "refused"
        return "unknown"
