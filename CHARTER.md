---
charter_version: "2.2"
project: jocasta
created: 2026-09-04
last_amended: 2026-12-08
---

# jocasta — Project Charter

## North Star

Jocasta is the archive of a team's assets: describe what you need in your own words and she tells you what already answers to it — a tool, a demo, a deck, a doc — who owns it, and whether it is still alive. She is a registry, never a store: every entry points to something that lives elsewhere at a URL or URI, and the archive keeps only what it takes to find that thing and keep the record honest. She is a GitHub repo and an agent skill, nothing more — the repo is the whole archive, and the skill is how people submit, search, and retire entries without ever learning its schema. Registering something must stay cheaper than mentioning it in Slack, because an archive people skip becomes an archive that lies. And the archive is never confused with the world: if a thing is not in the records, that is a fact about the records.

## Motivation

I have built this once before and it did not stick, but the problem did not go away: people on the team build good tools, and nobody finds them at the moment they would help. The sharing happens in channel scrollback that is gone in a week, so a tool is discoverable only by whoever was reading that day. Duplicated effort is the visible cost — two people building the same thing months apart, each certain nothing existed — but the real problem is that "is there already something for this?" has no answerable form.

## Users & Use Cases

Primary user: an engineer on a team that builds its own tools, at the moment they have a need — not the person maintaining the registry. Any team can run an instance; the first one will be my SA team at ClickHouse.

- **U-1** (active): Describe a need in prose and learn whether a tool already exists, before writing any code.
- **U-2** (active): Register a tool in one guided pass, without reading a schema, and hear up front if it overlaps something already registered.
- **U-3** (active): Retire a tool honestly — because its owner walked away, or because two people who do not own it say it is dead.
- **U-4** (active): Stand up a registry for a team that has none, in one command, with nothing to deploy.

## Requirements

- **R-1** (active): Search takes a prose description of a need and returns ranked candidate tools — not a keyword match over names. [serves U-1]
- **R-2** (active): Registration is a single guided pass; the submitter never sees the schema and the skill writes valid metadata. [serves U-2]
- **R-3** (active): Every submission is evaluated for overlap against existing entries, and the overlap is reported to the submitter before anything is written. [serves U-1, U-2]
- **R-4** (active): An entry has exactly one owner, who can hand ownership to someone else or release it. [serves U-3]
- **R-5** (active): Deprecation has three routes — the owner's call, two non-owners' consensus, or a stale-source flag — and deprecated entries stay searchable and clearly marked. [serves U-3]
- **R-6** (active): Submissions are mechanically validated before they land: schema, reachable source, owner present, name unused. [serves U-2]
- **R-7** (active): The registry records adoption signal, and search may rank on it rather than on description match alone. [serves U-1]
- **R-8** (active): The skill speaks as Jocasta Nu, archivist of the collection — precise, proprietary, unimpressed by disorder — and never says a tool does not exist, only that it does not appear in the archive. Clarity outranks voice. [serves U-1, U-2]
- **R-9** (active): A team creates its own registry from the public template in one command, public or private. [serves U-4]

## Non-Goals

- **N-1** (active): No server, database, or hosted service — the GitHub repo is the entire backend. If it cannot be done with git and the GitHub API, it does not happen.
- **N-2** (active): No web UI, dashboard, or generated catalog site. The interfaces are the skill and the repo itself.
- **N-3** (active): No hosting, storing, mirroring, vendoring, building, or running of registered assets. An entry is metadata and a pointer, never the thing itself.
- **N-4** (retired → D-11): ~~No entries for things that are not locally runnable — no hosted services, SaaS products, or documentation links (boundary defined by D-4).~~
- **N-5** (active): No identity or permission system of its own. GitHub accounts are the identity; GitHub permissions are the authorization.
- **N-6** (active): No single org's assumptions in the public machinery — the reusable half never learns anything about ClickHouse.
- **N-7** (active): No consumer's schema in the archive. Entries describe the tool; anything a consumer needs that the tool itself does not have is that consumer's problem (boundary defined by D-6).

## Invariants

- **P-1** (active): A wrong registry is worse than no registry. Anything that makes entries cheaper to add than to keep honest is a mistake.
- **P-2** (active): Registering stays cheaper than mentioning the tool in Slack. A required field that is not load-bearing is a bug.
- **P-3** (active): The repo is the API — human-readable files a person can grep, hand-edit, and review as a diff. Every behavior must survive that.
- **P-4** (active): Model judgment advises; mechanism gates. Search and overlap evaluation are the model's job; validation, permissions, and merges are deterministic.
- **P-5** (active): Contested changes leave a reviewable artifact. Touching an entry you do not own is never silent.
- **P-6** (active): The registry describes assets; it never owns or stores them. Authority over an asset stays wherever the asset lives.

## Decision Log

### D-1 — Machinery public, registry instances per-org (2026-09-04, active)
- **Decision:** The public repo ships the skill, the schema, the validators, and a repo template; each team runs an init command to create its own registry repo.
- **Rejected:** One repo holding both skill and live data (a public artifact cannot carry a private org's tool inventory, and "anyone can run one" would degrade to forking); publishing only a documented schema (all the setup friction, nothing enforcing the shape).
- **Tradeoff accepted:** Two repos to keep in step, and a schema-version skew problem the first time an instance lags the machinery.
- **Affects:** R-9, N-6, U-4.

### D-2 — The GitHub repo is the entire backend (2026-09-04, active)
- **Decision:** All state — entries, owners, deprecation votes, adoption signal — lives in human-readable files in a git repo, read and written through git and the GitHub API.
- **Rejected:** A hosted service with a database (a service nobody runs is a registry nobody trusts; the ops cost dwarfs the problem); a local filesystem registry (defeats sharing, which is the entire point).
- **Tradeoff accepted:** Search runs over a fetched snapshot instead of an index, so it costs a fetch and will not scale to thousands of entries; concurrent writes are git's problem, which means occasional conflicts.
- **Affects:** R-1, P-3, N-1.

### D-3 — Direct commit for your own entries, PR for contested ones (2026-09-04, active)
- **Decision:** Registering a tool or editing one you own commits to the default branch. Anything touching an entry you do not own — a deprecation vote, an ownership claim — opens a PR, and GitHub approvals carry the two-non-owner consensus.
- **Rejected:** A PR for everything (review friction on your own metadata breaks P-2's cost ceiling); a direct commit for everything (nothing contested is reviewable, and consensus deprecation has nowhere to live).
- **Tradeoff accepted:** Two write paths to build and explain, and a poor-but-uncontested entry can land unreviewed.
- **Affects:** R-2, R-5, R-6, P-5.

### D-4 — Locally runnable tools only (2026-09-04, superseded → D-11)
- **Decision:** An entry must be something a person can run on their own machine — an executable, a script, or an agent skill.
- **Rejected:** Cataloging anything useful (the registry becomes a bookmark list and "can I run this?" stops being answerable); executables only (excludes agent skills, which is where much of the team's new work is).
- **Tradeoff accepted:** Genuinely useful internal tools that happen to be web apps have no home here.
- **Affects:** N-4.

### D-5 — Exactly one owner per entry, handed off rather than shared (2026-09-04, active)
- **Decision:** One name owns an entry. On a multi-person project someone raises their hand; when they are done or they leave, they hand it to a named successor or release it.
- **Rejected:** An owner list (quorum questions everywhere — whose call deprecates a tool, how many owners must approve a transfer — for a problem "raise your hand" already solves); no ownership at all (deprecation and staleness stop being answerable, which is half the point of the archive).
- **Tradeoff accepted:** A genuinely shared tool has one accountable name that may be the wrong one, and an owner who leaves without handing off makes a live tool look abandoned.
- **Affects:** R-4, R-5.

### D-6 — Consumers adapt to the archive, not the reverse (2026-09-04, active)
- **Decision:** The entry schema is designed for the discovery question and nothing else. forge — the first consumer — adapts to what the archive records; the archive never adds a field because forge wants it.
- **Rejected:** Adopting forge's registry entry shape (the archive would then serve one consumer, and every other consumer would inherit forge's vocabulary); emitting a forge-specific view alongside the canonical entries (two schemas to keep honest, and the second one wins the moment they disagree).
- **Tradeoff accepted:** forge integration is more work on forge's side, and it is not in v1; until then a found tool must be installed by hand.
- **Affects:** N-7, R-1.

### D-7 — The Jocasta Nu voice is load-bearing, not decoration (2026-09-04, active)
- **Decision:** The skill's prompt gives it the register of the Jedi Archives librarian, including her one hard rule inverted: never "it does not exist," only "it does not appear in the archive."
- **Rejected:** A neutral tool voice (nothing to make people want to consult it, and the archive/world distinction has no natural home); the character without the correction (her canonical line is exactly the failure this project must not earn).
- **Tradeoff accepted:** A voice with attitude can add friction to the one interaction that must stay frictionless (P-2). Clarity wins every conflict — the voice is never allowed to obscure what she did to the repo.
- **Affects:** R-8, P-2.

### D-8 — Adoption is a per-login list in one shared file, written by direct commit (2026-09-06, active)
- **Decision:** `adoption.yaml` maps a tool name to the GitHub logins that use it. Anyone adds or removes only their own login, by direct commit; `validate.py` enforces the own-login rule at push time. Search shows the adopter count.
- **Rejected:** Adoption as a field on the entry (every adopt would be a PR against someone else's entry, breaking P-2's cost ceiling); aggregate counters (not reviewable as a diff and not verifiable).
- **Tradeoff accepted:** Adopters are named in a file everyone can read. A shared file that non-owners edit directly is a deliberate exception to D-3, safe because you only ever touch your own line.
- **Affects:** R-7, D-3, P-5. Resolves T-2.

### D-9 — Consensus merges carry only deprecations and claims, voiced by repository insiders (2026-09-06, active)
- **Decision:** The consensus action merges a PR only when its diff is exactly a deprecation (status active to deprecated, with a route) or an ownership claim. Authorship and approvals count only from accounts whose association is owner, member, or collaborator; the owner's veto is matched case-insensitively. Push-time authorization also runs on merge commits, skipping only GitHub's synthetic `pull_request` merges and the Actions bot.
- **Rejected:** A shape-only gate that checks which file changed but not what changed (two votes could rewrite an `install` line: a supply-chain edit dressed as a deprecation); counting any approving account (a public instance would accept outside votes).
- **Tradeoff accepted:** Any other change to an entry you do not own has no automated path; an owner who is not a repository collaborator cannot veto.
- **Affects:** D-3, R-5, P-4, P-5, N-5.

### D-10 — Elevated workflow credentials are short-lived: the workflow token by default, an OctoSTS-minted App token when more is needed (2026-09-07, active; private-source clause superseded → D-12)
- **Decision:** `init` turns on "Allow GitHub Actions to create and approve pull requests" right after creating the repo, so the stale sweep opens PRs with the per-job `GITHUB_TOKEN`; no secret is stored. When an instance needs more — sweep PRs that trigger `pull_request` workflows, or sources in private repositories — the template's workflows exchange their OIDC identity for a minutes-lived GitHub App token through OctoSTS (Chainguard), governed by a trust policy committed in the instance repo. A long-lived personal access token is discouraged, not documented as a route.
- **Rejected:** A PAT or App private key stored as a repo secret (a standing credential with write access to the registry, rotated by nobody); dropping the stale-source PR route (R-5's third route).
- **Tradeoff accepted:** `init` touches one repository setting beyond the workflow files; OctoSTS is a third-party App a team installs once; with only the workflow token, PRs the sweep opens do not trigger `pull_request` workflows until a human pushes to them.
- **Affects:** R-5, R-9, N-5, P-4.

### D-11 — Re-founding: a registry of anything with an address, not only tools you run (2026-12-07, active)
- **Decision:** An entry may be any asset with a URL or URI — a tool, a hosted demo, a web app, a doc, a deck, a video — and Jocasta never stores the asset itself. Old star: "the archive of a team's tools", bounded by D-4 to what a person runs locally; new star: the archive of a team's assets, a registry of pointers. The line is storage, not runnability. "Tool" in U-1, U-2, U-3, R-1, R-8, and P-2 now reads as any registered asset, and `kind` stops being the admission gate and becomes a label for what the reader will get.
- **Rejected:** Keeping D-4 (hosted demos and internal web apps stay homeless, the cost D-4 itself accepted); admitting hosted tools but not documents (a judgment call at the door, where an address is a mechanical line); storing assets in the registry repo (breaks N-3 and P-6 and turns the archive into a file store).
- **Tradeoff accepted:** The archive can slide toward the bookmark list D-4 feared, so ownership, liveness, and deprecation now carry the whole difference. Many addresses cannot be checked for reachability (T-4). T-1's ~200-entry limit is in reach from the start for an instance that imports an existing catalog.
- **Affects:** North Star, N-3, N-4 (retired), P-6, R-5, R-6, D-4 (superseded), T-1, T-4.

### D-12 — The instance's trust policy reaches only the instance repo (2026-12-07, active)
- **Decision:** The OctoSTS trust policy the template commits grants the instance's own `main`-branch workflows `contents` and `pull_requests` write on the instance repo and nothing else. Reaching sources in a team's other private repositories takes an organization-level trust policy, which the template does not carry. This corrects D-10's claim that the policy committed in the instance repo governs access to private sources; the rest of D-10 stands.
- **Rejected:** No alternative was weighed: task 13 of `feat-jocasta-v1` scoped the policy to the instance repo and documented the organization-level gap, and the charter was never reconciled against it.
- **Tradeoff accepted:** Until a team sets up an organization-level policy by hand, its workflows cannot confirm that sources in its other private repositories are still there, so R-6's reachable-source gate and R-5's stale-source route do not cover those entries.
- **Affects:** D-10, R-5, R-6, T-4.

### D-13 — A source behind a sign-in is admitted, flagged `auth_required`, and checked only for a host that answers (2026-12-08, active)
- **Decision:** An entry whose source needs a sign-in, such as a private GitHub repo or a doc or deck shared inside the team, carries `auth_required: true`, an optional boolean that means false when absent. For a flagged source, R-6's reachable-source gate passes on any HTTP answer, 401, 403 and 404 included, and fails only when nothing answers; R-5's stale-source route proposes deprecation only when the host stops answering. `register` sets the flag without asking for a private github.com repo, and elsewhere asks only after an access refusal; `search` and `show` mark the entry "needs sign-in". Every source, flagged or not, is refused when it carries a credential (userinfo, or a signature or token query parameter). The field ships under schema version 1.
- **Rejected:** Skipping the check for flagged sources (a dead domain rots as unseen as a deleted repo); checking with whatever access the run has (it differs only under an organization-level trust policy, and adds an outcome to explain); asking every submitter whether a sign-in is needed (one more question in every interview, against P-2); leaving private-repo entries as they are today (the workflow token cannot see them, so every `validate` run fails and the weekly sweep proposes deprecating them); schema version 2 for one optional field.
- **Tradeoff accepted:** For a flagged source the check proves only that the host is there. A deleted private repo or a moved doc behind a login looks the same as "no access" from a workflow, so it rots unseen until its owner or a reader notices (against P-1). Non-HTTP URIs stay unresolved (T-5).
- **Affects:** R-5, R-6, P-1, P-2, P-4, D-11, D-12, T-4 (resolved), T-5 (opened).

## Open Tensions

- **T-1** (open): R-1's search quality against D-2's no-index constraint. Prose search over a fetched snapshot is fine at team scale and breaks at org scale. Revisit past roughly 200 entries, or when a search stops feeling instant.
- ~~**T-2**~~ (resolved by D-8): R-7's adoption signal is telemetry, recorded in a repo everyone can read, about an archive whose selling point is honesty. What gets recorded, by whom, and whether it is per-person or aggregate is unresolved.
- **T-3** (open): N-6 versus reality — every real requirement will arrive from the ClickHouse instance, and the pull to encode its habits in the public machinery is constant.
- ~~**T-4**~~ (resolved by D-13; non-HTTP URIs carried to T-5): D-11's any-address scope against R-6's reachable-source gate and R-5's stale-source route. Auth-gated documents and non-HTTP URIs cannot be checked from a workflow, so either they skip the check and can rot unseen (against P-1), or they fail it and cannot be registered.
- **T-5** (open): D-11's any-address scope against R-6's reachable-source gate, for non-HTTP URIs (carried from T-4 when D-13 settled sources behind a sign-in). They cannot be checked from a workflow, so either they skip the check and can rot unseen (against P-1), or they fail it and cannot be registered.

## Revision History

| Version | Date | Change |
|---|---|---|
| 1.0 | 2026-09-04 | Founded (greenfield init). |
| 1.1 | 2026-09-07 | Added D-8, D-9, D-10; resolved T-2 (reconcile feat-jocasta-v1; D-10 revised with the user toward short-lived credentials). |
| 2.0 | 2026-12-07 | Re-founding (D-11): any asset with a URL or URI may be registered; D-4 superseded, N-4 retired, N-3 and P-6 sharpened, T-4 opened. |
| 2.1 | 2026-12-07 | D-12 recorded, narrowing D-10's private-source clause (drift review dr4). |
| 2.2 | 2026-12-08 | D-13 recorded: sources behind a sign-in are admitted with `auth_required`; T-4 resolved, its non-HTTP half carried to T-5. |
