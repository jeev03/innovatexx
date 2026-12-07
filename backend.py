"""
FloodWatch backend
==================
Urban flood nowcasting: rainfall nowcast  ->  drain network  ->  street flooding  ->  safe routing.

This is a lightweight, self-contained reference model so the app runs out of the box.
Replace the pieces marked  # >>> REPLACE  with your real backend (radar nowcast, DEM runoff,
SWMM / graph hydraulics, live IoT feed). Keep the function signatures and the Streamlit UI
(app.py) will keep working unchanged.

Public API used by app.py
-------------------------
get_drains()                       -> list[Drain]
simulate_drain(drain, storm_scale) -> DataFrame (0-180 min forecast, 15 min step)
history(drain)                     -> DataFrame (last 120 min)
snapshot(storm_scale, horizon_min) -> list[dict]  (state of every drain at a lead time)
safe_route(origin, dest, ...)      -> dict (JSON-serialisable, ready to expose as an API)
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import networkx as nx
import numpy as np
import pandas as pd
import requests
import streamlit as st

STEP_MIN = 15
HORIZON_MIN = 180
CAPACITY_CM = 100.0  # full-pipe water level


# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #
@dataclass
class Drain:
    node_id: str
    name: str
    lat: float
    lon: float
    level_cm: float       # current water level in the drain (IoT ultrasonic sensor)
    start_cm: float       # level 2 h ago (for trend chart)
    rain_mm_hr: float     # current rain intensity over the catchment
    trend_10m: float      # cm change in last 10 minutes
    blockage: float = 1.0  # 1.0 = clear pipe, <1.0 = partially blocked
    capacity_cm: float = CAPACITY_CM  # drain depth = 100 % full
    hist: pd.DataFrame | None = None  # real past readings (live mode)
    live: bool = False                # True when values come from ThingSpeak
    age_min: float | None = None      # minutes since last sensor reading
    error: str | None = None


# >>> REPLACE: load from your sensor database / API instead of this demo list.
_DRAINS = [
    Drain("01", "Silk Board", 12.9177, 77.6238, 88, 30, 34, +5.0, 1.00),
    Drain("02", "Koramangala", 12.9352, 77.6245, 38, 33, 6, +1.0, 1.00),
    Drain("03", "Bellandur", 12.9257, 77.6762, 67, 40, 18, +3.0, 1.00),
]


# --------------------------------------------------------------------------- #
# ThingSpeak live data
# --------------------------------------------------------------------------- #
def _cfg() -> list[dict]:
    """Read drain/channel config from .streamlit/secrets.toml (or Streamlit Cloud secrets)."""
    try:
        return [dict(x) for x in st.secrets["thingspeak"]["drains"]]
    except Exception:
        return []


def _fetch_feed_raw(channel_id: str, api_key: str, results: int = 300) -> list[dict]:
    url = f"https://api.thingspeak.com/channels/{channel_id}/feeds.json"
    params = {"results": results}
    if api_key:
        params["api_key"] = api_key
    r = requests.get(url, params=params, timeout=8)
    r.raise_for_status()
    return r.json().get("feeds", [])


# cached 20 s so many reruns don't hammer the ThingSpeak API
_fetch_feed = st.cache_data(ttl=20, show_spinner=False)(_fetch_feed_raw)


def _live_drain(c: dict) -> Drain:
    feeds = _fetch_feed(str(c["channel_id"]), str(c.get("read_api_key", "")))
    if not feeds:
        raise ValueError("channel has no data")
    df = pd.DataFrame(feeds)
    df["t"] = pd.to_datetime(df["created_at"], utc=True)

    depth = float(c.get("drain_depth_cm", CAPACITY_CM))
    lvl = pd.to_numeric(df[c["level_field"]], errors="coerce")
    if c.get("reading_is_distance", False):  # ultrasonic: distance sensor -> water surface
        lvl = depth - lvl
    df["level"] = lvl.clip(lower=0, upper=depth * 1.3)
    df = df.dropna(subset=["level"])
    if df.empty:
        raise ValueError(f"no numeric values in {c['level_field']}")

    now = pd.Timestamp.now(tz="UTC")
    last_t, cur = df.t.iloc[-1], float(df.level.iloc[-1])
    win = df[df.t >= now - pd.Timedelta(hours=2)]
    if len(win) < 2:
        win = df.tail(12)
    hist = pd.DataFrame({"minutes": (win.t - now).dt.total_seconds() / 60, "level_cm": win.level.values})

    earlier = df[df.t <= last_t - pd.Timedelta(minutes=10)]
    trend = cur - float(earlier.level.iloc[-1]) if len(earlier) else 0.0

    rain = 0.0
    if c.get("rain_field"):
        rr = pd.to_numeric(df[c["rain_field"]], errors="coerce").dropna()
        rain = float(rr.iloc[-1]) if len(rr) else 0.0

    return Drain(
        node_id=str(c.get("node_id", c["channel_id"])),
        name=c["name"], lat=float(c["lat"]), lon=float(c["lon"]),
        level_cm=round(cur, 1), start_cm=float(win.level.iloc[0]), rain_mm_hr=rain,
        trend_10m=round(trend, 1), blockage=float(c.get("blockage", 1.0)),
        capacity_cm=depth, hist=hist, live=True,
        age_min=round((now - last_t).total_seconds() / 60, 1),
    )


def get_drains() -> list[Drain]:
    """Live ThingSpeak drains if configured; otherwise (or on error) demo drains."""
    cfg = _cfg()
    if not cfg:
        return list(_DRAINS)
    demo = {d.name: d for d in _DRAINS}
    out = []
    for c in cfg:
        try:
            out.append(_live_drain(c))
        except Exception as e:  # keep the app up if one sensor/channel fails
            fb = demo.get(c.get("name"))
            if fb is not None:
                fb = Drain(**{**fb.__dict__, "error": str(e)})
                out.append(fb)
    return out or list(_DRAINS)


def data_status() -> dict:
    ds = get_drains()
    live = [d for d in ds if d.live]
    ages = [d.age_min for d in live if d.age_min is not None]
    return dict(
        mode="live" if live else "demo",
        live=len(live), total=len(ds),
        max_age_min=max(ages) if ages else None,
        errors=[f"{d.name}: {d.error}" for d in ds if d.error],
        configured=bool(_cfg()),
    )


# --------------------------------------------------------------------------- #
# Risk helpers
# --------------------------------------------------------------------------- #
def risk_from_pct(pct: float) -> str:
    if pct >= 80:
        return "Critical"
    if pct >= 60:
        return "Warning"
    return "Safe"


def depth_label(depth_cm: float) -> str:
    if depth_cm <= 0:
        return "Dry"
    if depth_cm < 15:
        return "Ankle deep"
    if depth_cm < 50:
        return "Knee deep"
    return "Road blocked"


# --------------------------------------------------------------------------- #
# Rainfall nowcast + drainage model
# --------------------------------------------------------------------------- #
def rainfall_nowcast(base_mm_hr: float, storm_scale: float = 1.0) -> np.ndarray:
    """Rain intensity (mm/hr) for t = 0..180 min.

    >>> REPLACE: feed Doppler-radar nowcast (e.g. optical-flow / ConvLSTM) here.
    Demo: a storm cell that intensifies, peaks near +60 min and fades.
    """
    t = np.arange(0, HORIZON_MIN + 1, STEP_MIN)
    mult = 1 + 0.5 * np.exp(-(((t - 60) / 40) ** 2))
    mult = mult / mult[0]  # t=0 equals the observed intensity
    fade = np.clip(1 - (t - 120) / 120, 0.4, 1.0)
    return base_mm_hr * storm_scale * mult * np.where(t > 120, fade, 1.0)


def simulate_drain(d: Drain, storm_scale: float = 1.0) -> pd.DataFrame:
    """Route rainfall volume through one drain node (simple storage balance).

    level[t+1] = level[t] + inflow(rain) - outflow(level, blockage)
    Water above CAPACITY_CM surcharges onto the street -> depth in cm.

    >>> REPLACE: swap for the DEM runoff + directed-graph hydraulic solver.
    """
    rain = rainfall_nowcast(d.rain_mm_hr, storm_scale)
    cap = d.capacity_cm
    gain, out_coef = 0.5 * cap / CAPACITY_CM, 0.048
    level = d.level_cm
    rows = []
    for i, r in enumerate(rain):
        inflow = r * (STEP_MIN / 60) * gain
        outflow = out_coef * level * d.blockage
        if i > 0:
            level = max(0.0, level + inflow - outflow)
        pct = level / cap * 100
        street_depth = max(0.0, level - cap) * 1.5
        rows.append(
            dict(
                minutes=i * STEP_MIN,
                rain_mm_hr=round(float(r), 1),
                level_cm=round(level, 1),
                pct=round(pct, 1),
                street_depth_cm=round(street_depth, 1),
                risk=risk_from_pct(pct),
            )
        )
    return pd.DataFrame(rows)


def history(d: Drain) -> pd.DataFrame:
    """Past 120 min of readings (real ThingSpeak data in live mode, synthetic in demo)."""
    if d.hist is not None:
        return d.hist
    rng = np.random.default_rng(int(d.node_id))
    mins = np.arange(-120, 1, STEP_MIN)
    frac = (mins + 120) / 120
    lvl = d.start_cm + (d.level_cm - d.start_cm) * frac ** 1.4
    lvl = lvl + rng.normal(0, 0.8, len(mins))
    lvl[-1] = d.level_cm
    return pd.DataFrame({"minutes": mins, "level_cm": np.clip(lvl, 0, None)})


def snapshot(storm_scale: float = 1.0, horizon_min: int = 0) -> list[dict]:
    """State of every monitored drain at a chosen lead time (0-180 min)."""
    idx = int(round(horizon_min / STEP_MIN))
    out = []
    for d in get_drains():
        row = simulate_drain(d, storm_scale).iloc[idx]
        out.append(
            dict(
                node_id=d.node_id,
                name=d.name,
                lat=d.lat,
                lon=d.lon,
                level_cm=float(row.level_cm),
                pct=float(row.pct),
                risk=row.risk,
                rain_mm_hr=float(row.rain_mm_hr),
                street_depth_cm=float(row.street_depth_cm),
                trend_10m=d.trend_10m if horizon_min == 0 else None,
            )
        )
    return out


# --------------------------------------------------------------------------- #
# Flood-safe routing  (API utility for navigation apps / emergency services)
# --------------------------------------------------------------------------- #
def _haversine_km(a, b) -> float:
    r = 6371.0
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dphi = p2 - p1
    dl = math.radians(b[1] - a[1])
    h = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


# >>> REPLACE: build from OSM / your road network.
_JUNCTIONS = {
    "Silk Board": (12.9177, 77.6238),
    "Koramangala": (12.9352, 77.6245),
    "Bellandur": (12.9257, 77.6762),
    "BTM Layout": (12.9166, 77.6101),
    "HSR Layout": (12.9116, 77.6474),
    "Indiranagar": (12.9784, 77.6408),
    "Electronic City": (12.8452, 77.6602),
    "Marathahalli": (12.9591, 77.6974),
}
_ROADS = [
    ("Silk Board", "Koramangala"),
    ("Silk Board", "BTM Layout"),
    ("Silk Board", "HSR Layout"),
    ("Silk Board", "Electronic City"),
    ("BTM Layout", "Koramangala"),
    ("BTM Layout", "HSR Layout"),
    ("HSR Layout", "Bellandur"),
    ("Koramangala", "Indiranagar"),
    ("Koramangala", "HSR Layout"),
    ("Bellandur", "Marathahalli"),
    ("Indiranagar", "Marathahalli"),
    ("HSR Layout", "Electronic City"),
]


def junction_names() -> list[str]:
    return sorted(_JUNCTIONS)


def junction_coords(name: str) -> tuple[float, float]:
    return _JUNCTIONS[name]


def safe_route(origin: str, dest: str, storm_scale: float = 1.0, horizon_min: int = 0) -> dict:
    """Shortest route that avoids junctions forecast to flood at `horizon_min`."""
    risk = {s["name"]: s["risk"] for s in snapshot(storm_scale, horizon_min)}
    penalty = {"Critical": 1000.0, "Warning": 1.6, "Safe": 1.0}

    def build(avoid: bool) -> nx.Graph:
        g = nx.Graph()
        for a, b in _ROADS:
            km = _haversine_km(_JUNCTIONS[a], _JUNCTIONS[b])
            w = km * (max(penalty[risk.get(a, "Safe")], penalty[risk.get(b, "Safe")]) if avoid else 1)
            g.add_edge(a, b, weight=w, km=km)
        return g

    def path_km(g, p):
        return sum(g[u][v]["km"] for u, v in zip(p, p[1:]))

    direct = nx.shortest_path(build(False), origin, dest, weight="weight")
    safe = nx.shortest_path(build(True), origin, dest, weight="weight")
    g0 = build(False)
    return dict(
        origin=origin,
        dest=dest,
        horizon_min=horizon_min,
        direct_path=direct,
        direct_km=round(path_km(g0, direct), 1),
        safe_path=safe,
        safe_km=round(path_km(g0, safe), 1),
        avoided=[n for n in direct if risk.get(n) == "Critical" and n not in safe],
        flooded_on_safe=[n for n in safe if risk.get(n) == "Critical"],
        coords=[list(_JUNCTIONS[n])[::-1] for n in safe],  # [lon, lat] for map layers
        direct_coords=[list(_JUNCTIONS[n])[::-1] for n in direct],
    )
