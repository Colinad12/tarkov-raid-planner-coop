# Downloads the portable ("embeddable") Python from python.org into a folder. No installer, no admin rights.
# Usage: powershell -File get-python.ps1 -Target <folder>
# Breaks with new Python versions first: $Version must exist on python.org as embed-amd64.zip.
param([Parameter(Mandatory = $true)][string]$Target, [string]$Version = "3.13.9")

$ErrorActionPreference = "Stop"
$url = "https://www.python.org/ftp/python/$Version/python-$Version-embed-amd64.zip"
$zip = Join-Path ([System.IO.Path]::GetTempPath()) ("python-embed-" + [guid]::NewGuid().ToString("N") + ".zip")
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Write-Host "Downloading $url ..."
    Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
    if ((Get-Item $zip).Length -lt 5MB) { throw "The file is too small, the download is incomplete." }
    if (Test-Path $Target) { Remove-Item $Target -Recurse -Force }
    Expand-Archive -Path $zip -DestinationPath $Target -Force
    $exe = Join-Path $Target "python.exe"
    $version = & $exe -c "import sys; print(sys.version.split()[0])"
    if ($LASTEXITCODE -ne 0) { throw "python.exe cannot be started." }
    Write-Host "Python $version ready in $Target"
} catch {
    Write-Host "Error: $($_.Exception.Message)"
    if (Test-Path $Target) { Remove-Item $Target -Recurse -Force -ErrorAction SilentlyContinue }
    exit 1
} finally {
    if (Test-Path $zip) { Remove-Item $zip -Force -ErrorAction SilentlyContinue }
}
