// PROJECT B.A.N.T.A.Y. desktop shell: starts the bundled Python server and shows the app in a frameless window.
const { app, BrowserWindow, ipcMain, dialog } = require("electron");
const { spawn } = require("child_process");
const http = require("http");
const path = require("path");

const URL = "http://127.0.0.1:8765";
// How long to wait for the bundled server before giving up. The old code waited 600 x 100 ms = 60 s, which
// is not enough here: bantay-server.exe is a PyInstaller bundle containing torch and the install sits in a
// synced OneDrive folder, so a COLD start has to page in hundreds of megabytes. A measured cold start on the
// researcher's unit took 38 s, close enough to 60 s that a slower one silently lost its window.
const START_TIMEOUT_MS = 300000;
const POLL_MS = 250;
const SERVER = app.isPackaged
  ? path.join(process.resourcesPath, "bantay-server", "bantay-server.exe")
  : path.join(__dirname, "..", "app", "bantay-server", "bantay-server.exe");
let win, server;

// The health check MUST use an endpoint that answers without a session. /api/status is behind the login
// from 1.3.0 and returns 401, which made this return false forever: the shell then tried to start a second
// server on a taken port and never created the window. /api/auth/state is in the backend's PUBLIC list for
// exactly this kind of use; tests/test_desktop_shell.py asserts the two stay in step.
const up = () => new Promise((done) => {
  const req = http.get(URL + "/api/auth/state", (res) => { res.resume(); done(res.statusCode === 200); });
  req.on("error", () => done(false));
  req.setTimeout(1500, () => { req.destroy(); done(false); });
});

async function start() {
  if (!(await up())) {           // a server already on the port (e.g. run.py) is simply reused
    // stdin stays open as a pipe: when this app exits it closes, and the server shuts the lidar down cleanly
    server = spawn(SERVER, [], { windowsHide: true, stdio: ["pipe", "ignore", "ignore"] });
    server.on("exit", () => app.quit());
    server.on("error", (e) => { dialog.showErrorBox("PROJECT B.A.N.T.A.Y.", "Could not start the server:\n" + e.message); app.quit(); });
    let ok = false;
    const deadline = Date.now() + START_TIMEOUT_MS;
    while (!ok && Date.now() < deadline && server.exitCode === null) {
      ok = await up();
      if (!ok) await new Promise((r) => setTimeout(r, POLL_MS));
    }
    // A bare `return` here is what made the app "not open": the process stayed alive with no window, no
    // dialog and nothing in any log, and relaunching only hit the single-instance lock. Always say why and
    // quit, so the failure is visible instead of a zombie process.
    if (!ok) {
      dialog.showErrorBox("PROJECT B.A.N.T.A.Y.", server.exitCode === null
        ? "The server did not answer on " + URL + " within " + Math.round(START_TIMEOUT_MS / 1000) +
          " seconds, so the app cannot open. If this keeps happening, close any other copy of the " +
          "app and any bantay-server.exe still running, then try again."
        : "The server stopped while starting (exit code " + server.exitCode + "), so the app cannot open.");
      app.quit();
      return;
    }
  }
  win = new BrowserWindow({
    width: 1440, height: 900, minWidth: 960, minHeight: 640, frame: false, backgroundColor: "#1A1917",
    title: "PROJECT B.A.N.T.A.Y.", webPreferences: { preload: path.join(__dirname, "preload.js") },
  });
  win.webContents.on("did-finish-load", () => win.webContents.insertCSS(
    ".pywebview-drag-region{-webkit-app-region:drag}" +
    ".pywebview-drag-region button,.pywebview-drag-region .chip,.pywebview-drag-region .lamp{-webkit-app-region:no-drag}"));
  win.loadURL(URL);
}

ipcMain.on("win", (_, fn) => {
  if (!win) return;
  if (fn === "close") win.close();
  else if (fn === "minimize") win.minimize();
  else if (fn === "toggle_maximize") win.isMaximized() ? win.unmaximize() : win.maximize();
});

if (!app.requestSingleInstanceLock()) app.quit();   // one copy only: it owns COM6 and port 8765
else {
  app.on("second-instance", () => { if (win) { if (win.isMinimized()) win.restore(); win.focus(); } });
  app.whenReady().then(start);
  app.on("window-all-closed", () => app.quit());
  app.on("will-quit", () => server?.stdin?.end());
}
