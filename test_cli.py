"""Offline self-check for the CLI's packaging + multipart logic. Run: python test_cli.py"""
import io
import json
import tempfile
import zipfile
from pathlib import Path

from clawcreek_skill import MAX_FILE_BYTES, build_zip, encode_multipart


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


if __name__ == "__main__":
    test_build_zip()
    test_build_zip_caps()
    test_multipart()
    print("ok")
