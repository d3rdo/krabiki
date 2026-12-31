# krabiki launcher for Windows (run via krabiki.bat / PowerShell).
#
# 1. looks for Python >= 3.12 (portable from an earlier run first, then py.exe /
#    python.exe in PATH);
# 2. if none is found, offers to download a portable CPython
#    (python-build-standalone, pinned version + sha256) into
#    %LOCALAPPDATA%\krabiki\python (no admin rights), verifies sha256, marks it in
#    the ownership ledger (krabiki-installed.json) so «самоуничтожение» can remove it;
# 3. makes sure httpx is installed (only newly installed distributions are
#    recorded as krabiki-owned);
# 4. starts «krabiki gui» (extra arguments are passed through).

param([Parameter(ValueFromRemainingArguments = $true)] [string[]]$Rest)

$ErrorActionPreference = "Stop"
$Dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Src = Join-Path $Dir "src"
if (-not (Test-Path (Join-Path $Src "krabiki"))) {
  Write-Host "ОШИБКА: рядом с лаунчером нет папки src\krabiki (запускайте из папки krabiki)."
  exit 1
}

$ConfigDir = Join-Path $env:USERPROFILE ".config\wanikani-ru"
$PortableDir = Join-Path $env:LOCALAPPDATA "krabiki\python"
$Ledger = Join-Path $ConfigDir "krabiki-installed.json"
$PbsTag = "20261215"
$PbsVer = "3.12.16"
$PbsBase = "https://github.com/astral-sh/python-build-standalone/releases/download/$PbsTag"

function Test-Python([string]$exe) {
  if (-not $exe) { return $false }
  if (-not (Test-Path -LiteralPath $exe)) { return $false }
  & $exe -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" *> $null
  return ($LASTEXITCODE -eq 0)
}

$py = $null
$fresh = $false
$portableExe = Join-Path $PortableDir "python.exe"
if (Test-Python $portableExe) { $py = $portableExe }
if (-not $py) {
  foreach ($name in @("python.exe", "python3.exe")) {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue
    if ($cmd -and (Test-Python $cmd.Source)) { $py = $cmd.Source; break }
  }
}
if (-not $py) {
  $launcher = Get-Command "py.exe" -ErrorAction SilentlyContinue
  if ($launcher) {
    try {
      $cand = & $launcher.Source -3.12 -c "import sys; print(sys.executable)" 2>$null
      if ($cand) {
        $cand = ($cand | Select-Object -First 1).Trim()
        if (Test-Python $cand) { $py = $cand }
      }
    } catch { }
  }
}

if (-not $py) {
  Write-Host "Python 3.12+ не найден."
  $arch = $env:PROCESSOR_ARCHITECTURE
  switch ($arch) {
    "AMD64" {
      $asset = "cpython-$PbsVer+$PbsTag-x86_64-pc-windows-msvc-install_only.tar.gz"
      $sha = "b5bd28026facbca690b9bd546d98e638a1fa9351298de0896f0d31073c4e7a81"
    }
    "ARM64" {
      $asset = "cpython-$PbsVer+$PbsTag-aarch64-pc-windows-msvc-install_only.tar.gz"
      $sha = "a842b95eceea309be6ab2bafc75c53babf777b8a587ea77d972bca227305e64c"
    }
    default {
      Write-Host "Неподдерживаемая архитектура: $arch. Установите Python 3.12+ вручную: https://www.python.org/downloads/"
      exit 1
    }
  }
  Write-Host "Можно скачать переносной Python $PbsVer (python-build-standalone, ~60-80 МБ) с GitHub"
  Write-Host "и распаковать в $PortableDir — без прав администратора."
  $ans = Read-Host "Скачать и установить? [y/N]"
  if ($ans -notmatch "^(y|Y|yes|YES|да|Да)$") {
    Write-Host "Ок. Без Python krabiki не запустится; установите Python 3.12+ вручную: https://www.python.org/downloads/"
    exit 1
  }
  $tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("krabiki-py-" + [guid]::NewGuid().ToString("N"))
  New-Item -ItemType Directory -Path $tmp | Out-Null
  try {
    $archive = Join-Path $tmp $asset
    Write-Host "Скачиваю $asset ..."
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri "$PbsBase/$asset" -OutFile $archive -UseBasicParsing
    Write-Host "Проверяю sha256 ..."
    $got = (Get-FileHash -Algorithm SHA256 -LiteralPath $archive).Hash.ToLower()
    if ($got -ne $sha) {
      Write-Host "ОШИБКА: sha256 не совпал. Установка отменена."
      exit 1
    }
    Write-Host "Распаковываю ..."
    & tar.exe -xzf $archive -C $tmp
    if ($LASTEXITCODE -ne 0) { throw "tar завершился с ошибкой" }
    $extracted = Join-Path $tmp "python"
    if (-not (Test-Path (Join-Path $extracted "python.exe"))) { throw "в архиве нет python.exe" }
    New-Item -ItemType Directory -Force -Path (Split-Path $PortableDir) | Out-Null
    if (Test-Path $PortableDir) { Remove-Item -Recurse -Force $PortableDir }
    Move-Item -LiteralPath $extracted -Destination $PortableDir
    $py = Join-Path $PortableDir "python.exe"
    $fresh = $true
  } catch {
    Write-Host ("ОШИБКА: " + $_.Exception.Message)
    exit 1
  } finally {
    if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue }
  }
}

$env:PYTHONPATH = $Src + $(if ($env:PYTHONPATH) { ";" + $env:PYTHONPATH } else { "" })

if ($fresh) {
  $ver = (& $py -c "import platform; print(platform.python_version())" | Select-Object -First 1)
  & $py -m krabiki.bootstrap record-python $PortableDir --ledger $Ledger --version "$ver"
  if ($LASTEXITCODE -ne 0) { Write-Host "Предупреждение: не удалось записать учёт владения python." }
  & $py -m krabiki.bootstrap ensure-httpx --ledger $Ledger
  if ($LASTEXITCODE -ne 0) {
    Write-Host "Не удалось поставить httpx (нужен для запросов к WaniKani API)."
    exit 1
  }
} else {
  & $py -c "import httpx" *> $null
  if ($LASTEXITCODE -ne 0) {
    & $py -m krabiki.bootstrap ensure-httpx --ledger $Ledger
    if ($LASTEXITCODE -ne 0) {
      Write-Host "Не удалось поставить httpx (нужен для запросов к WaniKani API)."
      exit 1
    }
  }
}

Set-Location $Dir
& $py -m krabiki.cli gui @Rest
exit $LASTEXITCODE
