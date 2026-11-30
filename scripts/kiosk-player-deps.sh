#!/usr/bin/env bash
# Installeert wat Kiosk Player nodig heeft en nog ontbreekt, op Ubuntu 24.04. Vaste lijst.
#
# install.sh draait dit tijdens de installatie en zet het neer als
# /usr/local/sbin/kiosk-player-deps, eigendom van root. Via /etc/sudoers.d/kiosk-player mag de
# kioskgebruiker precies dit script zonder wachtwoord draaien, zonder argumenten. Zo kan Kiosk
# Player na een update via de website zelf een ontbrekend onderdeel laten installeren.
#
# Belangrijk: de lijst staat hier, in een bestand van root. Lees hem nooit uit de programmamap
# (die is van de kioskgebruiker en wordt door de website bijgewerkt), anders kan een update iets
# als root laten installeren.
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
  echo "Start dit script met sudo." >&2
  exit 1
fi
export DEBIAN_FRONTEND=noninteractive

REQUIRED=(python3-flask vlc ffmpeg)
OPTIONAL=(python3-waitress)   # zonder waitress gebruikt Kiosk Player de ingebouwde webserver

installed() { dpkg-query -W -f='${Status}' "$1" 2>/dev/null | grep -q "install ok installed"; }

missing=()
for pkg in "${REQUIRED[@]}" "${OPTIONAL[@]}"; do
  installed "$pkg" || missing+=("$pkg")
done
if ((${#missing[@]})); then
  echo "==> Pakketten installeren: ${missing[*]}"
  apt-get update -qq
  need=()
  for pkg in "${REQUIRED[@]}"; do installed "$pkg" || need+=("$pkg"); done
  if ((${#need[@]})); then apt-get install -y "${need[@]}"; fi
  for pkg in "${OPTIONAL[@]}"; do
    installed "$pkg" || apt-get install -y "$pkg" \
      || echo "    Let op: $pkg is niet beschikbaar; Kiosk Player gebruikt dan de ingebouwde webserver."
  done
fi

# Browser voor webpagina's in een wachtrij. Op Ubuntu 24.04 is Chromium een snap.
if ! command -v chromium >/dev/null && ! command -v chromium-browser >/dev/null \
    && ! command -v google-chrome-stable >/dev/null && [[ ! -x /snap/bin/chromium ]]; then
  echo "==> Chromium installeren (voor webpagina's)"
  if ! { command -v snap >/dev/null && snap install chromium; }; then
    echo "    Let op: Chromium kon niet worden geïnstalleerd; webpagina's worden dan overgeslagen." >&2
    exit 2
  fi
fi
echo "Alle onderdelen zijn aanwezig."
