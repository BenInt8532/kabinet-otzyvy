"""Настройки кабинета: пути и секреты.

Источники для ключей KABINET_*, по порядку:
1. файл <корень проекта>/.env, если он есть (образец - .env.example);
2. переменные окружения - для ключей, которых нет в файле.
Из файла берутся только ключи KABINET_*. KABINET_BEZ_ENV_FAJLOV=1 - файл не читать (тесты).
Значения паролей и секрета нигде не печатаются и не пишутся в лог.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

KOREN = Path(__file__).resolve().parent.parent
FAJL_PROEKTA = KOREN / ".env"

PO_UMOLCHANIYU = {
    "KABINET_BAZA": "data/kabinet.db",
    "KABINET_KLINIKI": "kabinet/kliniki.json",
    "KABINET_TABLICA": "cepochka/tablicy/tablica-v5.json",     # та же таблица тем, что читает цепочка GigaChat
}


MIN_DLINA_PAROLYA = 10
# короткий список частых паролей (сравнение без учёта регистра); этого мало для защиты от перебора словарём -
# главное здесь длина и разнообразие знаков плюс ограничение попыток входа
CHASTYE_PAROLI = {"password", "qwerty", "admin", "kabinet", "администратор", "управляющий", "1234567890"}


def parol_nadezhnyj(parol: str) -> bool:
    """Не короче 10 знаков, минимум два вида знаков из трёх (буквы, цифры, прочие), не из списка частых."""
    if not parol or len(parol) < MIN_DLINA_PAROLYA:
        return False
    if parol.casefold() in CHASTYE_PAROLI:
        return False
    vidy = (any(c.isalpha() for c in parol),
            any(c.isdigit() for c in parol),
            any(not c.isalnum() for c in parol))
    return sum(vidy) >= 2


@dataclass(frozen=True)
class Nastrojki:
    koren: Path
    baza: Path
    kliniki: Path
    tablica: Path
    parol_admin: str          # пусто, если пароль не задан ИЛИ слишком простой (вход этой роли закрыт)
    parol_uprav: str
    sekret: str
    https: bool
    parol_admin_prostoj: bool = False   # задан, но не прошёл parol_nadezhnyj
    parol_uprav_prostoj: bool = False
    sekret_sluchajnyj: bool = False     # KABINET_SEKRET не задан - секрет сессии случайный на процесс

    def __repr__(self) -> str:  # секреты не попадают в лог и трассировку
        return (f"Nastrojki(baza={self.baza}, kliniki={self.kliniki}, tablica={self.tablica}, "
                f"parol_admin={'задан' if self.parol_admin else 'не задан'}, "
                f"parol_uprav={'задан' if self.parol_uprav else 'не задан'})")


def _prochitat_fajl(put: Path) -> dict[str, str]:
    """Читает строки КЛЮЧ=значение; берёт только KABINET_*; нет файла - пустой словарь."""
    if not put.is_file():
        return {}
    itog: dict[str, str] = {}
    for stroka in put.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        stroka = stroka.strip()
        if not stroka or stroka.startswith("#") or "=" not in stroka:
            continue
        klyuch, znachenie = stroka.split("=", 1)
        klyuch = klyuch.strip()
        if klyuch.lower().startswith("export "):
            klyuch = klyuch[7:].strip()
        if klyuch.startswith("KABINET_"):
            itog[klyuch] = znachenie.strip().strip('"').strip("'")
    return itog


def _znacheniya() -> dict[str, str]:
    """Собирает значения KABINET_*: файл .env проекта, затем окружение для недостающих ключей."""
    itog: dict[str, str] = {}
    if os.environ.get("KABINET_BEZ_ENV_FAJLOV") != "1":
        for k, v in _prochitat_fajl(FAJL_PROEKTA).items():
            if v:
                itog[k] = v
    for k, v in os.environ.items():
        if k.startswith("KABINET_") and v and k not in itog:
            itog[k] = v
    return itog


def _put(znachenie: str) -> Path:
    p = Path(znachenie)
    return p if p.is_absolute() else (KOREN / p)


def poluchit() -> Nastrojki:
    """Читается при каждом вызове, чтобы тесты могли подменять окружение."""
    z = _znacheniya()
    import secrets
    admin_syroj = z.get("KABINET_PAROL_ADMIN", "")
    uprav_syroj = z.get("KABINET_PAROL_UPRAV", "")
    admin_ok = parol_nadezhnyj(admin_syroj)
    uprav_ok = parol_nadezhnyj(uprav_syroj)
    sekret = z.get("KABINET_SEKRET", "")
    return Nastrojki(
        koren=KOREN,
        baza=_put(z.get("KABINET_BAZA", PO_UMOLCHANIYU["KABINET_BAZA"])),
        kliniki=_put(z.get("KABINET_KLINIKI", PO_UMOLCHANIYU["KABINET_KLINIKI"])),
        tablica=_put(z.get("KABINET_TABLICA", PO_UMOLCHANIYU["KABINET_TABLICA"])),
        parol_admin=admin_syroj if admin_ok else "",
        parol_uprav=uprav_syroj if uprav_ok else "",
        sekret=sekret or secrets.token_hex(32),
        https=z.get("KABINET_HTTPS") == "1",
        parol_admin_prostoj=bool(admin_syroj) and not admin_ok,
        parol_uprav_prostoj=bool(uprav_syroj) and not uprav_ok,
        sekret_sluchajnyj=not sekret,
    )


def _sostoyanie(parol: str, prostoj: bool) -> str:
    if prostoj:
        return "задан, но слишком простой"
    return "задан" if parol else "не задан"


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if "--proverka" not in argv:
        print("Использование: python -m kabinet.nastrojki --proverka")
        return 2
    n = poluchit()
    print("KABINET_PAROL_ADMIN:", _sostoyanie(n.parol_admin, n.parol_admin_prostoj))
    print("KABINET_PAROL_UPRAV:", _sostoyanie(n.parol_uprav, n.parol_uprav_prostoj))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
