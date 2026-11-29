# Application installation

## Installing

Run `PROJECT-BANTAY-Setup-<version>.exe`. It installs for the current user and needs no administrator
rights. The installer is not code-signed, so Windows SmartScreen may warn: **More info → Run anyway**.

Each version keeps its own folder under `app\installer\<version>\`, so installing a new version never
destroys an older installer.

## Where it goes

The installer reuses the directory it recorded on an earlier install, so the location is not necessarily
under `%LOCALAPPDATA%\Programs\`. To find out where it actually is, look at the shortcut's target, or at the
path of the running `PROJECT BANTAY.exe`.

## Where your data goes — and stays

```
%LOCALAPPDATA%\BANTAY LiDAR\
    bantay.db          detections, alerts, labels, calibration runs, observations, accounts
    config.json        every setting
    models\            trained models
    recordings\        raw recorded scans
    datasets\          built training sets
    bantay.log         the application log
```

**Rebuilding and reinstalling never touches this folder.** Upgrades keep your settings, labels, calibration
and models.

When running from source instead, the `data\` folder inside the project is used.

Never put synthetic or test scans into either folder. For experiments, set `BANTAY_DATA` to a scratch
directory and the app will use that instead.

## First launch

The app asks you to sign in and then immediately to change the password. See
[Getting started](getting-started.md), and [Browser and mobile](browser-and-mobile-guide.md) for what the
login does and does not protect.

## Upgrading

1. Close the running app. It holds the serial ports and port 8765.
2. Run the new installer.
3. Launch it. Your data is where it was.

## Running from source

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pip install torch --index-url https://download.pytorch.org/whl/cpu   # optional
cd frontend; npm install; npm run build
start.bat
```

Tests: `.venv\Scripts\python -m pytest tests`.

## Building an installer

```powershell
powershell -ExecutionPolicy Bypass -File build_app.ps1
```

Frontend, then the Python server with PyInstaller, then Electron and NSIS. It takes roughly 20 minutes and
produces about 285 MB, most of which is PyTorch. Bump the version in `desktop/package.json` first, or the
build will overwrite the installer of the version you are on.
