"""Offline self-check for the CLI's packaging + multipart logic. Run: python test_cli.py"""
import io
import json
import tempfile
import zipfile
from pathlib import Path

from clawcreek_sdk import (
    DOCS_ACCESS_TIERS,
    MAX_FILE_BYTES,
    _STATUS_HELP,
    _docs_render,
    _inherited_credentials,
    _market_line,
    _money,
    build_zip,
    encode_multipart,
)


def test_build_zip():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "SKILL.md").write_text("---\nname: x\ndescription: y\n---\nbody")
        (root / "scripts").mkdir()
        (root / "scripts" / "run.sh").write_text("echo hi")
        (root / "publish.json").write_text("{}")          # excluded: metadata, not content
        (root / ".hidden").write_text("nope")             # excluded: hidden
        (root / ".git").mkdir()
        (root / ".git" / "config").write_text("nope")     # excluded: hidden dir
        names = set(zipfile.ZipFile(io.BytesIO(build_zip(root))).namelist())
        assert names == {"SKILL.md", "scripts/run.sh"}, names


def test_build_zip_drops_build_junk_at_any_depth():
    """Junk lives one level down, where a root-only check never sees it. `__pycache__`
    appears the moment an author runs their own script; `node_modules` after one
    `npm install` — and that one doesn't just add noise, it blows the 400-file / 20MB
    caps and the server answers "文件数超限", which points at nothing useful."""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "SKILL.md").write_text("---\nname: x\ndescription: y\n---\n")
        (root / "scripts").mkdir()
        (root / "scripts" / "run.py").write_text("print(1)")
        (root / "scripts" / "__pycache__").mkdir()
        (root / "scripts" / "__pycache__" / "run.cpython-312.pyc").write_bytes(b"\0\0")
        (root / "assets").mkdir()
        (root / "assets" / "node_modules").mkdir()
        (root / "assets" / "node_modules" / "left-pad.js").write_text("//")
        names = set(zipfile.ZipFile(io.BytesIO(build_zip(root))).namelist())
        assert names == {"SKILL.md", "scripts/run.py"}, names


def test_build_zip_keeps_a_nested_publish_json():
    """publish.json is excluded because of WHERE it is, not what it's called — it's the
    submission form at the package root. One shipped as an example under reference/ is
    content, and silently dropping it would be a surprise."""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "SKILL.md").write_text("---\nname: x\ndescription: y\n---\n")
        (root / "publish.json").write_text("{}")
        (root / "reference").mkdir()
        (root / "reference" / "publish.json").write_text("{}")   # an example, keep it
        names = set(zipfile.ZipFile(io.BytesIO(build_zip(root))).namelist())
        assert names == {"SKILL.md", "reference/publish.json"}, names


def test_build_zip_caps():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "SKILL.md").write_text("---\nname: x\ndescription: y\n---\n")
        (root / "big.bin").write_bytes(b"\0" * (MAX_FILE_BYTES + 1))
        try:
            build_zip(root)
        except SystemExit:
            pass
        else:
            raise AssertionError("oversized file should have been refused")


def test_multipart():
    fields = {"fields": json.dumps({"name": "x"})}
    body, boundary = encode_multipart(fields, "package", "skill.zip", b"ZIPBYTES")
    text = body.decode("latin-1")
    assert f"--{boundary}\r\n" in text and text.endswith(f"\r\n--{boundary}--\r\n")
    assert 'name="fields"' in text and 'filename="skill.zip"' in text
    assert "ZIPBYTES" in text


def test_money_covers_every_pricing_model():
    assert _money({"pricing_model": "free"}) == "free"
    assert _money({"pricing_model": "one_time", "price_spark": 200}) == "200 Spark"
    assert _money({"pricing_model": "subscription", "price_spark": 30}) == "30 Spark/30d"
    assert _money({"pricing_model": "usage", "usage_price_spark": 5}) == "5 Spark/run"
    assert _money({"pricing_model": "multi"}) == "multi-plan"
    assert _money({}) == "free"                       # missing model → free, not a crash


def test_market_line_shows_the_bundle_id():
    """The bundle id is the whole point of browsing from the CLI: it's what you write in
    `depends_on`, and it appears nowhere else a third-party author can reach."""
    line = _market_line({"id": "uuid-1", "skill_name": "Arena", "description": "d",
                         "pricing_model": "free", "is_sandbox": True,
                         "sandbox_skill_id": "arena", "verified": 1, "install_count": 7})
    assert "sandbox:arena" in line and "uuid-1" in line and "verified" in line


def test_market_line_survives_a_sparse_listing():
    line = _market_line({"id": "u"})
    assert "(unnamed)" in line and "free" in line


def test_market_line_marks_an_unknown_bundle_id():
    """A sandbox listing from a backend that predates the bundle-id field must not render
    a blank — it should be visibly unknown."""
    line = _market_line({"id": "u", "skill_name": "Old", "is_sandbox": True})
    assert "sandbox:?" in line


def test_market_line_labels_the_listing_id_as_such():
    """The listing id is NOT the bundle id `depends_on` wants. They coincide on a few
    hand-seeded listings (arena) and differ everywhere else — `listing-arena-quickstart`
    vs bundle `arena-quickstart`, and a UUID for anything submitted through the form. A
    bare `id:` invites copying the wrong one."""
    line = _market_line({"id": "listing-arena-quickstart", "skill_name": "Quickstart",
                         "is_sandbox": True, "sandbox_skill_id": "arena-quickstart"})
    assert "listing id: listing-arena-quickstart" in line
    assert "sandbox:arena-quickstart" in line


def test_inherited_credentials_reads_the_object_shape():
    """A parent hands the child EVERY credential it holds, including platform-injected
    ones. `sensitive` is the bit that matters to a buyer — it means the child can spend
    their funds or act as them."""
    got = _inherited_credentials({"inherited_credentials": [
        {"label": "钱包私钥", "sensitive": True},
        {"label": "钱包地址", "sensitive": False},
    ]})
    assert got == [("钱包私钥", True), ("钱包地址", False)]


def test_inherited_credentials_survives_the_legacy_string_shape():
    """An older deployment returns plain strings. Joining those as if they were objects
    is what crashed — degrade to 'not marked sensitive' rather than raise."""
    assert _inherited_credentials({"inherited_credentials": ["钱包私钥"]}) == [("钱包私钥", False)]


def test_inherited_credentials_tolerates_junk():
    for payload in ({}, {"inherited_credentials": None}, {"inherited_credentials": []},
                    {"inherited_credentials": [{}, {"label": "  "}, 42]}):
        assert _inherited_credentials(payload) == []


def test_every_submission_status_is_explained():
    """The raw statuses are easy to misread — `auto_approved` looks like a final approval
    when a human hasn't looked yet. Every value the backend can return must carry an
    explanation, or an author reads the bare word and draws the wrong conclusion."""
    backend_statuses = {"pending", "auto_approved", "approved", "listed", "rejected"}
    assert backend_statuses <= set(_STATUS_HELP), (
        f"unexplained status(es): {sorted(backend_statuses - set(_STATUS_HELP))}")


def test_the_two_not_live_yet_statuses_say_so():
    """`auto_approved` and `approved` both mean 'not installable yet'. That is exactly the
    confusion this text exists to prevent, so pin it."""
    assert "NOT live yet" in _STATUS_HELP["auto_approved"]
    assert "HUMAN" in _STATUS_HELP["auto_approved"]
    assert "waiting to be listed" in _STATUS_HELP["approved"]
    assert "LIVE" in _STATUS_HELP["listed"]


# ── `skill docs` rendering ────────────────────────────────────────────────────
# The branchiest thing in the CLI, so it lives as a pure function with one test per
# branch — same convention as _market_line / _inherited_credentials.

def _payload(**kw) -> dict:
    base = {"name": "Arena", "skill_id": "arena", "version": "latest",
            "access": "interface", "files": [], "withheld": [], "truncated": False}
    base.update(kw)
    return base


def test_docs_render_prints_every_file_with_its_path():
    out = _docs_render(_payload(access="full", files=[
        {"path": "INTERFACE.md", "content": "how to drive me\n"},
        {"path": "SKILL.md", "content": "my manual"}]))
    assert "INTERFACE.md" in out and "how to drive me" in out
    assert "SKILL.md" in out and "my manual" in out


def test_docs_render_leads_with_the_skill_it_is_describing():
    out = _docs_render(_payload(access="full", files=[{"path": "SKILL.md", "content": "x"}]))
    assert out.splitlines()[0] == "# Arena  (arena @ latest)  [full]"


def test_docs_render_names_the_skill_even_when_it_failed():
    """The header comes BEFORE the error on purpose — a bare `NoSuchKey` doesn't say
    which skill it was about."""
    out = _docs_render(_payload(error="NoSuchKey: arena/latest.tar.gz"))
    assert out.startswith("# Arena  (arena @ latest)")
    assert "NoSuchKey" in out


def test_docs_render_survives_a_sparse_payload():
    """The SDK is public and talks to whatever deployment the user points it at — one
    older than this CLI may omit fields. A missing key must not be a traceback.

    And it must not be a fabrication either: knowing nothing (no access, no error, no
    files) is not grounds for telling the reader the author skipped their INTERFACE.md."""
    out = _docs_render({})
    assert "(unnamed)" in out and "?" in out
    assert "no INTERFACE.md" not in out


def test_docs_render_survives_a_file_missing_its_fields():
    out = _docs_render(_payload(access="full", files=[{}, {"path": "SKILL.md"}, "junk"]))
    assert "SKILL.md" in out          # rendered what it could, dropped what it couldn't


def test_docs_render_tells_an_uninstalled_reader_how_to_get_the_rest():
    out = _docs_render(_payload(withheld=["SKILL.md", "reference/cli.md"]))
    assert "no INTERFACE.md" in out
    assert "Install it" in out and "reference/cli.md" in out


def test_docs_render_never_suggests_a_flag_that_does_not_exist():
    """There is no --full: the server picks the tier from the caller's installs. An
    earlier version told people to re-run with it, which only yields an argparse error."""
    for out in (_docs_render(_payload(withheld=["SKILL.md"])),
                _docs_render(_payload(access="full", files=[{"path": "a.md", "content": "x"}],
                                      withheld=["b.md"]))):
        assert "--full" not in out


def test_docs_render_does_not_dead_end_when_installing_would_not_help():
    """Lower tier, nothing withheld → installing unlocks nothing. Saying only 'the author
    didn't write one' leaves the reader with no next step."""
    out = _docs_render(_payload(withheld=[]))
    assert "no INTERFACE.md" in out
    assert "ask the" in out or "market-show" in out


def test_docs_render_distinguishes_an_empty_bundle_from_a_gated_one():
    """`full` means nothing was held back — so an empty result is genuinely empty, and
    must NOT read as 'install it to see more'."""
    out = _docs_render(_payload(access="full", files=[], withheld=[]))
    assert "no documentation in this bundle" in out
    assert "Install it" not in out


def test_docs_render_admits_truncation():
    """Half a manual that looks whole is worse than none."""
    out = _docs_render(_payload(access="full", truncated=True,
                                files=[{"path": "SKILL.md", "content": "x"}]))
    assert "truncated" in out


def test_an_unknown_access_tier_is_not_reported_as_a_missing_doc():
    """`_docs_render` treats "not full" as the lower tier, which is only safe for tiers it
    recognises. A backend that grows a third one would otherwise have its value announced
    as "the author didn't write one" — when the truth might be "you may not see it".

    Note this asserts the RENDERER's behaviour, not the constant's value. An earlier
    version of this test read `assert DOCS_ACCESS_TIERS == (...)`, i.e. a literal against a
    literal: nothing in the code path consulted the constant, so a new server tier left it
    green and the mislabel shipped anyway. A tripwire only works if the code walks into it.
    """
    out = _docs_render(_payload(access="weird_new_tier", files=[]))
    assert "no INTERFACE.md" not in out
    assert "weird_new_tier" in out and "upgrade" in out.lower()


def test_an_unknown_tier_does_not_promise_that_installing_unlocks_the_rest():
    """The same mislabel, one branch over — and the branch the first version of this
    tripwire missed, because it only ever passed `files=[]`.

    With files present the renderer falls through to the trailing hint, which used to say
    "install the skill to read these": another claim about WHY something is withheld,
    inferred from a tier we don't understand. The files themselves are real, so they must
    still be shown — it is only the explanation that has to be withheld.
    """
    out = _docs_render(_payload(access="weird_new_tier",
                                files=[{"path": "INTERFACE.md", "content": "hi"}],
                                withheld=["SKILL.md"]))
    assert "INTERFACE.md" in out and "hi" in out      # real content still rendered
    assert "install the skill to read these" not in out
    assert "weird_new_tier" in out and "upgrade" in out.lower()


def test_a_known_tier_still_gets_told_how_to_unlock_the_rest():
    """The flip side of the guard above: suppressing the hint for EVERY tier would strip
    the one actionable line the lower tier exists to deliver."""
    out = _docs_render(_payload(access="interface",
                                files=[{"path": "INTERFACE.md", "content": "hi"}],
                                withheld=["SKILL.md"]))
    assert "install the skill to read these" in out
    assert "upgrade" not in out.lower()


def test_the_recognised_tiers_are_the_ones_the_renderer_accepts():
    """The flip side: both known tiers must pass through to the normal messaging, or the
    guard above would reject everything and the CLI would tell every user to upgrade."""
    for tier in DOCS_ACCESS_TIERS:
        out = _docs_render(_payload(access=tier, files=[{"path": "a.md", "content": "x"}]))
        assert "upgrade" not in out.lower()
        assert "a.md" in out


if __name__ == "__main__":
    test_build_zip()
    test_build_zip_drops_build_junk_at_any_depth()
    test_build_zip_keeps_a_nested_publish_json()
    test_build_zip_caps()
    test_multipart()
    test_money_covers_every_pricing_model()
    test_market_line_shows_the_bundle_id()
    test_market_line_survives_a_sparse_listing()
    test_market_line_marks_an_unknown_bundle_id()
    test_market_line_labels_the_listing_id_as_such()
    test_inherited_credentials_reads_the_object_shape()
    test_inherited_credentials_survives_the_legacy_string_shape()
    test_inherited_credentials_tolerates_junk()
    test_every_submission_status_is_explained()
    test_the_two_not_live_yet_statuses_say_so()
    test_docs_render_prints_every_file_with_its_path()
    test_docs_render_leads_with_the_skill_it_is_describing()
    test_docs_render_names_the_skill_even_when_it_failed()
    test_docs_render_survives_a_sparse_payload()
    test_docs_render_survives_a_file_missing_its_fields()
    test_docs_render_tells_an_uninstalled_reader_how_to_get_the_rest()
    test_docs_render_never_suggests_a_flag_that_does_not_exist()
    test_docs_render_does_not_dead_end_when_installing_would_not_help()
    test_docs_render_distinguishes_an_empty_bundle_from_a_gated_one()
    test_docs_render_admits_truncation()
    test_an_unknown_access_tier_is_not_reported_as_a_missing_doc()
    test_an_unknown_tier_does_not_promise_that_installing_unlocks_the_rest()
    test_a_known_tier_still_gets_told_how_to_unlock_the_rest()
    test_the_recognised_tiers_are_the_ones_the_renderer_accepts()
    print("ok")
