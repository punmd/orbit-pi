#!/bin/sh
set -eu
SMB_USER="${SMB_USER:-orbit}"
SMB_PASS="${SMB_PASS:-changeme}"

addgroup -S smbgroup 2>/dev/null || true
if ! id "${SMB_USER}" >/dev/null 2>&1; then
  adduser -S -D -H -G smbgroup "${SMB_USER}"
fi
printf '%s\n%s\n' "${SMB_PASS}" "${SMB_PASS}" | smbpasswd -a -s "${SMB_USER}" >/dev/null
chown -R "${SMB_USER}:smbgroup" /share 2>/dev/null || true

exec smbd --foreground --no-process-group
