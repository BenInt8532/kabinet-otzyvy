"""Экран списка: порядок групп, шесть полей строки, «Взять ещё», переданные управляющему, изоляция клиник."""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from kabinet import importer, nastrojki, obshchee
from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti

FIKS = datetime(2026, 11, 28, 12, 0, tzinfo=obshchee.TZ)
G1, G2, G3, G4 = "Нужна срочная помощь", "Просрочено", "Новые", "Старые"      # «Новые», «Старые»


@pytest.fixture
def chistyj(okruzhenie, monkeypatch):
    """Клиент без импортированных отзывов (пустые файлы разбора) и с замороженным временем 28.11.2026 12:00."""
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    for k in konfig:
        pustoj = okruzhenie["papka"] / f"{k['kod']}-pusto.jsonl"
        pustoj.write_text("", encoding="utf-8")
        k["istochnik"] = str(pustoj)
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(obshchee, "seychas", lambda: FIKS)
    from kabinet.app import app
    with TestClient(app, follow_redirects=False) as c:
        yield c


def baza():
    return nastrojki.poluchit().baza


def zapros(sql, *args):
    with closing(sqlite3.connect(str(baza()))) as conn:
        return conn.execute(sql, args).fetchall()


def stroka_html(html, marker):
    for m in re.finditer(r'<a class="stroka(?: stroka-upr)?(?: prosrochen)?".*?</a>', html, re.S):
        if marker in m.group(0):
            return m.group(0)
    raise AssertionError(f"нет строки с «{marker}»")


def vojti_admin(klient, klinika=1):
    assert vojti(klient, klinika, "администратор", PAROL_ADMIN).status_code == 303


def starye(n, **pol):
    return [dobavit_zadachu(baza(), staryj=1, novyj=0, zvezd=1 + i % 3, data=f"2026-11-{1 + i:02d}",
                            tekst=f"СТАРЫЙ{i:02d} отзыв", **pol) for i in range(n)]


def test_porjadok_grupp_i_shest_poley(chistyj):
    dobavit_zadachu(baza(), tekst="ПОСРОКУ долго ждал", data="2026-11-28", srok="2026-11-29T23:59:59+05:00",
                    temy_nazvaniya='["Ожидание приёма"]', zvezd=2)
    dobavit_zadachu(baza(), tekst="ПРОСРОЧЕН отзыв", data="2026-11-26", srok="2026-11-27T23:59:59+05:00")
    dobavit_zadachu(baza(), tekst="ПОМОЩЬ срочно", data="2026-11-28", pomoshch_seychas=1, srok="2026-11-28T23:59:59+05:00", zvezd=1)
    starye(3)
    vojti_admin(chistyj)
    html = chistyj.get("/spisok").text
    nachalo = html.index('id="spisok-')                       # «За неделю» (наверху) тоже содержит «Просрочено сейчас»
    pozicii = [html.index(g, nachalo) for g in (G1, G2, G3, G4)]
    assert pozicii == sorted(pozicii)                               # именно в таком порядке
    assert html.index("ПОМОЩЬ") < html.index("ПРОСРОЧЕН") < html.index("ПОСРОКУ") < html.index("СТАРЫЙ")
    # в строке дата, звёзды, «про что», метки; площадки в строке нет
    s = stroka_html(html, "ПОСРОКУ")
    assert "★★" in s and "★★★" not in s                             # звёзды
    assert "28.11.2026" in s                                        # дата
    assert "ПОСРОКУ долго ждал" in s                                # «про что»: начало текста
    assert "Ожидание приёма" in s                                   # тема
    assert "Ответить до 29.11<" in s and "23:59" not in s      # «Ответить до ДД.ММ»
    assert "Ответить до 28.11" in stroka_html(html, "ПОМОЩЬ")
    assert ">Просрочено с 28.11<" in stroka_html(html, "ПРОСРОЧЕН")
    assert "просрочено" not in stroka_html(html, "СТАРЫЙ") and "срок" not in stroka_html(html, "СТАРЫЙ")   # у старого срока нет


def test_pustoj_spisok(chistyj):
    vojti_admin(chistyj)
    assert "На сегодня задач нет" in chistyj.get("/spisok").text


def test_starye_po_pyat_i_vzyat_eshche(chistyj):
    starye(12)
    vojti_admin(chistyj)
    html = chistyj.get("/spisok").text
    assert html.count("СТАРЫЙ") == 5
    vid = re.sub(r"<[^>]+>", "", html)          # число - ссылка; N = K + M, лимит у кнопки
    assert "Старых без ответа: 12" in vid and "из них в работе" not in vid and "Сегодня взято" not in vid  # одна строка «Старых без ответа: N», кнопка «Взять ещё 5»
    r = chistyj.post("/spisok/vzyat-eshche")
    assert r.status_code == 303 and r.headers["location"] == "/spisok?vzyato=5"
    html = chistyj.get(r.headers["location"]).text
    assert html.count("СТАРЫЙ") == 10
    assert "Добавлено старых отзывов: 5" in html


def test_predel_pyatnadcat_v_den(chistyj):
    starye(20)
    vojti_admin(chistyj)
    chistyj.get("/spisok")
    for _ in range(2):
        chistyj.post("/spisok/vzyat-eshche")
    html = chistyj.get("/spisok").text
    assert html.count("СТАРЫЙ") == 15 and "Сегодня уже взяли 15</span>" in html and "это предел" not in html  # одна строка «Старых без ответа: N», кнопка «Взять ещё 5»
    assert re.search(r"<button[^>]*disabled[^>]*>Взять ещё 5", html)
    r = chistyj.post("/spisok/vzyat-eshche")
    assert r.headers["location"] == "/spisok?vzyato=0"
    html = chistyj.get(r.headers["location"]).text
    assert "Сегодня уже взяли 15</p>" in html and "Ещё — завтра" not in html and html.count("Сегодня уже взяли 15") == 1 and html.count("СТАРЫЙ") == 15


def test_peredannye_upravlyayushchemu_otdelnym_blokom(chistyj):
    oid = dobavit_zadachu(baza(), tekst="ПЕРЕДАН отзыв", status="peredana", peredal="administrator",
                    peredano_kogda="2026-11-28T09:30:00+05:00", peredano_kommentarij="Пациент грозит судом", data="2026-11-27")
    dobavit_zadachu(baza(), tekst="ОБЫЧНЫЙ отзыв", data="2026-11-28", srok="2026-11-29T23:59:59+05:00")
    vojti_admin(chistyj)
    html = chistyj.get("/spisok").text
    assert html.count("ПЕРЕДАН") == 1                               # только в блоке, не в группах
    blok = html[html.index("Вы передали управляющему"):]
    assert "ПЕРЕДАН отзыв" in blok
    assert "передал:" not in blok and "почему:" not in blok         # кто и почему передал - в карточке, не в строке
    assert 'href="/otzyv/' in stroka_html(html, "ПЕРЕДАН")
    assert html.index("ОБЫЧНЫЙ") < html.index("Вы передали управляющему")
    karta = chistyj.get(f"/otzyv/{oid}").text
    assert "У управляющего" in karta and "28.11 09:30" in karta and "Пациент грозит судом" in karta


def test_ne_razobran_s_pometkoj(chistyj):
    dobavit_zadachu(baza(), tekst="НЕРАЗОБРАН отзыв", ne_razobran=1, data="2026-11-28", srok="2026-11-29T23:59:59+05:00")
    dobavit_zadachu(baza(), tekst="ГОТОВЫЙ отзыв", data="2026-11-28", srok="2026-11-29T23:59:59+05:00")
    vojti_admin(chistyj)
    html = chistyj.get("/spisok").text
    assert "metka-ne-razobran" in stroka_html(html, "НЕРАЗОБРАН")
    assert "ИИ не обработал" in stroka_html(html, "НЕРАЗОБРАН")
    assert "metka-ne-razobran" not in stroka_html(html, "ГОТОВЫЙ отзыв")


def test_opasnyj_i_chuzhaya_klinika_ne_vidny(chistyj):
    dobavit_zadachu(baza(), tekst="ОПАСНЫЙ отзыв", komu="upravlyayushchij", data="2026-11-28")
    dobavit_zadachu(baza(), tekst="ЧУЖОЙ отзыв", klinika_id=2, data="2026-11-28", srok="2026-11-29T23:59:59+05:00")
    dobavit_zadachu(baza(), tekst="ЧУЖОЙ ПЕРЕДАН", klinika_id=2, status="peredana", peredal="administrator",
                    peredano_kogda="2026-11-28T09:00:00+05:00", peredano_kommentarij="чужая причина")
    chuzhoj_staryj = dobavit_zadachu(baza(), tekst="ЧУЖОЙ СТАРЫЙ", klinika_id=2, staryj=1, novyj=0, data="2026-11-10")
    vojti_admin(chistyj)
    html = chistyj.get("/spisok").text
    for chto in ("ОПАСНЫЙ", "ЧУЖОЙ", "чужая причина"):
        assert chto not in html
    chistyj.post("/spisok/vzyat-eshche")
    assert zapros("SELECT vydano_den FROM zadachi WHERE otzyv_id = ?", chuzhoj_staryj)[0][0] is None


def test_vzyat_eshche_tolko_dlya_administratora(chistyj):
    assert chistyj.post("/spisok/vzyat-eshche").status_code == 303        # без входа - на вход
    assert vojti(chistyj, 1, "управляющий", PAROL_UPRAV).status_code == 303
    assert chistyj.post("/spisok/vzyat-eshche").status_code == 403


def test_otvechennye_vedut_vo_vse_otzyvy(chistyj):
    """Отдельной страницы «Отвеченные» нет ни у одной роли: старый адрес - во «Все отзывы»."""
    dobavit_zadachu(baza(), tekst="ОТВЕЧЕН отзыв", status="otvechena", opublikovano_kogda="2026-11-28T10:15:00+05:00")
    assert vojti(chistyj, 1, "управляющий", PAROL_UPRAV).status_code == 303
    r = chistyj.get("/otvechennye", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/upravlyayushchij/vse"
    assert "★★" in stroka_html(chistyj.get("/upravlyayushchij/vse?period=vse").text, "ОТВЕЧЕН")


def test_avtoimport_ne_chashche_raza_v_minutu(chistyj, okruzhenie, monkeypatch):
    fajl = okruzhenie["papka"] / "a-pusto.jsonl"

    def zapisat(*tekst):
        fajl.write_text("".join(json.dumps({"data": "2026-11-27", "zvezd": "2", "tekst": t, "razbor": {}, "pometki": [],
                                            "komu": "координатор", "srok": "до конца следующего дня", "put": "плохой"},
                                           ensure_ascii=False) + "\n" for t in tekst), encoding="utf-8")

    vojti_admin(chistyj)
    zapisat("АВТО первый")
    assert "АВТО первый" not in chistyj.get("/spisok").text           # импорт при старте был только что
    monkeypatch.setattr(importer, "POSLEDNIJ_IMPORT", float("-inf"))
    assert "АВТО первый" in chistyj.get("/spisok").text               # прошла минута - список сам дозагрузил
    zapisat("АВТО первый", "АВТО второй")
    assert "АВТО второй" not in chistyj.get("/spisok").text           # вторая загрузка в ту же минуту не нужна
    monkeypatch.setattr(importer, "POSLEDNIJ_IMPORT", float("-inf"))
    assert "АВТО второй" in chistyj.get("/spisok").text


def test_oshibka_avtoimporta_ne_rhonyaet_stranicu(chistyj, monkeypatch):
    def slomano(*a, **k):
        raise RuntimeError("файл недоступен")
    monkeypatch.setattr(importer, "importirovat_vse", slomano)
    monkeypatch.setattr(importer, "POSLEDNIJ_IMPORT", float("-inf"))
    vojti_admin(chistyj)
    assert chistyj.get("/spisok").status_code == 200
