'use strict';
// The fixtures come from the Python package (make_cog in tests/test_cog_utm.py and
// its analyse/to_utm), so these tests pin the JS port to the same results.

const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const { test } = require('node:test');
const { analyse } = require('../lib/analysis');
const { CogReader } = require('../lib/cog');
const { earthBulgeM, fresnelRadiusM, fsplDb, haversineM } = require('../lib/geo');
const { fromUtm, toUtm } = require('../lib/utm');

const fixtures = path.join(__dirname, 'fixtures');
const expected = JSON.parse(fs.readFileSync(path.join(fixtures, 'expected.json'), 'utf8'));
const close = (a, b, tol, msg) => assert.ok(Math.abs(a - b) <= tol, `${msg ?? ''} ${a} != ${b} ±${tol}`);

test('geo', () => {
  close(haversineM(41, 2, 42, 2), 111195, 10);
  close(earthBulgeM(5000, 5000, 4 / 3), 1.47, 0.01);
  close(fresnelRadiusM(500, 500, 5.8e9), 3.595, 0.01);
  assert.equal(fresnelRadiusM(0, 1000, 5.8e9), 0);
  close(fsplDb(1000, 2.4e9), 100, 0.1);
});

test('utm matches the Python implementation and round-trips', () => {
  for (const [lat, lon, zone, e, n] of expected.utm) {
    const [ge, gn] = toUtm(lat, lon, zone);
    close(ge, e, 1e-6, 'easting');
    close(gn, n, 1e-6, 'northing');
    const [la, lo] = fromUtm(ge, gn, zone);
    close(la, lat, 1e-8);
    close(lo, lon, 1e-8);
  }
});

test('cog reader decodes deflate + predictor 2 tiles', async () => {
  const blob = fs.readFileSync(path.join(fixtures, 'cog.tif'));
  const r = await CogReader.open('mem://x', { fetchRange: async (_u, s, l) => blob.subarray(s, s + l) });
  const c = expected.cog;
  assert.deepEqual(r.bounds, c.bounds);
  assert.equal(r.nodata, -9999);
  const got = await r.sample(c.cols.map((x) => 1000 + x + 0.5), c.rows.map((y) => 2000 - y - 0.5));
  c.values.forEach((v, i) => assert.equal(got[i], Math.fround(v)));
  assert.ok(Number.isNaN(got[5])); // nodata
  assert.ok(Number.isNaN((await r.sample([999], [1999]))[0])); // outside
});

test('analysis matches the Python implementation', () => {
  const a = expected.analysis;
  const res = analyse(a.profile.map(([dist, lat, lon, surface]) => ({ dist, lat, lon, surface })), a.h1, a.h2, a.freq);
  assert.equal(res.obstructions.length, a.obstructions.length);
  res.obstructions.forEach((o, i) => o.forEach((v, j) => close(v, a.obstructions[i][j], 1e-9)));
  close(res.raiseForLos, a.raise_los, 1e-9);
  close(res.raiseForFresnel, a.raise_fresnel, 1e-9);
  assert.equal(res.worst.dist, a.worst_dist);
  assert.equal(res.worstFresnel.dist, a.worst_fresnel_dist);
  assert.equal(res.missing, a.missing);
  assert.equal(res.losClear, a.los_clear);
  assert.equal(res.fresnelClear, a.fresnel_clear);
});

test('analysis: endpoints are ignored', () => {
  const flat = (hs) => hs.map((h, i) => ({ dist: i * 100, lat: 41, lon: 2, surface: h }));
  assert.ok(analyse(flat([100, 0, 0, 100]), 30, 30, 5.8e9).losClear);
  const f = analyse(flat([0, 0, 29, 0, 0]), 30, 30, 5.8e9);
  assert.ok(f.losClear);
  assert.ok(!f.fresnelClear);
});
