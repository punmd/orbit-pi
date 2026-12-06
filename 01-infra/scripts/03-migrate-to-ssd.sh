#!/usr/bin/env bash
# ==============================================================================
# OrbitPi — Migrate /srv/orbit-pi from microSD to External USB 3.0 SSD
# Supports UASP check, TRIM (fstrim.timer), fstab UUID mount, and rsync migration
# Usage: sudo bash 03-migrate-to-ssd.sh /dev/sda1
# ==============================================================================
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "[ERROR] Please run as root (sudo bash $0 /dev/sdX1)"
  exit 1
fi

SSD_PART="${1:-}"
if [[ -z "${SSD_PART}" || ! -b "${SSD_PART}" ]]; then
  echo "Usage: sudo bash $0 <block-device-partition>"
  echo "Example: sudo bash $0 /dev/sda1"
  echo "Available disks:"
  lsblk -f
  exit 1
fi

echo "=== [1/5] Checking USB 3.0 UASP Driver ==="
lsusb -t | grep -i uas && echo "[OK] UASP detected!" || echo "[WARN] UASP not detected. Check USB-SATA adapter."

echo "=== [2/5] Enabling Periodic SSD TRIM (fstrim.timer) ==="
systemctl enable --now fstrim.timer

echo "=== [3/5] Mounting SSD temporarily to /mnt/ssd-staging ==="
mkdir -p /mnt/ssd-staging
mount "${SSD_PART}" /mnt/ssd-staging

echo "=== [4/5] Syncing /srv/orbit-pi to SSD (Stop Docker containers first!) ==="
echo "Stopping all running Docker containers safely..."
docker stop $(docker ps -q) 2>/dev/null || true

rsync -avh --progress /srv/orbit-pi/ /mnt/ssd-staging/

UUID="$(blkid -s UUID -o value "${SSD_PART}")"
FSTYPE="$(blkid -s TYPE -o value "${SSD_PART}")"

umount /mnt/ssd-staging
rmdir /mnt/ssd-staging

echo "=== [5/5] Configuring /etc/fstab to mount SSD at /srv/orbit-pi ==="
if ! grep -q "${UUID}" /etc/fstab; then
  echo "UUID=${UUID} /srv/orbit-pi ${FSTYPE} defaults,noatime,discard,nofail 0 2" >> /etc/fstab
fi

mv /srv/orbit-pi /srv/orbit-pi.sd-backup
mkdir -p /srv/orbit-pi
mount -a

echo "[DONE] SSD mounted at /srv/orbit-pi! Previous SD copy kept at /srv/orbit-pi.sd-backup"
echo "Restart your Docker stacks and verify everything before deleting /srv/orbit-pi.sd-backup."
