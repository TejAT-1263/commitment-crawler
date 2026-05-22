"""
routers/admin.py — Unified admin dashboard.

GET /admin?token=TOKEN  — traffic + waitlist overview
"""
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from db.client import get_page_view_stats, get_waitlist_signups, get_referrer_breakdown
from config import settings

router = APIRouter()


@router.get("/admin", include_in_schema=False)
async def admin_dashboard(request: Request):
    token = request.query_params.get("token", "")
    if token != settings.dashboard_token:
        return HTMLResponse("<h1>401 Unauthorized</h1>", status_code=401)

    stats    = await get_page_view_stats()
    signups  = await get_waitlist_signups()
    referrers = await get_referrer_breakdown()

    total_views = stats["total"]
    today_views = stats["today"]
    week_views  = stats["week"]
    daily       = stats["daily"]  # dict {date: count}

    total_signups = len(signups)
    today_signups = sum(
        1 for s in signups
        if s.get("created_at", "")[:10] == datetime.now(timezone.utc).strftime("%Y-%m-%d")
    )
    conversion = f"{(total_signups / total_views * 100):.1f}%" if total_views else "—"

    # Source breakdown
    src_counts: dict[str, int] = {}
    for s in signups:
        k = s.get("source", "unknown")
        src_counts[k] = src_counts.get(k, 0) + 1

    # Bar chart — last 14 days (sorted oldest → newest)
    sorted_days = sorted(daily.items())
    max_count   = max((v for _, v in sorted_days), default=1) or 1

    def bar(count: int) -> str:
        pct = int(count / max_count * 100)
        color = "#6366f1" if count > 0 else "rgba(255,255,255,.06)"
        return (
            f'<div class="bar-col" title="{count} views">'
            f'<div class="bar-fill" style="height:{max(pct,2)}%;background:{color}"></div>'
            f'</div>'
        )

    bars_html = "".join(bar(v) for _, v in sorted_days)
    bar_labels = "".join(
        f'<span class="bar-label">{d[5:]}</span>'  # MM-DD
        for d, _ in sorted_days[::3]               # every 3rd label to avoid clutter
    )

    def src_badge(src: str) -> str:
        palette = {"hero": "#6366f1", "mid": "#7c3aed", "bottom": "#06b6d4", "landing": "#10b981"}
        c = palette.get(src, "#475569")
        return (f'<span style="background:{c}22;color:{c};border:1px solid {c}44;'
                f'padding:2px 10px;border-radius:100px;font-size:.72rem;font-weight:700">{src}</span>')

    signups_rows = "".join(
        f'<tr>'
        f'<td class="td">{s.get("email","")}</td>'
        f'<td class="td">{src_badge(s.get("source",""))}</td>'
        f'<td class="td tgray">{(s.get("created_at","")[:19] or "").replace("T"," ")}</td>'
        f'</tr>'
        for s in signups
    ) or '<tr><td class="td" colspan="3" style="text-align:center;color:#475569">No signups yet.</td></tr>'

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Admin — CommitmentCrawler</title>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet"/>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{background:#05050f;color:#f8fafc;font-family:'Inter',sans-serif;min-height:100vh;-webkit-font-smoothing:antialiased}}
.page{{max-width:1100px;margin:0 auto;padding:40px 32px}}

/* Header */
.hd{{display:flex;align-items:center;justify-content:space-between;margin-bottom:40px;flex-wrap:wrap;gap:16px}}
.hd-left h1{{font-size:1.5rem;font-weight:800;letter-spacing:-.03em}}
.hd-left p{{font-size:.82rem;color:#475569;margin-top:3px}}
.hd-right{{display:flex;gap:10px}}
.btn-sm{{padding:7px 16px;border-radius:8px;font-size:.78rem;font-weight:600;text-decoration:none;border:1px solid rgba(255,255,255,.1);color:#94a3b8;background:rgba(255,255,255,.04);transition:background .15s}}
.btn-sm:hover{{background:rgba(255,255,255,.08)}}

/* Stat cards */
.stats{{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;margin-bottom:32px}}
@media(max-width:768px){{.stats{{grid-template-columns:repeat(2,1fr)}}}}
.stat{{background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.07);border-radius:14px;padding:22px 20px}}
.stat-label{{font-size:.72rem;font-weight:700;text-transform:uppercase;letter-spacing:.1em;color:#475569;margin-bottom:10px}}
.stat-val{{font-size:2.2rem;font-weight:900;letter-spacing:-.04em;line-height:1}}
.stat-sub{{font-size:.75rem;color:#475569;margin-top:6px}}
.c-blue{{color:#818cf8}}.c-green{{color:#34d399}}.c-violet{{color:#a78bfa}}.c-amber{{color:#fbbf24}}

/* Chart */
.chart-card{{background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.07);border-radius:14px;padding:24px;margin-bottom:32px}}
.card-title{{font-size:.8rem;font-weight:700;text-transform:uppercase;letter-spacing:.1em;color:#475569;margin-bottom:20px}}
.chart{{display:flex;align-items:flex-end;gap:4px;height:120px;padding-bottom:4px}}
.bar-col{{flex:1;display:flex;align-items:flex-end;height:100%}}
.bar-fill{{width:100%;border-radius:3px 3px 0 0;min-height:3px;transition:height .3s}}
.bar-labels{{display:flex;justify-content:space-between;margin-top:8px}}
.bar-label{{font-size:.65rem;color:#334155}}

/* Source pills row */
.sources{{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:32px}}
.source-pill{{background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.08);border-radius:10px;padding:10px 16px;font-size:.82rem;display:flex;align-items:center;gap:8px}}
.source-pill strong{{color:#f8fafc;font-size:1rem;font-weight:800}}

/* Table */
.table-card{{background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.07);border-radius:14px;overflow:hidden;margin-bottom:24px}}
.table-head{{display:flex;align-items:center;justify-content:space-between;padding:16px 20px;border-bottom:1px solid rgba(255,255,255,.06)}}
.table-head span{{font-size:.8rem;font-weight:700;text-transform:uppercase;letter-spacing:.1em;color:#475569}}
.table-head .count{{background:rgba(99,102,241,.15);color:#818cf8;font-size:.75rem;font-weight:700;padding:3px 10px;border-radius:100px;letter-spacing:.04em;border:1px solid rgba(99,102,241,.2)}}
table{{width:100%;border-collapse:collapse}}
th{{padding:12px 20px;text-align:left;font-size:.7rem;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:#334155;border-bottom:1px solid rgba(255,255,255,.05)}}
.td{{padding:13px 20px;font-size:.86rem;border-bottom:1px solid rgba(255,255,255,.04)}}
tr:last-child .td{{border-bottom:none}}
tr:hover .td{{background:rgba(255,255,255,.015)}}
.tgray{{color:#475569}}

/* Export */
.export{{display:flex;gap:10px;margin-top:8px}}
.export a{{font-size:.78rem;color:#6366f1;text-decoration:none;padding:7px 14px;border:1px solid rgba(99,102,241,.25);border-radius:8px;background:rgba(99,102,241,.07);transition:background .15s}}
.export a:hover{{background:rgba(99,102,241,.15)}}

.divider{{border:none;border-top:1px solid rgba(255,255,255,.06);margin:32px 0}}
</style>
</head>
<body>
<div class="page">

  <!-- Header -->
  <div class="hd">
    <div class="hd-left">
      <h1>CommitmentCrawler Admin</h1>
      <p>commitmentcrawler.com · Last refreshed {datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M")} UTC</p>
    </div>
    <div class="hd-right">
      <a class="btn-sm" href="/admin?token={token}">Refresh</a>
      <a class="btn-sm" href="/admin/waitlist/csv?token={token}">Export CSV</a>
    </div>
  </div>

  <!-- Stat cards -->
  <div class="stats">
    <div class="stat">
      <div class="stat-label">Total page views</div>
      <div class="stat-val c-blue">{total_views:,}</div>
      <div class="stat-sub">all time</div>
    </div>
    <div class="stat">
      <div class="stat-label">Views today</div>
      <div class="stat-val c-violet">{today_views:,}</div>
      <div class="stat-sub">since midnight UTC</div>
    </div>
    <div class="stat">
      <div class="stat-label">Waitlist signups</div>
      <div class="stat-val c-green">{total_signups:,}</div>
      <div class="stat-sub">{today_signups} today</div>
    </div>
    <div class="stat">
      <div class="stat-label">Conversion rate</div>
      <div class="stat-val c-amber">{conversion}</div>
      <div class="stat-sub">visits → signups</div>
    </div>
  </div>

  <!-- Traffic chart -->
  <div class="chart-card">
    <div class="card-title">Page views — last 14 days</div>
    <div class="chart">{bars_html}</div>
    <div class="bar-labels">{bar_labels}</div>
  </div>

  <!-- Signup source breakdown -->
  {'<div class="sources">' + ''.join(
      f'<div class="source-pill"><strong>{v}</strong>{k} signups</div>'
      for k, v in src_counts.items()
  ) + '</div>' if src_counts else ''}

  <hr class="divider"/>

  <!-- Traffic sources -->
  <div class="table-card" style="margin-bottom:24px">
    <div class="table-head">
      <span>Where your traffic came from</span>
      <span class="count">{total_views} total views</span>
    </div>
    <table>
      <thead>
        <tr>
          <th>Source</th>
          <th>Visits</th>
          <th>Share</th>
        </tr>
      </thead>
      <tbody>
        {''.join(
          f'<tr>'
          f'<td class="td">{r["source"]}</td>'
          f'<td class="td"><strong style="color:#818cf8">{r["count"]}</strong></td>'
          f'<td class="td tgray">'
          f'<div style="display:flex;align-items:center;gap:8px">'
          f'<div style="width:80px;height:5px;background:rgba(255,255,255,.06);border-radius:3px">'
          f'<div style="width:{int(r["count"]/total_views*100) if total_views else 0}%;height:100%;background:#6366f1;border-radius:3px"></div>'
          f'</div>'
          f'{int(r["count"]/total_views*100) if total_views else 0}%'
          f'</div>'
          f'</td>'
          f'</tr>'
          for r in referrers
        ) if referrers else '<tr><td class="td" colspan="3" style="text-align:center;color:#475569">No traffic data yet.</td></tr>'}
      </tbody>
    </table>
  </div>

  <hr class="divider"/>

  <!-- Waitlist table -->
  <div class="table-card">
    <div class="table-head">
      <span>Waitlist signups</span>
      <span class="count">{total_signups} total</span>
    </div>
    <table>
      <thead>
        <tr>
          <th>Email</th>
          <th>Source</th>
          <th>Signed up</th>
        </tr>
      </thead>
      <tbody>{signups_rows}</tbody>
    </table>
  </div>

  <div class="export">
    <a href="/admin/waitlist/csv?token={token}">Download CSV</a>
  </div>

</div>
</body>
</html>"""

    return HTMLResponse(html)
