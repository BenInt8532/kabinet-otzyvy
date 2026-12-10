"""«Все отзывы» управляющего: под закрытым отзывом - кто ответил и когда, «Ответ на площадке <дата>» или «Закрыто без
ответа: <причина>» (marshruty_spisok.o_zakrytii, макрос o_zakrytii в _metki.html). У администратора строки не меняются."""
from __future__ import annotations

import html
import json
import re
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import obshchee, otvety_ploshchadki

SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)


@pytest.fixture
def klient(okruzhenie, monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)
    pusto = okruzhenie["papka"] / "pusto.jsonl"
    pusto.write_text("", encoding="utf-8")
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    for k in konfig:
        k["istochnik"] = str(pusto)
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    from kabinet.app import app
    with TestClient(app, follow_redirects=False) as c:
        yield c


def zakryt(baza, kogda: str, **polya) -> int:
    return dobavit_zadachu(baza, status="otvechena", opublikovano_kogda=kogda, zakryto=kogda, data=kogda[:10], **polya)


def stroka_otzyva(t: str, otzyv_id: int) -> str:
    """Видимый текст строки отзыва (ссылка <a ... href="/otzyv/N">...</a>)."""
    najdeno = re.search(rf'<a class="stroka stroka-upr[^"]*" href="/otzyv/{otzyv_id}">(.*?)</a>', t, re.S)
    assert najdeno, otzyv_id
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", najdeno.group(1))).split())


@pytest.fixture
def otzyvy(okruzhenie):
    baza = okruzhenie["baza"]
    return {
        "admin": zakryt(baza, "2026-12-08T10:15:00+05:00", tekst="Ответил АДМИН", zakryl="администратор"),
        "upr": zakryt(baza, "2026-12-09T11:30:00+05:00", tekst="Ответил УПРАВ", zakryl="управляющий",
                      komu="upravlyayushchij"),
        "ne_pro_nas": zakryt(baza, "2026-12-07T09:05:00+05:00", tekst="Не про нас", put="не про нас", otvet="",
                             zakryl=obshchee.ZAKRYL_NE_NUZHEN),
        "kommentarij": zakryt(baza, "2026-12-06T08:00:00+05:00", tekst="Комментарий", zakryl=obshchee.ZAKRYL_NE_NUZHEN),
        "ploshchadka": zakryt(baza, "2026-12-05T14:20:00+05:00", tekst="Ответ стоял", zakryl=otvety_ploshchadki.ZAKRYL,
                              pl_data="2026-12-05"),
        "otkryt": dobavit_zadachu(baza, tekst="Без ответа", data="2026-12-09"),
    }


def test_upravlyayushchij_vidit_kto_i_kogda(klient, otzyvy):
    assert vojti(klient, 1, "управляющий", PAROL_UPRAV).status_code == 303
    t = klient.get("/upravlyayushchij/vse?period=vse").text
    s = stroka_otzyva(t, otzyvy["admin"])
    assert "опубликовано 08.12 10:15" in s and "ответил: администратор" in s
    s = stroka_otzyva(t, otzyvy["upr"])
    assert "опубликовано 09.12 11:30" in s and "ответил: управляющий" in s
    s = stroka_otzyva(t, otzyvy["ne_pro_nas"])
    assert "Закрыто без ответа: отзыв не про клинику 07.12 09:05" in s
    assert s.count("Закрыто без ответа") == 1 and "ответил:" not in s
    assert "Закрыто без ответа: комментарий автора без вопроса" in stroka_otzyva(t, otzyvy["kommentarij"])
    s = stroka_otzyva(t, otzyvy["ploshchadka"])
    assert "Ответ на площадке 05.12.2026" in s and s.count("Ответ на площадке") == 1 and "ответил:" not in s
    s = stroka_otzyva(t, otzyvy["otkryt"])
    assert "опубликовано" not in s and "ответил" not in s and "Закрыто без ответа" not in s
    assert t.count('class="metka o-zakrytii"') == 7     # 2 + 2 у отвеченных, по одной у двух закрытых и площадки


def test_administrator_bez_izmenenij(klient, otzyvy):
    assert vojti(klient, 1, "администратор", PAROL_ADMIN).status_code == 303
    for adres in ("/otzyvy?period=vse", "/otzyvy?period=vse&moi=1"):
        t = klient.get(adres).text
        assert "o-zakrytii" not in t and "опубликовано " not in t and "ответил: " not in t, adres
    s = stroka_otzyva(klient.get("/otzyvy?period=vse&moi=1").text, otzyvy["admin"])
    assert "ответил 08.12 10:15" in s                     # прежняя метка «Только мои ответы»
