# linkcalculator

Checks the **line of sight** (and the clearance of the first Fresnel zone) between two points over
**Digital Surface Models (DSM)**, which include buildings and vegetation:

- **ICGC, 1 m** (LiDAR 2021-2023 or yearly correlation) in Catalonia.
- **IGN, 5 m** in the rest of Spain.

It has two interfaces: a **3D viewer** (search, points on the map, 3D corridor with the
orthophoto, Fresnel zone and profile), as a desktop app or served by the Python package, and a
**CLI**.

## Desktop app

Download the latest version:

- [macOS, Apple Silicon (M1 or later)](https://github.com/singular-group/linkcalculator/releases/latest/download/linkcalculator-mac-arm64.dmg)
- [macOS, Intel](https://github.com/singular-group/linkcalculator/releases/latest/download/linkcalculator-mac-x64.dmg)
- [Windows](https://github.com/singular-group/linkcalculator/releases/latest/download/linkcalculator-windows.exe)
- [Linux (AppImage)](https://github.com/singular-group/linkcalculator/releases/latest/download/linkcalculator-linux.AppImage)

The app is not signed by Apple or Microsoft, so the system warns the first time:

- **macOS**: drag the app to Applications and open it; when it says it cannot be opened, go to
  *System Settings → Privacy & Security* and click **Open Anyway**.
- **Windows**: on the SmartScreen warning, **More info → Run anyway**.
- **Linux**: `chmod +x linkcalculator-linux.AppImage` and run it.

The app's code is in `electron/` (`npm start` runs it from the repo, `npm test` runs its tests).
Every merge to `main` that changes it publishes a `linkcalculator-<x.y.z.N>` release.

## Installation

```bash
pip install git+https://github.com/singular-group/linkcalculator.git
# or, from the repo:
pip install -e .
```

Requires Python ≥ 3.10 and `numpy`. GDAL is not needed.

## 3D web viewer

```bash
linkcalculator serve            # http://localhost:8000
linkcalculator serve --host 0.0.0.0 --port 8080   # reachable from the network
```

- It always uses the **ICGC 1 m DSM** (correlation, the most recent) and its LiDAR DTM: it
  covers Catalonia only. The CLI keeps the other sources (`--source`, `--icgc-dataset`).
- **Search** an address or place (ICGC geocoder) or type `lat,lon`, and set the result as A or B.
- **Click on the map** to place A and then B; the markers can be dragged. The crosshair button next to each point places it again.
- Placing a point shows the surface height, the ground height and the height of the object or building on it.
- **Compute** shows:
  - the verdict, the minimum clearance, the Fresnel zone and how much to raise the antennas;
  - the list of obstructions (click → centres on it);
  - the 3D corridor (1 m DSM with the orthophoto) with the line of sight, the Fresnel tube (red where obstructed) and the obstructions;
  - the 2D profile, synchronised with the 3D view and the map.
- “From A”, “Overview” and “From B” cameras, vertical exaggeration, and orthophoto or colour by height.
- The URL keeps the link (`#a=…&b=…&h1=…`), so it can be shared.

### Docker

```bash
docker run -p 8000:8000 ghcr.io/singular-group/linkcalculator   # http://localhost:8000
```

CI publishes the image on every merge to `main` as `:<x.y.z.N>` (the `x.y.z` tag plus the commits
that changed the image since it) and `:latest`. The tile cache goes to `/cache`.

## CLI

```bash
linkcalculator 41.363400,2.166000 41.403600,2.189400 --h1 3 --h2 3 --freq 5800 \
    --svg profile.svg --csv profile.csv
```

```
Line of sight:     BLOCKED
Min. clearance:    -12.7 m at 69 m from A (41.363969, 2.166331; surface 199.4 m)
Fresnel (60% F1):  OBSTRUCTED  — worst point -686% of F1 clear at 66 m from A (F1 radius 1.8 m)
Obstructions:      6 blocked spans (the 6 highest):
  · …
Raise both antennas: +12.7 m for line of sight, +13.9 m for 60% of F1 clear
```

Exit code: `0` clear, `1` blocked, `2` error. With `--json` the output is JSON.

| Option | Default | Description |
|---|---|---|
| `--h1`, `--h2` | 2 | Height of each antenna (m) |
| `--ref` | `surface` | What the heights are measured from: `surface` (the DSM at the point: roof, treetop…), `ground` (the DTM) or `abs` (altitude) |
| `--freq` | 5800 | Frequency (MHz) for Fresnel and the free-space path loss (FSPL) |
| `--k` | 4/3 | Effective Earth radius factor |
| `--fresnel` | 0.6 | Fraction of F1 that must stay clear |
| `--source` | `auto` | `icgc`, `ign` or `auto` (ICGC when both ends are in its coverage) |
| `--icgc-dataset` | `lidar` | `lidar` (2021-2023), `correlacio` (latest year) or `correlacio-YYYY` (2018–2025) |
| `--step` | resolution | Sampling step of the profile (m) |
| `--max-samples` | 20000 | Sample cap; above it the step is widened, with a warning |

## Data sources

| Source | Access | Product | Resolution | Coverage |
|---|---|---|---|---|
| ICGC | COG on `datacloud.icgc.cat`, read by HTTP ranges | `model-superficies-lidar-catalunya-1m` (DSM) · `model-elevacions-terreny-lidar-catalunya-1m` (DTM) | 1 m | Catalonia |
| ICGC | same | `model-superficies-correlacio-catalunya-1m[-YYYY]` (yearly photogrammetric DSM) | 1 m | Catalonia |
| IGN | WCS 2.0.1 `wcs-mds.idee.es/mds` | `mds05` (DSM, 1st PNOA LiDAR coverage) | 5 m | Spain |
| IGN | WCS 2.0.1 `servicios.idee.es/wcs-inspire/mdt` | `Elevacion4258_5` (MDT05) | 5 m | Spain |
| ICGC / IGN | WMS | Orthophoto (`ortofoto_color_vigent` / PNOA) for the 3D view | — | — |

The ICGC GeoTIFFs are *Cloud-Optimized* (≈100 GB for all of Catalonia): only the 512×512 tiles
the link crosses are downloaded (~0.5 MB each). They are kept in `~/.cache/linkcalculator`
(or in `$LINKCALC_CACHE`), so repeating an area is immediate.

Heights are orthometric (above sea level). Input coordinates are WGS84 (`lat,lon`).

## How it computes

1. Walks the straight line A→B (in UTM) at the DSM's resolution and reads the surface height at each point.
2. Height of the line at each sample: linear interpolation between the two antennas.
3. Effective obstruction: DSM + Earth bulge `d1·d2 / (2·k·R)`.
4. Clearance = line − obstruction. The link is blocked if the clearance is < 0 anywhere (the ends do not count).
5. F1 radius = `√(λ·d1·d2/(d1+d2))`; a clearance ≥ `fresnel` × F1 is required.

## Limitations (read them before deciding on a link)

- **Age of the data.** The IGN `mds05` comes from the 1st LiDAR coverage (≈2008-2015): new
  buildings are missing and vegetation has grown. In Catalonia the ICGC is used (2021-2023 or the 2025 correlation).
- **DSM ≠ radio reality.** Cranes, masts, cables and seasonal vegetation are missing or wrong.
  The result is a first screening and does not replace a site visit or a field test.
- **Sampling.** On long links the profile step grows (with a warning); narrow obstructions may
  fall between samples. The 3D corridor is also subsampled above 1.5 M cells.
- It does not model diffraction, vegetation loss or reflections; geometry only.
- The viewer loads three.js and Leaflet from CDNs (jsdelivr, unpkg): the browser needs internet access.

## Development

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m linkcalculator serve
```
