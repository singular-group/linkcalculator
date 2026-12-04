'use strict';
// HTTP helpers with retries.

const { version } = require('../package.json');

const USER_AGENT = `linkcalculator/${version}`;

class ProviderError extends Error {}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function httpGet(url, { headers = {}, retries = 3, timeoutMs = 60000 } = {}) {
  let last;
  for (let attempt = 0; attempt < retries; attempt++) {
    try {
      const resp = await fetch(url, { headers: { 'User-Agent': USER_AGENT, ...headers }, signal: AbortSignal.timeout(timeoutMs) });
      if (resp.ok) return Buffer.from(await resp.arrayBuffer());
      last = `HTTP ${resp.status}`;
      if (resp.status < 500) break;
    } catch (err) {
      last = err.message;
    }
    await sleep(1500 * (attempt + 1));
  }
  throw new ProviderError(`GET failed (${last}): ${url}`);
}

async function httpGetRange(url, start, length) {
  const data = await httpGet(url, { headers: { Range: `bytes=${start}-${start + length - 1}` } });
  if (data.length !== length) throw new ProviderError(`Rango incompleto (${data.length}/${length} bytes) en ${url}`);
  return data;
}

// Runs fn over items with at most `limit` in flight; results keep the input order.
async function pool(items, limit, fn) {
  const out = new Array(items.length);
  let next = 0;
  const worker = async () => {
    while (next < items.length) {
      const i = next++;
      out[i] = await fn(items[i]);
    }
  };
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker));
  return out;
}

module.exports = { ProviderError, httpGet, httpGetRange, pool };
