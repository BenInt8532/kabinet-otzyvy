"""Полоса периода «таблеткой», дата старых отметок «Пациент вышел на связь», правило цвета
полос слева, кнопка «Просмотреть все отзывы» под «Статистикой за период».

ПРАВИЛО ЦВЕТА: красный - плохое и срочное; зелёный - хорошее, сделанное, нейтральное; синий - вышли на связь. Тёмных
полос цвета шапки нет нигде, и у «Статистики за период» тоже (меньше разных цветов).
"""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import razdel, schet, stroki_ids
from kabinet import baza as modul_bazy
from kabinet import nastrojki, obshchee, svodka, svyaz

SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)
STATIC = nastrojki.KOREN / "kabinet" / "static"
SHABLONY = nastrojki.KOREN / "kabinet" / "templates"
KRASNYJ, ZELENYJ, SINIJ, SERYJ = "#d92c2c", "#2f9e5b", "#3a66c9", "#9aa5ad"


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


def css(imya: str) -> str:
    return (STATIC / imya).read_text(encoding="utf-8")


# ---------- 25: полоса периода ----------

def test_25_polosa_perioda_tabletka():
    c = css("upravlyayushchij.css")
    blok = re.search(r"\.lipkij-period \{([^}]*)\}", c).group(1)
    # полоса периода не липкая
    assert "position: static" in blok and "border-radius: 999px" in blok          # скруглённая «таблетка»
    assert "width: fit-content" in blok and "max-width: 100%" in blok             # не во всю ширину страницы
    assert "background: #fff" in blok and "box-shadow" in blok                     # свой фон и тень поверх блоков
    period = re.search(r"\.lipkij-period \.period \{([^}]*)\}", c).group(1)
    assert "display: grid" in period and "grid-auto-columns: 1fr" in period and "gap: 6px" in period   # равные кнопки
    knopka = re.search(r"\.lipkij-period \.period \.b \{([^}]*)\}", c).group(1)
    assert "min-width: 104px" in knopka and "border-radius: 999px" in knopka


def test_25_polosa_odna_razmetka(kl, okruzhenie):
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    polosa = t[t.index('id="period-polosa"'):t.index("</nav>", t.index('id="period-polosa"'))]
    assert re.findall(r">([^<>]+)</a>", polosa) == ["Месяц", "Квартал", "Год"]   # «Квартал» - вторая из трёх равных


# ---------- 27: старые отметки «да» без даты ----------

def _zadacha(baza, oid) -> dict:
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return dict(conn.execute("SELECT * FROM zadachi WHERE otzyv_id = ?", (oid,)).fetchone())


def _zhurnal(baza, oid, kogda, pole, bylo, stalo):
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        conn.execute("INSERT INTO zhurnal (otzyv_id, klinika_id, rol, kogda, deystvie, pole, bylo, stalo) "
                     "VALUES (?, 1, 'administrator', ?, 'obratilsya', ?, ?, ?)", (oid, kogda, pole, bylo, stalo))


def _migraciya(baza) -> int:
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        return modul_bazy.prostavit_obratilsya_kogda(conn)


def test_27_data_iz_zhurnala_poslednee_da(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, obratilsya="da", zakryto="2026-12-08T09:00:00+05:00")
    _zhurnal(baza, oid, "2026-12-01T10:00:00+05:00", "obratilsya", None, "da")
    _zhurnal(baza, oid, "2026-12-03T10:00:00+05:00", "obratilsya", "da", "net")
    _zhurnal(baza, oid, "2026-12-05T11:00:00+05:00", "obratilsya", "net", "da")    # последнее «да» - его время
    _zhurnal(baza, oid, "2026-12-06T12:00:00+05:00", "itog_kod", None, "vernulsya")
    assert _migraciya(baza) == 1
    assert _zadacha(baza, oid)["obratilsya_kogda"] == "2026-12-05T11:00:00+05:00"
    assert _migraciya(baza) == 0                                                     # повторно ничего не меняет


def test_27_bez_zhurnala_zakryto_potom_sozdano(kl, okruzhenie):
    baza = okruzhenie["baza"]
    s_zakrytiem = dobavit_zadachu(baza, obratilsya="da", zakryto="2026-12-08T09:00:00+05:00")
    bez_nichego = dobavit_zadachu(baza, obratilsya="da")
    net = dobavit_zadachu(baza, obratilsya="net")
    est_data = dobavit_zadachu(baza, obratilsya="da", obratilsya_kogda="2026-11-01T10:00:00+05:00")
    _migraciya(baza)
    assert _zadacha(baza, s_zakrytiem)["obratilsya_kogda"] == "2026-12-08T09:00:00+05:00"
    assert _zadacha(baza, bez_nichego)["obratilsya_kogda"] == _zadacha(baza, bez_nichego)["sozdano"]
    assert _zadacha(baza, net)["obratilsya_kogda"] is None                          # «нет» не трогается
    assert _zadacha(baza, est_data)["obratilsya_kogda"] == "2026-11-01T10:00:00+05:00"   # своя дата не меняется


def test_27_odno_chislo_v_statistike_i_vnimanii(kl, okruzhenie):
    """«Вышли на связь» в статистике и в части внимания - на одних данных оба места дают одно число."""
    baza = okruzhenie["baza"]
    staraya = dobavit_zadachu(baza, obratilsya="da", itog_kod="vernulsya")         # отметка без даты (до колонки)
    with closing(sqlite3.connect(str(baza))) as conn, conn:                          # как в старой базе: даты нет
        conn.execute("UPDATE zadachi SET obratilsya_kogda = NULL WHERE otzyv_id = ?", (staraya,))
    _zhurnal(baza, staraya, "2026-12-04T10:00:00+05:00", "obratilsya", None, "da")
    novaya = dobavit_zadachu(baza, obratilsya="da", obratilsya_kogda="2026-12-09T10:00:00+05:00")
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        modul_bazy.sozdat_shemu(conn)                                                # запуск миграции, как при импорте
        conn.row_factory = sqlite3.Row
        v_vnimanii = svyaz.ne_videl(conn, 1, SEJCHAS)
        statistika = svodka.za_period(conn, 1, "mesyac")["svyaz"]["vse"]
    assert {r["otzyv_id"] for r in v_vnimanii} == {r["otzyv_id"] for r in statistika} == {staraya, novaya}
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    assert schet(t, "svyaz") == 2 and set(stroki_ids(t, "svyaz")) == {staraya, novaya}
    blok = t[t.index('id="svyaz-chisla"'):t.index("</div>", t.index('id="svyaz-chisla"'))]
    assert re.search(r'<a class="chislo-ssylka" href="[^"]+">2</a>', blok)


# ---------- 28, 29, 31: правило цвета ----------

def test_cvet_net_temnyh_polos():
    """Ни одна полоса (border-left / border-left-color) в css и шаблонах не тёмная: не var(--side), не цвет шапки, не
    почти чёрный. Исключений нет («Статистика за период» - тоже; тёмный - только шапка сайта)."""
    temnye = re.compile(r"var\(--side\)|var\(--ink\)|#123a3a|#1f2933|#000\b|#000000|black", re.I)
    for put in [*STATIC.glob("*.css"), *SHABLONY.glob("*.html")]:
        tekst = re.sub(r"/\*.*?\*/", "", put.read_text(encoding="utf-8"), flags=re.S)
        for selektor, telo in re.findall(r"([^{}]+)\{([^{}]*)\}", tekst):
            for svojstvo in re.findall(r"border-left(?:-color)?\s*:\s*([^;]+)", telo):
                assert not temnye.search(svojstvo), f"{put.name}: {selektor.strip()} - {svojstvo}"
    c = css("upravlyayushchij.css")
    assert re.search(r"\.blok \{[^}]*border-left: 5px solid #9aa5ad", c)            # «Статистика» и «За неделю» - серые
    assert not re.search(r"\.obzor[^{]*\{[^}]*border-left", c)                       # своего цвета у «Статистики» нет
    assert f".spisok-upr:not(.chast) > details {{ border-left: 5px solid {SERYJ}; }}" in c       # нейтральные блоки - серые
    assert f".spisok-upr.srochnyj:not(.chast) > details {{ border-left-color: {KRASNYJ}; }}" in c


def test_cvet_chasti_vnimaniya_postoyannye():
    c = css("upravlyayushchij.css")
    for klass, cvet in (("krasnaya", KRASNYJ), ("seraya", SERYJ), ("sinyaya", SINIJ)):
        assert f".spisok-upr.chast.{klass} summary.spisok-zagolovok {{ border-left: 5px solid {cvet};" in c
    assert "summary.spisok-zagolovok.est-krasnye { border-left" not in c                 # цвет не зависит от чисел
    t = (SHABLONY / "_vnimanie.html").read_text(encoding="utf-8")
    for klassy, kod in (("chast krasnaya", "otvetit"), ("chast na-razbor seraya", "razobrat"),
                        ("chast prosrocheno-admin krasnaya", "prosrocheno-admin"), ("chast svyaz sinyaya", "svyaz")):
        assert f'<section class="spisok-upr {klassy}" id="spisok-{kod}">' in t


def test_28_prosrocheno_krasnaya_i_nol_seryj(kl, okruzhenie):
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    # при нуле часть в блоке не выводится, в строке ссылок наверху - серый 0 не ссылкой
    assert 'id="spisok-prosrocheno-admin"' not in t
    assert '<span class="ssylka-razdela nol" data-razdel="prosrocheno-admin">' in t


def test_31_sdelano_vsegda_seroe():
    """«Выполнено важное за неделю» - полоса серая и число серое всегда (среднее - серый)."""
    from kabinet import marshruty_upravlyayushchij as mu
    from kabinet.obshchee import shablony
    assert mu._sdelano([{"uroven": 0, "den": "2026-12-01", "otzyv_id": 1}])["krasnye"] is False   # число не красное
    s = {**mu._sdelano([]), "krasnye": True}                  # даже если у строк красные метки
    assert s["vsegda_seryj"] is True
    html = shablony.env.get_template("_spisok.html").render(s=s)
    m = re.search(r'<section class="([^"]+)" id="spisok-vypolneno">', html)
    assert m and "srochnyj" not in m.group(1)                                          # полоса не красная
    obychnyj = shablony.env.get_template("_spisok.html").render(s={**s, "vsegda_seryj": False})
    assert 'srochnyj" id="spisok-vypolneno"' in obychnyj                                # у прочих списков правило прежнее


# ---------- 30: кнопка «Просмотреть все отзывы» ----------

def test_30_knopka_pod_statistikoj(kl, okruzhenie):
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    # кнопки-дубля нет - «Все отзывы» в меню
    assert "Посмотреть все отзывы" not in t
    assert re.search(r'<nav class="polosa-menyu".*?href="/upravlyayushchij/vse"', t, re.S)
