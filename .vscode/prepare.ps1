# Подготовка перед F5 (preLaunchTask): .env, Python, .venv, зависимости, проверка окружения.
# Повторные запуски быстрые: зависимости ставятся заново, только если поменялись requirements.

$ErrorActionPreference = "Stop"
$Root = Split-Path $PSScriptRoot -Parent
Set-Location $Root
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

$Venv = Join-Path $Root ".venv"
$Py = Join-Path $Venv "Scripts\python.exe"

function Write-Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
function Stop-WithError($text) { Write-Host "`n$text" -ForegroundColor Red; exit 1 }

# ---------- .env ----------
$envFile = Join-Path $Root ".env"
if (-not (Test-Path $envFile)) {
    Copy-Item (Join-Path $Root ".env.example") $envFile
    if (Get-Command code -ErrorAction SilentlyContinue) { & code -r $envFile } else { Start-Process notepad.exe $envFile }
    Stop-WithError "Создан .env — заполните LITELLM_*, DWH_*, CRM_LOGS_ROOT, сохраните и снова нажмите F5."
}

function Get-DotEnv($name, $default) {
    foreach ($line in Get-Content $envFile -Encoding UTF8) {
        if ($line -match "^\s*$name\s*=\s*(.*?)\s*$") {
            $v = $Matches[1].Trim('"').Trim("'")
            if ($v -ne "") { return $v }
        }
    }
    return $default
}

# ---------- Python 3.11+ и .venv ----------
function Find-Python {
    foreach ($c in @(@("py", "-3.13"), @("py", "-3.12"), @("py", "-3.11"), @("python"), @("python3"))) {
        $exe = $c[0]
        $pre = @($c | Select-Object -Skip 1)
        if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
        try {
            $ok = & $exe @pre -c "import sys; print(sys.version_info >= (3, 11))" 2>$null
            if ($LASTEXITCODE -eq 0 -and "$ok".Trim() -eq "True") { return ,(@($exe) + $pre) }
        } catch { }
    }
    return $null
}

# Нет Python — uv (один exe с GitHub) ставит его в .tools внутри проекта: без админа и без PATH.
# LCA_FORCE_UV=1 — этим путём даже при установленном Python (так его проверяет CI).
function New-VenvWithUv {
    $tools = Join-Path $Root ".tools"
    $uv = Join-Path $tools "uv\uv.exe"
    if (-not (Test-Path $uv)) {
        Write-Host "Python 3.11+ не найден — скачиваю uv, он поставит Python в $tools"
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        $zip = Join-Path $tools "uv.zip"
        New-Item -ItemType Directory -Force $tools | Out-Null
        $ProgressPreference = "SilentlyContinue"
        Invoke-WebRequest "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip" `
            -OutFile $zip -UseBasicParsing
        Expand-Archive $zip (Join-Path $tools "uv") -Force
        Remove-Item $zip
    }
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $tools "python"
    $env:UV_NO_CONFIG = "1"
    & $uv venv --seed --python 3.12 $Venv
    return ($LASTEXITCODE -eq 0)
}

if (-not (Test-Path $Py)) {
    Write-Step "Первый запуск: виртуальное окружение"
    $sys = if ($env:LCA_FORCE_UV -eq "1") { $null } else { Find-Python }
    $made = $false
    if ($sys) {
        $pre = @($sys | Select-Object -Skip 1)
        & $sys[0] @pre -m venv $Venv
        $made = ($LASTEXITCODE -eq 0)
    } else {
        try { $made = New-VenvWithUv } catch { Write-Host $_.Exception.Message -ForegroundColor Yellow }
    }
    if (-not $made -or -not (Test-Path $Py)) {
        if (Test-Path $Venv) { Remove-Item -Recurse -Force $Venv -Confirm:$false }
        Stop-WithError "Не удалось подготовить Python. Поставьте Python 3.12 с python.org («Install for me only») и нажмите F5."
    }
}

# ---------- зависимости ----------
$withLocal = (Get-DotEnv "WITH_LOCAL" "1") -ne "0"
$reqFiles = @("requirements.txt") + $(if ($withLocal) { @("requirements-local.txt") } else { @() })
$hashText = ($reqFiles | ForEach-Object { (Get-FileHash (Join-Path $Root $_) -Algorithm SHA256).Hash }) -join ","
$hashFile = Join-Path $Venv ".requirements-hash"
$saved = if (Test-Path $hashFile) { (Get-Content $hashFile -Raw).Trim() } else { "" }

if ($saved -ne $hashText) {
    Write-Step "Установка зависимостей (первый раз — пара минут)"
    & $Py -m pip install --disable-pip-version-check -q --upgrade pip
    & $Py -m pip install --disable-pip-version-check -r requirements.txt
    if ($LASTEXITCODE -ne 0) { Stop-WithError "pip install -r requirements.txt не прошёл" }
    if ($withLocal) {
        # Только готовое колесо: компилятора на машине обычно нет
        & $Py -m pip install --disable-pip-version-check -r requirements-local.txt --only-binary llama-cpp-python `
            --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu
        if ($LASTEXITCODE -ne 0) {
            Write-Host "llama-cpp-python не встал — локальная модель недоступна, LiteLLM работает. WITH_LOCAL=0 в .env — не пытаться." -ForegroundColor Yellow
        }
    }
    Set-Content $hashFile $hashText
}

# ---------- проверка (не блокирует запуск: что не так — видно здесь и на странице) ----------
Write-Step "Проверка окружения"
& $Py -m log_check_agent --check-env
if ($LASTEXITCODE -ne 0) { Write-Host "Есть проблемы выше — агент запустится, но часть функций работать не будет." -ForegroundColor Yellow }
exit 0
