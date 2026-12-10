# Запуск демо-кабинета «Отзывы» (одна клиника Test Clinic) локально, Windows PowerShell. Всё ставит сам:
#   1. окружение Python .venv (если его нет);
#   2. зависимости из requirements.txt (заново - только когда файл поменялся);
#   3. файл настроек .env из образца .env.example (если .env нет; готовый .env не трогается);
#   4. демо-база data\kabinet-demo-test.db (если её нет);
#   5. сервер на http://127.0.0.1:8010
# Запуск:  .\zapusk.ps1      (если не даёт политика выполнения: powershell -ExecutionPolicy Bypass -File .\zapusk.ps1)
# Остановить сервер: Ctrl+C.
# Пароли ролей (KABINET_PAROL_ADMIN / KABINET_PAROL_UPRAV) - в .env (в образце учебные; для сервера впишите свои).
# Даты демо - от дня сборки базы: в день показа пересобрать - .venv\Scripts\python.exe scripts\sobrat_demo_test_clinic.py
# Linux-сервер - zapusk.sh (то же самое).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Stop-Zapusk([string]$tekst) {
    Write-Host "ОШИБКА: $tekst" -ForegroundColor Red
    exit 1
}

# Питон для создания окружения: сначала py -3 (установщик python.org), потом python из PATH; нужен 3.10 или новее.
function Find-Python {
    foreach ($kandidat in @(@("py", "-3"), @("python"))) {
        $exe = $kandidat[0]
        $dop = @($kandidat | Select-Object -Skip 1)
        if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
        try {
            $versiya = & $exe @dop -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        } catch { continue }
        if ($LASTEXITCODE -ne 0 -or -not $versiya) { continue }
        $chasti = "$versiya".Trim().Split(".")
        if ([int]$chasti[0] -eq 3 -and [int]$chasti[1] -ge 10) { return , (@($exe) + $dop) }
    }
    return $null
}

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

# 1. Окружение .venv
if (Test-Path $python) {
    Write-Host "1. Окружение .venv уже есть."
} else {
    Write-Host "1. Окружения .venv нет - создаю..."
    $sistemnyj = Find-Python
    if (-not $sistemnyj) {
        Stop-Zapusk "не найден Python 3.10 или новее. Поставьте его с https://www.python.org/downloads/ и запустите скрипт снова."
    }
    $exe = $sistemnyj[0]
    $dop = @($sistemnyj | Select-Object -Skip 1)
    & $exe @dop -m venv .venv
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $python)) { Stop-Zapusk "окружение .venv не создалось." }
    Write-Host "   Окружение создано: .venv"
}
& cmd.exe /d /c ".venv\Scripts\python.exe -m pip --version >nul 2>&1"
if ($LASTEXITCODE -ne 0) { Stop-Zapusk "окружение .venv неполное (нет pip) - удалите папку .venv и запустите снова." }

# 2. Зависимости (метка - хэш requirements.txt в .venv\requirements.sha256: тот же файл - повторно не ставятся)
$metka = Join-Path $PSScriptRoot ".venv\requirements.sha256"
$hash = (Get-FileHash requirements.txt -Algorithm SHA256).Hash
$stoyalo = if (Test-Path $metka) { (Get-Content $metka -Raw).Trim() } else { "" }
if ($stoyalo -eq $hash) {
    Write-Host "2. Зависимости уже стоят (requirements.txt не менялся)."
} else {
    Write-Host "2. Ставлю зависимости из requirements.txt (первый раз - минута-другая)..."
    & $python -m pip install --disable-pip-version-check -q -r requirements.txt
    if ($LASTEXITCODE -ne 0) { Stop-Zapusk "зависимости не поставились (вывод pip - выше)." }
    Set-Content -Path $metka -Value $hash -Encoding ascii
    Write-Host "   Зависимости поставлены."
}

# 3. Настройки .env (готовый не перезаписывается)
if (Test-Path ".env") {
    Write-Host "3. Файл настроек .env уже есть - не трогаю."
} elseif (Test-Path ".env.example") {
    Copy-Item ".env.example" ".env"
    Write-Host "3. Создал .env из образца .env.example (учебные пароли ролей; для сервера впишите свои)."
} else {
    Stop-Zapusk "нет ни .env, ни образца .env.example."
}

# 4. Демо-база Test Clinic (нет базы - собирается из набора demo\nabor-test-clinic.json)
if (-not $env:KABINET_BAZA) { $env:KABINET_BAZA = "data\kabinet-demo-test.db" }
if (Test-Path $env:KABINET_BAZA) {
    Write-Host "4. База $($env:KABINET_BAZA) уже есть."
} else {
    Write-Host "4. Базы $($env:KABINET_BAZA) нет - собираю демо-базу Test Clinic..."
    & $python scripts\sobrat_demo_test_clinic.py --baza $env:KABINET_BAZA
    if ($LASTEXITCODE -ne 0) { Stop-Zapusk "демо-база не собралась (вывод - выше)." }
    Write-Host "   База собрана."
}

# 5. Сервер (при старте импорт файлов разбора клиники; повторный запуск дублей не создаёт)
Write-Host "5. Запускаю сервер: http://127.0.0.1:8010  (остановить - Ctrl+C)"
& $python -m uvicorn kabinet.app:app --host 127.0.0.1 --port 8010
