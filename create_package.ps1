# PowerShell script to create a distributable ZIP package of the vidprep project.
# Copies source files, FFmpeg binaries, and documentation into a staging folder,
# then compresses everything into a timestamped ZIP for deployment.

$ErrorActionPreference = "Stop"

# Use the script's own directory as the project root so the script works
# regardless of the current working directory when invoked.
$rootPath = $PSScriptRoot
if (-not $rootPath) {
    $rootPath = Get-Location
}

$timestamp   = Get-Date -Format "yyyyMMdd_HHmmss"
$zipFileName = "vidprep_package_$timestamp.zip"
$zipFilePath = Join-Path $rootPath $zipFileName

$tempFolder  = Join-Path $env:TEMP "vidprep_package_$timestamp"
New-Item -ItemType Directory -Path $tempFolder -Force | Out-Null

Write-Host "Creating vidprep package..." -ForegroundColor Cyan

try {
    # --- FFmpeg binaries ---
    $ffmpegBinSrc = Join-Path $rootPath "ffmpeg_bin"
    if (Test-Path $ffmpegBinSrc) {
        $ffmpegBinDest = Join-Path $tempFolder "ffmpeg_bin"
        New-Item -ItemType Directory -Path $ffmpegBinDest -Force | Out-Null
        $exeFiles = Get-ChildItem -Path $ffmpegBinSrc -Filter "*.exe" -File
        foreach ($file in $exeFiles) {
            Copy-Item $file.FullName -Destination $ffmpegBinDest
            Write-Host "  Added: ffmpeg_bin\$($file.Name)" -ForegroundColor Gray
        }
    } else {
        Write-Host "  Warning: ffmpeg_bin folder not found" -ForegroundColor Yellow
    }

    # --- Processing modules ---
    $processingSrc = Join-Path $rootPath "processing"
    if (Test-Path $processingSrc) {
        $processingDest = Join-Path $tempFolder "processing"
        New-Item -ItemType Directory -Path $processingDest -Force | Out-Null
        $pyFiles = Get-ChildItem -Path $processingSrc -Filter "*.py" -File
        foreach ($file in $pyFiles) {
            Copy-Item $file.FullName -Destination $processingDest
            Write-Host "  Added: processing\$($file.Name)" -ForegroundColor Gray
        }
    } else {
        Write-Host "  Warning: processing folder not found" -ForegroundColor Yellow
    }

    # --- Utility modules ---
    $utilsSrc = Join-Path $rootPath "utils"
    if (Test-Path $utilsSrc) {
        $utilsDest = Join-Path $tempFolder "utils"
        New-Item -ItemType Directory -Path $utilsDest -Force | Out-Null
        $pyFiles = Get-ChildItem -Path $utilsSrc -Filter "*.py" -File
        foreach ($file in $pyFiles) {
            Copy-Item $file.FullName -Destination $utilsDest
            Write-Host "  Added: utils\$($file.Name)" -ForegroundColor Gray
        }
    } else {
        Write-Host "  Warning: utils folder not found" -ForegroundColor Yellow
    }

    # --- Root files: Python source, requirements, and documentation ---
    $rootFiles = Get-ChildItem -Path $rootPath -File | Where-Object {
        $_.Extension -in @(".py", ".txt", ".md")
    }
    foreach ($file in $rootFiles) {
        Copy-Item $file.FullName -Destination $tempFolder
        Write-Host "  Added: $($file.Name)" -ForegroundColor Gray
    }

    # --- Remove any pre-existing ZIP at the target path ---
    if (Test-Path $zipFilePath) {
        Remove-Item $zipFilePath -Force
    }

    Compress-Archive -Path "$tempFolder\*" -DestinationPath $zipFilePath -CompressionLevel Optimal

    Write-Host ""
    Write-Host "Package created successfully!" -ForegroundColor Green
    Write-Host "Output: $zipFilePath"  -ForegroundColor Cyan

} finally {
    if (Test-Path $tempFolder) {
        Remove-Item $tempFolder -Recurse -Force
    }
}
