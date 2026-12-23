# Builds the zip you send to friends, straight from the latest commit. Usable as a template for other projects:
# the project name is taken from the folder name.
#
# - Only committed files go in: no git history, no user\ folder (personal settings), no export\ folder, no tests.
#   If something is not committed yet the script stops, so the zip is always a known version.
# - Only the newest release is kept: older zips of this project in the releases folder are deleted (use -KeepOld to keep them).
# - The finished zip is checked for leaks (.git, user, export) and the script fails if it finds any.
# Usage: powershell -File tools\make-zip.ps1 [-OutDir <folder>] [-KeepOld]
# The zip is written next to the project folder (..\releases), never inside it.
param([string]$OutDir, [switch]$KeepOld)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$name = Split-Path $root -Leaf
if (-not $OutDir) { $OutDir = Join-Path (Split-Path $root -Parent) "releases" }
$git = (Get-Command git -ErrorAction SilentlyContinue).Source
if (-not $git) { $git = "C:\Program Files\Git\cmd\git.exe" }
if (-not (Test-Path $git)) { throw "git was not found. Install Git for Windows first." }

Push-Location $root
try {
    if (& $git status --porcelain) {
        throw "There are uncommitted changes. Commit them first, so the zip contains exactly the latest version."
    }
    $short = & $git rev-parse --short HEAD
    $version = & $git describe --tags --always   # v1.0.0 on a tag, v1.0.0-3-gabc1234 after it, the hash without any tag
    New-Item -ItemType Directory -Force $OutDir | Out-Null
    $out = Join-Path $OutDir ("{0}-{1}.zip" -f $name, $version)
    if (Test-Path $out) { Remove-Item $out -Force }
    & $git archive --format=zip --prefix="$name/" -o $out HEAD
    if ($LASTEXITCODE -ne 0) { throw "git archive failed." }

    # Leak check: the zip must not contain git data, personal data or exports.
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [IO.Compression.ZipFile]::OpenRead($out)
    try { $entries = $archive.Entries | ForEach-Object { $_.FullName } } finally { $archive.Dispose() }
    $leaks = $entries | Where-Object { $_ -match "^[^/]+/(\.git|user|export|python|tests|coop|deploy)(/|$)" }
    if ($leaks) {
        Remove-Item $out -Force
        throw ("The zip would contain files that must not be shipped, so it was deleted: " + (($leaks | Select-Object -First 5) -join ", "))
    }

    # Only the newest release stays.
    $removed = @()
    if (-not $KeepOld) {
        foreach ($old in Get-ChildItem $OutDir -Filter "$name-*.zip" | Where-Object { $_.FullName -ne (Get-Item $out).FullName -and $_.Name -match ("^" + [regex]::Escape($name) + "-(v\d|[0-9a-f]{7,}\.zip)") }) {  # not "<name>-other-project-..."
            Remove-Item $old.FullName -Force
            $removed += $old.Name
        }
    }
    Write-Host ("Created {0} ({1:N1} MB, {2}, commit {3}, {4} files)" -f $out, ((Get-Item $out).Length / 1MB), $version, $short, $entries.Count)
    if ($removed) { Write-Host ("Deleted older release(s): " + ($removed -join ", ")) }
    Write-Host "Send this file: $out"
} finally {
    Pop-Location
}
