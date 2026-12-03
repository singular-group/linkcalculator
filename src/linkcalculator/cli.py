"""Command-line entry point.

    linkcalculator LAT,LON LAT,LON [opciones]   cálculo en terminal
    linkcalculator serve [--port 8000]          visor web 3D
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
        raise argparse.ArgumentTypeError(f"'{text}' no es 'lat,lon' en grados decimales")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise argparse.ArgumentTypeError(f"'{text}' fuera de rango")
    return lat, lon


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="linkcalculator",
        description="Comprueba si hay línea de vista entre dos puntos usando Modelos Digitales de "
                    "Superficie (MDS) del ICGC (1 m, Cataluña) o del IGN (5 m, España). "
                    "Para el visor web 3D: 'linkcalculator serve'.",
        epilog="Ejemplo: linkcalculator 41.363400,2.166000 41.403600,2.189400 --h1 3 --h2 3 --svg perfil.svg",
    )
    p.add_argument("a", type=parse_point, help="punto A como lat,lon (WGS84)")
    p.add_argument("b", type=parse_point, help="punto B como lat,lon (WGS84)")
    p.add_argument("--h1", type=float, default=2.0, help="altura de la antena A en m (def. 2)")
    p.add_argument("--h2", type=float, default=2.0, help="altura de la antena B en m (def. 2)")
    p.add_argument("--ref", choices=["surface", "ground", "abs"], default="surface",
                   help="referencia de --h1/--h2: sobre el MDS en el punto (tejado/copa, def.), "
                        "sobre el terreno (MDT) o altitud absoluta")
    p.add_argument("--freq", type=float, default=5800, help="frecuencia en MHz para la zona de Fresnel (def. 5800)")
    p.add_argument("--k", type=float, default=4 / 3, help="factor de radio terrestre efectivo (def. 4/3)")
    p.add_argument("--fresnel", type=float, default=0.6, help="fracción de F1 que debe quedar libre (def. 0.6)")
    p.add_argument("--source", choices=["auto", "icgc", "ign"], default="auto",
                   help="fuente del MDS: icgc (1 m, solo Cataluña), ign (5 m, España) o auto (def.)")
    p.add_argument("--icgc-dataset", default="lidar",
                   help="MDS del ICGC: lidar (2021-2023, def.), correlacio (último año) o correlacio-AAAA")
    p.add_argument("--step", type=float, help="paso de muestreo en m (def. resolución de la fuente)")
    p.add_argument("--max-samples", type=int, default=20000, help="máximo de muestras (def. 20000)")
    p.add_argument("--csv", help="guardar el perfil en CSV (separador ;)")
    p.add_argument("--svg", help="guardar el perfil como gráfico SVG")
    p.add_argument("--json", action="store_true", help="imprimir el resultado en JSON")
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
            log(f"AVISO: usando IGN 5 m porque {provider.fallback_reason}.")
        res, warnings = compute_link(provider, req, log)
    except (ProviderError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    for w in warnings:
        log(f"AVISO: {w}")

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
