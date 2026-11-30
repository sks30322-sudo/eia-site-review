<#
  새 버전 배포 (GitHub Release)
    1) src\VERSION 을 올린다 (예: 1.0.1)
    2) powershell -ExecutionPolicy Bypass -File installer\release.ps1 -Notes "변경 내용"
  → 빌드(런타임 재사용) 후 태그 v<버전> 릴리스에 eia-src.zip(자동 업데이트용)과 설치 파일을 올린다.
  각 PC는 다음 실행 때 새 버전을 감지해 업데이트한다.
#>
param([string]$Notes = "", [switch]$FullBuild)
$ErrorActionPreference = "Stop"
$Root = Split-Path $PSScriptRoot -Parent
$Version = (Get-Content (Join-Path $Root "src\VERSION") -Raw).Trim()
if ($FullBuild) { & (Join-Path $PSScriptRoot "build.ps1") } else { & (Join-Path $PSScriptRoot "build.ps1") -SkipRuntime }
if (-not $?) { throw "빌드 실패" }
Push-Location $Root
git add -A
git commit -m "v$Version" 2>$null
git tag "v$Version"
git push origin HEAD --tags
$assets = @("dist\eia-src.zip", "dist\EIA-SiteReview-Setup-$Version.exe")
if (-not $Notes) { $Notes = "v$Version" }
gh release create "v$Version" @assets --title "v$Version" --notes $Notes
Pop-Location
