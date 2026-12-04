'use strict';
// Geodesy and radio-path geometry helpers.

const EARTH_RADIUS_M = 6371008.8;
const SPEED_OF_LIGHT = 299792458.0;
const rad = (d) => (d * Math.PI) / 180;

function haversineM(lat1, lon1, lat2, lon2) {
  const p1 = rad(lat1);
  const p2 = rad(lat2);
  const a = Math.sin((p2 - p1) / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(rad(lon2 - lon1) / 2) ** 2;
  return 2 * EARTH_RADIUS_M * Math.asin(Math.sqrt(a));
}

// k is the effective-Earth-radius factor (4/3 for standard refraction).
const earthBulgeM = (d1, d2, k) => (d1 * d2) / (2 * k * EARTH_RADIUS_M);

function fresnelRadiusM(d1, d2, freqHz, zone = 1) {
  if (d1 <= 0 || d2 <= 0) return 0;
  return Math.sqrt((zone * (SPEED_OF_LIGHT / freqHz) * d1 * d2) / (d1 + d2));
}

const fsplDb = (distanceM, freqHz) => 20 * Math.log10(distanceM) + 20 * Math.log10(freqHz) - 147.55;

module.exports = { haversineM, earthBulgeM, fresnelRadiusM, fsplDb };
