"""Run: uv run python tests/test_upload_dir.py"""
import os
import tempfile
from pathlib import Path

from synology_chat_mcp import _upload_path, send_file


def rejected(path) -> bool:
    try:
        _upload_path(str(path))
    except ValueError:
        return True
    return False


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp).resolve()
    upload = root / "upload"
    upload.mkdir()
    inside = upload / "report.txt"
    inside.write_text("ok")
    secret = root / "secret.env"
    secret.write_text("TOKEN=x")
    link = upload / "link.env"
    link.symlink_to(secret)

    os.environ.pop("SYNOLOGY_CHAT_UPLOAD_DIR", None)
    assert _upload_path(str(secret)) == str(secret)  # unset: unrestricted, as before

    os.environ["SYNOLOGY_CHAT_UPLOAD_DIR"] = str(upload)
    assert _upload_path(str(inside)) == str(inside)
    assert rejected(upload / ".." / "secret.env")
    assert rejected(link)
    os.environ.pop("SYNOLOGY_CHAT_URL", None)  # getting past the check would raise KeyError
    try:
        send_file(1, str(secret))
        raise AssertionError("send_file must refuse files outside the directory")
    except ValueError:
        pass
print("ok")
