import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const $ = (id) => document.getElementById(id);
const fmt = (v, d = 1) => (v == null || Number.isNaN(v) ? '—' : Number(v).toFixed(d));
// Always the ICGC 1 m photogrammetric surface model, the most recent one.
const SOURCE = { source: 'icgc', dataset: 'correlacio' };
const COLORS = { a: '#0969da', b: '#8250df', ok: '#1a7f37', bad: '#cf222e' };

// ---------------------------------------------------------------------------
// State
// ---------------------------------------------------------------------------
const state = { a: null, b: null, picking: null, data: null };
let needsRender = true; // 3D view redraw flag
const requestRender = () => { needsRender = true; };

// ---------------------------------------------------------------------------
// Map (Leaflet)
// ---------------------------------------------------------------------------
const map = L.map('map', { zoomControl: true }).setView([41.7, 1.8], 8);
const icgc = (kind, ext) => L.tileLayer(
  `https://geoserveis.icgc.cat/servei/catalunya/mapa-base/wmts/${kind}/MON3857NW/{z}/{x}/{y}.${ext}`,
  { maxZoom: 20, maxNativeZoom: 19, attribution: '© <a href="https://www.icgc.cat">ICGC</a>' });
const layers = {
  'ICGC orthophoto': icgc('orto', 'png'),
  'ICGC topographic': icgc('topografic', 'png'),
  'PNOA (IGN)': L.tileLayer.wms('https://www.ign.es/wms-inspire/pnoa-ma', {
    layers: 'OI.OrthoimageCoverage', format: 'image/jpeg', maxZoom: 20, attribution: '© IGN' }),
  'OpenStreetMap': L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19, attribution: '© OpenStreetMap' }),
};
layers['ICGC orthophoto'].addTo(map);
L.control.layers(layers).addTo(map);
L.control.scale({ imperial: false }).addTo(map);

const pinIcon = (k) => L.divIcon({
  className: '', iconSize: [26, 26], iconAnchor: [13, 26],
  html: `<div class="pin" style="background:${COLORS[k]}"><span>${k.toUpperCase()}</span></div>` });
const markers = {};
let pathLine = null;
const obstacleLayer = L.layerGroup().addTo(map);
const cursorMarker = L.circleMarker([0, 0], { radius: 6, color: '#000', weight: 2, fillColor: '#ffd33d', fillOpacity: 1 });

function setPoint(k, latlng, { pan = false } = {}) {
  const ll = L.latLng(latlng);
  state[k] = ll;
  $(k).value = `${ll.lat.toFixed(6)},${ll.lng.toFixed(6)}`;
  if (!markers[k]) {
    markers[k] = L.marker(ll, { icon: pinIcon(k), draggable: true }).addTo(map);
    markers[k].on('dragend', () => setPoint(k, markers[k].getLatLng()));
  } else {
    markers[k].setLatLng(ll);
  }
  if (pan) map.setView(ll, Math.max(map.getZoom(), 17));
  drawPath();
  pointInfo(k);
  $('go').disabled = !(state.a && state.b);
}

function drawPath(color = '#ffd33d') {
  if (pathLine) map.removeLayer(pathLine);
  pathLine = null;
  if (state.a && state.b) {
    pathLine = L.polyline([state.a, state.b], { color, weight: 4, opacity: 0.9, dashArray: color === '#ffd33d' ? '8 6' : null }).addTo(map);
  }
}

function setPicking(k) {
  state.picking = state.picking === k ? null : k;
  document.querySelectorAll('.pt').forEach((el) => el.classList.toggle('picking', el.dataset.k === state.picking));
  map.getContainer().classList.toggle('picking', !!state.picking);
}

map.on('click', (e) => {
  const k = state.picking || (!state.a ? 'a' : !state.b ? 'b' : null);
  if (!k) { status('A and B are already placed: drag them, or use ⌖ to place one again.'); return; }
  setPoint(k, e.latlng);
  if (state.picking) setPicking(null);
});
document.querySelectorAll('.pick').forEach((b) => b.addEventListener('click', () => setPicking(b.dataset.k)));

for (const k of ['a', 'b']) {
  $(k).addEventListener('change', () => {
    const p = parseLatLon($(k).value);
    if (p) setPoint(k, p, { pan: true }); else status('Format: lat,lon (e.g. 41.3875,2.1700)', true);
  });
}
$('swap').addEventListener('click', () => {
  const a = state.a, b = state.b, h1 = $('h1').value;
  $('h1').value = $('h2').value; $('h2').value = h1;
  if (b) setPoint('a', b); if (a) setPoint('b', a);
});

function parseLatLon(text) {
  const m = text.trim().match(/^(-?\d+(?:\.\d+)?)\s*[,;\s]\s*(-?\d+(?:\.\d+)?)$/);
  if (!m) return null;
  const lat = +m[1], lon = +m[2];
  return Math.abs(lat) <= 90 && Math.abs(lon) <= 180 ? [lat, lon] : null;
}

async function pointInfo(k) {
  const ll = state[k];
  const el = $(`${k}-info`);
  el.textContent = '…';
  try {
    const q = new URLSearchParams({ p: `${ll.lat},${ll.lng}`, ...SOURCE });
    const r = await (await fetch(`/api/point?${q}`)).json();
    if (r.error) throw new Error(r.error);
    if (state[k] !== ll) return;
    const obj = r.surface_m != null && r.ground_m != null ? r.surface_m - r.ground_m : null;
    el.innerHTML = `surface <b>${fmt(r.surface_m)}</b> · ground ${fmt(r.ground_m)} m` +
      (obj != null && obj > 1.5 ? `<br>object/building ${fmt(obj)} m` : '');
  } catch (e) { el.textContent = 'no data'; }
}

// ---------------------------------------------------------------------------
// Search (ICGC geocoder + raw coordinates)
// ---------------------------------------------------------------------------
let searchTimer = null, searchSeq = 0;
$('q').addEventListener('input', () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(search, 300);
});
$('q').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') { clearTimeout(searchTimer); search(true); }
});

async function search(goFirst = false) {
  const text = $('q').value.trim();
  const ul = $('results');
  if (text.length < 3) { ul.innerHTML = ''; return; }
  const coords = parseLatLon(text);
  let items = [];
  if (coords) {
    items = [{ name: `${coords[0]}, ${coords[1]}`, sub: 'coordinates', ll: coords }];
  } else {
    const seq = ++searchSeq;
    try {
      const url = `https://eines.icgc.cat/geocodificador/autocompletar?text=${encodeURIComponent(text)}&size=8`;
      const r = await (await fetch(url)).json();
      if (seq !== searchSeq) return;
      items = (r.features || []).map((f) => ({
        name: f.properties.nom || f.properties.etiqueta,
        sub: f.properties.etiqueta,
        ll: [f.geometry.coordinates[1], f.geometry.coordinates[0]],
      }));
    } catch (e) {
      ul.innerHTML = '<li>Could not reach the ICGC geocoder</li>';
      return;
    }
  }
  ul.innerHTML = '';
  if (!items.length) { ul.innerHTML = '<li>No results (the geocoder covers Catalonia; elsewhere, type lat,lon)</li>'; return; }
  for (const it of items) {
    const li = document.createElement('li');
    li.innerHTML = `<span class="name">${escapeHtml(it.name)}<small>${escapeHtml(it.sub || '')}</small></span>
      <button class="a" title="Set as A">A</button><button class="b" title="Set as B">B</button>`;
    li.querySelector('.name').addEventListener('click', () => map.setView(it.ll, 18));
    li.querySelector('button.a').addEventListener('click', () => setPoint('a', it.ll, { pan: true }));
    li.querySelector('button.b').addEventListener('click', () => setPoint('b', it.ll, { pan: true }));
    ul.appendChild(li);
  }
  if (goFirst) map.setView(items[0].ll, 18);
}
const escapeHtml = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

// ---------------------------------------------------------------------------
// Compute
// ---------------------------------------------------------------------------
function status(msg, error = false) {
  $('status').textContent = msg || '';
  $('status').classList.toggle('error', error);
}

function params() {
  return {
    a: `${state.a.lat.toFixed(7)},${state.a.lng.toFixed(7)}`,
    b: `${state.b.lat.toFixed(7)},${state.b.lng.toFixed(7)}`,
    h1: $('h1').value, h2: $('h2').value, ref: $('ref').value, freq: $('freq').value,
    fresnel: (+$('fresnel').value / 100).toString(), k: $('k').value, ...SOURCE,
    width: $('width').value,
  };
}

$('go').addEventListener('click', compute);
async function compute() {
  if (!state.a || !state.b) return;
  const p = params();
  history.replaceState(null, '', '#' + new URLSearchParams(p));
  $('go').disabled = true;
  status('Downloading the surface model and computing…');
  $('empty3d').hidden = false;
  $('empty3d').textContent = 'Loading the 3D corridor';
  $('empty3d').classList.add('loading');
  const t0 = performance.now();
  try {
    const resp = await fetch(`/api/link?${new URLSearchParams(p)}`);
    const data = await resp.json();
    if (!resp.ok || data.error) throw new Error(data.error || resp.statusText);
    state.data = data;
    renderResult(data);
    renderMap(data);
    build3d(data);
    drawProfile();
    status(`Computed in ${((performance.now() - t0) / 1000).toFixed(1)} s`);
  } catch (e) {
    status(e.message, true);
    $('empty3d').textContent = 'Could not compute';
  } finally {
    $('empty3d').classList.remove('loading');
    $('go').disabled = false;
  }
}

function renderResult(d) {
  const s = d.summary;
  const ok = s.los_clear;
  const frPct = s.worst_fresnel ? Math.round(s.worst_fresnel.ratio * 100) : null;
  const el = $('result');
  el.hidden = false;
  el.innerHTML = `
    <div class="verdict ${ok ? 'ok' : 'bad'}">${ok ? '✔ Line of sight' : '✖ No line of sight'}</div>
    <dl class="kv">
      <dt>Distance</dt><dd>${(s.distance_m / 1000).toFixed(3)} km</dd>
      <dt>Antennas (altitude)</dt><dd>A ${fmt(s.h1_abs_m)} m · B ${fmt(s.h2_abs_m)} m</dd>
      <dt>Minimum clearance</dt><dd>${s.worst ? `${s.worst.clearance_m >= 0 ? '+' : ''}${fmt(s.worst.clearance_m)} m at ${fmt(s.worst.dist_m, 0)} m from A` : '—'}</dd>
      <dt>Fresnel ${Math.round(s.fresnel_fraction * 100)}%</dt>
      <dd class="fres ${s.fresnel_clear ? 'ok' : 'bad'}">${s.fresnel_clear ? 'clear' : 'obstructed'}${frPct != null ? ` (worst ${frPct}% of F1)` : ''}</dd>
      <dt>FSPL ${fmt(s.freq_hz / 1e6, 0)} MHz</dt><dd>${fmt(s.fspl_db)} dB</dd>
      <dt>Samples</dt><dd>${d.profile.dist.length}${s.missing ? ` (${s.missing} without data)` : ''}</dd>
    </dl>
    ${(s.raise_for_los_m > 0 || s.raise_for_fresnel_m > 0) ? `<div class="raise">Raising <b>both</b> antennas:
      +${fmt(s.raise_for_los_m)} m → line of sight<br>+${fmt(s.raise_for_fresnel_m)} m → ${Math.round(s.fresnel_fraction * 100)}% of F1 clear</div>` : ''}
    ${d.warnings.map((w) => `<div class="warn">⚠ ${escapeHtml(w)}</div>`).join('')}
    ${s.n_obstructions ? `<div style="margin-top:8px"><b>${s.n_obstructions}</b> obstructions (by height):</div><ul class="obs">${
      s.obstructions.slice(0, 15).map((o, i) => `<li data-i="${i}"><span>${fmt(o.from_m, 0)}${o.to_m > o.from_m ? `–${fmt(o.to_m, 0)}` : ''} m from A</span><b>+${fmt(o.depth_m)} m</b></li>`).join('')
    }</ul>` : ''}
    <div class="src">Source: ${escapeHtml(d.source)} · k=${fmt(s.k, 3)} · corridor ${d.corridor.n_along}×${d.corridor.n_cross} cells (${fmt(d.corridor.step_along, 1)} m)</div>`;
  el.querySelectorAll('.obs li').forEach((li) => li.addEventListener('click', () => {
    const o = s.obstructions[+li.dataset.i];
    focusDistance(o.dist_m);
    map.setView([o.lat, o.lon], Math.max(map.getZoom(), 18));
  }));
}

function renderMap(d) {
  drawPath(d.summary.los_clear ? COLORS.ok : COLORS.bad);
  obstacleLayer.clearLayers();
  for (const o of d.summary.obstructions) {
    L.circleMarker([o.lat, o.lon], { radius: 5, color: '#fff', weight: 1, fillColor: COLORS.bad, fillOpacity: 1 })
      .bindTooltip(`${fmt(o.dist_m, 0)} m from A: ${fmt(o.depth_m)} m above the line`)
      .addTo(obstacleLayer);
  }
  map.fitBounds(L.latLngBounds([state.a, state.b]).pad(0.15));
}

// ---------------------------------------------------------------------------
// 3D view (three.js)
// ---------------------------------------------------------------------------
const container = $('three');
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
container.appendChild(renderer.domElement);
const scene = new THREE.Scene();
scene.background = new THREE.Color('#cfdbe6');
const camera = new THREE.PerspectiveCamera(45, 1, 0.5, 200000);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.maxPolarAngle = Math.PI * 0.495;
scene.add(new THREE.HemisphereLight(0xffffff, 0x667788, 1.6));
const sun = new THREE.DirectionalLight(0xffffff, 1.6);
sun.position.set(-1, 2, 1.5);
scene.add(sun);

const world = new THREE.Group(); // y is scaled by the vertical exaggeration
scene.add(world);
const overlay = new THREE.Group(); // labels, not scaled
scene.add(overlay);
const view = { mesh: null, fresnel: null, tex: null, base: 0, xScale: 1, length: 1, cams: null, lastCam: null, cursor: null };

function resize() {
  const w = container.clientWidth, h = container.clientHeight;
  renderer.setSize(w, h);
  needsRender = true;
  camera.aspect = w / Math.max(h, 1);
  camera.updateProjectionMatrix();
  drawProfile();
}
new ResizeObserver(resize).observe(container);

function clearGroup(g) {
  for (const c of [...g.children]) {
    g.remove(c);
    c.traverse?.((o) => { o.geometry?.dispose(); if (o.material) [].concat(o.material).forEach((m) => { m.map?.dispose(); m.dispose(); }); });
  }
}

function decodeHeights(b64) {
  const bin = atob(b64);
  const buf = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
  return new Float32Array(buf.buffer);
}

function heightColor(t) {
  // green -> yellow -> brown -> white
  const stops = [[0, [0.36, 0.55, 0.32]], [0.35, [0.85, 0.8, 0.45]], [0.7, [0.6, 0.42, 0.3]], [1, [0.95, 0.95, 0.95]]];
  for (let i = 1; i < stops.length; i++) {
    if (t <= stops[i][0]) {
      const [t0, c0] = stops[i - 1], [t1, c1] = stops[i];
      const f = (t - t0) / (t1 - t0);
      return c0.map((v, k) => v + (c1[k] - v) * f);
    }
  }
  return stops[stops.length - 1][1];
}

function build3d(d) {
  clearGroup(world); clearGroup(overlay);
  view.tex = null;
  const c = d.corridor, p = d.profile, s = d.summary;
  const H = decodeHeights(c.heights_f32);
  const na = c.n_along, nc = c.n_cross;
  const lengthGrid = (na - 1) * c.step_along;
  view.xScale = lengthGrid / s.distance_m; // profile distance -> corridor x
  view.length = lengthGrid;
  // Base level: lowest of terrain and antenna heights, so everything sits above y=0
  const base = Math.min(c.min ?? 0, s.h1_abs_m, s.h2_abs_m) - 2;
  view.base = base;
  const range = Math.max((c.max ?? 0) - (c.min ?? 0), 1);

  const pos = new Float32Array(na * nc * 3);
  const uv = new Float32Array(na * nc * 2);
  const col = new Float32Array(na * nc * 3);
  const [bx0, by0, bx1, by1] = c.ortho_bbox;
  for (let i = 0; i < na; i++) {
    const t = i * c.step_along;
    for (let j = 0; j < nc; j++) {
      const cr = -c.width_m / 2 + j * c.step_cross;
      const k = i * nc + j;
      let h = H[k];
      if (!Number.isFinite(h)) h = c.min ?? base;
      pos[k * 3] = t; pos[k * 3 + 1] = h - base; pos[k * 3 + 2] = -cr;
      const e = c.origin[0] + c.along[0] * t + c.cross[0] * cr;
      const n = c.origin[1] + c.along[1] * t + c.cross[1] * cr;
      uv[k * 2] = (e - bx0) / (bx1 - bx0);
      uv[k * 2 + 1] = (n - by0) / (by1 - by0);
      const rgb = heightColor(Math.min(1, Math.max(0, (h - c.min) / range)));
      col[k * 3] = rgb[0]; col[k * 3 + 1] = rgb[1]; col[k * 3 + 2] = rgb[2];
    }
  }
  const idx = new Uint32Array((na - 1) * (nc - 1) * 6);
  let q = 0;
  for (let i = 0; i < na - 1; i++) {
    for (let j = 0; j < nc - 1; j++) {
      const a = i * nc + j, b = a + 1, cc = a + nc, dd = cc + 1;
      idx[q++] = a; idx[q++] = cc; idx[q++] = b;
      idx[q++] = b; idx[q++] = cc; idx[q++] = dd;
    }
  }
  const geom = new THREE.BufferGeometry();
  geom.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  geom.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
  geom.setAttribute('color', new THREE.BufferAttribute(col, 3));
  geom.setIndex(new THREE.BufferAttribute(idx, 1));
  geom.computeVertexNormals();
  const mat = new THREE.MeshLambertMaterial({ vertexColors: true, side: THREE.DoubleSide });
  view.mesh = new THREE.Mesh(geom, mat);
  world.add(view.mesh);

  new THREE.TextureLoader().setCrossOrigin('anonymous').load(c.ortho_url, (tex) => {
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = renderer.capabilities.getMaxAnisotropy();
    view.tex = tex;
    applyOrtho();
    requestRender();
  }, undefined, () => status('Could not load the orthophoto; coloured by height.'));

  // Line of sight, drawn with the Earth's bulge subtracted (terrain stays flat).
  const n = p.dist.length;
  const losPts = [];
  for (let i = 0; i < n; i++) losPts.push(new THREE.Vector3(p.dist[i] * view.xScale, p.los[i] - p.bulge[i] - base, 0));
  const losGeom = new THREE.BufferGeometry().setFromPoints(losPts);
  world.add(new THREE.Line(losGeom, new THREE.LineBasicMaterial({ color: s.los_clear ? COLORS.ok : COLORS.bad, linewidth: 2 })));

  // Fresnel zone tube (F1), red where the required fraction is not clear.
  const rings = Math.min(n, 400), seg = 24;
  const fpos = new Float32Array(rings * seg * 3), fcol = new Float32Array(rings * seg * 3);
  const blue = new THREE.Color('#2f81f7'), red = new THREE.Color(COLORS.bad);
  for (let r = 0; r < rings; r++) {
    const i = Math.round(r * (n - 1) / (rings - 1));
    const x = p.dist[i] * view.xScale, y = p.los[i] - p.bulge[i] - base, rad = p.fresnel_r[i];
    const clear = p.surface[i] == null ? Infinity : p.los[i] - (p.surface[i] + p.bulge[i]);
    const colr = clear < s.fresnel_fraction * rad ? red : blue;
    for (let k = 0; k < seg; k++) {
      const ang = (k / seg) * Math.PI * 2, o = (r * seg + k) * 3;
      fpos[o] = x; fpos[o + 1] = y + Math.sin(ang) * rad; fpos[o + 2] = Math.cos(ang) * rad;
      fcol[o] = colr.r; fcol[o + 1] = colr.g; fcol[o + 2] = colr.b;
    }
  }
  const fidx = [];
  for (let r = 0; r < rings - 1; r++) {
    for (let k = 0; k < seg; k++) {
      const a = r * seg + k, b = r * seg + ((k + 1) % seg), c2 = a + seg, d2 = b + seg;
      fidx.push(a, c2, b, b, c2, d2);
    }
  }
  const fgeom = new THREE.BufferGeometry();
  fgeom.setAttribute('position', new THREE.BufferAttribute(fpos, 3));
  fgeom.setAttribute('color', new THREE.BufferAttribute(fcol, 3));
  fgeom.setIndex(fidx);
  view.fresnel = new THREE.Mesh(fgeom, new THREE.MeshBasicMaterial({
    vertexColors: true, transparent: true, opacity: 0.25, side: THREE.DoubleSide, depthWrite: false }));
  view.fresnel.visible = $('show-fresnel').checked;
  world.add(view.fresnel);

  // Obstacles: points on top of the blocking surface
  const obs = [];
  for (let i = 1; i < n - 1; i++) {
    if (p.surface[i] != null && p.los[i] < p.surface[i] + p.bulge[i]) {
      obs.push(p.dist[i] * view.xScale, p.surface[i] - base, 0);
    }
  }
  if (obs.length) {
    const og = new THREE.BufferGeometry();
    og.setAttribute('position', new THREE.Float32BufferAttribute(obs, 3));
    world.add(new THREE.Points(og, new THREE.PointsMaterial({ color: COLORS.bad, size: 6, sizeAttenuation: false })));
  }

  // Masts from the surface at each end up to the antenna
  const mast = (x, from, to, color) => {
    const g = new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(x, from - base, 0), new THREE.Vector3(x, to - base, 0)]);
    world.add(new THREE.Line(g, new THREE.LineBasicMaterial({ color })));
  };
  mast(0, p.surface[0] ?? s.h1_abs_m, s.h1_abs_m, COLORS.a);
  mast(lengthGrid, p.surface[n - 1] ?? s.h2_abs_m, s.h2_abs_m, COLORS.b);
  view.labels = [
    { sprite: label('A', COLORS.a), x: 0, h: s.h1_abs_m },
    { sprite: label('B', COLORS.b), x: lengthGrid, h: s.h2_abs_m },
  ];
  view.labels.forEach((l) => overlay.add(l.sprite));

  view.cursor = new THREE.Mesh(new THREE.SphereGeometry(1, 16, 12), new THREE.MeshBasicMaterial({ color: '#ffd33d' }));
  view.cursor.visible = false;
  overlay.add(view.cursor);

  applyExaggeration();
  needsRender = true;
  const topY = Math.max(c.max ?? 0, s.h1_abs_m, s.h2_abs_m) - base;
  view.cams = {
    side: { target: [lengthGrid / 2, topY * 0.3, 0],
            pos: [lengthGrid * 0.35, topY + lengthGrid * 0.22, Math.max(lengthGrid * 0.35, c.width_m * 1.5)] },
    // Behind and above each antenna, slightly to the side, looking down the link
    a: { target: [lengthGrid * 0.35, s.h1_abs_m - base, 0],
         pos: [-Math.max(60, lengthGrid * 0.06), s.h1_abs_m - base + Math.max(40, lengthGrid * 0.04), Math.max(40, lengthGrid * 0.04)] },
    b: { target: [lengthGrid * 0.65, s.h2_abs_m - base, 0],
         pos: [lengthGrid + Math.max(60, lengthGrid * 0.06), s.h2_abs_m - base + Math.max(40, lengthGrid * 0.04), -Math.max(40, lengthGrid * 0.04)] },
  };
  camera.far = lengthGrid * 20 + 5000;
  camera.updateProjectionMatrix();
  setCamera(view.lastCam || 'a');
  $('empty3d').hidden = true;
}

function label(text, color) {
  const cv = document.createElement('canvas');
  cv.width = cv.height = 64;
  const g = cv.getContext('2d');
  g.fillStyle = color; g.beginPath(); g.arc(32, 32, 28, 0, Math.PI * 2); g.fill();
  g.strokeStyle = '#fff'; g.lineWidth = 4; g.stroke();
  g.fillStyle = '#fff'; g.font = 'bold 34px sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle';
  g.fillText(text, 32, 34);
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(cv), depthTest: false, sizeAttenuation: false }));
  sp.renderOrder = 10;
  return sp;
}

function exag() { return +$('exag').value; }
function applyExaggeration() {
  const e = exag();
  $('exag-v').textContent = `${e}×`;
  world.scale.y = e;
  for (const l of view.labels || []) {
    l.sprite.position.set(l.x, (l.h - view.base) * e, 0);
    l.sprite.center.set(0.5, -0.15); // sit just above the antenna
    l.sprite.scale.set(0.045, 0.045, 1); // constant size on screen
  }
  if (view.cursor) view.cursor.scale.setScalar(Math.max(view.length / 400, 1));
  needsRender = true;
}
$('exag').addEventListener('input', applyExaggeration);
$('show-fresnel').addEventListener('change', () => { if (view.fresnel) view.fresnel.visible = $('show-fresnel').checked; needsRender = true; });
$('show-ortho').addEventListener('change', applyOrtho);
function applyOrtho() {
  if (!view.mesh) return;
  const m = view.mesh.material;
  const on = $('show-ortho').checked && view.tex;
  m.map = on ? view.tex : null;
  m.vertexColors = !on;
  m.needsUpdate = true;
  needsRender = true;
}
function setCamera(name) {
  if (!view.cams) return;
  view.lastCam = name;
  const cam = view.cams[name], e = exag();
  camera.position.set(cam.pos[0], cam.pos[1] * e, cam.pos[2]);
  controls.target.set(cam.target[0], cam.target[1] * e, cam.target[2]);
  controls.update();
  needsRender = true;
}
document.querySelectorAll('[data-cam]').forEach((b) => b.addEventListener('click', () => setCamera(b.dataset.cam)));

function focusDistance(dist) {
  const x = dist * view.xScale;
  const dx = x - controls.target.x;
  controls.target.x += dx;
  camera.position.x += dx;
  controls.update();
  setCursor(dist);
}

// Hover on the terrain
const ray = new THREE.Raycaster();
const mouse = new THREE.Vector2();
renderer.domElement.addEventListener('pointermove', (ev) => {
  if (!view.mesh || !state.data) return;
  const r = renderer.domElement.getBoundingClientRect();
  mouse.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(mouse, camera);
  const hit = ray.intersectObject(view.mesh, false)[0];
  if (!hit) { $('hover').textContent = ''; return; }
  const h = hit.point.y / exag() + view.base;
  const d = hit.point.x / view.xScale;
  $('hover').innerHTML = `${fmt(d, 0)} m from A · lateral ${fmt(-hit.point.z, 0)} m<br>surface height <b>${fmt(h)}</b> m`;
  setCursor(d, false);
});
renderer.domElement.addEventListener('pointerleave', () => { $('hover').textContent = ''; });

function sampleIndex(dist) {
  const p = state.data.profile.dist;
  let lo = 0, hi = p.length - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (p[m] < dist) lo = m; else hi = m; }
  return dist - p[lo] < p[hi] - dist ? lo : hi;
}

function setCursor(dist, show3d = true) {
  if (!state.data) return;
  const p = state.data.profile;
  const i = sampleIndex(Math.max(0, Math.min(dist, p.dist[p.dist.length - 1])));
  profileCursor = i;
  drawProfile();
  cursorMarker.setLatLng([p.lat[i], p.lon[i]]).addTo(map);
  if (view.cursor && p.surface[i] != null) {
    view.cursor.visible = show3d;
    view.cursor.position.set(p.dist[i] * view.xScale, (p.surface[i] - view.base) * exag(), 0);
    needsRender = true;
  }
}

// Render on demand: only when the camera moves or something changed.
renderer.setAnimationLoop(() => {
  const moved = controls.update();
  if (moved || needsRender) { renderer.render(scene, camera); needsRender = false; }
});

// ---------------------------------------------------------------------------
// 2D profile
// ---------------------------------------------------------------------------
const pc = $('profile');
let profileCursor = null;
function drawProfile() {
  const dpr = window.devicePixelRatio || 1;
  const W = pc.clientWidth, H = pc.clientHeight;
  pc.width = W * dpr; pc.height = H * dpr;
  const g = pc.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, W, H);
  const d = state.data;
  if (!d) return;
  const p = d.profile, s = d.summary, n = p.dist.length;
  const ml = 48, mr = 12, mt = 10, mb = 20;
  let lo = Infinity, hi = -Infinity;
  for (let i = 0; i < n; i++) {
    if (p.surface[i] != null) { lo = Math.min(lo, p.surface[i] + p.bulge[i]); hi = Math.max(hi, p.surface[i] + p.bulge[i]); }
    lo = Math.min(lo, p.los[i] - p.fresnel_r[i]); hi = Math.max(hi, p.los[i] + p.fresnel_r[i]);
  }
  const pad = (hi - lo) * 0.08 || 1; lo -= pad; hi += pad;
  const D = s.distance_m;
  const X = (v) => ml + (v / D) * (W - ml - mr);
  const Y = (h) => mt + (hi - h) / (hi - lo) * (H - mt - mb);

  g.font = '11px system-ui'; g.fillStyle = '#656d76'; g.strokeStyle = '#eee'; g.lineWidth = 1;
  for (let k = 0; k <= 4; k++) {
    const h = lo + (hi - lo) * k / 4;
    g.beginPath(); g.moveTo(ml, Y(h)); g.lineTo(W - mr, Y(h)); g.stroke();
    g.textAlign = 'right'; g.fillText(h.toFixed(0), ml - 4, Y(h) + 4);
    const x = D * k / 4;
    g.textAlign = 'center'; g.fillText(`${x.toFixed(0)} m`, X(x), H - 5);
  }
  // Fresnel band
  g.fillStyle = 'rgba(47,129,247,0.12)';
  g.beginPath();
  for (let i = 0; i < n; i++) g.lineTo(X(p.dist[i]), Y(p.los[i] + p.fresnel_r[i]));
  for (let i = n - 1; i >= 0; i--) g.lineTo(X(p.dist[i]), Y(p.los[i] - p.fresnel_r[i]));
  g.fill();
  // Surface (+ bulge)
  g.fillStyle = 'rgba(110,119,129,0.65)';
  g.beginPath(); g.moveTo(X(0), Y(lo));
  for (let i = 0; i < n; i++) g.lineTo(X(p.dist[i]), Y((p.surface[i] ?? lo) + p.bulge[i]));
  g.lineTo(X(D), Y(lo)); g.fill();
  // Required fraction of F1
  g.setLineDash([4, 3]); g.strokeStyle = '#2f81f7';
  g.beginPath();
  for (let i = 0; i < n; i++) g.lineTo(X(p.dist[i]), Y(p.los[i] - s.fresnel_fraction * p.fresnel_r[i]));
  g.stroke(); g.setLineDash([]);
  // LOS
  g.strokeStyle = s.los_clear ? COLORS.ok : COLORS.bad; g.lineWidth = 2;
  g.beginPath(); g.moveTo(X(0), Y(p.los[0])); g.lineTo(X(D), Y(p.los[n - 1])); g.stroke();
  // Obstacles
  g.fillStyle = COLORS.bad;
  for (let i = 1; i < n - 1; i++) {
    if (p.surface[i] != null && p.los[i] < p.surface[i] + p.bulge[i]) g.fillRect(X(p.dist[i]) - 1, Y(p.surface[i] + p.bulge[i]) - 1, 2, 2);
  }
  // Cursor
  if (profileCursor != null) {
    const i = profileCursor, x = X(p.dist[i]);
    g.strokeStyle = '#000'; g.lineWidth = 1;
    g.beginPath(); g.moveTo(x, mt); g.lineTo(x, H - mb); g.stroke();
    const clear = p.surface[i] == null ? null : p.los[i] - p.surface[i] - p.bulge[i];
    const txt = `${p.dist[i].toFixed(0)} m · surface ${fmt(p.surface[i])} · line ${fmt(p.los[i])} · clearance ${clear == null ? '—' : (clear >= 0 ? '+' : '') + clear.toFixed(1)} m · F1 ${fmt(p.fresnel_r[i])} m`;
    g.font = '12px system-ui';
    const w = g.measureText(txt).width + 12;
    const bx = Math.min(Math.max(x - w / 2, ml), W - mr - w);
    g.fillStyle = 'rgba(255,255,255,.95)'; g.fillRect(bx, mt, w, 18);
    g.fillStyle = '#1f2328'; g.textAlign = 'left'; g.fillText(txt, bx + 6, mt + 13);
  }
}
pc.addEventListener('pointermove', (ev) => {
  if (!state.data) return;
  const r = pc.getBoundingClientRect();
  const ml = 48, mr = 12;
  const f = (ev.clientX - r.left - ml) / (r.width - ml - mr);
  setCursor(Math.max(0, Math.min(1, f)) * state.data.summary.distance_m);
});
pc.addEventListener('click', () => { if (profileCursor != null) focusDistance(state.data.profile.dist[profileCursor]); });

// ---------------------------------------------------------------------------
// Restore from URL (#a=..&b=..)
// ---------------------------------------------------------------------------
(function restore() {
  const h = new URLSearchParams(location.hash.slice(1));
  for (const k of ['h1', 'h2', 'ref', 'freq', 'k', 'width']) if (h.get(k)) $(k).value = h.get(k);
  if (h.get('fresnel')) $('fresnel').value = Math.round(+h.get('fresnel') * 100);
  const a = h.get('a') && parseLatLon(h.get('a')), b = h.get('b') && parseLatLon(h.get('b'));
  if (a) setPoint('a', a);
  if (b) setPoint('b', b);
  if (a && b) { map.fitBounds(L.latLngBounds([a, b]).pad(0.2)); compute(); }
})();
