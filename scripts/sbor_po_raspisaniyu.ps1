# Один прогон сбора новых отзывов - его запускает Планировщик заданий Windows (задачи ставит scripts\raspisanie_windows.ps1).
# Можно запустить и руками, проверить:
#   powershell -ExecutionPolicy Bypass -File scripts\sbor_po_raspisaniyu.ps1 -Kliniki test-clinic -Baza data\kabinet-demo-test.db -Imya demo
# -Kliniki  коды клиник из kabinet\kliniki.json через запятую (пусто - все клиники файла);
# -Baza     база (пусто - KABINET_BAZA из окружения или data\kabinet.db);
# -Imya     имя журнала: data\sbor\raspisanie-<Imya>.log (вывод сборщика дописывается в конец).
# GIGA_NO_SSL_VERIFY=1 - как во всех прогонах цепочки: Python не знает сертификат НУЦ Минцифры у GigaChat
# (cepochka\gigachat_api.py). Переменная ставится здесь, а не в .env: .env её не передаёт - кабинет берёт из .env
# только KABINET_*, клиент GigaChat - только ключ, а проверку SSL читает из окружения процесса.
param(
    [string]$Kliniki = "",
    [string]$Baza = "",
    [string]$Imya = "sbor"
)
$ErrorActionPreference = "Stop"
$koren = Split-Path $PSScriptRoot -Parent
Set-Location $koren

$python = ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { Write-Host "ОШИБКА: нет окружения .venv - сначала запустите zapusk.ps1"; exit 1 }

$argumenty = @("-m", "kabinet.sbor_novyh")
foreach ($kod in ($Kliniki -split "," | ForEach-Object { $_.Trim() } | Where-Object { $_ })) {
    $argumenty += @("--klinika", $kod)
}
if ($Baza) { $argumenty += @("--baza", $Baza) }
# строка уходит в cmd без кавычек - пробелы и кавычки в значениях не допускаются
foreach ($a in $argumenty + @($Imya)) {
    if ($a -match '[\s"&|<>^%]') { Write-Host "ОШИБКА: недопустимый знак в «$a» (пробел, кавычка или знак cmd)"; exit 1 }
}

if (-not $env:GIGA_NO_SSL_VERIFY) { $env:GIGA_NO_SSL_VERIFY = "1" }
$env:PYTHONIOENCODING = "utf-8"
New-Item -ItemType Directory -Force "data\sbor" | Out-Null
$zhurnal = "data\sbor\raspisanie-$Imya.log"
Add-Content -Path $zhurnal -Encoding utf8 -Value ("`r`n===== {0}  python {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), ($argumenty -join " "))

# через cmd - чтобы stdout и stderr сборщика легли в журнал вместе и без обёрток ошибок PowerShell 5.1
cmd.exe /d /c "$python $($argumenty -join ' ') >> $zhurnal 2>&1"
$kod_vyhoda = $LASTEXITCODE
Add-Content -Path $zhurnal -Encoding utf8 -Value ("===== конец {0}, код выхода {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $kod_vyhoda)
exit $kod_vyhoda
