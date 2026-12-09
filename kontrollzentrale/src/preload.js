// The only bridge between the page and the main process: a fixed list of calls.
const { contextBridge, ipcRenderer, webUtils } = require('electron');

const on = (channel) => (fn) => {
  const h = (_e, payload) => fn(payload);
  ipcRenderer.on(channel, h);
  return () => ipcRenderer.removeListener(channel, h);
};

contextBridge.exposeInMainWorld('kz', {
  isElectron: true,
  hello: () => ipcRenderer.invoke('kz:hello'),
  ready: () => ipcRenderer.invoke('kz:ready'),
  bridge: (cmd, args, timeout) => ipcRenderer.invoke('kz:bridge', cmd, args, timeout),
  start: (spec) => ipcRenderer.invoke('kz:start', spec),
  stopJob: (id) => ipcRenderer.invoke('kz:job-stop', id),
  download: (url) => ipcRenderer.invoke('kz:download', url),
  sources: (thumbs) => ipcRenderer.invoke('kz:sources', thumbs),
  screenAccess: () => ipcRenderer.invoke('kz:screen-access'),
  focusSelf: () => ipcRenderer.invoke('kz:focus-self'),
  dock: (sourceId, stage) => ipcRenderer.invoke('kz:dock', sourceId, stage),
  dockFollow: (stage) => ipcRenderer.invoke('kz:dock-follow', stage),
  dockRelease: () => ipcRenderer.invoke('kz:dock-release'),
  dockState: () => ipcRenderer.invoke('kz:dock-state'),
  openAccessSettings: () => ipcRenderer.invoke('kz:open-access-settings'),
  openScreenSettings: () => ipcRenderer.invoke('kz:open-screen-settings'),
  pick: (kind) => ipcRenderer.invoke('kz:pick', kind),
  openPath: (p) => ipcRenderer.invoke('kz:open-path', p),
  openExternal: (url) => ipcRenderer.invoke('kz:open-external', url),
  settings: (patch) => ipcRenderer.invoke('kz:settings', patch),
  pathOf: (file) => {
    try {
      return webUtils.getPathForFile(file) || '';
    } catch {
      return '';
    }
  },
  onEvent: on('kz:event'),
  onBridgeState: on('kz:bridge-state'),
  onLog: on('kz:log'),
  onRuns: on('kz:runs'),
  onFocus: on('kz:focus'),
  onJob: on('kz:job'),
  onDownload: on('kz:download'),
});
