#!/usr/bin/env bash
# ==============================================================================
# OrbitPi — Install Docker, Tailscale & CasaOS on Raspberry Pi OS Lite 64-bit
# Run as root: sudo bash 02-install-tailscale-casaos.sh
# ==============================================================================
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "[ERROR] Please run as root (sudo bash $0)"
  exit 1
fi

echo "=== [1/3] Installing Docker (ARM64) ==="
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sh
  usermod -aG docker "${SUDO_USER:-pi}" || true
else
  echo "[OK] Docker already installed"
fi

echo "=== [2/3] Installing Tailscale ==="
if ! command -v tailscale >/dev/null 2>&1; then
  curl -fsSL https://tailscale.com/install.sh | sh
else
  echo "[OK] Tailscale already installed"
fi

echo "Enabling IP forwarding for Tailscale Subnet Router / Exit Node..."
cat <<'EOF' > /etc/sysctl.d/99-tailscale.conf
net.ipv4.ip_forward = 1
net.ipv6.conf.all.forwarding = 1
EOF
sysctl -p /etc/sysctl.d/99-tailscale.conf >/dev/null

echo ""
echo "-> Run this command manually to authenticate Tailscale:"
echo "   sudo tailscale up --advertise-exit-node --accept-dns=false"
echo "   (Use --accept-dns=false on the Pi host so it doesn't loop with 03-adblock DNS)"

echo "=== [3/3] Installing CasaOS (Optional Web Management) ==="
read -r -p "Install CasaOS now? [y/N]: " install_casaos
if [[ "${install_casaos}" =~ ^[Yy]$ ]]; then
  curl -fsSL https://get.casaos.io | sudo bash
else
  echo "[SKIP] CasaOS skipped. You can install later with: curl -fsSL https://get.casaos.io | sudo bash"
fi

echo "[DONE] Core platform installation complete."
