"""Elevation sources: Digital Surface Models (MDS) and terrain models (MDT).

ICGC - Cloud-Optimized GeoTIFFs on https://datacloud.icgc.cat (EPSG:25831, 1 m):
       MDS ``model-superficies-lidar-catalunya-1m`` (LiDAR 2021-2023) or the yearly
       photogrammetric ``model-superficies-correlacio-catalunya-1m-YYYY``;
       MDT ``model-elevacions-terreny-lidar-catalunya-1m``. Read by HTTP ranges.
IGN  - WCS 2.0.1 https://wcs-mds.idee.es/mds coverage ``mds05`` (MDS 5 m, first PNOA
       LiDAR coverage), in EPSG:25830 tiles; MDT from
       https://servicios.idee.es/wcs-inspire/mdt coverage ``Elevacion4258_5``.
"""

from __future__ import annotations

import math
import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np

from .net import ProviderError, http_get, http_get_range  # noqa: F401  (re-exported)
from .utm import to_utm

NODATA_FLOOR = -1000.0

Point = tuple[float, float]  # (lat, lon)


# --------------------------------------------------------------------------- #
# ASCII grid (ESRI .asc) parsing
# --------------------------------------------------------------------------- #

@dataclass
class AscGrid:
    ncols: int
    nrows: int
    xll: float
    yll: float
    dx: float
    dy: float
    nodata: float | None
    rows: list[list[float]]  # rows[0] is the northernmost row

    def value_at(self, y: float, x: float) -> float | None:
        """Nearest-cell value at (northing/lat, easting/lon), or None."""
        col = math.floor((x - self.xll) / self.dx)
        row = self.nrows - 1 - math.floor((y - self.yll) / self.dy)
        if not (0 <= col < self.ncols and 0 <= row < self.nrows):
            return None
        v = self.rows[row][col]
        if (self.nodata is not None and v == self.nodata) or v < NODATA_FLOOR:
            return None
        return v


def parse_asc(payload: bytes | str) -> AscGrid:
    """Parse an ESRI ASCII grid, also when wrapped in a WCS multipart response."""
    text = payload.decode("ascii", "replace") if isinstance(payload, bytes) else payload
    start = text.lower().find("ncols")
    if start < 0:
        raise ProviderError(f"Respuesta WCS sin rejilla ASCII: {text[:300]!r}")
    lines = text[start:].splitlines()
    header: dict[str, float] = {}
    i = 0
    while i < len(lines):
        parts = lines[i].split()
        if len(parts) == 2 and re.match(r"^[a-zA-Z_]+$", parts[0]):
            header[parts[0].lower()] = float(parts[1])
            i += 1
        else:
            break
    ncols, nrows = int(header["ncols"]), int(header["nrows"])
    dx = header.get("dx", header.get("cellsize"))
    dy = header.get("dy", header.get("cellsize"))
    if dx is None or dy is None:
        raise ProviderError("Rejilla ASCII sin tamaño de celda")
    xll = header.get("xllcorner", header.get("xllcenter", 0) - dx / 2)
    yll = header.get("yllcorner", header.get("yllcenter", 0) - dy / 2)
    values: list[float] = []
    for line in lines[i:]:
        if line.startswith("--"):
            break
        values.extend(float(v) for v in line.split())
    if len(values) < ncols * nrows:
        raise ProviderError(f"Rejilla incompleta: {len(values)} de {ncols * nrows} valores")
    rows = [values[r * ncols:(r + 1) * ncols] for r in range(nrows)]
    return AscGrid(ncols, nrows, xll, yll, dx, dy, header.get("nodata_value"), rows)


# --------------------------------------------------------------------------- #
# Providers
# --------------------------------------------------------------------------- #

class Provider:
    """A surface/terrain source sampled in its own UTM zone (metres)."""

    name = "base"
    description = ""
    resolution_m = 1.0
    utm_zone = 31
    fallback_reason: str | None = None  # set when 'auto' could not use the preferred source

    def to_xy(self, lat: float, lon: float) -> tuple[float, float]:
        return to_utm(lat, lon, self.utm_zone)

    def surface_xy(self, e: np.ndarray, n: np.ndarray, step_m: float | None = None) -> np.ndarray:
        raise NotImplementedError

    def ground(self, points: list[Point]) -> list[float | None]:
        raise NotImplementedError

    def surface(self, points: list[Point]) -> list[float | None]:
        xy = np.array([self.to_xy(*p) for p in points])
        vals = self.surface_xy(xy[:, 0], xy[:, 1])
        return [None if np.isnan(v) else float(v) for v in vals]


class IcgcProvider(Provider):
    name = "icgc"
    resolution_m = 1.0
    utm_zone = 31
    BASE = "https://datacloud.icgc.cat/datacloud"
    DATASETS = {
        "lidar": "model-superficies/vigent/tif_unzip/model-superficies-lidar-catalunya-1m.tif",
        "correlacio": "model-superficies/vigent/tif_unzip/model-superficies-correlacio-catalunya-1m.tif",
    }
    GROUND = "model-elevacions-terreny/vigent/tif_unzip/model-elevacions-terreny-lidar-catalunya-1m.tif"
    _readers: dict[str, object] = {}

    def __init__(self, dataset: str = "lidar"):
        if dataset in self.DATASETS:
            path = self.DATASETS[dataset]
            label = {"lidar": "LiDAR 2021-2023", "correlacio": "correlación, última"}[dataset]
        elif re.fullmatch(r"correlacio-(20\d\d)", dataset):
            y = dataset.split("-")[1]
            path = f"model-superficies/tif_unzip/model-superficies-correlacio-catalunya-1m-{y}-{y}.tif"
            label = f"correlación {y}"
        else:
            raise ValueError(f"Dataset ICGC desconocido: {dataset} (lidar, correlacio, correlacio-AAAA)")
        self.dataset = dataset
        self.surface_url = f"{self.BASE}/{path}"
        self.description = f"ICGC MDS 1 m ({label})"

    @classmethod
    def _reader(cls, url: str):
        from .cog import CogReader  # numpy-heavy, import lazily
        if url not in cls._readers:
            cls._readers[url] = CogReader(url)
        return cls._readers[url]

    def covers(self, points: list[Point]) -> bool:
        b = self._reader(self.surface_url).bounds
        return all(b[0] <= e <= b[2] and b[1] <= n <= b[3] for e, n in (self.to_xy(*p) for p in points))

    def surface_xy(self, e, n, step_m=None):
        r = self._reader(self.surface_url)
        return r.sample(e, n, r.level_for(step_m or 1.0))

    def ground(self, points):
        r = self._reader(f"{self.BASE}/{self.GROUND}")
        xy = np.array([self.to_xy(*p) for p in points])
        return [None if np.isnan(v) else float(v) for v in r.sample(xy[:, 0], xy[:, 1])]


class IgnProvider(Provider):
    name = "ign"
    description = "IGN MDS05 (5 m, 1ª cobertura LiDAR PNOA)"
    resolution_m = 5.0
    utm_zone = 30  # coverage is served in EPSG:25830 (extended zone for all Spain)
    MDS = "https://wcs-mds.idee.es/mds"
    MDT = "https://servicios.idee.es/wcs-inspire/mdt"
    TILE_M = 2000.0

    def _wcs(self, base: str, coverage: str, subsets: list[str], extra: list[tuple[str, str]] = ()) -> AscGrid:
        params = [("service", "WCS"), ("version", "2.0.1"), ("request", "GetCoverage"),
                  ("coverageId", coverage), ("format", "application/asc")]
        params += [("subset", s) for s in subsets] + list(extra)
        return parse_asc(http_get(f"{base}?{urllib.parse.urlencode(params, safe='(),')}"))

    def surface_xy(self, e, n, step_m=None):
        e = np.asarray(e, dtype=float)
        n = np.asarray(n, dtype=float)
        out = np.full(e.shape, np.nan, dtype=np.float32)
        tx = np.floor(e / self.TILE_M).astype(np.int64)
        ty = np.floor(n / self.TILE_M).astype(np.int64)
        keys = sorted(set(zip(tx.tolist(), ty.tolist())))
        if len(keys) > 60:
            raise ProviderError(f"Demasiados tiles IGN ({len(keys)}); reduce el área")

        def fetch(key):
            x0, y0 = key[0] * self.TILE_M, key[1] * self.TILE_M
            return key, self._wcs(self.MDS, "mds05", [f"x({x0 - 10:.0f},{x0 + self.TILE_M + 10:.0f})",
                                                      f"y({y0 - 10:.0f},{y0 + self.TILE_M + 10:.0f})"])

        with ThreadPoolExecutor(max_workers=4) as pool:
            for key, grid in pool.map(fetch, keys):
                m = (tx == key[0]) & (ty == key[1])
                idx = np.nonzero(m)[0]
                for i in idx:
                    v = grid.value_at(n[i], e[i])
                    if v is not None:
                        out[i] = v
        return out

    def ground(self, points):
        out = []
        for lat, lon in points:
            g = self._wcs(self.MDT, "Elevacion4258_5",
                          [f"Lat({lat - 0.0003:.6f},{lat + 0.0003:.6f})", f"Long({lon - 0.0003:.6f},{lon + 0.0003:.6f})"])
            out.append(g.value_at(lat, lon))
        return out


def make_provider(source: str, a: Point, b: Point, icgc_dataset: str = "lidar") -> Provider:
    """``auto`` picks ICGC (1 m) when both ends are inside Catalonia's coverage."""
    if source == "ign":
        return IgnProvider()
    if source == "icgc":
        icgc = IcgcProvider(icgc_dataset)
        if not icgc.covers([a, b]):
            raise ProviderError("Fuera de la cobertura del ICGC: el modelo de 1 m solo cubre Cataluña.")
        return icgc
    if source != "auto":
        raise ValueError(f"Fuente desconocida: {source}")
    icgc = IcgcProvider(icgc_dataset)
    try:
        if icgc.covers([a, b]) and all(v is not None for v in icgc.surface([a, b])):
            return icgc
        reason = "algún extremo está fuera de la cobertura del ICGC"
    except ProviderError as exc:
        reason = f"ICGC no disponible ({exc})"
    ign = IgnProvider()
    ign.fallback_reason = reason
    return ign
