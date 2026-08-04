"""Offline self-check for the CLI's packaging + multipart logic. Run: python test_cli.py"""
import io
import json
import tempfile
import zipfile
from pathlib import Path

from clawcreek_sdk import MAX_FILE_BYTES, _market_line, _money, build_zip, encode_multipart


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


if __name__ == "__main__":
    test_build_zip()
    test_build_zip_caps()
    test_multipart()
    test_money_covers_every_pricing_model()
    test_market_line_shows_the_bundle_id()
    test_market_line_survives_a_sparse_listing()
    test_market_line_marks_an_unknown_bundle_id()
    test_market_line_labels_the_listing_id_as_such()
    print("ok")
