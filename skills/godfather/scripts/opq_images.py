"""opq_images — pictures the operator attaches in the dashboard (#64).

Every type box (the chat with Varys, a task's box) takes a picture by paste, drop or the attach button. The page
re-draws it on a canvas first (that alone drops EXIF and location) and sends the bytes here; this keeps PNG and JPEG
only, strips what metadata could still be in them (PNG text/EXIF/time chunks, JPEG APP1–APP15 and comments), caps the
size and saves it under the data dir, readable by the operator only. The message then carries `[image: <path>]`, a
file Varys (or, passed on, a worker) can Read; the chat shows it as a thumbnail from /api/image/<name>. Pictures
never go in /api/state, so never on the lock screen.
"""
from __future__ import annotations

import hashlib
import os
import re
import struct
import time
from pathlib import Path

import opq

MAX_BYTES = 10 * 1024 * 1024        # one picture, after the page has re-drawn it (a 4K screenshot is ~3 MB as PNG)
NAME = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{12}\.(png|jpg)$")
TYPES = {"png": "image/png", "jpg": "image/jpeg"}
MARK = re.compile(r"\[image: ([^\]\n]+)\]")  # how a message carries one


def folder() -> Path:
    return opq.DATA_DIR / "images"


def kind_of(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    return None


# PNG: keep the chunks that draw the picture; drop text (tEXt/zTXt/iTXt), EXIF (eXIf) and the time (tIME)
_PNG_DROP = {b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME"}


def strip_png(data: bytes) -> bytes:
    out, i = [data[:8]], 8
    while i + 8 <= len(data):
        n = struct.unpack(">I", data[i:i + 4])[0]
        kind = data[i + 4:i + 8]
        end = i + 12 + n
        if end > len(data):
            raise ValueError("a PNG cut short")
        if kind not in _PNG_DROP:
            out.append(data[i:end])
        i = end
        if kind == b"IEND":
            break
    return b"".join(out)


def strip_jpeg(data: bytes) -> bytes:
    """Drop APP1–APP15 (EXIF, XMP, maker notes, location) and COM segments; the picture itself (from SOS on) is kept
    as it is. APP0 (JFIF) stays: it only says how to read the pixels."""
    out, i = [data[:2]], 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            raise ValueError("not a JPEG segment")
        marker = data[i + 1]
        if marker == 0xFF:  # padding
            i += 1
            continue
        if marker == 0xDA:  # start of scan: the rest is the picture
            out.append(data[i:])
            return b"".join(out)
        n = struct.unpack(">H", data[i + 2:i + 4])[0]
        seg = data[i:i + 2 + n]
        if not (0xE1 <= marker <= 0xEF or marker == 0xFE):
            out.append(seg)
        i += 2 + n
    raise ValueError("a JPEG with no picture in it")


def save(data: bytes) -> dict:
    """Strip and save one picture. ValueError: not a PNG or JPEG (or a broken one); OverflowError: too big."""
    if len(data) > MAX_BYTES:
        raise OverflowError(f"a picture is at most {MAX_BYTES // (1024 * 1024)} MB")
    kind = kind_of(data)
    if not kind:
        raise ValueError("only PNG and JPEG pictures")
    clean = strip_png(data) if kind == "png" else strip_jpeg(data)
    d = folder()
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    name = time.strftime("%Y%m%d-%H%M%S", time.localtime(opq.now())) + "-" + hashlib.sha256(clean).hexdigest()[:12] + "." + kind
    p = d / name
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(clean)
    os.chmod(p, 0o600)
    return {"ok": True, "path": str(p), "name": name, "url": f"/api/image/{name}", "bytes": len(clean)}


def find(name: str) -> tuple[Path, str] | None:
    """The saved picture called name, with its type; None for any other name (nothing outside the folder)."""
    if not NAME.match(name or ""):
        return None
    p = folder() / name
    return (p, TYPES[name.rsplit(".", 1)[1]]) if p.is_file() else None
