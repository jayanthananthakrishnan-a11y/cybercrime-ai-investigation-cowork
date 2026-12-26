import { contextBridge, ipcRenderer } from 'electron';

export interface TnpDesktopBridge {
  isElectron: boolean;
  selectFolder: () => Promise<string | null>;
  printPdfFromHtml: (html: string, outputPath: string) => Promise<{ ok: boolean; outputPath: string; bytes: number }>;
  getAppInfo: () => Promise<{ version: string; platform: string; offlineMode: boolean }>;
}

const bridge: TnpDesktopBridge = {
  isElectron: true,
  selectFolder: () => ipcRenderer.invoke('dialog:selectFolder'),
  printPdfFromHtml: (html: string, outputPath: string) =>
    ipcRenderer.invoke('pdf:printFromHtml', { html, outputPath }),
  getAppInfo: () => ipcRenderer.invoke('app:getInfo'),
};

contextBridge.exposeInMainWorld('tnpDesktop', bridge);
