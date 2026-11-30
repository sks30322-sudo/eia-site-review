<#
  설치 파일 빌드
    1) Python 임베디드 런타임 내려받기 + pip + 패키지 설치  (build\stage\runtime)
    2) src 복사                                           (build\stage\src)
    3) Inno Setup 으로 설치 파일 생성                       (dist\EIA-SiteReview-Setup-<버전>.exe)
    4) 업데이트용 코드 묶음                                  (dist\eia-src.zip)

  사용: powershell -ExecutionPolicy Bypass -File installer\build.ps1 [-SkipRuntime]
#>
param([switch]$SkipRuntime)
$ErrorActionPreference = "Stop"
$Root = Split-Path $PSScriptRoot -Parent
$Build = Join-Path $Root "build"
$Stage = Join-Path $Build "stage"
$Dist = Join-Path $Root "dist"
$PyVer = "3.14.3"
$Version = (Get-Content (Join-Path $Root "src\VERSION") -Raw).Trim()
New-Item -ItemType Directory -Force $Build, $Stage, $Dist | Out-Null

# ---------------------------------------------------------------- 1) 런타임
$Rt = Join-Path $Stage "runtime"
if (-not $SkipRuntime -or -not (Test-Path (Join-Path $Rt "python.exe"))) {
    if (Test-Path $Rt) { Remove-Item -Recurse -Force $Rt }
    $zip = Join-Path $Build "python-$PyVer-embed-amd64.zip"
    if (-not (Test-Path $zip)) {
        Write-Host "Python $PyVer 내려받기"
        Invoke-WebRequest "https://www.python.org/ftp/python/$PyVer/python-$PyVer-embed-amd64.zip" -OutFile $zip
    }
    Expand-Archive $zip $Rt
    # ._pth: site-packages·src 경로, import site 활성화
    $pth = Get-ChildItem $Rt -Filter "python3*._pth" | Select-Object -First 1
    $zipname = (Get-ChildItem $Rt -Filter "python3*.zip" | Select-Object -First 1).Name
    Set-Content $pth.FullName -Encoding ascii -Value @($zipname, ".", "Lib\site-packages", "..\src", "import site")
    $gp = Join-Path $Build "get-pip.py"
    if (-not (Test-Path $gp)) { Invoke-WebRequest "https://bootstrap.pypa.io/get-pip.py" -OutFile $gp }
    & (Join-Path $Rt "python.exe") $gp --no-warn-script-location
    if ($LASTEXITCODE) { throw "pip 설치 실패" }
    & (Join-Path $Rt "python.exe") -m pip install --no-warn-script-location -r (Join-Path $Root "src\requirements.txt")
    if ($LASTEXITCODE) { throw "패키지 설치 실패" }
    # 용량 절감: 캐시·테스트 폴더 제거
    Get-ChildItem $Rt -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
    Get-ChildItem (Join-Path $Rt "Lib\site-packages") -Directory | Where-Object { $_.Name -in @("tests") } | Remove-Item -Recurse -Force
}

# ---------------------------------------------------------------- 2) src
$S = Join-Path $Stage "src"
if (Test-Path $S) { Remove-Item -Recurse -Force $S }
Copy-Item (Join-Path $Root "src") $S -Recurse
Get-ChildItem $S -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force

# ---------------------------------------------------------------- 3) 설치 파일
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6(ISCC.exe)이 필요합니다." }
& $iscc "/DAppVersion=$Version" (Join-Path $PSScriptRoot "installer.iss")
if ($LASTEXITCODE) { throw "설치 파일 생성 실패" }

# ---------------------------------------------------------------- 4) 업데이트 묶음
$upd = Join-Path $Dist "eia-src.zip"
if (Test-Path $upd) { Remove-Item $upd }
Compress-Archive -Path (Join-Path $S "*") -DestinationPath $upd
Write-Host "완료: dist\EIA-SiteReview-Setup-$Version.exe , dist\eia-src.zip"
