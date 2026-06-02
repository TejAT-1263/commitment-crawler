#!/usr/bin/env python3
"""
generate_video.py — Commitment Crawler animated explainer video
Pixel-perfect match to the actual product UI (screenshot-verified).
Inter font · exact CSS tokens · real Slack mockup card design.

Usage:  python3 generate_video.py
Output: commitment_crawler_explainer.mp4  (~1:20)
"""
import math
import subprocess
from PIL import Image, ImageDraw, ImageFont

# ── Output ────────────────────────────────────────────────────────────────────
W, H   = 1920, 1080
FPS    = 30
N_FADE = 20
OUTPUT = "commitment_crawler_explainer.mp4"

LOGO_PATH      = "static/logo-act.png"
LOGO_ICON_PATH = "static/logo-icon.png"

# ── Exact CSS color tokens ────────────────────────────────────────────────────
def hx(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))

BG        = hx("#05050f")
PRIMARY   = hx("#6366f1")
PRIMARY_L = hx("#818cf8")
VIOLET    = hx("#8b5cf6")
CYAN      = hx("#06b6d4")
EMERALD   = hx("#10b981")
MINT      = hx("#34d399")
AMBER     = hx("#f59e0b")
TEXT      = hx("#f8fafc")
TEXT2     = hx("#94a3b8")
TEXT3     = hx("#475569")
MOCK_BG   = hx("#13132a")
MOCK_HDR  = hx("#0f0f20")
CARD_BG   = hx("#0d0d1e")
DIM       = hx("#40405a")
MSG_TEXT  = hx("#b8b8d0")
VAL_TEXT  = hx("#b0b0c8")
NAME_COL  = hx("#e0e0f0")
BOT_COL   = hx("#34d399")
RED_DOT   = hx("#ff5f57")
YLW_DOT   = hx("#febc2e")
GRN_DOT   = hx("#28c840")
BLACK     = (0, 0, 0)

# Gradient: indigo → violet → cyan  (.gradient-text from CSS)
GRAD = [PRIMARY_L, hx("#a78bfa"), hx("#22d3ee")]

# ── Inter font ────────────────────────────────────────────────────────────────
_FD = "/tmp/jakarta_fonts"
_FP = {
    "regular":   f"{_FD}/PlusJakartaSans-Regular.ttf",
    "medium":    f"{_FD}/PlusJakartaSans-Medium.ttf",
    "semibold":  f"{_FD}/PlusJakartaSans-SemiBold.ttf",
    "bold":      f"{_FD}/PlusJakartaSans-Bold.ttf",
    "extrabold": f"{_FD}/PlusJakartaSans-ExtraBold.ttf",
}
_FC: dict = {}

def F(size: int, weight: str = "regular") -> ImageFont.FreeTypeFont:
    k = (size, weight)
    if k not in _FC:
        _FC[k] = ImageFont.truetype(_FP[weight], size)
    return _FC[k]

# ── Math / easing ─────────────────────────────────────────────────────────────
def c01(v):        return max(0.0, min(1.0, v))
def eo(t):         return 1 - (1 - t) ** 3
def eio(t):        return 3*t*t - 2*t*t*t
def at(f, s, e):   return c01((f - s) / max(1, e - s))
def ap(f, s, e):   return int(eo(at(f, s, e)) * 255)
def lerp(a, b, t): return a + (b - a) * t

def a_col(col, a: int):
    return tuple(int(v * a / 255) for v in col)

def blend_cols(c0, c1, t):
    return tuple(int(c0[i] + (c1[i] - c0[i]) * t) for i in range(3))

def blend(im_a: Image.Image, im_b: Image.Image, t: float) -> Image.Image:
    return Image.blend(im_a, im_b, c01(t))

BLACK_IMG = Image.new("RGB", (W, H), BLACK)

# ── Assets ────────────────────────────────────────────────────────────────────
_LOGO_FULL = None
_LOGO_ICON = None

def logo_full(height: int) -> Image.Image:
    global _LOGO_FULL
    if _LOGO_FULL is None:
        _LOGO_FULL = Image.open(LOGO_PATH).convert("RGBA")
    r = height / _LOGO_FULL.height
    return _LOGO_FULL.resize((int(_LOGO_FULL.width * r), height), Image.LANCZOS)

def logo_icon(size: int) -> Image.Image:
    global _LOGO_ICON
    if _LOGO_ICON is None:
        _LOGO_ICON = Image.open(LOGO_ICON_PATH).convert("RGBA")
    return _LOGO_ICON.resize((size, size), Image.LANCZOS)

def paste_logo_full(img, height, cx, cy, alpha=255):
    logo   = logo_full(height)
    lw, lh = logo.size
    x, y   = cx - lw // 2, cy - lh // 2
    if alpha < 255:
        r, g, b, a_ch = logo.split()
        a_ch = a_ch.point(lambda v: int(v * alpha / 255))
        logo = Image.merge("RGBA", (r, g, b, a_ch))
    img.paste(logo, (x, y), logo)

# ── Drawing primitives ────────────────────────────────────────────────────────
CX = W // 2
MARGIN = 220

def make_bg() -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d   = ImageDraw.Draw(img)
    for r in range(540, 0, -27):
        bv  = int(8 * (1 - r / 540))
        col = (BG[0] + bv, BG[1] + bv * 2, BG[2] + bv * 3)
        d.ellipse([CX - r, H//2 - r, CX + r, H//2 + r], fill=col)
    return img

def _tw(draw, text, font):
    bb = draw.textbbox((0, 0), text, font=font)
    return bb[2] - bb[0], bb[3] - bb[1]

def draw_gradient_text(img, text, x, y, font, colors=None, alpha=255):
    if colors is None:
        colors = GRAD
    d  = ImageDraw.Draw(img)
    bb = d.textbbox((0, 0), text, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    if tw <= 0 or th <= 0:
        return
    grad = Image.new("RGB", (tw + 2, th + 2))
    gd   = ImageDraw.Draw(grad)
    n    = len(colors) - 1
    for xi in range(tw + 2):
        t_loc = xi / max(1, tw)
        si    = min(int(t_loc * n), n - 1)
        st    = t_loc * n - si
        c0, c1 = colors[si], colors[min(si + 1, n)]
        gd.line([(xi, 0), (xi, th + 2)], fill=blend_cols(c0, c1, st))
    mask = Image.new("L", (tw + 2, th + 2), 0)
    md   = ImageDraw.Draw(mask)
    md.text((-bb[0], -bb[1]), text, font=font, fill=int(alpha))
    img.paste(grad, (x, y), mask)

def ct_grad(img, text, y, font, alpha=255):
    d  = ImageDraw.Draw(img)
    bb = d.textbbox((0, 0), text, font=font)
    tw = bb[2] - bb[0]
    draw_gradient_text(img, text, (W - tw) // 2, y, font, alpha=alpha)

def ct(draw, text, y, font, col, a=255):
    bb = draw.textbbox((0, 0), text, font=font)
    tw = bb[2] - bb[0]
    draw.text(((W - tw) // 2, y), text, font=font, fill=a_col(col, a))

def lt(draw, text, x, y, font, col, a=255):
    draw.text((x, y), text, font=font, fill=a_col(col, a))

def rr(draw, x0, y0, x1, y1, rad, fill, outline=None, ow=1, a=255):
    draw.rounded_rectangle(
        [x0, y0, x1, y1], radius=rad,
        fill=a_col(fill, a),
        outline=a_col(outline, a) if outline else None,
        width=ow,
    )

def circle(draw, cx, cy, r, col, a=255):
    draw.ellipse([cx-r, cy-r, cx+r, cy+r], fill=a_col(col, a))

# ── Avatar helpers ────────────────────────────────────────────────────────────

def user_avatar(img, draw, x, y, size, col_a, col_b, initials, a=255):
    """Rounded-square gradient avatar — exactly as in the screenshot."""
    mid = blend_cols(col_a, col_b, 0.5)
    rad = max(6, size // 5)
    rr(draw, x, y, x + size, y + size, rad, mid, a=a)
    # Subtle inner gradient highlight (top-left lighter)
    hi  = blend_cols(mid, TEXT, 0.25)
    rr(draw, x, y, x + size, y + size // 2, rad, hi, a=int(a * 0.25))
    # Initials
    f   = F(int(size * 0.40), "bold")
    bb  = draw.textbbox((0, 0), initials, font=f)
    tw_, th_ = bb[2] - bb[0], bb[3] - bb[1]
    lt(draw, initials, x + (size - tw_) // 2, y + (size - th_) // 2 - 1, f, TEXT, a)

def bot_avatar(img, draw, x, y, size, a=255):
    """Green rounded-square with white checkmark — exact bot avatar from screenshot."""
    rad = max(6, size // 5)
    rr(draw, x, y, x + size, y + size, rad, blend_cols(hx("#059669"), EMERALD, 0.5), a=a)
    # White checkmark drawn as two lines
    s  = size * 0.22
    cx = x + size // 2
    cy = y + size // 2 + 1
    w_ = max(2, size // 10)
    pts = [
        (cx - s * 0.9, cy),
        (cx - s * 0.15, cy + s * 0.85),
        (cx + s * 1.0,  cy - s * 0.85),
    ]
    draw.line([pts[0], pts[1]], fill=a_col(TEXT, a), width=w_)
    draw.line([pts[1], pts[2]], fill=a_col(TEXT, a), width=w_)

# ── Slack Mockup — pixel-perfect match to screenshot ─────────────────────────

def draw_mockup(img: Image.Image, x: int, y: int, w: int, card_progress: float, a: int = 255):
    """
    Draw the complete Slack mockup window.
    card_progress: 0.0 = commitment card hidden, 1.0 = fully visible with buttons.
    Returns total height drawn.
    """
    d = ImageDraw.Draw(img)

    HDR_H  = 52
    PAD    = 20
    AV_SZ  = 44
    LINE_H = 26    # body line height

    # ── Window outer shell ──────────────────────────────────────────────────
    # Total height: hdr + body. Body content calculated below.
    body_h = 490
    total_h = HDR_H + body_h

    # Outer border (rgba(255,255,255,.09) ≈ very faint)
    border_col = blend_cols(MOCK_HDR, TEXT, 0.09)
    rr(d, x, y, x + w, y + total_h, 14, MOCK_HDR, outline=border_col, ow=1, a=a)

    # ── Header bar ──────────────────────────────────────────────────────────
    rr(d, x, y, x + w, y + HDR_H, 14, MOCK_HDR, a=a)
    d.rectangle([x, y + HDR_H // 2, x + w, y + HDR_H], fill=a_col(MOCK_HDR, a))

    # Traffic lights (exact pixel positions from screenshot)
    dots = [RED_DOT, YLW_DOT, GRN_DOT]
    for i, dc in enumerate(dots):
        circle(d, x + 22 + i * 22, y + HDR_H // 2, 7, dc, a)

    # Channel: "# product-team"
    ch_f = F(15, "semibold")
    lt(d, "# product-team", x + 92, y + HDR_H // 2 - 9, ch_f, hx("#c0c0d8"), a)

    # ACTIVE badge (from screenshot — says "ACTIVE" not "LIVE")
    act_f   = F(9, "extrabold")
    act_txt = "ACTIVE"
    atw, _  = _tw(d, act_txt, act_f)
    ax1 = x + w - atw - 36
    ax2 = x + w - 16
    ay1 = y + 14
    ay2 = y + HDR_H - 14
    rr(d, ax1, ay1, ax2, ay2, 5, blend_cols(BG, EMERALD, 0.12),
       outline=blend_cols(BG, EMERALD, 0.28), ow=1, a=a)
    lt(d, act_txt, ax1 + 8, ay1 + 5, act_f, EMERALD, a)

    # ── Body background ──────────────────────────────────────────────────────
    body_y = y + HDR_H
    d.rectangle([x, body_y, x + w, y + total_h], fill=a_col(MOCK_BG, a))
    rr(d, x, y + total_h - 12, x + w, y + total_h, 14, MOCK_BG, a=a)

    # ── Message 1: Aiden Kim ──────────────────────────────────────────────────
    m1y = body_y + PAD
    user_avatar(img, d, x + PAD, m1y, AV_SZ, PRIMARY, VIOLET, "AK", a)

    # Name row
    nx = x + PAD + AV_SZ + 12
    lt(d, "Aiden Kim", nx, m1y, F(15, "bold"), NAME_COL, a)
    name1_tw, _ = _tw(d, "Aiden Kim", F(15, "bold"))
    lt(d, "3:06 PM", nx + name1_tw + 8, m1y + 2, F(12, "regular"), DIM, a)

    # Message text (2 lines)
    lt(d, "Hey @sarah I'll send you the proposal draft and revised budget by Friday 5 PM,",
       nx, m1y + LINE_H, F(14, "regular"), MSG_TEXT, a)
    lt(d, "let me know if you need anything else before then",
       nx, m1y + LINE_H + 22, F(14, "regular"), MSG_TEXT, a)

    # ── Message 2: Commitment Crawler (bot) ───────────────────────────────────
    m2y = m1y + AV_SZ + 36
    bot_avatar(img, d, x + PAD, m2y, AV_SZ, a)

    bx = x + PAD + AV_SZ + 12
    lt(d, "Commitment Crawler", bx, m2y, F(15, "bold"), NAME_COL, a)
    cc_tw, _ = _tw(d, "Commitment Crawler", F(15, "bold"))
    lt(d, "3:06 PM", bx + cc_tw + 8, m2y + 2, F(12, "regular"), DIM, a)

    # "Only visible to you" pill  (exact from screenshot)
    pill_f   = F(11, "regular")
    pill_txt = "Only visible to you"
    ptw, pth = _tw(d, pill_txt, pill_f)
    pill_x   = bx + cc_tw + _tw(d, "3:06 PM", F(12, "regular"))[0] + 24
    pill_y   = m2y - 1
    rr(d, pill_x, pill_y, pill_x + ptw + 18, pill_y + pth + 10, 6,
       blend_cols(MOCK_BG, TEXT, 0.08),
       outline=blend_cols(MOCK_BG, TEXT, 0.14), ow=1, a=a)
    lt(d, pill_txt, pill_x + 9, pill_y + 5, pill_f, TEXT3, a)

    # ── Commitment card ───────────────────────────────────────────────────────
    card_a = int(c01((card_progress - 0.0) / 0.35) * a)
    if card_a > 0:
        card_x = bx
        card_y = m2y + LINE_H + 6
        card_w = w - PAD - AV_SZ - 12 - PAD
        card_h = 272

        # Card bg (#0d0d1e) with indigo border (rgba(99,102,241,.32))
        ib     = blend_cols(CARD_BG, PRIMARY, 0.32)
        rr(d, card_x, card_y, card_x + card_w, card_y + card_h, 10,
           CARD_BG, outline=ib, ow=2, a=card_a)

        # Left accent stripe (indigo)
        rr(d, card_x, card_y + 2, card_x + 4, card_y + card_h - 2,
           2, PRIMARY, a=card_a)

        inner_x = card_x + 18
        iy      = card_y + 16

        # "COMMITMENT DETECTED" row
        circle(d, inner_x + 5, iy + 7, 5, AMBER, card_a)
        lt(d, "COMMITMENT DETECTED", inner_x + 16, iy,
           F(10, "extrabold"), AMBER, card_a)

        iy += 30
        # Task title
        lt(d, "Send proposal draft + revised budget to Sarah",
           inner_x, iy, F(17, "bold"), TEXT, card_a)

        iy += 32
        # Details
        lbl_f = F(13, "regular")
        val_f = F(13, "medium")
        lbl_w = 108

        for label, val, vc in [
            ("Deadline",    "Friday, May 23 at 5:00 PM", VAL_TEXT),
            ("Assigned to", "Sarah",                      VAL_TEXT),
            ("Urgency",     "High",                       AMBER),
        ]:
            lt(d, label, inner_x,           iy, lbl_f, DIM, card_a)
            lt(d, val,   inner_x + lbl_w,   iy, val_f, vc,  card_a)
            iy += 24

        iy += 6
        # Quote box
        quote_bg  = blend_cols(CARD_BG, TEXT, 0.03)
        quote_brd = blend_cols(CARD_BG, PRIMARY, 0.25)
        rr(d, inner_x, iy, card_x + card_w - 14, iy + 38, 6, quote_bg, a=card_a)
        rr(d, inner_x, iy, inner_x + 3, iy + 38, 2, quote_brd, a=card_a)
        lt(d, '"I\'ll send you the proposal draft and revised budget by Friday 5 PM"',
           inner_x + 10, iy + 10, F(12, "regular"), DIM, card_a)

        iy += 50
        # Buttons (only when card_progress > 0.6)
        btn_a = int(c01((card_progress - 0.6) / 0.4) * card_a)
        if btn_a > 0:
            # Block Calendar — indigo solid
            bc_f   = F(14, "bold")
            bc_txt = "Block Calendar"
            bc_tw, bc_th = _tw(d, bc_txt, bc_f)
            bc_w   = bc_tw + 40
            rr(d, inner_x, iy, inner_x + bc_w, iy + bc_th + 18, 7, PRIMARY, a=btn_a)
            lt(d, bc_txt, inner_x + 20, iy + 9, bc_f, TEXT, btn_a)

            # Dismiss — glass
            dm_f   = F(14, "regular")
            dm_txt = "Dismiss"
            dm_tw, dm_th = _tw(d, dm_txt, dm_f)
            dm_x   = inner_x + bc_w + 12
            dm_w   = dm_tw + 36
            rr(d, dm_x, iy, dm_x + dm_w, iy + dm_th + 18, 7,
               blend_cols(MOCK_BG, TEXT, 0.06),
               outline=blend_cols(MOCK_BG, TEXT, 0.16), ow=1, a=btn_a)
            lt(d, dm_txt, dm_x + 18, iy + 9, dm_f, TEXT3, btn_a)

    # ── Footer ────────────────────────────────────────────────────────────────
    footer_a = int(c01(card_progress) * a * 0.45)
    if footer_a > 0:
        foot_txt = "Only Aiden sees this. Sarah and everyone else in the channel see nothing at all."
        ft       = F(12, "regular")
        ftw, _   = _tw(d, foot_txt, ft)
        lt(d, foot_txt, x + (w - ftw) // 2, y + total_h - 28, ft, DIM, footer_a)

    return total_h

# ── Scene badge helper ────────────────────────────────────────────────────────

def scene_badge(img, draw, num: str, label: str, col, x=MARGIN, y=54, a=255):
    bf  = F(16, "bold")
    txt = f"{num}  {label}"
    btw, bth = _tw(draw, txt, bf)
    bg  = blend_cols(BG, col, 0.09)
    brd = blend_cols(BG, col, 0.22)
    rr(draw, x, y, x + btw + 44, y + bth + 18, 30, bg, outline=brd, ow=1, a=a)
    circle(draw, x + 22, y + (bth + 18) // 2, 4, col, a)
    lt(draw, txt, x + 34, y + 9, bf, blend_cols(BG, col, 0.85), a)

# ── Scene 1: TITLE ────────────────────────────────────────────────────────────
def scene_title():
    for f in range(100):
        img = make_bg()
        d   = ImageDraw.Draw(img)

        # Radial glow pulses with the logo
        gt = c01(f / 40)
        for r in range(400, 0, -32):
            bv  = int(gt * 10 * (1 - r / 400))
            col = (BG[0] + bv, BG[1] + bv*2, BG[2] + bv*4)
            d.ellipse([CX - r, H//2 - r, CX + r, H//2 + r], fill=col)

        a0 = ap(f, 0, 24)
        if a0:
            paste_logo_full(img, 210, CX, H // 2 - 62, a0)

        a1 = ap(f, 26, 48)
        ct(d, "AI that lives in Slack and holds your team accountable — automatically.",
           H // 2 + 82, F(26, "regular"), TEXT2, a1)

        # Pill
        a2 = ap(f, 48, 66)
        if a2:
            pill_f  = F(16, "semibold")
            pill_t  = "•  FIND.  TRACK.  FOLLOW THROUGH."
            ptw, pth = _tw(d, pill_t, pill_f)
            px = (W - ptw - 44) // 2
            py = H // 2 + 138
            rr(d, px, py, px + ptw + 44, py + pth + 18, 30,
               blend_cols(BG, PRIMARY, 0.08),
               outline=blend_cols(BG, PRIMARY, 0.18), ow=1, a=a2)
            lt(d, pill_t, px + 22, py + 9, pill_f, PRIMARY_L, a2)

        yield img

# ── Scene 2: PROBLEM ──────────────────────────────────────────────────────────
def scene_problem():
    msgs = [
        ("AK", PRIMARY, VIOLET,  "Aiden Kim",  "I'll send the proposal draft to the client by Thursday."),
        ("PV", VIOLET,  hx("#a78bfa"), "Priya V.",   "Sure — I'll review the budget before our Friday standup."),
        ("RS", EMERALD, CYAN,    "Ravi S.",    "I'll loop in legal tomorrow morning, no worries."),
    ]
    for f in range(260):
        img = make_bg()
        d   = ImageDraw.Draw(img)

        a0 = ap(f, 0, 16)
        ey_f = F(11, "bold")
        ey   = "— THE PROBLEM"
        etw, _ = _tw(d, ey, ey_f)
        if a0:
            d.line([(CX - etw//2 - 26, H//2 - 318), (CX - etw//2 - 8, H//2 - 318)],
                   fill=a_col(PRIMARY_L, a0), width=2)
        lt(d, ey, CX - etw // 2, H // 2 - 328, ey_f, PRIMARY_L, a0)

        a1  = ap(f, 10, 30)
        ct_grad(img, "Your team keeps making promises.", H // 2 - 296, F(58, "extrabold"), a1)
        a1b = ap(f, 20, 40)
        ct_grad(img, "They forget.", H // 2 - 226, F(58, "extrabold"), a1b)

        card_h, gap = 90, 108
        start_y     = H // 2 - 108
        AV = 42

        for i, (ini, ca, cb, name, msg) in enumerate(msgs):
            sf  = 40 + i * 46
            a_c = ap(f, sf, sf + 24)
            if not a_c:
                continue
            slide = int((1 - eo(at(f, sf, sf + 24))) * 28)
            cy    = start_y + i * gap + slide
            cw    = W - MARGIN * 2

            # Card
            rr(d, MARGIN, cy, MARGIN + cw, cy + card_h, 14,
               blend_cols(BG, MOCK_BG, 0.75), a=a_c)
            # Subtle left colour stripe
            rr(d, MARGIN, cy + 6, MARGIN + 4, cy + card_h - 6, 2, ca, a=int(a_c * 0.6))

            user_avatar(img, d, MARGIN + 18, cy + (card_h - AV) // 2, AV, ca, cb, ini, a_c)

            nx = MARGIN + 18 + AV + 14
            # Name
            lt(d, name, nx, cy + 16, F(15, "bold"), NAME_COL, a_c)
            ntw, _ = _tw(d, name, F(15, "bold"))
            lt(d, "just now", nx + ntw + 8, cy + 18, F(11, "regular"), DIM, a_c)
            # Message
            lt(d, msg, nx, cy + 44, F(15, "regular"), MSG_TEXT, a_c)

        a_p = ap(f, 188, 210)
        ct(d, "...and half of them never happen.", H // 2 + 214,
           F(36, "semibold"), TEXT2, a_p)

        yield img

# ── Scene 3: DETECTION ────────────────────────────────────────────────────────
def scene_detection():
    for f in range(310):
        img = make_bg()
        d   = ImageDraw.Draw(img)

        a0 = ap(f, 0, 15)
        if a0:
            scene_badge(img, d, "01", "DETECTION", PRIMARY, a=a0)

        a1  = ap(f, 12, 32)
        ct_grad(img, "Spots every commitment automatically.", H // 2 - 380, F(50, "extrabold"), a1)
        a1b = ap(f, 22, 42)
        ct(d, "The moment you make a promise in Slack — it knows.",
           H // 2 - 318, F(26, "regular"), TEXT2, a1b)

        # Full Slack mockup window — 1100px wide, centred
        a2  = ap(f, 48, 76)
        sl2 = int((1 - eo(at(f, 48, 76))) * 52)
        if a2:
            mock_w  = 1100
            mock_x  = (W - mock_w) // 2
            mock_y  = H // 2 - 270 + sl2
            card_p  = c01((f - 140) / 80)   # card reveals after window appears
            draw_mockup(img, mock_x, mock_y, mock_w, card_p, a2)

        yield img

# ── Scene 4: CALENDAR BLOCKING ────────────────────────────────────────────────
def scene_calendar():
    for f in range(260):
        img = make_bg()
        d   = ImageDraw.Draw(img)

        a0 = ap(f, 0, 15)
        if a0:
            scene_badge(img, d, "02", "CALENDAR BLOCKING", EMERALD, a=a0)

        a1  = ap(f, 10, 30)
        ct_grad(img, "One tap. Your calendar is protected.", H // 2 - 380, F(50, "extrabold"), a1)
        a1b = ap(f, 22, 42)
        ct(d, "No app switching. No copy-paste. No manual calendar creation.",
           H // 2 - 318, F(26, "regular"), TEXT2, a1b)

        half = (W - MARGIN * 2) // 2 - 24

        # Left: DM card
        a2  = ap(f, 52, 78)
        sl2 = int((1 - eo(at(f, 52, 78))) * 36)
        if a2:
            lx, ly = MARGIN, H // 2 - 230 + sl2
            lh     = 310

            rr(d, lx, ly, lx + half, ly + lh, 14, MOCK_BG, a=a2)
            border_col = blend_cols(MOCK_BG, TEXT, 0.09)
            rr(d, lx, ly, lx + half, ly + lh, 14, MOCK_BG, outline=border_col, ow=1, a=a2)

            # Mini header
            rr(d, lx, ly, lx + half, ly + 44, 14, MOCK_HDR, a=a2)
            d.rectangle([lx, ly + 22, lx + half, ly + 44], fill=a_col(MOCK_HDR, a2))
            for i, dc in enumerate([RED_DOT, YLW_DOT, GRN_DOT]):
                circle(d, lx + 18 + i * 18, ly + 22, 6, dc, a2)
            lt(d, "DM from Commitment Crawler", lx + 76, ly + 14,
               F(12, "semibold"), hx("#c0c0d8"), a2)

            # Card inside
            cx2, cy2 = lx + 14, ly + 58
            cw2, cch = half - 28, 234

            ib = blend_cols(CARD_BG, PRIMARY, 0.32)
            rr(d, cx2, cy2, cx2 + cw2, cy2 + cch, 10, CARD_BG, outline=ib, ow=2, a=a2)
            rr(d, cx2, cy2 + 2, cx2 + 4, cy2 + cch - 2, 2, PRIMARY, a=a2)

            ix = cx2 + 16
            iy = cy2 + 14
            circle(d, ix + 5, iy + 7, 4, AMBER, a2)
            lt(d, "COMMITMENT DETECTED", ix + 14, iy, F(9, "extrabold"), AMBER, a2)
            iy += 26
            lt(d, "Send proposal draft + budget", ix, iy, F(14, "bold"), TEXT, a2)
            iy += 24
            lt(d, "Deadline",    ix,       iy, F(11, "regular"), DIM,      a2)
            lt(d, "Friday, May 23 at 5:00 PM", ix + 88, iy, F(11, "medium"), VAL_TEXT, a2)
            iy += 20
            lt(d, "Assigned to", ix,       iy, F(11, "regular"), DIM,      a2)
            lt(d, "Sarah",       ix + 88,  iy, F(11, "medium"),  VAL_TEXT, a2)
            iy += 20
            lt(d, "Urgency",     ix,       iy, F(11, "regular"), DIM,      a2)
            lt(d, "High",        ix + 88,  iy, F(11, "bold"),    AMBER,    a2)
            iy += 26

            # Highlight "Block Calendar" button
            a_btn = ap(f, 92, 116)
            if a_btn:
                btxt = "Block Calendar"
                bf   = F(13, "bold")
                bttw, btth = _tw(d, btxt, bf)
                bx1, by1   = ix, iy
                bx2, by2   = ix + bttw + 36, iy + btth + 16
                # Glow
                for gr in range(16, 0, -3):
                    rr(d, bx1 - gr//2, by1 - gr//4, bx2 + gr//2, by2 + gr//4,
                       8, PRIMARY, a=int(a_btn * 0.06 * (17 - gr) // 17))
                rr(d, bx1, by1, bx2, by2, 7, PRIMARY, a=a_btn)
                lt(d, btxt, bx1 + 18, by1 + 8, bf, TEXT, a_btn)

                # Tap ripple
                tr = at(f, 126, 148)
                if tr > 0:
                    rr_rad = int(tr * 52)
                    rr_a   = int((1 - tr) * 65)
                    if rr_rad and rr_a:
                        circle(d, (bx1 + bx2) // 2, (by1 + by2) // 2, rr_rad, PRIMARY, rr_a)

        # Arrow
        a3 = ap(f, 136, 154)
        if a3:
            ax, ay = CX, H // 2 - 68
            d.line([(ax - 22, ay), (ax + 18, ay)], fill=a_col(PRIMARY_L, a3), width=2)
            d.polygon([(ax + 28, ay), (ax + 18, ay - 9), (ax + 18, ay + 9)],
                      fill=a_col(PRIMARY_L, a3))

        # Right: Google Calendar event
        a4  = ap(f, 152, 178)
        sl4 = int((1 - eo(at(f, 152, 178))) * 40)
        if a4:
            rx = CX + 30
            ry = H // 2 - 230 + sl4
            rw = half
            rh = 310

            rr(d, rx, ry, rx + rw, ry + rh, 14, blend_cols(BG, hx("#161d40"), 0.9), a=a4)
            rr(d, rx, ry, rx + rw, ry + 44, 14, hx("#0e1428"), a=a4)
            d.rectangle([rx, ry + 22, rx + rw, ry + 44], fill=a_col(hx("#0e1428"), a4))
            lt(d, "Google Calendar", rx + 18, ry + 14, F(13, "semibold"), hx("#8090c0"), a4)

            ev_a = ap(f, 180, 206)
            if ev_a:
                ev_x, ev_y = rx + 16, ry + 56
                ev_w, ev_h = rw - 32, 218
                rr(d, ev_x, ev_y, ev_x + ev_w, ev_y + ev_h, 10, hx("#3a7beb"), a=ev_a)
                lt(d, "[Commitment]",          ev_x + 16, ev_y + 14, F(11, "bold"),    TEXT, ev_a)
                lt(d, "Send proposal draft",   ev_x + 16, ev_y + 36, F(18, "bold"),    TEXT, ev_a)
                lt(d, "+ revised budget",      ev_x + 16, ev_y + 62, F(18, "bold"),    TEXT, ev_a)
                lt(d, "Friday, May 23",        ev_x + 16, ev_y + 102, F(13, "regular"), TEXT, ev_a)
                lt(d, "4:30 PM – 5:00 PM",    ev_x + 16, ev_y + 124, F(13, "regular"), TEXT, ev_a)

            ck_a = ap(f, 208, 228)
            if ck_a:
                ck_f   = F(12, "bold")
                ck_txt = "✓  Added"
                ck_tw, _ = _tw(d, ck_txt, ck_f)
                lt(d, ck_txt, rx + rw - ck_tw - 16, ry + 14, ck_f, EMERALD, ck_a)

        yield img

# ── Scene 5: ACCOUNTABILITY ───────────────────────────────────────────────────
def scene_accountability():
    for f in range(260):
        img = make_bg()
        d   = ImageDraw.Draw(img)

        a0 = ap(f, 0, 15)
        if a0:
            scene_badge(img, d, "03", "ACCOUNTABILITY", AMBER, a=a0)

        a1  = ap(f, 10, 30)
        ct_grad(img, "Miss a deadline? The bot checks in.", H // 2 - 380, F(50, "extrabold"), a1)
        a1b = ap(f, 22, 42)
        ct(d, "Private. No pressure. One tap to confirm or reschedule.",
           H // 2 - 318, F(26, "regular"), TEXT2, a1b)

        AV = 44
        # Follow-up DM card (bot message style)
        a2  = ap(f, 52, 80)
        sl2 = int((1 - eo(at(f, 52, 80))) * 42)
        if a2:
            bx2 = MARGIN
            by2 = H // 2 - 228 + sl2
            bw2 = W - MARGIN * 2
            bh2 = 220

            rr(d, bx2, by2, bx2 + bw2, by2 + bh2, 14,
               blend_cols(BG, MOCK_BG, 0.8), a=a2)
            # Amber left stripe
            rr(d, bx2, by2 + 6, bx2 + 4, by2 + bh2 - 6, 2, AMBER, a=int(a2 * 0.7))

            mx = bx2 + 18
            my = by2 + 18

            bot_avatar(img, d, mx, my, AV, a2)
            bx3 = mx + AV + 14
            lt(d, "Commitment Crawler", bx3, my, F(15, "bold"), NAME_COL, a2)
            cc3_tw, _ = _tw(d, "Commitment Crawler", F(15, "bold"))
            lt(d, "just now", bx3 + cc3_tw + 8, my + 2, F(12, "regular"), DIM, a2)

            oy = my + 28
            lt(d, "Hey — your commitment", bx3, oy, F(15, "regular"), TEXT2, a2)
            oy += 26
            lt(d, '"Send proposal draft + revised budget" was due at 5:00 PM.',
               bx3, oy, F(16, "bold"), TEXT, a2)
            oy += 30
            lt(d, "Did you get it done?", bx3, oy, F(15, "regular"), TEXT2, a2)

        # Buttons
        a3 = ap(f, 124, 150)
        if a3:
            by3 = H // 2 + 30
            bx3 = MARGIN + 18 + AV + 14
            bf3 = F(16, "bold")

            b1_txt = "✅  Yes, done!"
            b1_tw, b1_th = _tw(d, b1_txt, bf3)
            b1_w  = b1_tw + 44
            rr(d, bx3, by3, bx3 + b1_w, by3 + b1_th + 18, 8, EMERALD, a=a3)
            lt(d, b1_txt, bx3 + 22, by3 + 9, bf3, hx("#052e16"), a3)

            b2_f   = F(16, "regular")
            b2_txt = "📅  Push to tomorrow"
            b2_tw, b2_th = _tw(d, b2_txt, b2_f)
            b2_x   = bx3 + b1_w + 14
            b2_w   = b2_tw + 44
            rr(d, b2_x, by3, b2_x + b2_w, by3 + b2_th + 18, 8,
               blend_cols(BG, MOCK_BG, 0.7),
               outline=blend_cols(BG, PRIMARY_L, 0.35), ow=1, a=a3)
            lt(d, b2_txt, b2_x + 22, by3 + 9, b2_f, TEXT, a3)

        # Success response
        a4 = ap(f, 194, 216)
        if a4:
            by4 = H // 2 + 106
            ry4_h = 52
            rr(d, MARGIN, by4, W - MARGIN, by4 + ry4_h, 10,
               blend_cols(BG, hx("#052e16"), 0.9), a=a4)
            resp_f   = F(18, "bold")
            resp_txt = "✅  Nice work — marked as complete."
            resp_tw, _ = _tw(d, resp_txt, resp_f)
            lt(d, resp_txt, (W - resp_tw) // 2, by4 + 14, resp_f, EMERALD, a4)

        yield img

# ── Scene 6: INTEGRITY SCORE ──────────────────────────────────────────────────
def scene_integrity():
    items = [
        (EMERALD, "✅  Sent proposal draft + revised budget to Sarah"),
        (EMERALD, "✅  Reviewed the brief before Friday standup"),
        (EMERALD, "✅  Looped in legal"),
        (EMERALD, "✅  Sent revised pricing deck"),
        (AMBER,   "⚠️   Prepare Q3 roadmap  (still open — due Tuesday)"),
    ]
    for f in range(260):
        img = make_bg()
        d   = ImageDraw.Draw(img)

        a0 = ap(f, 0, 15)
        if a0:
            scene_badge(img, d, "04", "WEEKLY INTEGRITY SCORE", CYAN, a=a0)

        a1  = ap(f, 10, 30)
        ct_grad(img, "Every Sunday — your personal scorecard.", H // 2 - 380, F(50, "extrabold"), a1)
        a1b = ap(f, 22, 42)
        ct(d, "Private. Automatic. Straight to your Slack DM.",
           H // 2 - 318, F(26, "regular"), TEXT2, a1b)

        AV = 44
        a2  = ap(f, 52, 80)
        sl2 = int((1 - eo(at(f, 52, 80))) * 42)
        if a2:
            bx2 = MARGIN
            by2 = H // 2 - 228 + sl2
            bw2 = W - MARGIN * 2
            bh2 = 348

            rr(d, bx2, by2, bx2 + bw2, by2 + bh2, 14,
               blend_cols(BG, MOCK_BG, 0.8), a=a2)
            rr(d, bx2, by2 + 6, bx2 + 4, by2 + bh2 - 6, 2, CYAN, a=int(a2 * 0.7))

            mx = bx2 + 18
            my = by2 + 18
            bot_avatar(img, d, mx, my, AV, a2)

            bx3 = mx + AV + 14
            lt(d, "Commitment Crawler", bx3, my, F(15, "bold"), NAME_COL, a2)
            cc3_tw, _ = _tw(d, "Commitment Crawler", F(15, "bold"))
            lt(d, "Sunday • 6:00 PM", bx3 + cc3_tw + 8, my + 2, F(12, "regular"), DIM, a2)

            oy = my + 30
            lt(d, "📊  Your commitment integrity this week",
               bx3, oy, F(15, "regular"), TEXT2, a2)

            # Score animates up
            oy += 32
            sc_t = c01((f - 90) / 52)
            sc_v = int(eo(sc_t) * 83)
            sc_c = EMERALD if sc_v >= 80 else AMBER
            draw_gradient_text(img, f"Score: {sc_v}%", bx3, oy,
                               F(52, "extrabold"),
                               [sc_c, blend_cols(sc_c, CYAN, 0.45)], a2)

            oy += 70
            lt(d, "(5 of 6 commitments completed this week)",
               bx3, oy, F(14, "regular"), TEXT2, a2)

            # Divider
            oy += 28
            d.line([(bx2 + 24, oy), (bx2 + bw2 - 24, oy)],
                   fill=a_col(DIM, int(a2 * 0.35)), width=1)

            # Items reveal
            oy += 14
            n_show = int(c01((f - 138) / 66) * len(items))
            for ic, txt in items[:n_show]:
                lt(d, txt, bx3, oy, F(14, "regular"), ic, a2)
                oy += 28

        yield img

# ── Scene 7: TEAM VIEW ────────────────────────────────────────────────────────
def scene_team():
    rows = [
        ("AK", PRIMARY,  VIOLET,       "Aiden Kim",  1, 8, "89%",  EMERALD),
        ("PV", VIOLET,   hx("#a78bfa"), "Priya V.",   3, 5, "63%",  AMBER),
        ("MS", EMERALD,  CYAN,         "Meera S.",   0, 7, "100%", EMERALD),
        ("RS", CYAN,     hx("#06b6d4"), "Ravi S.",    2, 4, "67%",  AMBER),
    ]
    for f in range(260):
        img = make_bg()
        d   = ImageDraw.Draw(img)

        a0 = ap(f, 0, 15)
        if a0:
            scene_badge(img, d, "05", "TEAM VISIBILITY", VIOLET, a=a0)

        a1  = ap(f, 10, 30)
        ct_grad(img, "Full visibility across your team.", H // 2 - 380, F(50, "extrabold"), a1)
        a1b = ap(f, 22, 42)
        ct(d, "Admin dashboard: who committed, who delivered, who needs a nudge.",
           H // 2 - 318, F(26, "regular"), TEXT2, a1b)

        AV = 36
        a2 = ap(f, 52, 78)
        if a2:
            tx, ty = MARGIN, H // 2 - 220
            tw_val = W - MARGIN * 2
            th     = 344

            rr(d, tx, ty, tx + tw_val, ty + th, 16,
               blend_cols(BG, MOCK_BG, 0.8), a=a2)

            # Header row
            hdr_h = 52
            rr(d, tx, ty, tx + tw_val, ty + hdr_h, 16,
               blend_cols(BG, hx("#141c38"), 0.9), a=a2)
            d.rectangle([tx, ty + hdr_h // 2, tx + tw_val, ty + hdr_h],
                        fill=a_col(blend_cols(BG, hx("#141c38"), 0.9), a2))

            col_xs = [tx + 30, tx + 370, tx + 570, tx + 750, tw_val + tx - 240]
            for lbl, cx2 in zip(["Name", "Open", "Completed", "Score this week", "Trend"], col_xs):
                lt(d, lbl, cx2, ty + 16, F(13, "bold"), TEXT3, a2)

            n_rows = int(c01((f - 92) / 70) * len(rows))
            row_h  = (th - hdr_h) // len(rows)

            for i, (ini, ca, cb, name, opn, done, score, sc) in enumerate(rows[:n_rows]):
                ry2 = ty + hdr_h + i * row_h
                if i % 2:
                    d.rectangle([tx, ry2, tx + tw_val, ry2 + row_h],
                                fill=a_col(blend_cols(BG, hx("#121a32"), 0.7), a2))

                mid_y = ry2 + row_h // 2
                user_avatar(img, d, tx + 20, mid_y - AV // 2, AV, ca, cb, ini, a2)

                lt(d, name, col_xs[0] + AV - 2, mid_y - 11, F(15, "bold"),
                   hx("#aabbee"), a2)

                lt(d, str(opn), col_xs[1], mid_y - 11, F(15, "bold"),
                   hx("#f87171") if opn else EMERALD, a2)
                lt(d, str(done), col_xs[2], mid_y - 11, F(15, "regular"), EMERALD, a2)

                draw_gradient_text(img, score, col_xs[3], mid_y - 16,
                                   F(22, "bold"),
                                   [sc, blend_cols(sc, CYAN, 0.35)], a2)

                # Trend bar (simple inline bar)
                trend_pct = int(score.rstrip("%")) / 100
                bar_x, bar_y = col_xs[4], mid_y - 5
                bar_w, bar_h = 160, 10
                rr(d, bar_x, bar_y, bar_x + bar_w, bar_y + bar_h, 5,
                   blend_cols(BG, TEXT3, 0.3), a=a2)
                fill_w = int(trend_pct * bar_w)
                if fill_w:
                    rr(d, bar_x, bar_y, bar_x + fill_w, bar_y + bar_h, 5, sc, a=a2)

        yield img

# ── Scene 8: PLANS ────────────────────────────────────────────────────────────
def scene_plans():
    plans = [
        {
            "name": "Sandbox",  "price": "Free",
            "sub": "Try it out — no card needed",
            "col": TEXT3, "col2": DIM,
            "feats": ["1 user", "10 commitments / mo", "Commitment tracking"],
        },
        {
            "name": "Professional", "price": "$9 / user / mo",
            "sub": "Everything you need, solo",
            "col": PRIMARY_L, "col2": PRIMARY, "hi": True,
            "feats": ["1 user", "Unlimited commitments", "Calendar blocking",
                      "Accountability DMs", "Weekly integrity score"],
        },
        {
            "name": "Workspace", "price": "$49 / mo",
            "sub": "Full team, flat rate",
            "col": MINT, "col2": EMERALD,
            "feats": ["Up to 20 users", "Unlimited commitments", "Calendar blocking",
                      "Accountability DMs", "Weekly scores", "Admin dashboard"],
        },
    ]
    for f in range(230):
        img = make_bg()
        d   = ImageDraw.Draw(img)

        a1  = ap(f, 0, 22)
        ct_grad(img, "Three plans. One bot.", H // 2 - 372, F(60, "extrabold"), a1)
        a1b = ap(f, 14, 36)
        ct(d, "Start free. Upgrade when you're ready.", H // 2 - 296, F(28, "regular"), TEXT2, a1b)

        cw  = 472
        gap = 38
        tot = len(plans) * cw + (len(plans) - 1) * gap
        sx  = (W - tot) // 2

        for pi, p in enumerate(plans):
            delay = 38 + pi * 28
            a_p   = ap(f, delay, delay + 30)
            sl_p  = int((1 - eo(at(f, delay, delay + 30))) * 54)
            if not a_p:
                continue

            px = sx + pi * (cw + gap)
            py = H // 2 - 186 + sl_p
            ph = 374

            if p.get("hi"):
                for gr in range(6, 0, -1):
                    rr(d, px - gr, py - gr, px + cw + gr, py + ph + gr, 22 + gr,
                       p["col2"], a=int(a_p * 0.06 * (7 - gr)))

            rr(d, px, py, px + cw, py + ph, 16,
               blend_cols(BG, MOCK_BG, 0.85), a=a_p)

            # Top colour bar
            rr(d, px, py, px + cw, py + 5, 3, p["col2"], a=a_p)

            lt(d, p["name"], px + 26, py + 22, F(26, "bold"), p["col"],  a_p)
            draw_gradient_text(img, p["price"], px + 26, py + 62,
                               F(36, "extrabold"),
                               [p["col"], blend_cols(p["col"], CYAN, 0.35)], a_p)
            lt(d, p["sub"],  px + 26, py + 114, F(17, "regular"), TEXT3, a_p)

            d.line([(px + 26, py + 144), (px + cw - 26, py + 144)],
                   fill=a_col(blend_cols(BG, TEXT3, 0.25), a_p), width=1)

            feats_t = c01((f - delay - 16) / 46)
            n_feat  = int(feats_t * len(p["feats"]))
            for fi, feat in enumerate(p["feats"][:n_feat]):
                lt(d, f"✓  {feat}", px + 26, py + 160 + fi * 32,
                   F(15, "regular"), EMERALD, a_p)

        yield img

# ── Scene 9: CTA ──────────────────────────────────────────────────────────────
def scene_cta():
    for f in range(170):
        img = make_bg()
        d   = ImageDraw.Draw(img)

        # Deep radial glow
        gt = c01(f / 38)
        for r in range(460, 0, -32):
            bv  = int(gt * 10 * (1 - r / 460))
            col = (BG[0] + bv, BG[1] + bv*2, BG[2] + bv*5)
            d.ellipse([CX - r, H//2 - r, CX + r, H//2 + r], fill=col)

        a0 = ap(f, 0, 24)
        if a0:
            paste_logo_full(img, 148, CX, H // 2 - 126, a0)

        a1 = ap(f, 18, 38)
        ct_grad(img, "/cc connect", H // 2 - 32, F(110, "extrabold"), a1)

        a2 = ap(f, 34, 54)
        ct(d, "to get started — free, no credit card needed.",
           H // 2 + 102, F(30, "regular"), TEXT2, a2)

        a3 = ap(f, 56, 74)
        ct(d, "commitmentcrawler.com", H // 2 + 156, F(18, "medium"), TEXT3, a3)

        yield img

# ── Assembly + encode ─────────────────────────────────────────────────────────
SCENE_FNS = [
    scene_title, scene_problem, scene_detection, scene_calendar,
    scene_accountability, scene_integrity, scene_team, scene_plans, scene_cta,
]

TOTAL_FRAMES = (
    100 + 260 + 310 + 260 + 260 + 260 + 260 + 230 + 170
    + (len(SCENE_FNS) + 1) * N_FADE
)


def all_frames():
    for fn in SCENE_FNS:
        gen   = fn()
        first = next(gen)

        for fi in range(N_FADE):
            yield blend(BLACK_IMG, first, eio((fi + 1) / N_FADE))

        yield first
        last = first
        for frame in gen:
            yield frame
            last = frame

        for fi in range(N_FADE):
            yield blend(last, BLACK_IMG, eio((fi + 1) / N_FADE))


def main():
    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{W}x{H}", "-pix_fmt", "rgb24", "-r", str(FPS),
        "-i", "pipe:0",
        "-vcodec", "libx264", "-pix_fmt", "yuv420p",
        "-crf", "18", "-preset", "fast",
        OUTPUT,
    ]
    proc  = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
    done  = 0
    bar_w = 24

    try:
        for frame in all_frames():
            proc.stdin.write(frame.tobytes())
            done += 1
            if done % FPS == 0:
                pct    = min(done * 100 // TOTAL_FRAMES, 100)
                filled = pct * bar_w // 100
                bar    = "█" * filled + "░" * (bar_w - filled)
                print(f"\r  [{bar}] {pct:3d}%  {done//FPS}s rendered", end="", flush=True)

        proc.stdin.close()
        proc.wait()
        total_s = TOTAL_FRAMES // FPS
        print(f"\n\n✅  {OUTPUT}  (~{total_s}s / {TOTAL_FRAMES} frames)\n")

    except BrokenPipeError:
        print("\n❌  ffmpeg exited early")
        proc.kill()
    except Exception as e:
        proc.kill()
        raise e


if __name__ == "__main__":
    main()
