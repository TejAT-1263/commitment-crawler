#!/usr/bin/env python3
"""
generate_demo_video.py — Commitment Crawler realistic screen recording demo.

Simulates a real screen recording of the full product flow:
  1. Landing page  → sign up
  2. Dashboard     → Add to Slack
  3. Slack OAuth   → bot installed
  4. Slack         → type commitment
  5. Bot card      → connect calendar prompt
  6. Google OAuth  → calendar connected
  7. Commitment card with Block Calendar
  8. Google Calendar event created
  9. End card

Usage:  python3 generate_demo_video.py
Output: commitment_crawler_demo.mp4
"""
import math, subprocess, random
from PIL import Image, ImageDraw, ImageFont, ImageFilter
import numpy as np

W, H   = 1920, 1080
FPS    = 30
OUTPUT = "commitment_crawler_demo.mp4"

_FD = "/tmp/jakarta_fonts"
_FP = {
    "regular":   f"{_FD}/PlusJakartaSans-Regular.ttf",
    "medium":    f"{_FD}/PlusJakartaSans-Medium.ttf",
    "semibold":  f"{_FD}/PlusJakartaSans-SemiBold.ttf",
    "bold":      f"{_FD}/PlusJakartaSans-Bold.ttf",
    "extrabold": f"{_FD}/PlusJakartaSans-ExtraBold.ttf",
}
_FC = {}
def F(sz, w="regular"):
    k=(sz,w)
    if k not in _FC: _FC[k]=ImageFont.truetype(_FP[w],sz)
    return _FC[k]

def hx(h):
    h=h.lstrip("#")
    return tuple(int(h[i:i+2],16) for i in (0,2,4))

# ── Colors ────────────────────────────────────────────────────────────────────
WHITE      = (255,255,255)
BLACK      = (0,0,0)
SITE_BG    = hx("#ffffff")
SITE_DARK  = hx("#0f172a")
PRIMARY    = hx("#4f46e5")
PRIMARY_L  = hx("#6366f1")
VIOLET     = hx("#7c3aed")
CYAN       = hx("#06b6d4")
EMERALD    = hx("#10b981")
AMBER      = hx("#f59e0b")
SLATE_50   = hx("#f8fafc")
SLATE_100  = hx("#f1f5f9")
SLATE_200  = hx("#e2e8f0")
SLATE_400  = hx("#94a3b8")
SLATE_500  = hx("#64748b")
SLATE_700  = hx("#334155")
SLATE_900  = hx("#0f172a")
SLACK_BG   = hx("#1a1d21")
SLACK_SIDE = hx("#1a1d21")
SLACK_CHAN = hx("#f8f8f8")
SLACK_MSG  = hx("#1d1c1d")
GOOGLE_BL  = hx("#4285f4")
GOOGLE_GR  = hx("#34a853")
GOOGLE_AM  = hx("#fbbc04")
GOOGLE_RD  = hx("#ea4335")
GCAL_BL    = hx("#1a73e8")
MAC_BAR    = hx("#e8e8e8")
MAC_WIN    = hx("#f5f5f5")
RED_DOT    = hx("#ff5f57")
YLW_DOT    = hx("#febc2e")
GRN_DOT    = hx("#28c840")

_LOGO = None
def get_logo():
    global _LOGO
    if _LOGO is None: _LOGO=Image.open("static/n_logo.png").convert("RGBA")
    return _LOGO

def paste_logo(img, height, cx, cy, alpha=255):
    logo = get_logo()
    r    = height/logo.height
    nw   = int(logo.width*r)
    logo = logo.resize((nw,height),Image.LANCZOS)
    if alpha < 255:
        r_,g_,b_,a_ = logo.split()
        a_ = a_.point(lambda v: int(v*alpha/255))
        logo = Image.merge("RGBA",(r_,g_,b_,a_))
    img.paste(logo,(cx-nw//2, cy-height//2), logo)

# ── Math ──────────────────────────────────────────────────────────────────────
def c01(v):      return max(0.,min(1.,v))
def eo(t):       return 1-(1-t)**3
def eio(t):      return 3*t*t-2*t*t*t
def at(f,s,e):   return c01((f-s)/max(1,e-s))
def ap(f,s,e):   return int(eo(at(f,s,e))*255)
def lerp(a,b,t): return a+(b-a)*t

def lerp_pt(p1,p2,t):
    return (int(lerp(p1[0],p2[0],t)), int(lerp(p1[1],p2[1],t)))

def ease_pt(p1,p2,t):
    return lerp_pt(p1,p2,eio(c01(t)))

def blend_cols(c0,c1,t):
    return tuple(int(c0[i]+(c1[i]-c0[i])*t) for i in range(3))

def a_col(col,a):
    return tuple(int(v*a/255) for v in col)

BLACK_IMG = Image.new("RGB",(W,H),BLACK)

# ── Post-processing ───────────────────────────────────────────────────────────
def add_vignette(img, strength=0.45):
    vig = Image.new("L",(W,H),255)
    dv  = ImageDraw.Draw(vig)
    for i in range(60):
        t  = i/60
        v  = int(255*(1-strength*(t**1.5)))
        rx = int(W*0.5*(1-t))
        ry = int(H*0.5*(1-t))
        dv.ellipse([W//2-rx,H//2-ry,W//2+rx,H//2+ry],fill=v)
    blurred = vig.filter(ImageFilter.GaussianBlur(50))
    dark    = Image.new("RGB",(W,H),BLACK)
    return Image.composite(img.convert("RGB"),dark,blurred)

def add_grain(img, amount=0.012):
    arr   = np.array(img,dtype=np.float32)
    noise = np.random.normal(0,amount*255,arr.shape).astype(np.float32)
    return Image.fromarray(np.clip(arr+noise,0,255).astype(np.uint8))

def post(img): return add_grain(add_vignette(img))

def blend(a,b,t): return Image.blend(a.convert("RGB"),b.convert("RGB"),c01(t))

# ── Drawing helpers ───────────────────────────────────────────────────────────
def _tw(d,text,font):
    bb=d.textbbox((0,0),text,font=font); return bb[2]-bb[0],bb[3]-bb[1]

def rr(d,x0,y0,x1,y1,rad,fill,outline=None,ow=1,a=255):
    d.rounded_rectangle([x0,y0,x1,y1],radius=rad,
                         fill=a_col(fill,a),
                         outline=a_col(outline,a) if outline else None,
                         width=ow)

def lt(d,text,x,y,font,col,a=255):
    d.text((x,y),text,font=font,fill=a_col(col,a))

def ct(d,text,y,font,col,a=255):
    bb=d.textbbox((0,0),text,font=font); tw=bb[2]-bb[0]
    d.text(((W-tw)//2,y),text,font=font,fill=a_col(col,a))

def circle(d,cx,cy,r,col,a=255):
    d.ellipse([cx-r,cy-r,cx+r,cy+r],fill=a_col(col,a))

def shadow_rect(img,d,x0,y0,x1,y1,rad,col,layers=10):
    for i in range(layers,0,-1):
        g  = i*2
        ga = int(255*0.06*(layers-i+1)/layers)
        rr(d,x0-g,y0-g//2,x1+g,y1+g//2,rad+g,BLACK,a=ga)
    rr(d,x0,y0,x1,y1,rad,col)

# ── Mac window chrome ─────────────────────────────────────────────────────────
def mac_window(img, x, y, w, h, title, url="", dark=False):
    d   = ImageDraw.Draw(img)
    bg  = hx("#1e1e1e") if dark else WHITE
    bar = hx("#2d2d2d") if dark else MAC_BAR
    bh  = 42

    # Drop shadow
    shadow = Image.new("RGBA",(W,H),(0,0,0,0))
    sd     = ImageDraw.Draw(shadow)
    for i in range(18,0,-2):
        sd.rounded_rectangle([x-i,y-i//2,x+w+i,y+h+i//2],
                              radius=14+i, fill=(0,0,0,int(255*0.05*(19-i)//18)))
    img.paste(Image.new("RGB",(W,H),BLACK),(0,0),shadow.split()[3])

    rr(d,x,y,x+w,y+h,12,bg)
    rr(d,x,y,x+w,y+bh,12,bar)
    d.rectangle([x,y+bh//2,x+w,y+bh],fill=bar)

    for i2,dc in enumerate([RED_DOT,YLW_DOT,GRN_DOT]):
        circle(d,x+18+i2*22,y+bh//2,7,dc)

    if url:
        uw   = w - 240
        ux,uy = x+(w-uw)//2, y+8
        url_bg = hx("#404040") if dark else hx("#f0f0f0")
        rr(d,ux,uy,ux+uw,uy+bh-16,8,url_bg)
        uf  = F(13,"regular")
        utw,_ = _tw(d,url,uf)
        url_col = hx("#c8c8c8") if dark else hx("#666666")
        lt(d,url,(ux+(uw-utw)//2),uy+6,uf,url_col)
    elif title:
        tf   = F(14,"semibold")
        ttw,_ = _tw(d,title,tf)
        lt(d,title,x+(w-ttw)//2,y+11,tf,
           hx("#d0d0d0") if dark else hx("#555555"))

    return y+bh  # content start y

# ── Cursor ────────────────────────────────────────────────────────────────────
def draw_cursor(img, x, y, click=False, alpha=255):
    d   = ImageDraw.Draw(img)
    pts = [(x,y),(x,y+18),(x+5,y+13),(x+9,y+20),(x+11,y+19),(x+7,y+12),(x+13,y+12)]
    d.polygon(pts[:5],fill=a_col(WHITE,alpha),outline=a_col(BLACK,alpha))
    d.line([pts[0],pts[1]],fill=a_col(BLACK,alpha),width=2)
    if click:
        for r in range(18,0,-3):
            circle(d,x+4,y+4,r,PRIMARY,int(alpha*0.07*(19-r)//18))

# ── Type animation ────────────────────────────────────────────────────────────
def typed(text, frame, start, cps=8):
    """Return portion of text typed by given frame at cps chars/sec."""
    chars = int((frame-start)*cps/FPS)
    return text[:max(0,chars)]

# ── Scene helpers ─────────────────────────────────────────────────────────────
def desktop_bg(img):
    """macOS-style wallpaper — deep blue/purple gradient."""
    d = ImageDraw.Draw(img)
    for y in range(H):
        t   = y/H
        col = blend_cols(hx("#1a1a3e"), hx("#0a0a1a"), t)
        d.line([(0,y),(W,y)],fill=col)
    # Subtle radial
    for r in range(600,0,-40):
        bv  = int(8*(1-r/600))
        col = (18+bv, 18+bv*2, 62+bv*3)
        d.ellipse([W//2-r,H//2-r,W//2+r,H//2+r],fill=col)

def paste_logo_in_nav(img, nav_y, nav_h, x=48, height=36):
    logo = get_logo()
    r    = height/logo.height
    nw   = int(logo.width*r)
    logo = logo.resize((nw,height),Image.LANCZOS)
    img.paste(logo,(x, nav_y+(nav_h-height)//2), logo)

# ═════════════════════════════════════════════════════════════════════════════
# SCENE 1: Landing page
# ═════════════════════════════════════════════════════════════════════════════
def scene_landing():
    """Browser opens → commitmentcrawler.com landing page → cursor moves to Sign Up."""
    FRAMES = 150
    for f in range(FRAMES):
        base = Image.new("RGB",(W,H),hx("#1a1a3e"))
        desktop_bg(base)
        d    = ImageDraw.Draw(base)

        # Browser window slides in
        win_t = c01((f-0)/28)
        win_y = int(lerp(H+10, 32, eio(win_t)))
        win_x, win_w, win_h = 80, W-160, H-80

        if win_t > 0:
            cy = mac_window(base, win_x, win_y, win_w, win_h,
                            "Commitment Crawler",
                            url="commitmentcrawler.com",
                            dark=False)

            # Site content
            page_a = ap(f, 20, 40)
            if page_a:
                # Nav bar
                nav_h = 56
                rr(d, win_x, cy, win_x+win_w, cy+nav_h, 0, WHITE)
                d.line([(win_x,cy+nav_h),(win_x+win_w,cy+nav_h)],
                       fill=SLATE_200, width=1)
                paste_logo_in_nav(base, cy, nav_h, x=win_x+40)
                # Nav links
                for i, lnk in enumerate(["Product","Pricing","Docs"]):
                    lt(d, lnk, win_x+win_w-360+i*90, cy+18, F(14,"medium"), SLATE_500, page_a)
                # Sign in / Get started buttons
                sig_x = win_x+win_w-180
                rr(d, sig_x, cy+13, sig_x+78, cy+43, 8, SLATE_100, a=page_a)
                lt(d, "Sign in", sig_x+16, cy+18, F(14,"medium"), SLATE_700, page_a)
                gs_x = sig_x+90
                rr(d, gs_x, cy+13, gs_x+80, cy+43, 8, PRIMARY, a=page_a)
                lt(d, "Get started", gs_x+6, cy+18, F(13,"semibold"), WHITE, page_a)

                # Hero section
                hero_y = cy+nav_h+60
                pill_a = ap(f, 32, 52)
                if pill_a:
                    pill_txt = "✦  Now in beta — free to try"
                    ptw,_ = _tw(d, pill_txt, F(13,"semibold"))
                    px = win_x+(win_w-ptw-32)//2
                    rr(d, px, hero_y, px+ptw+32, hero_y+30, 20,
                       hx("#eef2ff"), outline=hx("#c7d2fe"), ow=1, a=pill_a)
                    lt(d, pill_txt, px+16, hero_y+7, F(13,"semibold"), PRIMARY, pill_a)

                h1_a = ap(f, 38, 60)
                h1_txt1 = "Your team keeps making promises."
                h1_txt2 = "Now they'll actually keep them."
                h1_f    = F(52,"extrabold")
                for i2, ht in enumerate([h1_txt1, h1_txt2]):
                    htw,_ = _tw(d, ht, h1_f)
                    lt(d, ht, win_x+(win_w-htw)//2,
                       hero_y+48+i2*68, h1_f, SLATE_900, h1_a)

                sub_a = ap(f, 50, 70)
                sub = "Commitment Crawler lives in Slack and automatically tracks every promise your team makes."
                sub_f = F(20,"regular")
                stw,_ = _tw(d, sub, sub_f)
                lt(d, sub, win_x+(win_w-stw)//2, hero_y+210, sub_f, SLATE_500, sub_a)

                # CTA buttons
                cta_a = ap(f, 60, 80)
                if cta_a:
                    cx2 = win_x+(win_w)//2
                    rr(d, cx2-200, hero_y+268, cx2-12, hero_y+312, 10, PRIMARY, a=cta_a)
                    lt(d, "Start free →", cx2-178, hero_y+278, F(16,"semibold"), WHITE, cta_a)
                    rr(d, cx2+12, hero_y+268, cx2+200, hero_y+312, 10, SLATE_100, a=cta_a)
                    lt(d, "See how it works", cx2+24, hero_y+278, F(16,"medium"), SLATE_700, cta_a)

        # Cursor glides to "Sign in" button
        cur_a = ap(f, 70, 88)
        if cur_a:
            t2   = at(f, 70, 120)
            start_pt = (W//2, H//2+100)
            end_pt   = (win_x+win_w-160+20, win_y+42+18+8)
            cx2, cy2 = ease_pt(start_pt, end_pt, t2)
            draw_cursor(base, cx2, cy2, click=(f>118), alpha=cur_a)

        yield post(base)

# ═════════════════════════════════════════════════════════════════════════════
# SCENE 2: Sign-up page
# ═════════════════════════════════════════════════════════════════════════════
def scene_signup():
    """Auth page → fill in name, email, password → create account."""
    FRAMES = 200
    email_txt = "tej@commitmentcrawler.com"
    pw_txt    = "••••••••••••"

    for f in range(FRAMES):
        base = Image.new("RGB",(W,H),hx("#1a1a3e"))
        desktop_bg(base)
        d    = ImageDraw.Draw(base)

        win_x, win_y, win_w, win_h = 80, 32, W-160, H-80
        cy = mac_window(base, win_x, win_y, win_w, win_h,
                        "Sign up — Commitment Crawler",
                        url="commitmentcrawler.com/auth",
                        dark=False)

        # Auth card — centred
        card_w, card_h = 440, 520
        card_x = win_x + (win_w-card_w)//2
        card_y = cy + 60

        shadow_rect(base, d, card_x, card_y, card_x+card_w, card_y+card_h, 16, WHITE)

        # Logo
        logo = get_logo()
        r    = 36/logo.height
        nw   = int(logo.width*r)
        logo_s = logo.resize((nw,36),Image.LANCZOS)
        base.paste(logo_s, (card_x+(card_w-nw)//2, card_y+28), logo_s)

        lt(d, "Create your account", card_x+(card_w-_tw(d,"Create your account",F(22,"bold"))[0])//2,
           card_y+80, F(22,"bold"), SLATE_900)
        lt(d, "Start free — no credit card needed",
           card_x+(card_w-_tw(d,"Start free — no credit card needed",F(14,"regular"))[0])//2,
           card_y+116, F(14,"regular"), SLATE_400)

        # Form fields
        fy = card_y + 158
        for label, val, i2 in [
            ("Full name",      "Tej Thakar",    0),
            ("Email address",  email_txt,        1),
            ("Password",       pw_txt,           2),
        ]:
            field_a = ap(f, 20+i2*8, 36+i2*8)
            lt(d, label, card_x+28, fy+i2*90, F(13,"semibold"), SLATE_700, field_a)
            rr(d, card_x+28, fy+i2*90+22, card_x+card_w-28, fy+i2*90+60,
               8, SLATE_50, outline=SLATE_200, ow=1, a=field_a)
            # Type animation
            chars_f = 40 + i2*20
            shown   = typed(val, f, chars_f, cps=10) if f > chars_f else ""
            if shown:
                lt(d, shown, card_x+42, fy+i2*90+34, F(15,"regular"), SLATE_900, field_a)
            # Cursor blink in active field
            if f > chars_f and i2 == min(2, (f-40)//20):
                if (f//12) % 2 == 0:
                    tw_s,_ = _tw(d, shown, F(15,"regular"))
                    d.line([(card_x+42+tw_s+2, fy+i2*90+34),
                             (card_x+42+tw_s+2, fy+i2*90+54)],
                            fill=PRIMARY, width=2)

        # Submit button
        btn_a = ap(f, 100, 122)
        bx1 = card_x+28
        bx2 = card_x+card_w-28
        by1 = card_y+430
        by2 = by1+48
        rr(d, bx1, by1, bx2, by2, 10, PRIMARY, a=btn_a)
        bt  = "Create account →"
        btw,_ = _tw(d, bt, F(16,"semibold"))
        lt(d, bt, bx1+(bx2-bx1-btw)//2, by1+13, F(16,"semibold"), WHITE, btn_a)

        # Cursor → submit button
        cur_a = ap(f, 106, 124)
        if cur_a:
            t2   = at(f, 106, 136)
            sp   = (win_x+200, win_y+400)
            ep   = ((bx1+bx2)//2, by1+10)
            cx2, cy2 = ease_pt(sp, ep, t2)
            draw_cursor(base, cx2, cy2, click=(f>134), alpha=cur_a)

        # Success flash
        succ_a = ap(f, 160, 178)
        if succ_a:
            rr(d, card_x+28, card_y+430, card_x+card_w-28, card_y+478,
               10, hx("#dcfce7"), a=succ_a)
            st  = "✓  Account created! Setting up your dashboard…"
            stw,_ = _tw(d, st, F(14,"semibold"))
            lt(d, st, card_x+(card_w-stw)//2, card_y+448,
               F(14,"semibold"), hx("#15803d"), succ_a)

        yield post(base)

# ═════════════════════════════════════════════════════════════════════════════
# SCENE 3: Dashboard — Add to Slack
# ═════════════════════════════════════════════════════════════════════════════
def scene_dashboard():
    """Dashboard loads → click 'Add to Slack'."""
    FRAMES = 160
    for f in range(FRAMES):
        base = Image.new("RGB",(W,H),hx("#1a1a3e"))
        desktop_bg(base)
        d    = ImageDraw.Draw(base)

        win_x, win_y, win_w, win_h = 80, 32, W-160, H-80
        cy = mac_window(base, win_x, win_y, win_w, win_h,
                        "Dashboard — Commitment Crawler",
                        url="commitmentcrawler.com/app",
                        dark=False)

        pg_a = ap(f, 0, 24)
        # Sidebar
        sb_w = 220
        d.rectangle([win_x, cy, win_x+sb_w, win_y+win_h], fill=SLATE_900)
        paste_logo_in_nav(base, cy, 56, x=win_x+20, height=32)
        d.line([(win_x,cy+56),(win_x+sb_w,cy+56)], fill=hx("#1e293b"), width=1)
        for i2, lnk in enumerate(["Dashboard","Commitments","Calendar","Settings"]):
            is_active = i2 == 0
            bg_c = hx("#1e293b") if is_active else SLATE_900
            d.rectangle([win_x, cy+70+i2*48, win_x+sb_w, cy+110+i2*48], fill=bg_c)
            lc = WHITE if is_active else SLATE_400
            lt(d, lnk, win_x+24, cy+80+i2*48, F(14,"medium"), lc, pg_a)

        # Main content
        mx = win_x+sb_w+32
        mw = win_w-sb_w-64

        greet_a = ap(f, 14, 34)
        lt(d, "Welcome back, Tej 👋", mx, cy+28, F(26,"bold"), SLATE_900, greet_a)
        lt(d, "Let's get Commitment Crawler working in your Slack workspace.",
           mx, cy+66, F(16,"regular"), SLATE_400, greet_a)

        # Connect Slack card
        card_a = ap(f, 24, 46)
        cx2  = mx
        cw2  = mw
        ch2  = 180
        cyy  = cy+114

        shadow_rect(base, d, cx2, cyy, cx2+cw2, cyy+ch2, 12, WHITE)
        rr(d, cx2, cyy, cx2+cw2, cyy+5, 2, PRIMARY, a=card_a)

        # Slack icon
        si_x, si_y = cx2+28, cyy+28
        rr(d, si_x, si_y, si_x+52, si_y+52, 10, hx("#4a154b"), a=card_a)
        lt(d, "#", si_x+14, si_y+8, F(28,"bold"), WHITE, card_a)

        lt(d, "Connect your Slack workspace", cx2+96, cyy+28,
           F(18,"bold"), SLATE_900, card_a)
        lt(d, "Add the bot to your Slack in 30 seconds — then just keep talking.",
           cx2+96, cyy+60, F(14,"regular"), SLATE_400, card_a)

        # Add to Slack button
        btn_x = cx2+96
        btn_y = cyy+100
        btn_w = 180
        btn_h = 44
        rr(d, btn_x, btn_y, btn_x+btn_w, btn_y+btn_h, 8, hx("#4a154b"), a=card_a)
        lt(d, "# Add to Slack", btn_x+28, btn_y+12, F(15,"semibold"), WHITE, card_a)

        # Cursor → Add to Slack
        cur_a = ap(f, 70, 88)
        if cur_a:
            t2   = at(f, 70, 120)
            sp   = (mx+400, cy+300)
            ep   = (btn_x+90, btn_y+10)
            cx3, cy3 = ease_pt(sp, ep, t2)
            draw_cursor(base, cx3, cy3, click=(f>118), alpha=cur_a)

        yield post(base)

# ═════════════════════════════════════════════════════════════════════════════
# SCENE 4: Slack OAuth → Installed
# ═════════════════════════════════════════════════════════════════════════════
def scene_slack_oauth():
    """Slack permission screen → Allow → back to dashboard with Connected."""
    FRAMES = 150
    for f in range(FRAMES):
        base = Image.new("RGB",(W,H),hx("#1a1a3e"))
        desktop_bg(base)
        d    = ImageDraw.Draw(base)

        win_x, win_y, win_w, win_h = 80, 32, W-160, H-80
        cy = mac_window(base, win_x, win_y, win_w, win_h,
                        "Slack — Allow access",
                        url="commitmentcrawler-mf.slack.com/oauth/v2/authorize",
                        dark=False)

        pg_a = ap(f, 0, 22)
        # Slack OAuth page
        card_w, card_h = 500, 480
        card_x = win_x+(win_w-card_w)//2
        card_y = cy+50
        shadow_rect(base, d, card_x, card_y, card_x+card_w, card_y+card_h, 14, WHITE)

        # App icon
        rr(d, card_x+(card_w-64)//2, card_y+28, card_x+(card_w+64)//2, card_y+92,
           14, blend_cols(PRIMARY,VIOLET,0.4), a=pg_a)
        lt(d, "CC", card_x+(card_w-_tw(d,"CC",F(22,"bold"))[0])//2,
           card_y+44, F(22,"bold"), WHITE, pg_a)

        lt(d, 'Allow "Commitment Crawler"',
           card_x+(card_w-_tw(d,'Allow "Commitment Crawler"',F(20,"bold"))[0])//2,
           card_y+106, F(20,"bold"), SLATE_900, pg_a)
        lt(d, "to access Slack",
           card_x+(card_w-_tw(d,"to access Slack",F(20,"bold"))[0])//2,
           card_y+136, F(20,"bold"), SLATE_900, pg_a)

        # Workspace
        rr(d, card_x+28, card_y+176, card_x+card_w-28, card_y+220,
           8, SLATE_50, outline=SLATE_200, ow=1, a=pg_a)
        lt(d, "Workspace", card_x+44, card_y+183, F(12,"regular"), SLATE_400, pg_a)
        lt(d, "Your Workspace", card_x+44, card_y+199, F(15,"semibold"), SLATE_900, pg_a)

        # Permissions
        perms_a = ap(f, 20, 40)
        for i2, perm in enumerate([
            "View messages in channels",
            "Post messages as Commitment Crawler",
            "Access user information",
        ]):
            lt(d, f"✓  {perm}", card_x+44, card_y+240+i2*32,
               F(14,"regular"), hx("#15803d"), perms_a)

        # Allow button
        allow_a = ap(f, 42, 62)
        ax = card_x+28
        rr(d, ax, card_y+380, ax+card_w-56, card_y+424, 8, hx("#4a154b"), a=allow_a)
        lt(d, "Allow",
           card_x+(card_w-_tw(d,"Allow",F(16,"semibold"))[0])//2,
           card_y+392, F(16,"semibold"), WHITE, allow_a)

        # Cursor → Allow
        cur_a = ap(f, 62, 80)
        if cur_a:
            t2 = at(f, 62, 100)
            sp = (win_x+win_w//2+100, win_y+win_h//2+100)
            ep = (card_x+(card_w)//2, card_y+392)
            cx3, cy3 = ease_pt(sp, ep, t2)
            draw_cursor(base, cx3, cy3, click=(f>98), alpha=cur_a)

        # Transition — flash then "Connected"
        succ_a = ap(f, 116, 134)
        if succ_a:
            rr(d, win_x, cy, win_x+win_w, win_y+win_h, 0, WHITE, a=succ_a)
            st  = "✓  Commitment Crawler added to your workspace!"
            stw,_ = _tw(d, st, F(24,"bold"))
            lt(d, st, win_x+(win_w-stw)//2, cy+(win_h-cy)//2-20,
               F(24,"bold"), hx("#15803d"), succ_a)

        yield post(base)

# ═════════════════════════════════════════════════════════════════════════════
# SCENE 5: Slack — type a commitment
# ═════════════════════════════════════════════════════════════════════════════
def scene_slack_message():
    """Real Slack UI → user types commitment → sends it."""
    FRAMES = 200
    msg = "I'll send the proposal to the client by Friday EOD"
    for f in range(FRAMES):
        base = Image.new("RGB",(W,H),hx("#1a1a3e"))
        desktop_bg(base)
        d    = ImageDraw.Draw(base)

        win_x, win_y, win_w, win_h = 80, 32, W-160, H-80
        cy = mac_window(base, win_x, win_y, win_w, win_h,
                        "product-team — Commitment Crawler's Community — Slack",
                        url="app.slack.com",
                        dark=True)

        # Slack sidebar
        sb_w = 240
        d.rectangle([win_x, cy, win_x+sb_w, win_y+win_h],
                    fill=hx("#3f0e40"))
        # Workspace name
        lt(d, "Your Workspace", win_x+18, cy+18, F(15,"bold"), WHITE)
        d.line([(win_x,cy+48),(win_x+sb_w,cy+48)],
               fill=hx("#ffffff20"), width=1)

        for i2, ch in enumerate(["# general","# product-team","# engineering","# random"]):
            active = i2==1
            if active:
                rr(d, win_x+8, cy+58+i2*34, win_x+sb_w-8, cy+88+i2*34,
                   4, hx("#ffffff30"))
            lc = WHITE if active else hx("#c0a8c0")
            lt(d, ch, win_x+18, cy+65+i2*34, F(14,"regular"), lc)

        # Channel header
        main_x = win_x+sb_w
        main_w = win_w-sb_w
        d.rectangle([main_x, cy, main_x+main_w, win_y+win_h], fill=WHITE)
        d.rectangle([main_x, cy, main_x+main_w, cy+52], fill=WHITE)
        d.line([(main_x,cy+52),(main_x+main_w,cy+52)], fill=SLATE_200, width=1)
        lt(d, "# product-team", main_x+18, cy+14, F(17,"bold"), SLATE_900)
        lt(d, "3 members", main_x+200, cy+18, F(13,"regular"), SLATE_400)

        # Prior messages
        msg_a = ap(f, 0, 22)
        prior = [
            ("TT", PRIMARY, VIOLET, "Tej Thakar",    "Hey team — standup in 10 mins 👋",    "10:28 AM"),
            ("PV", VIOLET,  hx("#a78bfa"), "Priya V.", "On it! Joining in a sec",            "10:29 AM"),
        ]
        for i2, (ini, ca, cb, name, pmsg, ts) in enumerate(prior):
            py2 = cy+72+i2*80
            # Avatar
            rr(d, main_x+16, py2, main_x+50, py2+34, 8,
               blend_cols(ca,cb,0.4), a=msg_a)
            lt(d, ini, main_x+23, py2+7, F(12,"bold"), WHITE, msg_a)
            lt(d, name, main_x+58, py2, F(14,"bold"), SLATE_900, msg_a)
            ntw,_ = _tw(d, name, F(14,"bold"))
            lt(d, ts, main_x+62+ntw, py2+2, F(12,"regular"), SLATE_400, msg_a)
            lt(d, pmsg, main_x+58, py2+22, F(14,"regular"), SLACK_MSG, msg_a)

        # Input box
        input_y = win_y+win_h-64
        rr(d, main_x+16, input_y, main_x+main_w-16, input_y+48,
           8, WHITE, outline=SLATE_200, ow=1)

        # Type the message
        shown = typed(msg, f, 40, cps=12)
        if shown:
            lt(d, shown, main_x+28, input_y+14, F(15,"regular"), SLATE_900)
        elif f < 40:
            lt(d, "Message #product-team", main_x+28, input_y+14,
               F(15,"regular"), SLATE_400)

        # Cursor blink in input
        if f >= 40:
            tw_s,_ = _tw(d, shown, F(15,"regular"))
            if (f//15) % 2 == 0:
                d.line([(main_x+28+tw_s+1, input_y+14),
                         (main_x+28+tw_s+1, input_y+36)],
                        fill=SLATE_900, width=2)

        # Send button appears after typing
        send_a = ap(f, int(40+len(msg)/12*FPS/12)-4, int(40+len(msg)/12*FPS/12)+8)
        if send_a:
            sx = main_x+main_w-56
            rr(d, sx, input_y+8, sx+36, input_y+40, 6, PRIMARY, a=send_a)
            lt(d, "→", sx+10, input_y+12, F(16,"semibold"), WHITE, send_a)

        # Message appears in chat after send
        sent_a = ap(f, 150, 172)
        if sent_a:
            sy  = cy+72+2*80+14
            rr(d, main_x+16, sy, main_x+50, sy+34, 8,
               blend_cols(PRIMARY,VIOLET,0.4), a=sent_a)
            lt(d, "TT", main_x+23, sy+7, F(12,"bold"), WHITE, sent_a)
            lt(d, "Tej Thakar", main_x+58, sy, F(14,"bold"), SLATE_900, sent_a)
            lt(d, "10:33 AM", main_x+152, sy+2, F(12,"regular"), SLATE_400, sent_a)
            lt(d, msg, main_x+58, sy+22, F(14,"regular"), SLACK_MSG, sent_a)

        yield post(base)

# ═════════════════════════════════════════════════════════════════════════════
# SCENE 6: Bot card — connect calendar
# ═════════════════════════════════════════════════════════════════════════════
def scene_bot_card():
    """Bot shows commitment card with 'Connect Google Calendar' prompt."""
    FRAMES = 200
    for f in range(FRAMES):
        base = Image.new("RGB",(W,H),hx("#1a1a3e"))
        desktop_bg(base)
        d    = ImageDraw.Draw(base)

        win_x, win_y, win_w, win_h = 80, 32, W-160, H-80
        cy = mac_window(base, win_x, win_y, win_w, win_h,
                        "product-team — Slack",
                        url="app.slack.com",
                        dark=True)

        sb_w  = 240
        d.rectangle([win_x, cy, win_x+sb_w, win_y+win_h], fill=hx("#3f0e40"))
        lt(d, "Your Workspace", win_x+18, cy+18, F(15,"bold"), WHITE)
        d.line([(win_x,cy+48),(win_x+sb_w,cy+48)], fill=hx("#ffffff20"), width=1)
        for i2, ch in enumerate(["# general","# product-team","# engineering"]):
            active = i2==1
            if active:
                rr(d, win_x+8, cy+58+i2*34, win_x+sb_w-8, cy+88+i2*34, 4, hx("#ffffff30"))
            lt(d, ch, win_x+18, cy+65+i2*34, F(14,"regular"),
               WHITE if active else hx("#c0a8c0"))

        main_x = win_x+sb_w
        main_w = win_w-sb_w
        d.rectangle([main_x, cy, main_x+main_w, win_y+win_h], fill=WHITE)
        d.line([(main_x,cy+52),(main_x+main_w,cy+52)], fill=SLATE_200, width=1)
        lt(d, "# product-team", main_x+18, cy+14, F(17,"bold"), SLATE_900)

        # Tej's message
        m1y = cy+72
        rr(d, main_x+16, m1y, main_x+50, m1y+34, 8,
           blend_cols(PRIMARY,VIOLET,0.4))
        lt(d, "TT", main_x+23, m1y+7, F(12,"bold"), WHITE)
        lt(d, "Tej Thakar", main_x+58, m1y, F(14,"bold"), SLATE_900)
        lt(d, "10:33 AM", main_x+152, m1y+2, F(12,"regular"), SLATE_400)
        lt(d, "I'll send the proposal to the client by Friday EOD",
           main_x+58, m1y+22, F(14,"regular"), SLACK_MSG)

        # Bot response
        m2y = m1y + 70
        bot_a = ap(f, 0, 24)

        # Bot avatar — indigo/violet
        rr(d, main_x+16, m2y, main_x+50, m2y+34, 8,
           blend_cols(PRIMARY,VIOLET,0.5), a=bot_a)
        lt(d, "✓", main_x+18, m2y+5, F(18,"bold"), WHITE, bot_a)
        lt(d, "Commitment Crawler", main_x+58, m2y, F(14,"bold"), SLATE_900, bot_a)
        lt(d, "APP", main_x+208, m2y+1, F(10,"semibold"), SLATE_400, bot_a)
        lt(d, "10:33 AM", main_x+238, m2y+2, F(12,"regular"), SLATE_400, bot_a)

        # Pill
        pill_txt = "Only visible to you"
        ptw,_    = _tw(d, pill_txt, F(11,"regular"))
        px = main_x+250
        rr(d, px, m2y, px+ptw+16, m2y+22, 4, SLATE_100, outline=SLATE_200, ow=1, a=bot_a)
        lt(d, pill_txt, px+8, m2y+4, F(11,"regular"), SLATE_400, bot_a)

        # Commitment card
        card_a = ap(f, 18, 42)
        if card_a:
            cx2, cw2 = main_x+58, main_w-90
            card_y   = m2y+44
            card_h   = 250

            # Card shadow
            for i2 in range(8,0,-2):
                rr(d, cx2-i2, card_y-i2//2, cx2+cw2+i2, card_y+card_h+i2//2,
                   12+i2, BLACK, a=int(card_a*0.04*(9-i2)//8))

            rr(d, cx2, card_y, cx2+cw2, card_y+card_h, 10,
               hx("#0f0f1a"), outline=blend_cols(hx("#0f0f1a"),PRIMARY,0.35),
               ow=2, a=card_a)
            rr(d, cx2, card_y+3, cx2+4, card_y+card_h-3, 2, PRIMARY, a=card_a)

            ix, iy = cx2+18, card_y+16
            d.ellipse([ix+1, iy+3, ix+11, iy+13], fill=a_col(AMBER,card_a))
            lt(d, "COMMITMENT DETECTED", ix+16, iy, F(10,"extrabold"), AMBER, card_a)
            iy += 28
            lt(d, "Send proposal to client by Friday EOD",
               ix, iy, F(16,"bold"), WHITE, card_a)
            iy += 28
            for lbl, val, vc in [("Deadline","Friday, 6 Jun at 5:00 PM",hx("#c8c8e0")),
                                   ("Urgency","High",AMBER)]:
                lt(d, lbl,   ix,      iy, F(12,"regular"), hx("#40405a"), card_a)
                lt(d, val,   ix+100,  iy, F(12,"medium"),  vc,           card_a)
                iy += 24

            iy += 8
            # Connect calendar button (primary CTA here)
            cca = ap(f, 54, 76)
            if cca:
                btn_w = 240
                rr(d, ix, iy, ix+btn_w, iy+38, 8, PRIMARY, a=cca)
                lt(d, "📅  Connect Google Calendar", ix+16, iy+9, F(13,"semibold"), WHITE, cca)

                conf_txt = "Commitment Crawler  ·  Confidence 91%"
                lt(d, conf_txt, ix, iy+48, F(11,"regular"),
                   blend_cols(hx("#40405a"),PRIMARY_L,0.4), cca)

        # Cursor → Connect Calendar
        cur_a = ap(f, 86, 104)
        if cur_a:
            t2 = at(f, 86, 130)
            sp = (main_x+main_w-200, win_y+win_h//2)
            ep = (main_x+58+18+120, m2y+44+158+9)
            cx3, cy3 = ease_pt(sp, ep, t2)
            draw_cursor(base, cx3, cy3, click=(f>128), alpha=cur_a)

        yield post(base)

# ═════════════════════════════════════════════════════════════════════════════
# SCENE 7: Google OAuth
# ═════════════════════════════════════════════════════════════════════════════
def scene_google_oauth():
    """Google OAuth consent screen → user clicks Allow."""
    FRAMES = 150
    for f in range(FRAMES):
        base = Image.new("RGB",(W,H),hx("#1a1a3e"))
        desktop_bg(base)
        d    = ImageDraw.Draw(base)

        win_x, win_y, win_w, win_h = 80, 32, W-160, H-80
        cy = mac_window(base, win_x, win_y, win_w, win_h,
                        "Sign in — Google Accounts",
                        url="accounts.google.com/o/oauth2/v2/auth",
                        dark=False)

        pg_a = ap(f, 0, 24)
        card_w, card_h = 480, 500
        card_x = win_x+(win_w-card_w)//2
        card_y = cy+50
        shadow_rect(base, d, card_x, card_y, card_x+card_w, card_y+card_h, 12, WHITE)

        # Google logo
        for i2, (gc, col) in enumerate([("G",GOOGLE_BL),("o",GOOGLE_RD),
                                          ("o",GOOGLE_AM),("g",GOOGLE_BL),
                                          ("l",GOOGLE_GR),("e",GOOGLE_RD)]):
            lt(d, gc, card_x+148+i2*22, card_y+28, F(24,"bold"), col, pg_a)

        lt(d, "Sign in to continue to",
           card_x+(card_w-_tw(d,"Sign in to continue to",F(14,"regular"))[0])//2,
           card_y+72, F(14,"regular"), SLATE_500, pg_a)

        # App name
        rr(d, card_x+28, card_y+100, card_x+card_w-28, card_y+144,
           8, SLATE_50, a=pg_a)
        rr(d, card_x+36, card_y+112, card_x+72, card_y+132, 4,
           blend_cols(PRIMARY,VIOLET,0.4), a=pg_a)
        lt(d, "CC", card_x+40, card_y+113, F(13,"bold"), WHITE, pg_a)
        lt(d, "Commitment Crawler", card_x+86, card_y+106,
           F(15,"bold"), SLATE_900, pg_a)
        lt(d, "commitmentcrawler.com", card_x+86, card_y+124,
           F(12,"regular"), SLATE_400, pg_a)

        # Account selector
        acc_a = ap(f, 20, 40)
        rr(d, card_x+28, card_y+162, card_x+card_w-28, card_y+210,
           8, SLATE_50, outline=SLATE_200, ow=1, a=acc_a)
        circle(d, card_x+58, card_y+186, 18, blend_cols(PRIMARY,VIOLET,0.4), acc_a)
        lt(d, "T", card_x+52, card_y+175, F(14,"bold"), WHITE, acc_a)
        lt(d, "Tej Thakar", card_x+86, card_y+168, F(14,"semibold"), SLATE_900, acc_a)
        lt(d, "tej@commitmentcrawler.com", card_x+86, card_y+186, F(12,"regular"), SLATE_400, acc_a)

        # Permissions
        perm_a = ap(f, 36, 58)
        lt(d, "Commitment Crawler wants to:", card_x+28, card_y+228,
           F(13,"semibold"), SLATE_700, perm_a)
        for i2, perm in enumerate([
            "View and edit events on your calendars",
            "See your primary Google Account email",
        ]):
            circle(d, card_x+40, card_y+262+i2*32, 4, GOOGLE_BL, perm_a)
            lt(d, perm, card_x+54, card_y+254+i2*32, F(13,"regular"), SLATE_700, perm_a)

        # Buttons
        btn_a = ap(f, 58, 78)
        bx1 = card_x+28
        rr(d, bx1, card_y+350, bx1+(card_w-56)//2-8, card_y+394,
           8, SLATE_100, a=btn_a)
        lt(d, "Cancel",
           bx1+((card_w-56)//2-8-_tw(d,"Cancel",F(15,"semibold"))[0])//2,
           card_y+363, F(15,"semibold"), SLATE_700, btn_a)

        bx2 = bx1+(card_w-56)//2+8
        bx2w = (card_w-56)//2-8
        rr(d, bx2, card_y+350, bx2+bx2w, card_y+394, 8, GOOGLE_BL, a=btn_a)
        lt(d, "Allow",
           bx2+(bx2w-_tw(d,"Allow",F(15,"semibold"))[0])//2,
           card_y+363, F(15,"semibold"), WHITE, btn_a)

        # Cursor → Allow
        cur_a = ap(f, 82, 100)
        if cur_a:
            t2 = at(f, 82, 118)
            sp = (win_x+win_w//2-100, win_y+win_h//2+80)
            ep = (bx2+bx2w//2, card_y+366)
            cx3, cy3 = ease_pt(sp, ep, t2)
            draw_cursor(base, cx3, cy3, click=(f>116), alpha=cur_a)

        # Success
        succ_a = ap(f, 126, 144)
        if succ_a:
            rr(d, card_x+28, card_y+400, card_x+card_w-28, card_y+454,
               10, hx("#e8f5e9"), a=succ_a)
            st = "✓  Google Calendar connected!"
            stw,_ = _tw(d, st, F(16,"semibold"))
            lt(d, st, card_x+(card_w-stw)//2, card_y+420,
               F(16,"semibold"), hx("#15803d"), succ_a)

        yield post(base)

# ═════════════════════════════════════════════════════════════════════════════
# SCENE 8: Block Calendar
# ═════════════════════════════════════════════════════════════════════════════
def scene_block_calendar():
    """Back in Slack — refreshed card now shows Block Calendar → user taps it."""
    FRAMES = 200
    for f in range(FRAMES):
        base = Image.new("RGB",(W,H),hx("#1a1a3e"))
        desktop_bg(base)
        d    = ImageDraw.Draw(base)

        win_x, win_y, win_w, win_h = 80, 32, W-160, H-80
        cy = mac_window(base, win_x, win_y, win_w, win_h,
                        "product-team — Slack",
                        url="app.slack.com",
                        dark=True)

        sb_w  = 240
        d.rectangle([win_x, cy, win_x+sb_w, win_y+win_h], fill=hx("#3f0e40"))
        lt(d, "Your Workspace", win_x+18, cy+18, F(15,"bold"), WHITE)
        for i2, ch in enumerate(["# general","# product-team","# engineering"]):
            active = i2==1
            if active:
                rr(d, win_x+8, cy+58+i2*34, win_x+sb_w-8, cy+88+i2*34, 4, hx("#ffffff30"))
            lt(d, ch, win_x+18, cy+65+i2*34, F(14,"regular"),
               WHITE if active else hx("#c0a8c0"))

        main_x = win_x+sb_w
        main_w = win_w-sb_w
        d.rectangle([main_x, cy, main_x+main_w, win_y+win_h], fill=WHITE)
        d.line([(main_x,cy+52),(main_x+main_w,cy+52)], fill=SLATE_200, width=1)
        lt(d, "# product-team", main_x+18, cy+14, F(17,"bold"), SLATE_900)

        # Tej's original message
        m1y = cy+72
        rr(d, main_x+16, m1y, main_x+50, m1y+34, 8, blend_cols(PRIMARY,VIOLET,0.4))
        lt(d, "TT", main_x+23, m1y+7, F(12,"bold"), WHITE)
        lt(d, "Tej Thakar", main_x+58, m1y, F(14,"bold"), SLATE_900)
        lt(d, "10:33 AM", main_x+152, m1y+2, F(12,"regular"), SLATE_400)
        lt(d, "I'll send the proposal to the client by Friday EOD",
           main_x+58, m1y+22, F(14,"regular"), SLACK_MSG)

        # Bot message — updated card with Block Calendar
        m2y = m1y+70
        pa  = ap(f, 0, 22)
        rr(d, main_x+16, m2y, main_x+50, m2y+34, 8,
           blend_cols(PRIMARY,VIOLET,0.5), a=pa)
        lt(d, "✓", main_x+18, m2y+5, F(18,"bold"), WHITE, pa)
        lt(d, "Commitment Crawler", main_x+58, m2y, F(14,"bold"), SLATE_900, pa)
        lt(d, "APP", main_x+208, m2y+1, F(10,"semibold"), SLATE_400, pa)
        lt(d, "10:33 AM", main_x+238, m2y+2, F(12,"regular"), SLATE_400, pa)
        pill_txt = "Only visible to you"
        ptw,_ = _tw(d, pill_txt, F(11,"regular"))
        rr(d, main_x+254, m2y, main_x+254+ptw+16, m2y+22, 4,
           SLATE_100, outline=SLATE_200, ow=1, a=pa)
        lt(d, pill_txt, main_x+262, m2y+4, F(11,"regular"), SLATE_400, pa)

        # Commitment card
        card_a = ap(f, 14, 38)
        cx2, cw2 = main_x+58, main_w-90
        card_y   = m2y+44
        card_h   = 268

        for i2 in range(8,0,-2):
            rr(d, cx2-i2, card_y-i2//2, cx2+cw2+i2, card_y+card_h+i2//2,
               12+i2, BLACK, a=int(card_a*0.04*(9-i2)//8))

        rr(d, cx2, card_y, cx2+cw2, card_y+card_h, 10,
           hx("#0f0f1a"), outline=blend_cols(hx("#0f0f1a"),PRIMARY,0.35),
           ow=2, a=card_a)
        rr(d, cx2, card_y+3, cx2+4, card_y+card_h-3, 2, PRIMARY, a=card_a)

        ix, iy = cx2+18, card_y+16
        d.ellipse([ix+1,iy+3,ix+11,iy+13], fill=a_col(AMBER,card_a))
        lt(d, "COMMITMENT DETECTED", ix+16, iy, F(10,"extrabold"), AMBER, card_a)
        iy += 28
        lt(d, "Send proposal to client by Friday EOD",
           ix, iy, F(16,"bold"), WHITE, card_a)
        iy += 28
        for lbl, val, vc in [
            ("Deadline",    "Friday, 6 Jun at 5:00 PM",  hx("#c8c8e0")),
            ("Urgency",     "High",                       AMBER),
            ("Assigned to", "message recipient",          hx("#c8c8e0")),
        ]:
            lt(d, lbl,   ix,      iy, F(12,"regular"), hx("#40405a"), card_a)
            lt(d, val,   ix+100,  iy, F(12,"medium"),  vc,           card_a)
            iy += 24

        iy += 8
        # Block Calendar button — green glow
        btn_a = ap(f, 46, 68)
        if btn_a:
            btn_w = 186
            for gi in range(6,0,-2):
                rr(d, ix-gi, iy-gi//2, ix+btn_w+gi, iy+38+gi//2,
                   10+gi, PRIMARY, a=int(btn_a*0.05*(7-gi)//6))
            rr(d, ix, iy, ix+btn_w, iy+38, 8, PRIMARY, a=btn_a)
            lt(d, "Block Calendar", ix+22, iy+9, F(14,"bold"), WHITE, btn_a)

            dm_w = 106
            dm_x = ix+btn_w+14
            rr(d, dm_x, iy, dm_x+dm_w, iy+38, 8,
               hx("#f0f0f8"), outline=SLATE_200, ow=1, a=btn_a)
            lt(d, "Dismiss", dm_x+20, iy+9, F(14,"regular"), SLATE_500, btn_a)

            lt(d, "Commitment Crawler  ·  Confidence 91%",
               ix, iy+48, F(11,"regular"), hx("#60607a"), btn_a)

        # Cursor → Block Calendar
        cur_a = ap(f, 90, 108)
        if cur_a:
            t2 = at(f, 90, 134)
            sp = (main_x+main_w-150, win_y+300)
            ep = (ix+93, card_y+card_h-86+9)
            cx3, cy3 = ease_pt(sp, ep, t2)
            draw_cursor(base, cx3, cy3, click=(f>132), alpha=cur_a)

        # Confirmation: "Blocked on calendar"
        conf_a = ap(f, 156, 176)
        if conf_a:
            rr(d, cx2, card_y, cx2+cw2, card_y+card_h, 10,
               hx("#0f0f1a"), a=conf_a)
            rr(d, cx2, card_y+3, cx2+4, card_y+card_h-3, 2, EMERALD, a=conf_a)
            ct_txt = "✅  Send proposal to client by Friday EOD  ·  📅 blocked on calendar"
            lt(d, ct_txt, cx2+18, card_y+card_h//2-14, F(15,"bold"), EMERALD, conf_a)

        yield post(base)

# ═════════════════════════════════════════════════════════════════════════════
# SCENE 9: Google Calendar event
# ═════════════════════════════════════════════════════════════════════════════
def scene_calendar_event():
    """Switch to Google Calendar — event appears in Friday slot."""
    FRAMES = 200
    for f in range(FRAMES):
        base = Image.new("RGB",(W,H),hx("#1a1a3e"))
        desktop_bg(base)
        d    = ImageDraw.Draw(base)

        win_x, win_y, win_w, win_h = 80, 32, W-160, H-80
        cy = mac_window(base, win_x, win_y, win_w, win_h,
                        "Google Calendar",
                        url="calendar.google.com",
                        dark=False)

        pg_a = ap(f, 0, 24)
        # Sidebar
        sb_w = 220
        d.rectangle([win_x, cy, win_x+sb_w, win_y+win_h], fill=SLATE_50)
        d.line([(win_x+sb_w, cy),(win_x+sb_w, win_y+win_h)], fill=SLATE_200, width=1)

        # Google Calendar logo
        for i2, (gc, col) in enumerate([
            ("G",GOOGLE_BL),("o",GOOGLE_RD),("o",GOOGLE_AM),
            ("g",GOOGLE_BL),("l",GOOGLE_GR),("e",GOOGLE_RD)
        ]):
            lt(d, gc, win_x+18+i2*16, cy+16, F(18,"bold"), col, pg_a)
        lt(d, " Calendar", win_x+116, cy+16, F(18,"regular"), SLATE_500, pg_a)

        # Mini calendar
        days = ["S","M","T","W","T","F","S"]
        for i2, day in enumerate(days):
            lt(d, day, win_x+22+i2*26, cy+72, F(12,"semibold"), SLATE_400, pg_a)
        nums = [" ","2","3","4","5","6","7",
                "8","9","10","11","12","13","14"]
        for i2, n in enumerate(nums):
            col = PRIMARY if n=="6" else SLATE_700
            lt(d, n, win_x+22+(i2%7)*26, cy+92+((i2//7)*24), F(12,"regular"), col, pg_a)

        # Calendars list
        lt(d, "My calendars", win_x+16, cy+190, F(12,"semibold"), SLATE_500, pg_a)
        for i2, cal in enumerate(["Tej Thakar","Commitment Crawler","Birthdays"]):
            col2 = [GOOGLE_BL, PRIMARY, GOOGLE_GR][i2]
            circle(d, win_x+26, cy+216+i2*28, 7, col2, pg_a)
            lt(d, cal, win_x+40, cy+208+i2*28, F(13,"regular"), SLATE_700, pg_a)

        # Main calendar — week view
        main_x = win_x+sb_w+1
        main_w = win_w-sb_w-1

        # Header row with days
        d.rectangle([main_x, cy, main_x+main_w, cy+52], fill=WHITE)
        d.line([(main_x,cy+52),(main_x+main_w,cy+52)], fill=SLATE_200, width=1)
        days_full = ["Sun 1","Mon 2","Tue 3","Wed 4","Thu 5","Fri 6","Sat 7"]
        col_w = main_w//7
        for i2, day in enumerate(days_full):
            is_fri = i2==5
            bg  = hx("#e8eaff") if is_fri else WHITE
            if is_fri:
                d.rectangle([main_x+i2*col_w, cy, main_x+(i2+1)*col_w, cy+52], fill=bg)
            col2 = PRIMARY if is_fri else SLATE_500
            tw2,_ = _tw(d, day, F(13,"semibold" if is_fri else "regular"))
            lt(d, day, main_x+i2*col_w+(col_w-tw2)//2, cy+17,
               F(13,"semibold" if is_fri else "regular"), col2, pg_a)

        # Time slots
        body_y = cy+52
        body_h = win_h - 52
        hours  = [f"{h}:00" for h in range(9, 20)]
        slot_h = (body_h-20)//(len(hours)+1)

        d.rectangle([main_x, body_y, main_x+main_w, win_y+win_h], fill=WHITE)
        for i2, hr in enumerate(hours):
            y2 = body_y+20+i2*slot_h
            lt(d, hr, main_x+8, y2-8, F(11,"regular"), SLATE_400, pg_a)
            d.line([(main_x+50, y2),(main_x+main_w, y2)], fill=SLATE_100, width=1)
            for i3 in range(7):
                d.line([(main_x+50+i3*col_w, y2),(main_x+50+i3*col_w, y2+slot_h)],
                       fill=SLATE_100, width=1)

        # The commitment event — Friday 4:30-5:00 PM → 8th time slot (4PM+)
        ev_a = ap(f, 46, 72)
        if ev_a:
            fri_x  = main_x+50+5*col_w+4
            fri_w  = col_w-8
            # 4:30 PM slot
            ev_i   = 7  # index from 9AM
            ev_y   = body_y+20+ev_i*slot_h+slot_h//2
            ev_h   = slot_h

            # Glow
            for gi in range(8,0,-2):
                rr(d, fri_x-gi, ev_y-gi//2, fri_x+fri_w+gi, ev_y+ev_h+gi//2,
                   10+gi, GCAL_BL, a=int(ev_a*0.06*(9-gi)//8))

            rr(d, fri_x, ev_y, fri_x+fri_w, ev_y+ev_h, 6, GCAL_BL, a=ev_a)
            lt(d, "[Commitment]",      fri_x+8, ev_y+4,  F(10,"bold"),    WHITE, ev_a)
            lt(d, "Send proposal",     fri_x+8, ev_y+18, F(12,"bold"),    WHITE, ev_a)
            lt(d, "4:30 – 5:00 PM",   fri_x+8, ev_y+34, F(11,"regular"), WHITE, ev_a)

            # Pulse ring around event
            pr = ap(f, 72, 94)
            if pr:
                tr = at(f, 72, 110)
                ring_r = int(tr*48)
                ring_a = int((1-tr)*80)
                if ring_r and ring_a:
                    d.ellipse([fri_x+fri_w//2-ring_r, ev_y+ev_h//2-ring_r,
                                fri_x+fri_w//2+ring_r, ev_y+ev_h//2+ring_r],
                               outline=a_col(GCAL_BL,ring_a), width=2)

        # Success toast
        toast_a = ap(f, 118, 138)
        if toast_a:
            tx, ty2 = main_x+main_w-400, win_y+win_h-100
            rr(d, tx, ty2, tx+380, ty2+56, 10, hx("#1e1e1e"), a=toast_a)
            circle(d, tx+30, ty2+28, 12, EMERALD, toast_a)
            lt(d, "✓", tx+24, ty2+19, F(14,"bold"), WHITE, toast_a)
            lt(d, "Commitment blocked on calendar", tx+52, ty2+12,
               F(14,"semibold"), WHITE, toast_a)
            lt(d, "Friday, June 6 · 4:30 – 5:00 PM",
               tx+52, ty2+32, F(12,"regular"), hx("#94a3b8"), toast_a)

        yield post(base)

# ═════════════════════════════════════════════════════════════════════════════
# SCENE 10: End card
# ═════════════════════════════════════════════════════════════════════════════
def scene_end():
    FRAMES = 130
    for f in range(FRAMES):
        base = Image.new("RGB",(W,H),hx("#05050f"))
        d    = ImageDraw.Draw(base)

        t = f/FRAMES
        for r in range(520, 0, -28):
            bv  = int((10+math.sin(t*math.pi)*4)*(1-r/520)**1.6)
            col = (5+bv, 5+int(bv*1.6), 15+int(bv*3.8))
            d.ellipse([W//2-r, H//2-r, W//2+r, H//2+r], fill=col)

        a0 = ap(f, 0, 30)
        if a0:
            paste_logo(base, 140, W//2, H//2-70, a0)

        a1 = ap(f, 28, 52)
        if a1:
            txt = "Every promise. Tracked. Delivered."
            tw,_ = _tw(d, txt, F(34,"bold"))
            lt(d, txt, (W-tw)//2, H//2+48, F(34,"bold"),
               blend_cols(WHITE,PRIMARY_L,0.3), a1)

        a2 = ap(f, 48, 68)
        if a2:
            url = "commitmentcrawler.com"
            tw,_ = _tw(d, url, F(18,"medium"))
            lt(d, url, (W-tw)//2, H//2+104, F(18,"medium"), SLATE_400, a2)

        yield post(base)

# ── Assembly ──────────────────────────────────────────────────────────────────
N_FADE = 22
SCENES = [
    scene_landing, scene_signup, scene_dashboard, scene_slack_oauth,
    scene_slack_message, scene_bot_card, scene_google_oauth,
    scene_block_calendar, scene_calendar_event, scene_end,
]

def all_frames():
    for fn in SCENES:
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

FRAME_COUNTS = [150,200,160,150,200,200,150,200,200,130]
TOTAL_FRAMES = sum(FRAME_COUNTS) + (len(SCENES)+1)*N_FADE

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
    bar_w = 32

    try:
        for frame in all_frames():
            proc.stdin.write(frame.tobytes())
            done += 1
            if done % FPS == 0:
                pct    = min(done*100//TOTAL_FRAMES, 100)
                filled = pct*bar_w//100
                bar    = "█"*filled + "░"*(bar_w-filled)
                print(f"\r  [{bar}] {pct:3d}%  {done//FPS}s rendered",
                      end="", flush=True)
        proc.stdin.close()
        proc.wait()
        total_s = TOTAL_FRAMES // FPS
        print(f"\n\n✅  {OUTPUT}  (~{total_s}s · 1920×1080 · CRF16)\n")
    except BrokenPipeError:
        print("\n❌  ffmpeg exited early")
        proc.kill()
    except Exception as e:
        proc.kill()
        raise e

if __name__ == "__main__":
    main()
