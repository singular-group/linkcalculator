# linkcalculator

Comprueba si hay **línea de vista** (y despeje de la 1ª zona de Fresnel) entre dos puntos usando
**Modelos Digitales de Superficie (MDS)**, que incluyen edificios y vegetación:

- **ICGC, 1 m** (LiDAR 2021-2023 o correlación anual) en Cataluña.
- **IGN, 5 m** en el resto de España.

Tiene dos interfaces: un **visor 3D** (buscador, puntos sobre el mapa, corredor 3D con la
ortofoto, zona de Fresnel y perfil), como aplicación de escritorio o servido por el paquete de
Python, y una **CLI**.

## Aplicación de escritorio

Descarga la última versión:

- [macOS, Apple Silicon (M1 o posterior)](https://github.com/singular-group/linkcalculator/releases/latest/download/linkcalculator-mac-arm64.dmg)
- [macOS, Intel](https://github.com/singular-group/linkcalculator/releases/latest/download/linkcalculator-mac-x64.dmg)
- [Windows](https://github.com/singular-group/linkcalculator/releases/latest/download/linkcalculator-windows.exe)
- [Linux (AppImage)](https://github.com/singular-group/linkcalculator/releases/latest/download/linkcalculator-linux.AppImage)

La app no está firmada por Apple ni por Microsoft, así que el sistema avisa la primera vez:

- **macOS**: arrastra la app a Aplicaciones y ábrela; cuando diga que no se puede abrir, ve a
  *Ajustes del Sistema → Privacidad y seguridad* y pulsa **Abrir igualmente**.
- **Windows**: en el aviso de SmartScreen, **Más información → Ejecutar de todas formas**.
- **Linux**: `chmod +x linkcalculator-linux.AppImage` y ejecútalo.

El código de la app está en `desktop/` (`npm start` para arrancarla desde el repo, `npm test`
para sus tests). Cada merge a `main` que la cambia publica una release `linkcalculator-<x.y.z.N>`.

## Instalación

```bash
pip install git+https://github.com/singular-group/linkcalculator.git
# o, desde el repo:
pip install -e .
```

Requiere Python ≥ 3.10 y `numpy`. No hace falta GDAL.

## Visor web 3D

```bash
linkcalculator serve            # http://localhost:8000
linkcalculator serve --host 0.0.0.0 --port 8080   # accesible desde la red
```

- Usa siempre el **MDS de 1 m del ICGC** (correlación, la más reciente) y su MDT LiDAR: solo
  cubre Cataluña. La CLI mantiene las demás fuentes (`--source`, `--icgc-dataset`).
- **Buscar** una dirección o lugar (geocodificador del ICGC) o escribir `lat,lon`, y poner el resultado como A o B.
- **Clic en el mapa** para colocar A y luego B; los marcadores se pueden arrastrar. El botón de mira junto a cada punto lo recoloca.
- Al poner un punto se muestran la altura de superficie, la del terreno y la del objeto o edificio que hay debajo.
- **Calcular** muestra:
  - el resultado, el margen mínimo, la zona de Fresnel y cuánto hay que subir las antenas;
  - la lista de obstáculos (clic → se centra en él);
  - el corredor 3D (MDS de 1 m con ortofoto) con la línea de vista, el tubo de Fresnel (en rojo donde está invadido) y los obstáculos;
  - el perfil 2D, sincronizado con el 3D y el mapa.
- Cámaras «Desde A», «General» y «Desde B», exageración vertical y ortofoto o color por altura.
- La URL guarda el enlace (`#a=…&b=…&h1=…`), así que se puede compartir.

### Docker

```bash
docker run -p 8000:8000 ghcr.io/singular-group/linkcalculator   # http://localhost:8000
```

La imagen la publica CI en cada merge a `main` como `:<x.y.z.N>` (tag `x.y.z` más commits que
cambian la imagen desde él) y `:latest`. La caché de tiles va a `/cache`.

## CLI

```bash
linkcalculator 41.363400,2.166000 41.403600,2.189400 --h1 3 --h2 3 --freq 5800 \
    --svg perfil.svg --csv perfil.csv
```

```
Línea de vista:    BLOQUEADA
Margen mínimo:     -12.7 m a 69 m de A (41.363969, 2.166331; superficie 199.4 m)
Fresnel (60% F1):  INVADIDA  — peor punto -686% de F1 libre a 66 m de A (radio F1 1.8 m)
Obstáculos:        6 tramos bloqueados (los 6 más altos):
  · …
Subir ambas antenas: +12.7 m para línea de vista, +13.9 m para 60% de F1 libre
```

Código de salida: `0` libre, `1` bloqueada, `2` error. Con `--json` la salida es JSON.

| Opción | Def. | Descripción |
|---|---|---|
| `--h1`, `--h2` | 2 | Altura de cada antena (m) |
| `--ref` | `surface` | Desde dónde se miden las alturas: `surface` (sobre el MDS en el punto: tejado, copa…), `ground` (sobre el MDT) o `abs` (altitud) |
| `--freq` | 5800 | Frecuencia (MHz) para Fresnel y la pérdida en espacio libre (FSPL) |
| `--k` | 4/3 | Factor de radio terrestre efectivo |
| `--fresnel` | 0.6 | Fracción de F1 que debe quedar libre |
| `--source` | `auto` | `icgc`, `ign` o `auto` (ICGC si ambos extremos están en su cobertura) |
| `--icgc-dataset` | `lidar` | `lidar` (2021-2023), `correlacio` (último año) o `correlacio-AAAA` (2018–2025) |
| `--step` | resolución | Paso de muestreo del perfil (m) |
| `--max-samples` | 20000 | Tope de muestras; si se supera, se amplía el paso y se avisa |

## Fuentes de datos

| Fuente | Acceso | Producto | Resolución | Cobertura |
|---|---|---|---|---|
| ICGC | COG en `datacloud.icgc.cat`, leído por rangos HTTP | `model-superficies-lidar-catalunya-1m` (MDS) · `model-elevacions-terreny-lidar-catalunya-1m` (MDT) | 1 m | Cataluña |
| ICGC | ídem | `model-superficies-correlacio-catalunya-1m[-AAAA]` (MDS fotogramétrico anual) | 1 m | Cataluña |
| IGN | WCS 2.0.1 `wcs-mds.idee.es/mds` | `mds05` (MDS, 1ª cobertura LiDAR PNOA) | 5 m | España |
| IGN | WCS 2.0.1 `servicios.idee.es/wcs-inspire/mdt` | `Elevacion4258_5` (MDT05) | 5 m | España |
| ICGC / IGN | WMS | Ortofoto (`ortofoto_color_vigent` / PNOA) para el 3D | — | — |

Los GeoTIFF del ICGC son *Cloud-Optimized* (≈100 GB para toda Cataluña): solo se descargan los
tiles de 512×512 que cruza el enlace (~0,5 MB cada uno). Se guardan en `~/.cache/linkcalculator`
(o en `$LINKCALC_CACHE`), de modo que repetir una zona es inmediato.

Las alturas son ortométricas (sobre el nivel del mar). Las coordenadas de entrada van en WGS84 (`lat,lon`).

## Cómo calcula

1. Recorre la recta A→B (en UTM) a la resolución del MDS y lee la altura de superficie en cada punto.
2. Altura de la línea en cada muestra: interpolación lineal entre las dos antenas.
3. Obstáculo efectivo: MDS + abombamiento terrestre `d1·d2 / (2·k·R)`.
4. Margen = línea − obstáculo. El enlace está bloqueado si el margen es < 0 en algún punto (los extremos no cuentan).
5. Radio de F1 = `√(λ·d1·d2/(d1+d2))`; se exige un margen ≥ `fresnel` × F1.

## Limitaciones (léelas antes de decidir un enlace)

- **Antigüedad del dato.** El `mds05` del IGN es de la 1ª cobertura LiDAR (≈2008-2015): faltan
  edificios nuevos y la vegetación ha crecido. En Cataluña se usa el ICGC (2021-2023 o la correlación de 2025).
- **MDS ≠ realidad radio.** Grúas, mástiles, cables y la vegetación estacional no salen o salen mal.
  El resultado es un cribado previo y no sustituye la visita o la prueba en campo.
- **Muestreo.** En enlaces largos el paso del perfil crece (se avisa); obstáculos estrechos podrían
  quedar entre muestras. El corredor 3D también se submuestrea por encima de 1,5 M de celdas.
- No modela difracción, pérdidas por vegetación ni reflexiones; solo geometría.
- El visor carga three.js y Leaflet desde CDN (jsdelivr, unpkg): necesita internet en el navegador.

## Desarrollo

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m linkcalculator serve
```
