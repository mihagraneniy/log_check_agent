# Подготовка перед F5: .env, .venv, pip install, проверка окружения.
# Без вызовов .NET — работает и в Constrained Language Mode (политика AppLocker/WDAC).

$ErrorActionPreference = "Stop"
$Root = Split-Path $PSScriptRoot -Parent
Set-Location $Root
& chcp.com 65001 > $null
$env:PYTHONUTF8 = "1"
$env:PYTHONPATH = $Root   # пакет log_check_agent — из корня проекта

$Py = Join-Path $Root ".venv\Scripts\python.exe"

# 1. .env
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Создан .env — заполните LITELLM_*, DWH_*, CRM_LOGS_ROOT, сохраните и снова нажмите F5." -ForegroundColor Yellow
    exit 1
}

# 2. .venv (py — лаунчер Python для Windows, python — из PATH)
if (-not (Test-Path $Py)) {
    Write-Host "Создаю .venv..."
    if (Get-Command py -ErrorAction SilentlyContinue) { & py -3 -m venv .venv } else { & python -m venv .venv }
    if (-not (Test-Path $Py)) {
        Write-Host "Не удалось создать .venv: нужен Python 3.11+ (py или python в PATH)." -ForegroundColor Red
        exit 1
    }
}

# 3. Зависимости — только если поменялся requirements.txt
$stamp = ".venv\requirements.installed.txt"
if (-not (Test-Path $stamp) -or (Get-Content $stamp -Raw) -ne (Get-Content "requirements.txt" -Raw)) {
    Write-Host "Ставлю зависимости (первый раз — пара минут)..."
    # Медленный канал к PyPI рвётся посреди файла — повторяем: скачанное целиком берётся из кеша pip
    for ($try = 1; $try -le 5; $try++) {
        & $Py -m pip install --disable-pip-version-check --timeout 120 --retries 10 -r requirements.txt
        if ($LASTEXITCODE -eq 0) { break }
        if ($try -lt 5) { Write-Host "pip install оборвался (попытка $try из 5), повторяю..." -ForegroundColor Yellow }
    }
    if ($LASTEXITCODE -ne 0) { Write-Host "pip install не прошёл — нажмите F5 ещё раз, скачанное сохранится" -ForegroundColor Red; exit 1 }
    Copy-Item "requirements.txt" $stamp
}

# 4. Пакет проекта импортируется? Если нет — показать, где Python его искал
& $Py -c "import log_check_agent"
if ($LASTEXITCODE -ne 0) {
    Write-Host "Python не видит пакет log_check_agent. Папка пакета есть: $(Test-Path (Join-Path $Root 'log_check_agent\__init__.py'))" -ForegroundColor Red
    & $Py -c "import sys; print('sys.path:'); [print('  ', p) for p in sys.path]"
    exit 1
}

# 5. Проверка окружения — не блокирует запуск, проблемы видны здесь и на странице
& $Py -m log_check_agent --check-env
exit 0
