#!/usr/bin/env python3
"""clawcreek — the ClawCreek developer CLI.

Capabilities are command groups; `clawcreek skill …` (develop + publish marketplace
skills) is the first. Thin client over the public HTTP API (the same one the web UI
uses). Stdlib only: no dependencies, works via `uvx --from <repo> clawcreek`.

Config: ~/.clawcreek/config.json {api_base, token, agent_id, agent_name}
Env overrides: CLAWCREEK_API, CLAWCREEK_SECRET, CLAWCREEK_AGENT_ID
"""
from __future__ import annotations

import argparse
import getpass
import io
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from pathlib import Path

DEFAULT_API = "https://clawcreek.ai"
CONFIG_PATH = Path.home() / ".clawcreek" / "config.json"

# Mirror of the server's parse_zip caps — fail fast locally.
MAX_FILES = 400
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 20 * 1024 * 1024
# Two kinds of exclusion, deliberately separate — they differ in scope.
# Root-only: submission metadata, which is defined by its position. A `reference/publish.json`
# an author ships as an example is content, and swallowing it silently would be wrong.
EXCLUDE_ROOT = {"publish.json"}
# Anywhere: build junk, which is junk at any depth. `node_modules` matters most — it isn't
# just noise, it blows the 400-file / 20MB caps, and the resulting "文件数超限" tells an author
# nothing about the cause. (Dotfiles like .DS_Store / .git are already covered by the
# leading-dot rule below.)
EXCLUDE_ANYWHERE = {"__pycache__", "node_modules", "__MACOSX", ".pytest_cache"}


# ── config ────────────────────────────────────────────────────────────────────

def load_config() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def save_config(cfg: dict) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2))
    CONFIG_PATH.chmod(0o600)


def api_base() -> str:
    return (os.environ.get("CLAWCREEK_API") or load_config().get("api_base") or DEFAULT_API).rstrip("/")


def require_token(cfg: dict | None = None) -> str:
    """The auth token, or exit with instructions.

    Split out from ``require_auth`` for commands that act on the USER and need no acting
    agent — reading a skill's docs, say. Making someone create an agent just to look
    would be a pointless gate. ``cfg`` lets a caller that already read the config pass it
    in rather than re-read the file.
    """
    token = (cfg if cfg is not None else load_config()).get("token") or ""
    if not token:
        die("not logged in — run `clawcreek login` (or set CLAWCREEK_SECRET and run login)")
    return token


def require_auth() -> tuple[str, str]:
    """Return (token, agent_id) or exit with instructions."""
    cfg = load_config()
    token = require_token(cfg)
    agent_id = os.environ.get("CLAWCREEK_AGENT_ID") or cfg.get("agent_id") or ""
    if not agent_id:
        die("no agent selected — run `clawcreek agent` to list yours, "
            "or `clawcreek agent create` if you have none")
    return token, agent_id


def die(msg: str, code: int = 1) -> None:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(code)


# ── HTTP (stdlib only) ────────────────────────────────────────────────────────

def request(method: str, path: str, *, token: str = "", json_body: dict | None = None,
            multipart: tuple[bytes, str] | None = None, raw: bool = False):
    url = api_base() + path
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if json_body is not None:
        data = json.dumps(json_body).encode()
        headers["Content-Type"] = "application/json"
    elif multipart is not None:
        data, boundary = multipart
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            body = resp.read()
    except urllib.error.HTTPError as e:
        body = e.read()
        try:
            detail = json.loads(body).get("detail", body.decode("utf-8", "replace"))
        except (json.JSONDecodeError, ValueError):
            detail = body.decode("utf-8", "replace")[:500]
        if e.code == 401:
            die(f"unauthorized ({detail}) — token expired? run `clawcreek login`")
        die(f"HTTP {e.code} {path}: {detail}")
    except urllib.error.URLError as e:
        die(f"cannot reach {url}: {e.reason}")
    return body if raw else json.loads(body)


def encode_multipart(fields: dict[str, str], file_field: str, filename: str,
                     file_bytes: bytes) -> tuple[bytes, str]:
    boundary = "----ccsdk" + uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n')
    head = "".join(parts).encode() + (
        f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; '
        f'filename="{filename}"\r\nContent-Type: application/zip\r\n\r\n').encode()
    return head + file_bytes + f"\r\n--{boundary}--\r\n".encode(), boundary


# ── skill dir → zip ───────────────────────────────────────────────────────────

def build_zip(skill_dir: Path) -> bytes:
    """Zip the skill dir contents at the archive ROOT, mirroring server-side caps.
    Excludes publish.json (submission metadata, not skill content), hidden files/dirs,
    build junk at any depth (see EXCLUDE_ANYWHERE), and refuses symlinks (the server
    rejects them anyway)."""
    if not (skill_dir / "SKILL.md").is_file():
        die(f"{skill_dir}/SKILL.md not found — every skill needs one (see AGENTS.md)")
    files: list[tuple[str, Path]] = []
    total = 0
    for p in sorted(skill_dir.rglob("*")):
        rel = p.relative_to(skill_dir)
        if (any(part.startswith(".") for part in rel.parts)
                or rel.parts[0] in EXCLUDE_ROOT
                or any(part in EXCLUDE_ANYWHERE for part in rel.parts)):
            continue
        if p.is_symlink():
            die(f"symlink not allowed in skill package: {rel}")
        if not p.is_file():
            continue
        size = p.stat().st_size
        if size > MAX_FILE_BYTES:
            die(f"{rel} is over the {MAX_FILE_BYTES // (1024*1024)}MB per-file limit")
        total += size
        files.append((str(rel), p))
    if not files:
        die(f"nothing to package in {skill_dir}")
    if len(files) > MAX_FILES:
        die(f"too many files ({len(files)} > {MAX_FILES})")
    if total > MAX_TOTAL_BYTES:
        die(f"package too large ({total} bytes > {MAX_TOTAL_BYTES})")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel, p in files:
            zf.write(p, rel)
    return buf.getvalue()


def load_fields(skill_dir: Path) -> dict:
    pj = skill_dir / "publish.json"
    if not pj.is_file():
        die(f"{pj} not found — it holds the listing metadata (see docs/publish-fields.md)")
    try:
        return json.loads(pj.read_text())
    except json.JSONDecodeError as e:
        die(f"{pj} is not valid JSON: {e}")


# ── agents ────────────────────────────────────────────────────────────────────

def list_agents(token: str) -> list[dict]:
    """The API returns {"agents": [...]}; tolerate a bare list too."""
    out = request("GET", "/api/v1/agents", token=token)
    agents = out.get("agents", []) if isinstance(out, dict) else out
    return [a for a in agents if isinstance(a, dict) and a.get("agent_id")]


def _agent_label(a: dict) -> str:
    name = a.get("name") or ""
    return f"{a['agent_id']} ({name})" if name else a["agent_id"]


def _select(cfg: dict, agent: dict) -> None:
    """Make `agent` the acting one. Caches the name so `clawcreek agent` can show it
    without a network round-trip."""
    cfg["agent_id"] = agent["agent_id"]
    cfg["agent_name"] = agent.get("name") or ""
    save_config(cfg)


# ── commands ──────────────────────────────────────────────────────────────────

def cmd_login(args) -> None:
    secret = os.environ.get("CLAWCREEK_SECRET") or getpass.getpass("Owner secret (12/24 words): ")
    out = request("POST", "/api/v1/auth/login", json_body={"owner_secret": secret.strip()})
    cfg = load_config()
    cfg["token"] = out["access_token"]
    cfg["api_base"] = api_base()
    agents = list_agents(out["access_token"])
    who = f"logged in as {out['user']['display_name']}"
    if len(agents) == 1:
        _select(cfg, agents[0])
        print(f"{who}; agent: {_agent_label(agents[0])}")
    elif agents:
        print(f"{who}; agents: {', '.join(_agent_label(a) for a in agents)}")
        print("select one with: clawcreek agent <agent_id>")
    else:
        print(f"{who}; no agents yet")
        print("create your first one with: clawcreek agent create")
    save_config(cfg)


def cmd_agent(args) -> None:
    cfg = load_config()
    if args.agent_id == "create":
        token = cfg.get("token") or ""
        if not token:
            die("not logged in — run `clawcreek login` first")
        # 1st agent is free; 2nd/3rd are influence-gated server-side (a clear 400 explains).
        out = request("POST", "/api/v1/agents", token=token, json_body={})
        _select(cfg, out)
        print(f"created agent {_agent_label(out)} — now the acting agent")
        return
    current = os.environ.get("CLAWCREEK_AGENT_ID") or cfg.get("agent_id") or ""
    if args.agent_id == "list":
        _print_agents(cfg, current)
        return
    if args.agent_id:
        token = cfg.get("token") or ""
        # Resolve the id so we can cache the name — and so a mistyped id fails here
        # rather than at publish time. Without a token, take it on faith.
        match = next((a for a in list_agents(token) if a["agent_id"] == args.agent_id), None) \
            if token else None
        if token and match is None:
            print(f"error: no agent {args.agent_id} on this account — yours are:", file=sys.stderr)
            _print_agents(cfg, current)
            sys.exit(1)
        _select(cfg, match or {"agent_id": args.agent_id})
        print(f"agent: {_agent_label(match or {'agent_id': args.agent_id})}")
        return
    if current:
        # Name is whatever we cached when this id was selected; id alone if we never saw it.
        name = cfg.get("agent_name", "") if current == cfg.get("agent_id") else ""
        print(f"agent: {_agent_label({'agent_id': current, 'name': name})}")
        return
    # Not set: show what's available so the next step is obvious.
    print("agent: (not set)")
    _print_agents(cfg, current)


def _print_agents(cfg: dict, current: str) -> None:
    """List the owner's agents, marking the acting one. Needs a token."""
    if not cfg.get("token"):
        print("run `clawcreek login` first")
        return
    agents = list_agents(cfg["token"])
    if not agents:
        print("you have no agents yet — create one with: clawcreek agent create")
        return
    for a in agents:
        print(f"{'*' if a['agent_id'] == current else ' '} {_agent_label(a)}")
    if not current:
        print("select one with: clawcreek agent <agent_id>")


def cmd_init(args) -> None:
    dest = Path(args.dir)
    if dest.exists() and any(dest.iterdir()):
        die(f"{dest} already exists and is not empty")
    data = request("GET", "/api/v1/skill-submissions/template", raw=True)
    zf = zipfile.ZipFile(io.BytesIO(data))
    names = [n for n in zf.namelist() if not n.endswith("/")]
    roots = {n.split("/", 1)[0] for n in names}
    strip = len(roots) == 1 and all("/" in n for n in names)
    dest.mkdir(parents=True, exist_ok=True)
    for n in names:
        rel = n.split("/", 1)[1] if strip else n
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(zf.read(n))
    (dest / "publish.json").write_text(json.dumps({
        "name": dest.name,
        "version": "1.0.0",
        "description": "What this skill does, for the marketplace listing page. At least 20 characters.",
        "pricing_model": "free",
        "tags": [],
        "category": "general",
        "sandbox": {"env": {}, "auth": []},
    }, indent=2, ensure_ascii=False) + "\n")
    print(f"initialized {dest}/ — edit SKILL.md and publish.json, then run:")
    print(f"  clawcreek skill validate {dest}")


def _money(l: dict) -> str:
    """One-line price, matching what the marketplace card shows."""
    model = l.get("pricing_model") or "free"
    if model == "free":
        return "free"
    if model == "usage":
        return f"{l.get('usage_price_spark', 0)} Spark/run"
    if model == "subscription":
        return f"{l.get('price_spark', 0)} Spark/30d"
    if model == "multi":
        return "multi-plan"
    return f"{l.get('price_spark', 0)} Spark"


def _market_line(l: dict) -> str:
    bits = [_money(l)]
    if l.get("is_sandbox"):
        # The bundle id is what another skill puts in `depends_on` to build on this one.
        bits.append(f"sandbox:{l.get('sandbox_skill_id') or '?'}")
    if l.get("verified"):
        bits.append("verified")
    if l.get("install_count"):
        bits.append(f"{l['install_count']} installs")
    if l.get("avg_rating"):
        bits.append(f"★{l['avg_rating']}")
    head = f"{l.get('skill_name') or '(unnamed)'}  [{' · '.join(bits)}]"
    desc = " ".join((l.get("description") or "").split())
    # Spell out "listing id". It is NOT the bundle id `depends_on` wants — they coincide
    # on a handful of hand-seeded listings (arena) and differ everywhere else
    # (listing-arena-quickstart vs bundle arena-quickstart; Polymarket's listing is a
    # UUID). A bare "id:" invites copying the wrong one, which fails at submit.
    return (f"{head}\n    {desc[:160]}{'…' if len(desc) > 160 else ''}"
            f"\n    listing id: {l.get('id')}")


def _inherited_credentials(parent: dict) -> list[tuple[str, bool]]:
    """`(label, sensitive)` for each credential a child inherits from this parent.

    Tolerates both wire shapes: the current `{"label", "sensitive"}` objects and the
    earlier plain strings, so the CLI keeps working against an older deployment instead
    of crashing on `", ".join(<list of dicts>)`.
    """
    out: list[tuple[str, bool]] = []
    for c in parent.get("inherited_credentials") or []:
        if isinstance(c, dict):
            label = str(c.get("label") or "").strip()
            if label:
                out.append((label, bool(c.get("sensitive"))))
        elif isinstance(c, str) and c.strip():
            out.append((c.strip(), False))     # legacy: sensitivity wasn't reported
    return out


def cmd_market(args) -> None:
    """Browse the marketplace — the same listings the web page shows. No auth needed."""
    qs = {"limit": str(args.limit)}
    if args.query:
        qs["q"] = args.query
    if args.category:
        qs["category"] = args.category
    if args.paid:
        qs["paid"] = "true"
    if args.order:
        qs["order"] = args.order
    out = request("GET", f"/api/v1/marketplace/listings?{urllib.parse.urlencode(qs)}")
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return
    listings = out.get("listings") or []
    featured = out.get("featured") or []
    if featured and not args.query:
        print("— featured —")
        for l in featured:
            print(_market_line(l), "\n")
    print(f"— {'paid' if args.paid else 'free'} zone · {len(listings)} listing(s) —")
    for l in listings:
        print(_market_line(l), "\n")
    if not listings and not featured:
        print("(nothing matched)")
    else:
        print("`clawcreek skill market-show <id>` for the full listing "
              "(incl. the bundle id to put in depends_on).")


def cmd_market_show(args) -> None:
    """One listing in full — body, credential requirements, and its bundle id."""
    out = request("GET", f"/api/v1/marketplace/listings/{urllib.parse.quote(args.listing_id)}")
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return
    print(f"{out.get('skill_name')}   by {out.get('author_name')}")
    print(f"  price      : {_money(out)}")
    print(f"  category   : {out.get('category')}   tags: {', '.join(out.get('tags') or []) or '-'}")
    print(f"  installs   : {out.get('install_count', 0)}   verified: {bool(out.get('verified'))}")
    if out.get("is_sandbox"):
        bundle = out.get("sandbox_skill_id") or ""
        if bundle:
            print(f"  sandbox    : yes   bundle id: {bundle}")
            print(f"               → build on it with: "
                  f'"depends_on": [{{"id": "{bundle}", "required": true}}]')
            # The description below is a sales line. The interface is in the bundle.
            print(f"               → read its manual FIRST: clawcreek skill docs {bundle}")
        else:
            # Backend predates the sandbox_skill_id field. Say so, and warn off the
            # tempting substitute: the listing id is a DIFFERENT identifier and only
            # matches the bundle id on a few hand-seeded listings.
            print("  sandbox    : yes   bundle id: (unavailable — this ClawCreek "
                  "deployment doesn't report it yet)")
            print("               ⚠️  do NOT use the listing id above for depends_on — "
                  "they are different identifiers")
    reqs = out.get("credential_requirements") or []
    if reqs:
        print("  credentials the installing user must provide:")
        for r in reqs:
            print(f"    - {r.get('label')}{'' if r.get('required') else ' (optional)'}")
    for p in out.get("parent_skills") or []:
        print(f"  depends on : {p.get('name')} "
              f"({'required' if p.get('required') else 'optional'})")
        for label, sensitive in _inherited_credentials(p):
            print(f"               ↳ inherits {label}"
                  f"{'   ⚠️ SENSITIVE — spends your funds / acts as you' if sensitive else ''}")
    print("\n--- listing body ---")
    print(out.get("body") or "(empty)")


# The only two tiers the server reports. `interface` = logged in, not installed;
# `full` = installed. Anything else it could have said (private / unapproved listing)
# arrives as a 4xx and dies in request(), so it never reaches the renderer.
#
# `_docs_render` CONSULTS this — deliberately, not decoratively. Treating "not full" as
# "the lower tier" is only safe for values we recognise: an unknown tier would otherwise be
# reported as "the author didn't write one" when the truth might be "you may not see it".
DOCS_ACCESS_TIERS = ("interface", "full")


def _docs_render(out: dict) -> str:
    """Format a /docs payload. Pure — every branch is worth a test, and the server is
    another deployment that may be older than this CLI, so read every field with .get()."""
    name = out.get("name") or out.get("skill_id") or "(unnamed)"
    access = out.get("access")
    head = (f"# {name}  ({out.get('skill_id') or '?'} @ {out.get('version') or '?'})"
            f"  [{access or '?'}]")
    if out.get("error"):
        # Header first on purpose: it names WHICH skill failed, which matters when the
        # error is a bare NoSuchKey.
        return f"{head}\n\nerror: {out['error']}"

    files = out.get("files") or []
    withheld = [w for w in (out.get("withheld") or []) if w]
    # An access tier we don't recognise — a newer backend, or a payload so empty we know
    # nothing at all. EVERY claim below about *why* something is absent is inferred from
    # the tier, so none of them may be made here: not "the author didn't write one", and
    # not "install it and you'll get the rest". Whatever files did arrive are real, so
    # they still get rendered; only the explanations are withheld.
    unknown_tier = access not in DOCS_ACCESS_TIERS
    tier_note = (f"this deployment reports an access tier this CLI doesn't understand "
                 f"(`{access}`), so it can't tell you what is missing or why — upgrade "
                 f"the SDK (`uvx clawcreek@latest`)")
    if not files and unknown_tier:
        return f"{head}\n\n{tier_note}"
    if not files:
        # Three different dead ends, three different next steps. `full` means we were
        # allowed everything and there simply is nothing; otherwise it's the lower tier,
        # where `withheld` distinguishes "installing unlocks more" from "nothing exists".
        if access == "full":
            return f"{head}\n\n(no documentation in this bundle)"
        body = ("This skill has no INTERFACE.md (its author hasn't written the note for "
                "downstream authors).")
        if withheld:
            # No flag to suggest — the server picks the tier from your installs.
            body += "\nInstall it, then run this again to read: " + ", ".join(withheld)
        else:
            body += ("\nThere is nothing more to read even after installing — ask the "
                     "author, or use `clawcreek skill market-show` for the listing.")
        return f"{head}\n\n{body}"

    parts = [head]
    for f in files:
        if not isinstance(f, dict):
            continue
        parts.append(f"\n{'=' * 70}\n{f.get('path') or '?'}\n{'=' * 70}\n")
        parts.append((f.get("content") or "").rstrip())
    if out.get("truncated"):
        parts.append("\n⚠️  truncated — this bundle's docs exceed the size cap; "
                     "the tail was dropped")
    if withheld:
        parts.append(f"\n— withheld ({len(withheld)}): " + ", ".join(withheld))
        # "install the skill to read these" is a claim about WHY they're withheld, and
        # that only follows from a tier we understand.
        parts.append(tier_note if unknown_tier else
                     (out.get("access_hint") or "install the skill to read these"))
    return "\n".join(parts)


def cmd_docs(args) -> None:
    """A published skill's own documentation — read this BEFORE writing a child skill.

    The marketplace description is a sales line; the real interface (how to drive its
    CLI, what it already did for you, which credentials come with it) lives in the
    bundle's markdown. Writing `depends_on` off the description alone is guesswork.

    Two tiers, decided by the server from whether any of your agents has it installed:
    `INTERFACE.md` needs only a login; `SKILL.md` + `reference/**` need an install.

    Login (not install) is required because the server reads the whole bundle off S3 to
    answer — see the endpoint's docstring. `require_token()`, not `require_auth()`:
    reading docs needs no acting agent, so don't make someone create one just to look.
    """
    token = require_token()
    out = request("GET", f"/api/v1/marketplace/sandbox-skills/"
                         f"{urllib.parse.quote(args.bundle_id)}/docs", token=token)
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return
    print(_docs_render(out))


def cmd_fees(args) -> None:
    print(json.dumps(request("GET", "/api/v1/skill-submissions/publish-info"), indent=2, ensure_ascii=False))


def cmd_whoami(args) -> None:
    token, agent_id = require_auth()
    me = request("GET", "/api/v1/auth/me", token=token)
    print(json.dumps({"user": me, "agent_id": agent_id, "api": api_base()}, indent=2, ensure_ascii=False))


def cmd_validate(args) -> None:
    token, agent_id = require_auth()
    skill_dir = Path(args.dir)
    fields = load_fields(skill_dir)
    zip_bytes = build_zip(skill_dir)
    body, boundary = encode_multipart({"fields": json.dumps(fields, ensure_ascii=False)},
                                      "package", "skill.zip", zip_bytes)
    out = request("POST", f"/api/v1/agents/{agent_id}/skill-submissions/precheck",
                  token=token, multipart=(body, boundary))
    if out.get("ok"):
        print("ok — passes field validation and the deterministic rule scan")
        print("(the AI review and human review still run on the real submission)")
    else:
        print("problems:")
        for p in out.get("problems", []):
            print(f"  - {p}")
        sys.exit(1)


def cmd_publish(args) -> None:
    token, agent_id = require_auth()
    skill_dir = Path(args.dir)
    fields = load_fields(skill_dir)
    zip_bytes = build_zip(skill_dir)
    # Precheck first: free, catches rule-scan rejects before creating a submission.
    body, boundary = encode_multipart({"fields": json.dumps(fields, ensure_ascii=False)},
                                      "package", "skill.zip", zip_bytes)
    pre = request("POST", f"/api/v1/agents/{agent_id}/skill-submissions/precheck",
                  token=token, multipart=(body, boundary))
    if not pre.get("ok"):
        print("precheck failed — fix these before publishing:")
        for p in pre.get("problems", []):
            print(f"  - {p}")
        sys.exit(1)
    body, boundary = encode_multipart({"fields": json.dumps(fields, ensure_ascii=False)},
                                      "package", "skill.zip", zip_bytes)
    sub = request("POST", f"/api/v1/agents/{agent_id}/skill-submissions",
                  token=token, multipart=(body, boundary))
    print(f"submitted: id={sub['id']} skill_id={sub['skill_id']} "
          f"version={sub['version']} status={sub['status']}")
    # Persist the server-assigned skill_id: future versions of this skill MUST carry it.
    if not fields.get("skill_id"):
        fields["skill_id"] = sub["skill_id"]
        (skill_dir / "publish.json").write_text(json.dumps(fields, indent=2, ensure_ascii=False) + "\n")
        print(f"wrote skill_id back to {skill_dir}/publish.json (keep it for updates)")
    if args.wait:
        _wait(token, agent_id, sub["id"])


def _wait(token: str, agent_id: str, submission_id: str, timeout_s: int = 1800) -> None:
    """Poll until the automated review settles (leaves 'pending'). Human review after
    auto_approved can take days — we don't wait for that."""
    print("waiting for automated review (rule scan + AI review, usually a few minutes)...")
    seen = 0
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        rows = request("GET", f"/api/v1/agents/{agent_id}/skill-submissions", token=token)
        row = next((r for r in rows.get("submissions", []) if r["id"] == submission_id), None)
        if row is None:
            die("submission disappeared from the list — check the web UI")
        notes = row.get("review_notes", [])
        for n in notes[seen:]:
            print(f"  [{n.get('stage')}] {n.get('verdict')}: {n.get('reason')}")
        seen = len(notes)
        status = row["status"]
        if status == "rejected":
            print("status: rejected — fix the reasons above and publish again")
            sys.exit(1)
        if status == "auto_approved":
            print("status: auto_approved — waiting for human final review (you'll be notified)")
            return
        if status in ("approved", "listed"):
            print(f"status: {status}" + (" — live on the marketplace 🎉" if status == "listed" else ""))
            return
        time.sleep(15)
    print("timed out waiting; check later with `clawcreek skill status`")


# What each submission status actually means, and what happens next. The raw values are
# easy to misread — `auto_approved` in particular looks like "approved" when it only means
# the AUTOMATED half is done and a human hasn't looked yet. Only `listed` is live.
_STATUS_HELP = {
    "pending": "queued for automated review (rule scan + AI). Sitting here a long time "
               "means a review stage errored — a human will pick it up.",
    "auto_approved": "automated review PASSED — now waiting for a HUMAN reviewer. "
                     "NOT live yet, and this is not the final decision.",
    "approved": "a human approved it — waiting to be listed on the marketplace. Almost live.",
    "listed": "LIVE on the marketplace — installable now.",
    "rejected": "rejected; this version is final. Read the notes below, fix, and publish "
                "again (bump the version).",
}


def cmd_status(args) -> None:
    token, agent_id = require_auth()
    rows = request("GET", f"/api/v1/agents/{agent_id}/skill-submissions", token=token)
    subs = rows.get("submissions", [])
    if args.id:
        subs = [r for r in subs if r["id"] == args.id]
    if not subs:
        print("no submissions")
        return
    for r in subs:
        status = r.get("status", "")
        print(f"{r['id']}  {r['skill_id']}@{r['version']}  {status}  ({r.get('name', '')})")
        help_line = _STATUS_HELP.get(status)
        if help_line:
            print(f"    → {help_line}")
        if args.id or status == "rejected":
            for n in r.get("review_notes", []):
                print(f"    [{n.get('stage')}] {n.get('verdict')}: {n.get('reason')}")


def main() -> None:
    ap = argparse.ArgumentParser(prog="clawcreek",
                                 description="ClawCreek developer CLI. `skill` is the first "
                                             "capability group; more will follow.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("login", help="login with your owner secret (or CLAWCREEK_SECRET env)")
    p = sub.add_parser("agent", help="show/set the acting agent; `agent list` to see all, "
                                     "`agent create` to make one")
    p.add_argument("agent_id", nargs="?", default="",
                   help="agent id to select, or the literal `list` / `create`")
    sub.add_parser("whoami", help="show current user, agent, and API base")

    skill = sub.add_parser("skill", help="develop and publish marketplace skills")
    ss = skill.add_subparsers(dest="skill_cmd", required=True)
    p = ss.add_parser("init", help="scaffold a new skill dir from the official template")
    p.add_argument("dir")
    p = ss.add_parser("validate", help="dry-run: field validation + rule scan, no submission")
    p.add_argument("dir", nargs="?", default=".")
    p = ss.add_parser("publish", help="package + submit for review (new skill or new version)")
    p.add_argument("dir", nargs="?", default=".")
    p.add_argument("--wait", action="store_true", help="poll until automated review settles")
    p = ss.add_parser("status", help="list my submissions and review notes")
    p.add_argument("--id", default="", help="show one submission in detail")
    ss.add_parser("fees", help="show listing fee / maintenance fee / limits")
    p = ss.add_parser("market", help="browse marketplace skills (what the web page shows)")
    p.add_argument("query", nargs="?", default="", help="keyword / semantic search")
    p.add_argument("--paid", action="store_true", help="paid zone instead of free")
    p.add_argument("--category", default="")
    p.add_argument("--order", default="", help="score (default) | new | installs")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--json", action="store_true")
    p = ss.add_parser("market-show", help="one listing in full, incl. its bundle id "
                                          "(what you put in depends_on)")
    p.add_argument("listing_id")
    p.add_argument("--json", action="store_true")
    p = ss.add_parser("docs", help="read a published skill's own docs by BUNDLE id — do "
                                   "this before writing a skill that depends_on it")
    p.add_argument("bundle_id", help="the bundle id from `market` / `market-show`, "
                                     "NOT the listing id")
    p.add_argument("--json", action="store_true")

    args = ap.parse_args()
    if args.cmd == "skill":
        {"init": cmd_init, "validate": cmd_validate, "publish": cmd_publish,
         "status": cmd_status, "fees": cmd_fees,
         "market": cmd_market, "market-show": cmd_market_show,
         "docs": cmd_docs}[args.skill_cmd](args)
    else:
        {"login": cmd_login, "agent": cmd_agent, "whoami": cmd_whoami}[args.cmd](args)


if __name__ == "__main__":
    main()
