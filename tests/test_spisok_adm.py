"""Кабинет администратора списками (образец - дашборд управляющего).

Группы - свёрнутые списки
с числом; строка: дата · звёзды · «про что» · метки; красное сверху; работа - в карточке. Время заморожено: 28.11.2026
12:00.
"""
from __future__ import annotations

import re
from datetime import datetime

import pytest

from conftest import dobavit_zadachu
from ekran_upr import klass_scheta, metki_stroki, razdel, schet, stroki_ids
from kabinet import metki, obshchee
from test_spisok import baza, chistyj, starye, stroka_html, vojti_admin  # noqa: F401 - chistyj: клиент без файлов клиник

SEJCHAS = datetime(2026, 11, 28, 12, 0, tzinfo=obshchee.TZ)

SROK_SEGODNYA = "2026-11-28T23:59:59+05:00"
SROK_ZAVTRA = "2026-11-29T23:59:59+05:00"
SROK_VCHERA = "2026-11-27T23:59:59+05:00"


def zadacha(**pol):
    return dobavit_zadachu(baza(), **pol)


def spisok_adm(klient) -> str:
    vojti_admin(klient)
    r = klient.get("/spisok")
    assert r.status_code == 200
    return r.text


# ---------- задача 1: тонкий срез через весь путь ----------

def test_01_gruppy_svernuty_s_chislom_i_strokoj(chistyj):
    pomoshch = zadacha(tekst="ПОМОЩЬ срочно", data="2026-11-28", pomoshch_seychas=1, srok=SROK_SEGODNYA, zvezd=1)
    prosrochen = zadacha(tekst="ПРОСРОЧЕН отзыв", data="2026-11-26", srok=SROK_VCHERA, zvezd=3)
    po_sroku = zadacha(tekst="ПОСРОКУ долго ждал", data="2026-11-28", srok=SROK_ZAVTRA, zvezd=2,
                       temy_nazvaniya='["Ожидание приёма"]')
    zadacha(tekst="ПЕРЕДАН управляющим", data="2026-11-27", peredal="управляющий", srok=SROK_ZAVTRA,
            peredano_kogda="2026-11-28T09:00:00+05:00", peredano_kommentarij="Свяжитесь")
    zadacha(tekst="ПЕРЕДАН управляющему", data="2026-11-27", status="peredana", peredal="администратор",
            peredano_kogda="2026-11-28T09:30:00+05:00", peredano_kommentarij="Грозит судом")
    starye(3)
    html = spisok_adm(chistyj)

    assert [schet(html, k) for k in ("pomoshch", "prosrocheno", "novye", "starye", "ot-upravlyayushchego", "peredannye")] \
        == [1, 1, 1, 3, 1, 1]
    for kod in ("pomoshch", "prosrocheno", "novye", "starye", "ot-upravlyayushchego", "peredannye"):
        assert "<details>" in razdel(html, kod)                      # свёрнуты: без атрибута open
    assert "<details open" not in html
    for nazvanie in ("Нужна срочная помощь", "Просрочено", "Новые", "Старые", "От управляющего",
                     "Вы передали управляющему"):
        assert f'<span class="spisok-nazvanie">{nazvanie}</span>' in html
    # порядок групп прежний: помощь -> просрочено -> новые -> старые
    pozicii = [html.index(f'id="spisok-{k}"') for k in ("pomoshch", "prosrocheno", "novye", "starye")]
    assert pozicii == sorted(pozicii)

    assert stroki_ids(html, "pomoshch") == [pomoshch] and stroki_ids(html, "prosrocheno") == [prosrochen]
    assert ("Ответить до 28.11", "s1-hi") in metki_stroki(html, pomoshch)
    assert ("Просрочено с 28.11", "s1-hi") in metki_stroki(html, prosrochen)
    assert ("Ответить до 29.11", "s1-ser") in metki_stroki(html, po_sroku)
    stroka = razdel(html, "novye")
    assert "28.11.2026" in stroka and "★★" in stroka and "Ожидание приёма: ПОСРОКУ долго ждал" in stroka
    assert f'href="/otzyv/{po_sroku}"' in stroka                      # щелчок - карточка


def test_02_vzyat_eshche_stoit_pod_starymi(chistyj):
    starye(12)
    html = spisok_adm(chistyj)
    assert schet(html, "starye") == 5
    assert html.index('id="spisok-starye"') < html.index("Взять ещё")
    vid = re.sub(r"<[^>]+>", "", html)          # число - ссылка; N = K + M, лимит у кнопки
    assert "Старых без ответа: 12" in vid and "из них в работе" not in vid and "Взять ещё 5" in vid  # одна строка «Старых без ответа: N», кнопка «Взять ещё 5»
    r = chistyj.post("/spisok/vzyat-eshche")
    assert r.status_code == 303 and r.headers["location"] == "/spisok?vzyato=5"
    html = chistyj.get(r.headers["location"]).text
    assert schet(html, "starye") == 10 and "Добавлено старых отзывов: 5" in html


def test_03_pustoj_spisok_bez_grupp(chistyj):
    html = spisok_adm(chistyj)
    assert "На сегодня задач нет" in html
    assert re.search(r'id="spisok-', html) is None


# ---------- задача 2: метки, порядок, чистота экрана ----------

def tm(**polya):
    return [(m["tekst"], m["klass"]) for m in metki.metki_administratora({"status": "otkryta", **polya}, SEJCHAS)]


@pytest.mark.parametrize("polya, ozhidaemo", [
    ({"srok": SROK_VCHERA}, [("Просрочено с 28.11", "s1-hi")]),
    ({"srok": SROK_SEGODNYA}, [("Ответить до 28.11", "s1-ser")]),
    ({"srok": SROK_SEGODNYA, "pomoshch_seychas": 1}, [("Нужна срочная помощь", "s1-hi"), ("Ответить до 28.11", "s1-hi")]),
    ({"srok": SROK_ZAVTRA, "pomoshch_seychas": 1}, [("Нужна срочная помощь", "s1-hi"), ("Ответить до 29.11", "s1-hi")]),
    ({"srok": SROK_VCHERA, "pomoshch_seychas": 1}, [("Нужна срочная помощь", "s1-hi"), ("Просрочено с 28.11", "s1-hi")]),
    ({"pomoshch_seychas": 1}, [("Нужна срочная помощь", "s1-hi")]),
    ({"srok": SROK_ZAVTRA, "pomoshch_seychas": 1, "staryj": 1}, [("Нужна срочная помощь", "s1-hi")]),
    ({"srok": SROK_VCHERA, "pomoshch_seychas": 1, "status": "peredana"}, []),
    ({"srok": SROK_ZAVTRA}, [("Ответить до 29.11", "s1-ser")]),
    ({"srok": "2026-11-28T15:30:00+05:00"}, [("Ответить до 28.11", "s1-ser")]),
    ({"srok": SROK_ZAVTRA, "staryj": 1}, []),                                   # у старого срока нет
    ({"srok": SROK_VCHERA, "status": "peredana"}, []),                           # переданному управляющему срок не показываем
    ({"status": "korotkij_opublikovan", "srok": SROK_VCHERA, "srok_polnyj": "2026-11-30T23:59:59+05:00"},
     [("Ответить до 30.11", "s1-ser")]),
    ({}, []),
    # «Управляющий тоже видит» убрана - копия управляющему меток администратору не даёт
    ({"kopiya_upr": '["grubost"]'}, []),
    ({"kopiya_upr": ["opasnyj"]}, []),
    ({"kopiya_upr": "[]"}, []),
    ({"kopiya_upr": None}, []),
    ({"kopiya_upr": "битый json"}, []),
    ({"tema": "Грубость"}, [("Грубость", "s1-tema")]),
    ({"tema": "   "}, []),
    ({"ushel": 1, "put": "плохой"}, [("Ушёл к другим", "s1-hi")]),      # красный
    ({"put": "плохой"}, [("Может уйти", "s1-hi")]),
    ({"put": "хороший"}, []),
    ({"srok": SROK_VCHERA, "kopiya_upr": '["lechenie"]', "tema": "Лечение", "put": "плохой"},
     [("Просрочено с 28.11", "s1-hi"), ("Лечение", "s1-tema"), ("Может уйти", "s1-hi")]),
])
def test_04_metki_administratora(polya, ozhidaemo):
    assert tm(**polya) == ozhidaemo


def test_05_metki_na_stranice_v_poryadke_spiska(chistyj):
    s_kopiej = zadacha(tekst="КОПИЯ отзыв", data="2026-11-28", srok=SROK_ZAVTRA, kopiya_upr='["grubost"]', ushel=1, zvezd=1,
                       temy_nazvaniya='["Грубость персонала"]')
    mozhet = zadacha(tekst="МОЖЕТ отзыв", data="2026-11-28", srok=SROK_ZAVTRA)
    horoshij = zadacha(tekst="ХОРОШИЙ отзыв", put="хороший", zvezd=5, data="2026-11-28", srok=SROK_ZAVTRA)
    ne_pro_nas = zadacha(tekst="НЕНАШ отзыв", put="не про нас", ne_pro_nas=1, data="2026-11-28", srok=SROK_ZAVTRA)
    html = spisok_adm(chistyj)
    assert metki_stroki(html, s_kopiej) == [("Ответить до 29.11", "s1-ser"),          # без «Управляющий тоже видит»
                                            ("Грубость персонала", "s1-tema"), ("Ушёл к другим", "s1-hi")]
    assert metki_stroki(html, mozhet) == [("Ответить до 29.11", "s1-ser"), ("Может уйти", "s1-hi")]
    assert metki_stroki(html, horoshij) == [("Ответить до 29.11", "s1-ser")]      # в подгруппе «Хорошие» плашки «Хороший отзыв» нет
    assert ("Не про нас", "s1-tema") in metki_stroki(html, ne_pro_nas)


def test_06_pro_chto_sut_ili_tema_i_nachalo(chistyj):
    dlinnyj = "Очень долго ждал приёма у врача и никто не предупредил о задержке, администратор молчал " * 2
    zadacha(tekst="БЕЗСУТИ текст отзыва", data="2026-11-28", srok=SROK_ZAVTRA, temy_nazvaniya='["Ожидание"]')
    zadacha(tekst="СУТЬ-ТЕКСТ полный", data="2026-11-28", srok=SROK_ZAVTRA, temy_nazvaniya='["Ожидание"]',
            sut_kratko="Ждал приёма целый час")
    zadacha(tekst=dlinnyj, data="2026-11-28", srok=SROK_ZAVTRA)
    zadacha(tekst="", data="2026-11-28", srok=SROK_ZAVTRA, zvezd=1)
    html = spisok_adm(chistyj)
    assert 'class="nachalo pro-chto">Ожидание: БЕЗСУТИ текст отзыва<' in stroka_html(html, "БЕЗСУТИ")
    s = stroka_html(html, "Ждал приёма целый час")
    assert 'class="nachalo pro-chto">Ждал приёма целый час<' in s and "СУТЬ-ТЕКСТ" not in s    # суть вместо первых слов
    assert "Очень долго ждал приёма" in html and dlinnyj.strip() not in html and "…" in html      # начало обрезано
    assert 'class="nachalo pro-chto">Отзыв без текста<' in html


def test_07_krasnye_gruppy_vyshe_chislo_krasnym(chistyj):
    zadacha(tekst="ОТУПР жёлтый", data="2026-11-27", peredal="управляющий", srok=SROK_ZAVTRA,
            peredano_kogda="2026-11-28T10:00:00+05:00", peredano_kommentarij="Свяжитесь")
    zadacha(tekst="НОВЫЙ жёлтый", data="2026-11-28", srok=SROK_ZAVTRA)
    zadacha(tekst="ПРОСРОЧЕН красный", data="2026-11-26", srok=SROK_VCHERA)
    starye(2)
    html = spisok_adm(chistyj)
    kody = re.findall(r'<section class="spisok-upr[^"]*" id="spisok-([a-z-]+)"', html)
    # порядок постоянный - помощь, просрочено, новые, старые; переданные управляющим - серым, в нижний блок
    assert kody == ["prosrocheno", "novye", "starye", "ot-upravlyayushchego"]
    assert klass_scheta(html, "prosrocheno") == "s1-hi"
    for kod in ("ot-upravlyayushchego", "novye", "starye"):
        assert klass_scheta(html, kod) == "s1-ser"
    assert 'spisok-zagolovok est-krasnye' in razdel(html, "prosrocheno")
    assert 'spisok-zagolovok spokojnyj' in razdel(html, "novye")


def test_08_krasnye_stroki_vyshe_vnutri_spiska(chistyj):
    pozdnij = zadacha(tekst="ПОЗДНИЙ жёлтый", data="2026-11-27", peredal="управляющий", srok=SROK_ZAVTRA,
                      peredano_kogda="2026-11-28T10:00:00+05:00", peredano_kommentarij="а")
    rannij = zadacha(tekst="РАННИЙ красный", data="2026-11-27", peredal="управляющий", srok=SROK_VCHERA,
                     peredano_kogda="2026-11-28T08:00:00+05:00", peredano_kommentarij="б")
    html = spisok_adm(chistyj)
    # просроченная от управляющего уходит в «Просрочено» (раньше
    # оставалась в «От управляющего» выше прочих); «От управляющего» - серым
    assert stroki_ids(html, "ot-upravlyayushchego") == [pozdnij] and stroki_ids(html, "prosrocheno") == [rannij]
    assert klass_scheta(html, "ot-upravlyayushchego") == "s1-ser"
    assert ("Просрочено с 28.11", "s1-hi") in metki_stroki(html, rannij) and ("от управляющего", "s1-ser") in metki_stroki(html, rannij)


def test_09_bez_vnutrennih_kodov_i_ekranirovanie(chistyj):
    zadacha(tekst="<b>ЖИРНЫЙ</b> текст", kopiya_upr='["grubost","lechenie","rukovodstvo","predlozhenie","opasnyj"]',
            opasnyj='["vred","soglasie","ugroza","chek","sterilnost"]', temy_nazvaniya='["<i>тема</i>"]',
            pomoshch_seychas=1, srok=SROK_SEGODNYA, ne_razobran=1, prosit_svyaz=1, ushel=1)
    html = spisok_adm(chistyj)
    for kod in ("kopiya_upr", "opasnyj", "pomoshch_seychas", "prosit_svyaz", "vred", "soglasie", "ugroza", "sterilnost",
                "grubost", "lechenie", "rukovodstvo", "predlozhenie", "ne_razobran", "ushel"):
        assert kod not in html, kod
    assert "ИИ не обработал" in html and "Управляющий тоже видит" not in html        # слова вместо кодов; метка убрана
    assert "<b>ЖИРНЫЙ" not in html and "&lt;b&gt;ЖИРНЫЙ" in html
    assert "<i>тема" not in html and "&lt;i&gt;тема" in html


def test_10_chuzhaya_klinika_ne_popadaet_v_spiski(chistyj):
    zadacha(tekst="СВОЙ новый", data="2026-11-28", srok=SROK_ZAVTRA)
    zadacha(tekst="ЧУЖОЙ просрочен", klinika_id=2, data="2026-11-26", srok=SROK_VCHERA)
    zadacha(tekst="ЧУЖОЙ передан", klinika_id=2, peredal="управляющий", srok=SROK_ZAVTRA,
            peredano_kogda="2026-11-28T10:00:00+05:00", peredano_kommentarij="чужое")
    html = spisok_adm(chistyj)
    assert schet(html, "novye") == 1
    assert "ЧУЖОЙ" not in html and 'id="spisok-prosrocheno"' not in html and 'id="spisok-ot-upravlyayushchego"' not in html


def test_11_stili_i_karta_po_shchelchku(chistyj):
    oid = zadacha(tekst="КАРТА отзыв", data="2026-11-28", srok=SROK_ZAVTRA)
    html = spisok_adm(chistyj)
    assert html.count('href="/static/upravlyayushchij.css"') == 1                       # стиль списков общий с управляющим
    assert f'<a class="stroka stroka-upr" href="/otzyv/{oid}"' in html
    assert "form" not in razdel(html, "novye")                                          # работа с отзывом - только в карточке
    assert chistyj.get(f"/otzyv/{oid}").status_code == 200
