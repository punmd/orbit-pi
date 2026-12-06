#!/usr/bin/env bash
# ==============================================================================
# OrbitPi — SD-Card Protection & Raspberry Pi OS Lite (ARM64) Tuning Script
# Run as root: sudo bash 01-sd-card-tune.sh
# ==============================================================================
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "[ERROR] Please run as root (sudo bash $0)"
  exit 1
fi

echo "=== [1/5] Creating OrbitPi unified directory (/srv/orbit-pi) ==="
mkdir -p /srv/orbit-pi/data/{infra,automation,adblock,remote,cloud,pos,trading,agv-apps,backups}
chmod 755 /srv/orbit-pi /srv/orbit-pi/data

echo "=== [2/5] Disabling Swap to protect microSD Card ==="
if systemctl is-active --quiet dphys-swapfile 2>/dev/null; then
  dphys-swapfile swapoff || true
  dphys-swapfile uninstall || true
  systemctl disable --now dphys-swapfile || true
fi
swapoff -a || true

cat <<'EOF' > /etc/sysctl.d/99-orbitpi-sd-protect.conf
# Minimize disk writes on microSD
vm.swappiness=0
vm.dirty_background_ratio=5
vm.dirty_ratio=10
vm.dirty_writeback_centisecs=1500
EOF
sysctl --system >/dev/null

echo "=== [3/5] Installing & configuring log2ram ==="
if ! dpkg -s log2ram >/dev/null 2>&1; then
  echo "deb [signed-by=/usr/share/keyrings/azlux-archive-keyring.gpg] http://packages.azlux.fr/debian/ $(lsb_release -cs) main" \
    > /etc/apt/sources.list.d/azlux.list
  curl -fsSL https://azlux.fr/repo.gpg.key | gpg --dearmor -o /usr/share/keyrings/azlux-archive-keyring.gpg
  apt-get update
  apt-get install -y log2ram
fi

if [[ -f /etc/log2ram.conf ]]; then
  sed -i 's/^SIZE=.*/SIZE=256M/' /etc/log2ram.conf
  sed -i 's/^USE_RSYNC=.*/USE_RSYNC=true/' /etc/log2ram.conf
fi

echo "=== [4/5] Configuring Docker Daemon (Log Rotation + Overlay2) ==="
mkdir -p /etc/docker
cat <<'EOF' > /etc/docker/daemon.json
{
  "log-driver": "json-file",
  "log-opts": {
    "max-size": "10m",
    "max-file": "3"
  },
  "storage-driver": "overlay2"
}
EOF

if systemctl is-active --quiet docker 2>/dev/null; then
  systemctl restart docker
fi

echo "=== [5/5] Checking /etc/fstab for noatime ==="
if grep -q "noatime" /etc/fstab; then
  echo "[OK] noatime is already configured in /etc/fstab"
else
  echo "[TIP] Consider adding 'noatime,commit=60' to your root mount in /etc/fstab to reduce SD writes."
fi

echo ""
echo "[DONE] SD-Card protection applied. Please reboot your Raspberry Pi: sudo reboot"
