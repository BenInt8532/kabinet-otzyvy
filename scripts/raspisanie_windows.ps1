# Ставит сбор новых отзывов в Планировщик заданий Windows: рабочие клиники в 6:00 и 13:00, демо - в 6:30 и 13:30 (как cron на сервере).
# Каждая задача запускает scripts\sbor_po_raspisaniyu.ps1 (он ставит GIGA_NO_SSL_VERIFY=1 и пишет журнал в data\sbor\).
# Запуск (права администратора не нужны; задачи - от текущего пользователя, идут, когда он вошёл в Windows):
#   только демо Test Clinic:
#     powershell -ExecutionPolicy Bypass -File scripts\raspisanie_windows.ps1
#   демо + рабочие клиники (коды из kabinet\kliniki.json через запятую, база - KABINET_BAZA или data\kabinet.db):
#     powershell -ExecutionPolicy Bypass -File scripts\raspisanie_windows.ps1 -Kliniki kod1,kod2
#   только рабочие клиники: добавить -BezDemo
# Посмотреть: Планировщик заданий -> папка «kabinet-otzyvy». Убрать задачу:
#   Unregister-ScheduledTask -TaskPath "\kabinet-otzyvy\" -TaskName "sbor-demo" -Confirm:$false
# Перед первым запуском: zapusk.ps1 (окружение .venv), ключ GIGACHAT_AUTH_KEY в .env, для демо - список
# demo\kliniki-istochniki.json (образец - demo\kliniki-istochniki.example.json). Пакеты сбора (playwright и браузер
# Chromium) этот скрипт ставит сам, если их нет.
param(
    [string]$Kliniki = "",
    [switch]$BezDemo,
    [string]$DemoBaza = "data\kabinet-demo-test.db",
    [string[]]$Vremya = @("06:00", "13:00"),
    [string[]]$VremyaDemo = @("06:30", "13:30")   # демо на полчаса позже - не одновременно с рабочими
)
$ErrorActionPreference = "Stop"
$koren = Split-Path $PSScriptRoot -Parent
Set-Location $koren
$python = Join-Path $koren ".venv\Scripts\python.exe"
$progon = Join-Path $koren "scripts\sbor_po_raspisaniyu.ps1"

if (-not (Test-Path $python)) { Write-Host "ОШИБКА: нет окружения .venv - сначала запустите zapusk.ps1"; exit 1 }
if ($BezDemo -and -not $Kliniki) { Write-Host "ОШИБКА: -BezDemo без -Kliniki - ставить нечего"; exit 1 }

# 1. Пакеты сбора: playwright + Chromium (kabinet\sbor\requirements-sbor.txt)
Write-Host "1. Проверяю пакеты сбора (playwright)..."
& $python -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('playwright') else 1)"
if ($LASTEXITCODE -ne 0) {
    Write-Host "   playwright нет - ставлю kabinet\sbor\requirements-sbor.txt..."
    & $python -m pip install --disable-pip-version-check -q -r kabinet\sbor\requirements-sbor.txt
    if ($LASTEXITCODE -ne 0) { Write-Host "ОШИБКА: пакеты сбора не поставились"; exit 1 }
}
Write-Host "   Ставлю или проверяю браузер Chromium для playwright..."
& $python -m playwright install chromium
if ($LASTEXITCODE -ne 0) { Write-Host "ОШИБКА: Chromium не поставился"; exit 1 }

# 2. Задачи
$nastrojki = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 6)

function Register-Sbor([string]$imya, [string]$opisanie, [string]$argumenty, [string[]]$vremya) {
    $triggery = @($vremya | ForEach-Object { New-ScheduledTaskTrigger -Daily -At $_ })
    $dejstvie = New-ScheduledTaskAction -Execute "powershell.exe" -WorkingDirectory $koren `
        -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$progon`" $argumenty"
    Register-ScheduledTask -TaskPath "\kabinet-otzyvy\" -TaskName $imya -Description $opisanie -Action $dejstvie `
        -Trigger $triggery -Settings $nastrojki -Force | Out-Null
    Write-Host "   Задача \kabinet-otzyvy\$imya - каждый день в $($vremya -join ' и '); журнал data\sbor\raspisanie-$imya.log"
}

Write-Host "2. Ставлю задачи в Планировщик заданий..."
if (-not $BezDemo) {
    if (-not (Test-Path "demo\kliniki-istochniki.json")) {
        Write-Host "   ВНИМАНИЕ: нет demo\kliniki-istochniki.json - сбор демо будет пропускать Test Clinic, пока файла нет (образец - demo\kliniki-istochniki.example.json)."
    }
    Register-Sbor "sbor-demo" "Сбор новых отзывов демо Test Clinic в $DemoBaza" "-Kliniki test-clinic -Baza $DemoBaza -Imya sbor-demo" $VremyaDemo
}
if ($Kliniki) {
    Register-Sbor "sbor-rabochie" "Сбор новых отзывов клиник $Kliniki" "-Kliniki $Kliniki -Imya sbor-rabochie" $Vremya
}
Write-Host "Готово. Проверить сразу: Start-ScheduledTask -TaskPath `"\kabinet-otzyvy\`" -TaskName `"sbor-demo`""
