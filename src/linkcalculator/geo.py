"""Geodesy and radio-path geometry helpers (stdlib only)."""

from __future__ import annotations

import math

EARTH_RADIUS_M = 6_371_008.8
SPEED_OF_LIGHT = 299_792_458.0


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def intermediate_point(lat1: float, lon1: float, lat2: float, lon2: float, f: float) -> tuple[float, float]:
    """Point at fraction ``f`` (0..1) along the great circle from 1 to 2."""
    p1, l1, p2, l2 = map(math.radians, (lat1, lon1, lat2, lon2))
    delta = haversine_m(lat1, lon1, lat2, lon2) / EARTH_RADIUS_M
    if delta == 0:
        return lat1, lon1
    a = math.sin((1 - f) * delta) / math.sin(delta)
    b = math.sin(f * delta) / math.sin(delta)
    x = a * math.cos(p1) * math.cos(l1) + b * math.cos(p2) * math.cos(l2)
    y = a * math.cos(p1) * math.sin(l1) + b * math.cos(p2) * math.sin(l2)
    z = a * math.sin(p1) + b * math.sin(p2)
    return math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))


def sample_path(lat1: float, lon1: float, lat2: float, lon2: float, step_m: float) -> list[tuple[float, float, float]]:
    """Points along the path every ``step_m`` metres, endpoints included.

    Returns ``(distance_m, lat, lon)`` tuples.
    """
    total = haversine_m(lat1, lon1, lat2, lon2)
    n = max(1, math.ceil(total / step_m))
    out = []
    for i in range(n + 1):
        f = i / n
        lat, lon = intermediate_point(lat1, lon1, lat2, lon2, f)
        out.append((f * total, lat, lon))
    return out


def earth_bulge_m(d1: float, d2: float, k: float) -> float:
    """Height of the Earth's bulge at a point d1/d2 metres from each end.

    ``k`` is the effective-Earth-radius factor (4/3 for standard refraction).
    """
    return d1 * d2 / (2 * k * EARTH_RADIUS_M)


def fresnel_radius_m(d1: float, d2: float, freq_hz: float, zone: int = 1) -> float:
    """Radius of the n-th Fresnel zone at a point d1/d2 metres from each end."""
    if d1 <= 0 or d2 <= 0:
        return 0.0
    wavelength = SPEED_OF_LIGHT / freq_hz
    return math.sqrt(zone * wavelength * d1 * d2 / (d1 + d2))


def fspl_db(distance_m: float, freq_hz: float) -> float:
    """Free-space path loss in dB."""
    return 20 * math.log10(distance_m) + 20 * math.log10(freq_hz) - 147.55
