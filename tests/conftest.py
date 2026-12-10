"""Общие фикстуры тестов кабинета (контракт для планов 02 и 03).

okruzhenie - временная БД и конфиг двух клиник (A: id 1 «Клиника А», B: id 2 «Клиника Б»),
подставные пароли, файлы .env отключены.
klient - TestClient в контексте (при входе в контекст запускается lifespan -> импорт).
vojti(klient, klinika_id, login, parol) -> ответ POST /vhod.
dobavit_zadachu(baza, **polya) -> otzyv_id.
"""
from __future__ import annotations

import json
import os
import sqlite3

os.environ["KABINET_DEMO_NABOR"] = ""   # общий демо-набор в тестах не подмешивается (счёт строк тестов — без него)
os.environ["KABINET_SUT_PAPKA"] = ""    # файлы короткой сути (вне репозитория) в тестах не читаются
os.environ["KABINET_BEZ_IMEN"] = "1"    # исходные таблицы сбора с именами авторов в тестах не читаются (кроме test_avtory)
os.environ["KABINET_DEMO_CSV"] = ""
import uuid
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kabinet import baza as modul_bazy
from kabinet import obshchee

DANNYE = Path(__file__).resolve().parent / "dannye"
PAROL_ADMIN = "Proverka-Admin-2026!"
PAROL_UPRAV = "Proverka-Uprav-2026!"


@pytest.fixture(autouse=True)
def bez_gigachat_pohvaly(monkeypatch):
    """Узел тем похвалы в тестах GigaChat не вызывает - вызов по умолчанию падает; тесты подставляют заглушку chat
    (pohvala.razmetit_novye(conn, chat=...) или sbor_novyh.sobrat(chat_pohvaly=...))."""
    from kabinet import pohvala

    def nelzya(*_a, **_k):
        raise AssertionError("GigaChat в тестах не вызывается: передайте заглушку chat")
    monkeypatch.setattr(pohvala, "_chat_gigachat", nelzya)


@pytest.fixture
def okruzhenie(tmp_path, monkeypatch):
    kliniki = tmp_path / "kliniki.json"
    kliniki.write_text(json.dumps([
        {"kod": "a", "nazvanie": "Клиника А", "gorod": "Алматы", "ploshchadka": "2ГИС",
         "url_otzyvov": "https://example.test/a", "podpis": "Команда клиники «Клиника А»",
         "podklyuchena": "2026-11-25", "istochnik": str(DANNYE / "klinika-a.jsonl"), "primechanie": ""},
        {"kod": "b", "nazvanie": "Клиника Б", "gorod": "Уральск", "ploshchadka": "2ГИС",
         "url_otzyvov": "https://example.test/b", "podpis": "Команда клиники «Клиника Б»",
         "podklyuchena": "2026-11-25", "istochnik": str(DANNYE / "klinika-b.jsonl"), "primechanie": ""},
    ], ensure_ascii=False), encoding="utf-8")
    baza = tmp_path / "test.db"
    monkeypatch.setenv("KABINET_BEZ_ENV_FAJLOV", "1")
    monkeypatch.setenv("KABINET_PAROL_ADMIN", PAROL_ADMIN)
    monkeypatch.setenv("KABINET_PAROL_UPRAV", PAROL_UPRAV)
    monkeypatch.setenv("KABINET_SEKRET", "testovyj-sekret-ne-dlya-raboty")
    monkeypatch.setenv("KABINET_BAZA", str(baza))
    monkeypatch.setenv("KABINET_TABLICA", str(DANNYE / "tablica-mini.json"))
    monkeypatch.setenv("KABINET_KLINIKI", str(kliniki))
    monkeypatch.setenv("KABINET_SBOR_VYHOD", str(tmp_path / "cepochka-vyhod"))   # результаты цепочки модуля не читаются
    monkeypatch.delenv("KABINET_HTTPS", raising=False)
    return {"baza": baza, "kliniki": kliniki, "papka": tmp_path,
            "parol_admin": PAROL_ADMIN, "parol_uprav": PAROL_UPRAV}


@pytest.fixture
def klient(okruzhenie):
    from kabinet.app import app
    with TestClient(app, follow_redirects=False) as c:
        yield c


STARYE_LOGINY = {"администратор": "admin", "управляющий": "uprav"}   # тесты писались с русскими логинами; теперь логины admin / uprav


def vojti(klient, klinika_id, login, parol):
    return klient.post("/vhod", data={"klinika_id": str(klinika_id), "login": STARYE_LOGINY.get(login, login), "parol": parol})


def _stolbcy(conn, tablica):
    return {r[1] for r in conn.execute(f"PRAGMA table_info({tablica})")}   # имя таблицы - константа из кода


def dobavit_zadachu(baza, **polya) -> int:
    """Вставляет otzyvy + razbor + otvety + zadachi одной транзакцией и возвращает otzyv_id.

    Любое поле любой из четырёх таблиц переопределяется по имени колонки; поле с одинаковым именем
    в нескольких таблицах (komu, sozdano, klinika_id) пишется во все.
    """
    seychas = obshchee.seychas()
    umolchaniya = {
        # otzyvy
        "klinika_id": 1, "klyuch": uuid.uuid4().hex, "ploshchadka": "2ГИС", "data": seychas.date().isoformat(),
        "zvezd": 2, "tekst": "Тестовый отзыв", "novyj": 1, "sozdano": seychas.isoformat(timespec="seconds"),
        # razbor
        "put": "плохой", "komu": "administrator", "srok_tekst": "", "temy": "[]", "temy_nazvaniya": "[]",
        "zona": "", "opasnyj": "[]", "ushel": 0, "predlozhenie": 0, "ne_pro_nas": 0, "yazyk": "russkij",
        "pomoshch_seychas": 0, "prosit_svyaz": 0, "ne_razobran": 0, "pometki": "[]", "podskazka": "",
        "sut_drugoe": "", "zadacha_tekst": "", "zadacha_obratilsya": "", "syroe": "{}",
        # otvety
        "obrazec": "", "chernovik": "", "posle_redaktora": "", "otvet": "Тестовый черновик",
        "narusheniya": "[]", "ubrano": "[]",
        # zadachi
        "staryj": 0, "status": "otkryta",
    }
    vse = {**umolchaniya, **polya}
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        modul_bazy.sozdat_shemu(conn)
        izvestnye = set()
        for t in ("otzyvy", "razbor", "otvety", "zadachi"):
            izvestnye |= _stolbcy(conn, t)
        neizvestnye = set(polya) - izvestnye
        if neizvestnye:
            raise ValueError(f"нет таких колонок: {sorted(neizvestnye)}")
        conn.execute("PRAGMA foreign_keys=ON")

        def vstavit(tablica, dop):
            znacheniya = {k: v for k, v in vse.items() if k in _stolbcy(conn, tablica)}
            znacheniya.update(dop)
            if tablica != "otzyvy":   # id у остальных таблиц свой (zadachi.id) - общий id только у otzyvy
                znacheniya.pop("id", None)
            kolonki = ", ".join(znacheniya)
            mesta = ", ".join("?" for _ in znacheniya)
            return conn.execute(f"INSERT INTO {tablica} ({kolonki}) VALUES ({mesta})", tuple(znacheniya.values()))

        otzyv_id = vstavit("otzyvy", {}).lastrowid
        for t in ("razbor", "otvety", "zadachi"):
            vstavit(t, {"otzyv_id": otzyv_id})
    return otzyv_id
