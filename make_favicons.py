#!/usr/bin/env python3
"""
make_favicons.py — Generate search-ready favicons from static/n_favicon.png.

    pip install pillow
    python3 make_favicons.py

WHY THIS USES n_favicon.png

The site now has a dedicated brand mark in static/n_favicon.png. Search engines
and browsers still need the asset re-exported into square favicon sizes and a
legacy .ico file, so this script uses that source and generates the files they
actually probe for.

It writes the derived favicon files while leaving the source artwork untouched.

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

SRC = os.path.join("static", "n_favicon.png")
PAD_RATIO = 0.04                # slight breathing room after trimming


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

    # ── Trim obvious empty margin ────────────────────────────────────────────
    # Works for both transparent art and flat-background images: build a mask
    # of pixels that differ from the corner pixel and take its bounding box.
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

    # Google/Bing resize whatever they fetch; shipping the common square sizes
    # avoids resampling surprises.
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
