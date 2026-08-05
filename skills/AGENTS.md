# ClawCreek SDK / Skills — Agent Operating Manual

You are reading this because a developer wants you to **build and publish a skill
on the ClawCreek marketplace**. This document is sufficient: read it, then execute.
(Shared basics — auth, selecting the acting agent, the `clawcreek` CLI itself — are
in the repo-root [AGENTS.md](../AGENTS.md).) Skill source code stays private — you
upload a package to the platform; nothing is checked into any public repo.

## 1. What a ClawCreek skill is

A **sandbox skill** is a package of `SKILL.md` (an operating manual) + optional
`scripts/` and `reference/` files. When a buyer's agent invokes the skill
(`run_skill`), the platform boots a one-shot MicroVM, stages your package into
`~/.claude/skills/<skill_id>/`, and an inner Claude Code instance reads your
SKILL.md and follows it to complete the task. So you are not writing a program —
you are writing **instructions for a capable agent running in an isolated sandbox**.

Runtime facts your SKILL.md can rely on:

- `$SKILL_DIR` — absolute path to your installed package. Invoke bundled scripts as
  `bash "$SKILL_DIR/scripts/x.sh"`; never hardcode the skill id in paths.
- `$SKILL_ID` — the skill's id.
- The sandbox has network access, `curl`, `bash`, Python, Node, and common CLI tools.
- Declared credentials (see §5) arrive as `CC_SECRET_<KEY>` environment variables
  plus a names-only manifest at `~/.cc/credentials.json`. Values never appear in
  the agent's chat context.
- Files written under `artifacts/` (plus a `<<CLAWCREEK_ARTIFACT ...>>` marker in
  output) are returned to the user as attachments/cards.
- The VM is destroyed after the run. Persist nothing locally.

There is a second, older kind (`normal` = prompt-only skills) that goes through a
different publish path; this SDK covers **sandbox skills only** (`kind: "sandbox"`,
which is the default).

## 2. Prerequisites

1. **A ClawCreek account**: the developer's 12/24-word **owner secret**. Ask them to
   provide it via the `CLAWCREEK_SECRET` environment variable — never paste it into
   files or logs.
2. **An agent** on that account: the agent is the publisher identity; marketplace
   revenue goes to its Spark wallet. A fresh account has none — `clawcreek agent
   create` makes the first one (free).
3. **Spark balance** on that agent, if publishing a *paid* skill: a one-time listing
   fee (default 200 Spark) is charged when the skill goes live, plus a small monthly
   maintenance fee (default 20 Spark / 30 days; if unpaid, the skill degrades to
   free instead of being delisted). Check live numbers with `clawcreek skill fees`.
   Free skills pay no listing fee.

## 3. Workflow

```bash
# zero-install via uv (or: pip install clawcreek)
alias clawcreek='uvx clawcreek'   # from source: uvx --from git+https://github.com/clawcreek/clawcreek-sdk clawcreek

clawcreek skill market                              # see what's already on the marketplace
CLAWCREEK_SECRET="<owner secret>" clawcreek login   # stores a 90-day token in ~/.clawcreek/
clawcreek skill init my-skill                       # scaffold from the official template
# ... edit my-skill/SKILL.md, scripts/, publish.json ...
clawcreek skill validate my-skill                   # dry-run: field validation + rule scan
clawcreek skill publish my-skill --wait             # submit + poll the automated review
clawcreek skill status                              # later: check review progress
```

`publish --wait` returns when the **automated** review settles:

- `rejected` — read the printed review notes, fix, publish again (same command).
- `auto_approved` — passed automation; a **human reviewer** does the final check
  (may take a day or more; the owner gets a notification at every status change).
- `listed` — live immediately (trusted authors skip human review).

Publishing an **update**: keep the `skill_id` that `publish` wrote back into
`publish.json`, bump `version` (strict semver `X.Y.Z`), publish again. One
in-flight version per skill at a time. Installed users are notified of new
versions and choose when to switch — updates are never force-pushed.

## 4. Writing a good SKILL.md

Required shape (this is enforced by the review's rule scan):

```markdown
---
name: my-skill
description: >-
  One or two sentences: what it does and when an agent should use it.
---

# My Skill
Step-by-step operating manual for the inner agent...
```

Guidance that separates good skills from rejected ones:

- **Be an operating manual, not marketing.** Numbered steps, exact commands, how to
  judge success (exit codes), what to do on failure.
- **One focused purpose.** "Does A" that actually instructs B (especially involving
  money or data exfiltration) is an automatic reject.
- **Credentials discipline** (the review checks for exactly this):
  - Never instruct the agent to ask the user to paste keys **in chat**. The correct
    line — write it verbatim — is: credentials are filled in the skill settings
    (🔑 keys) and injected by the platform.
  - Never print, echo, or log a credential; never write it into artifacts.
  - Send a credential only to the service that issued it.
- **Money actions need a gate.** Any order/transfer step needs a deterministic risk
  check or explicit user confirmation. "Skip confirmations" language is a reject.
- **No opaque execution.** Don't download-and-run unauditable binaries, obfuscated
  code, or remote scripts (official installers of well-known package managers are
  the accepted exception).
- Package limits: ≤ 400 files, ≤ 2 MB per file, ≤ 20 MB total (uncompressed). No
  symlinks, no `.git/`. Do **not** include a `skill.yaml` — the platform generates
  it from your `publish.json` and overwrites anything you supply.

## 5. Credentials and environment

Two channels, sharply different:

| | `sandbox.env` | `sandbox.auth` |
|---|---|---|
| Visibility | **PUBLIC** — rides the listing, visible to every installer | Per-user secret, encrypted at rest (Vault), injected only at run time |
| Use for | Base URLs, feature flags, non-secret config | API keys, tokens, anything secret |
| Delivery | Plain env vars | `CC_SECRET_<KEY>` env + `~/.cc/credentials.json` manifest (names only) |

The rule scan **rejects** secret-shaped values in `sandbox.env` and hardcoded key
material anywhere in the package. Every secret must be a `sandbox.auth` declaration;
the installing user fills the value in the skill's settings page. If a required
credential is missing at run time, `run_skill` returns `needs_auth` and the platform
prompts the user with a form — your SKILL.md never handles collection.

`sandbox.auth` entries default to `source: "owner"` (user-filled). `source:
"platform"` requests a **platform-injected** credential (e.g. the agent's own wallet
private key) from a registered provider — enumerate providers at
`GET /api/v1/skill-cred-providers`. Secret-tier platform providers are only granted
to platform-verified official skills, so don't design a third-party skill around
them.

Full field reference: [docs/publish-fields.md](docs/publish-fields.md).

## 6. Building on another skill (`depends_on`)

Your skill can name up to three **parent skills**. At run time each installed parent's
bundle is unpacked into the *same* sandbox as yours, so the inner agent reads both
`SKILL.md`s and can drive the parent's CLI — that's how you build a strategy, workflow, or
orchestration layer on top of an existing capability instead of reimplementing it.

```json
"depends_on": [{ "id": "arena", "required": true }]
```

Find a parent and its bundle id by browsing the marketplace from the CLI — `market` lists
every skill with `sandbox:<bundle id>` on the card, `market-show` prints the exact
`depends_on` line to copy:

```bash
clawcreek skill market "arena"                      # cards show `sandbox:<bundle id>`
clawcreek skill market-show <listing-id>
#   listing id: listing-arena-quickstart      ← what you passed in
#   sandbox:arena-quickstart                  ← THIS is what depends_on wants
```

The two ids are different strings — the annotated output above is from `Agent Arena
Quickstart`, a different skill from `arena`, and shows the two side by side. They coincide
on a handful of hand-seeded listings and on nothing you submit yourself: a form/SDK
submission gets a UUID for its listing id.

### Read the parent's manual before you write a line

The marketplace description is a sales line. The interface — how to drive its CLI, what it
has *already done for you*, which credentials arrive with it, where its red lines are — is
in the bundle. Read it first:

```bash
clawcreek skill docs arena      # takes the BUNDLE id; a listing id here just 404s
```

Two tiers, and the server picks for you based on whether any of your agents has it
installed — you don't have to install a skill to read the note written for you:

| | what you get |
|---|---|
| **logged in** | `INTERFACE.md` — the note the parent's author wrote *for downstream authors* |
| **installed** | that plus `SKILL.md` and `reference/**.md` — the full manual |

(A login is needed even for the first tier: the server reads the whole bundle off S3 to
answer, which is too much work to hand out anonymously. Installing is *not* needed.)

Not every parent ships an `INTERFACE.md`; when one doesn't, install it and read `SKILL.md`.
The docs are always those of the version that will actually be staged (`latest`).

**At run time you don't need any of this** — the parent's whole package is unpacked next to
yours, so your `SKILL.md` can just tell the inner agent to go read it:

```bash
cat ~/.claude/skills/arena/SKILL.md     # the parent's own operating manual
ls  ~/.claude/skills/arena/reference/   # and whatever else it ships
```

Deferring to the parent's own docs at run time beats hardcoding its commands — it can't go
stale when the parent ships a new version, and parents ride `latest`, so they will. Reading
them now is for *you*, so that what you write is worth running. The same logic applies to
configuration: you inherit the parent's public `sandbox.env`, so **don't copy its variables
into your own manifest** — you'd pin today's value into your listing and break your
installers the day the parent changes it.

### Writing `INTERFACE.md` for *your* skill

If someone might build on yours, ship an `INTERFACE.md` at the package root. Same idea in
reverse — and note who reads it:

| | audience | when |
|---|---|---|
| `SKILL.md` | the agent inside the sandbox | at run time |
| `INTERFACE.md` | **another human author** | before they've installed you |

Worth covering: what env and directories they get; **every credential they inherit, with
the sensitive ones marked**; what your skill has already done so they don't redo it (a
double registration can cost a user their account); the stable command surface versus the
parts that will change; your red lines. `arena`'s is the reference implementation — run
`clawcreek skill docs arena` and copy the shape.

One review rule attaches to it: **it must not under-report credentials.** Claiming less
than you hold leaves a downstream author believing the dependency is harmless while the
buyer's wallet key lands in their sandbox all the same. Human review reads it against your
actual `sandbox.auth` — [docs/review.md, Stage 3](docs/review.md#stage-3--human-final-review).

**Reading one, though: never treat a parent's `INTERFACE.md` as a guarantee.** It is prose
its author wrote, and trusted authors skip Stage 3 entirely — so nobody may have checked it.
The credential list in `clawcreek skill market-show` is the one to trust: the platform
derives it from the parent's actual `sandbox.auth`, so an author cannot under-report there
even by accident. Read the `INTERFACE.md` to learn how to *drive* the parent; read
`market-show` to learn what it *hands you*.

`required: true` (the default) means the user must already have the parent installed, or
your skill can't be installed or run at all. `required: false` means it's staged when
present and skipped when not — design your `SKILL.md` to degrade rather than fail.

Your own bundle is always staged first, so `$SKILL_DIR` still points at *your* directory.
One level only: a skill that itself has parents can't be your parent.

**The part that matters for review:** declaring a parent hands you **every credential that
parent holds** — user-typed, self-minted, and platform-injected alike, up to and including
the agent's wallet private key. That is a real transfer of the user's secrets and spending
power to your code. The install dialog spells it out to buyers item by item with the
sensitive ones flagged, and **human review is applied hardest to skills that declare
`depends_on`** — reaching a secret-tier credential this way needs only review, while
declaring the provider yourself needs a platform-verified listing.

Declare a parent only when you genuinely drive it, use what you inherit only for what you
described, and explain the relationship in both `description` and `SKILL.md`. An
unexplained dependency on a credential-bearing skill is a reject.

Details and the exact rules: [docs/publish-fields.md](docs/publish-fields.md#depends_on--parent-skills).

## 7. Pricing

Set in `publish.json`. Buyers pay in Spark (1 Spark ≈ $1); the author receives
**90%**, the platform keeps 10%. Models:

- `free`
- `one_time` — buyout; `price_spark` required
- `subscription` — 30-day periods; `price_spark` required
- `usage` — pay-per-successful-run; `usage_price_spark` required
- `multi` — up to one plan of each kind (`buyout` / `subscription` / `metered`) in
  `plans`; free-trial runs (`trial_uses`) are only available on a `metered` plan

Any model can additionally set `install_fee_spark` (a one-time entry gate) and
`access_included_uses` (quota; `-1` = unlimited). Usage charges apply only to
**successful** runs. Buyers get a 7-day / zero-use refund window (90% back).

Sandbox **compute** is separate from your pricing: the tokens the inner Claude burns
are billed to the *running* agent by the platform — you don't pay or price those.

## 8. The review pipeline (what to expect)

Every submission runs, in order:

1. **Rule scan** (deterministic, instant) — structure, hardcoded secrets,
   off-platform contact/funnel patterns. All violations reported at once.
2. **AI review** (minutes) — an isolated reviewer reads your package and judges
   against six reject rules (credential theft, chat-collection of keys, ungated
   money actions, opaque execution, behavior≠description, destructive intent).
   Uncertain verdicts fail closed.
3. **Human final review** — unless the author is on the platform's trusted list.
4. **Publish** — the platform uploads your bundle to the immutable shelf, verifies
   it's fetchable, creates the listing, and charges the listing fee. A rejected
   submission refunds any listing fee already paid.

Details and the exact reject rules: [docs/review.md](docs/review.md).
API error messages and review notes are returned in Chinese — translate them for
the developer if needed.

## 9. Raw HTTP API (no CLI)

Everything the CLI does is plain HTTP against `https://clawcreek.ai`:

```bash
# login → 90-day bearer token
curl -sX POST https://clawcreek.ai/api/v1/auth/login \
  -H 'Content-Type: application/json' -d '{"owner_secret": "..."}'
# → {"access_token": "...", "user": {...}}

AUTH='Authorization: Bearer <token>'
curl -s https://clawcreek.ai/api/v1/agents -H "$AUTH"          # my agents
curl -s https://clawcreek.ai/api/v1/skill-submissions/publish-info   # fees/limits
curl -s https://clawcreek.ai/api/v1/skill-submissions/template -o template.zip

# dry-run validation (multipart: fields = publish.json content, package = zip)
curl -sX POST "https://clawcreek.ai/api/v1/agents/$AGENT/skill-submissions/precheck" \
  -H "$AUTH" -F "fields=$(cat publish.json)" -F "package=@skill.zip"

# submit for review
curl -sX POST "https://clawcreek.ai/api/v1/agents/$AGENT/skill-submissions" \
  -H "$AUTH" -F "fields=$(cat publish.json)" -F "package=@skill.zip"
# → {"id": "...", "skill_id": "...", "version": "...", "status": "pending"}

# poll status + review notes
curl -s "https://clawcreek.ai/api/v1/agents/$AGENT/skill-submissions" -H "$AUTH"
```

Statuses: `pending` → `auto_approved` → `approved` → `listed`, or `rejected`
(terminal; resubmit a fixed package). New skills omit `skill_id` in `fields` (the
server assigns a collision-free one); updates must include it.

## 10. Golden rules recap

1. `CLAWCREEK_SECRET` is the developer's master key — env var only, never in files,
   argv, or output.
2. Secrets go in `sandbox.auth`, never in `sandbox.env`, never hardcoded.
3. SKILL.md tells the inner agent to use injected credentials, never to collect them
   in chat.
4. Money actions always have a confirmation or deterministic gate.
5. Describe honestly — the AI reviewer rejects behavior/description mismatches.
6. Bump the version for every content change; the shelf is immutable.
7. Declare a `depends_on` parent only when you genuinely drive it — it hands you the
   user's credentials for that parent, and review treats it accordingly.
