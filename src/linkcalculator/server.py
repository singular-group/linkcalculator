"""Small web server for the 3D viewer (stdlib http.server).

    linkcalculator serve [--host 127.0.0.1] [--port 8000]

GET /                 visor (static files in ./web)
GET /api/link?...     link analysis + profile + 3D corridor grid
GET /api/point?...    surface / ground height at a point
"""

from __future__ import annotations

import argparse
import base64
import bisect
import json
import math
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from urllib.parse import parse_qs, urlparse

import numpy as np

from .link import LinkRequest, compute_corridor, compute_link
from .net import ProviderError
from .providers import make_provider

ORTHO = {
    31: ("https://geoserveis.icgc.cat/servei/catalunya/orto-territorial/wms", "ortofoto_color_vigent", "EPSG:25831"),
    30: ("https://www.ign.es/wms-inspire/pnoa-ma", "OI.OrthoimageCoverage", "EPSG:25830"),
}
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}


def _num(v):
    if v is None:
        return None
    v = float(v)
    return None if math.isnan(v) or math.isinf(v) else round(v, 3)


def _point(text: str) -> tuple[float, float]:
    lat, lon = (float(x) for x in text.split(","))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError(f"Coordinates out of range: {text}")
    return lat, lon


def _obstruction(samples, dists, start, end, depth) -> dict:
    """Obstruction span with the position of its highest point."""
    i0, i1 = bisect.bisect_left(dists, start), bisect.bisect_right(dists, end)
    top = max(samples[i0:i1], key=lambda x: -(x.clearance_m or 0))
    return {"from_m": start, "to_m": end, "depth_m": depth, "dist_m": top.dist_m, "lat": top.lat, "lon": top.lon}


def link_payload(q: dict[str, str]) -> dict:
    a, b = _point(q["a"]), _point(q["b"])
    req = LinkRequest(a, b, float(q.get("h1", 2)), float(q.get("h2", 2)), q.get("ref", "surface"),
                      float(q.get("freq", 5800)), float(q.get("k", 4 / 3)), float(q.get("fresnel", 0.6)))
    provider = make_provider(q.get("source", "auto"), a, b, q.get("dataset", "lidar"))
    res, warnings = compute_link(provider, req)
    if provider.fallback_reason:
        warnings.insert(0, f"Using IGN 5 m because {provider.fallback_reason}.")
    width = min(max(float(q.get("width", 200)), 20), 1000)
    cor = compute_corridor(provider, a, b, width)

    heights = cor.heights
    valid = heights[~np.isnan(heights)]
    corners = [(cor.origin_xy[0] + cor.along_unit[0] * t + cor.cross_unit[0] * c,
                cor.origin_xy[1] + cor.along_unit[1] * t + cor.cross_unit[1] * c)
               for t in (0, cor.step_along * (heights.shape[0] - 1)) for c in (-width / 2, width / 2)]
    xs, ys = [p[0] for p in corners], [p[1] for p in corners]
    bbox = [min(xs), min(ys), max(xs), max(ys)]
    wms, layer, crs = ORTHO[cor.utm_zone]
    span = max(bbox[2] - bbox[0], bbox[3] - bbox[1])
    px = min(4096, max(512, int(span / 0.5)))
    w = int(px * (bbox[2] - bbox[0]) / span)
    h = int(px * (bbox[3] - bbox[1]) / span)
    ortho_url = (f"{wms}?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS={layer}&STYLES=&CRS={crs}"
                 f"&BBOX={bbox[0]:.2f},{bbox[1]:.2f},{bbox[2]:.2f},{bbox[3]:.2f}&WIDTH={w}&HEIGHT={h}&FORMAT=image/jpeg")

    s = res.samples
    dists = [x.dist_m for x in s]
    return {
        "source": provider.description,
        "resolution_m": provider.resolution_m,
        "warnings": warnings,
        "summary": {
            "distance_m": res.distance_m,
            "h1_abs_m": res.h1_abs_m,
            "h2_abs_m": res.h2_abs_m,
            "los_clear": res.los_clear,
            "fresnel_clear": res.fresnel_clear,
            "fresnel_fraction": res.fresnel_fraction,
            "freq_hz": res.freq_hz,
            "k": res.k_factor,
            "fspl_db": res.fspl_db,
            "missing": res.missing,
            "raise_for_los_m": res.raise_for_los_m,
            "raise_for_fresnel_m": res.raise_for_fresnel_m,
            "worst": None if res.worst is None else {
                "dist_m": res.worst.dist_m, "lat": res.worst.lat, "lon": res.worst.lon,
                "clearance_m": res.worst.clearance_m, "surface_m": res.worst.surface_m},
            "worst_fresnel": None if res.worst_fresnel is None else {
                "dist_m": res.worst_fresnel.dist_m, "ratio": res.worst_fresnel.fresnel_ratio,
                "radius_m": res.worst_fresnel.fresnel_r_m},
            "obstructions": [_obstruction(s, dists, f, t, d)
                             for f, t, d in sorted(res.obstructions, key=lambda o: -o[2])[:50]],
            "n_obstructions": len(res.obstructions),
        },
        "profile": {
            "dist": [round(x.dist_m, 2) for x in s],
            "surface": [_num(x.surface_m) for x in s],
            "bulge": [round(x.bulge_m, 3) for x in s],
            "los": [round(x.los_m, 3) for x in s],
            "fresnel_r": [round(x.fresnel_r_m, 3) for x in s],
            "lat": [round(x.lat, 7) for x in s],
            "lon": [round(x.lon, 7) for x in s],
        },
        "corridor": {
            "n_along": int(heights.shape[0]),
            "n_cross": int(heights.shape[1]),
            "step_along": cor.step_along,
            "step_cross": cor.step_cross,
            "width_m": cor.width_m,
            "origin": list(cor.origin_xy),
            "along": list(cor.along_unit),
            "cross": list(cor.cross_unit),
            "min": _num(valid.min()) if valid.size else 0,
            "max": _num(valid.max()) if valid.size else 0,
            "heights_f32": base64.b64encode(heights.astype("<f4").tobytes()).decode(),
            "ortho_url": ortho_url,
            "ortho_bbox": bbox,
        },
    }


def point_payload(q: dict[str, str]) -> dict:
    p = _point(q["p"])
    src = q.get("source", "auto")
    provider = make_provider(src, p, p, q.get("dataset", "lidar"))
    surface = provider.surface([p])[0]
    ground = provider.ground([p])[0]
    return {"lat": p[0], "lon": p[1], "surface_m": _num(surface), "ground_m": _num(ground),
            "source": provider.description}


class Handler(BaseHTTPRequestHandler):
    server_version = "linkcalculator"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False, allow_nan=False).encode(), "application/json")

    def do_GET(self):  # noqa: N802
        url = urlparse(self.path)
        q = {k: v[-1] for k, v in parse_qs(url.query).items()}
        try:
            if url.path == "/api/link":
                return self._json(200, link_payload(q))
            if url.path == "/api/point":
                return self._json(200, point_payload(q))
            name = "index.html" if url.path in ("/", "") else url.path.lstrip("/")
            if "/" in name or name.startswith("."):
                return self._send(404, b"not found", "text/plain")
            res = resources.files("linkcalculator").joinpath("web", name)
            if not res.is_file():
                return self._send(404, b"not found", "text/plain")
            ext = "." + name.rsplit(".", 1)[-1]
            return self._send(200, res.read_bytes(), STATIC_TYPES.get(ext, "application/octet-stream"))
        except (KeyError, ValueError) as exc:
            return self._json(400, {"error": f"Invalid parameters: {exc}"})
        except ProviderError as exc:
            return self._json(502, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return self._json(500, {"error": f"Internal error: {exc}"})


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="linkcalculator serve", description="linkcalculator 3D web viewer")
    p.add_argument("--host", default="127.0.0.1", help="interface (default 127.0.0.1; 0.0.0.0 for the network)")
    p.add_argument("--port", type=int, default=8000)
    args = p.parse_args(argv)
    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"linkcalculator: abre http://{'localhost' if args.host in ('127.0.0.1', '0.0.0.0') else args.host}:{args.port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
