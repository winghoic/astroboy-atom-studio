$ErrorActionPreference = "Stop"

Write-Host "=== Kodansha ATOM Spare microSD Setup (SSH + 2.4GHz Wi-Fi) ===" -ForegroundColor Cyan

# 1. Verify Admin
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "[!] Please right-click scripts\run_setup_spare_sd_as_admin.bat -> 'Run as administrator'." -ForegroundColor Red
    exit 1
}

# 2. Verify Disk 1 is the SPARE 16GB SD card (NOT OS drive, NOT original 15728640000-byte card)
$disk = Get-Disk -Number 1
Write-Host ("Detected Disk 1: {0} | Size: {1:N0} bytes | Bus: {2}" -f $disk.FriendlyName, $disk.Size, $disk.BusType)
if ($disk.FriendlyName -match "KIOXIA" -or $disk.BusType -eq "NVMe") {
    throw "SAFETY ABORT: Disk 1 looks like an internal NVMe OS drive!"
}
if ($disk.Size -eq 15728640000) {
    throw "SAFETY ABORT: Disk 1 matches the exact byte size of your ORIGINAL factory SD card! Swap in the SPARE card first."
}
if ($disk.Size -lt 14000000000 -or $disk.Size -gt 66000000000) {
    throw "SAFETY ABORT: Disk 1 size ($($disk.Size)) does not look like a 16-64 GB spare microSD card."
}

# 3. Ask for 2.4 GHz Wi-Fi credentials (kept locally on the spare card, never sent to chat)
Write-Host ""
Write-Host "NOTE: Raspberry Pi 3 inside ATOM ONLY supports 2.4 GHz Wi-Fi (not 5 GHz)." -ForegroundColor Yellow
$ssid = Read-Host "Enter your 2.4 GHz Wi-Fi SSID (or press Enter to skip Wi-Fi config)"
$psk = ""
if ($ssid) {
    $psk = Read-Host "Enter Wi-Fi Password for '$ssid'"
}

$pubKeyPath = "c:\antigravity\astroboy\.ssh\atom_rsa.pub"
if (-not (Test-Path $pubKeyPath)) {
    throw "Missing SSH public key at $pubKeyPath"
}
$pubKey = (Get-Content $pubKeyPath -Raw).Trim()

# 4. Mount Disk 1 Partition 2 (ext4) in WSL2
Write-Host ""
Write-Host "Mounting spare SD Partition 2 (ext4) in WSL2 Ubuntu..." -ForegroundColor Cyan
try { wsl --unmount \\.\PHYSICALDRIVE1 2>$null | Out-Null } catch {}
wsl --mount \\.\PHYSICALDRIVE1 --partition 2 --type ext4
if ($LASTEXITCODE -ne 0) {
    throw "Failed to mount \\.\PHYSICALDRIVE1 partition 2 in WSL2."
}

try {
    # Pass inputs safely via a temporary bash script on C:
    $bashScript = @"
#!/usr/bin/env bash
set -euo pipefail
MNT="/mnt/wsl/PHYSICALDRIVE1p2"
if [ ! -d "\$MNT/etc" ]; then
  echo "ERROR: Expected ext4 root at \$MNT"
  ls -la /mnt/wsl || true
  exit 1
fi

OUT="/mnt/c/antigravity/astroboy/backup/extracted_etc"
mkdir -p "\$OUT"
for f in /etc/init.d/dropbear /etc/init.d/z_palroctl /etc/init.d/rc.local /etc/network/interfaces /etc/wpa_supplicant/wpa_supplicant.conf; do
  if [ -f "\$MNT\$f" ]; then
    cp -f "\$MNT\$f" "\$OUT/\$(basename "\$f").spare_orig"
  fi
done

# 1. Install RSA SSH public key for root and palro
mkdir -p "\$MNT/root/.ssh" "\$MNT/home/palro/.ssh"
chmod 700 "\$MNT/root/.ssh" "\$MNT/home/palro/.ssh"
PUBKEY='__PUBKEY__'
grep -Fq "\$PUBKEY" "\$MNT/root/.ssh/authorized_keys" 2>/dev/null || echo "\$PUBKEY" >> "\$MNT/root/.ssh/authorized_keys"
grep -Fq "\$PUBKEY" "\$MNT/home/palro/.ssh/authorized_keys" 2>/dev/null || echo "\$PUBKEY" >> "\$MNT/home/palro/.ssh/authorized_keys"
chmod 600 "\$MNT/root/.ssh/authorized_keys" "\$MNT/home/palro/.ssh/authorized_keys"
chown -R 0:0 "\$MNT/root/.ssh"
chown -R 1001:1001 "\$MNT/home/palro/.ssh"
echo "[OK] Installed atom_rsa.pub into /root/.ssh and /home/palro/.ssh"

# 2. Configure 2.4 GHz Wi-Fi if SSID provided
SSID='__SSID__'
PSK='__PSK__'
if [ -n "\$SSID" ]; then
  for wf in "\$MNT/etc/wpa_supplicant/wpa_supplicant.conf" "\$MNT/etc/wpa_supplicant.conf"; do
    [ -f "\$wf" ] && [ ! -f "\${wf}.orig" ] && cp -f "\$wf" "\${wf}.orig"
    cat > "\$wf" <<EOF
ctrl_interface=/var/run/wpa_supplicant
ctrl_interface_group=0
update_config=1

network={
    ssid="\$SSID"
    psk="\$PSK"
    key_mgmt=WPA-PSK
}
EOF
    chmod 600 "\$wf"
  done
  echo "[OK] Configured 2.4 GHz Wi-Fi SSID '\$SSID'"
else
  echo "[SKIP] Wi-Fi left unchanged"
fi

sync
echo "[OK] Spare SD card updated cleanly!"
"@

    # Escape single quotes for bash single-quoted literals
    $escKey  = $pubKey.Replace("'", "'""'""'")
    $escSsid = $ssid.Replace("'", "'""'""'")
    $escPsk  = $psk.Replace("'", "'""'""'")
    $bashScript = $bashScript.Replace("__PUBKEY__", $escKey).Replace("__SSID__", $escSsid).Replace("__PSK__", $escPsk)
    $bashScript = $bashScript -replace "`r`n", "`n"

    $tmpSh = "c:\antigravity\astroboy\backup\tmp_setup_spare.sh"
    [System.IO.File]::WriteAllText($tmpSh, $bashScript, (New-Object System.Text.UTF8Encoding($false)))

    wsl -u root bash /mnt/c/antigravity/astroboy/backup/tmp_setup_spare.sh
    if ($LASTEXITCODE -ne 0) {
        throw "WSL configuration script returned exit code $LASTEXITCODE"
    }
    Remove-Item $tmpSh -Force -ErrorAction SilentlyContinue
}
finally {
    Write-Host "Unmounting spare SD card from WSL2..." -ForegroundColor Cyan
    wsl --unmount \\.\PHYSICALDRIVE1
}

Write-Host ""
Write-Host "ALL DONE! You can now safely eject the SPARE microSD card and insert it into ATOM!" -ForegroundColor Green
