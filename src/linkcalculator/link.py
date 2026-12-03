"""High-level link computation shared by the CLI and the web server."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .analysis import LinkResult, analyse
from .geo import haversine_m
from .net import ProviderError
from .providers import Point, Provider
from .utm import from_utm


@dataclass
class LinkRequest:
    a: Point
    b: Point
    h1: float = 2.0
    h2: float = 2.0
    ref: str = "surface"  # surface | ground | abs
    freq_mhz: float = 5800.0
    k: float = 4 / 3
    fresnel: float = 0.6
    step_m: float | None = None
    max_samples: int = 20000


@dataclass
class Corridor:
    heights: np.ndarray  # (n_along, n_cross) float32, NaN = no data
    step_along: float
    step_cross: float
    width_m: float
    origin_xy: tuple[float, float]  # UTM of point A
    along_unit: tuple[float, float]  # unit vector A->B in UTM
    cross_unit: tuple[float, float]  # unit vector to the left of A->B
    utm_zone: int


def path_geometry(provider: Provider, a: Point, b: Point):
    ea, na = provider.to_xy(*a)
    eb, nb = provider.to_xy(*b)
    grid_len = math.hypot(eb - ea, nb - na)
    if grid_len < 1:
        raise ProviderError("Los dos puntos están a menos de 1 m")
    u = ((eb - ea) / grid_len, (nb - na) / grid_len)
    return (ea, na), u, grid_len


def compute_link(provider: Provider, req: LinkRequest, log=lambda *_: None) -> tuple[LinkResult, list[str]]:
    warnings: list[str] = []
    distance = haversine_m(*req.a, *req.b)
    step = req.step_m or provider.resolution_m
    if distance / step > req.max_samples:
        step = distance / req.max_samples
        warnings.append(f"Paso ampliado a {step:.1f} m (> resolución {provider.resolution_m:.0f} m): "
                        f"obstáculos más estrechos pueden no detectarse.")
    (ea, na), u, grid_len = path_geometry(provider, req.a, req.b)
    n = max(1, math.ceil(distance / step))
    f = np.linspace(0, 1, n + 1)
    e = ea + u[0] * grid_len * f
    nn = na + u[1] * grid_len * f
    log(f"Consultando {provider.description}: {n + 1} muestras cada {distance / n:.1f} m…")
    surf = provider.surface_xy(e, nn)
    lat_lon = [from_utm(x, y, provider.utm_zone) for x, y in zip(e, nn)]
    surface = [None if np.isnan(v) else float(v) for v in surf]

    if req.ref == "abs":
        base = [0.0, 0.0]
    elif req.ref == "surface":
        base = [surface[0], surface[-1]]
    elif req.ref == "ground":
        base = provider.ground([req.a, req.b])
    else:
        raise ValueError(f"Referencia desconocida: {req.ref}")
    if any(v is None for v in base):
        raise ProviderError("Sin dato de elevación en uno de los extremos; usa la referencia 'abs'.")

    profile = [(fi * distance, la, lo, h) for fi, (la, lo), h in zip(f.tolist(), lat_lon, surface)]
    res = analyse(profile, base[0] + req.h1, base[1] + req.h2, req.freq_mhz * 1e6, req.k, req.fresnel)
    return res, warnings


def compute_corridor(provider: Provider, a: Point, b: Point, width_m: float = 200.0,
                     max_cells: int = 1_500_000) -> Corridor:
    (ea, na), u, grid_len = path_geometry(provider, a, b)
    v = (-u[1], u[0])
    step = max(provider.resolution_m, math.sqrt(grid_len * width_m / max_cells))
    n_along = int(math.ceil(grid_len / step)) + 1
    n_cross = int(math.ceil(width_m / step)) + 1
    t = np.linspace(0, grid_len, n_along)
    c = np.linspace(-width_m / 2, width_m / 2, n_cross)
    T, C = np.meshgrid(t, c, indexing="ij")
    e = ea + u[0] * T + v[0] * C
    n = na + u[1] * T + v[1] * C
    h = provider.surface_xy(e.ravel(), n.ravel(), step).reshape(n_along, n_cross)
    return Corridor(h.astype(np.float32), grid_len / (n_along - 1), width_m / (n_cross - 1), width_m,
                    (ea, na), u, v, provider.utm_zone)
