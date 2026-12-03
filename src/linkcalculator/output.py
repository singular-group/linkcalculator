"""Report writers: text summary, CSV, JSON and an SVG profile chart."""

from __future__ import annotations

import csv
import json
from html import escape

from .analysis import LinkResult


def _f(v: float | None, nd: int = 1) -> str:
    return "" if v is None else f"{v:.{nd}f}"


def summary(res: LinkResult, source: str, a: tuple[float, float], b: tuple[float, float]) -> str:
    lines = [
        f"Fuente:            {source}",
        f"A:                 {a[0]:.6f}, {a[1]:.6f}  antena a {res.h1_abs_m:.1f} m (abs.)",
        f"B:                 {b[0]:.6f}, {b[1]:.6f}  antena a {res.h2_abs_m:.1f} m (abs.)",
        f"Distancia:         {res.distance_m:,.0f} m".replace(",", "."),
        f"Muestras:          {len(res.samples)} (sin dato: {res.missing})",
        f"Factor k:          {res.k_factor:.3f}",
        f"Frecuencia:        {res.freq_hz / 1e6:.0f} MHz  (FSPL {res.fspl_db:.1f} dB)",
        "",
        f"Línea de vista:    {'LIBRE' if res.los_clear else 'BLOQUEADA'}",
    ]
    if res.worst:
        w = res.worst
        lines.append(f"Margen mínimo:     {w.clearance_m:+.1f} m a {w.dist_m:.0f} m de A "
                     f"({w.lat:.6f}, {w.lon:.6f}; superficie {w.surface_m:.1f} m)")
    if res.worst_fresnel:
        w = res.worst_fresnel
        lines.append(f"Fresnel ({res.fresnel_fraction:.0%} F1):  {'LIBRE' if res.fresnel_clear else 'INVADIDA'}"
                     f"  — peor punto {w.fresnel_ratio * 100:.0f}% de F1 libre a {w.dist_m:.0f} m de A"
                     f" (radio F1 {w.fresnel_r_m:.1f} m)")
    if res.obstructions:
        lines.append(f"Obstáculos:        {len(res.obstructions)} tramos bloqueados (los {min(8, len(res.obstructions))} más altos):")
        for d0, d1, depth in sorted(res.obstructions, key=lambda o: -o[2])[:8]:
            span = f"{d0:.0f} m" if d0 == d1 else f"{d0:.0f}–{d1:.0f} m"
            lines.append(f"  · a {span} de A: sobresale {depth:.1f} m sobre la línea")
    lines.append(f"Subir ambas antenas: +{res.raise_for_los_m:.1f} m para línea de vista, "
                 f"+{res.raise_for_fresnel_m:.1f} m para {res.fresnel_fraction:.0%} de F1 libre")
    if res.missing:
        lines.append(f"AVISO: {res.missing} muestras sin dato de superficie; el resultado puede ser incompleto.")
    return "\n".join(lines)


CSV_FIELDS = ["dist_m", "lat", "lon", "superficie_m", "curvatura_m", "linea_m", "margen_m",
              "radio_f1_m", "f1_libre_pct", "bloquea"]


def write_csv(res: LinkResult, path: str) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(CSV_FIELDS)
        for s in res.samples:
            w.writerow([
                _f(s.dist_m), f"{s.lat:.7f}", f"{s.lon:.7f}", _f(s.surface_m, 2), _f(s.bulge_m, 2),
                _f(s.los_m, 2), _f(s.clearance_m, 2), _f(s.fresnel_r_m, 2),
                "" if s.fresnel_ratio is None else f"{s.fresnel_ratio * 100:.0f}",
                "SI" if s.blocks_los else "no",
            ])


def to_json(res: LinkResult, source: str) -> str:
    def sample(s):
        return None if s is None else {
            "dist_m": s.dist_m, "lat": s.lat, "lon": s.lon, "surface_m": s.surface_m,
            "clearance_m": s.clearance_m, "fresnel_ratio": s.fresnel_ratio,
        }

    return json.dumps({
        "source": source,
        "distance_m": res.distance_m,
        "h1_abs_m": res.h1_abs_m,
        "h2_abs_m": res.h2_abs_m,
        "k_factor": res.k_factor,
        "freq_hz": res.freq_hz,
        "fspl_db": res.fspl_db,
        "los_clear": res.los_clear,
        "fresnel_fraction": res.fresnel_fraction,
        "fresnel_clear": res.fresnel_clear,
        "missing_samples": res.missing,
        "obstructions": [{"from_m": a, "to_m": b, "depth_m": d} for a, b, d in res.obstructions],
        "raise_for_los_m": res.raise_for_los_m,
        "raise_for_fresnel_m": res.raise_for_fresnel_m,
        "worst": sample(res.worst),
        "worst_fresnel": sample(res.worst_fresnel),
    }, indent=2, ensure_ascii=False)


def write_svg(res: LinkResult, path: str, title: str = "") -> None:
    W, H, ml, mr, mt, mb = 1000, 420, 60, 20, 40, 40
    pw, ph = W - ml - mr, H - mt - mb
    pts = [s for s in res.samples if s.surface_m is not None]
    ys = [s.surface_m + s.bulge_m for s in pts] + [s.los_m + s.fresnel_r_m for s in res.samples]
    ys += [s.los_m - s.fresnel_r_m for s in res.samples]
    ymin, ymax = min(ys), max(ys)
    pad = (ymax - ymin) * 0.08 or 1
    ymin, ymax = ymin - pad, ymax + pad
    D = res.distance_m or 1

    def X(d): return ml + d / D * pw
    def Y(h): return mt + (ymax - h) / (ymax - ymin) * ph

    def poly(points): return " ".join(f"{x:.1f},{y:.1f}" for x, y in points)

    terrain = [(X(s.dist_m), Y(s.surface_m + s.bulge_m)) for s in pts]
    ground_poly = [(X(pts[0].dist_m), Y(ymin))] + terrain + [(X(pts[-1].dist_m), Y(ymin))] if pts else []
    los = [(X(0), Y(res.h1_abs_m)), (X(D), Y(res.h2_abs_m))]
    f_up = [(X(s.dist_m), Y(s.los_m + s.fresnel_r_m)) for s in res.samples]
    f_dn = [(X(s.dist_m), Y(s.los_m - s.fresnel_r_m)) for s in res.samples]
    f_crit = [(X(s.dist_m), Y(s.los_m - res.fresnel_fraction * s.fresnel_r_m)) for s in res.samples]

    status = "LIBRE" if res.los_clear else "BLOQUEADA"
    color = "#1a7f37" if res.los_clear else "#cf222e"
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="sans-serif" font-size="12">',
        f'<rect width="{W}" height="{H}" fill="#fff"/>',
        f'<text x="{ml}" y="22" font-size="15" font-weight="bold">{escape(title)} '
        f'<tspan fill="{color}">Línea de vista {status}</tspan></text>',
    ]
    for i in range(6):  # grid + axes labels
        h = ymin + (ymax - ymin) * i / 5
        out.append(f'<line x1="{ml}" x2="{W - mr}" y1="{Y(h):.1f}" y2="{Y(h):.1f}" stroke="#eee"/>')
        out.append(f'<text x="{ml - 6}" y="{Y(h) + 4:.1f}" text-anchor="end" fill="#555">{h:.0f}</text>')
        d = D * i / 5
        out.append(f'<text x="{X(d):.1f}" y="{H - mb + 16}" text-anchor="middle" fill="#555">{d:.0f} m</text>')
    out.append(f'<polygon points="{poly(f_up + f_dn[::-1])}" fill="#0969da" fill-opacity="0.08"/>')
    if ground_poly:
        out.append(f'<polygon points="{poly(ground_poly)}" fill="#8c959f" fill-opacity="0.6" stroke="#57606a"/>')
    out.append(f'<polyline points="{poly(f_crit)}" fill="none" stroke="#0969da" stroke-dasharray="4 3"/>')
    out.append(f'<polyline points="{poly(los)}" fill="none" stroke="{color}" stroke-width="2"/>')
    for s in res.samples[1:-1]:
        if s.blocks_los:
            out.append(f'<circle cx="{X(s.dist_m):.1f}" cy="{Y(s.surface_m + s.bulge_m):.1f}" r="2.5" fill="#cf222e"/>')
    out.append(f'<text x="{W - mr}" y="22" text-anchor="end" fill="#555">'
               f'gris: MDS + curvatura (k={res.k_factor:.2f}) · azul: 1ª zona Fresnel '
               f'(discontinua {res.fresnel_fraction:.0%}) · {res.freq_hz / 1e6:.0f} MHz</text>')
    out.append("</svg>")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(out))
