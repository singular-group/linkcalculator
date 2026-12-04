'use strict';
// Line-of-sight and Fresnel-zone analysis over a surface profile.

const { earthBulgeM, fresnelRadiusM, fsplDb } = require('./geo');

// profile: [{dist, lat, lon, surface (null = no data)}], antennas at absolute heights.
function analyse(profile, h1, h2, freqHz, k = 4 / 3, fresnelFraction = 0.6) {
  const total = profile[profile.length - 1].dist;
  const samples = profile.map(({ dist, lat, lon, surface }) => {
    const d2 = total - dist;
    const s = {
      dist, lat, lon, surface,
      bulge: earthBulgeM(dist, d2, k),
      los: h1 + (h2 - h1) * (total ? dist / total : 0),
      fresnelR: fresnelRadiusM(dist, d2, freqHz),
      clearance: null,
      fresnelRatio: null,
    };
    if (surface !== null) {
      s.clearance = s.los - (surface + s.bulge);
      if (s.fresnelR > 0) s.fresnelRatio = s.clearance / s.fresnelR;
    }
    return s;
  });

  const interior = samples.slice(1, -1); // endpoints are the antennas themselves
  const known = interior.filter((s) => s.clearance !== null);
  const minBy = (list, f) => list.reduce((m, s) => (m === null || f(s) < f(m) ? s : m), null);
  const worst = minBy(known, (s) => s.clearance);
  const worstFresnel = minBy(known.filter((s) => s.fresnelRatio !== null), (s) => s.fresnelRatio);

  const obstructions = []; // [from, to, depth]
  let cur = null;
  for (const s of interior) {
    if (s.clearance !== null && s.clearance < 0) {
      if (cur === null) cur = [s.dist, s.dist, -s.clearance];
      else { cur[1] = s.dist; cur[2] = Math.max(cur[2], -s.clearance); }
    } else if (cur !== null) { obstructions.push(cur); cur = null; }
  }
  if (cur !== null) obstructions.push(cur);

  return {
    distance: total, h1, h2, k, freqHz, fresnelFraction, samples, obstructions, worst, worstFresnel,
    missing: interior.filter((s) => s.surface === null).length,
    losClear: obstructions.length === 0,
    fresnelClear: worstFresnel === null || worstFresnel.fresnelRatio >= fresnelFraction,
    // Metres to add to both antennas for line of sight / for fresnelFraction of F1.
    raiseForLos: worst ? Math.max(0, -worst.clearance) : 0,
    raiseForFresnel: known.reduce((m, s) => Math.max(m, fresnelFraction * s.fresnelR - s.clearance), 0),
    fspl: fsplDb(total, freqHz),
  };
}

module.exports = { analyse };
