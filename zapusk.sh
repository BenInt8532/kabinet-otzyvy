#!/usr/bin/env bash
# Запуск кабинета «Отзывы» на Linux-сервере - то же, что zapusk.ps1 на Windows. Всё ставит сам:
#   1. окружение Python .venv (если его нет);
#   2. зависимости из requirements.txt (заново - только когда файл поменялся);
#   3. файл настроек .env из образца .env.example (если .env нет; готовый .env не трогается);
#   4. демо-база data/kabinet-demo-test.db (если её нет; другая база - переменная KABINET_BAZA);
#   5. сервер на http://127.0.0.1:8010 (наружу - через nginx или другой прокси).
# Запуск:  bash zapusk.sh      Остановить: Ctrl+C.
# Нужен Python 3.10 или новее с модулем venv (Debian/Ubuntu: sudo apt install python3 python3-venv).
# Пароли ролей (KABINET_PAROL_ADMIN / KABINET_PAROL_UPRAV) и KABINET_SEKRET - в .env: на сервере впишите свои.
set -euo pipefail
cd "$(dirname "$0")"

stop_zapusk() { echo "ОШИБКА: $1" >&2; exit 1; }

PY=.venv/bin/python

# 1. Окружение .venv
if [ -x "$PY" ]; then
    echo "1. Окружение .venv уже есть."
else
    echo "1. Окружения .venv нет - создаю..."
    SISTEMNYJ=""
    for kandidat in python3 python; do
        if command -v "$kandidat" >/dev/null 2>&1 &&
           "$kandidat" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
            SISTEMNYJ="$kandidat"; break
        fi
    done
    [ -n "$SISTEMNYJ" ] || stop_zapusk "не найден Python 3.10 или новее (sudo apt install python3 python3-venv)."
    "$SISTEMNYJ" -m venv .venv || stop_zapusk "окружение .venv не создалось (Debian/Ubuntu: sudo apt install python3-venv), удалите папку .venv и запустите снова."
    echo "   Окружение создано: .venv"
fi
"$PY" -m pip --version >/dev/null 2>&1 || stop_zapusk "окружение .venv неполное (нет pip) - удалите папку .venv и запустите снова."

# 2. Зависимости (метка - хэш requirements.txt в .venv/requirements.sha256: тот же файл - повторно не ставятся)
METKA=.venv/requirements.sha256
HASH=$("$PY" -c 'import hashlib; print(hashlib.sha256(open("requirements.txt", "rb").read()).hexdigest().upper())')
if [ -f "$METKA" ] && [ "$(tr -d '[:space:]' < "$METKA")" = "$HASH" ]; then
    echo "2. Зависимости уже стоят (requirements.txt не менялся)."
else
    echo "2. Ставлю зависимости из requirements.txt (первый раз - минута-другая)..."
    "$PY" -m pip install --disable-pip-version-check -q -r requirements.txt || stop_zapusk "зависимости не поставились (вывод pip - выше)."
    echo "$HASH" > "$METKA"
    echo "   Зависимости поставлены."
fi

# 3. Настройки .env (готовый не перезаписывается)
if [ -f .env ]; then
    echo "3. Файл настроек .env уже есть - не трогаю."
elif [ -f .env.example ]; then
    cp .env.example .env
    chmod 600 .env
    echo "3. Создал .env из образца .env.example (учебные пароли ролей; на сервере впишите свои)."
else
    stop_zapusk "нет ни .env, ни образца .env.example."
fi

# 4. Демо-база Test Clinic (нет базы - собирается из набора demo/nabor-test-clinic.json)
export KABINET_BAZA="${KABINET_BAZA:-data/kabinet-demo-test.db}"
if [ -f "$KABINET_BAZA" ]; then
    echo "4. База $KABINET_BAZA уже есть."
else
    echo "4. Базы $KABINET_BAZA нет - собираю демо-базу Test Clinic..."
    "$PY" scripts/sobrat_demo_test_clinic.py --baza "$KABINET_BAZA" || stop_zapusk "демо-база не собралась (вывод - выше)."
    echo "   База собрана."
fi

# 5. Сервер (при старте импорт файлов разбора клиники; повторный запуск дублей не создаёт)
echo "5. Запускаю сервер: http://127.0.0.1:8010  (остановить - Ctrl+C)"
exec "$PY" -m uvicorn kabinet.app:app --host 127.0.0.1 --port 8010
