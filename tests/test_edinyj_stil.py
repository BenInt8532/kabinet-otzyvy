"""Единый стиль экранов администратора и управляющего - одни и те же классы у заголовков,
выпадающих блоков (число в шапке - в скобках «Название (N)», у вложенных списков - .podspisok), итоговых блоков (.blok),
строк отзывов (.stroka-upr), ссылок «назад» (.nazad) и сообщений (.soobshchenie). Проверяем общие классы в разметке и в
CSS; сам вид - глазами (браузер).
"""
from __future__ import annotations

import json
import re
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import nastrojki, obshchee

SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)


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


def nabor(baza) -> None:
    och = {"temy": '["ochered"]', "temy_nazvaniya": '["Очередь"]'}
    dobavit_zadachu(baza, tekst="Очередь НОВЫЙ", data="2026-12-09", srok="2026-12-11T23:59:59+05:00", **och)
    dobavit_zadachu(baza, tekst="Очередь УШЁЛ", data="2026-12-08", ushel=1, **och)
    dobavit_zadachu(baza, tekst="Кулер", put="хороший", zvezd=5, data="2026-12-07", predlozhenie=1,
                    syroe='{"razbor": {"predlozhenie_sut": "Кулер"}, "kto": []}')
    dobavit_zadachu(baza, tekst="Ответили ОТВ", data="2026-12-05", status="otvechena",
                    opublikovano_kogda="2026-12-06T10:00:00+05:00", zakryto="2026-12-06T10:00:00+05:00", **och)


def adm(kl):
    assert vojti(kl, 1, "администратор", PAROL_ADMIN).status_code == 303


def upr(kl):
    assert vojti(kl, 1, "управляющий", PAROL_UPRAV).status_code == 303


def shapki(t: str) -> list[str]:
    return re.findall(r"<summary[^>]*>.*?</summary>", t, re.S)


def test_01_chislo_v_shapke_odnim_vidom_u_obeih_rolej(kl, okruzhenie):
    nabor(okruzhenie["baza"])
    for vhod, adres in ((adm, "/spisok"), (adm, "/spisok/vse"), (upr, "/upravlyayushchij")):
        vhod(kl)
        t = kl.get(adres).text
        s_chislom = [s for s in shapki(t) if 'class="schet' in s]
        assert s_chislom, adres
        for s in s_chislom:                                       # число - только в скобках, плашки нет
            assert re.search(r'<span class="v-skobkah">\(<span class="schet s1-(?:hi|ser)">\d+[^<]*</span>\)</span>', s), (adres, s)
        assert not re.search(r'</span><span class="schet', t), adres
        kl.post("/vyhod")


def test_02_vlozhennye_spiski_odnim_klassom(kl, okruzhenie):
    nabor(okruzhenie["baza"])
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    vlozhennye = [s for s in shapki(t) if "spisok-zagolovok" not in s]
    # «Чего не хватает» (группа), «Ушли к другим» - у всех один класс
    assert len(vlozhennye) >= 2 and all(s.startswith('<summary class="podspisok">') for s in vlozhennye), vlozhennye
    css = (nastrojki.KOREN / "kabinet" / "static" / "upravlyayushchij.css").read_text(encoding="utf-8")
    assert "summary.podspisok {" in css
    for staroe in (".nehvatka .body details summary {", ".lyudi .chelovek summary {", ".razobrano summary {",
                   ".ushli-k-drugim summary {"):
        assert staroe not in css, staroe


def test_03_itogovyj_blok_odnim_vidom(kl, okruzhenie):
    nabor(okruzhenie["baza"])
    adm(kl)
    assert '<section class="blok za-nedelyu" id="za-nedelyu">' in kl.get("/spisok").text
    kl.post("/vyhod")
    upr(kl)
    assert '<section class="obzor blok" id="obzor">' in kl.get("/upravlyayushchij").text
    css = (nastrojki.KOREN / "kabinet" / "static" / "upravlyayushchij.css").read_text(encoding="utf-8")
    assert re.search(r"\.blok \{\s*background: #fff;", css) and ".blok h2 { font-size: 20px;" in css
    # заголовки частей «Все отзывы» - одного размера у обеих ролей (у управляющего они внутри summary)
    assert ".vse-chast h2 { font-size: 18px;" in css and ".vse-chast > h2" not in css


def test_04_stroki_nazad_i_soobshchenie(kl, okruzhenie):
    nabor(okruzhenie["baza"])
    adm(kl)
    t = kl.get("/otzyvy?period=vse").text      # «Отвеченные» администратора - частью «Все отзывы»
    assert re.search(r'<a class="stroka stroka-upr" href="/otzyv/\d+">\s*<span class="data">', t)   # дата первой
    for adres in ("/otzyvy?moi=1", "/spisok/vse", "/otzyvy"):
        t = kl.get(adres).text
        assert '<p class="nazad">' not in t and "← " not in t, adres      # ссылки «назад» нет
    t = kl.get("/spisok?peredano=1").text
    assert '<p class="soobshchenie" role="status">Передано управляющему: 1 отзыв</p>' in t
    assert re.search(r'<a class="stroka stroka-upr" href="/otzyv/\d+" data-prosrochen>', t) or "data-prosrochen" not in t
    kl.post("/vyhod")
    upr(kl)
    for adres in ("/otvechennye", "/upravlyayushchij/vse",
                  "/upravlyayushchij/otzyvy?tema=ochered&vid=zhaloby"):
        t = kl.get(adres).text
        assert '<p class="nazad">' not in t and "← " not in t, adres
    css = (nastrojki.KOREN / "kabinet" / "static" / "stil.css").read_text(encoding="utf-8")
    assert ".soobshchenie {" in css
