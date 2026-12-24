'use strict';

const { contextBridge, ipcRenderer } = require('electron');

const api = {
  request(method, params = {}) {
    return ipcRenderer.invoke('tdx:request', { method, params });
  },
  appInfo() {
    return ipcRenderer.invoke('app:info');
  },
  windowControls: {
    minimize: () => ipcRenderer.invoke('window:minimize'),
    toggleMaximize: () => ipcRenderer.invoke('window:toggle-maximize'),
    close: () => ipcRenderer.invoke('window:close'),
    isMaximized: () => ipcRenderer.invoke('window:is-maximized'),
    onMaximizeChange(callback) {
      const listener = (_event, value) => callback(Boolean(value));
      ipcRenderer.on('window:maximized', listener);
      return () => ipcRenderer.removeListener('window:maximized', listener);
    },
  },
  savePng(options) {
    return ipcRenderer.invoke('dialog:save-png', options || {});
  },
  saveCsv(options) {
    return ipcRenderer.invoke('dialog:save-csv', options || {});
  },
  openDataFolder() {
    return ipcRenderer.invoke('shell:open-data-folder');
  },
  notify: {
    show(payload) {
      return ipcRenderer.invoke('notify:show', payload || {});
    },
  },
  snapshotWatch: {
    get: () => ipcRenderer.invoke('snapshot-watch:get'),
    set: (enabled) => ipcRenderer.invoke('snapshot-watch:set', Boolean(enabled)),
    setDue: (enabled) => ipcRenderer.invoke('snapshot-watch:set-due', Boolean(enabled)),
    onOpenResearch(callback) {
      const listener = () => callback();
      ipcRenderer.on('snapshot-watch:open-research', listener);
      return () => ipcRenderer.removeListener('snapshot-watch:open-research', listener);
    },
  },
  llm: {
    getConfig: () => ipcRenderer.invoke('llm:get-config'),
    addProvider: (payload) => ipcRenderer.invoke('llm:add-provider', payload || {}),
    updateProvider: (payload) => ipcRenderer.invoke('llm:update-provider', payload || {}),
    removeProvider: (payload) => ipcRenderer.invoke('llm:remove-provider', payload || {}),
    selectModel: (payload) => ipcRenderer.invoke('llm:select-model', payload || {}),
    testProvider: (payload) => ipcRenderer.invoke('llm:test-provider', payload || {}),
    discoverModels: (payload) => ipcRenderer.invoke('llm:discover-models', payload || {}),
    chat: (payload) => ipcRenderer.invoke('llm:chat', payload || {}),
  },
};

contextBridge.exposeInMainWorld('tdxview', api);
