"""FloodWatch - Bengaluru Urban Flood Nowcasting (Streamlit front end)."""
from datetime import datetime

import pandas as pd
import plotly.graph_objects as go
import pydeck as pdk
import streamlit as st

import backend as bk
from streamlit_autorefresh import st_autorefresh

st.set_page_config(page_title="FloodWatch · Bengaluru Nowcast", page_icon="🌊", layout="wide")

# --------------------------------------------------------------------------- #
# Design tokens + CSS
# --------------------------------------------------------------------------- #
NAVY, BLUE = "#0F2A5C", "#1550C8"
RISK = {
    "Critical": dict(fg="#B42332", bg="#FDE8EA", line="#F5B5BB", rgb=[196, 40, 56]),
    "Warning": dict(fg="#8A5A00", bg="#FFF1CC", line="#F2D58A", rgb=[196, 138, 20]),
    "Safe": dict(fg="#17794D", bg="#DDF4E8", line="#A8DFC3", rgb=[28, 140, 90]),
}

st.markdown(
    """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
:root { --text:#0F1B3D; --muted:#5A6684; --sub:#4A5675; }   /* <- edit text colours here */
html, body, [class*="css"], .stApp { font-family: 'Inter', sans-serif; color: var(--text); }
.stApp p, .stApp label, .stApp li, [data-testid="stWidgetLabel"] p,
[data-testid="stSidebar"] p, [data-testid="stSidebar"] label, [data-testid="stSidebar"] h3 { color: var(--text); }
[data-testid="stCaptionContainer"] { color: var(--muted); }
.stApp { background: #F3F6FC; }
.block-container { max-width: 1080px; padding-top: 1.2rem; padding-bottom: 3rem; }
header[data-testid="stHeader"] { background: transparent; }
#MainMenu, footer { visibility: hidden; }

.fw-brand { display:flex; align-items:center; gap:12px; margin-bottom:6px; }
.fw-logo { width:42px; height:42px; border-radius:11px; background:#0F2A5C; color:#fff;
           display:flex; align-items:center; justify-content:center; font-size:22px; }
.fw-brand b { font-size:17px; color:var(--text); display:block; line-height:1.1; }
.fw-brand span { font-size:12px; color:var(--muted); }
.fw-eyebrow { font-size:11px; font-weight:600; color:#1550C8; letter-spacing:.04em; margin-top:14px; }
.fw-live { color:#17794D; }
.fw-title { font-size:34px; font-weight:800; color:var(--text); margin:2px 0 0; letter-spacing:-.02em; }
.fw-sub { font-size:14px; color:var(--sub); margin-bottom:14px; }

.fw-card { background:#fff; border:1px solid #E3E9F4; border-radius:16px; padding:16px 18px; margin-bottom:14px; }
.fw-banner { display:flex; align-items:center; gap:14px; border-radius:14px; padding:14px 16px; margin-bottom:14px; border:1px solid; }
.fw-banner .ic { width:34px; height:34px; border-radius:9px; background:#fff; display:flex; align-items:center; justify-content:center; font-size:16px; }
.fw-banner b { display:block; font-size:15px; }
.fw-banner small { font-size:12.5px; opacity:.85; }

.fw-badge { display:inline-block; font-size:11.5px; font-weight:700; padding:3px 11px; border-radius:7px; border:1px solid; }
.fw-row { display:flex; justify-content:space-between; align-items:center; }
.fw-node { background:#EAF0FD; color:#1550C8; font-weight:700; font-size:12px; border-radius:8px; padding:5px 8px; margin-right:10px; }
.fw-name { font-size:19px; font-weight:700; color:var(--text); }
.fw-muted { font-size:12px; color:var(--muted); }
.fw-bar { height:7px; background:#E7ECF6; border-radius:6px; overflow:hidden; margin:6px 0 10px; }
.fw-bar > div { height:100%; border-radius:6px; }
.fw-kpis { display:flex; gap:12px; }
.fw-kpi { flex:1; background:#F3F6FC; border-radius:12px; padding:10px 14px; }
.fw-kpi small { color:var(--muted); font-size:12px; }
.fw-kpi div { font-size:26px; font-weight:800; color:var(--text); }
.fw-push { background:#0F2A5C; border-radius:18px; padding:16px; color:#fff; margin-bottom:18px; }
.fw-push .hd { font-size:11px; opacity:.8; margin-bottom:10px; }
.fw-push .box { background:#fff; color:var(--text); border-radius:12px; padding:12px 14px; }
.fw-alert { background:#fff; border:1px solid #E3E9F4; border-radius:14px; padding:12px 14px; margin-bottom:10px;
            display:flex; align-items:center; gap:12px; }
.fw-alert .dot { width:34px; height:34px; border-radius:9px; display:flex; align-items:center; justify-content:center; font-size:15px; }
.fw-alert .t { flex:1; } .fw-alert .t b { font-size:14px; color:var(--text); display:block; }
.fw-alert .t small { color:var(--muted); font-size:12px; }
.fw-alert .r { text-align:right; font-size:11px; color:var(--muted); }
.fw-note { background:#E8EEFB; border-radius:10px; padding:10px 14px; font-size:13px; color:#27407F; margin:10px 0; }
.fw-foot { text-align:center; font-size:12px; color:#7A86A0; margin-top:6px; }

div.stButton > button, div[data-testid="stFormSubmitButton"] > button {
    background:#1550C8; color:#fff; border:0; border-radius:12px; padding:.7rem 1rem; font-weight:700; width:100%; }
div.stButton > button:hover, div[data-testid="stFormSubmitButton"] > button:hover { background:#0F3FA3; color:#fff; }
button[data-baseweb="tab"] { font-weight:600; font-size:15px; }
</style>
""",
    unsafe_allow_html=True,
)


def html(s: str) -> None:
    """Render HTML without markdown treating indented lines as code."""
    st.markdown("\n".join(line.strip() for line in s.splitlines()), unsafe_allow_html=True)


def badge(risk: str) -> str:
    c = RISK[risk]
    return f'<span class="fw-badge" style="color:{c["fg"]};background:{c["bg"]};border-color:{c["line"]}">{risk}</span>'


def header(eyebrow: str, title: str, sub: str, live: bool = True) -> None:
    dot = ' <span class="fw-live">● LIVE</span>' if live else ""
    html(
        f"""
        <div class="fw-brand"><div class="fw-logo">〰</div>
        <div><b>FloodWatch</b><span>Bengaluru Nowcast</span></div></div>
        <div class="fw-eyebrow">{eyebrow}{dot}</div>
        <div class="fw-title">{title}</div>
        <div class="fw-sub">{sub}</div>
        """
    )


# --------------------------------------------------------------------------- #
# State + sidebar controls
# --------------------------------------------------------------------------- #
if "reports" not in st.session_state:
    st.session_state.reports = []

with st.sidebar:
    st.markdown("### 🌧️ Nowcast controls")
    horizon = st.slider("Forecast lead time (minutes)", 0, 180, 0, step=15,
                        help="0 = now. Drag to see projected flooding up to 3 hours ahead.")
    storm = st.slider("Rainfall intensity multiplier", 0.5, 2.0, 1.0, 0.1,
                      help="Scales the radar rainfall nowcast to test what-if scenarios.")
    auto = st.toggle("Auto-refresh sensors (30 s)", value=True)
    if auto:
        st_autorefresh(interval=30_000, key="fw_refresh")
    status = bk.data_status()
    if status["mode"] == "live":
        age = status["max_age_min"]
        stale = age is not None and age > 10
        st.markdown(
            f"{'🟠' if stale else '🟢'} **Live · ThingSpeak** ({status['live']}/{status['total']} sensors)"
            + (f"  \nLast reading {age:.0f} min ago" if age is not None else "")
        )
        if stale:
            st.warning("Sensor data is more than 10 minutes old.")
    elif status["configured"]:
        st.error("ThingSpeak is configured but unreachable. Showing demo data.")
    else:
        st.info("Demo data. Add ThingSpeak details in secrets to go live.")
    for e in status["errors"]:
        st.caption(f"⚠️ {e}")

DEMO = status["mode"] != "live"
snap = bk.snapshot(storm, horizon)
snap_now = bk.snapshot(storm, 0)
worst = max(snap, key=lambda s: s["pct"])
drain_by_name = {d.name: d for d in bk.get_drains()}

tab_map, tab_sensor, tab_report, tab_alert = st.tabs(
    ["🗺️ Live Map", "📈 Sensor Data", "📝 Report Flood", "🔔 Alert Feed"]
)

# --------------------------------------------------------------------------- #
# 1. LIVE MAP
# --------------------------------------------------------------------------- #
with tab_map:
    header("BENGALURU OPERATIONS", "Live Flood Map", "Street-level flood risk and drain conditions.")

    names = [s["name"] for s in snap]
    pick = st.selectbox("🔍 Search street or junction", names, index=names.index(worst["name"]))
    sel = next(s for s in snap if s["name"] == pick)

    when = "now" if horizon == 0 else f"in {horizon} min"
    rc = RISK[worst["risk"]]
    label = {"Critical": "High Flood Risk", "Warning": "Flood Warning", "Safe": "No Flood Risk"}[worst["risk"]]
    html(
        f"""
        <div class="fw-banner" style="background:{rc['bg']};border-color:{rc['line']};color:{rc['fg']}">
        <div class="ic">⚠️</div>
        <div style="flex:1"><b>{label}</b>
        <small>{worst['name']} Drain at {worst['pct']:.0f}% capacity · {when}</small></div></div>
        """
    )

    # citizen reports + drains on the map
    pts = pd.DataFrame(
        [
            dict(lon=s["lon"], lat=s["lat"], name=s["name"], risk=s["risk"],
                 pct=f"{s['pct']:.0f}%", color=RISK[s["risk"]]["rgb"] + [230],
                 radius=420 + s["pct"] * 6 if s["risk"] != "Safe" else 380)
            for s in snap
        ]
    )
    layers = [
        pdk.Layer("ScatterplotLayer", pts, get_position="[lon, lat]", get_fill_color="color",
                  get_radius="radius", pickable=True, opacity=0.25, stroked=True,
                  get_line_color="color", line_width_min_pixels=2),
        pdk.Layer("ScatterplotLayer", pts, get_position="[lon, lat]", get_fill_color="color",
                  get_radius=140, pickable=True),
        pdk.Layer("TextLayer", pts, get_position="[lon, lat]", get_text="name", get_size=14,
                  get_color=[15, 27, 61, 255], get_pixel_offset=[0, -26], font_weight=700),
    ]
    if st.session_state.reports:
        rep = pd.DataFrame(st.session_state.reports)
        layers.append(pdk.Layer("ScatterplotLayer", rep, get_position="[lon, lat]",
                                get_fill_color=[110, 80, 200, 220], get_radius=220, pickable=True))

    route = st.session_state.get("route")
    if route and route.get("horizon_min") == horizon:
        layers.append(pdk.Layer("PathLayer", [dict(path=route["coords"])], get_path="path",
                                get_color=[28, 140, 90], width_min_pixels=5))
        if route["direct_path"] != route["safe_path"]:
            layers.append(pdk.Layer("PathLayer", [dict(path=route["direct_coords"])], get_path="path",
                                    get_color=[196, 40, 56, 160], width_min_pixels=3))

    st.pydeck_chart(
        pdk.Deck(
            layers=layers,
            initial_view_state=pdk.ViewState(latitude=12.9260, longitude=77.6400, zoom=11.2, pitch=0),
            map_style="light",
            tooltip={"text": "{name}\nRisk: {risk}\nCapacity: {pct}"},
        ),
        use_container_width=True,
    )
    html(
        f"""<div class="fw-muted">● <span style="color:#17794D">Safe</span> &nbsp; ● <span style="color:#8A5A00">Warning</span>
        &nbsp; ● <span style="color:#B42332">Critical</span> &nbsp; ● <span style="color:#6E50C8">Citizen report</span>
        &nbsp;·&nbsp; {'Demo data' if DEMO else 'Live sensor data'}</div>"""
    )

    rc = RISK[sel["risk"]]
    avoid = (
        '<span class="fw-badge" style="color:#B42332;background:#FDE8EA;border-color:#F5B5BB">Avoid Route</span>'
        if sel["risk"] == "Critical" else badge(sel["risk"])
    )
    depth_txt = f"{sel['street_depth_cm']:.0f} cm" if sel["street_depth_cm"] > 0 else "Dry"
    html(
        f"""
        <div class="fw-card" style="margin-top:14px">
        <div class="fw-row"><div><div class="fw-name">{sel['name']} Junction</div>
        <div class="fw-muted">NODE {drain_by_name[sel['name']].node_id} · MONITORED DRAIN</div></div>{avoid}</div>
        <div class="fw-kpis" style="margin-top:12px">
        <div class="fw-kpi"><small>Drain water level</small><div style="color:{rc['fg']}">{sel['pct']:.0f}%</div></div>
        <div class="fw-kpi"><small>Rain intensity</small><div>{sel['rain_mm_hr']:.0f} mm/hr</div></div>
        <div class="fw-kpi"><small>Street flood depth</small><div>{depth_txt}</div></div>
        </div></div>
        """
    )

    # 0-3 h projection for the selected junction
    fc = bk.simulate_drain(drain_by_name[sel["name"]], storm)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=fc["minutes"], y=fc["pct"], mode="lines+markers", name="Drain capacity %",
                             line=dict(color=BLUE, width=3), fill="tozeroy", fillcolor="rgba(21,80,200,.08)"))
    fig.add_hline(y=100, line_dash="dot", line_color="#B42332", annotation_text="Surcharge → street flooding")
    fig.add_vline(x=horizon, line_color="#0F2A5C", line_width=1)
    fig.update_layout(title="0–3 hour projection", height=260, margin=dict(l=10, r=10, t=40, b=30),
                      xaxis_title="Minutes ahead", yaxis_title="% capacity", paper_bgcolor="#fff",
                      plot_bgcolor="#fff", font=dict(family="Inter"))
    st.plotly_chart(fig, use_container_width=True)

    # Flood-safe routing
    with st.expander("🧭 Flood-safe route planner (navigation API utility)"):
        j = bk.junction_names()
        c1, c2 = st.columns(2)
        o = c1.selectbox("From", j, index=j.index("Koramangala"))
        d = c2.selectbox("To", j, index=j.index("Electronic City"))
        if st.button("Find safe route"):
            if o == d:
                st.warning("Choose two different junctions.")
            else:
                st.session_state.route = bk.safe_route(o, d, storm, horizon)
                st.rerun()
        r = st.session_state.get("route")
        if r:
            st.success(f"Safe route: {' → '.join(r['safe_path'])} ({r['safe_km']} km)")
            if r["avoided"]:
                st.info(f"Avoids flooded junction(s): {', '.join(r['avoided'])}. "
                        f"Direct route would be {r['direct_km']} km.")
            if r["flooded_on_safe"]:
                st.error(f"No fully dry route exists. Flooded: {', '.join(r['flooded_on_safe'])}.")
            with st.expander("JSON response (what an API would return)"):
                st.json(r)

# --------------------------------------------------------------------------- #
# 2. SENSOR DATA
# --------------------------------------------------------------------------- #
with tab_sensor:
    header("IOT MONITOR", "Sensor Data", "Ultrasonic water levels and rain gauges.")
    for s in snap_now:
        d = drain_by_name[s["name"]]
        c = RISK[s["risk"]]
        html(
            f"""
            <div class="fw-card">
            <div class="fw-row"><div style="display:flex;align-items:center">
            <span class="fw-node">{d.node_id}</span><span class="fw-name">{s['name']}</span></div>{badge(s['risk'])}</div>
            <div class="fw-row" style="margin-top:12px"><span class="fw-muted">Water level</span>
            <b style="color:{c['fg']}">{s['level_cm']:.0f} cm · {s['pct']:.0f}%</b></div>
            <div class="fw-bar"><div style="width:{min(s['pct'],100)}%;background:{c['fg']}"></div></div>
            <div class="fw-row"><span class="fw-muted" style="color:{c['fg']}">{'↑ +' if d.trend_10m >= 0 else '↓ '}{d.trend_10m:.0f} cm in 10 mins</span>
            <span class="fw-muted">{s['rain_mm_hr']:.0f} mm/hr rain</span></div>
            </div>
            """
        )
        h = bk.history(d)
        f = go.Figure(go.Scatter(x=h["minutes"], y=h["level_cm"], mode="lines", line=dict(color=c["fg"], width=2),
                                 fill="tozeroy", fillcolor=c["bg"]))
        f.update_layout(height=110, margin=dict(l=0, r=0, t=0, b=0), paper_bgcolor="rgba(0,0,0,0)",
                        plot_bgcolor="rgba(0,0,0,0)", showlegend=False,
                        xaxis=dict(tickvals=[-120, -60, 0], ticktext=["2h ago", "1h ago", "Now"], showgrid=False),
                        yaxis=dict(visible=False, range=[0, d.capacity_cm * 1.1]))
        st.plotly_chart(f, use_container_width=True, key=f"spark_{d.node_id}")
    html(f'<div class="fw-foot">{len(snap_now)} monitored drains · {"Demo readings" if DEMO else "Live ThingSpeak readings"}</div>')

# --------------------------------------------------------------------------- #
# 3. REPORT FLOOD
# --------------------------------------------------------------------------- #
with tab_report:
    header("CITIZEN REPORTING", "Report Flood", "Help others avoid waterlogged streets.", live=False)
    with st.form("report_form", clear_on_submit=True):
        st.markdown("**📍 Location**")
        loc = st.selectbox("Junction (auto-detected by GPS on mobile)", [s["name"] for s in snap_now],
                           label_visibility="collapsed")
        st.markdown("**How deep is the water?**")
        depth = st.radio(
            "Choose the closest match.",
            ["Ankle Deep — Shallow", "Knee Deep — Hard to pass", "Road Blocked — Not passable"],
            index=1,
        )
        st.markdown("**Photo** (optional)")
        photo = st.file_uploader("Take a photo or choose one from your gallery", type=["jpg", "jpeg", "png"])
        st.markdown('<div class="fw-note">🛡️ Stay on dry ground when reporting.</div>', unsafe_allow_html=True)
        sent = st.form_submit_button("Submit Flood Alert")
    if sent:
        d = drain_by_name[loc]
        st.session_state.reports.append(
            dict(name=f"Citizen report · {loc}", lat=d.lat + 0.003, lon=d.lon + 0.003, risk=depth.split(" —")[0],
                 pct="reported", time=datetime.now().strftime("%H:%M"), photo=bool(photo))
        )
        st.success("Flood alert submitted. It now appears on the Live Map as a citizen report.")
    html('<div class="fw-foot">Demo form · Reports are stored for this session only</div>')

# --------------------------------------------------------------------------- #
# 4. ALERT FEED
# --------------------------------------------------------------------------- #
with tab_alert:
    header("BENGALURU ALERT CENTER", "Flood Alerts", "Rapid updates from monitored drains.", live=False)
    top = max(snap_now, key=lambda s: s["pct"])
    html(
        f"""
        <div class="fw-push"><div class="hd">🔔 PUSH NOTIFICATION PREVIEW</div>
        <div class="box"><div class="fw-row"><b style="font-size:13px">🌊 FloodWatch</b><span class="fw-muted">now</span></div>
        <div style="color:#B42332;font-weight:700;margin:6px 0 2px">⚠ High Flood Risk: {top['name']}</div>
        <div style="font-size:13px">{top['name']} Drain is at {top['pct']:.0f}% and rising fast. Avoid this route.</div></div></div>
        <div class="fw-row"><div class="fw-name" style="font-size:20px">Alert history</div>
        <span class="fw-badge" style="color:#1550C8;background:#EAF0FD;border-color:#CFDcf7">Today</span></div>
        <div style="height:10px"></div>
        """
    )
    history_items = [
        ("Silk Board Junction", "88% full · Rising fast", "9:41 AM", "Critical", "⚠️"),
        ("Bellandur", "67% full · Moderate rain", "9:34 AM", "Warning", "💧"),
        ("Silk Board Junction", "Water level crossed 70%", "9:18 AM", "Warning", "💧"),
        ("Koramangala", "Water level back in safe range", "8:56 AM", "Safe", "✅"),
    ]
    for name, msg, t, risk, ic in history_items:
        c = RISK[risk]
        html(
            f"""
            <div class="fw-alert"><div class="dot" style="background:{c['bg']}">{ic}</div>
            <div class="t"><b>{name}</b><small>{msg}</small></div>
            <div class="r">{t}<br>{badge(risk)}</div></div>
            """
        )
    html('<div class="fw-foot">🔔 Alert history is sample data · The push preview above uses live readings</div>')
