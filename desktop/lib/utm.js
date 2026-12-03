'use strict';
// Geographic <-> UTM (ETRS89 / GRS80) with the Krüger series, accurate to ~1 mm.

const A = 6378137.0;
const F = 1 / 298.257222101;
const K0 = 0.9996;
const N = F / (2 - F);
const RECT = (A / (1 + N)) * (1 + N ** 2 / 4 + N ** 4 / 64);
const ALPHA = [N / 2 - (2 * N ** 2) / 3 + (5 * N ** 3) / 16, (13 * N ** 2) / 48 - (3 * N ** 3) / 5, (61 * N ** 3) / 240];
const BETA = [N / 2 - (2 * N ** 2) / 3 + (37 * N ** 3) / 96, N ** 2 / 48 + N ** 3 / 15, (17 * N ** 3) / 480];
const DELTA = [2 * N - (2 * N ** 2) / 3 - 2 * N ** 3, (7 * N ** 2) / 3 - (8 * N ** 3) / 5, (56 * N ** 3) / 15];
const E2 = (2 * Math.sqrt(N)) / (1 + N);
const rad = (d) => (d * Math.PI) / 180;
const deg = (r) => (r * 180) / Math.PI;

function toUtm(lat, lon, zone = 31) {
  const phi = rad(lat);
  const lam = rad(lon) - rad(zone * 6 - 183);
  const t = Math.sinh(Math.atanh(Math.sin(phi)) - E2 * Math.atanh(E2 * Math.sin(phi)));
  const xi = Math.atan2(t, Math.cos(lam));
  const eta = Math.atanh(Math.sin(lam) / Math.sqrt(1 + t * t));
  let e = eta;
  let n = xi;
  ALPHA.forEach((a, i) => {
    const j = i + 1;
    e += a * Math.cos(2 * j * xi) * Math.sinh(2 * j * eta);
    n += a * Math.sin(2 * j * xi) * Math.cosh(2 * j * eta);
  });
  return [500000 + K0 * RECT * e, K0 * RECT * n];
}

function fromUtm(easting, northing, zone = 31) {
  const xi = northing / (K0 * RECT);
  const eta = (easting - 500000) / (K0 * RECT);
  let xiP = xi;
  let etaP = eta;
  BETA.forEach((b, i) => {
    const j = i + 1;
    xiP -= b * Math.sin(2 * j * xi) * Math.cosh(2 * j * eta);
    etaP -= b * Math.cos(2 * j * xi) * Math.sinh(2 * j * eta);
  });
  const chi = Math.asin(Math.sin(xiP) / Math.cosh(etaP));
  let phi = chi;
  DELTA.forEach((d, i) => { phi += d * Math.sin(2 * (i + 1) * chi); });
  const lam = rad(zone * 6 - 183) + Math.atan2(Math.sinh(etaP), Math.cos(xiP));
  return [deg(phi), deg(lam)];
}

module.exports = { toUtm, fromUtm };
