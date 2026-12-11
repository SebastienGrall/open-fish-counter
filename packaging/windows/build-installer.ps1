# Construction de l'application portable et de l'installateur Windows.
#
# Depuis la racine du projet, environnement virtuel actif :
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build-installer.ps1
#
# Option -SkipChecks : saute ruff et pytest (deconseille pour une livraison).

param(
    [switch]$SkipChecks
)

$ErrorActionPreference = "Stop"

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $ProjectRoot

function Assert-CommandSuccess {
    param(
        [Parameter(Mandatory = $true)]
        [string]$FailureMessage
    )

    if ($LASTEXITCODE -ne 0) {
        throw $FailureMessage
    }
}

function Read-VersionConstant {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Name
    )

    $Value = python -c "import sys; sys.path.insert(0, 'src'); import version; print(version.$Name)"
    Assert-CommandSuccess "Lecture de $Name impossible dans src\version.py."

    $Value = "$Value".Trim()

    if ([string]::IsNullOrWhiteSpace($Value)) {
        throw "$Name est vide dans src\version.py."
    }

    return $Value
}

Write-Host ""
Write-Host "[1/6] Verification de Python"
python --version
Assert-CommandSuccess "Python est introuvable ou inutilisable."

$Version = Read-VersionConstant "APP_VERSION"
$Publisher = Read-VersionConstant "ORGANIZATION_NAME"
Write-Host "Version : $Version"
Write-Host "Organisme : $Publisher"

Write-Host ""
Write-Host "[2/6] Verification de PyInstaller"
# Installe PyInstaller seulement s'il manque : on ne change pas les
# versions de l'environnement pendant une construction.
python -m PyInstaller --version 2>$null

if ($LASTEXITCODE -ne 0) {
    python -m pip install "pyinstaller>=6.15,<7"
    Assert-CommandSuccess "Installation de PyInstaller impossible."
}

Write-Host ""
Write-Host "[3/6] Controles du projet"
python -m compileall -q .\src
Assert-CommandSuccess "Compilation du code Python impossible."

if ($SkipChecks) {
    Write-Warning "Controles ruff et pytest sautes (-SkipChecks)."
}
else {
    ruff format --check .
    Assert-CommandSuccess "Le formatage Ruff doit etre applique avec : ruff format ."

    ruff check .
    Assert-CommandSuccess "Analyse Ruff en echec."

    pytest -q
    Assert-CommandSuccess "Tests automatises en echec."
}

Write-Host ""
Write-Host "[4/6] Generation des metadonnees Windows"
python .\packaging\windows\create_version_info.py
Assert-CommandSuccess "Generation des metadonnees Windows impossible."

Write-Host ""
Write-Host "[5/6] Construction de l'application portable"
Remove-Item build -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item dist\OpenFishCounter -Recurse -Force -ErrorAction SilentlyContinue

python -m PyInstaller --noconfirm --clean .\packaging\windows\OpenFishCounter.spec
Assert-CommandSuccess "Construction PyInstaller impossible."

$PortableExecutable = Join-Path $ProjectRoot "dist\OpenFishCounter\OpenFishCounter.exe"

if (-not (Test-Path $PortableExecutable)) {
    throw "Executable portable introuvable : $PortableExecutable"
}

$IsccCandidates = @(
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 7\ISCC.exe"),
    (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 7\ISCC.exe"),
    (Join-Path $env:ProgramFiles "Inno Setup 7\ISCC.exe"),
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
    (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"),
    (Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe")
)

$Iscc = $IsccCandidates |
    Where-Object { $_ -and (Test-Path $_) } |
    Select-Object -First 1

if ([string]::IsNullOrWhiteSpace($Iscc)) {
    throw "ISCC.exe est introuvable. Installez Inno Setup 7 ou 6."
}

Write-Host ""
Write-Host "[6/6] Construction de l'installateur Windows"
Write-Host "Compilateur Inno Setup : $Iscc"

& $Iscc "/DMyAppVersion=$Version" "/DMyAppPublisher=$Publisher" ".\packaging\windows\OpenFishCounter.iss"
Assert-CommandSuccess "Compilation Inno Setup impossible."

$Installer = Join-Path $ProjectRoot "packaging\windows\output\OpenFishCounter-$Version-Setup.exe"

if (-not (Test-Path $Installer)) {
    throw "Installateur introuvable : $Installer"
}

Write-Host ""
Write-Host "Construction terminee avec succes."
Write-Host "Application portable : $PortableExecutable"
Write-Host "Installateur : $Installer"

Get-Item $Installer | Select-Object FullName, Length, LastWriteTime | Format-Table -AutoSize
