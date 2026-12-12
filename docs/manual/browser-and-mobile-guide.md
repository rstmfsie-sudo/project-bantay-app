# Browser and mobile access

The desktop app, a browser on the same computer, and a phone all show the same thing. The **computer remains
the only thing that talks to the hardware**: a phone is a monitoring client, never the safety authority.

```
Pico W + sensors  ->  PC application  ->  desktop app
                                      ->  browser
                                      ->  phone / tablet
```

A phone never connects to the Pico directly.

## By default, nothing on the network can reach it

The server listens on `127.0.0.1` only: this computer and nothing else. To use a phone you have to turn local
network access on deliberately.

## Turning on local network access

1. **Settings → web_lan_enabled → on.**
2. **Restart the app.** The bind address is read at startup.
3. The sign-in screen and the Hardware tab now show the addresses to type, like `http://192.168.1.23:8765`.
4. Windows may ask to allow the app through its firewall the first time. That is your decision — the app
   never changes a firewall rule or a router setting.

### What that exposes

Anyone on the same network can reach the **login page**. Over plain HTTP, **the password and the session
cookie travel in clear**. Use it on a network you trust, and turn it off when you are done.

The app will not put itself on the internet, and nothing in it configures port forwarding.

## Signing in

Username `admin`. The first password comes from `BANTAY_INITIAL_ADMIN_PASSWORD`, or is generated and written
to `first-password.txt` in the data directory. Either way the app forces you to change it before anything
else works, and deletes that file once you have.

**There is no default password in the source.** A shipped build has nothing to guess.

Passwords are stored only as **Argon2id** hashes. No endpoint returns a hash, and no password reaches the
log or a URL.

## The two roles

| Role | Can |
|---|---|
| **ADMINISTRATOR** | everything |
| **MONITORING USER** | watch. Cannot change settings, hardware, lamps, calibration, models or accounts |

Give a phone that someone else is watching the monitoring role.

## Sessions

Server-side, so the cookie carries nothing a client could edit. They expire after a lifetime, idle out, and
are dropped on logout **and on a password change** — changing a password signs every other browser out.

## On a phone

Under 820 px the sidebar becomes a strip of icons above the content, the big numbers grow rather than shrink,
wide tables scroll sideways, and inputs use a 16 px font so iOS does not zoom when you tap them.

## Putting it on an Android home screen

The app carries a web manifest and its own PNG icons, so Android can keep it beside your other apps instead
of as a bookmark buried in a browser.

1. Turn on local network access and restart the app, as above.
2. On the phone, open Chrome and go to the address the Hardware tab shows, such as
   `http://192.168.1.23:8765`.
3. Sign in once. The session cookie keeps you signed in on that phone.
4. Chrome menu (three dots) → **Add to Home screen**. The BANTAY arch and the name come from
   `frontend/public/manifest.webmanifest`.

**This is not an APK and it is not on the Play Store.** There is nothing to download and install in the
usual sense; the icon is a launcher for a page this computer serves.

**It will probably not open without the browser's address bar.** A true standalone install needs a secure
origin, and `http://` on a LAN is not one. On plain HTTP Chrome gives a shortcut that opens in a browser
tab. Everything works; it just does not look like a separate app. Getting the standalone window would mean
HTTPS with a certificate your phone trusts, which this project does not set up.

**The computer must be awake and running the app, with the LiDAR and the Pico plugged into it.** There is no
offline mode and no Android build of the sensing code. The phone shows what the PC measures, and shows
nothing when the PC is off.

## A disconnected phone breaks nothing

Sensor acquisition, hardware monitoring, the lamps, the LCD, the audible warning and the desktop app all
continue if a phone closes its browser, loses Wi-Fi or goes flat. The app reconnects on its own when it comes
back.

## What this login does NOT protect

The app shows this list on the sign-in screen, before anyone signs in, and the tests assert it stays there.
A working login form is not security.

- **No HTTPS.** On a LAN the password and the cookie travel in clear.
- **No password reset.** There is no mail path and no verified address. Losing the password means editing the
  database.
- **No second factor.**
- **No account lockout, deliberately.** Attempts are rate limited and expire on their own; a correct password
  clears the window. A permanent lockout would let a stranger take your own vehicle monitor away from you.
- **Anyone already on the network** can reach the login page while LAN access is on.
- **No independent security review** has been done on any of this.

## Secrets

`.env.example` is a committed template with placeholders only. Your real `.env` is ignored by git and must
never be committed. No password, token or key belongs in the source, in a log, in a URL or in a commit.
