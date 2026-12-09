"""Shared helpers for the jocasta deterministic layer.

Everything here depends on the Python 3.11+ standard library plus PyYAML, so
it runs the same under ``uv run`` locally and under ``pip install pyyaml`` in
a GitHub Actions job. The public building blocks:

- ``KNOWN_KEYS``, ``KINDS``, ``STATUSES``, ``ROUTES``, ``DEPRECATED_KEYS``: the
  entry-schema vocabulary from ``skills/jocasta/references/schema.md``, written
  once here so the validator, the consensus gate, and the stale sweep cannot
  drift apart on which values exist.
- ``parse_entry(path)``: split an ``entries/<name>.md`` file into its YAML
  frontmatter and prose body, raising ``EntryError`` on anything malformed.
- ``entry_owner(frontmatter)``: the ``owner`` field as a login, or ``None`` for
  ``~``, a blank, or a missing key; the one reading of the field every
  authorization decision hinges on.
- ``load_registry(root)``: read an instance directory (``jocasta.yaml``,
  ``adoption.yaml``, ``entries/*.md``) into a ``Registry`` without raising, so
  a validator can report every problem instead of stopping at the first.
- ``is_reachable(url)``: decide whether a tool's ``source`` URL answers,
  using ``gh api`` for github.com (works for private repos the caller can
  see) and an HTTP request for anything else.
- ``check_source(url, auth_required=...)``: the one source check the validator
  and the stale sweep share. Unflagged, it is ``is_reachable``; for an entry
  flagged ``auth_required`` (charter D-13) it passes on any HTTP answer from
  the host and fails only when nothing answers. ``answered_status`` and
  ``is_access_refusal`` read a failed reachability reason for that.
- ``run_git(root, args)`` / ``git_output(root, args)``: run ``git`` inside a
  registry checkout, for the diff-scoped checks that compare two commits.
- ``gh(args)`` / ``gh_ok(args)``: run the GitHub CLI, turning a missing or hung
  binary (and, for ``gh_ok``, a nonzero exit) into ``GhError`` so the scripts
  that open and merge pull requests report one failure line instead of a
  traceback. ``repo_arg`` is the argparse type for their ``--repo OWNER/REPO``.
- ``same_login(a, b)``: compare two GitHub logins the way GitHub does, without
  regard to case, so an ``owner`` typed as ``Alice`` still matches the ``alice``
  the API reports.
- ``one_line(value)`` / ``failure_detail(result)``: collapse an exception, or
  a failed subprocess's stderr (falling back to its exit status), to the one
  line a failure message quotes.
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from urllib.request import urlopen

import yaml

CONFIG_FILE = "jocasta.yaml"
ADOPTION_FILE = "adoption.yaml"
ENTRIES_DIR = "entries"
ENTRIES_README = "README.md"

# --- schema vocabulary (schema.md is the prose; this is the one code copy) ----

KNOWN_KEYS = ("name", "owner", "source", "auth_required", "kind", "install", "registered", "status", "deprecated")
# What the reader will get, grouped by what they do with it: run locally (cli,
# script, skill), open (demo, app), read or watch (doc, deck, video). A label,
# not an admission gate (charter D-11); admission is the ``source`` rule.
KINDS = ("cli", "script", "skill", "demo", "app", "doc", "deck", "video")
STATUS_ACTIVE = "active"
STATUS_DEPRECATED = "deprecated"
STATUSES = (STATUS_ACTIVE, STATUS_DEPRECATED)
# The three deprecation routes (charter R-5): the owner's call, two non-owners'
# consensus, and the stale sweep noticing a source that no longer answers.
ROUTE_OWNER = "owner"
ROUTE_CONSENSUS = "consensus"
ROUTE_STALE_SOURCE = "stale-source"
ROUTES = (ROUTE_OWNER, ROUTE_CONSENSUS, ROUTE_STALE_SOURCE)
DEPRECATED_KEYS = ("route", "date", "note")

_FENCE = "---"
_KEBAB_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_GITHUB_HOSTS = {"github.com", "www.github.com"}


class EntryError(ValueError):
    """An entry file whose frontmatter cannot be read as a YAML mapping."""


@dataclass
class Entry:
    """One ``entries/*.md`` file, parsed if possible.

    ``frontmatter`` is ``None`` and ``error`` is set when the file could not be
    parsed; callers report ``error`` under the ``frontmatter`` rule.
    """

    path: Path
    frontmatter: dict | None
    body: str
    error: str | None = None


@dataclass
class Registry:
    """An instance directory as loaded from disk.

    ``config`` is ``None`` when ``jocasta.yaml`` is missing or unreadable;
    ``problems`` holds ``(relative file, detail)`` pairs for anything at the
    registry level that could not be loaded, so nothing is silently dropped.
    """

    root: Path
    config: dict | None
    adoption: dict
    entries: list[Entry]
    problems: list[tuple[str, str]] = field(default_factory=list)


# --- entries -----------------------------------------------------------------


def parse_entry(path: Path | str) -> tuple[dict, str]:
    """Return ``(frontmatter, body)`` for an entry file on disk.

    See ``parse_entry_text`` for the format; this only adds the read.
    """
    return parse_entry_text(Path(path).read_text(encoding="utf-8"))


def parse_entry_text(text: str) -> tuple[dict, str]:
    """Return ``(frontmatter, body)`` for the text of an entry file.

    The text must begin with a ``---`` line, contain a YAML mapping, and close
    that mapping with another ``---`` line. The first ``---`` line after the
    opener is the closing fence, so no frontmatter line may consist of ``---``
    on its own (a block scalar containing one would be cut short). The body is
    everything after the closing fence with surrounding whitespace stripped;
    it may be empty here (the validator decides whether that is acceptable).
    Taking text rather than a path lets a caller parse an entry as it was at
    an earlier commit (``git show REF:path``) without a temporary file.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != _FENCE:
        raise EntryError("file must start with a '---' frontmatter block")

    close = None
    for i in range(1, len(lines)):
        if lines[i].strip() == _FENCE:
            close = i
            break
    if close is None:
        raise EntryError("frontmatter has no closing '---' line")

    raw = "\n".join(lines[1:close])
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise EntryError(f"frontmatter is not valid YAML: {yaml_error_detail(exc, line_offset=1)}") from exc

    if data is None:
        raise EntryError("frontmatter is empty")
    if not isinstance(data, dict):
        raise EntryError(f"frontmatter must be a YAML mapping, not {type(data).__name__}")

    body = "\n".join(lines[close + 1 :]).strip()
    return data, body


def entry_owner(frontmatter: dict) -> str | None:
    """The entry's ``owner`` as a login, or ``None`` when it has none.

    ``owner: ~`` parses as ``None``, and a missing key, a blank string, or a
    non-string value (all of which the validator reports) mean the same thing
    to an authorization decision: nobody. The login is returned as typed;
    compare it with ``same_login``.
    """
    owner = frontmatter.get("owner")
    return owner if isinstance(owner, str) and owner.strip() else None


def one_line(value: object) -> str:
    """Collapse an exception or message to a single line for a failure detail."""
    return " ".join(str(value).split())


def yaml_error_detail(exc: yaml.YAMLError, *, line_offset: int = 0) -> str:
    """One line saying what is wrong with a YAML document and where, without quoting any of it.

    PyYAML's ``str(exc)`` prints the offending line of the document, so a malformed
    frontmatter beside a credential-bearing ``source`` would print the credential
    (charter D-13, P-4). This keeps only the error's ``context`` and ``problem`` text
    and the 1-based line and column of its mark; ``line_offset`` shifts the line when the
    parsed text began below the top of its file.
    """
    parts = [one_line(text) for text in (getattr(exc, "context", None), getattr(exc, "problem", None)) if text]
    mark = getattr(exc, "problem_mark", None) or getattr(exc, "context_mark", None)
    if not parts:
        parts = ["could not be parsed"]
    detail = ": ".join(parts)
    if mark is not None:
        detail += f" (line {mark.line + 1 + line_offset}, column {mark.column + 1})"
    return detail


def failure_detail(result: subprocess.CompletedProcess) -> str:
    """What a failed ``git``/``gh`` run said: its stderr on one line, else its exit status."""
    return one_line(result.stderr) or f"exit status {result.returncode}"


# --- registry ----------------------------------------------------------------


def load_registry(root: Path | str) -> Registry:
    """Load ``root`` as a registry instance. Never raises for bad content."""
    root = Path(root)
    problems: list[tuple[str, str]] = []

    config = _load_yaml_mapping(root / CONFIG_FILE, problems, required=True)

    adoption = _load_yaml_mapping(root / ADOPTION_FILE, problems, required=False)
    if adoption is None:
        adoption = {}

    entries: list[Entry] = []
    entries_dir = root / ENTRIES_DIR
    if entries_dir.is_dir():
        for path in sorted(entries_dir.glob("*.md")):
            if path.name.lower() == ENTRIES_README.lower():
                continue
            try:
                fm, body = parse_entry(path)
                entries.append(Entry(path=path, frontmatter=fm, body=body))
            except EntryError as exc:
                entries.append(Entry(path=path, frontmatter=None, body="", error=str(exc)))

    return Registry(root=root, config=config, adoption=adoption, entries=entries, problems=problems)


def _load_yaml_mapping(path: Path, problems: list[tuple[str, str]], *, required: bool) -> dict | None:
    """Read a top-level YAML mapping; an empty file is an empty mapping."""
    if not path.is_file():
        if required:
            problems.append((path.name, f"{path.name} is missing"))
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        problems.append((path.name, f"not valid YAML: {yaml_error_detail(exc)}"))
        return None
    if data is None:
        return {}
    if not isinstance(data, dict):
        problems.append((path.name, f"expected a YAML mapping at the top level, not {type(data).__name__}"))
        return None
    return data


# --- small predicates --------------------------------------------------------


def is_kebab(name: object) -> bool:
    """Lower-case words of ``[a-z0-9]`` joined by single hyphens."""
    return isinstance(name, str) and bool(_KEBAB_RE.match(name))


def same_login(a: object, b: object) -> bool:
    """Whether two GitHub logins name the same account.

    GitHub logins are case-insensitive, and an entry's ``owner`` is whatever a
    person typed, so every owner/actor/reviewer comparison in the scripts goes
    through here rather than ``==``. Anything that is not a non-empty string
    (``~`` parsed as ``None``, a missing key) matches nothing, not even itself.
    """
    return isinstance(a, str) and isinstance(b, str) and bool(a) and a.casefold() == b.casefold()


def is_iso_date(value: object) -> bool:
    """A calendar date, either as PyYAML's parsed ``date`` or as ``YYYY-MM-DD``.

    A ``datetime`` is rejected on purpose: the schema wants a day, not an
    instant, and a timestamp in the file is a sign the field was not written
    by hand or by the skill.
    """
    if isinstance(value, dt.datetime):
        return False
    if isinstance(value, dt.date):
        return True
    if not isinstance(value, str) or not _ISO_DATE_RE.match(value):
        return False
    try:
        dt.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def entry_auth_required(frontmatter: dict) -> bool:
    """Whether the entry is flagged ``auth_required`` (charter D-13): only a YAML boolean ``true``.

    ``"yes"``, ``1``, and every other truthy non-boolean mean *not flagged*
    here; the validator reports them as an ``auth-required`` failure. The one
    read the validator and the stale sweep share.
    """
    flag = frontmatter.get("auth_required")
    return flag is True


def _hostname(url: object) -> str | None:
    """The host of ``url`` when it is an http(s) URL urllib can parse, else ``None``; never raises."""
    if not isinstance(url, str):
        return None
    try:
        parts = urllib.parse.urlsplit(url)
        return parts.hostname if parts.scheme in ("http", "https") else None
    except ValueError:  # e.g. an unclosed IPv6 bracket
        return None


def is_http_url(value: object) -> bool:
    """A non-empty string that parses as an http(s) URL with a host; an unparseable one is not."""
    if not isinstance(value, str) or not value.strip():
        return False
    return bool(_hostname(value))


# Query parameter names that carry a credential by themselves (charter D-13,
# P-4): a source whose query names one of these is refused, flagged or not,
# because the address is then a permanent access grant in git history. The one
# list: matched case-insensitively against the whole decoded name, so `monkey`
# does not match `key`. schema.md's `source` row documents the same list.
CREDENTIAL_PARAMS = (
    "X-Amz-Signature",
    "X-Amz-Credential",
    "X-Amz-Security-Token",
    "X-Goog-Signature",
    "X-Goog-Credential",
    "AWSAccessKeyId",
    "sig",
    "signature",
    "token",
    "access_token",
    "id_token",
    "refresh_token",
    "auth_token",
    "key",
    "api_key",
    "apikey",
    "api-key",
    "x-api-key",
    "subscription-key",
    "private_token",
    "access_key",
    "client_secret",
    "secret",
    "password",
)
_CREDENTIAL_PARAMS_FOLDED = {name.casefold(): name for name in CREDENTIAL_PARAMS}
CREDENTIAL_USERINFO = "userinfo"


# The authority of an address urllib cannot parse: after `scheme://`, a bare `//`, or
# after an http(s) scheme with any number of slashes, up to the next `/`, `?` or `#`.
_AUTHORITY_RE = re.compile(r"\s*(?:https?:/*|[a-z][a-z0-9+.\-]*://|//)([^/?#]*)", re.IGNORECASE)
# urlsplit deletes these from an address before it parses; the by-hand split does the same.
_URL_NOISE = str.maketrans("", "", "\t\r\n")
_QUERY_PAIR_SEPARATORS = re.compile(r"[&;]")
# A hash-routed fragment (`#/share?token=S`) carries its own query after a `?`.
_FRAGMENT_PAIR_SEPARATORS = re.compile(r"[&;?]")


def _credential_pair(pairs: str, *, need_value: bool) -> str | None:
    """The ``CREDENTIAL_PARAMS`` entry a ``name=value`` list names, else ``None``.

    A query is ``&`` or ``;`` separated. ``need_value`` is for a ``#`` fragment,
    where ``?`` separates pairs too (a hash-routed address) and a bare name is an
    anchor, so only a pair with ``=`` and a non-empty value is a parameter.
    """
    separators = _FRAGMENT_PAIR_SEPARATORS if need_value else _QUERY_PAIR_SEPARATORS
    for piece in separators.split(pairs):
        name, sep, value = piece.partition("=")
        if not name or (need_value and not (sep and value)):
            continue
        listed = _CREDENTIAL_PARAMS_FOLDED.get(urllib.parse.unquote_plus(name).strip().casefold())
        if listed is not None:
            return listed
    return None


def source_credential(url: object) -> str | None:
    """The part of ``url`` that carries a credential, or ``None`` when it carries none.

    Returns ``"userinfo"`` when the address has any userinfo (``user@host``,
    ``user:secret@host``), including an http(s) address written with too few
    slashes, one with a scheme-relative ``//`` authority, and one urllib cannot
    parse (read with tab, CR and LF removed, as urllib reads it). Otherwise
    returns the ``CREDENTIAL_PARAMS`` entry that a parameter name matches,
    case-insensitively: in the query (any name, ``&`` or ``;`` separated) or in
    the ``#`` fragment read as ``name=value`` pairs, where ``?`` also separates
    them, as in ``#/share?token=S``. Only a fragment pair with a non-empty value
    counts, so an anchor such as ``#token`` is not one. The return value is
    always one of those fixed words, never text taken from ``url``, so a caller
    can print it without printing the secret. Runs on any string, http(s) or
    not, and never touches the network.
    """
    if not isinstance(url, str):
        return None
    text = url.strip()
    try:
        parts = urllib.parse.urlsplit(text)
    except ValueError:  # unparseable: split by hand so a secret in it is still found
        rest, _, fragment = text.translate(_URL_NOISE).partition("#")
        rest, _, query = rest.partition("?")
        match = _AUTHORITY_RE.match(rest)
        netloc = match.group(1) if match else ""
    else:
        netloc, query, fragment = parts.netloc, parts.query, parts.fragment
        if not netloc and parts.scheme in ("http", "https"):
            # `https:/user:secret@host/x`: too few slashes leave the authority in the path
            netloc = parts.path.lstrip("/").partition("/")[0]
    if "@" in netloc:
        return CREDENTIAL_USERINFO
    return _credential_pair(query, need_value=False) or _credential_pair(fragment, need_value=True)


def credential_failure(part: str) -> str:
    """What every caller says when a source is refused for ``part``; it never carries the address."""
    what = CREDENTIAL_USERINFO if part == CREDENTIAL_USERINFO else f"parameter `{part}`"
    return f"carries a credential ({what}); give an address that relies on the reader's own access"


def not_http_url_failure(source: object, *, subject: str | None = None) -> str:
    """The failure text for a source that is not an http(s) URL; it never quotes an address containing ``@``.

    An address with ``@`` may carry userinfo that no parser read (``ftp:/user:secret@host``),
    so it is withheld rather than printed (D-13, P-4). Without ``subject`` the text is the
    validator's detail (``'x' is not an http(s) URL``); with one it opens a sentence
    (``source 'x' is not an http(s) URL``).
    """
    text = repr(source)
    withheld = "@" in text
    if subject is None:
        if withheld:
            return "is not an http(s) URL (not quoted: it contains `@`)"
        return f"{text} is not an http(s) URL"
    shown = "(not quoted: it contains `@`)" if withheld else text
    return f"{subject} {shown} is not an http(s) URL"


def github_repo_from_url(url: object) -> tuple[str, str] | None:
    """``(owner, repo)`` for a github.com URL, else ``None``."""
    if not isinstance(url, str):
        return None
    if _hostname(url) not in _GITHUB_HOSTS:
        return None
    parts = urllib.parse.urlsplit(url)
    segments = [s for s in parts.path.split("/") if s]
    if len(segments) < 2:
        return None
    owner, repo = segments[0], segments[1]
    if repo.endswith(".git"):
        repo = repo[: -len(".git")]
    if not owner or not repo:
        return None
    return owner, repo


# --- git ---------------------------------------------------------------------


class GitError(RuntimeError):
    """``git`` is missing, hung, or refused a command the caller cannot do without."""


def run_git(root: Path | str, args: list[str], timeout: float = 30.0) -> subprocess.CompletedProcess:
    """Run ``git -C root args`` and return the completed process.

    A nonzero exit is returned, not raised, because some callers expect one
    (``rev-parse --verify`` on a ref that may not exist). A missing ``git``
    binary or a hang is a ``GitError``: nothing in the registry can be checked
    without git, so there is no reason for the caller to continue.
    """
    try:
        return subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise GitError("git not found") from exc
    except subprocess.TimeoutExpired as exc:
        raise GitError(f"git {' '.join(args)} timed out after {timeout:g}s") from exc


def git_output(root: Path | str, args: list[str], timeout: float = 30.0) -> str:
    """Return stdout of ``git -C root args``, raising ``GitError`` on a nonzero exit."""
    result = run_git(root, args, timeout=timeout)
    if result.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed: {failure_detail(result)}")
    return result.stdout


# --- reachability ------------------------------------------------------------


def run_gh(args: list[str], timeout: float) -> subprocess.CompletedProcess:
    """Run ``gh`` with ``args``. Thin so tests can monkeypatch it.

    Raises ``FileNotFoundError`` when ``gh`` is not installed and
    ``subprocess.TimeoutExpired`` when it hangs; callers turn both into
    reasons rather than crashes.
    """
    return subprocess.run(
        ["gh", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


GH_TIMEOUT = 30.0


class GhError(RuntimeError):
    """A ``gh`` invocation that could not be completed."""


def gh(args: list[str], timeout: float = GH_TIMEOUT) -> subprocess.CompletedProcess:
    """Run ``gh`` through ``run_gh`` (tests monkeypatch that).

    A nonzero exit is returned, not raised, because some callers read the
    error text (a 404 that means "absent", a label that already exists). A
    missing ``gh`` or a hang is a ``GhError``.
    """
    try:
        return run_gh(args, timeout=timeout)
    except FileNotFoundError as exc:
        raise GhError("gh not found") from exc
    except subprocess.TimeoutExpired as exc:
        raise GhError(f"gh {' '.join(args[:2])} timed out after {timeout:g}s") from exc


def gh_ok(args: list[str], timeout: float = GH_TIMEOUT) -> subprocess.CompletedProcess:
    """Run ``gh`` and raise ``GhError`` unless it exited 0."""
    result = gh(args, timeout=timeout)
    if result.returncode != 0:
        raise GhError(f"gh {' '.join(args[:2])} failed: {failure_detail(result)}")
    return result


def repo_arg(value: str) -> str:
    """argparse type for ``--repo``: exactly ``OWNER/REPO``."""
    owner, _, name = value.partition("/")
    if not owner or not name or "/" in name:
        raise argparse.ArgumentTypeError(f"expected OWNER/REPO, got {value!r}")
    return value


def is_reachable(url: object, timeout: float = 10.0) -> tuple[bool, str]:
    """Return ``(reachable, reason)`` for a tool's source URL.

    github.com URLs go through ``gh api repos/{owner}/{repo}`` so private
    repositories the caller can see count as reachable. Every other http(s)
    URL gets a HEAD request, falling back to GET when the server refuses HEAD.
    Anything that is not an http(s) URL is unreachable by definition.
    """
    if not is_http_url(url):
        return False, "source must be an http(s) URL"

    if _hostname(url) in _GITHUB_HOSTS:
        repo = github_repo_from_url(url)
        if repo is None:
            return False, "github.com URL does not name a repository (expected github.com/<owner>/<repo>)"
        return _github_reachable(*repo, timeout=timeout)
    return _http_reachable(url, timeout=timeout)


# What a reachability failure line says when it was an access refusal and the
# source may simply need a sign-in (charter D-13): the one hint, shared.
ACCESS_REFUSAL_HINT = "set `auth_required: true` if the source needs a sign-in"
# The detail a flagged entry's check gives when the host refused access: the
# host answered, so the source counts as reachable.
SIGN_IN_NOTE = "the source needs a sign-in"
_ACCESS_REFUSAL_STATUSES = (401, 403)
_HTTP_ONLY_RE = re.compile(r"HTTP (\d{3})")
_HTTP_STATUS_RE = re.compile(r"\bHTTP (\d{3})\b")
_GH_FAILED = " failed: "


def answered_status(url: object, reason: object) -> int | None:
    """The HTTP status the host answered with, read from a failed ``is_reachable`` reason.

    ``None`` means nothing answered: a DNS failure, a refused connection, a TLS
    error, a timeout, ``gh`` missing or hung, or ``gh`` failing without an HTTP
    status. For a github.com URL the status is the one ``gh api`` reported in
    its error (``gh: Not Found (HTTP 404)``); for any other URL it is the
    ``HTTP <code>`` reason ``is_reachable`` gives for a refused request.
    """
    if not isinstance(url, str) or not isinstance(reason, str):
        return None
    if _hostname(url) in _GITHUB_HOSTS:
        head, sep, detail = reason.partition(_GH_FAILED)
        match = _HTTP_STATUS_RE.search(detail) if sep and head.startswith("gh api ") else None
    else:
        match = _HTTP_ONLY_RE.fullmatch(reason)
    return int(match.group(1)) if match else None


def is_access_refusal(url: object, reason: object) -> bool:
    """Whether a failed check was the host refusing access, so a sign-in may be the cause.

    An HTTP 401 or 403 from the host, or an HTTP 404 from ``gh api`` for a
    github.com source (GitHub answers 404, not 403, for a private repository
    the caller cannot see).
    """
    status = answered_status(url, reason)
    if status is None:
        return False
    if status in _ACCESS_REFUSAL_STATUSES:
        return True
    return status == 404 and _hostname(url) in _GITHUB_HOSTS


def check_source(url: object, *, auth_required: bool = False, reachability=None) -> tuple[bool, str]:
    """``(ok, reason)`` for an entry's source; the one check the validator and the sweep share.

    Without ``auth_required`` this is exactly ``reachability`` (``is_reachable``
    by default). With it (charter D-13) any HTTP answer from the host passes,
    401, 403, 404 and 5xx included, and only silence fails: the reason is then
    the unchanged ``reachability`` reason. ``reachability`` is resolved at call
    time so a test that patches ``is_reachable`` is honored.
    """
    check = reachability if reachability is not None else is_reachable
    ok, reason = check(url)
    if ok or not auth_required:
        return ok, reason
    status = answered_status(url, reason)
    if status is None:
        return False, reason
    note = SIGN_IN_NOTE if is_access_refusal(url, reason) else "the host answered"
    return True, f"HTTP {status}; {note}"


def _github_reachable(owner: str, repo: str, *, timeout: float) -> tuple[bool, str]:
    endpoint = f"repos/{owner}/{repo}"
    try:
        result = run_gh(["api", endpoint], timeout=timeout)
    except FileNotFoundError:
        return False, "gh not found"
    except subprocess.TimeoutExpired:
        return False, f"gh api {endpoint} timed out after {timeout:g}s"
    if result.returncode == 0:
        return True, f"gh api {endpoint} succeeded"
    return False, f"gh api {endpoint} failed: {failure_detail(result)}"


def _http_reachable(url: str, *, timeout: float) -> tuple[bool, str]:
    status, reason = _http_status(url, "HEAD", timeout)
    if status is None and reason in ("HTTP 405", "HTTP 403", "HTTP 501"):
        status, reason = _http_status(url, "GET", timeout)
    if status is not None:
        return True, f"HTTP {status}"
    return False, reason


def _http_status(url: str, method: str, timeout: float) -> tuple[int | None, str]:
    request = urllib.request.Request(url, method=method, headers={"User-Agent": "jocasta-validate"})
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.status, ""
    except urllib.error.HTTPError as exc:
        return None, f"HTTP {exc.code}"
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, TimeoutError):
            return None, f"timed out after {timeout:g}s"
        return None, f"connection failed: {one_line(reason)}"
    except TimeoutError:
        return None, f"timed out after {timeout:g}s"
    except (OSError, ValueError) as exc:
        return None, f"request failed: {one_line(exc)}"
