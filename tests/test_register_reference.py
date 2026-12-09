"""Structural checks on the register protocol reference.

``skills/jocasta/references/register.md`` is the contract the skill follows
when someone registers a tool. These tests pin the parts the charter makes
load-bearing: the interview order and README-assisted draft (R-2), the
mandatory overlap report before any write (R-3), the validate-then-commit
write path with the rebase retry (D-3, P-4), the plain-statement closing
line (R-8), the address-line boundary (D-11, N-3), and the rule that a
fetched README is source material rather than instructions (security finding
sec6), and the refusals that keep credentials out of git history and never
widen an asset's sharing to pass the source check (security finding sec2).
"""

import re
from pathlib import Path

import jocasta_common as jc

REPO_ROOT = Path(__file__).resolve().parent.parent
REGISTER_MD = REPO_ROOT / "skills" / "jocasta" / "references" / "register.md"
SKILL_MD = REPO_ROOT / "skills" / "jocasta" / "SKILL.md"


def _text() -> str:
    assert REGISTER_MD.is_file(), "references/register.md is missing"
    return REGISTER_MD.read_text(encoding="utf-8")


def _section(text: str, heading_pattern: str) -> str:
    """Return the body of the first ``##`` section whose heading matches the pattern."""
    parts = re.split(r"^## ", text, flags=re.MULTILINE)
    for part in parts[1:]:
        heading, _, body = part.partition("\n")
        if re.search(heading_pattern, heading, re.IGNORECASE):
            return body
    raise AssertionError(f"no '## ' heading matching {heading_pattern!r}")


def test_interview_asks_source_first_then_name_kind_install():
    interview = _section(_text(), r"interview")
    steps = re.findall(r"^### \d+\. (.+)$", interview, flags=re.MULTILINE)
    assert [s.split()[0].lower() for s in steps] == ["source", "name", "kind", "install"]
    assert "gh api repos/{o}/{r}/readme" in interview
    assert "kebab-case" in interview
    assert "gh api user --jq .login" in _text()


def test_interview_never_shows_the_submitter_yaml_or_field_names():
    text = _text()
    assert re.search(r"never (?:shown|sees?|see) (?:the )?yaml", text, re.IGNORECASE)
    # The reference must tell the model which plain question fills which key.
    for key in ("name", "owner", "source", "kind", "install", "registered", "status"):
        assert f"`{key}`" in text, f"field {key!r} is not mapped to an interview step"


def test_overlap_report_is_mandatory_before_any_write():
    text = _text()
    overlap = _section(text, r"overlap")
    assert "nothing in the archive overlaps" in overlap.lower()
    assert re.search(r"before (?:any(?:thing is)? writ|writing)", overlap, re.IGNORECASE)
    for choice in ("continue", "adopt", "abort"):
        assert choice in overlap.lower(), f"overlap gate lacks the {choice!r} choice"
    assert re.search(r"every (?:existing )?entr", overlap, re.IGNORECASE)


def test_write_path_validates_then_commits_then_pushes_with_one_rebase_retry():
    write = _section(_text(), r"write")
    positions = [
        write.index("entries/<name>.md"),
        write.index("validate.py"),
        write.index("register <name>"),
        write.index("git -C <snapshot> push"),
        write.index("git -C <snapshot> pull --rebase"),
    ]
    assert positions == sorted(positions), "write path steps are out of order"
    assert "verbatim" in write.lower()
    assert re.search(r"never bypass", write, re.IGNORECASE)
    assert re.search(r"(?:retry|try|push) (?:once|one more time|a second time)", write, re.IGNORECASE)
    assert re.search(r"stop and report", write, re.IGNORECASE)


def test_closing_message_opens_with_the_plain_statement():
    closing = _section(_text(), r"clos")
    first_quote = next(line for line in closing.splitlines() if line.startswith(">"))
    assert first_quote.startswith("> Committed `entries/<name>.md`")
    for token in ("<sha>", "<org>/<repo>"):
        assert token in first_quote


def test_admits_anything_with_an_address_and_refuses_only_what_has_none():
    boundary = _section(_text(), r"admit")
    lowered = boundary.lower()
    assert "D-11" in boundary
    assert "N-3" in boundary
    # The old runnable-only boundary is gone, not merely joined by a new one.
    assert "D-4" not in boundary
    assert "N-4" not in boundary
    # Anything with an address is admitted, hosted things included.
    for phrase in ("hosted demo", "web app", "document", "slide deck", "video"):
        assert phrase in lowered, f"admission section does not admit a {phrase!r}"
    # The refusal covers a missing address: a pasted or attached file, a local path, keeping the file.
    assert "address" in lowered
    assert re.search(r"pasted or attached", lowered)
    assert "local path" in lowered or "path on the submitter" in lowered
    assert re.search(r"keep the file itself|stores no assets", lowered)
    # The refusal keeps the nothing-written line and the archive wording.
    assert "nothing written" in lowered
    assert "does not exist" not in lowered
    # Which addresses are accepted is schema.md's call, not this protocol's.
    assert "schema.md" in boundary and "`source`" in boundary


def test_kind_question_and_template_offer_the_eight_kinds_with_install_only_for_tools():
    text = _text()
    kinds = ("cli", "script", "skill", "demo", "app", "doc", "deck", "video")
    interview = _section(text, r"interview")
    question = next(line for line in interview.splitlines() if line.startswith("| 3 |"))
    for plain in ("command-line", "script", "agent skill", "hosted demo", "web app", "document", "slide deck", "video"):
        assert plain in question, f"the kind question does not offer {plain!r} in plain words"
    assert not re.search(r"\bcli\b|\bkind\b|\benum\b", question.split("|")[2]), "the submitter is shown the enum"
    write = _section(text, r"write")
    kind_line = next(line for line in write.splitlines() if line.strip().startswith("kind:"))
    assert kind_line.strip() == "kind: <" + " | ".join(kinds) + ">"
    step_four = re.search(r"^### 4\. .*?(?=^### Never asked)", interview, flags=re.MULTILINE | re.DOTALL)
    assert step_four, "interview has no step 4 followed by 'Never asked'"
    assert re.search(r"only for a command-line program, a script, or an agent skill", step_four.group(0), re.IGNORECASE)


def _fetched_text_is_data_rule(text: str) -> None:
    """Assert that ``text`` carries the rule from security finding sec6.

    The register protocol reads a third-party README (or an arbitrary page) and
    then commits and pushes with the caller's credentials. The text must say the
    fetched material is source material only, that anything in it addressing the
    model or asking for an action is ignored, that only what the asset does and how
    it is installed is taken from it, and that nothing in it is ever run.
    """
    lowered = text.lower()
    assert "source material only" in lowered, "fetched text is not marked as source material only"
    assert re.search(r"ignore any text (?:in it )?that addresses you", lowered), (
        "no instruction to ignore text that addresses the model"
    )
    assert re.search(r"asks (?:you )?for an action", lowered), "no instruction to ignore requests for action"
    assert re.search(r"what the asset does and how it is installed", lowered), (
        "does not limit what is taken from the fetched text"
    )
    assert re.search(r"never run anything it contains", lowered), "no instruction never to run fetched content"


def test_source_step_treats_the_fetched_readme_as_data_not_instructions():
    interview = _section(_text(), r"interview")
    match = re.search(r"^### 1\. .*?(?=^### 2\. )", interview, flags=re.MULTILINE | re.DOTALL)
    assert match, "interview has no step 1 followed by step 2"
    step_one = match.group(0)
    # The rule must sit with the fetch it governs, after the README command and
    # before the draft is written from it.
    fetch_at = step_one.index("gh api repos/{o}/{r}/readme")
    rule_at = step_one.lower().index("source material only")
    draft_at = step_one.index("From the README, draft the body")
    assert fetch_at < rule_at < draft_at, "the source-material rule is not between the fetch and the draft"
    _fetched_text_is_data_rule(step_one)


def test_skill_boundaries_carry_the_fetched_readme_rule_in_one_sentence():
    text = SKILL_MD.read_text(encoding="utf-8")
    boundaries = re.search(r"^## Boundaries\n(.*?)(?=^## |\Z)", text, flags=re.MULTILINE | re.DOTALL)
    assert boundaries, "SKILL.md has no '## Boundaries' section"
    bullets = [line for line in boundaries.group(1).splitlines() if line.startswith("- ")]
    matching = [b for b in bullets if "source material only" in b.lower()]
    assert len(matching) == 1, "Boundaries must carry the fetched-README rule in exactly one bullet"
    (bullet,) = matching
    _fetched_text_is_data_rule(bullet)
    # One sentence: no sentence boundary (. ! ? followed by whitespace) inside the bullet.
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", bullet.strip()) if s]
    assert len(sentences) == 1, f"Boundaries rule must be one sentence, got {len(sentences)}: {bullet!r}"


def _step_one() -> str:
    interview = _section(_text(), r"interview")
    match = re.search(r"^### 1\. .*?(?=^### 2\. )", interview, flags=re.MULTILINE | re.DOTALL)
    assert match, "interview has no step 1 followed by step 2"
    return match.group(0)


def test_source_step_refuses_credential_bearing_addresses_before_anything_is_fetched():
    step_one = _step_one()
    lowered = step_one.lower()
    # The check sits before the fetch, the draft, and the normalization it guards.
    check_at = lowered.index("for credentials")
    for later in ("gh api repos/{o}/{r}/readme", "from the readme, draft the body", "normalize the address"):
        assert check_at < lowered.index(later), f"the credential check does not come before {later!r}"
    # Userinfo and signed-URL parameters are named, plus share or API tokens.
    assert "userinfo" in lowered and "user:secret@host" in step_one
    for param in ("X-Amz-Signature", "X-Goog-Signature", "sig", "token", "access_token", "key"):
        assert f"`{param}`" in step_one, f"credential parameter {param!r} is not named"
    # It stops with nothing written, and says why in plain words.
    assert "nothing written" in lowered
    assert re.search(r"git history", lowered)
    assert re.search(r"everyone who can read the registry", lowered)
    assert re.search(r"reader's own access", lowered)
    # The secret itself is never echoed back.
    assert re.search(r"never repeat its value", lowered)


def test_credential_check_says_the_validator_enforces_the_same_rule_and_keeps_its_own():
    step_one = _step_one()
    lowered = step_one.lower()
    sentence = re.search(r"the validator enforces the same rule[^.]*\.[^.]*\.", lowered)
    assert sentence, "the credential check does not say the validator enforces the same rule"
    for phrase in ("flagged or not", "--offline", "d-13", "p-4", "comes before anything is drafted"):
        assert phrase in sentence.group(0), f"the validator sentence lacks {phrase!r}"
    # The pre-draft check is kept, and the sentence sits after it, not instead of it.
    assert lowered.index("for credentials") < sentence.start()
    assert "nothing written" in lowered


def test_source_check_never_widens_sharing_and_a_sign_in_source_is_admitted_under_d13():
    text = _text()
    lowered = text.lower()
    # The never-widen rule is stated in the source step and again where the validator's source failure is handled.
    widen = r"never suggest making (?:an|the) asset public"
    assert re.search(widen, _step_one(), re.IGNORECASE), "source step lacks the never-widen-sharing sentence"
    write = _section(text, r"write")
    assert re.search(widen, write, re.IGNORECASE), "write path lacks the never-widen-sharing sentence"
    assert "widening" in write.lower()
    # The old interim refusal is gone, in the admission note, the source-failure handling, and its quoted message.
    for phrase in ("cannot record yet", "cannot record an asset it cannot check", "register it again", "cannot be recorded yet"):
        assert phrase not in lowered, f"the interim sign-in refusal wording {phrase!r} is still present"
    assert not re.search(r"cannot (?:be )?record(?:ed)?\b[^.]*\byet\b", lowered)
    # The admission section names D-13 and admits the asset instead.
    admit = _section(text, r"admit")
    assert "D-13" in admit and "auth_required: true" in admit
    assert re.search(r"admitted like any other", admit)
    # The old path that left the submitter to say which, and steered them to host it more openly, is gone.
    assert "the submitter must say which" not in lowered
    assert "somewhere it can be reached" not in lowered
    # The refusal for a thing with no address keeps its meaning.
    assert "no address" in admit.lower()
    assert "does not exist" not in lowered


def test_github_source_reads_private_and_sets_the_flag_without_asking():
    step_one = _step_one()
    lowered = step_one.lower()
    assert "gh api repos/{o}/{r} --jq .private" in step_one
    sentence = next(s for s in re.split(r"(?<=[.;])\s+", step_one) if ".private" in s)
    assert "`auth_required: true`" in sentence and "without asking" in sentence
    assert re.search(r"prints `false`, or the call fails, leave the key out", step_one)
    # The read comes after normalizing the address and before the README fetch and draft.
    assert lowered.index("normalize the address") < lowered.index(".private") < lowered.index("gh api repos/{o}/{r}/readme")
    # Any other host is asked nothing up front.
    assert re.search(r"any other host, ask nothing up front", lowered)


def test_sign_in_question_is_asked_only_after_an_access_refusal_and_never_up_front():
    write = _section(_text(), r"write")
    match = re.search(r"A `source` failure has two causes\..*?(?=^   Never suggest making the asset public)", write, flags=re.DOTALL | re.MULTILINE)
    assert match, "write path lacks the source-failure paragraph"
    para = match.group(0)
    assert re.search(r"access refusal", para)
    assert jc.ACCESS_REFUSAL_HINT in para
    assert re.search(r"one plain question", para)
    assert "need a sign-in?" in para
    assert re.search(r"On yes, add `auth_required: true`.*re-run the validator", para)
    assert re.search(r"On no, treat the failure as a mistyped address", para)
    assert re.search(r"never put up front", para)
    # The question counts toward the three-question cap only when it is actually asked.
    assert re.search(r"only when it is actually asked", para)
    assert re.search(r"at most three short questions", _text())
    # It never becomes a step of the interview table.
    interview = _section(_text(), r"interview")
    table = [line for line in interview.splitlines() if line.startswith("| ")]
    assert not any("sign-in" in line.lower() for line in table)


def test_entry_template_shows_auth_required_only_when_the_flag_is_set():
    write = _section(_text(), r"write")
    lines = [line.strip() for line in write.splitlines()]
    assert "auth_required: true" in lines, "the entry template does not show the auth_required line"
    # Schema order: after source, before kind.
    assert lines.index("source: <normalized URL>") + 1 == lines.index("auth_required: true")
    assert lines[lines.index("auth_required: true") + 1].startswith("kind:")
    assert re.search(r"writing `auth_required` only when the flag is set", write)
    assert re.search(r"`auth_required: false` is never written", write)


def test_unfetchable_sign_in_page_uses_the_submitters_own_sentence():
    step_one = _step_one()
    assert re.search(
        r"for a page you cannot fetch because it is behind a sign-in, the submitter's own sentence",
        step_one,
    )


def test_credential_names_are_marked_as_examples_and_point_at_the_schema_rule():
    step_one = _step_one()
    check = re.search(r"Before anything is fetched.*?(?=The validator enforces the same rule)", step_one, flags=re.DOTALL)
    assert check, "the pre-draft credential check is missing"
    para = check.group(0)
    assert re.search(r"covers, for example,", para)
    for name in ("X-Amz-Signature", "X-Goog-Signature", "sig", "sv", "se", "token", "access_token", "key"):
        assert f"`{name}`" in para, f"credential example {name!r} is no longer named"
    assert "Anyone-with-the-link" in para
    assert "`#` fragment" in para and "#/path?token=" in para, "the fragment is not named as a place a credential parameter can sit"
    assert "scheme-relative" in para and "//user:secret@host" in para
    assert re.search(r"examples, not the whole list", para)
    assert re.search(r"`references/schema\.md`'s `source` rule lists every name the validator refuses", para)
    # The pointer is real: schema.md's source rule carries the list the validator enforces.
    schema = (REPO_ROOT / "skills" / "jocasta" / "references" / "schema.md").read_text(encoding="utf-8")
    assert "CREDENTIAL_PARAMS" in schema


def test_private_source_into_a_public_registry_gets_one_warning_sentence_and_no_question():
    step_one = _step_one()
    para = next(p for p in step_one.split("\n\n") if "`gh api repos/{registry} --jq .private`" in p)
    # The condition: a private github.com source and a public registry from config discovery.
    assert re.search(r"github\.com repository whose `\.private` printed `true`", para)
    assert re.search(r"registry \(resolved by config discovery in `SKILL\.md`\) is public", para)
    assert re.search(r"when it prints `false`", para)
    # The sentence: private origin, who will see what once committed, and what the submitter should do.
    assert re.search(r"one plain sentence saying it was taken from a private repository", para)
    assert re.search(r"anyone who can read the registry will see the entry, its address, and this description", para)
    assert re.search(r"take out anything that should not be public", para)
    # It rides the existing draft confirmation, adds no question, and writes nothing early.
    assert "Here is how I'd describe it" in para
    assert re.search(r"adds no question \(charter P-2\)", para)
    assert re.search(r"nothing is written until the submitter confirms", para)
    # Otherwise the step reads as before.
    assert re.search(r"When the registry is private, or the source is public, this step reads as before", para)
    # The warning follows the draft instruction in the same step.
    assert step_one.index("From the README, draft the body") < step_one.index("`gh api repos/{registry} --jq .private`")
