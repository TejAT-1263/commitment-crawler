#!/usr/bin/env python3
"""
make_favicons.py — Generate search-ready favicons from static/favicon.png.

    pip install pillow
    python3 make_favicons.py

WHY THE CURRENT ONE LOOKS FAINT IN GOOGLE RESULTS

static/favicon.png is a 1000x1000 spider mark, but roughly a quarter of the
canvas is empty margin and the legs are thin strokes. Google renders favicons
at about 16x16 inside a circular mask. At that size:

  - the empty margin shrinks the mark to ~11px of actual artwork
  - the legs fall below one pixel wide and grey out into the background
  - the circular crop clips whatever does reach the edges

So the file is right; the framing is not. This script trims the dead margin so
the spider fills the frame, then exports the sizes Google and iOS expect.

It writes NEW files and never overwrites favicon.png, so the original stays
available if a size looks wrong.

OUTPUT
    static/favicon-48.png          48x48    Google minimum
    static/favicon-96.png          96x96
    static/favicon-192.png         192x192  Android home screen
    static/favicon-512.png         512x512  PWA / manifest
    static/apple-touch-icon.png    180x180  iOS, solid background (iOS does
                                            not composite transparency well)
    static/favicon.ico             multi-size ICO for legacy browsers
"""
import os
import sys

SRC = os.path.join("static", "favicon.png")
BRAND = (139, 74, 245)          # the mark's own purple
PAD_RATIO = 0.06                # breathing room after trimming, as % of side


def main() -> int:
    try:
        from PIL import Image, ImageChops
    except ImportError:
        print("Pillow is required:  pip install pillow")
        return 2

    if not os.path.exists(SRC):
        print(f"Not found: {SRC}")
        return 2

    im = Image.open(SRC).convert("RGBA")
    print(f"source: {im.size[0]}x{im.size[1]} {im.mode}")

    # ── Trim the dead margin ─────────────────────────────────────────────────
    # Works for both a transparent canvas and a flat white one: build a mask of
    # "pixels that differ from the corner pixel" and take its bounding box.
    alpha = im.getchannel("A")
    if alpha.getextrema()[0] < 255:            # genuinely transparent areas
        bbox = alpha.getbbox()
    else:                                       # opaque canvas — diff vs corner
        rgb = im.convert("RGB")
        bg = Image.new("RGB", rgb.size, rgb.getpixel((0, 0)))
        bbox = ImageChops.difference(rgb, bg).getbbox()

    if bbox:
        im = im.crop(bbox)
        print(f"trimmed to artwork: {im.size[0]}x{im.size[1]}")
    else:
        print("nothing to trim (image is uniform?) — continuing")

    # ── Square it with a small, even margin ──────────────────────────────────
    side = max(im.size)
    pad = int(side * PAD_RATIO)
    canvas = side + pad * 2
    square = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    square.paste(
        im,
        ((canvas - im.size[0]) // 2, (canvas - im.size[1]) // 2),
        im,
    )

    def save(size: int, name: str, background=None) -> None:
        out = square.resize((size, size), Image.LANCZOS)
        if background is not None:
            flat = Image.new("RGBA", out.size, background)
            flat.paste(out, (0, 0), out)
            out = flat.convert("RGB")
        path = os.path.join("static", name)
        out.save(path)
        print(f"wrote {path}  ({size}x{size})")

    # Google resizes whatever it fetches; supplying 48-multiple squares avoids
    # any resampling surprises. Transparent background so it sits on Google's
    # white card and on dark browser chrome alike.
    for s in (48, 96, 192, 512):
        save(s, f"favicon-{s}.png")

    # iOS ignores transparency and composites onto black — always give it a
    # solid background.
    save(180, "apple-touch-icon.png", background=(255, 255, 255, 255))

    # Legacy .ico for older browsers and some crawlers.
    ico = square.resize((256, 256), Image.LANCZOS)
    ico_path = os.path.join("static", "favicon.ico")
    ico.save(ico_path, sizes=[(16, 16), (32, 32), (48, 48), (64, 64)])
    print(f"wrote {ico_path}  (multi-size)")

    print("\nNext: python3 update_favicon_tags.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
