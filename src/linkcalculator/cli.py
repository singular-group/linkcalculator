"""Command-line entry point.

    linkcalculator LAT,LON LAT,LON [options]   compute in the terminal
    linkcalculator serve [--port 8000]          3D web viewer
"""

from __future__ import annotations

import argparse
import sys

from .link import LinkRequest, compute_link
from .net import ProviderError
from .output import summary, to_json, write_csv, write_svg
from .providers import make_provider


def parse_point(text: str) -> tuple[float, float]:
    try:
        lat, lon = (float(v) for v in text.replace(" ", "").split(","))
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{text}' is not 'lat,lon' in decimal degrees")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise argparse.ArgumentTypeError(f"'{text}' out of range")
    return lat, lon


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="linkcalculator",
        description="Checks the line of sight between two points over Digital Surface Models (DSM) "
                    "from the ICGC (1 m, Catalonia) or the IGN (5 m, Spain). "
                    "For the 3D web viewer: 'linkcalculator serve'.",
        epilog="Example: linkcalculator 41.363400,2.166000 41.403600,2.189400 --h1 3 --h2 3 --svg profile.svg",
    )
    p.add_argument("a", type=parse_point, help="point A as lat,lon (WGS84)")
    p.add_argument("b", type=parse_point, help="point B as lat,lon (WGS84)")
    p.add_argument("--h1", type=float, default=2.0, help="height of antenna A in m (default 2)")
    p.add_argument("--h2", type=float, default=2.0, help="height of antenna B in m (default 2)")
    p.add_argument("--ref", choices=["surface", "ground", "abs"], default="surface",
                   help="what --h1/--h2 are measured from: the DSM at the point (roof/treetop, default), "
                        "the ground (DTM) or absolute altitude")
    p.add_argument("--freq", type=float, default=5800, help="frequency in MHz for the Fresnel zone (default 5800)")
    p.add_argument("--k", type=float, default=4 / 3, help="effective Earth radius factor (default 4/3)")
    p.add_argument("--fresnel", type=float, default=0.6, help="fraction of F1 that must stay clear (default 0.6)")
    p.add_argument("--source", choices=["auto", "icgc", "ign"], default="auto",
                   help="DSM source: icgc (1 m, Catalonia only), ign (5 m, Spain) or auto (default)")
    p.add_argument("--icgc-dataset", default="lidar",
                   help="ICGC DSM: lidar (2021-2023, default), correlacio (latest year) or correlacio-YYYY")
    p.add_argument("--step", type=float, help="sampling step in m (default: the source's resolution)")
    p.add_argument("--max-samples", type=int, default=20000, help="maximum number of samples (default 20000)")
    p.add_argument("--csv", help="write the profile as CSV (; separator)")
    p.add_argument("--svg", help="write the profile as an SVG chart")
    p.add_argument("--json", action="store_true", help="print the result as JSON")
    return p


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "serve":
        from .server import main as serve_main
        return serve_main(argv[1:])

    args = build_parser().parse_args(argv)
    log = (lambda *m: print(*m, file=sys.stderr)) if args.json else print
    req = LinkRequest(args.a, args.b, args.h1, args.h2, args.ref, args.freq, args.k, args.fresnel,
                      args.step, args.max_samples)
    try:
        provider = make_provider(args.source, args.a, args.b, args.icgc_dataset)
        if provider.fallback_reason:
            log(f"WARNING: using IGN 5 m because {provider.fallback_reason}.")
        res, warnings = compute_link(provider, req, log)
    except (ProviderError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    for w in warnings:
        log(f"WARNING: {w}")

    if args.json:
        print(to_json(res, provider.description))
    else:
        print(summary(res, provider.description, args.a, args.b))
    if args.csv:
        write_csv(res, args.csv)
        log(f"CSV: {args.csv}")
    if args.svg:
        write_svg(res, args.svg, title=f"{res.distance_m:.0f} m ·")
        log(f"SVG: {args.svg}")
    return 0 if res.los_clear else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
