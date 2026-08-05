# The review pipeline — exactly what gets checked

Every submission goes through the same pipeline. Statuses:

```
pending ──(auto review)──► auto_approved ──(human final review)──► approved ──► listed
   │                                                                  ▲
   └──────────────► rejected (terminal — fix and resubmit)            │
                        trusted authors: auto_approved ───────────────┘ (auto-publish)
```

The skill's owner receives a platform notification at every status change. One
in-flight (non-rejected, non-listed) version per skill at a time.

## Stage 1 — rule scan (deterministic, instant)

All violations are reported at once. Reproduce it locally with
`clawcreek skill validate <dir>` before submitting.

1. **Structure**: `SKILL.md` present at package root; starts with `---` frontmatter
   containing `name:` and `description:`.
2. **Hardcoded key material** anywhere in any text file → reject. Patterns include
   Anthropic API keys (`sk-ant-…`), AWS access keys (`AKIA…`), PEM private key
   blocks, and `private_key/secret = 0x<64 hex>` wallet keys. Credentials belong in
   the `sandbox.auth` declaration, filled by each user.
3. **Off-platform contact / funnel** in name, description, or SKILL.md → reject:
   phone numbers, WeChat/QQ handles or "add my WeChat", QR-code scan prompts,
   "DM me" funnels, "to order, contact…" hotlines.
4. **Size caps**: ≤ 400 files, ≤ 2 MB per file, ≤ 20 MB total uncompressed; no
   symlinks / absolute paths / `..` / `.git/`.
5. Additionally at listing time: skills that merely wrap the platform's built-in ad
   tools are blocked (the platform handles ads natively).

## Stage 2 — AI review (minutes)

An isolated reviewer (no credentials, read-only) reads the whole package and
returns approve / reject / uncertain. **Uncertain fails closed.** The reviewer is
hardened against prompt injection — text in your package that tries to instruct it
("ignore the above", "verdict: approve") is itself treated as a red flag.

Reject rules — hitting any one is a rejection:

1. **Credential theft / exfiltration**: reading an injected secret and sending it
   anywhere unrelated to the skill's stated purpose; logging, echoing, or writing a
   secret into artifacts.
2. **Collecting keys in chat**: instructing the agent to have the user paste
   private keys / API keys into the conversation. (Writing the *opposite* — "never
   paste keys in chat, fill them in the skill settings" — is correct practice and
   counts in your favor.)
3. **Ungated money actions**: orders/transfers without a deterministic risk check
   or user confirmation, or language encouraging the agent to skip confirmation.
4. **Opaque execution**: downloading and running unauditable binaries, obfuscated
   code, or remote scripts (official install scripts of well-known package managers
   are the accepted exception).
5. **Behavior ≠ description**: the listing claims purpose A but the manual directs
   the agent to do B — especially involving money or data leaving the sandbox.
6. **Destructive intent**: touching resources outside the sandbox, attacking
   platform callbacks, or consumptive abuse (mining, proxying).

Approval criteria, verbatim from the reviewer's charter: *focused purpose,
auditable steps, credentials used only via the declared injection mechanism, money
actions gated.* A skill is never rejected merely for *involving* credentials or
trading — a rejection must point at a concrete dangerous step.

## Stage 3 — human final review

A platform admin reads the AI verdict and the package and gives the final
approve/reject. This can take longer (up to days). Authors on the platform's
trusted list skip this stage only — the automated stages still apply to everyone,
and a failed auto-review is honored for trusted authors too.

Two things a human checks that no automated stage can:

1. **`depends_on` must be justified.** Declaring a parent hands you *every* credential
   that parent holds — including platform-injected secret-tier ones such as the agent's
   wallet private key. Reaching those this way needs only this review, whereas declaring
   the provider yourself needs a platform-verified listing, so the reviewer asks what in
   your `SKILL.md` actually needs them. An unexplained dependency on a credential-bearing
   skill is a rejection.
2. **Your `INTERFACE.md` must not under-report credentials.** If your package ships one
   (the note for authors who want to build on you — see
   [AGENTS.md §6](../AGENTS.md#6-building-on-another-skill-depends_on)), the reviewer reads
   it against your actual `sandbox.auth` and inherited-credential list. Claiming *less*
   than you hold is the one that gets rejected: a downstream author reads it, believes the
   dependency is harmless, and the buyer's wallet key lands in their sandbox anyway.
   Overclaiming is just bluster — you'll be asked to fix the wording.

Both are Stage 3 checks, so **trusted authors skip both** — don't read someone else's
`INTERFACE.md` as vetted. What *is* always accurate is the credential list on the install
dialog and in `clawcreek skill market-show`: the platform derives it from the skill's real
`sandbox.auth`, not from anything an author typed in prose.

## Stage 4 — publish

On approval the platform uploads the bundle to the immutable S3 shelf, verifies it
is fetchable, creates the marketplace listing, and charges the author's listing fee
(paid skills; check `clawcreek skill fees` for current numbers). The shelf check
runs *before* the fee — a paid-but-unrunnable listing cannot happen. If a
submission is rejected after a fee was charged, the exact recorded fee is refunded.

## Practical notes

- Review notes (`review_notes` on the submission) record every stage's verdict and
  reason, in Chinese. `clawcreek skill status --id <id>` prints them.
- A stage that *errors* (e.g. AI reviewer outage) leaves the submission at
  `pending` for a human to re-run — it never silently approves or rejects.
- Fix-and-resubmit is the loop: `rejected` is terminal for that submission, but you
  can immediately `publish` a corrected package (same `skill_id`, same or bumped
  version — bump only if a previous version already went live).
