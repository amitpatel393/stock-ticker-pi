# stock-ticker-pi

[![tests](https://github.com/amitpatel393/stock-ticker-pi/actions/workflows/tests.yml/badge.svg)](https://github.com/amitpatel393/stock-ticker-pi/actions/workflows/tests.yml)

A stock ticker display for the Raspberry Pi. Plug in an HDMI monitor, power it
on, and it draws live market data — no login, no desktop, no browser, nothing
to click.

The same install also serves a web version on your network, so you can watch it
from a phone or laptop and change settings without touching the Pi.

![running on a Raspberry Pi 3B](assets/pi3b.jpg)

*tape view on a Raspberry Pi 3B, live Yahoo data, portable HDMI monitor*

Tested on a **Raspberry Pi 3B** running Raspbian 13 (32-bit). Works on a Zero 2 W,
Pi 4 and Pi 5 as well.

---

## Contents

- [Two modes, one install](#two-modes-one-install)
- [The three views](#the-three-views)
- [Install on a Raspberry Pi](#install-on-a-raspberry-pi)
- [Run it on your desktop first](#run-it-on-your-desktop-first)
- [Data providers](#data-providers)
- [Changing settings](#changing-settings)
- [The `ticker` command](#the-ticker-command)
- [Managing it over SSH](#managing-it-over-ssh)
- [Reaching the web view on your network](#reaching-the-web-view-on-your-network)
- [How it works](#how-it-works)
- [Development](#development)
- [Troubleshooting](#troubleshooting)

---

## Two modes, one install

There is one deployment. It runs two services, and you can use either or both.

**App mode** — `ticker-display` draws directly to the framebuffer through
KMSDRM. No X, no Wayland, no window manager. This is what you see when a monitor
is plugged into the Pi. It starts on boot and comes back on its own after a
power cut.

**Web mode** — `ticker-web` serves the same display as a canvas page, plus a
settings page, on port 8000. Open it from any device on your network.

Both read the same data and the same config file, so they always agree. You can
run the Pi headless and use only the web view, plug in a monitor and use only
that, or do both at once.

Serving the page costs about 25 MB. *Rendering* a page in a browser costs about
300 MB, which is why the browser runs on your phone and not on the Pi.

---

## The three views

Switch with `1` `2` `3` on a keyboard plugged into the Pi, from the web settings
page, or with `ticker view <name>` over SSH.

![all three views](assets/demo.gif)

*switching between the three views, live data*

### tape — 30 symbols, reads at 3–6 ft

Focus panel, 24 quote rows, scrolling strip. Amber on black, monospaced,
hairline rules. Built for density.

![tape](assets/tape-1920x1080.png)

### desk — 14 symbols, reads at 6–10 ft

Focus card and 10 tiles, each with its own sparkline. Trades coverage for depth
per symbol.

![desk](assets/desk-1920x1080.png)

### board — 8 symbols, reads at 10–20 ft

Six chips and one very large focus panel. The price is 152px tall. Built to be
read across a room.

![board](assets/board-1920x1080.png)

All three run at any resolution. The renderer computes one scale factor from the
panel size and multiplies every coordinate by it, so the layout is identical on
720p, 1080p and 4K.

> The photo and the GIF are both the real thing, running on the Pi 3B. Stills
> are full-resolution captures at 1920x1080.

---

## Install on a Raspberry Pi

You need a Pi with HDMI, a microSD card, and Raspberry Pi OS. **Lite is
preferred** — a desktop install works too, and the installer will switch the Pi
to console boot so the ticker can own the display.

Cable note: the Zero and Zero 2 W take **mini**-HDMI, the Pi 4 and 5 take
**micro**-HDMI, and the Pi 3B takes full size.

### 1. Get the code onto the Pi

```bash
git clone https://github.com/amitpatel393/stock-ticker-pi.git
cd stock-ticker-pi
```

No network on the Pi, or working from a local copy? Package it on your machine
and copy it over:

```bash
tar --exclude=.venv --exclude=__pycache__ --exclude=var \
    -czf ticker.tar.gz stock-ticker-pi
scp ticker.tar.gz pi@raspberrypi.local:~/
```

Then on the Pi: `tar -xzf ~/ticker.tar.gz && cd stock-ticker-pi`

### 2. Run the installer

```bash
chmod +x deploy/install.sh
sudo ./deploy/install.sh
```

It installs SDL and the DejaVu fonts, builds a virtualenv, adds your user to the
`video`, `render` and `input` groups, installs the `ticker` command, and sets up
two systemd services.

### 3. Reboot

```bash
sudo reboot
```

**Do not skip this.** Linux only applies new group membership at login. Without
`video` and `render` the display service cannot open the graphics device, and
you get a black screen and a restart loop that looks like a real bug.

### 4. Check

The ticker should appear on the monitor about 20 seconds after boot.

```bash
systemctl is-active ticker-display ticker-web    # want: active, active
curl -s localhost:8000/api/health                # want: "ok":true
```

The installer is idempotent — re-run it after a `git pull` to pick up new
dependencies or changed service files.

### Keyboard shortcuts

Plug a USB keyboard into the Pi:

| Key | Action |
|---|---|
| `1` `2` `3` | tape / desk / board |
| `Tab` | next view |
| `←` `→` | step the focus panel |
| `Space` | pause focus rotation |
| `R` | force a refresh |
| `S` | fps and cache overlay |
| `F` | toggle fullscreen |
| `Q` / `Esc` | quit |

---

## Run it on your desktop first

Everything except the KMSDRM path runs on Windows, macOS and Linux. Useful for
picking your watchlist before the hardware arrives.

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt        # Windows: .venv\Scripts\pip

.venv/bin/python -m ticker.render_pygame.app --windowed --size 1600x900
.venv/bin/python -m ticker.web.server            # then open localhost:8000
```

---

## Data providers

| Provider | Key | Data | Notes |
|---|---|---|---|
| `yahoo` *(default)* | none | ~15 min delayed | All symbols in one request |
| `finnhub` | free key | real-time US equities | [finnhub.io](https://finnhub.io) |
| `demo` | none | synthetic | Offline, always works |

### Yahoo

Works out of the box. Nothing to configure, no signup.

Two things worth knowing if you modify the provider:

**The User-Agent matters.** Yahoo rejects a Linux or ARM user agent and answers
with HTTP 429, which is indistinguishable from rate limiting. The provider sends
a desktop browser string. Don't "fix" it to be honest about the platform.

**Quotes are batched, series are not.** All symbols come from one
`/v7/finance/quote` request behind a cookie + crumb handshake. Intraday series
come from `/v8/finance/chart`, one request per symbol, throttled and only on the
slow candle cadence. Fetching charts for 30 symbols every 20 seconds gets the
whole batch rate limited within a minute.

If Yahoo does start refusing, the provider backs off and the poller falls through
to your fallback. The status bar shows which provider is live. It recovers on its
own.

### Finnhub

```bash
cp .env.example .env
echo "FINNHUB_KEY=your_key_here" >> .env
ticker provider finnhub
sudo systemctl restart ticker-display
```

Free tier gives real-time US quotes at 60 requests/minute. `/stock/candle` is
premium-only, so sparklines stay empty unless you have a paid plan — quotes
still work.

### demo

Deterministic synthetic data seeded per symbol. No network, no key. Used
automatically as a fallback, and useful for working on layouts offline:

```bash
ticker provider demo
```

The status bar always reads `demo` when it is in use, so you can't mistake it for
real prices.

### Adding another provider

Providers live in `ticker/providers/` and implement one method:

```python
class MyProvider:
    name = "myprovider"

    async def fetch(self, symbols: list[str],
                    series_for: list[str] | None = None) -> dict[str, Quote]:
        ...

    async def aclose(self) -> None:
        ...
```

Return one `Quote` per requested symbol. Never raise for a single bad symbol —
record the error on that `Quote` and return the rest, or one delisted ticker
blanks the whole display. Register it in `ticker/poller.py:build_provider` and
add the name to `provider_names()`.

---

## Changing settings

**Everything lives in one file: `config.yaml`.** The web page, the `ticker`
command, and a hand edit over SSH all read and write it. The display re-reads it
every second; the web service re-reads it on every request.

Change the view from your phone and the monitor follows within a second. Run
`ticker add NVDA` over SSH and the web page shows it on next load. There is no
separate state anywhere.

```yaml
display:
  view: tape              # tape | desk | board
  rotate_views: 0         # auto-cycle views every N seconds, 0 = off
  focus_rotate: 15        # seconds the focus panel holds one symbol
  tape_speed: 90          # scroll speed, px/s in 1920-space
  fps: 30
  flash_ms: 700           # tick-flash duration

refresh:
  quotes: 30              # seconds between quote polls
  candles: 300            # seconds between chart refreshes

providers:
  primary: yahoo
  fallback: demo

web:
  host: 0.0.0.0
  port: 8000

watchlist: [AAPL, MSFT, GOOGL, ...]      # tiles and focus rotation
tape:      [^GSPC, ^IXIC, BTC-USD, ...]  # the scrolling strip
```

Symbols use Yahoo notation: `AAPL`, `BTC-USD`, `^GSPC` for indices, `GC=F` for
futures. The watchlist can be longer than any view shows — extras still rotate
through the focus panel.

The API key never goes in `config.yaml`. It lives in `.env`, which is
gitignored, so the config file stays safe to share.

### Web settings page

`http://<pi>:8000/settings`

View buttons at the top apply immediately with no Save. Below that: watchlist,
tape symbols, intervals, provider. Symbol chips are colour-coded by whether the
provider is actually returning data for them, which is the fastest way to catch a
typo'd ticker.

---

## The `ticker` command

Installed to `/usr/local/bin/ticker` by the installer.

```
ticker show                     what is configured right now
ticker list                     watchlist and tape symbols
ticker add NVDA AMD             append to the watchlist
ticker rm INTC BA               remove from the watchlist
ticker set AAPL MSFT NVDA       replace the watchlist outright
ticker tape add ^RUT            same verbs, applied to the tape strip
ticker view board               tape | desk | board | next
ticker refresh 30               seconds between quote polls
ticker provider yahoo           yahoo | finnhub | demo
ticker fps 24                   frame rate
ticker rotate 20                focus panel dwell, 0 to pin it
ticker get display.fps          read any single setting
ticker set-opt display.fps 24   write any single setting
```

`ticker -h` prints the same list. Reading a value takes no argument:

```bash
ticker view          # -> board
ticker refresh       # -> 30
```

Symbols are case-insensitive, comma or space separated, and de-duplicated:

```bash
ticker add "nvda, amd  intc"
```

Every change is validated and clamped the same way the web page validates it,
because both go through the same code. `ticker fps 9999` gives you 60, not an
error.

---

## Managing it over SSH

The Pi never needs a keyboard or monitor attached. Everything works remotely.

Set this once per terminal session:

```bash
pi=pi@ticker.local
```

PowerShell users: `$pi = "pi@ticker.local"`

### Settings

```bash
ssh $pi "ticker show"
ssh $pi "ticker view board"
ssh $pi "ticker add NVDA AMD"
ssh $pi "ticker rm INTC"
ssh $pi "ticker refresh 30"
```

### Service control

```bash
ssh -t $pi "sudo systemctl restart ticker-display"
ssh -t $pi "sudo systemctl stop ticker-display"
ssh -t $pi "sudo systemctl start ticker-display"
ssh    $pi "systemctl is-active ticker-display"
ssh    $pi "systemctl show ticker-display -p NRestarts --value"
```

`-t` allocates a terminal so `sudo` can prompt. Reads don't need it.

A climbing `NRestarts` means it is crash-looping. `journalctl -u ticker-display
-n 50 --no-pager` will say why.

### Health and logs

```bash
ssh $pi "curl -s localhost:8000/api/health"
ssh $pi "journalctl -u ticker-display -f"
ssh $pi "journalctl -u ticker-display -n 50 --no-pager"
```

### Deploying an update

```bash
scp ticker.tar.gz $pi:~/
ssh $pi "tar -xzf ~/ticker.tar.gz"
ssh -t $pi "sudo systemctl restart ticker-display ticker-web"
```

Or with git on the Pi:

```bash
ssh -t $pi "cd stock-ticker-pi && git pull && sudo systemctl restart ticker-display ticker-web"
```

Python is read fresh at each start, so a restart picks up code changes. Re-run
`sudo ./deploy/install.sh` only when `requirements.txt` or the `.service` files
change.

### Passwordless SSH

Worth two minutes if you plan to drive it this way:

```bash
ssh-keygen -t ed25519
ssh-copy-id $pi
```

On Windows, where `ssh-copy-id` doesn't exist:

```powershell
Get-Content $env:USERPROFILE\.ssh\id_ed25519.pub |
  ssh $pi "mkdir -p ~/.ssh && tr -d '\r' >> ~/.ssh/authorized_keys && chmod 700 ~/.ssh && chmod 600 ~/.ssh/authorized_keys"
```

The `tr -d '\r'` matters — Windows line endings in `authorized_keys` silently
break key auth.

---

## Reaching the web view on your network

The service binds `0.0.0.0:8000`, so it is reachable from any device on your
LAN as soon as it starts.

| URL | What |
|---|---|
| `http://<pi>:8000/` | the display, live |
| `http://<pi>:8000/settings` | watchlist, view, intervals |
| `http://<pi>:8000/api/health` | JSON status |
| `http://<pi>:8000/api/snapshot` | current quotes |
| `http://<pi>:8000/api/scene?view=desk` | the raw draw commands |

### Finding it by name instead of IP

Raspberry Pi OS ships Avahi, so the Pi answers to `<hostname>.local` out of the
box. If you set the hostname to `ticker` in Raspberry Pi Imager:

```
http://ticker.local:8000/
```

Works on macOS, iOS and Windows 10+ without setup. Android is patchy — use the
IP there.

To change the hostname later:

```bash
sudo raspi-config nonint do_hostname ticker
sudo reboot
```

### Pinning the address

`.local` is easiest, but a DHCP reservation is more reliable. In your router,
find the Pi's MAC address and reserve its current IP. Nothing on the Pi needs
changing.

To bookmark it as a plain name, add a line to your router's local DNS (most
consumer routers have a "static DNS" or "hostnames" section), or to
`/etc/hosts` on each machine:

```
192.168.1.42    ticker
```

Then `http://ticker:8000/`.

### Changing the port

```bash
ticker set-opt web.port 8080
sudo systemctl restart ticker-web
```

### Exposing it outside your house

Don't port-forward it. There is no authentication — anyone reaching the settings
page can change your watchlist. If you want it from outside, use Tailscale or
WireGuard and reach it over the VPN as a normal LAN address.

---

## How it works

```
             providers/          yahoo · finnhub · demo
                 │
              poller.py          async loop, own thread
                 │
              cache.py           last-good snapshot, disk-backed
                 │
     ┌───────────┴───────────┐
  theme.py                layout/    tape · desk · board
     └───────────┬───────────┘
              scene.py          draw commands in 1920×1080 space
                 │
     ┌───────────┴───────────┐
render_pygame/          web/static/scene.js
  (the Pi)                 (the browser)
```

Three ideas carry most of the design.

**One scene format, two renderers.** A layout turns a snapshot into a flat list
of draw commands in 1920×1080 space. `renderer.py` paints them with pygame;
`scene.js` paints the identical list to a canvas. One layout implementation, not
two, so the browser view is a real proxy for what the Pi draws.

**One scale factor.** The renderer computes `scale = min(w/1920, h/1080)` at
startup and multiplies every coordinate by it. That is the entire
multi-resolution story. Non-16:9 panels letterbox rather than distort.

**The renderer never waits on the network.** The poller owns a background thread
and only swaps whole snapshots into a lock-guarded cache. A dead API stalls data,
not the frame rate. A symbol that fails to refresh keeps its last good price and
is marked stale instead of disappearing.

### Adding a view

Add a module in `ticker/layout/` exporting `build(ctx) -> Scene`, a `Theme` in
`theme.py`, and one line in `ticker/layout/__init__.py`. Both renderers pick it
up automatically.

### Why the web service runs with `--no-poll`

The display service already fetches data and writes the shared snapshot file.
The web service watches that file's mtime and reads the result. Two pollers would
double every API call and race on the cache. If you run the web service on its
own, without a display, drop `--no-poll` from its unit.

---

## Development

```bash
python -m pytest tests/ -q          # 116 tests, no network needed
python tools/screenshot.py --all    # render views to assets/
python tools/make_gif.py --all      # animated versions
python tools/diagnose.py            # bisect a renderer crash
python tools/rebase_demo.py         # refresh demo baseline prices
```

`tools/screenshot.py` and `tools/make_gif.py` use SDL's dummy video driver, so
they work over SSH and in CI with no display attached.

Two tests are static guards rather than behaviour tests, both for bugs that are
invisible on x86 and aarch64 but fatal on 32-bit ARM:

- the render path must not call `Surface.subsurface()`
- the tape path must not allocate a `Surface`

Both cause unaligned access inside SDL's blitter, which kills the process with a
bus error and no traceback. If you hit one, `tools/diagnose.py` flushes after
every operation so the last line printed names the one that died.

---

## Troubleshooting

**Black screen, service restarting.** Group membership isn't applied yet.
`sudo reboot`. Confirm with `groups` — you want `video` and `render` listed.

**Blank screen but the service says active.** Missing KMS overlay. Add
`dtoverlay=vc4-kms-v3d` to `/boot/firmware/config.txt` and reboot.

**A login prompt fighting the ticker.** `sudo systemctl disable --now getty@tty1`

**Desktop still holding the display.** `sudo systemctl stop lightdm`, and
`sudo systemctl set-default multi-user.target` to make it stick.

**Text renders as empty boxes.** `sudo apt install fonts-dejavu-core`

**Status bar says `demo` when you configured `yahoo`.** The provider is
unreachable or refusing. `curl -s localhost:8000/api/health` shows the error. It
retries on its own.

**Choppy scrolling.** `ticker fps 20`. A Zero 2 W is the likeliest board to need
this; a 3B and up should hold 30.

**`bad interpreter` running install.sh.** Windows line endings.
`sed -i 's/\r$//' deploy/install.sh`

**Getting a console back.** The display owns tty1. `Ctrl+Alt+F2` gives you a
login on tty2, or just SSH in.

---

## License

MIT. See [LICENSE](LICENSE).
