'use strict';
// The viewer's API (/api/link, /api/point): the same payloads as src/linkcalculator/server.py.
// The source is always the ICGC 1 m model, so the source/dataset parameters are ignored.

const { analyse } = require('./analysis');
const { haversineM } = require('./geo');
const { ProviderError } = require('./net');
const { makeProvider } = require('./providers');
const { fromUtm } = require('./utm');

const ORTHO = ['https://geoserveis.icgc.cat/servei/catalunya/orto-territorial/wms', 'ortofoto_color_vigent', 'EPSG:25831'];

const num = (v) => (v === null || v === undefined || !Number.isFinite(v) ? null : Math.round(v * 1000) / 1000);
const round = (v, d) => Math.round(v * 10 ** d) / 10 ** d;
const linspace = (a, b, n) => Array.from({ length: n }, (_, i) => (n === 1 ? a : a + ((b - a) * i) / (n - 1)));

function parsePoint(text) {
  if (typeof text !== 'string') throw new RangeError('falta un punto');
  const [lat, lon] = text.split(',').map(Number);
  if (!(lat >= -90 && lat <= 90 && lon >= -180 && lon <= 180)) throw new RangeError(`Coordenadas fuera de rango: ${text}`);
  return [lat, lon];
}

function floatParam(q, k, dflt) {
  const v = q[k] === undefined ? dflt : Number(q[k]);
  if (!Number.isFinite(v)) throw new RangeError(`${k} no es un número`);
  return v;
}

function pathGeometry(provider, a, b) {
  const [ea, na] = provider.toXy(...a);
  const [eb, nb] = provider.toXy(...b);
  const len = Math.hypot(eb - ea, nb - na);
  if (len < 1) throw new ProviderError('Los dos puntos están a menos de 1 m');
  return { ea, na, u: [(eb - ea) / len, (nb - na) / len], len };
}

async function computeLink(provider, req) {
  const warnings = [];
  const distance = haversineM(...req.a, ...req.b);
  let step = req.step || provider.resolution;
  if (distance / step > req.maxSamples) {
    step = distance / req.maxSamples;
    warnings.push(`Paso ampliado a ${step.toFixed(1)} m (> resolución ${provider.resolution.toFixed(0)} m): obstáculos más estrechos pueden no detectarse.`);
  }
  const { ea, na, u, len } = pathGeometry(provider, req.a, req.b);
  const n = Math.max(1, Math.ceil(distance / step));
  const f = linspace(0, 1, n + 1);
  const e = f.map((fi) => ea + u[0] * len * fi);
  const nn = f.map((fi) => na + u[1] * len * fi);
  const surface = Array.from(await provider.surfaceXy(e, nn), (v) => (Number.isNaN(v) ? null : v));

  let base;
  if (req.ref === 'abs') base = [0, 0];
  else if (req.ref === 'surface') base = [surface[0], surface[surface.length - 1]];
  else if (req.ref === 'ground') base = await provider.ground([req.a, req.b]);
  else throw new RangeError(`Referencia desconocida: ${req.ref}`);
  if (base.some((v) => v === null)) throw new ProviderError("Sin dato de elevación en uno de los extremos; usa la referencia 'abs'.");

  const profile = f.map((fi, i) => {
    const [lat, lon] = fromUtm(e[i], nn[i], provider.utmZone);
    return { dist: fi * distance, lat, lon, surface: surface[i] };
  });
  return [analyse(profile, base[0] + req.h1, base[1] + req.h2, req.freqMhz * 1e6, req.k, req.fresnel), warnings];
}

async function computeCorridor(provider, a, b, width = 200, maxCells = 1500000) {
  const { ea, na, u, len } = pathGeometry(provider, a, b);
  const v = [-u[1], u[0]];
  const step = Math.max(provider.resolution, Math.sqrt((len * width) / maxCells));
  const nAlong = Math.ceil(len / step) + 1;
  const nCross = Math.ceil(width / step) + 1;
  const t = linspace(0, len, nAlong);
  const c = linspace(-width / 2, width / 2, nCross);
  const e = new Float64Array(nAlong * nCross);
  const n = new Float64Array(nAlong * nCross);
  for (let i = 0; i < nAlong; i++) {
    for (let j = 0; j < nCross; j++) {
      e[i * nCross + j] = ea + u[0] * t[i] + v[0] * c[j];
      n[i * nCross + j] = na + u[1] * t[i] + v[1] * c[j];
    }
  }
  const heights = Float32Array.from(await provider.surfaceXy(e, n, step));
  return { heights, nAlong, nCross, stepAlong: len / (nAlong - 1), stepCross: width / (nCross - 1), width, origin: [ea, na], along: u, cross: v, utmZone: provider.utmZone };
}

// Obstruction span with the position of its highest point.
function obstruction(samples, start, end, depth) {
  const span = samples.filter((s) => s.dist >= start && s.dist <= end);
  const top = span.reduce((m, s) => (-(s.clearance ?? 0) > -(m.clearance ?? 0) ? s : m));
  return { from_m: start, to_m: end, depth_m: depth, dist_m: top.dist, lat: top.lat, lon: top.lon };
}

async function linkPayload(q, opts = {}) {
  const a = parsePoint(q.a);
  const b = parsePoint(q.b);
  const req = {
    a, b, h1: floatParam(q, 'h1', 2), h2: floatParam(q, 'h2', 2), ref: q.ref || 'surface', freqMhz: floatParam(q, 'freq', 5800),
    k: floatParam(q, 'k', 4 / 3), fresnel: floatParam(q, 'fresnel', 0.6), step: null, maxSamples: 20000,
  };
  const provider = await makeProvider([a, b], opts);
  const [res, warnings] = await computeLink(provider, req);
  const width = Math.min(Math.max(floatParam(q, 'width', 200), 20), 1000);
  const cor = await computeCorridor(provider, a, b, width);

  let min = Infinity;
  let max = -Infinity;
  for (const h of cor.heights) if (!Number.isNaN(h)) { min = Math.min(min, h); max = Math.max(max, h); }
  const corners = [];
  for (const t of [0, cor.stepAlong * (cor.nAlong - 1)]) {
    for (const c of [-width / 2, width / 2]) {
      corners.push([cor.origin[0] + cor.along[0] * t + cor.cross[0] * c, cor.origin[1] + cor.along[1] * t + cor.cross[1] * c]);
    }
  }
  const xs = corners.map((p) => p[0]);
  const ys = corners.map((p) => p[1]);
  const bbox = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
  const [wms, layer, crs] = ORTHO;
  const span = Math.max(bbox[2] - bbox[0], bbox[3] - bbox[1]);
  const px = Math.min(4096, Math.max(512, Math.trunc(span / 0.5)));
  const w = Math.trunc((px * (bbox[2] - bbox[0])) / span);
  const h = Math.trunc((px * (bbox[3] - bbox[1])) / span);
  const orthoUrl = `${wms}?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=${layer}&STYLES=&CRS=${crs}`
    + `&BBOX=${bbox.map((x) => x.toFixed(2)).join(',')}&WIDTH=${w}&HEIGHT=${h}&FORMAT=image/jpeg`;

  const s = res.samples;
  const le = Buffer.from(cor.heights.buffer, cor.heights.byteOffset, cor.heights.byteLength); // little-endian on every target
  return {
    source: provider.description,
    resolution_m: provider.resolution,
    warnings,
    summary: {
      distance_m: res.distance,
      h1_abs_m: res.h1,
      h2_abs_m: res.h2,
      los_clear: res.losClear,
      fresnel_clear: res.fresnelClear,
      fresnel_fraction: res.fresnelFraction,
      freq_hz: res.freqHz,
      k: res.k,
      fspl_db: res.fspl,
      missing: res.missing,
      raise_for_los_m: res.raiseForLos,
      raise_for_fresnel_m: res.raiseForFresnel,
      worst: res.worst && { dist_m: res.worst.dist, lat: res.worst.lat, lon: res.worst.lon, clearance_m: res.worst.clearance, surface_m: res.worst.surface },
      worst_fresnel: res.worstFresnel && { dist_m: res.worstFresnel.dist, ratio: res.worstFresnel.fresnelRatio, radius_m: res.worstFresnel.fresnelR },
      obstructions: [...res.obstructions].sort((x, y) => y[2] - x[2]).slice(0, 50).map(([f, t, d]) => obstruction(s, f, t, d)),
      n_obstructions: res.obstructions.length,
    },
    profile: {
      dist: s.map((x) => round(x.dist, 2)),
      surface: s.map((x) => num(x.surface)),
      bulge: s.map((x) => round(x.bulge, 3)),
      los: s.map((x) => round(x.los, 3)),
      fresnel_r: s.map((x) => round(x.fresnelR, 3)),
      lat: s.map((x) => round(x.lat, 7)),
      lon: s.map((x) => round(x.lon, 7)),
    },
    corridor: {
      n_along: cor.nAlong,
      n_cross: cor.nCross,
      step_along: cor.stepAlong,
      step_cross: cor.stepCross,
      width_m: cor.width,
      origin: cor.origin,
      along: cor.along,
      cross: cor.cross,
      min: Number.isFinite(min) ? num(min) : 0,
      max: Number.isFinite(max) ? num(max) : 0,
      heights_f32: le.toString('base64'),
      ortho_url: orthoUrl,
      ortho_bbox: bbox,
    },
  };
}

async function pointPayload(q, opts = {}) {
  const p = parsePoint(q.p);
  const provider = await makeProvider([p], opts);
  const [surface] = await provider.surface([p]);
  const [ground] = await provider.ground([p]);
  return { lat: p[0], lon: p[1], surface_m: num(surface), ground_m: num(ground), source: provider.description };
}

module.exports = { linkPayload, pointPayload, computeLink, parsePoint };
