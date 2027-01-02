<#
.SYNOPSIS
  Build reproducible de Sitges Home v1.0.0 para Windows (Frontend + Backend PyInstaller --onedir + Instalador NSIS Tauri v2).
  Usá -SkipBackend para omitir PyInstaller y recompilar rápido solo Frontend + Tauri/NSIS.
#>
param(
    [switch]$SkipBackend,
    [string]$OAuthClientJson = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $RepoRoot

$env:PATH = "C:\Program Files\nodejs;$env:USERPROFILE\.cargo\bin;$env:PATH"

$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    throw "No se encontró el entorno virtual en $VenvPython"
}

Write-Host "`n=== [1/4] Compilando Frontend (tsc + vite build) ===" -ForegroundColor Cyan
npm run build
if ($LASTEXITCODE -ne 0) { throw "Falló npm run build" }

Write-Host "`n=== [2/4] Empaquetando Backend Python (PyInstaller --onedir) ===" -ForegroundColor Cyan
$BackendDist = Join-Path $RepoRoot "backend\dist"
$BackendBuild = Join-Path $RepoRoot "backend\build"
$ResourceBackend = Join-Path $RepoRoot "src-tauri\resources\backend"

if ($SkipBackend) {
    Write-Host "Omitiendo PyInstaller (-SkipBackend). Reutilizando $ResourceBackend" -ForegroundColor Yellow
} else {
    $EmbeddedOAuthPath = Join-Path $RepoRoot "backend\oauth_client_embedded.json"
    $CreatedTempOAuth = $false
    if ($OAuthClientJson -and (Test-Path $OAuthClientJson)) {
        if (-not (Test-Path $EmbeddedOAuthPath)) { $CreatedTempOAuth = $true }
        Copy-Item -Force $OAuthClientJson $EmbeddedOAuthPath
        Write-Host "Incluyendo cliente OAuth embebido temporal desde -OAuthClientJson (fuera de Git)." -ForegroundColor Cyan
    } elseif (Test-Path $EmbeddedOAuthPath) {
        Write-Host "Incluyendo backend\oauth_client_embedded.json detectado localmente (fuera de Git)." -ForegroundColor Cyan
    }

    try {
        if (Test-Path $ResourceBackend) {
            Remove-Item -Recurse -Force $ResourceBackend
        }
        New-Item -ItemType Directory -Force -Path $ResourceBackend | Out-Null

        & $VenvPython -m PyInstaller --noconfirm --clean --distpath $BackendDist --workpath $BackendBuild (Join-Path $RepoRoot "backend\sitges_backend.spec")
        if ($LASTEXITCODE -ne 0) { throw "Falló PyInstaller" }

        $BuiltDir = Join-Path $BackendDist "sitges-backend"
        if (-not (Test-Path (Join-Path $BuiltDir "sitges-backend.exe"))) {
            throw "No se generó sitges-backend.exe en $BuiltDir"
        }

        Copy-Item -Recurse -Force (Join-Path $BuiltDir "*") $ResourceBackend
    } finally {
        if ($CreatedTempOAuth -and (Test-Path $EmbeddedOAuthPath)) {
            Remove-Item -Force $EmbeddedOAuthPath -ErrorAction SilentlyContinue
        }
    }
}

# Verificar DLLs críticas del runtime congelado antes de correr Tauri
foreach ($dll in @("python314.dll", "vcruntime140.dll", "vcruntime140_1.dll")) {
    $dllPath = Join-Path $ResourceBackend "_internal\$dll"
    if (-not (Test-Path $dllPath)) {
        throw "ABORTADO: Falta DLL crítica en el backend empaquetado: $dllPath"
    }
}
if (-not (Test-Path (Join-Path $ResourceBackend "sitges-backend.exe"))) {
    throw "ABORTADO: No existe sitges-backend.exe en $ResourceBackend"
}
Write-Host "OK: sitges-backend.exe y DLLs críticas (_internal\python314.dll, vcruntime140*.dll) verificadas." -ForegroundColor Green

Write-Host "`n=== [3/4] Auditoría de seguridad en src-tauri\resources\backend ===" -ForegroundColor Cyan
$ForbiddenFiles = @(
    "config.json",
    "hub.db",
    "tuya_devices.json",
    "android_tvs.json",
    "apps.json",
    "google_oauth_client.json",
    ".env"
)
$ForbiddenTopDirs = @("certs", "models", "browser_profiles", "backups")
foreach ($td in $ForbiddenTopDirs) {
    if (Test-Path (Join-Path $ResourceBackend $td)) {
        throw "ABORTADO: Se detectó carpeta prohibida en raíz del paquete: $td"
    }
}
$AllPacked = Get-ChildItem -Path $ResourceBackend -Recurse -File -Force
foreach ($item in $AllPacked) {
    $low = $item.Name.ToLower()
    if ($ForbiddenFiles -contains $low -or $item.Extension.ToLower() -eq ".sitgesbackup" -or $low -like "*vosk-model*" -or $low -like "model.bin") {
        throw "ABORTADO: Se detectó archivo prohibido dentro del paquete: $($item.FullName)"
    }
}
Write-Host "OK: Ningún archivo personal, modelo descargado ni secreto encontrado en src-tauri\resources\backend." -ForegroundColor Green

Write-Host "`n=== [4/4] Compilando Instalador Windows NSIS (npx tauri build) ===" -ForegroundColor Cyan
npx tauri build
if ($LASTEXITCODE -ne 0) { throw "Falló npx tauri build" }

$NsisDir = Join-Path $RepoRoot "src-tauri\target\release\bundle\nsis"
$Installers = Get-ChildItem -Path $NsisDir -Filter "*.exe" -ErrorAction SilentlyContinue
if ($Installers) {
    Write-Host "`nInstalador generado con éxito:" -ForegroundColor Green
    foreach ($inst in $Installers) {
        $mb = [math]::Round($inst.Length / 1MB, 2)
        Write-Host "  -> $($inst.FullName) ($mb MB)" -ForegroundColor Yellow
    }
}
