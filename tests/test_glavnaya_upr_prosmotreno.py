"""Главная управляющего и кнопка «Просмотрено».

Порядок: период -> строка ссылок на части «Требует вашего внимания» с числами (красное - срочное, ноль - серым и не
     ссылкой) -> статистика -> «Требует вашего внимания» (раскрыт, если не пусто) -> жалобы … -> выполнено.
«Просрочено» в трёх местах, одно число.
Удалённые: одно число в статистике, свёрнутый список внизу (основная проверка - test_stroki_zadach_i_prosrochennye::test_v34).
Просмотрено - одна кнопка вместо «Проверил» и «Видел»: ставит обе отметки; старые отметки считаются как «Просмотрено»;
     «Разобрано за неделю» - по «Просмотрено».
"""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import razdel, schet, stroki_ids, vidimo
from kabinet import nastrojki, obshchee, svodka

SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)
OPUB = {"status": "otvechena", "zakryl": "администратор", "opublikovano_kogda": "2026-12-08T10:00:00+05:00"}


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
        assert vojti(c, 1, "управляющий", PAROL_UPRAV).status_code == 303
        yield c


def ssylki(t: str) -> dict:
    """Строка ссылок: {код части: (число, ссылка ли, красная ли)}."""
    nav = t[t.index('id="ssylki-razdelov"'):t.index("</nav>", t.index('id="ssylki-razdelov"'))]
    itog = {}
    for teg, klass, kod, chislo in re.findall(
            r'<(a|span) class="ssylka-razdela([^"]*)"(?: href="[^"]*")? data-razdel="([^"]+)">[^<]*'
            r'<span class="ssylka-chislo">(\d+)</span>', nav):
        itog[kod] = (int(chislo), teg == "a", "krasnaya" in klass)
    return itog


def proverit(t: str) -> list[int]:
    """id строк части «Проверить» без подсписка «Просмотрено N» (он внутри той же части)."""
    r = razdel(t, "razobrat")
    if 'class="razobrano"' in r:            # «Просмотрено N» - только при N > 0
        r = r[:r.index('class="razobrano"')]
    return [int(i) for i in re.findall(r'<a class="stroka stroka-upr(?: prosrochen)?" href="/otzyv/(\d+)"', r)]


def zadacha(baza, oid) -> dict:
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return dict(conn.execute("SELECT upr_razobrano, upr_zametka, upr_videl, upr_videl_zametka FROM zadachi "
                                 "WHERE otzyv_id = ?", (oid,)).fetchone())


# ---------- порядок и строка ссылок ----------

def test_v1_poryadok_i_stroka_ssylok(kl, okruzhenie):
    baza = okruzhenie["baza"]
    opasnyj = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Опасный О", opasnyj='["vred"]', data="2026-12-09",
                              kopiya_upr='["opasnyj"]')
    prosr = dobavit_zadachu(baza, tekst="Просроченный П", data="2026-12-01", srok="2026-12-03T23:59:59+05:00")
    t = kl.get("/upravlyayushchij").text
    # порядок: период -> ссылки -> статистика -> внимание -> жалобы -> … -> выполнено -> удалённые
    poryadok = [t.index(m) for m in ('id="period-polosa"', 'id="ssylki-razdelov"', 'id="obzor"', 'id="spisok-vnimanie"',
                                      'id="spisok-zhaloby"', 'id="spisok-nehvatka"', 'id="spisok-sotrudniki"',
                                      'id="spisok-vypolneno"', 'id="spisok-udalennye"')]
    assert poryadok == sorted(poryadok)
    s = ssylki(t)
    # в строке - «Требует вашего внимания N» (ссылка на блок), его части, «Жалобы N», «Выполнено за неделю N»
    assert list(s) == ["vnimanie", "otvetit", "idet-razbor", "razobrat", "prosrocheno-admin", "svyaz", "zhaloby",
                       "vypolneno"]
    nav = t[t.index('id="ssylki-razdelov"'):t.index("</nav>", t.index('id="ssylki-razdelov"'))]
    for slovo in ("Ответить", "Ждёт полного ответа", "Проверить", "Просрочено", "Пациент вышел на связь"):
        assert slovo in nav
    # число ссылки = число в заголовке части; «Ответить N» совпадает с разделом
    for kod in s:
        if kod != "vnimanie":            # у блока «Требует вашего внимания» число в заголовке - своя разметка (test_metki_spiskov_i_dejstviya_upr)
            assert s[kod][0] == schet(t, kod), kod
    assert s["otvetit"][0] >= 1 and opasnyj in stroki_ids(t, "otvetit")
    # красное - срочное: опасные в «Ответить», просрочено; ссылка ведёт к части
    assert s["otvetit"] == (s["otvetit"][0], True, True) and s["prosrocheno-admin"] == (1, True, True)
    assert 'href="#spisok-otvetit"' in nav and 'href="#spisok-prosrocheno-admin"' in nav
    # ноль - серым и не ссылкой
    assert s["svyaz"] == (0, False, False) and s["razobrat"] == (0, False, False)
    assert 'href="#spisok-svyaz"' not in nav and '<span class="ssylka-razdela nol" data-razdel="svyaz">' in nav
    assert prosr in stroki_ids(t, "prosrocheno-admin")
    # «Требует вашего внимания» не пуст - раскрыт, части внутри - свёрнуты
    assert re.search(r'id="spisok-vnimanie">\s*<details open>', t)
    for kod in ("otvetit", "prosrocheno-admin"):           # пустые части не выводятся
        assert re.search(rf'id="spisok-{kod}">\s*<details>', t), kod
    for kod in ("idet-razbor", "razobrat", "svyaz"):
        assert f'id="spisok-{kod}"' not in t, kod


def test_v1_pustoe_vnimanie_svernuto(kl):
    t = kl.get("/upravlyayushchij").text
    # в клинике А есть отзывы из tests/dannye - ищем ровно состояние блока по его числу
    otkryt = bool(re.search(r'id="spisok-vnimanie">\s*<details open>', t))
    assert otkryt == (schet(t, "vnimanie") > 0)


def test_v1_plitka_opasnyh_krasnaya_i_ssylka(kl, okruzhenie):
    dobavit_zadachu(okruzhenie["baza"], komu="upravlyayushchij", tekst="Опасный О", opasnyj='["vred"]', data="2026-12-09",
                    kopiya_upr='["opasnyj"]')
    t = kl.get("/upravlyayushchij").text
    plitka = t[t.index("plitka-opasnye"):t.index("</div>\n    </div>", t.index("plitka-opasnye"))]
    assert "plitka-opasnye krasnaya" in t and 'href="/upravlyayushchij/otzyvy?vid=opasnye' in plitka


# ---------- «Просрочено» - одно число в трёх местах ----------

def test_v21_prosrocheno_v_treh_mestah_odno_chislo(kl, okruzhenie):
    baza = okruzhenie["baza"]
    for i in range(3):
        dobavit_zadachu(baza, tekst=f"Просроченный {i}", data="2026-12-01", srok=f"2026-12-0{i + 2}T23:59:59+05:00")
    t = kl.get("/upravlyayushchij").text
    n_ssylka = ssylki(t)["prosrocheno-admin"][0]
    stat = vidimo(t[t.index('id="obzor"'):t.index('id="spisok-vnimanie"')])
    m = re.search(r"Просрочено сейчас: (\d+)", stat)
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        n_svodka = len(svodka.za_period(conn, 1, "")["prosrocheno"])
    assert n_ssylka == int(m.group(1)) == schet(t, "prosrocheno-admin") == len(stroki_ids(t, "prosrocheno-admin")) \
        == n_svodka >= 3


# ---------- оба графика жалоб на месте ----------

def test_v22_grafik_i_tablica_zhalob_ostayutsya(kl):
    t = kl.get("/upravlyayushchij").text
    assert 'id="grafik-zhaloby"' in t and 'id="spisok-zhaloby"' in t and "На что жалуются и почему уходят" in t


# ---------- Просмотрено ----------

def test_prosmotreno_stavit_obe_otmetki_i_ubiraet_iz_vnimaniya(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="Грубость И СВЯЗЬ", data="2026-12-05", kopiya_upr='["grubost"]', obratilsya="da",
                          obratilsya_kogda="2026-12-09T10:00:00+05:00", **OPUB)
    t = kl.get("/upravlyayushchij").text
    assert oid in proverit(t) and oid in stroki_ids(t, "svyaz")
    k = kl.get(f"/otzyv/{oid}").text
    # одна тёмная кнопка вместо «Проверил» и «Видел»
    assert k.count('<button type="submit" class="b main">Просмотрено</button>') == 1
    assert ">Проверил<" not in k and ">Видел<" not in k and f'action="/upravlyayushchij/otzyv/{oid}/prosmotreno"' in k
    assert "Ещё не просмотрено" in k
    r = kl.post(f"/upravlyayushchij/otzyv/{oid}/prosmotreno", data={"zametka": "Поговорил"})
    assert r.status_code == 303
    z = zadacha(baza, oid)
    assert z["upr_razobrano"].startswith("2026-12-10") and z["upr_videl"] == z["upr_razobrano"]
    assert z["upr_zametka"] == z["upr_videl_zametka"] == "Поговорил"
    t = kl.get("/upravlyayushchij").text
    assert oid not in proverit(t) and oid not in stroki_ids(t, "svyaz")
    pod = razdel(t, "razobrat")
    assert "Просмотрено (1)" in vidimo(pod) and f'href="/otzyv/{oid}"' in pod and "Проверено (" not in vidimo(t)
    k = kl.get(f"/otzyv/{oid}").text
    assert "Просмотрено 10.12" in k and ">Сохранить заметку</button>" in k and "Поговорил" in k
    # «Разобрано за неделю» - один отзыв (обе отметки одного нажатия - один раз)
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        assert svodka.za_period(conn, 1, "")["upravlyayushchij"]["razobrano_za_nedelyu"] == 1


def test_prosmotreno_tolko_svyaz_i_ne_na_prosmotre(kl, okruzhenie):
    baza = okruzhenie["baza"]
    svyaz = dobavit_zadachu(baza, tekst="Только связь", data="2026-12-05", obratilsya="da",
                            obratilsya_kogda="2026-12-09T10:00:00+05:00")
    nichego = dobavit_zadachu(baza, tekst="Ничего", data="2026-12-05")
    assert kl.post(f"/upravlyayushchij/otzyv/{svyaz}/prosmotreno", data={}).status_code == 303
    z = zadacha(baza, svyaz)
    assert z["upr_videl"] and z["upr_razobrano"] is None          # не на проверке - отметка проверки не ставится
    assert svyaz not in stroki_ids(kl.get("/upravlyayushchij").text, "svyaz")
    assert kl.post(f"/upravlyayushchij/otzyv/{nichego}/prosmotreno", data={}).status_code == 400
    assert kl.post(f"/upravlyayushchij/otzyv/{nichego}/prosmotreno", data={"zametka": "я" * 1001}).status_code == 400


def test_starye_otmetki_schitayutsya_kak_prosmotreno(kl, okruzhenie):
    baza = okruzhenie["baza"]
    # старое «Видел» после публикации ответа - отзыв просмотрен и для «Проверить»
    videl_posle = dobavit_zadachu(baza, tekst="Видел после", data="2026-12-05", kopiya_upr='["grubost"]', obratilsya="da",
                                  obratilsya_kogda="2026-12-08T09:00:00+05:00", upr_videl="2026-12-09T09:00:00+05:00",
                                  **OPUB)
    # «Видел» до публикации ответа - ответ администратора ещё не просмотрен
    videl_do = dobavit_zadachu(baza, tekst="Видел до", data="2026-12-05", kopiya_upr='["grubost"]', obratilsya="da",
                               obratilsya_kogda="2026-12-06T09:00:00+05:00", upr_videl="2026-12-07T09:00:00+05:00",
                               **OPUB)
    # старое «Проверил» после отметки связи - связь просмотрена
    proveril_posle = dobavit_zadachu(baza, tekst="Проверил после", data="2026-12-05", kopiya_upr='["grubost"]',
                                     obratilsya="da", obratilsya_kogda="2026-12-08T11:00:00+05:00",
                                     upr_razobrano="2026-12-09T11:00:00+05:00", **OPUB)
    # «Проверил» раньше, а пациент вышел на связь потом - новая связь ещё не просмотрена
    proveril_do = dobavit_zadachu(baza, tekst="Проверил до", data="2026-12-05", kopiya_upr='["grubost"]',
                                  obratilsya="da", obratilsya_kogda="2026-12-09T15:00:00+05:00",
                                  upr_razobrano="2026-12-08T15:00:00+05:00", **OPUB)
    t = kl.get("/upravlyayushchij").text
    razobrat, svyaz = proverit(t), stroki_ids(t, "svyaz")
    assert videl_posle not in razobrat and videl_posle not in svyaz
    assert videl_do in razobrat and videl_do not in svyaz
    assert proveril_posle not in razobrat and proveril_posle not in svyaz
    assert proveril_do not in razobrat and proveril_do in svyaz
    assert "Просмотрено (3)" in vidimo(razdel(t, "razobrat"))
    # «Разобрано за неделю»: раньше считался только «Проверил» (2), теперь любая из отметок за 7 дней (4)
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        assert svodka.za_period(conn, 1, "")["upravlyayushchij"]["razobrano_za_nedelyu"] == 4
    k = kl.get(f"/otzyv/{videl_posle}").text
    assert "Просмотрено 09.12" in k and ">Сохранить заметку</button>" in k


def test_prezhnie_adresa_knopok_rabotayut_kak_prosmotreno(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="Оба", data="2026-12-05", kopiya_upr='["grubost"]', obratilsya="da",
                          obratilsya_kogda="2026-12-09T10:00:00+05:00", **OPUB)
    assert kl.post(f"/upravlyayushchij/otzyv/{oid}/videl", data={}).status_code == 303
    z = zadacha(baza, oid)
    assert z["upr_videl"] and z["upr_razobrano"]                   # прежний «Видел» - тоже обе отметки


def test_slova_vnimaniya_bez_proveril_i_videl(kl):
    t = kl.get("/upravlyayushchij").text
    assert "«Проверил»" not in t and "«Видел»" not in t
    # пустые части не выводятся - подписи частей проверяются по шаблону
    from pathlib import Path
    shablon = (Path(__file__).resolve().parent.parent / "kabinet" / "templates" / "_vnimanie.html").read_text(encoding="utf-8")
    assert "«Проверил»" not in shablon and "«Видел»" not in shablon and "нажмите «Просмотрено» в карточке" in shablon


# ---------- шапка 390 px, переход по ссылке ----------

def test_menyu_shapki_perenositsya_i_yakor_raskryvaet_vlozhennye():
    css = (nastrojki.KOREN / "kabinet" / "static" / "stil.css").read_text(encoding="utf-8")
    m = re.search(r"@media \(max-width: 600px\) \{(.*?)\n\}", css, re.S)
    assert re.search(r"\.polosa-menyu \{[^}]*flex-wrap: wrap", m.group(1))
    js = (nastrojki.KOREN / "kabinet" / "static" / "yakor.js").read_text(encoding="utf-8")
    assert 'p.tagName === "DETAILS"' in js and "p.open = true" in js
