# Allow this machine's public IP on VPS UFW (port 22). Requires: gh auth login
$ErrorActionPreference = "Stop"
$ip = (Invoke-RestMethod -Uri "https://api.ipify.org?format=json").ip
Write-Host "Public IP: $ip"
Write-Host "Triggering GitHub Actions VPS ops (allow_ssh_ip=$ip/32) ..."
gh workflow run "VPS ops" --repo ajumabaev/starpay -f "allow_ssh_ip=$ip"
Write-Host "Watch: gh run watch --repo ajumabaev/starpay"
Write-Host "Then: ssh storebox-vps"