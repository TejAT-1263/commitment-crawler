#!/usr/bin/env python3
"""
generate_video.py — Commitment Crawler cinematic explainer video.
Updated branding: new logo (n_logo.png), #4f46e5 primary, cinematic grade.

Usage:  python3 generate_video.py
Output: commitment_crawler_explainer.mp4  (~1:30)
"""
import math
import random
import subprocess
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

# ── Output ────────────────────────────────────────────────────────────────────
W, H   = 1920, 1080
FPS    = 30
N_FADE = 24
OUTPUT = "commitment_crawler_explainer.mp4"

LOGO_PATH = "static/n_logo.png"

# ── Color tokens ──────────────────────────────────────────────────────────────
def hx(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))

BG        = hx("#05050f")
PRIMARY   = hx("#4f46e5")
PRIMARY_L = hx("#6366f1")
VIOLET    = hx("#7c3aed")
CYAN      = hx("#06b6d4")
EMERALD   = hx("#10b981")
MINT      = hx("#34d399")
AMBER     = hx("#f59e0b")
TEXT      = hx("#f8fafc")
TEXT2     = hx("#94a3b8")
TEXT3     = hx("#475569")
MOCK_BG   = hx("#0f0f1a")
MOCK_HDR  = hx("#1a1a2e")
CARD_BG   = hx("#0d0d1e")
DIM       = hx("#40405a")
MSG_TEXT  = hx("#c8c8e0")
VAL_TEXT  = hx("#b0b0c8")
NAME_COL  = hx("#e8e8f8")
RED_DOT   = hx("#ff5f57")
YLW_DOT   = hx("#febc2e")
GRN_DOT   = hx("#28c840")
BLACK     = (0, 0, 0)
GOOGLE_BL = hx("#4285f4")
GOOGLE_GR = hx("#34a853")
GOOGLE_AM = hx("#fbbc04")
GOOGLE_RD = hx("#ea4335")

GRAD      = [PRIMARY, VIOLET, CYAN]

# ── Font setup ────────────────────────────────────────────────────────────────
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
def eout(t):       return 1 - (1-t)**4
def at(f, s, e):   return c01((f - s) / max(1, e - s))
def ap(f, s, e):   return int(eo(at(f, s, e)) * 255)
def lerp(a, b, t): return a + (b - a) * t

def a_col(col, a: int):
    return tuple(int(v * a / 255) for v in col)

def blend_cols(c0, c1, t):
    return tuple(int(c0[i] + (c1[i] - c0[i]) * t) for i in range(3))

def blend(im_a, im_b, t):
    return Image.blend(im_a, im_b, c01(t))

BLACK_IMG = Image.new("RGB", (W, H), BLACK)

# ── Cinematic post-processing ─────────────────────────────────────────────────

def add_vignette(img: Image.Image, strength: float = 0.55) -> Image.Image:
    """Dark edge vignette — makes every frame feel cinematic."""
    vig = Image.new("L", (W, H), 255)
    dv  = ImageDraw.Draw(vig)
    steps = 80
    for i in range(steps):
        t   = i / steps
        val = int(255 * (1 - strength * (t ** 1.6)))
        rx  = int(W * 0.5 * (1 - t))
        ry  = int(H * 0.5 * (1 - t))
        dv.ellipse([W//2 - rx, H//2 - ry, W//2 + rx, H//2 + ry], fill=val)
    blurred = vig.filter(ImageFilter.GaussianBlur(radius=60))
    result  = img.copy().convert("RGB")
    dark    = Image.new("RGB", (W, H), BLACK)
    result  = Image.composite(result, dark, blurred)
    return result

def add_grain(img: Image.Image, amount: float = 0.018) -> Image.Image:
    """Subtle film grain — adds texture and depth."""
    arr   = np.array(img, dtype=np.float32)
    noise = np.random.normal(0, amount * 255, arr.shape).astype(np.float32)
    arr   = np.clip(arr + noise, 0, 255).astype(np.uint8)
    return Image.fromarray(arr)

def cinematic(img: Image.Image, grain: float = 0.015, vignette: float = 0.5) -> Image.Image:
    img = add_vignette(img, vignette)
    img = add_grain(img, grain)
    return img

# ── Background ────────────────────────────────────────────────────────────────

def make_bg(frame: int = 0, pulse: float = 0.0) -> Image.Image:
    """Deep space background with animated radial depth and subtle colour drift."""
    img = Image.new("RGB", (W, H), BG)
    d   = ImageDraw.Draw(img)
    # Primary glow — indigo
    for r in range(580, 0, -24):
        t   = 1 - r / 580
        bv  = int((8 + pulse * 6) * t ** 1.4)
        col = (
            BG[0] + bv,
            BG[1] + int(bv * 1.6),
            BG[2] + int(bv * 3.2),
        )
        d.ellipse([W//2 - r, H//2 - r, W//2 + r, H//2 + r], fill=col)
    # Subtle violet accent — offset
    vx, vy = int(W * 0.62), int(H * 0.38)
    for r in range(320, 0, -28):
        t   = 1 - r / 320
        bv  = int(5 * t ** 2)
        col = (BG[0] + bv, BG[1] + int(bv * 0.4), BG[2] + int(bv * 2.2))
        d.ellipse([vx - r, vy - r, vx + r, vy + r], fill=col)
    return img

# ── Logo ──────────────────────────────────────────────────────────────────────
_LOGO_CACHE = None

def get_logo() -> Image.Image:
    global _LOGO_CACHE
    if _LOGO_CACHE is None:
        _LOGO_CACHE = Image.open(LOGO_PATH).convert("RGBA")
    return _LOGO_CACHE

def paste_logo(img: Image.Image, height: int, cx: int, cy: int, alpha: int = 255) -> None:
    logo = get_logo()
    r    = height / logo.height
    nw   = int(logo.width * r)
    logo = logo.resize((nw, height), Image.LANCZOS)
    if alpha < 255:
        r_, g_, b_, a_ = logo.split()
        a_ = a_.point(lambda v: int(v * alpha / 255))
        logo = Image.merge("RGBA", (r_, g_, b_, a_))
    img.paste(logo, (cx - nw // 2, cy - height // 2), logo)

# ── Drawing helpers ───────────────────────────────────────────────────────────
CX     = W // 2
MARGIN = 200

def _tw(draw, text, font):
    bb = draw.textbbox((0, 0), text, font=font)
    return bb[2] - bb[0], bb[3] - bb[1]

def draw_gradient_text(img, text, x, y, font, colors=None, alpha=255):
    if colors is None:
        colors = GRAD
    d  = ImageDraw.Draw(img)
    bb = d.textbbox((0, 0), text, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    if tw <= 0:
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

def glow_rect(img, draw, x0, y0, x1, y1, rad, col, layers=8, a=255):
    """Draw a glowing rounded rect (for buttons, highlights)."""
    for i in range(layers, 0, -1):
        g   = i * 3
        ga  = int(a * 0.07 * (layers - i + 1) / layers)
        rr(draw, x0-g, y0-g//2, x1+g, y1+g//2, rad+g, col, a=ga)
    rr(draw, x0, y0, x1, y1, rad, col, a=a)

# ── Avatar helpers ────────────────────────────────────────────────────────────

def user_avatar(img, draw, x, y, size, col_a, col_b, initials, a=255):
    mid = blend_cols(col_a, col_b, 0.45)
    rad = max(8, size // 4)
    rr(draw, x, y, x+size, y+size, rad, mid, a=a)
    hi  = blend_cols(mid, TEXT, 0.28)
    rr(draw, x, y, x+size, y+size//2, rad, hi, a=int(a * 0.22))
    f   = F(int(size * 0.38), "bold")
    bb  = draw.textbbox((0, 0), initials, font=f)
    tw_, th_ = bb[2]-bb[0], bb[3]-bb[1]
    lt(draw, initials, x+(size-tw_)//2, y+(size-th_)//2-1, f, TEXT, a)

def bot_avatar(img, draw, x, y, size, a=255):
    rad = max(8, size // 4)
    # Use PRIMARY gradient for bot — matches new brand
    rr(draw, x, y, x+size, y+size, rad,
       blend_cols(PRIMARY, VIOLET, 0.5), a=a)
    # White checkmark
    s  = size * 0.22
    cx = x + size // 2
    cy = y + size // 2 + 1
    w_ = max(2, size // 10)
    pts = [
        (cx - s*0.9, cy),
        (cx - s*0.15, cy + s*0.85),
        (cx + s*1.0, cy - s*0.85),
    ]
    draw.line([pts[0], pts[1]], fill=a_col(TEXT, a), width=w_)
    draw.line([pts[1], pts[2]], fill=a_col(TEXT, a), width=w_)

# ── Slack Mockup ──────────────────────────────────────────────────────────────

def draw_mockup(img, x, y, w, card_progress, a=255):
    d      = ImageDraw.Draw(img)
    HDR_H  = 54
    PAD    = 22
    AV_SZ  = 44
    LINE_H = 27
    body_h = 500
    total_h = HDR_H + body_h

    # Shadow behind window
    shadow_img = Image.new("RGBA", (W, H), (0,0,0,0))
    sd = ImageDraw.Draw(shadow_img)
    for i in range(20, 0, -2):
        sd.rounded_rectangle([x-i, y-i//2, x+w+i, y+total_h+i//2],
                              radius=18+i,
                              fill=(0,0,0, int(a * 0.06 * (21-i)//20)))
    img.paste(Image.new("RGB",(W,H),BG), (0,0), shadow_img.split()[3])

    border = blend_cols(MOCK_HDR, TEXT, 0.10)
    rr(d, x, y, x+w, y+total_h, 16, MOCK_HDR, outline=border, ow=1, a=a)

    # Header
    rr(d, x, y, x+w, y+HDR_H, 16, MOCK_HDR, a=a)
    d.rectangle([x, y+HDR_H//2, x+w, y+HDR_H], fill=a_col(MOCK_HDR, a))
    dots = [RED_DOT, YLW_DOT, GRN_DOT]
    for i, dc in enumerate(dots):
        circle(d, x+20+i*22, y+HDR_H//2, 7, dc, a)
    lt(d, "# product-team", x+88, y+HDR_H//2-10, F(15,"semibold"),
       hx("#c0c0d8"), a)
    act_f = F(9,"extrabold")
    atw,_ = _tw(d,"ACTIVE",act_f)
    ax1,ax2 = x+w-atw-36, x+w-14
    ay1,ay2 = y+16, y+HDR_H-16
    rr(d, ax1, ay1, ax2, ay2, 6, blend_cols(BG,EMERALD,0.12),
       outline=blend_cols(BG,EMERALD,0.30), ow=1, a=a)
    lt(d,"ACTIVE",ax1+9,ay1+5,act_f,EMERALD,a)

    # Body
    body_y = y + HDR_H
    d.rectangle([x, body_y, x+w, y+total_h], fill=a_col(MOCK_BG, a))
    rr(d, x, y+total_h-14, x+w, y+total_h, 16, MOCK_BG, a=a)

    # Message 1
    m1y = body_y + PAD
    user_avatar(img, d, x+PAD, m1y, AV_SZ, PRIMARY, VIOLET, "AT", a)
    nx = x+PAD+AV_SZ+14
    lt(d, "Aiden T.",    nx, m1y,        F(15,"bold"),    NAME_COL, a)
    ntw,_ = _tw(d,"Aiden T.",F(15,"bold"))
    lt(d, "3:14 PM",     nx+ntw+8, m1y+2,  F(12,"regular"), DIM,      a)
    lt(d, "Hey @sarah — I'll send you the proposal draft and the revised budget by Friday 5 PM,",
       nx, m1y+LINE_H,   F(14,"regular"), MSG_TEXT, a)
    lt(d, "let me know if you need anything else before then.",
       nx, m1y+LINE_H+24, F(14,"regular"), MSG_TEXT, a)

    # Message 2 — bot
    m2y = m1y + AV_SZ + 40
    bot_avatar(img, d, x+PAD, m2y, AV_SZ, a)
    bx = x+PAD+AV_SZ+14
    lt(d, "Commitment Crawler", bx, m2y, F(15,"bold"), NAME_COL, a)
    cc_tw,_ = _tw(d,"Commitment Crawler",F(15,"bold"))
    lt(d, "APP", bx+cc_tw+9, m2y+1, F(10,"semibold"),
       blend_cols(DIM,PRIMARY_L,0.5), a)
    lt(d, "3:14 PM", bx+cc_tw+46, m2y+2, F(12,"regular"), DIM, a)

    # Pill
    pill_txt = "Only visible to you"
    ptw,pth  = _tw(d, pill_txt, F(11,"regular"))
    px = bx+cc_tw+46+_tw(d,"3:14 PM",F(12,"regular"))[0]+18
    py = m2y
    rr(d, px, py, px+ptw+18, py+pth+10, 6,
       blend_cols(MOCK_BG,TEXT,0.07),
       outline=blend_cols(MOCK_BG,TEXT,0.13), ow=1, a=a)
    lt(d, pill_txt, px+9, py+5, F(11,"regular"), TEXT3, a)

    # Commitment card
    card_a = int(c01((card_progress-0.0)/0.35) * a)
    if card_a > 0:
        card_x = bx
        card_y = m2y + LINE_H + 8
        card_w = w - PAD - AV_SZ - 14 - PAD
        card_h = 278

        # Card glow
        for gi in range(8,0,-2):
            rr(d, card_x-gi, card_y-gi//2, card_x+card_w+gi, card_y+card_h+gi//2,
               14+gi, PRIMARY, a=int(card_a * 0.04 * (9-gi)//8))

        ib = blend_cols(CARD_BG, PRIMARY, 0.35)
        rr(d, card_x, card_y, card_x+card_w, card_y+card_h, 12,
           CARD_BG, outline=ib, ow=2, a=card_a)
        rr(d, card_x, card_y+3, card_x+4, card_y+card_h-3, 2, PRIMARY, a=card_a)

        ix = card_x + 20
        iy = card_y + 18

        circle(d, ix+5, iy+7, 5, AMBER, card_a)
        lt(d, "COMMITMENT DETECTED", ix+16, iy, F(10,"extrabold"), AMBER, card_a)

        iy += 32
        lt(d, "Send proposal draft + revised budget to Sarah",
           ix, iy, F(17,"bold"), TEXT, card_a)

        iy += 34
        for label, val, vc in [
            ("Deadline",    "Friday, 6 Jun at 5:00 PM",  VAL_TEXT),
            ("Assigned to", "Sarah",                      VAL_TEXT),
            ("Urgency",     "High",                       AMBER),
        ]:
            lt(d, label, ix,      iy, F(13,"regular"), DIM,  card_a)
            lt(d, val,   ix+112,  iy, F(13,"medium"),  vc,   card_a)
            iy += 26

        iy += 6
        qbg  = blend_cols(CARD_BG, TEXT, 0.03)
        qbrd = blend_cols(CARD_BG, PRIMARY, 0.22)
        rr(d, ix, iy, card_x+card_w-16, iy+40, 6, qbg, a=card_a)
        rr(d, ix, iy, ix+3, iy+40, 2, qbrd, a=card_a)
        lt(d, '"I\'ll send you the proposal draft and revised budget by Friday 5 PM"',
           ix+10, iy+11, F(12,"regular"), DIM, card_a)

        iy += 54
        btn_a = int(c01((card_progress-0.6)/0.4) * card_a)
        if btn_a > 0:
            bf   = F(14,"bold")
            bc_txt = "Block Calendar"
            bc_tw,bc_th = _tw(d, bc_txt, bf)
            bc_w = bc_tw+44
            glow_rect(img, d, ix, iy, ix+bc_w, iy+bc_th+18, 8, PRIMARY, a=btn_a)
            lt(d, bc_txt, ix+22, iy+9, bf, TEXT, btn_a)

            dm_f   = F(14,"regular")
            dm_txt = "Dismiss"
            dm_tw,dm_th = _tw(d, dm_txt, dm_f)
            dm_x   = ix+bc_w+14
            dm_w   = dm_tw+38
            rr(d, dm_x, iy, dm_x+dm_w, iy+dm_th+18, 8,
               blend_cols(MOCK_BG,TEXT,0.06),
               outline=blend_cols(MOCK_BG,TEXT,0.18), ow=1, a=btn_a)
            lt(d, dm_txt, dm_x+19, iy+9, dm_f, TEXT3, btn_a)

            # Confidence badge
            conf_f   = F(11,"regular")
            conf_txt = "Commitment Crawler  ·  Confidence 91%"
            lt(d, conf_txt, ix, iy+bc_th+28, conf_f,
               blend_cols(DIM,PRIMARY_L,0.4), btn_a)

    # Footer note
    ft_a = int(c01(card_progress) * a * 0.40)
    if ft_a:
        ft_txt = "Only Aiden sees this. Sarah and everyone else in the channel see nothing."
        ft     = F(12,"regular")
        ftw,_  = _tw(d, ft_txt, ft)
        lt(d, ft_txt, x+(w-ftw)//2, y+total_h-26, ft, DIM, ft_a)

    return total_h

# ── Scene badge ───────────────────────────────────────────────────────────────

def scene_badge(img, draw, num, label, col, x=MARGIN, y=52, a=255):
    f   = F(15,"bold")
    txt = f"{num}  {label}"
    btw,bth = _tw(draw, txt, f)
    bg  = blend_cols(BG, col, 0.09)
    brd = blend_cols(BG, col, 0.22)
    rr(draw, x, y, x+btw+48, y+bth+20, 30, bg, outline=brd, ow=1, a=a)
    circle(draw, x+24, y+(bth+20)//2, 4, col, a)
    lt(draw, txt, x+36, y+10, f, blend_cols(BG,col,0.88), a)

# ── Scene 1: TITLE ────────────────────────────────────────────────────────────
def scene_title():
    for f in range(110):
        t    = f / 110
        pulse = math.sin(t * math.pi) * 0.5
        img  = make_bg(f, pulse)
        d    = ImageDraw.Draw(img)

        # Animated particle dots
        rng = random.Random(42)
        for _ in range(18):
            px = int(rng.random() * W)
            py = int(rng.random() * H)
            pa = int(c01(math.sin((f/110 + rng.random()) * math.pi)) * 55)
            pr = rng.randint(1, 3)
            col = [PRIMARY, VIOLET, CYAN, PRIMARY_L][int(rng.random()*4)]
            circle(d, px, py, pr, col, pa)

        # Logo fade in
        logo_a = ap(f, 0, 28)
        if logo_a:
            paste_logo(img, 160, CX, H//2 - 56, logo_a)

        # Tagline
        a1 = ap(f, 30, 52)
        ct(d, "AI accountability — built into Slack.", H//2 + 78,
           F(26,"regular"), TEXT2, a1)

        # Pill
        a2 = ap(f, 50, 70)
        if a2:
            pf   = F(15,"semibold")
            ptxt = "•   DETECT  ·  TRACK  ·  FOLLOW THROUGH"
            ptw,pth = _tw(d, ptxt, pf)
            px   = (W-ptw-48)//2
            py   = H//2 + 138
            rr(d, px, py, px+ptw+48, py+pth+20, 30,
               blend_cols(BG,PRIMARY,0.09),
               outline=blend_cols(BG,PRIMARY,0.20), ow=1, a=a2)
            lt(d, ptxt, px+24, py+10, pf, PRIMARY_L, a2)

        yield cinematic(img)

# ── Scene 2: PROBLEM ──────────────────────────────────────────────────────────
def scene_problem():
    msgs = [
        ("AT", PRIMARY, VIOLET,        "Aiden T.",   "I'll send the proposal draft to the client by Thursday."),
        ("PV", VIOLET,  hx("#a78bfa"), "Priya V.",   "Sure — I'll review the budget before our Friday standup."),
        ("RS", EMERALD, CYAN,          "Ravi S.",    "I'll loop in legal tomorrow morning, no worries."),
    ]
    for f in range(270):
        img = make_bg(f, 0.2)
        d   = ImageDraw.Draw(img)

        a0 = ap(f, 0, 18)
        ey = "— THE PROBLEM"
        ey_f = F(11,"bold")
        etw,_ = _tw(d, ey, ey_f)
        lt(d, ey, CX-etw//2, H//2-332, ey_f, PRIMARY_L, a0)

        a1  = ap(f, 12, 32)
        ct_grad(img, "Promises made in Slack.", H//2-302, F(60,"extrabold"), a1)
        a1b = ap(f, 22, 42)
        ct_grad(img, "Forgotten by Monday.", H//2-228, F(60,"extrabold"), a1b)

        gap = 110
        start_y = H//2 - 98

        for i, (ini, ca, cb, name, msg) in enumerate(msgs):
            sf  = 42 + i * 48
            a_c = ap(f, sf, sf+26)
            if not a_c:
                continue
            slide = int((1 - eo(at(f, sf, sf+26))) * 30)
            cy    = start_y + i * gap + slide
            cw    = W - MARGIN * 2

            # Card
            rr(d, MARGIN, cy, MARGIN+cw, cy+92, 14,
               blend_cols(BG, MOCK_BG, 0.78), a=a_c)
            rr(d, MARGIN, cy+8, MARGIN+4, cy+84, 2, ca, a=int(a_c*0.65))

            user_avatar(img, d, MARGIN+18, cy+(92-42)//2, 42, ca, cb, ini, a_c)
            nx = MARGIN+18+42+14
            lt(d, name, nx, cy+18, F(15,"bold"), NAME_COL, a_c)
            ntw,_ = _tw(d, name, F(15,"bold"))
            lt(d, "just now", nx+ntw+8, cy+20, F(11,"regular"), DIM, a_c)
            lt(d, msg, nx, cy+46, F(15,"regular"), MSG_TEXT, a_c)

        a_p = ap(f, 196, 218)
        ct(d, "...and half of them never happen.", H//2+228,
           F(34,"semibold"), TEXT2, a_p)

        yield cinematic(img)

# ── Scene 3: DETECTION ────────────────────────────────────────────────────────
def scene_detection():
    for f in range(320):
        img = make_bg(f, 0.3)
        d   = ImageDraw.Draw(img)

        a0 = ap(f, 0, 16)
        if a0:
            scene_badge(img, d, "01", "REAL-TIME DETECTION", PRIMARY, a=a0)

        a1  = ap(f, 14, 34)
        ct_grad(img, "Catches every commitment. Automatically.", H//2-380, F(48,"extrabold"), a1)
        a1b = ap(f, 24, 44)
        ct(d, "The moment you make a promise in Slack — it knows.", H//2-318,
           F(26,"regular"), TEXT2, a1b)

        a2  = ap(f, 52, 80)
        sl2 = int((1 - eo(at(f, 52, 80))) * 56)
        if a2:
            mw  = 1080
            mx  = (W-mw)//2
            my  = H//2 - 262 + sl2
            cp  = c01((f-148)/86)
            draw_mockup(img, mx, my, mw, cp, a2)

        yield cinematic(img)

# ── Scene 4: CALENDAR BLOCKING ────────────────────────────────────────────────
def scene_calendar():
    for f in range(270):
        img = make_bg(f, 0.25)
        d   = ImageDraw.Draw(img)

        a0 = ap(f, 0, 16)
        if a0:
            scene_badge(img, d, "02", "CALENDAR BLOCKING", EMERALD, a=a0)

        a1  = ap(f, 12, 32)
        ct_grad(img, "One tap. Calendar protected.", H//2-380, F(52,"extrabold"), a1)
        a1b = ap(f, 24, 44)
        ct(d, "No app switching. No manual event creation. It just works.",
           H//2-316, F(26,"regular"), TEXT2, a1b)

        half = (W - MARGIN*2)//2 - 28

        # Left: Slack card
        a2  = ap(f, 56, 82)
        sl2 = int((1 - eo(at(f, 56, 82))) * 38)
        if a2:
            lx, ly = MARGIN, H//2-228+sl2
            lh     = 310

            border = blend_cols(MOCK_HDR,TEXT,0.09)
            rr(d, lx, ly, lx+half, ly+lh, 14, MOCK_BG, outline=border, ow=1, a=a2)
            rr(d, lx, ly, lx+half, ly+46, 14, MOCK_HDR, a=a2)
            d.rectangle([lx, ly+23, lx+half, ly+46], fill=a_col(MOCK_HDR, a2))
            for i2, dc in enumerate([RED_DOT, YLW_DOT, GRN_DOT]):
                circle(d, lx+18+i2*20, ly+23, 6, dc, a2)
            lt(d, "DM from Commitment Crawler", lx+76, ly+14,
               F(13,"semibold"), hx("#c0c0d8"), a2)

            cx2, cy2 = lx+14, ly+60
            cw2, cch = half-28, 232

            for gi in range(6,0,-2):
                rr(d, cx2-gi, cy2-gi//2, cx2+cw2+gi, cy2+cch+gi//2,
                   14+gi, PRIMARY, a=int(a2*0.04*(7-gi)//6))

            ib = blend_cols(CARD_BG, PRIMARY, 0.35)
            rr(d, cx2, cy2, cx2+cw2, cy2+cch, 10, CARD_BG, outline=ib, ow=2, a=a2)
            rr(d, cx2, cy2+2, cx2+4, cy2+cch-2, 2, PRIMARY, a=a2)

            ix2, iy2 = cx2+16, cy2+14
            circle(d, ix2+5, iy2+7, 4, AMBER, a2)
            lt(d, "COMMITMENT DETECTED", ix2+14, iy2, F(9,"extrabold"), AMBER, a2)
            iy2 += 26
            lt(d, "Send proposal + budget to Sarah", ix2, iy2, F(14,"bold"), TEXT, a2)
            iy2 += 24
            for lbl, val in [("Deadline","Friday, 6 Jun 5:00 PM"),
                              ("Urgency","High"),("Assigned to","Sarah")]:
                lt(d, lbl,   ix2,    iy2, F(11,"regular"), DIM,      a2)
                lt(d, val,   ix2+92, iy2, F(11,"medium"),  VAL_TEXT, a2)
                iy2 += 22

            iy2 += 4
            a_btn = ap(f, 98, 122)
            if a_btn:
                btxt = "Block Calendar"
                bf   = F(13,"bold")
                bttw,btth = _tw(d, btxt, bf)
                bx1,by1   = ix2, iy2
                bx2,by2   = ix2+bttw+38, iy2+btth+18
                glow_rect(img, d, bx1, by1, bx2, by2, 7, PRIMARY, a=a_btn)
                lt(d, btxt, bx1+19, by1+9, bf, TEXT, a_btn)

                # Tap ripple
                tr = at(f, 130, 156)
                if tr > 0:
                    rr_r = int(tr * 56)
                    rr_a = int((1-tr) * 70)
                    if rr_r and rr_a:
                        circle(d, (bx1+bx2)//2, (by1+by2)//2, rr_r, PRIMARY, rr_a)

        # Arrow
        a3 = ap(f, 140, 160)
        if a3:
            ax, ay = CX, H//2 - 64
            d.line([(ax-28,ay),(ax+22,ay)], fill=a_col(PRIMARY_L,a3), width=3)
            d.polygon([(ax+34,ay),(ax+22,ay-10),(ax+22,ay+10)],
                      fill=a_col(PRIMARY_L,a3))

        # Right: Google Calendar
        a4  = ap(f, 158, 184)
        sl4 = int((1 - eo(at(f, 158, 184))) * 42)
        if a4:
            rx, ry = CX+34, H//2-228+sl4
            rw, rh = half, 310

            rr(d, rx, ry, rx+rw, ry+rh, 14,
               blend_cols(BG, hx("#0e1428"), 0.95), a=a4)
            rr(d, rx, ry, rx+rw, ry+48, 14, hx("#0a0e1e"), a=a4)
            d.rectangle([rx, ry+24, rx+rw, ry+48], fill=a_col(hx("#0a0e1e"),a4))

            # Google Calendar logo text
            lt(d, "Google ", rx+18, ry+14, F(14,"regular"), hx("#8090b8"), a4)
            gtw,_ = _tw(d, "Google ", F(14,"regular"))
            for gc, gc_col in [("C",GOOGLE_BL),("a",GOOGLE_RD),
                                ("l",GOOGLE_AM),("e",GOOGLE_GR)]:
                lt(d, gc, rx+18+gtw, ry+14, F(14,"bold"), gc_col, a4)
                gtw += _tw(d, gc, F(14,"bold"))[0]
            lt(d, "lendar", rx+18+gtw, ry+14, F(14,"regular"), hx("#8090b8"), a4)

            ev_a = ap(f, 186, 212)
            if ev_a:
                ev_x, ev_y = rx+16, ry+58
                ev_w, ev_h = rw-32, 226
                # Calendar event block — Google blue
                rr(d, ev_x, ev_y, ev_x+ev_w, ev_y+ev_h, 10,
                   hx("#1a73e8"), a=ev_a)
                lt(d, "[Commitment]",        ev_x+16, ev_y+14, F(11,"bold"),    TEXT, ev_a)
                lt(d, "Send proposal draft", ev_x+16, ev_y+36, F(17,"bold"),    TEXT, ev_a)
                lt(d, "+ revised budget",    ev_x+16, ev_y+62, F(17,"bold"),    TEXT, ev_a)
                lt(d, "Friday, June 6",      ev_x+16, ev_y+104,F(13,"regular"), TEXT, ev_a)
                lt(d, "4:30 – 5:00 PM",      ev_x+16, ev_y+126,F(13,"regular"), TEXT, ev_a)
                lt(d, "Aiden T.",            ev_x+16, ev_y+158,F(12,"regular"),
                   blend_cols(TEXT,hx("#4285f4"),0.3), ev_a)

            ck_a = ap(f, 214, 234)
            if ck_a:
                ck_f   = F(12,"bold")
                ck_txt = "✓  Added to calendar"
                ck_tw,_ = _tw(d, ck_txt, ck_f)
                lt(d, ck_txt, rx+rw-ck_tw-16, ry+14, ck_f, EMERALD, ck_a)

        yield cinematic(img)

# ── Scene 5: ACCOUNTABILITY ───────────────────────────────────────────────────
def scene_accountability():
    for f in range(270):
        img = make_bg(f, 0.2)
        d   = ImageDraw.Draw(img)

        a0 = ap(f, 0, 16)
        if a0:
            scene_badge(img, d, "03", "ACCOUNTABILITY", AMBER, a=a0)

        a1  = ap(f, 12, 32)
        ct_grad(img, "Missed a deadline? The bot checks in.", H//2-380, F(48,"extrabold"), a1)
        a1b = ap(f, 24, 44)
        ct(d, "Private. One tap to confirm or push to tomorrow.",
           H//2-316, F(26,"regular"), TEXT2, a1b)

        AV = 46
        a2  = ap(f, 54, 82)
        sl2 = int((1 - eo(at(f, 54, 82))) * 44)
        if a2:
            bx2, by2 = MARGIN, H//2-228+sl2
            bw2, bh2 = W-MARGIN*2, 224

            border = blend_cols(MOCK_BG,TEXT,0.08)
            rr(d, bx2, by2, bx2+bw2, by2+bh2, 14,
               blend_cols(BG,MOCK_BG,0.82), outline=border, ow=1, a=a2)
            rr(d, bx2, by2+8, bx2+4, by2+bh2-8, 2, AMBER, a=int(a2*0.7))

            mx2, my2 = bx2+20, by2+20
            bot_avatar(img, d, mx2, my2, AV, a2)
            bx3 = mx2+AV+16
            lt(d, "Commitment Crawler", bx3, my2, F(15,"bold"), NAME_COL, a2)
            cc_tw,_ = _tw(d,"Commitment Crawler",F(15,"bold"))
            lt(d, "just now", bx3+cc_tw+8, my2+2, F(12,"regular"), DIM, a2)

            oy = my2+30
            lt(d, "Hey — your commitment", bx3, oy, F(15,"regular"), TEXT2, a2)
            oy += 28
            lt(d, '"Send proposal draft + revised budget" was due at 5:00 PM.',
               bx3, oy, F(16,"bold"), TEXT, a2)
            oy += 32
            lt(d, "Did you get it done?", bx3, oy, F(15,"regular"), TEXT2, a2)

        a3 = ap(f, 128, 154)
        if a3:
            by3 = H//2+36
            bx3 = MARGIN+20+AV+16
            bf3 = F(16,"bold")

            b1_txt = "✅  Yes, done!"
            b1_tw,b1_th = _tw(d, b1_txt, bf3)
            b1_w = b1_tw+46
            glow_rect(img, d, bx3, by3, bx3+b1_w, by3+b1_th+18, 8, EMERALD, a=a3)
            lt(d, b1_txt, bx3+23, by3+9, bf3, hx("#052e16"), a3)

            b2_f   = F(16,"regular")
            b2_txt = "📅  Push to tomorrow"
            b2_tw,b2_th = _tw(d, b2_txt, b2_f)
            b2_x  = bx3+b1_w+16
            b2_w  = b2_tw+46
            rr(d, b2_x, by3, b2_x+b2_w, by3+b2_th+18, 8,
               blend_cols(BG,MOCK_BG,0.72),
               outline=blend_cols(BG,PRIMARY_L,0.38), ow=1, a=a3)
            lt(d, b2_txt, b2_x+23, by3+9, b2_f, TEXT, a3)

        a4 = ap(f, 200, 222)
        if a4:
            by4 = H//2+116
            rr(d, MARGIN, by4, W-MARGIN, by4+56, 10,
               blend_cols(BG,hx("#052e16"),0.92), a=a4)
            rt  = F(18,"bold")
            rtxt = "✅  Nice work — marked as complete."
            rtw,_ = _tw(d, rtxt, rt)
            lt(d, rtxt, (W-rtw)//2, by4+16, rt, EMERALD, a4)

        yield cinematic(img)

# ── Scene 6: INTEGRITY SCORE ──────────────────────────────────────────────────
def scene_integrity():
    items = [
        (EMERALD, "✅  Sent proposal draft + revised budget"),
        (EMERALD, "✅  Reviewed brief before Friday standup"),
        (EMERALD, "✅  Looped in legal as promised"),
        (EMERALD, "✅  Sent revised pricing deck"),
        (AMBER,   "⚠️   Prepare Q3 roadmap  (still open)"),
    ]
    for f in range(270):
        img = make_bg(f, 0.18)
        d   = ImageDraw.Draw(img)

        a0 = ap(f, 0, 16)
        if a0:
            scene_badge(img, d, "04", "WEEKLY INTEGRITY SCORE", CYAN, a=a0)

        a1  = ap(f, 12, 32)
        ct_grad(img, "Your personal scorecard. Every Sunday.", H//2-380, F(50,"extrabold"), a1)
        a1b = ap(f, 24, 44)
        ct(d, "Private. Automatic. Straight to your Slack DM.",
           H//2-316, F(26,"regular"), TEXT2, a1b)

        AV = 46
        a2  = ap(f, 54, 82)
        sl2 = int((1 - eo(at(f, 54, 82))) * 44)
        if a2:
            bx2, by2 = MARGIN, H//2-228+sl2
            bw2, bh2 = W-MARGIN*2, 360

            rr(d, bx2, by2, bx2+bw2, by2+bh2, 14,
               blend_cols(BG,MOCK_BG,0.82), a=a2)
            rr(d, bx2, by2+8, bx2+4, by2+bh2-8, 2, CYAN, a=int(a2*0.7))

            mx2, my2 = bx2+20, by2+20
            bot_avatar(img, d, mx2, my2, AV, a2)
            bx3 = mx2+AV+16
            lt(d, "Commitment Crawler", bx3, my2, F(15,"bold"), NAME_COL, a2)
            cc_tw,_ = _tw(d,"Commitment Crawler",F(15,"bold"))
            lt(d, "Sunday  ·  6:00 PM", bx3+cc_tw+8, my2+2, F(12,"regular"), DIM, a2)

            oy = my2+32
            lt(d, "📊  Your commitment integrity this week",
               bx3, oy, F(15,"regular"), TEXT2, a2)

            oy += 36
            sc_t = c01((f-92)/56)
            sc_v = int(eo(sc_t) * 83)
            sc_c = EMERALD if sc_v >= 80 else AMBER
            draw_gradient_text(img, f"Score: {sc_v}%", bx3, oy,
                               F(54,"extrabold"),
                               [sc_c, blend_cols(sc_c, CYAN, 0.45)], a2)
            oy += 74
            lt(d, "(5 of 6 commitments completed this week)",
               bx3, oy, F(14,"regular"), TEXT2, a2)

            oy += 30
            d.line([(bx2+26, oy), (bx2+bw2-26, oy)],
                   fill=a_col(DIM, int(a2*0.30)), width=1)

            oy += 16
            n_show = int(c01((f-142)/70) * len(items))
            for ic, txt in items[:n_show]:
                lt(d, txt, bx3, oy, F(14,"regular"), ic, a2)
                oy += 30

        yield cinematic(img)

# ── Scene 7: TEAM DASHBOARD ───────────────────────────────────────────────────
def scene_team():
    rows = [
        ("AT", PRIMARY,  VIOLET,       "Aiden T.",   1, 8, "89%",  EMERALD),
        ("PV", VIOLET,   hx("#a78bfa"),"Priya V.",   3, 5, "63%",  AMBER),
        ("MS", EMERALD,  CYAN,         "Meera S.",   0, 7, "100%", EMERALD),
        ("RS", CYAN,     hx("#06b6d4"),"Ravi S.",    2, 4, "67%",  AMBER),
    ]
    for f in range(270):
        img = make_bg(f, 0.15)
        d   = ImageDraw.Draw(img)

        a0 = ap(f, 0, 16)
        if a0:
            scene_badge(img, d, "05", "ADMIN DASHBOARD", VIOLET, a=a0)

        a1  = ap(f, 12, 32)
        ct_grad(img, "Full visibility across your team.", H//2-380, F(52,"extrabold"), a1)
        a1b = ap(f, 24, 44)
        ct(d, "Who committed. Who delivered. Who needs a nudge.",
           H//2-316, F(26,"regular"), TEXT2, a1b)

        AV = 36
        a2 = ap(f, 54, 80)
        if a2:
            tx, ty = MARGIN, H//2-218
            tw_val = W-MARGIN*2
            th     = 352

            rr(d, tx, ty, tx+tw_val, ty+th, 16,
               blend_cols(BG,MOCK_BG,0.82), a=a2)

            hdr_h = 54
            rr(d, tx, ty, tx+tw_val, ty+hdr_h, 16,
               blend_cols(BG,hx("#141c38"),0.92), a=a2)
            d.rectangle([tx, ty+hdr_h//2, tx+tw_val, ty+hdr_h],
                        fill=a_col(blend_cols(BG,hx("#141c38"),0.92), a2))

            col_xs = [tx+32, tx+370, tx+570, tx+756, tw_val+tx-250]
            for lbl, cx2 in zip(["Name","Open","Completed","Score this week","Trend"],col_xs):
                lt(d, lbl, cx2, ty+17, F(13,"bold"), TEXT3, a2)

            n_rows = int(c01((f-96)/72) * len(rows))
            row_h  = (th-hdr_h)//len(rows)

            for i, (ini, ca, cb, name, opn, done, score, sc) in enumerate(rows[:n_rows]):
                ry2 = ty+hdr_h+i*row_h
                if i % 2:
                    d.rectangle([tx, ry2, tx+tw_val, ry2+row_h],
                                fill=a_col(blend_cols(BG,hx("#121a32"),0.7), a2))
                mid_y = ry2+row_h//2
                user_avatar(img, d, tx+22, mid_y-AV//2, AV, ca, cb, ini, a2)
                lt(d, name, col_xs[0]+AV, mid_y-11, F(15,"bold"), hx("#aabee8"), a2)
                lt(d, str(opn), col_xs[1], mid_y-11, F(15,"bold"),
                   hx("#f87171") if opn else EMERALD, a2)
                lt(d, str(done), col_xs[2], mid_y-11, F(15,"regular"), EMERALD, a2)
                draw_gradient_text(img, score, col_xs[3], mid_y-17,
                                   F(22,"bold"),
                                   [sc, blend_cols(sc, CYAN, 0.38)], a2)
                pct = int(score.rstrip("%"))/100
                bx_, by_ = col_xs[4], mid_y-5
                bw_, bh_ = 166, 10
                rr(d, bx_, by_, bx_+bw_, by_+bh_, 5,
                   blend_cols(BG,TEXT3,0.28), a=a2)
                fw = int(pct*bw_)
                if fw:
                    rr(d, bx_, by_, bx_+fw, by_+bh_, 5, sc, a=a2)

        yield cinematic(img)

# ── Scene 8: PLANS ────────────────────────────────────────────────────────────
def scene_plans():
    plans = [
        {
            "name": "Free",
            "price": "₹0 / month",
            "sub":   "Try it — no card needed",
            "col": TEXT3, "col2": DIM,
            "feats": ["1 user", "10 commitments / mo", "Commitment detection"],
        },
        {
            "name": "Professional",
            "price": "$9 · ₹299 / user / mo",
            "sub":   "Up to 5 users",
            "col": PRIMARY_L, "col2": PRIMARY, "hi": True,
            "feats": ["Up to 5 users", "Calendar blocking",
                      "Accountability DMs", "Weekly integrity score"],
        },
        {
            "name": "Workspace",
            "price": "$7 · ₹249 / user / mo",
            "sub":   "Up to 20 users",
            "col": MINT, "col2": EMERALD,
            "feats": ["Up to 20 users", "All Professional features",
                      "Admin dashboard", "Team analytics"],
        },
    ]
    for f in range(240):
        img = make_bg(f, 0.1)
        d   = ImageDraw.Draw(img)

        a1  = ap(f, 0, 24)
        ct_grad(img, "Plans that grow with your team.", H//2-372, F(58,"extrabold"), a1)
        a1b = ap(f, 16, 38)
        ct(d, "₹299 / user / month — India pricing included.", H//2-294,
           F(26,"regular"), TEXT2, a1b)

        cw  = 460
        gap = 42
        tot = len(plans)*cw + (len(plans)-1)*gap
        sx  = (W-tot)//2

        for pi, p in enumerate(plans):
            delay = 40 + pi*30
            a_p   = ap(f, delay, delay+32)
            sl_p  = int((1-eo(at(f, delay, delay+32))) * 58)
            if not a_p:
                continue
            px = sx + pi*(cw+gap)
            py = H//2 - 190 + sl_p
            ph = 370

            if p.get("hi"):
                for gr in range(8,0,-1):
                    rr(d, px-gr, py-gr, px+cw+gr, py+ph+gr, 22+gr,
                       p["col2"], a=int(a_p*0.05*(9-gr)//8))

            rr(d, px, py, px+cw, py+ph, 18,
               blend_cols(BG,MOCK_BG,0.88), a=a_p)
            rr(d, px, py, px+cw, py+5, 3, p["col2"], a=a_p)

            lt(d, p["name"], px+28, py+22, F(24,"bold"), p["col"], a_p)
            draw_gradient_text(img, p["price"], px+28, py+60,
                               F(28,"extrabold"),
                               [p["col"], blend_cols(p["col"],CYAN,0.38)], a_p)
            lt(d, p["sub"], px+28, py+106, F(15,"regular"), TEXT3, a_p)

            d.line([(px+28, py+138), (px+cw-28, py+138)],
                   fill=a_col(blend_cols(BG,TEXT3,0.22), a_p), width=1)

            ft = c01((f-delay-18)/48)
            for fi, feat in enumerate(p["feats"][:int(ft*len(p["feats"]))]):
                lt(d, f"✓  {feat}", px+28, py+158+fi*34,
                   F(15,"regular"), EMERALD, a_p)

        yield cinematic(img)

# ── Scene 9: CTA ──────────────────────────────────────────────────────────────
def scene_cta():
    for f in range(180):
        t    = f / 180
        pulse = math.sin(t * math.pi * 1.5) * 0.7
        img  = make_bg(f, pulse)
        d    = ImageDraw.Draw(img)

        # Bright centre burst
        for r in range(480, 0, -28):
            bv  = int((12 + pulse*8) * (1-r/480)**1.8)
            col = (BG[0]+bv, BG[1]+int(bv*1.8), BG[2]+int(bv*4))
            d.ellipse([CX-r, H//2-r, CX+r, H//2+r], fill=col)

        a0 = ap(f, 0, 28)
        if a0:
            paste_logo(img, 148, CX, H//2-116, a0)

        a1 = ap(f, 22, 44)
        ct_grad(img, "/cc connect", H//2-20, F(108,"extrabold"), a1)

        a2 = ap(f, 38, 58)
        ct(d, "Start free — no credit card needed.",
           H//2+106, F(30,"regular"), TEXT2, a2)

        a3 = ap(f, 58, 78)
        if a3:
            url_f   = F(17,"medium")
            url_txt = "commitmentcrawler.com"
            utw,_   = _tw(d, url_txt, url_f)
            lt(d, url_txt, (W-utw)//2, H//2+158, url_f, TEXT3, a3)

        yield cinematic(img)

# ── Assembly ──────────────────────────────────────────────────────────────────
SCENE_FNS = [
    scene_title, scene_problem, scene_detection, scene_calendar,
    scene_accountability, scene_integrity, scene_team, scene_plans, scene_cta,
]

TOTAL_FRAMES = (
    110 + 270 + 320 + 270 + 270 + 270 + 270 + 240 + 180
    + (len(SCENE_FNS) + 1) * N_FADE
)

def all_frames():
    for fn in SCENE_FNS:
        gen   = fn()
        first = next(gen)
        for fi in range(N_FADE):
            yield blend(BLACK_IMG, first, eio((fi+1)/N_FADE))
        yield first
        last = first
        for frame in gen:
            yield frame
            last = frame
        for fi in range(N_FADE):
            yield blend(last, BLACK_IMG, eio((fi+1)/N_FADE))

def main():
    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{W}x{H}", "-pix_fmt", "rgb24", "-r", str(FPS),
        "-i", "pipe:0",
        "-vcodec", "libx264", "-pix_fmt", "yuv420p",
        "-crf", "16", "-preset", "slow",
        OUTPUT,
    ]
    proc  = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
    done  = 0
    bar_w = 28

    try:
        for frame in all_frames():
            proc.stdin.write(frame.tobytes())
            done += 1
            if done % FPS == 0:
                pct    = min(done * 100 // TOTAL_FRAMES, 100)
                filled = pct * bar_w // 100
                bar    = "█" * filled + "░" * (bar_w - filled)
                print(f"\r  [{bar}] {pct:3d}%  {done//FPS}s rendered",
                      end="", flush=True)
        proc.stdin.close()
        proc.wait()
        total_s = TOTAL_FRAMES // FPS
        print(f"\n\n✅  {OUTPUT}  (~{total_s}s · {W}×{H} · CRF16)\n")
    except BrokenPipeError:
        print("\n❌  ffmpeg exited early")
        proc.kill()
    except Exception as e:
        proc.kill()
        raise e

if __name__ == "__main__":
    main()
