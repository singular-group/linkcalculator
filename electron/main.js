'use strict';
// Electron app: the viewer in a window, served by a local server whose requests to
// the data sources run in Node, outside the browser's CORS rules.

const { app, BrowserWindow, Menu, shell } = require('electron');
const path = require('path');
const { createServer } = require('./lib/server');

const webDir = app.isPackaged ? path.join(process.resourcesPath, 'web') : path.join(__dirname, '..', 'src', 'linkcalculator', 'web');

app.whenReady().then(() => {
  const server = createServer(webDir, { cacheDir: path.join(app.getPath('userData'), 'tiles') });
  server.listen(0, '127.0.0.1', () => {
    const origin = `http://127.0.0.1:${server.address().port}`;
    console.log(`linkcalculator: ${origin}`);
    const win = new BrowserWindow({ width: 1400, height: 900, title: 'linkcalculator' });
    if (process.platform !== 'darwin') Menu.setApplicationMenu(null);
    // Links to other sites (and the shared #a=… link opened in a new tab) go to the system browser.
    win.webContents.setWindowOpenHandler(({ url }) => {
      if (/^https?:/.test(url)) shell.openExternal(url);
      return { action: 'deny' };
    });
    win.webContents.on('will-navigate', (e, url) => {
      if (!url.startsWith(origin)) { e.preventDefault(); shell.openExternal(url); }
    });
    win.loadURL(`${origin}/`);
  });
  app.on('window-all-closed', () => app.quit());
});
