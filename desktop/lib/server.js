'use strict';
// Local HTTP server for the viewer: its static files and /api/link, /api/point.

const fs = require('fs');
const http = require('http');
const path = require('path');
const { linkPayload, pointPayload } = require('./api');
const { ProviderError } = require('./net');

const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.svg': 'image/svg+xml' };

// webDir: the viewer's files; opts go to the providers (cacheDir).
function createServer(webDir, opts = {}) {
  const send = (res, code, body, type) => {
    res.writeHead(code, { 'Content-Type': type, 'Content-Length': Buffer.byteLength(body), 'Cache-Control': 'no-store' });
    res.end(body);
  };
  const json = (res, code, obj) => send(res, code, JSON.stringify(obj), 'application/json');

  return http.createServer(async (req, res) => {
    const url = new URL(req.url, 'http://localhost');
    const q = Object.fromEntries(url.searchParams);
    try {
      if (url.pathname === '/api/link') return json(res, 200, await linkPayload(q, opts));
      if (url.pathname === '/api/point') return json(res, 200, await pointPayload(q, opts));
      const name = url.pathname === '/' ? 'index.html' : url.pathname.slice(1);
      if (name.includes('/') || name.startsWith('.')) return send(res, 404, 'not found', 'text/plain');
      const file = path.join(webDir, name);
      if (!fs.existsSync(file)) return send(res, 404, 'not found', 'text/plain');
      return send(res, 200, fs.readFileSync(file), TYPES[path.extname(name)] || 'application/octet-stream');
    } catch (err) {
      if (err instanceof RangeError) return json(res, 400, { error: `Parámetros incorrectos: ${err.message}` });
      if (err instanceof ProviderError) return json(res, 502, { error: err.message });
      console.error(err);
      return json(res, 500, { error: `Error interno: ${err.message}` });
    }
  });
}

module.exports = { createServer };
