param(
    [string]$TargetHost = "homeassistant.local",
    [string]$TargetUser = "root",
    [string]$RemoteConfigDir = "/config"
)

$ErrorActionPreference = "Stop"

$SourceDir = Join-Path $PSScriptRoot "custom_components\padelradar"
if (-not (Test-Path $SourceDir)) {
    throw "Quellordner nicht gefunden: $SourceDir"
}

Write-Host "Kopiere PadelRadar nach ${TargetUser}@${TargetHost}:${RemoteConfigDir}/custom_components/padelradar..." -ForegroundColor Cyan

$sshOpts = @(
    "-m", "hmac-sha2-256-etm@openssh.com",
    "-o", "ConnectTimeout=10"
)

$remoteCmd = "mkdir -p $RemoteConfigDir/custom_components && rm -rf $RemoteConfigDir/custom_components/padelradar && tar -xf - -C $RemoteConfigDir/custom_components"

Push-Location (Join-Path $PSScriptRoot "custom_components")
try {
    tar -cf - padelradar | ssh @sshOpts "${TargetUser}@${TargetHost}" $remoteCmd
    if ($LASTEXITCODE -ne 0) {
        throw "SSH/tar Upload fehlgeschlagen (Exit-Code $LASTEXITCODE). Prüfe, ob dein SSH-Key für ${TargetUser}@${TargetHost} geladen ist."
    }
}
finally {
    Pop-Location
}

Write-Host "Fertig! Bitte Home Assistant jetzt neu starten (Einstellungen -> System -> Neu starten)." -ForegroundColor Green
