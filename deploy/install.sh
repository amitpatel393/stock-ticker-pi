#!/usr/bin/env bash
# Install stock-ticker-pi on Raspberry Pi OS Lite.
#
#   curl -fsSL .../install.sh | bash      (or just: sudo ./deploy/install.sh)
#
# Idempotent: safe to re-run after a git pull to pick up new dependencies.

set -euo pipefail

APPDIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_USER="${SUDO_USER:-$(id -un)}"
PYTHON="${PYTHON:-python3}"

say()  { printf '\033[1;36m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m warn\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31merror\033[0m %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "run with sudo: sudo ./deploy/install.sh"
[ "$RUN_USER" != "root" ] || die "run via sudo from a normal user, not as root directly"

say "installing into $APPDIR for user $RUN_USER"

# ---------------------------------------------------------------------------
say "system packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
  python3 python3-venv python3-dev python3-pip \
  libsdl2-2.0-0 libsdl2-ttf-2.0-0 libsdl2-image-2.0-0 \
  libfreetype6 libportmidi0 libjpeg62-turbo \
  fonts-dejavu-core \
  ca-certificates curl

# fonts-dejavu-core is not optional: the renderer looks for DejaVuSansMono
# first, and without it every glyph falls back to a bitmap default.

# ---------------------------------------------------------------------------
say "python environment"
if [ ! -d "$APPDIR/.venv" ]; then
  sudo -u "$RUN_USER" "$PYTHON" -m venv "$APPDIR/.venv"
fi
sudo -u "$RUN_USER" "$APPDIR/.venv/bin/pip" install --quiet --upgrade pip wheel
sudo -u "$RUN_USER" "$APPDIR/.venv/bin/pip" install --quiet -r "$APPDIR/requirements.txt"

# ---------------------------------------------------------------------------
say "device access"
# video+render: the DRM/KMS nodes SDL draws through.
# input:        evdev, so the 1/2/3 keyboard shortcuts work.
# tty:          owning the console.
for grp in video render input tty; do
  if getent group "$grp" >/dev/null; then
    usermod -aG "$grp" "$RUN_USER"
  fi
done

if ! grep -qE '^\s*dtoverlay=vc4-(kms|fkms)-v3d' /boot/firmware/config.txt \
                                                 /boot/config.txt 2>/dev/null; then
  warn "vc4-kms-v3d overlay not found in config.txt."
  warn "KMSDRM needs it. Add 'dtoverlay=vc4-kms-v3d' and reboot if the display fails to start."
fi

# ---------------------------------------------------------------------------
say "config files"
[ -f "$APPDIR/config.yaml" ] || {
  sudo -u "$RUN_USER" cp "$APPDIR/config.example.yaml" "$APPDIR/config.yaml"
  say "created config.yaml from the example"
}
[ -f "$APPDIR/.env" ] || {
  sudo -u "$RUN_USER" cp "$APPDIR/.env.example" "$APPDIR/.env"
  chmod 600 "$APPDIR/.env"
  chown "$RUN_USER":"$RUN_USER" "$APPDIR/.env"
}
sudo -u "$RUN_USER" mkdir -p "$APPDIR/var"

# ---------------------------------------------------------------------------
say "ticker command"
cat > /usr/local/bin/ticker <<TICKERCLI
#!/bin/sh
exec "$APPDIR/.venv/bin/python" "$APPDIR/tools/ticker.py" "\$@"
TICKERCLI
chmod +x /usr/local/bin/ticker

# ---------------------------------------------------------------------------
say "systemd units"
for unit in ticker-display ticker-web; do
  sed -e "s|__APPDIR__|$APPDIR|g" -e "s|__USER__|$RUN_USER|g" \
    "$APPDIR/deploy/$unit.service" > "/etc/systemd/system/$unit.service"
done
systemctl daemon-reload

# A running desktop holds DRM master, so KMSDRM cannot acquire the display and
# the service dies on startup. Raspberry Pi OS Desktop boots to graphical.target;
# switch it to console. This is the single most common cause of a black screen.
if [ "$(systemctl get-default 2>/dev/null)" = "graphical.target" ]; then
  say "switching boot target from desktop to console (the ticker needs the display)"
  systemctl set-default multi-user.target
  for dm in lightdm gdm3 sddm; do
    if systemctl is-enabled "$dm" >/dev/null 2>&1; then
      say "disabling display manager: $dm"
      systemctl disable "$dm" || true
    fi
  done
  DESKTOP_DISABLED=1
fi

# The display owns tty1; leaving a login prompt there fights it for the console.
if systemctl is-enabled getty@tty1.service >/dev/null 2>&1; then
  say "disabling the tty1 login prompt (the display owns that console)"
  systemctl disable --now getty@tty1.service || true
fi

systemctl enable ticker-display.service ticker-web.service
systemctl restart ticker-web.service

if [ -n "${DESKTOP_DISABLED:-}" ]; then
  # The desktop is still running and still holds DRM master, so starting the
  # display now would fail for a reason that is already fixed - it just needs
  # the reboot. Don't manufacture a scary error at the end of a good install.
  say "display service enabled; it starts on the next boot (desktop still has the screen)"
else
  systemctl restart ticker-display.service
fi

# ---------------------------------------------------------------------------
IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
PORT="$(awk '/^web:/{f=1} f&&/port:/{print $2; exit}' "$APPDIR/config.yaml" 2>/dev/null || echo 8000)"

cat <<EOF

$(say "done")

  Display   systemctl status ticker-display
  Settings  http://${IP:-<pi-ip>}:${PORT:-8000}/settings
  Preview   http://${IP:-<pi-ip>}:${PORT:-8000}/
  Logs      journalctl -u ticker-display -f

  Keys on the Pi:  1/2/3 views · TAB next · SPACE pause focus · Q quit

  Using Finnhub? Put FINNHUB_KEY=... in $APPDIR/.env, set providers.primary
  to finnhub on the settings page, then: systemctl restart ticker-display

  Group changes need a reboot to take effect if this was a first install.
${DESKTOP_DISABLED:+
  NOTE: this machine was booting to the desktop. It now boots to console so
  the ticker can own the display. Reboot is required. To get the desktop
  back:  sudo systemctl set-default graphical.target}
EOF
