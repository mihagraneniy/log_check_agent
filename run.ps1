# Запуск без Docker, под текущей учётной записью Windows (её доступ к шаре и DWH и используется).
#
#   run.cmd                — подготовить окружение (при первом запуске), проверить и запустить
#   run.cmd -Check         — только проверить окружение
#   run.cmd -Prepare       — только подготовить .venv и зависимости (так стартует F5 в VS Code)
#   run.cmd -Install       — автозапуск при входе в Windows (Планировщик, без прав админа)
#   run.cmd -Uninstall     — убрать автозапуск
#
# Настройки — в .env (шаблон .env.example). Порт и адрес: PORT (8000), HOST (127.0.0.1;
# 0.0.0.0 — открыть интерфейс другим машинам). WITH_LOCAL=0 — не ставить llama-cpp-python.

param(
    [switch]$Check,
    [switch]$Prepare,
    [switch]$Install,
    [switch]$Uninstall,
    [switch]$Background
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
Set-Location $Root
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

$TaskName = "log_check_agent"
$Venv = Join-Path $Root ".venv"
$Py = Join-Path $Venv "Scripts\python.exe"
$LogDir = Join-Path $Root "logs"

function Write-Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
function Stop-WithError($text) {
    Write-Host "`n$text" -ForegroundColor Red
    if (-not $Background) { Read-Host "Enter — закрыть" | Out-Null }
    exit 1
}

# ---------- значения из .env (только нужные скрипту) ----------
function Get-DotEnv($name, $default) {
    $file = Join-Path $Root ".env"
    if (Test-Path $file) {
        foreach ($line in Get-Content $file -Encoding UTF8) {
            if ($line -match "^\s*$name\s*=\s*(.*?)\s*$") {
                $v = $Matches[1].Trim('"').Trim("'")
                if ($v -ne "") { return $v }
            }
        }
    }
    return $default
}

# ---------- автозапуск ----------
if ($Uninstall) {
    try {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction Stop
        Write-Host "Автозапуск убран."
    } catch { Write-Host "Автозапуска не было." }
    exit 0
}
if ($Install) {
    $arg = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Root\run.ps1`" -Background"
    $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arg -WorkingDirectory $Root
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
    try {
        Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
            -Description "Агент проверки логов CRM: http://localhost:$(Get-DotEnv 'PORT' '8000')" -Force | Out-Null
    } catch {
        Stop-WithError "Не удалось создать задачу в Планировщике: $($_.Exception.Message)"
    }
    Write-Host "Автозапуск при входе в Windows включён (задача $TaskName). Логи: $LogDir"
    Write-Host "Запустить сейчас: Start-ScheduledTask $TaskName"
    exit 0
}

# ---------- .env ----------
if (-not (Test-Path (Join-Path $Root ".env"))) {
    Copy-Item (Join-Path $Root ".env.example") (Join-Path $Root ".env")
    Write-Host "Создан .env из шаблона. Заполните LITELLM_*, DWH_*, CRM_LOGS_ROOT и запустите снова." -ForegroundColor Yellow
    if (-not $Background) { Start-Process notepad.exe (Join-Path $Root ".env") }
    exit 1
}

# ---------- Python 3.11+ ----------
function Find-Python {
    $candidates = @(
        @("py", "-3.13"), @("py", "-3.12"), @("py", "-3.11"),
        @("python"), @("python3")
    )
    foreach ($c in $candidates) {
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

# Нет Python 3.11+ — uv (один exe с GitHub) ставит Python в папку проекта, без админа и без PATH.
# LCA_FORCE_UV=1 — идти этим путём даже при установленном Python (так его проверяет CI).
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
        $exe = $sys[0]
        $pre = @($sys | Select-Object -Skip 1)
        & $exe @pre -m venv $Venv
        $made = ($LASTEXITCODE -eq 0)
    } else {
        try { $made = New-VenvWithUv } catch { Write-Host $_.Exception.Message -ForegroundColor Yellow }
    }
    if (-not $made -or -not (Test-Path $Py)) {
        if (Test-Path $Venv) { Remove-Item -Recurse -Force $Venv -Confirm:$false }
        Stop-WithError ("Не удалось подготовить Python. Поставьте Python 3.12 с python.org " +
            "(«Install for me only» — без прав админа) и запустите снова.")
    }
}

# ---------- зависимости (ставятся заново, только если поменялись requirements) ----------
$withLocal = (Get-DotEnv "WITH_LOCAL" "1") -ne "0"
$reqFiles = @("requirements.txt") + $(if ($withLocal) { @("requirements-local.txt") } else { @() })
$hashText = ($reqFiles | ForEach-Object { (Get-FileHash (Join-Path $Root $_) -Algorithm SHA256).Hash }) -join ","
$hashFile = Join-Path $Venv ".requirements-hash"
$saved = if (Test-Path $hashFile) { (Get-Content $hashFile -Raw).Trim() } else { "" }

if ($saved -ne $hashText) {
    Write-Step "Установка зависимостей"
    & $Py -m pip install --disable-pip-version-check -q --upgrade pip
    & $Py -m pip install --disable-pip-version-check -r requirements.txt
    if ($LASTEXITCODE -ne 0) { Stop-WithError "pip install -r requirements.txt не прошёл" }
    if ($withLocal) {
        # Только готовое колесо: компилятора на машине обычно нет
        & $Py -m pip install --disable-pip-version-check -r requirements-local.txt --only-binary llama-cpp-python `
            --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu
        if ($LASTEXITCODE -ne 0) {
            Write-Host "llama-cpp-python не установлен — локальная модель будет недоступна, LiteLLM работает." -ForegroundColor Yellow
            Write-Host "Чтобы не пытаться при каждом обновлении: WITH_LOCAL=0 в .env" -ForegroundColor Yellow
        }
    }
    Set-Content $hashFile $hashText
}
if ($Prepare) { Write-Host "Окружение готово: $Py"; exit 0 }

# ---------- проверка ----------
Write-Step "Проверка окружения"
& $Py -m log_check_agent --check-env
$checkCode = $LASTEXITCODE
if ($Check) { exit $checkCode }
if ($checkCode -ne 0) {
    Write-Host "Есть ошибки выше — интерфейс запустится, но часть функций работать не будет." -ForegroundColor Yellow
}

# ---------- запуск ----------
$port = Get-DotEnv "PORT" "8000"
$bind = Get-DotEnv "HOST" "127.0.0.1"
$url = "http://localhost:$port"

if ($Background) {
    New-Item -ItemType Directory -Force $LogDir | Out-Null
    $log = Join-Path $LogDir "server.log"
    & $Py -m uvicorn log_check_agent.api:app --host $bind --port $port --workers 1 *>> $log
    exit $LASTEXITCODE
}

Write-Step "Запуск: $url  (остановить — Ctrl+C)"
# Браузер откроется, когда сервер ответит
Start-Job -ArgumentList $url -ScriptBlock {
    param($u)
    for ($i = 0; $i -lt 60; $i++) {
        try { Invoke-WebRequest "$u/health" -UseBasicParsing -TimeoutSec 2 | Out-Null; Start-Process $u; return }
        catch { Start-Sleep -Seconds 1 }
    }
} | Out-Null
& $Py -m uvicorn log_check_agent.api:app --host $bind --port $port --workers 1
