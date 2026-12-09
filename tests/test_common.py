"""Tests for scripts/jocasta_common.py: entry parsing, registry loading, reachability."""

import datetime as dt
import re
import ssl
import subprocess
import urllib.error
from pathlib import Path

import pytest

import jocasta_common as jc

FIXTURES = Path(__file__).resolve().parent / "fixtures"
VALID = FIXTURES / "valid-registry"


# --- parse_entry ------------------------------------------------------------


def test_parse_entry_returns_frontmatter_and_body():
    fm, body = jc.parse_entry(VALID / "entries" / "example-cli.md")
    assert fm["name"] == "example-cli"
    assert fm["owner"] == "alice"
    assert fm["kind"] == "cli"
    assert fm["registered"] == dt.date(2026, 9, 1)
    assert body.startswith("Lists the files in a directory tree")
    assert "It is not a diff viewer" in body


def test_parse_entry_released_owner_is_none():
    fm, _ = jc.parse_entry(VALID / "entries" / "notes-skill.md")
    assert "owner" in fm
    assert fm["owner"] is None


def test_parse_entry_body_may_be_empty(tmp_path):
    p = tmp_path / "x.md"
    p.write_text("---\nname: x\n---\n")
    fm, body = jc.parse_entry(p)
    assert fm == {"name": "x"}
    assert body == ""


def test_parse_entry_closing_fence_at_eof_without_newline(tmp_path):
    p = tmp_path / "x.md"
    p.write_text("---\nname: x\n---")
    fm, body = jc.parse_entry(p)
    assert fm == {"name": "x"}
    assert body == ""


@pytest.mark.parametrize(
    "text, fragment",
    [
        ("name: x\n", "start with"),
        ("---\nname: x\n", "closing"),
        ("---\nname: [unterminated\n---\nbody\n", "YAML"),
        ("---\n- a\n- b\n---\nbody\n", "mapping"),
        ("---\njust a scalar\n---\nbody\n", "mapping"),
        ("---\n---\nbody\n", "empty"),
    ],
)
def test_parse_entry_rejects_malformed_frontmatter(tmp_path, text, fragment):
    p = tmp_path / "bad.md"
    p.write_text(text)
    with pytest.raises(jc.EntryError) as exc:
        jc.parse_entry(p)
    assert fragment in str(exc.value)


# --- load_registry ----------------------------------------------------------


def test_load_registry_reads_config_adoption_and_entries():
    reg = jc.load_registry(VALID)
    assert reg.config == {"schema_version": 1, "team": "example-team", "machinery_ref": "v1"}
    assert reg.adoption == {"example-cli": ["alice", "bob"], "legacy-script": ["carol"]}
    names = sorted(e.frontmatter["name"] for e in reg.entries)
    assert names == ["example-cli", "legacy-script", "notes-skill"]
    assert reg.problems == []


def test_load_registry_ignores_entries_readme():
    reg = jc.load_registry(VALID)
    assert (VALID / "entries" / "README.md").is_file()
    assert all(e.path.name != "README.md" for e in reg.entries)


def test_load_registry_records_parse_errors_per_entry():
    reg = jc.load_registry(FIXTURES / "invalid" / "frontmatter-malformed")
    assert len(reg.entries) == 1
    entry = reg.entries[0]
    assert entry.frontmatter is None
    assert entry.error and "YAML" in entry.error


def test_load_registry_missing_files_are_reported_not_raised(tmp_path):
    reg = jc.load_registry(tmp_path)
    assert reg.entries == []
    assert reg.adoption == {}
    assert reg.config is None
    assert any(f == "jocasta.yaml" for f, _ in reg.problems)


def test_load_registry_empty_adoption_file_is_empty_mapping(tmp_path):
    (tmp_path / "jocasta.yaml").write_text("schema_version: 1\n")
    (tmp_path / "adoption.yaml").write_text("")
    reg = jc.load_registry(tmp_path)
    assert reg.adoption == {}
    assert reg.problems == []


def test_load_registry_non_mapping_adoption_is_a_problem(tmp_path):
    (tmp_path / "jocasta.yaml").write_text("schema_version: 1\n")
    (tmp_path / "adoption.yaml").write_text("- alice\n")
    reg = jc.load_registry(tmp_path)
    assert reg.adoption == {}
    assert any(f == "adoption.yaml" for f, _ in reg.problems)


# --- helpers -----------------------------------------------------------------


@pytest.mark.parametrize("name", ["a", "a-b", "tool2", "my-tool-3"])
def test_is_kebab_accepts(name):
    assert jc.is_kebab(name)


@pytest.mark.parametrize("name", ["", "A", "a_b", "-a", "a-", "a--b", "a b", "a.b"])
def test_is_kebab_rejects(name):
    assert not jc.is_kebab(name)


@pytest.mark.parametrize("a, b", [("alice", "alice"), ("Alice", "alice"), ("ALICE", "aLiCe"), ("octo-cat", "Octo-Cat")])
def test_same_login_ignores_case(a, b):
    # GitHub logins are case-insensitive; the API and the entry may spell one differently.
    assert jc.same_login(a, b)
    assert jc.same_login(b, a)


@pytest.mark.parametrize("a, b", [("alice", "alicia"), ("alice", "alice2"), ("alice", ""), ("", ""), ("alice", None), (None, None), ("alice", 1), ("alice", ["alice"])])
def test_same_login_rejects_different_or_non_string_logins(a, b):
    assert not jc.same_login(a, b)


@pytest.mark.parametrize("value", [dt.date(2026, 9, 4), "2026-09-04"])
def test_is_iso_date_accepts(value):
    assert jc.is_iso_date(value)


@pytest.mark.parametrize(
    "value",
    [None, "", "20260904", "2026-9-4", "September 4", "2026-13-01", dt.datetime(2026, 9, 4, 1), 20260904],
)
def test_is_iso_date_rejects(value):
    assert not jc.is_iso_date(value)


@pytest.mark.parametrize("value", ["https://example.com", "http://example.com/x?y=1", "https://github.com/o/r"])
def test_is_http_url_accepts(value):
    assert jc.is_http_url(value)


@pytest.mark.parametrize("value", [None, "", "  ", "not a url", "ftp://example.com/x", "https://", "example.com/x", 42])
def test_is_http_url_rejects(value):
    assert not jc.is_http_url(value)


@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://github.com/example-org/tool", ("example-org", "tool")),
        ("https://github.com/example-org/tool.git", ("example-org", "tool")),
        ("https://github.com/example-org/tool/tree/main/sub", ("example-org", "tool")),
        ("https://www.github.com/example-org/tool", ("example-org", "tool")),
        ("https://github.com/example-org", None),
        ("https://example.com/example-org/tool", None),
    ],
)
def test_github_repo_from_url(url, expected):
    assert jc.github_repo_from_url(url) == expected


# --- is_reachable -----------------------------------------------------------


def _completed(returncode, stderr=""):
    return subprocess.CompletedProcess(args=["gh"], returncode=returncode, stdout="", stderr=stderr)


def test_is_reachable_github_uses_gh_api(monkeypatch):
    calls = []

    def fake_run_gh(args, timeout):
        calls.append(args)
        return _completed(0)

    monkeypatch.setattr(jc, "run_gh", fake_run_gh)
    ok, reason = jc.is_reachable("https://github.com/example-org/tool.git")
    assert ok is True
    assert calls == [["api", "repos/example-org/tool"]]
    assert "gh api" in reason


def test_is_reachable_github_failure_reports_gh_stderr(monkeypatch):
    monkeypatch.setattr(jc, "run_gh", lambda args, timeout: _completed(1, "gh: Not Found (HTTP 404)"))
    ok, reason = jc.is_reachable("https://github.com/example-org/tool")
    assert ok is False
    assert "Not Found" in reason


def test_is_reachable_github_without_gh_degrades_gracefully(monkeypatch):
    def missing(args, timeout):
        raise FileNotFoundError("gh")

    monkeypatch.setattr(jc, "run_gh", missing)
    ok, reason = jc.is_reachable("https://github.com/example-org/tool")
    assert ok is False
    assert reason == "gh not found"


def test_is_reachable_github_timeout(monkeypatch):
    def slow(args, timeout):
        raise subprocess.TimeoutExpired(cmd="gh", timeout=timeout)

    monkeypatch.setattr(jc, "run_gh", slow)
    ok, reason = jc.is_reachable("https://github.com/example-org/tool", timeout=3)
    assert ok is False
    assert "timed out" in reason and "3" in reason


def test_is_reachable_github_url_without_repo():
    ok, reason = jc.is_reachable("https://github.com/example-org")
    assert ok is False
    assert "repository" in reason


class _FakeResponse:
    def __init__(self, status):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_is_reachable_http_head_success(monkeypatch):
    seen = []

    def fake_urlopen(req, timeout):
        seen.append((req.get_method(), req.full_url, timeout))
        return _FakeResponse(200)

    monkeypatch.setattr(jc, "urlopen", fake_urlopen)
    ok, reason = jc.is_reachable("https://example.com/tools/thing")
    assert ok is True
    assert seen == [("HEAD", "https://example.com/tools/thing", 10.0)]
    assert "200" in reason


def test_is_reachable_http_falls_back_to_get_when_head_refused(monkeypatch):
    methods = []

    def fake_urlopen(req, timeout):
        methods.append(req.get_method())
        if req.get_method() == "HEAD":
            raise urllib.error.HTTPError(req.full_url, 405, "Method Not Allowed", {}, None)
        return _FakeResponse(200)

    monkeypatch.setattr(jc, "urlopen", fake_urlopen)
    ok, _ = jc.is_reachable("https://example.com/x")
    assert ok is True
    assert methods == ["HEAD", "GET"]


def test_is_reachable_http_error_status(monkeypatch):
    def fake_urlopen(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)

    monkeypatch.setattr(jc, "urlopen", fake_urlopen)
    ok, reason = jc.is_reachable("https://example.com/x")
    assert ok is False
    assert "404" in reason


def test_is_reachable_http_connection_error(monkeypatch):
    def fake_urlopen(req, timeout):
        raise urllib.error.URLError("nodename nor servname provided")

    monkeypatch.setattr(jc, "urlopen", fake_urlopen)
    ok, reason = jc.is_reachable("https://nowhere.invalid/x")
    assert ok is False
    assert "nodename" in reason


def test_is_reachable_http_timeout(monkeypatch):
    def fake_urlopen(req, timeout):
        raise TimeoutError()

    monkeypatch.setattr(jc, "urlopen", fake_urlopen)
    ok, reason = jc.is_reachable("https://example.com/x", timeout=2)
    assert ok is False
    assert "timed out" in reason


@pytest.mark.parametrize("url", ["", "not a url", "ftp://example.com/x", "file:///etc/hosts", None])
def test_is_reachable_rejects_non_http_urls(url):
    ok, reason = jc.is_reachable(url)
    assert ok is False
    assert "http" in reason.lower()


# --- check_source: a flagged source passes on any answer from the host ----------

GH_URL = "https://github.com/example-org/tool"
WEB_URL = "https://example.com/x"


def _fake_http(monkeypatch, *, status=None, error=None):
    """Fake the HTTP layer: ``status`` answers every request with that code, ``error`` raises it."""

    def fake_urlopen(req, timeout):
        if error is not None:
            raise error
        if status >= 400:
            raise urllib.error.HTTPError(req.full_url, status, "x", {}, None)
        return _FakeResponse(status)

    monkeypatch.setattr(jc, "urlopen", fake_urlopen)


@pytest.mark.parametrize("status", [401, 403, 404, 410, 500, 502, 503])
def test_flagged_http_source_passes_on_any_answer(monkeypatch, status):
    _fake_http(monkeypatch, status=status)
    ok, reason = jc.check_source(WEB_URL, auth_required=True)
    assert ok is True
    assert str(status) in reason
    assert (jc.SIGN_IN_NOTE in reason) == (status in (401, 403))


@pytest.mark.parametrize(
    "error",
    [
        urllib.error.URLError("nodename nor servname provided"),  # DNS failure
        urllib.error.URLError(ConnectionRefusedError(61, "Connection refused")),
        urllib.error.URLError(ssl.SSLCertVerificationError("certificate verify failed")),
        TimeoutError(),
        urllib.error.URLError(TimeoutError()),
    ],
    ids=["dns", "refused", "tls", "timeout", "timeout-wrapped"],
)
def test_flagged_http_source_fails_only_when_nothing_answers(monkeypatch, error):
    _fake_http(monkeypatch, error=error)
    ok, reason = jc.check_source(WEB_URL, auth_required=True)
    assert ok is False
    assert reason == jc.is_reachable(WEB_URL)[1]


def test_flagged_http_source_still_reachable_when_head_is_refused_then_get_answers(monkeypatch):
    _fake_http(monkeypatch, status=200)
    assert jc.check_source(WEB_URL, auth_required=True)[0] is True


@pytest.mark.parametrize(
    "stderr",
    [
        "gh: Not Found (HTTP 404)",
        "gh: Bad credentials (HTTP 401)",
        "gh: Resource not accessible by integration (HTTP 403)",
        "gh: Server Error (HTTP 500)",
        "gh: Bad Gateway (HTTP 502)",
    ],
)
def test_flagged_github_source_passes_when_gh_reports_an_http_status(monkeypatch, stderr):
    monkeypatch.setattr(jc, "run_gh", lambda args, timeout: _completed(1, stderr))
    ok, reason = jc.check_source(GH_URL, auth_required=True)
    assert ok is True
    assert reason.startswith("HTTP ")


def test_flagged_github_404_is_an_access_refusal_that_names_the_sign_in(monkeypatch):
    monkeypatch.setattr(jc, "run_gh", lambda args, timeout: _completed(1, "gh: Not Found (HTTP 404)"))
    assert jc.check_source(GH_URL, auth_required=True) == (True, "HTTP 404; the source needs a sign-in")


def test_flagged_github_source_passes_when_gh_succeeds(monkeypatch):
    monkeypatch.setattr(jc, "run_gh", lambda args, timeout: _completed(0))
    ok, reason = jc.check_source(GH_URL, auth_required=True)
    assert ok is True and "gh api" in reason


def _gh_hangs(args, timeout):
    raise subprocess.TimeoutExpired(cmd="gh", timeout=timeout)


def _gh_missing(args, timeout):
    raise FileNotFoundError("gh")


@pytest.mark.parametrize(
    "fake_gh",
    [
        _gh_hangs,
        _gh_missing,
        lambda args, timeout: _completed(1, "error connecting to api.github.com"),
        lambda args, timeout: _completed(1, "gh: To use GitHub CLI in a GitHub Actions workflow, set the GH_TOKEN environment variable."),
        lambda args, timeout: _completed(4),
    ],
    ids=["timeout", "absent", "dns-style", "no-token", "no-stderr"],
)
def test_flagged_github_source_fails_when_gh_reports_no_http_status(monkeypatch, fake_gh):
    monkeypatch.setattr(jc, "run_gh", fake_gh)
    ok, reason = jc.check_source(GH_URL, auth_required=True)
    assert ok is False
    assert reason == jc.is_reachable(GH_URL)[1]


def test_flagged_github_url_without_a_repository_still_fails():
    assert jc.check_source("https://github.com/example-org", auth_required=True)[0] is False


@pytest.mark.parametrize("status", [401, 403, 404, 500])
def test_unflagged_source_gets_exactly_the_is_reachable_answer(monkeypatch, status):
    _fake_http(monkeypatch, status=status)
    assert jc.check_source(WEB_URL) == jc.is_reachable(WEB_URL)
    assert jc.check_source(WEB_URL, auth_required=False) == jc.is_reachable(WEB_URL)
    assert jc.check_source(WEB_URL)[0] is False


def test_check_source_uses_the_reachability_it_is_given():
    assert jc.check_source(WEB_URL, auth_required=True, reachability=lambda url: (False, "HTTP 503")) == (True, "HTTP 503; the host answered")
    assert jc.check_source(WEB_URL, auth_required=True, reachability=lambda url: (True, "stubbed")) == (True, "stubbed")


@pytest.mark.parametrize(
    "url, reason, expected",
    [
        (WEB_URL, "HTTP 401", True),
        (WEB_URL, "HTTP 403", True),
        (WEB_URL, "HTTP 404", False),
        (WEB_URL, "HTTP 500", False),
        (WEB_URL, "connection failed: HTTP 403", False),
        (GH_URL, "gh api repos/example-org/tool failed: gh: Not Found (HTTP 404)", True),
        (GH_URL, "gh api repos/example-org/tool failed: gh: Forbidden (HTTP 403)", True),
        (GH_URL, "gh api repos/example-org/tool failed: gh: Server Error (HTTP 500)", False),
        (GH_URL, "gh api repos/example-org/tool failed: exit status 1", False),
        (GH_URL, "gh api repos/example-org/tool timed out after 10s", False),
        (GH_URL, "gh not found", False),
    ],
)
def test_is_access_refusal(url, reason, expected):
    assert jc.is_access_refusal(url, reason) is expected


# --- source_credential (charter D-13, P-4) -----------------------------------

LISTED_PARAMS = (
    "X-Amz-Signature", "X-Amz-Credential", "X-Goog-Signature", "X-Goog-Credential", "sig", "token", "access_token", "key", "api_key",
    "private_token", "access_key", "api-key", "x-api-key", "subscription-key",
)


def test_credential_param_list_names_at_least_the_documented_parameters():
    assert set(LISTED_PARAMS) <= set(jc.CREDENTIAL_PARAMS)


@pytest.mark.parametrize("url", ["https://alice@example.com/repo", "https://alice:hunter2@example.com/repo", "https://:hunter2@example.com/", "https://@example.com/"])
def test_source_credential_finds_userinfo(url):
    assert jc.source_credential(url) == "userinfo"


@pytest.mark.parametrize("param", jc.CREDENTIAL_PARAMS)
def test_source_credential_finds_every_listed_parameter(param):
    assert jc.source_credential(f"https://example.com/file?{param}=abc") == param
    assert jc.source_credential(f"https://example.com/file?tab=readme&{param}=abc&page=2") == param


@pytest.mark.parametrize("param", jc.CREDENTIAL_PARAMS)
def test_source_credential_finds_every_listed_parameter_in_the_fragment_and_after_a_semicolon(param):
    assert jc.source_credential(f"https://example.com/file#{param}=abc") == param
    assert jc.source_credential(f"https://example.com/file#tab=readme&{param}=abc") == param
    assert jc.source_credential(f"https://example.com/file#tab=readme;{param}=abc") == param
    assert jc.source_credential(f"https://example.com/file?a=1;{param}=abc") == param
    assert jc.source_credential(f"https://example.com/file?{param}=abc;a=1#top") == param


@pytest.mark.parametrize("url, expected", [
    ("https://x.example/a?a=1;token=S", "token"),
    ("https://x.example/a#access_token=S", "access_token"),
    ("https://x.example/a?private_token=S", "private_token"),
    ("https://x.example/a?access_key=S", "access_key"),
    ("https://x.example/a?api-key=S", "api-key"),
    ("https://x.example/a?x-api-key=S", "x-api-key"),
    ("https://x.example/a#X-API-KEY=S", "x-api-key"),
    ("https://x.example/a#%74oken=S", "token"),
    ("https://x.example/a?page=2#section&token=S", "token"),
])
def test_source_credential_names_the_part_for_the_reported_gaps(url, expected):
    assert jc.source_credential(url) == expected


@pytest.mark.parametrize("url, expected", [
    ("https://app.example/#/share?token=S", "token"),
    ("https://app.example/#!/x?access_token=S", "access_token"),
    ("https://app.example/#/a?page=2&api-key=S", "api-key"),
    ("https://app.example/#/a?page=2?sig=S", "sig"),
    ("https://[::1/x#/share?token=S", "token"),
    ("https://app.example/?token=S#/docs?page=2", "token"),
])
def test_source_credential_reads_a_hash_routed_query_in_the_fragment(url, expected):
    assert jc.source_credential(url) == expected


@pytest.mark.parametrize("url", [
    "https://app.example/#/docs?page=2",
    "https://app.example/#section?token=",
    "https://app.example/#/share?token",
    "https://app.example/#token",
    "https://app.example/#L10-L20",
    "https://app.example/#json=abc,KEY",
    "https://app.example/#/share?tokens=S&monkey=1",
    "https://app.example/docs?a=1?token=S-not-a-pair-separator-in-a-query",
])
def test_source_credential_leaves_hash_routed_non_credentials_alone(url):
    assert jc.source_credential(url) is None


def test_a_question_mark_does_not_separate_pairs_in_the_query():
    assert jc.source_credential("https://example.com/x?a=1?token=S") is None


def test_not_http_url_failure_withholds_anything_with_an_at_sign():
    assert jc.not_http_url_failure("htps://github.com/x") == "'htps://github.com/x' is not an http(s) URL"
    assert jc.not_http_url_failure("https://[::1/x") == "'https://[::1/x' is not an http(s) URL"
    assert jc.not_http_url_failure(None) == "None is not an http(s) URL"
    assert jc.not_http_url_failure("htps://github.com/x", subject="source") == "source 'htps://github.com/x' is not an http(s) URL"
    withheld = "is not an http(s) URL (not quoted: it contains `@`)"
    for source in ("ftp:/user:SECRET@host/x", "mailto:someone@example.com", ["a@b"]):
        assert jc.not_http_url_failure(source) == withheld
        assert "SECRET" not in jc.not_http_url_failure(source)
    assert jc.not_http_url_failure("ftp:/user:SECRET@host/x", subject="source") == (
        "source (not quoted: it contains `@`) is not an http(s) URL"
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/docs#token",
        "https://example.com/docs#api-key",
        "https://example.com/docs#key",
        "https://example.com/docs#L10-L20",
        "https://example.com/docs#json=abc,KEY",
        "https://example.com/docs#token=",
        "https://example.com/docs#monkey=1&tokens=2",
        "https://example.com/docs?page=2;sort=asc#section",
        "https://example.com/docs?monkey=1;keyboard=2",
        "https://example.com/docs?a=token;b=key",
        "https://example.com/docs#a=1;b=token",
        "https://example.com/docs?a=b#c=d",
    ],
)
def test_source_credential_ignores_fragment_anchors_and_values_that_only_look_like_names(url):
    assert jc.source_credential(url) is None


@pytest.mark.parametrize(
    "url",
    [
        "https:/user:hunter2@example.com/x",
        "https:user:hunter2@example.com/x",
        "https:///user:hunter2@example.com/x",
        "http:/user:hunter2@example.com/x",
        "HTTPS:/user:hunter2@example.com/x",
        "https:/user@example.com/x",
        "https://user:hunter2@[::1/x",
        "https:/user:hunter2@[::1/x",
        "https://user:hunter2@[::1]x/y",
        "ssh://git:hunter2@[::1/x",
        "//alice:hunter2@[::1/x",
        "ht\ttps://alice:hunter2@[::1/x",
        "https://alice:hunter2@[::1/x\n",
        "ht\r\ntps://alice:hunter2@[::1/x",
        "//alice:hunter2@example.com/x",
    ],
)
def test_source_credential_finds_userinfo_in_malformed_addresses(url):
    assert jc.source_credential(url) == "userinfo"


@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://[::1/x?token=S", "token"),
        ("https://[::1/x#access_token=S", "access_token"),
        ("https://[::1/x?tab=readme", None),
        ("https://[::1/x", None),
        ("https://[::1/x#token", None),
        ("mailto:someone@example.com", None),
        ("mailto:someone@example.com?subject=hi", None),
        ("https:/example.com/x", None),
        ("https:/example.com/a/b@c", None),
        ("https://example.com/a@b", None),
    ],
)
def test_source_credential_on_malformed_or_non_http_addresses_without_userinfo(url, expected):
    assert jc.source_credential(url) == expected


@pytest.mark.parametrize("url", ["https://[::1/x", "https://user:hunter2@[::1/x", "https://[::1]x/y", "http://[", "https://exa\u2100mple.com/"])
def test_no_source_helper_raises_on_an_unparseable_address(url):
    assert jc.is_http_url(url) is False
    assert jc.is_reachable(url)[0] is False
    assert jc.github_repo_from_url(url) is None
    # not an http(s) URL, so never a github.com one: a status is read from the reason alone
    assert jc.answered_status(url, "gh api repos/a/b failed: gh: Not Found (HTTP 404)") is None
    assert jc.is_access_refusal(url, "gh api repos/a/b failed: gh: Not Found (HTTP 404)") is False
    assert jc.source_credential(url) in (None, "userinfo")


@pytest.mark.parametrize("url", ["https://example.com/x", "http://example.com", "https://github.com/example-org/tool"])
def test_is_http_url_still_accepts_ordinary_addresses(url):
    assert jc.is_http_url(url) is True


@pytest.mark.parametrize("variant", ["x-amz-signature", "X-AMZ-SIGNATURE", "SIG", "Access_Token", "API_KEY", "Key"])
def test_source_credential_is_case_insensitive_and_reports_the_listed_name(variant):
    found = jc.source_credential(f"https://example.com/file?{variant}=abc")
    assert found is not None and found.casefold() == variant.casefold() and found in jc.CREDENTIAL_PARAMS


def test_source_credential_decodes_the_parameter_name():
    assert jc.source_credential("https://example.com/file?%74oken=abc") == "token"


@pytest.mark.parametrize("name", ["monkey", "keyboard", "tokens", "mysig", "signature_help", "sigma", "api_keys", "pkey", "keys"])
def test_source_credential_ignores_names_that_only_contain_a_listed_word(name):
    assert jc.source_credential(f"https://example.com/file?{name}=abc") is None


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/repo",
        "https://github.com/example-org/tool",
        "https://example.com/docs?tab=readme",
        "https://example.com/docs?page=2&sort=asc",
        "https://example.com/docs?monkey=1",
        "https://example.com/path/with@sign/in/it",
        "https://example.com/docs?email=alice@example.com",
        "",
        "not a url",
    ],
)
def test_source_credential_passes_harmless_addresses(url):
    assert jc.source_credential(url) is None


@pytest.mark.parametrize("value", [None, 42, ["https://a@example.com/"], {"source": "x"}])
def test_source_credential_ignores_non_strings(value):
    assert jc.source_credential(value) is None

def test_schema_md_documents_every_credential_parameter_and_cites_the_charter():
    schema = (Path(__file__).resolve().parent.parent / "skills" / "jocasta" / "references" / "schema.md").read_text(encoding="utf-8")
    row = next(line for line in schema.splitlines() if line.startswith("| `source` |"))
    for param in jc.CREDENTIAL_PARAMS:
        assert f"`{param}`" in row, f"schema.md's source row does not list {param!r}"
    assert "userinfo" in row and "D-13" in row and "P-4" in row


def test_credential_failure_names_the_part_and_nothing_else():
    assert jc.credential_failure("userinfo").startswith("carries a credential (userinfo);")
    assert jc.credential_failure("sig").startswith("carries a credential (parameter `sig`);")


# --- schema vocabulary, entry_owner, failure_detail --------------------------


def test_schema_vocabulary_is_defined_once_here():
    assert jc.KINDS == ("cli", "script", "skill", "demo", "app", "doc", "deck", "video")
    assert jc.STATUSES == ("active", "deprecated") == (jc.STATUS_ACTIVE, jc.STATUS_DEPRECATED)
    assert jc.ROUTES == ("owner", "consensus", "stale-source") == (jc.ROUTE_OWNER, jc.ROUTE_CONSENSUS, jc.ROUTE_STALE_SOURCE)
    assert jc.KNOWN_KEYS == ("name", "owner", "source", "auth_required", "kind", "install", "registered", "status", "deprecated")
    assert jc.DEPRECATED_KEYS == ("route", "date", "note")


@pytest.mark.parametrize(
    "frontmatter, expected",
    [
        ({"owner": "alice"}, "alice"),
        ({"owner": "Alice-2"}, "Alice-2"),
        ({"owner": None}, None),
        ({}, None),
        ({"owner": ""}, None),
        ({"owner": "   "}, None),
        ({"owner": 42}, None),
        ({"owner": ["alice"]}, None),
    ],
)
def test_entry_owner_is_a_non_blank_string_or_none(frontmatter, expected):
    assert jc.entry_owner(frontmatter) == expected


@pytest.mark.parametrize(
    "frontmatter, expected",
    [
        ({"auth_required": True}, True),
        ({"auth_required": False}, False),
        ({}, False),
        ({"auth_required": "yes"}, False),
        ({"auth_required": "true"}, False),
        ({"auth_required": 1}, False),
        ({"auth_required": None}, False),
    ],
)
def test_entry_auth_required_is_true_only_for_a_yaml_boolean_true(frontmatter, expected):
    assert jc.entry_auth_required(frontmatter) is expected


def test_failure_detail_prefers_collapsed_stderr():
    result = subprocess.CompletedProcess(["gh"], 1, stdout="", stderr="gh: Not Found\n  (HTTP 404)\n")
    assert jc.failure_detail(result) == "gh: Not Found (HTTP 404)"


def test_failure_detail_falls_back_to_the_exit_status():
    result = subprocess.CompletedProcess(["gh"], 3, stdout="", stderr="  \n")
    assert jc.failure_detail(result) == "exit status 3"


def test_one_line_has_no_private_alias():
    assert not hasattr(jc, "_one_line")


def test_scripts_share_the_owner_and_failure_detail_helpers():
    """Every script reads an entry's owner and a subprocess failure through jocasta_common, not a private copy."""
    scripts = Path(jc.__file__).resolve().parent
    for name in ("consensus_merge.py", "stale_sweep.py", "validate.py"):
        text = (scripts / name).read_text(encoding="utf-8")
        assert "jc.entry_owner(" in text, f"{name} does not read the owner through jc.entry_owner"
        assert "isinstance(owner, str) and owner.strip()" not in text, f"{name} re-implements entry_owner"
        assert "exit status {" not in text, f"{name} re-inlines failure_detail"


def test_scripts_read_auth_required_through_the_shared_helper():
    scripts = Path(jc.__file__).resolve().parent
    for path in scripts.glob("*.py"):
        assert '.get("auth_required") is True' not in path.read_text(encoding="utf-8"), f"{path.name} re-implements entry_auth_required"
    for name in ("stale_sweep.py", "validate.py"):
        assert "jc.entry_auth_required(" in (scripts / name).read_text(encoding="utf-8"), f"{name} does not use jc.entry_auth_required"


# --- YAML errors never quote the document (charter D-13, P-4) -----------------

_SECRET_FRONTMATTERS = {
    "unclosed-quote": 'source: "https://alice:SECRET@example.com/x\n',
    "colon-in-value": "source: https://example.com/x?token=SECRET: y\n",
    "open-flow": "name: [x\nsource: https://example.com/x?token=SECRET\n",
}


@pytest.mark.parametrize("frontmatter", list(_SECRET_FRONTMATTERS.values()), ids=list(_SECRET_FRONTMATTERS))
def test_a_yaml_error_in_frontmatter_names_a_line_and_never_quotes_the_document(frontmatter):
    with pytest.raises(jc.EntryError) as caught:
        jc.parse_entry_text(f"---\n{frontmatter}---\nbody\n")
    message = str(caught.value)
    assert message.startswith("frontmatter is not valid YAML: ")
    assert re.search(r"\(line \d+, column \d+\)", message)
    assert "SECRET" not in message and "\n" not in message


def test_a_yaml_error_without_marks_gives_a_one_line_detail_with_no_document_text():
    bare = jc.yaml.YAMLError("source: https://example.com/x?token=SECRET")
    detail = jc.yaml_error_detail(bare)
    assert detail == "could not be parsed"
    marked = jc.yaml.MarkedYAMLError(problem="bad thing")
    assert jc.yaml_error_detail(marked) == "bad thing"


def test_a_yaml_error_in_the_config_file_never_quotes_the_document(tmp_path):
    (tmp_path / "jocasta.yaml").write_text("team: [x\nsource: https://example.com/x?token=SECRET\n", encoding="utf-8")
    problems: list[tuple[str, str]] = []
    assert jc._load_yaml_mapping(tmp_path / "jocasta.yaml", problems, required=True) is None
    (name, detail), = problems
    assert name == "jocasta.yaml" and "SECRET" not in detail and re.search(r"line \d+", detail)
