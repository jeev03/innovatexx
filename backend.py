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


# >>> REPLACE: load from your sensor database / API instead of this demo list.
_DRAINS = [
    Drain("01", "Silk Board", 12.9177, 77.6238, 88, 30, 34, +5.0, 1.00),
    Drain("02", "Koramangala", 12.9352, 77.6245, 38, 33, 6, +1.0, 1.00),
    Drain("03", "Bellandur", 12.9257, 77.6762, 67, 40, 18, +3.0, 1.00),
]


def get_drains() -> list[Drain]:
    return list(_DRAINS)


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
    gain, out_coef = 0.5, 0.048
    level = d.level_cm
    rows = []
    for i, r in enumerate(rain):
        inflow = r * (STEP_MIN / 60) * gain
        outflow = out_coef * level * d.blockage
        if i > 0:
            level = max(0.0, level + inflow - outflow)
        pct = level / CAPACITY_CM * 100
        street_depth = max(0.0, level - CAPACITY_CM) * 1.5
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
    """Past 120 min of readings (demo: smooth curve into the current level)."""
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
