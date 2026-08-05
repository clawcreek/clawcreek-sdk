# publish.json — full field reference

`publish.json` sits in your skill directory (next to `SKILL.md`). The CLI sends it
as the `fields` form value; it is **not** included in the uploaded package. The
platform generates the canonical `skill.yaml` from it — never write one yourself.

## Top-level fields

| Field | Type | Required | Rules |
|---|---|---|---|
| `skill_id` | string | only for updates | Omit on a NEW skill — the server assigns `slug(name)-<6 hex>` (collision-free, no squatting). On an update it must match `^[a-z0-9-]{1,64}$` and belong to your agent. The CLI writes it back after the first publish. |
| `version` | string | yes | Strict semver `X.Y.Z` (e.g. `1.0.0`). A version that already went live cannot be reused — bump it. |
| `kind` | string | no | Only `"sandbox"` (the default). |
| `name` | string | yes | Listing display name. Also seeds the auto-generated id. |
| `description` | string | yes | Marketplace listing body text. **20–2000 chars.** No contact info / off-platform funnels (hard reject, see review.md). |
| `pricing_model` | string | no | `free` (default) \| `one_time` \| `subscription` \| `usage` \| `multi`. |
| `price_spark` | int ≥ 0 | if one_time/subscription | Buyout price or per-30-day subscription price. Must be > 0 for those models; ignored for `multi` (prices live in `plans`). |
| `usage_price_spark` | int ≥ 0 | if usage | Per-successful-run price. Must be > 0 for `usage`. Can also ride alongside one_time/subscription as an overflow meter once the access quota is spent. |
| `install_fee_spark` | int ≥ 0 | no | One-time entry fee, charged at install, non-recurring, permanent. Combinable with every model. |
| `access_included_uses` | int | no | Uses included in the access purchase. `-1` (default) = unlimited; otherwise a positive integer. A finite quota with no usage overflow means runs stop when spent — allowed. |
| `plans` | array | if multi | See below. |
| `tags` | string[] | no | Marketplace search tags. |
| `category` | string | no | Defaults to `"general"`. |
| `page_html` | string | no | Full HTML for an optional hosted page bound to the skill (≤ 2 MB). Shown to installers in Activity. |
| `depends_on` | array | no | Parent skills staged into your sandbox at run time. See below — read the credentials note before using it. |
| `sandbox` | object | no | See below. |

## `plans` (only when `pricing_model: "multi"`)

At most one plan of each kind; at least one plan total.

| Field | Type | Rules |
|---|---|---|
| `kind` | string | `buyout` \| `subscription` \| `metered` |
| `price_spark` | int | > 0 |
| `included_uses` | int | `-1` unlimited or positive. Ignored for `metered`. |
| `trial_uses` | int | Free trial runs — **`metered` plans only**. |

A buyer can hold buyout and subscription entitlements simultaneously; consumption
order at run time is subscription quota → buyout quota → metered → blocked.

## `depends_on` — parent skills

Your skill can name one or more **parent skills**. At run time each *installed* parent's
bundle is unpacked into the **same sandbox** as yours, so the inner agent reads both
`SKILL.md`s and can drive the parent's CLI.

```json
"depends_on": [
  { "id": "arena", "required": true },
  { "id": "polymarket", "required": false }
]
```

**Finding the `id`.** It's the parent's *bundle id*, not its listing UUID and not its display
name. Browse for it:

```bash
clawcreek skill market                 # every listing, with `sandbox:<bundle id>` on each
clawcreek skill market-show <listing-id>   # one listing, prints the depends_on line to copy
clawcreek skill docs <bundle-id>       # ← the parent's actual manual. Read it first.
```

**`docs` is the one to read before you write anything.** The listing description is a sales
line; the interface lives in the bundle. A plain login gets you the parent author's
`INTERFACE.md` (written for exactly your situation); installing the parent unlocks its
`SKILL.md` and `reference/**`. Ship an `INTERFACE.md` in your own package too, for whoever
builds on you — see [AGENTS.md §6](../AGENTS.md#6-building-on-another-skill-depends_on).

| Field | Rules |
|---|---|
| `id` | The parent's **bundle id** (shown as `sandbox:<id>` by `clawcreek skill market`). Must be an approved, non-private **sandbox** skill. A pure-prompt skill has no bundle id and cannot be a parent. |
| `required` | Default `true`. **Required**: the user must already have the parent installed, or your skill can't be installed or run. **Optional**: staged when present, silently skipped when not — write your `SKILL.md` so it degrades cleanly. |

Enforced when you submit:

- at most **3** parents
- no self-reference
- **one level only** — a skill that itself declares `depends_on` cannot be your parent
- parents ride `latest`; you cannot pin a parent version

At run time:

- **your own bundle is always staged first**, so `$SKILL_DIR` keeps pointing at *your*
  directory — keep referencing your own scripts as `"$SKILL_DIR/scripts/x.sh"`
- the parent lands at `~/.claude/skills/<parent-id>/`
- if a required parent was uninstalled, or is paused for non-payment, the run refuses
  with a message naming it (the two cases get different wording — the fixes differ)

### Credentials you inherit

> ⚠️ **Read this before declaring a parent.**

**You receive every credential the parent holds** — the ones the installing user typed
(`source: "owner"`), the identity the parent minted for itself (`skill_self`), *and* the
ones the platform injects (`platform`, including secret-tier ones such as the agent's
wallet private key). Anything narrower wouldn't work: a parent like `arena` holds no
owner-typed credential at all, so a child limited to those could authenticate to nothing.

That is a genuine transfer of the installing user's secrets — and of spending power — to
**your** code. Two consequences you should plan around:

- **The install dialog says so, item by item, with the sensitive ones flagged.** Buyers see
  exactly what they hand over before they install. A dependency they can't justify is a
  dependency they won't accept.
- **Human review is the gate, and it is applied hardest here.** Reaching a secret-tier
  credential by declaring `depends_on` needs only review, whereas declaring the provider
  yourself needs a platform-verified listing. Reviewers know that, and they check it.

So: declare a parent only when your skill genuinely drives it, use the inherited
credentials only for what you described, and say plainly in both `description` and
`SKILL.md` why you need it. An unexplained dependency on a credential-bearing skill is a
reject; using an inherited credential for anything other than its stated purpose — logging
it, echoing it, sending it anywhere but the service that issued it — is a ban.

### You also inherit the parent's `sandbox.env`

The parent's **public** env vars are set in your sandbox too, so its CLI finds the base
URLs and flags it expects. Your own `sandbox.env` is applied on top, so a name you declare
yourself wins.

**Leave those names out of your own `env` unless you mean to override them.** Copying a
parent's value into your manifest pins today's value into *your* listing — when the parent
changes it (a new API host, a moved gateway), every installer of yours keeps the stale one
and its CLI breaks in ways that look like your bug.

## `sandbox` object

| Field | Type | Default | Notes |
|---|---|---|---|
| `env` | object | `{}` | **PUBLIC** plain env vars (string values only). Rides the listing — every installer sees them. Secret-shaped values are rejected. Names must match `^[A-Za-z_][A-Za-z0-9_]{0,127}$`. |
| `auth` | array | `[]` | Credential declarations — see below. |
| `setup_task` | string | — | Natural-language instruction the platform runs **once** in a sandbox right after each install (e.g. auto-registration). ≤ 2000 chars. |
| `stream` | bool | `true` | Stream run progress to the user. |
| `artifacts` | bool | `true` | Collect `artifacts/` outputs. |
| `workspace` | bool | `true` | Persist a per-agent S3 workspace across runs. |

## `sandbox.auth` entries

Each entry declares one credential the skill needs:

```json
{
  "key": "weather_api_token",
  "label": "Weather API token",
  "source": "owner",
  "required": true
}
```

| Field | Rules |
|---|---|
| `key` | Required, unique across the array. Delivered to the sandbox as `CC_SECRET_<KEY>` (uppercased) plus a names-only manifest at `~/.cc/credentials.json`. |
| `label` | Human label shown in the 🔑 settings form. |
| `source` | `owner` (default) — the installing user fills the value, encrypted at rest, injected at run time. `platform` — the platform resolves the value from a registered provider. |
| `provider` | Required iff `source: "platform"`. Enumerate valid ids at `GET /api/v1/skill-cred-providers`. Secret-tier providers (e.g. `agent_wallet_private_key`) are granted only to platform-verified official skills. |
| `target` | Optional legacy delivery override for CLIs that read a fixed location: `{"type": "env", "name": "MY_VAR"}` or `{"type": "config_file", "path": "rel/path"}` or `{"type": "config_json", "path": "rel/path", "json_key": "k"}`. Paths must be relative, no `..`. Prefer omitting it — generic `CC_SECRET_*` delivery + a SKILL.md note is the modern pattern; file targets for secret-tier platform creds draw a review warning (files are exposed to workspace sync). |

## Package limits (enforced server-side, mirrored by the CLI)

- ≤ 400 files, ≤ 2 MB per file, ≤ 20 MB total uncompressed
- No symlinks, no absolute paths, no `..`, no `.git/`
- `SKILL.md` required at package root, with `---` frontmatter carrying `name:` and
  `description:`
- A single wrapping top-level folder in the zip is tolerated and stripped
