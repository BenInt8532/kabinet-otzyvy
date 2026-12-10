"""Вход и выход, ограничение попыток (экран управляющего - в marshruty_upravlyayushchij)."""
from __future__ import annotations

import hmac
import ipaddress
import re
import threading
from datetime import datetime, timedelta

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from . import nastrojki, obshchee
from .obshchee import shablony, soedinenie

router = APIRouter()

LOGINY = {"admin": "administrator", "uprav": "upravlyayushchij"}   # логины латиницей: admin и uprav
# демо Test Clinic: на входе роль выбирается из списка;
# значение - тот же логин (admin / uprav), проверка пароля и счёт попыток прежние
ROLI_VHODA = (("admin", "Администратор"), ("uprav", "Управляющий"))
STARTOVAYA = {"administrator": "/spisok", "upravlyayushchij": "/upravlyayushchij"}
TEKST_OSHIBKI = "Неверная роль или пароль"
TEKST_MNOGO_POPYTOK = "Слишком много попыток. Подождите 15 минут."
TEKST_ZAKRYT = "Вход временно недоступен"

MAKS_NEUDACH = 5
OKNO_POPYTOK = timedelta(minutes=15)
MAKS_KLYUCHEJ = 10_000                      # S-3: больше адресов в счётчике не держим - вытесняются самые давние
PERIOD_CHISTKI = timedelta(minutes=1)       # S-3: устаревшие ключи выбрасываются не чаще раза в минуту

# Неудачные попытки в памяти процесса: (путь к базе, адрес посетителя) -> моменты попыток.
# - счёт по адресу независимо от клиники (общий пароль роли подходил бы к любой клинике: 5 попыток × число клиник);
#   IPv6 - по сети /64 (у одного посетителя их обычно целая подсеть). Попытка занимает место в счётчике ДО проверки
#   пароля, под одним замком с проверкой лимита: пачка одновременных запросов не проходит больше MAKS_NEUDACH.
# - клиника в ключ не входит, поэтому несуществующие номера клиник счётчик не засоряют; размер ограничен
#   MAKS_KLYUCHEJ; полный проход по словарю - не на каждом запросе, а раз в PERIOD_CHISTKI.
# Путь к базе в ключе - у одного сервера он один, а в тестах у каждого теста своя база, и счётчики не мешают друг другу.
# После перезапуска сервера счётчик обнуляется. Адрес - request.client.host: за nginx его даёт uvicorn
# (--proxy-headers --forwarded-allow-ips=127.0.0.1), подделать заголовком нельзя.
# У каждой попытки помечена роль (логин формы): успешный вход снимает только попытки своей роли.
_neudachi: dict[tuple[str, str], list[tuple[datetime, str]]] = {}
_zamok = threading.Lock()
_poslednyaya_chistka: datetime | None = None
_predupredili = False


def _kliniki():
    with soedinenie() as conn:
        return [dict(r) for r in conn.execute("SELECT id, nazvanie, gorod FROM kliniki ORDER BY id")]


def _nomer(s: str) -> int | None:
    """Номер клиники из формы: только цифры 0-9, до 9 знаков («²» и огромные числа давали бы ошибку 500)."""
    s = s.strip()
    return int(s) if re.fullmatch(r"[0-9]{1,9}", s) else None


def adres_dlya_scheta(host: str | None) -> str:
    """Адрес посетителя для счётчика попыток: IPv4 - как есть, IPv6 - сеть /64 (S-2), не адрес - строкой как есть."""
    if not host:
        return "?"
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host
    if ip.version == 4:
        return str(ip)
    if ip.ipv4_mapped is not None:                  # ::ffff:a.b.c.d - это IPv4-адрес
        return str(ip.ipv4_mapped)
    return str(ipaddress.ip_network(f"{ip}/64", strict=False))


def _klyuch(request: Request, n) -> tuple[str, str]:
    """Ключ счётчика: (база, адрес). Клиники в ключе нет (S-2, S-3)."""
    return (str(n.baza), adres_dlya_scheta(request.client.host if request.client else None))


def _pochistit(seychas: datetime) -> bool:
    """Под замком: раз в PERIOD_CHISTKI выбрасывает ключи без свежих попыток; при переполнении - самые давние,
    но не заблокированные (иначе заполнением словаря чужими адресами можно снять свою блокировку).
    Возвращает False, если места для нового ключа нет (все ключи заблокированы)."""
    global _poslednyaya_chistka
    if (_poslednyaya_chistka is None or seychas - _poslednyaya_chistka >= PERIOD_CHISTKI
            or len(_neudachi) >= MAKS_KLYUCHEJ):
        _poslednyaya_chistka = seychas
        for k in [k for k, spisok in _neudachi.items() if not spisok or seychas - spisok[-1][0] >= OKNO_POPYTOK]:
            del _neudachi[k]
    if len(_neudachi) >= MAKS_KLYUCHEJ:
        lishnie = len(_neudachi) - MAKS_KLYUCHEJ + 1
        mozhno = [k for k in _neudachi if sum(1 for t, _ in _neudachi[k] if seychas - t < OKNO_POPYTOK) < MAKS_NEUDACH]
        for k in sorted(mozhno, key=lambda k: _neudachi[k][-1][0])[:lishnie]:
            del _neudachi[k]
    return len(_neudachi) < MAKS_KLYUCHEJ


def _zanyat_popytku(klyuch, seychas: datetime, rol: str = "") -> bool:
    """Проверка лимита и запись попытки - одной операцией под замком (без гонки между проверкой и записью).

    Попытки адреса считаются вместе для всех ролей; у каждой помечена роль (rol - логин формы), чтобы успешный
    вход снимал только попытки СВОЕЙ роли (удачный вход администратора не обнуляет перебор пароля
    управляющего). True - попытка разрешена и уже посчитана; False - лимит исчерпан, пароль проверять нельзя."""
    with _zamok:
        mesto = _pochistit(seychas)
        if klyuch not in _neudachi and not mesto:
            return False
        svezhie = [(t, r) for t, r in _neudachi.get(klyuch, []) if seychas - t < OKNO_POPYTOK]
        if len(svezhie) >= MAKS_NEUDACH:
            _neudachi[klyuch] = svezhie
            return False
        svezhie.append((seychas, rol))
        _neudachi[klyuch] = svezhie
        return True


def _ochistit_neudachi(klyuch, rol: str | None = None) -> None:
    """Снимает попытки адреса: rol None - все; иначе только попытки этой роли (успешный вход)."""
    with _zamok:
        if rol is None:
            _neudachi.pop(klyuch, None)
            return
        ostalos = [(t, r) for t, r in _neudachi.get(klyuch, []) if r != rol]
        if ostalos:
            _neudachi[klyuch] = ostalos
        else:
            _neudachi.pop(klyuch, None)


def _vhod_zakryt(n) -> bool:
    """Ни один пароль роли не задан (или оба слишком простые). Подробность - только в консоль сервера."""
    global _predupredili
    if n.parol_admin or n.parol_uprav:
        return False
    if not _predupredili:
        _predupredili = True
        print("[кабинет] вход закрыт: задайте KABINET_PAROL_ADMIN и KABINET_PAROL_UPRAV "
              f"(не короче {nastrojki.MIN_DLINA_PAROLYA} знаков, минимум два вида знаков, не из списка частых); "
              "проверка: python -m kabinet.nastrojki --proverka", flush=True)
    return True


def _stranica_vhoda(request: Request, oshibka: str = "", vybrana=None, login: str = "", status: int = 200, zakryt: bool = False):
    return shablony.TemplateResponse(
        request, "vhod.html",
        {"kliniki": [] if zakryt else _kliniki(), "oshibka": oshibka, "vybrana": vybrana, "login": login, "zakryt": zakryt,
         "roli": ROLI_VHODA},
        status_code=status)


@router.get("/")
def stranica_vhoda(request: Request):
    rol = request.session.get("rol")
    if request.session.get("klinika_id") and rol in STARTOVAYA:
        return RedirectResponse(STARTOVAYA[rol], status_code=303)
    if _vhod_zakryt(nastrojki.poluchit()):
        return _stranica_vhoda(request, TEKST_ZAKRYT, status=503, zakryt=True)
    return _stranica_vhoda(request)


@router.post("/vhod")
def vhod(request: Request, klinika_id: str = Form(""), login: str = Form(""), parol: str = Form("")):
    n = nastrojki.poluchit()
    if _vhod_zakryt(n):
        return _stranica_vhoda(request, TEKST_ZAKRYT, status=503, zakryt=True)
    seychas = obshchee.seychas()
    klyuch = _klyuch(request, n)
    vybrana = _nomer(klinika_id)
    rol = LOGINY.get(login.strip())   # регистр логина важен: Admin ≠ admin
    if not _zanyat_popytku(klyuch, seychas, rol or "?"):
        # пароль не проверяется вообще: даже верный пароль в этом окне не открывает вход
        return _stranica_vhoda(request, TEKST_MNOGO_POPYTOK, vybrana, login, status=429)
    ozhidaemyj = {"administrator": n.parol_admin, "upravlyayushchij": n.parol_uprav}.get(rol, "")
    klinika = None
    with soedinenie() as conn:
        if vybrana is not None:
            klinika = conn.execute("SELECT id, nazvanie FROM kliniki WHERE id = ?", (vybrana,)).fetchone()
        elif not klinika_id.strip():
            # клиника не передана (на экране входа её нет): вход возможен, только если клиника в базе одна
            vse = conn.execute("SELECT id, nazvanie FROM kliniki ORDER BY id LIMIT 2").fetchall()
            klinika = vse[0] if len(vse) == 1 else None
    # сравнение выполняется всегда (в том же объёме), чтобы по времени нельзя было отличить причины отказа
    parol_ok = hmac.compare_digest(parol.encode("utf-8"), (ozhidaemyj or "\x00").encode("utf-8"))
    if not (klinika and rol and ozhidaemyj and parol_ok):
        return _stranica_vhoda(request, TEKST_OSHIBKI, vybrana, login, status=401)    # попытка уже посчитана
    _ochistit_neudachi(klyuch, rol)       # только попытки этой роли
    request.session.clear()      # смена клиники и роли - только через новый вход
    request.session["klinika_id"] = klinika["id"]
    request.session["klinika_nazvanie"] = klinika["nazvanie"]
    request.session["rol"] = rol
    return RedirectResponse(STARTOVAYA[rol], status_code=303)


@router.post("/vyhod")
def vyhod(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)
