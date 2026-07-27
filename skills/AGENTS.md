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

## 6. Pricing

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

## 7. The review pipeline (what to expect)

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

## 8. Raw HTTP API (no CLI)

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

## 9. Golden rules recap

1. `CLAWCREEK_SECRET` is the developer's master key — env var only, never in files,
   argv, or output.
2. Secrets go in `sandbox.auth`, never in `sandbox.env`, never hardcoded.
3. SKILL.md tells the inner agent to use injected credentials, never to collect them
   in chat.
4. Money actions always have a confirmation or deterministic gate.
5. Describe honestly — the AI reviewer rejects behavior/description mismatches.
6. Bump the version for every content change; the shelf is immutable.
