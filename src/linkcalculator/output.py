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
        f"Source:            {source}",
        f"A:                 {a[0]:.6f}, {a[1]:.6f}  antenna at {res.h1_abs_m:.1f} m (abs.)",
        f"B:                 {b[0]:.6f}, {b[1]:.6f}  antenna at {res.h2_abs_m:.1f} m (abs.)",
        f"Distance:          {res.distance_m:,.0f} m",
        f"Samples:           {len(res.samples)} (without data: {res.missing})",
        f"k factor:          {res.k_factor:.3f}",
        f"Frequency:         {res.freq_hz / 1e6:.0f} MHz  (FSPL {res.fspl_db:.1f} dB)",
        "",
        f"Line of sight:     {'CLEAR' if res.los_clear else 'BLOCKED'}",
    ]
    if res.worst:
        w = res.worst
        lines.append(f"Min. clearance:    {w.clearance_m:+.1f} m at {w.dist_m:.0f} m from A "
                     f"({w.lat:.6f}, {w.lon:.6f}; surface {w.surface_m:.1f} m)")
    if res.worst_fresnel:
        w = res.worst_fresnel
        lines.append(f"Fresnel ({res.fresnel_fraction:.0%} F1):  {'CLEAR' if res.fresnel_clear else 'OBSTRUCTED'}"
                     f"  — worst point {w.fresnel_ratio * 100:.0f}% of F1 clear at {w.dist_m:.0f} m from A"
                     f" (F1 radius {w.fresnel_r_m:.1f} m)")
    if res.obstructions:
        lines.append(f"Obstructions:      {len(res.obstructions)} blocked spans (the {min(8, len(res.obstructions))} highest):")
        for d0, d1, depth in sorted(res.obstructions, key=lambda o: -o[2])[:8]:
            span = f"{d0:.0f} m" if d0 == d1 else f"{d0:.0f}–{d1:.0f} m"
            lines.append(f"  · at {span} from A: {depth:.1f} m above the line")
    lines.append(f"Raise both antennas: +{res.raise_for_los_m:.1f} m for line of sight, "
                 f"+{res.raise_for_fresnel_m:.1f} m for {res.fresnel_fraction:.0%} of F1 clear")
    if res.missing:
        lines.append(f"WARNING: {res.missing} samples without surface data; the result may be incomplete.")
    return "\n".join(lines)


CSV_FIELDS = ["dist_m", "lat", "lon", "surface_m", "curvature_m", "line_m", "clearance_m",
              "f1_radius_m", "f1_clear_pct", "blocks"]


def write_csv(res: LinkResult, path: str) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(CSV_FIELDS)
        for s in res.samples:
            w.writerow([
                _f(s.dist_m), f"{s.lat:.7f}", f"{s.lon:.7f}", _f(s.surface_m, 2), _f(s.bulge_m, 2),
                _f(s.los_m, 2), _f(s.clearance_m, 2), _f(s.fresnel_r_m, 2),
                "" if s.fresnel_ratio is None else f"{s.fresnel_ratio * 100:.0f}",
                "yes" if s.blocks_los else "no",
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

    status = "CLEAR" if res.los_clear else "BLOCKED"
    color = "#1a7f37" if res.los_clear else "#cf222e"
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="sans-serif" font-size="12">',
        f'<rect width="{W}" height="{H}" fill="#fff"/>',
        f'<text x="{ml}" y="22" font-size="15" font-weight="bold">{escape(title)} '
        f'<tspan fill="{color}">Line of sight {status}</tspan></text>',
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
               f'grey: DSM + curvature (k={res.k_factor:.2f}) · blue: 1st Fresnel zone '
               f'(dashed {res.fresnel_fraction:.0%}) · {res.freq_hz / 1e6:.0f} MHz</text>')
    out.append("</svg>")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(out))
