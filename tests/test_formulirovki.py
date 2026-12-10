"""Формулировки экранов: то, что не проверено в тестах прежних экранов.

«Без ответа» - один смысл с графиком; короткий опубликованный ответ - в части «Идёт разбор», с меткой; «Нужна срочная
помощь» в «Ответить» управляющего помечена «У администратора», подпись-разбивка; «не жалоба» / «не про нас»: серая метка
в карточке и раздел «Прочие» в «Все задачи»;
«Отвеченные»: закрытый «Сделано» без ответа - «закрыт без ответа».
"""
from __future__ import annotations

import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import razdel, stroki_ids, svedeniya
from kabinet import obshchee, svodka

SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)
OPUB = dict(status="otvechena", opublikovano_kogda="2026-12-09T10:00:00+05:00", zakryto="2026-12-09T10:00:00+05:00",
            zakryl="администратор")


@pytest.fixture
def kl(okruzhenie, monkeypatch):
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


def upr(kl):
    assert vojti(kl, 1, "управляющий", PAROL_UPRAV).status_code == 303


def adm(kl):
    assert vojti(kl, 1, "администратор", PAROL_ADMIN).status_code == 303


def chast(t: str, kod: str) -> str:
    i = t.index(f'id="chast-{kod}"')
    j = t.find('id="chast-', i + 5)
    return t[i:j if j > 0 else len(t)]


@pytest.mark.parametrize("rol", ["upr", "adm"])
def test_09_bez_otveta_odin_smysl(kl, okruzhenie, rol):
    baza = okruzhenie["baza"]
    korotkij = dobavit_zadachu(baza, tekst="КОРОТКИЙ опубликован", data="2026-12-08", status="korotkij_opublikovan",
                               korotkij_opublikovan_kogda="2026-12-08T12:00:00+05:00")
    otkrytyj = dobavit_zadachu(baza, tekst="ОТКРЫТЫЙ без ответа", data="2026-12-08")
    (upr if rol == "upr" else adm)(kl)
    t = kl.get("/upravlyayushchij/vse" if rol == "upr" else "/otzyvy").text
    otv, idet, bez = chast(t, "otvechennye"), chast(t, "idet-razbor"), chast(t, "bez-otveta")
    # отзыв с опубликованным коротким ответом - в третьей части «Идёт разбор»
    assert f'href="/otzyv/{korotkij}"' in idet
    assert f'href="/otzyv/{korotkij}"' not in bez and f'href="/otzyv/{korotkij}"' not in otv
    assert f'href="/otzyv/{otkrytyj}"' in bez
    assert "Ждёт полного ответа (1)" in idet and 's1-ser">Ждёт полного ответа</span>' in idet      # одно название
    assert t.index('id="chast-bez-otveta"') < t.index('id="chast-idet-razbor"') < t.index('id="chast-otvechennye"')
    # то же правило, что у графика «Отзывы по неделям» (svodka.otvechen / svodka.idet_razbor)
    assert svodka.idet_razbor({"status": "korotkij_opublikovan"}) and not svodka.otvechen({"status": "korotkij_opublikovan"})
    assert svodka.otvechen({"status": "otvechena"}) and not svodka.otvechen({"status": "otkryta"})


def test_12_pomoshch_u_administratora_i_razbivka(kl, okruzhenie):
    baza = okruzhenie["baza"]
    pom = dobavit_zadachu(baza, tekst="ПОМОЩЬ сейчас", pomoshch_seychas=1, srok="2026-12-10T23:59:59+05:00",
                          data="2026-12-10")
    opas = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="ОПАСНЫЙ свой", opasnyj='["ugroza"]', kopiya_upr='["opasnyj"]',
                           data="2026-12-09")
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    o = razdel(t, "otvetit")
    # срочный у администратора - не в «Ответить», а строкой для сведения (с пометкой «У администратора» в списке)
    assert stroki_ids(t, "otvetit") == [opas]
    assert '<p class="podpis-mut razbivka">опасных: 1</p>' in o
    sv = svedeniya(t, "srochnye-u-admina")
    assert ">Нужна срочная помощь у администратора: 1</summary>" in sv          # без скобки
    nachalo = sv.index(f'href="/otzyv/{pom}"')
    assert "У администратора" in sv[nachalo:sv.index("</a>", nachalo)]
    nachalo = o.index(f'href="/otzyv/{opas}"')
    assert "У администратора" not in o[nachalo:o.index("</a>", nachalo)]


def test_20_prochie_ne_plohie(kl, okruzhenie):
    baza = okruzhenie["baza"]
    ne_zhaloba = dobavit_zadachu(baza, tekst="НЕ ЖАЛОБА", put="не жалоба")
    ne_pro_nas = dobavit_zadachu(baza, tekst="НЕ ПРО НАС", put="не про нас", ne_pro_nas=1)
    plohoj = dobavit_zadachu(baza, tekst="ПЛОХОЙ")
    adm(kl)
    k = kl.get(f"/otzyv/{ne_zhaloba}").text
    assert "Плохой отзыв" not in k and '<span class="prio s1-ser metka-prochij">Не жалоба</span>' in k
    assert '<span class="prio s1-ser metka-prochij">Не про нас</span>' in kl.get(f"/otzyv/{ne_pro_nas}").text
    assert "Плохой отзыв" in kl.get(f"/otzyv/{plohoj}").text
    t = kl.get("/spisok/vse").text
    assert stroki_ids(t, "plohie") == [plohoj]
    assert set(stroki_ids(t, "prochie")) == {ne_zhaloba, ne_pro_nas}
    assert "Сверху — что делать первым." in t and "Просмотр не добавляет" not in t


def test_21_zakryt_bez_otveta(kl, okruzhenie):
    baza = okruzhenie["baza"]
    bez = dobavit_zadachu(baza, tekst="НЕ ПРО НАС закрыт", put="не про нас", ne_pro_nas=1, otvet="", **OPUB)
    s_otvetom = dobavit_zadachu(baza, tekst="С ОТВЕТОМ", **OPUB)
    upr(kl)      # отдельной страницы «Отвеченные» нет ни у одной роли: «Все отзывы» управляющего и карточка
    assert kl.get("/otvechennye").headers["location"] == "/upravlyayushchij/vse"
    t = kl.get("/upravlyayushchij/vse?period=vse").text
    otv = t[t.index('id="chast-otvechennye"'):t.index('id="chast-zakryto-bez-otveta"')]    # закрыл администратор - «Отвеченные»
    assert f'href="/otzyv/{bez}"' in otv and f'href="/otzyv/{s_otvetom}"' in otv
