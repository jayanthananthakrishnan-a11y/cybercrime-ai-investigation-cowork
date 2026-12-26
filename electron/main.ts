import { app, BrowserWindow, dialog, ipcMain } from 'electron';
import * as fs from 'fs';
import * as path from 'path';

const isDev = process.env.ELECTRON_DEV === '1';
const DEV_URL = 'http://127.0.0.1:5173';
const ALLOWED_HOSTS = new Set(['127.0.0.1', 'localhost']);

let mainWindow: BrowserWindow | null = null;

function isAllowedNavigation(targetUrl: string): boolean {
  try {
    const parsed = new URL(targetUrl);
    if (parsed.protocol === 'file:') {
      return true;
    }
    return parsed.protocol === 'http:' && ALLOWED_HOSTS.has(parsed.hostname);
  } catch {
    return false;
  }
}

function createWindow(): void {
  mainWindow = new BrowserWindow({
    width: 1320,
    height: 860,
    minWidth: 1024,
    minHeight: 680,
    title: 'AI Investigation Chat & CoWork System — TN Police',
    backgroundColor: '#0B1F3A',
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
    },
  });

  // Strict offline guardrail: block external popups & non-loopback navigations (FR-14.2, FR-14.3)
  mainWindow.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  mainWindow.webContents.on('will-navigate', (event, url) => {
    if (!isAllowedNavigation(url)) {
      event.preventDefault();
    }
  });

  if (isDev) {
    mainWindow.loadURL(DEV_URL);
  } else {
    const distHtml = path.resolve(__dirname, '..', '..', 'frontend', 'dist', 'index.html');
    mainWindow.loadFile(distHtml);
  }

  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

// IPC: Native manual folder picker for Phase 2 (FR-2.2)
ipcMain.handle('dialog:selectFolder', async () => {
  if (!mainWindow) {
    return null;
  }
  const result = await dialog.showOpenDialog(mainWindow, {
    title: 'Select Case Evidence Folder (Read-Only)',
    properties: ['openDirectory'],
  });
  if (result.canceled || result.filePaths.length === 0) {
    return null;
  }
  return result.filePaths[0];
});

// IPC: Chromium printToPDF for crisp Tamil + English PDFs in Phase 6 (FR-12.4)
ipcMain.handle('pdf:printFromHtml', async (_event, payload: { html: string; outputPath: string }) => {
  const { html, outputPath } = payload;
  if (!html || !outputPath) {
    throw new Error('Invalid PDF print request');
  }
  const resolvedOut = path.isAbsolute(outputPath)
    ? path.resolve(outputPath)
    : path.join(app.getPath('downloads'), path.basename(outputPath));
  fs.mkdirSync(path.dirname(resolvedOut), { recursive: true });

  const printWin = new BrowserWindow({
    show: false,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  try {
    await printWin.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(html)}`);
    const pdfBuffer = await printWin.webContents.printToPDF({
      printBackground: true,
      pageSize: 'A4',
      margins: { top: 0.6, bottom: 0.6, left: 0.6, right: 0.6 },
    });
    fs.writeFileSync(resolvedOut, pdfBuffer);
    return { ok: true, outputPath: resolvedOut, bytes: pdfBuffer.byteLength };
  } finally {
    printWin.destroy();
  }
});

ipcMain.handle('app:getInfo', () => ({
  version: app.getVersion(),
  platform: process.platform,
  offlineMode: true,
}));

app.whenReady().then(() => {
  createWindow();
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});
