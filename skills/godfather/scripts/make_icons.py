#!/usr/bin/env python3
"""make_icons.py — every icon Varys ships, from its logo (ui/varys-icon.jpg, 512 × 512: the gold figure on navy).

    python3 make_icons.py        writes the files below (needs ImageMagick: `magick`, or `convert` on 6.x)

  varys-icon-180.png · -192 · -512     the phone's home screen and the installed app (full square: the system rounds it)
  varys-icon-maskable-512.png          the same with the figure inside the maskable safe circle (Android cuts it to a shape)
  varys-icon.ico                       the browser tab (16, 32, 48: the rounded plate)
  varys-icon.svg                       /favicon.svg: the rounded plate, the logo inside it
  varys-badge-96.png                   the notification's small icon: the figure alone, white on clear (Android tints it)
  icons/varys-<size>.png               the app launcher (16 … 1024): a rounded navy plate; at 32 px and under the figure
                                       is cropped closer so it still reads (setup copies them into hicolor; macOS: .icns)
  ../../../.claude-plugin/icon.png     the plugin's icon (512, full square)

Run it after changing the logo, and commit what it writes.
"""
from __future__ import annotations

import base64
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOGO = HERE / "ui" / "varys-icon.jpg"
NAVY = "#0E1728"  # the logo's own background
LAUNCHER = [16, 22, 24, 32, 48, 64, 128, 256, 512, 1024]
IM = shutil.which("magick") or shutil.which("convert")


def im(*args):
    subprocess.run([IM, *map(str, args)], check=True)


def main():
    if not IM:
        raise SystemExit("make_icons: needs ImageMagick (magick or convert)")
    t = Path(tempfile.mkdtemp(prefix="varys-icons-"))
    try:
        # the logo with its JPEG noise taken out of the background (a flat navy, so plates and padding match it)
        clean = t / "clean.png"
        im(LOGO, "-fuzz", "7%", "-fill", NAVY, "-opaque", NAVY, clean)
        # closer: the figure's box (358 × 342 at 77, 85) with a little room, for the smallest sizes
        close = t / "close.png"
        im(clean, "-crop", "420x420+46+46", "+repage", close)

        for s in (180, 192, 512):
            im(clean, "-filter", "Lanczos", "-resize", f"{s}x{s}", "-strip", HERE / f"varys-icon-{s}.png")
        # maskable: the whole figure within the centre circle of radius 40 % (it reaches 248 px from the centre at 512)
        im(clean, "-filter", "Lanczos", "-resize", "400x400", "-background", NAVY, "-gravity", "center", "-extent", "512x512",
           "-strip", HERE / "varys-icon-maskable-512.png")
        im(clean, "-strip", HERE.parents[2] / ".claude-plugin" / "icon.png")

        # the launcher set: a rounded navy plate, clear corners; macOS-like room around it at the big sizes
        (HERE / "icons").mkdir(exist_ok=True)
        for s in LAUNCHER:
            src = close if s <= 32 else clean
            pad = 0 if s <= 32 else round(s * 0.06)
            plate = s - 2 * pad
            r = round(plate * 0.22)
            body, mask = t / f"b{s}.png", t / f"m{s}.png"
            im(src, "-filter", "Lanczos", "-resize", f"{plate}x{plate}", body)
            im("-size", f"{plate}x{plate}", "xc:none", "-fill", "white", "-draw", f"roundrectangle 0,0 {plate - 1},{plate - 1} {r},{r}", mask)
            im(body, "-alpha", "set", mask, "-compose", "DstIn", "-composite", "-compose", "Over", "-background", "none", "-gravity", "center",
               "-extent", f"{s}x{s}", "-strip", HERE / "icons" / f"varys-{s}.png")
        im(HERE / "icons/varys-16.png", HERE / "icons/varys-32.png", HERE / "icons/varys-48.png", HERE / "varys-icon.ico")

        # the badge: where the logo is gold, white; elsewhere clear (the collar's inside and the smile stay open)
        mask = t / "badge-mask.png"
        im(clean, "-colorspace", "gray", "-level", "22%,48%", mask)
        im("-size", "512x512", "xc:white", mask, "-alpha", "off", "-compose", "CopyOpacity", "-composite", "-compose", "Over", "-background", "none", "-trim", "+repage",
           "-filter", "Lanczos", "-resize", "84x84", "-background", "none", "-gravity", "center", "-extent", "96x96", "-strip",
           HERE / "varys-badge-96.png")

        # the SVG: the 256 px rounded plate, embedded (one file, any size the browser wants)
        png = (HERE / "icons/varys-256.png").read_bytes()
        (HERE / "varys-icon.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">'
            '<title>Varys</title>'
            f'<image width="256" height="256" href="data:image/png;base64,{base64.b64encode(png).decode()}"/></svg>\n')
    finally:
        shutil.rmtree(t, ignore_errors=True)
    print("icons written")


if __name__ == "__main__":
    main()
