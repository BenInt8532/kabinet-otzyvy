"""Правки после демо: строки списков задач, цвета, просроченные, пустые группы.

«На площадке ответа нет» и в строке списка задач (обе роли).
«Ответ изменён, но не сохранён» красным.
Просроченная задача от управляющего - в «Просрочено» главной, в красной рамке.
"""
from __future__ import annotations

import json
import re
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import metki, obshchee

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


def upr(kl):
    assert vojti(kl, 1, "управляющий", PAROL_UPRAV).status_code == 303


def adm(kl):
    assert vojti(kl, 1, "администратор", PAROL_ADMIN).status_code == 303


def stroka_spiska(t: str, otzyv_id: int) -> str:
    """Кусок страницы - строка списка со ссылкой на отзыв (до следующей ссылки на другой отзыв)."""
    i = t.index(f'href="/otzyv/{otzyv_id}"')
    j = t.find('href="/otzyv/', i + 10)
    return t[i:j if j > 0 else len(t)]


# ---------- «На площадке ответа нет» в строке списка задач ----------

def test_v20_net_na_ploshchadke_v_stroke_administratora(kl, okruzhenie):
    """«На площадке ответа нет» в строке - красная метка, как предупреждение в карточке."""
    baza = okruzhenie["baza"]
    est = dobavit_zadachu(baza, tekst="ВЕРНУЛАСЬ задача", data="2026-12-08", net_na_ploshchadke="2026-12-09")
    net = dobavit_zadachu(baza, tekst="ОБЫЧНАЯ задача", data="2026-12-08")
    adm(kl)
    t = kl.get("/spisok").text
    s = stroka_spiska(t, est)
    assert '<span class="metka-upr s1-hi">На площадке ответа нет</span>' in s
    assert "На площадке ответа нет" not in stroka_spiska(t, net)
    assert "На площадке ответа нет" in stroka_spiska(kl.get("/spisok/vse").text, est)


def test_v20_net_na_ploshchadke_v_stroke_upravlyayushchego(kl, okruzhenie):
    baza = okruzhenie["baza"]
    est = dobavit_zadachu(baza, tekst="ВЕРНУЛАСЬ у управляющего", data="2026-12-08", komu="upravlyayushchij",
                          net_na_ploshchadke="2026-12-09")
    upr(kl)
    assert "На площадке ответа нет" in stroka_spiska(kl.get("/upravlyayushchij/vse").text, est)


def test_v20_metka_tolko_u_otkrytoj():
    polya = {"net_na_ploshchadke": "2026-12-09", "status": "otkryta"}
    assert metki.metka_net_na_ploshchadke(polya)["tekst"] == "На площадке ответа нет"
    assert metki.metka_net_na_ploshchadke(polya)["klass"] == "s1-hi"
    assert metki.metka_net_na_ploshchadke({**polya, "status": "otvechena"}) is None
    assert metki.metka_net_na_ploshchadke({"status": "otkryta"}) is None


# ---------- «Ответ изменён, но не сохранён» красным ----------

def test_v21_ne_sohraneno_krasnym(kl, okruzhenie):
    """«Ответ изменён, но не сохранён» - цвета красной метки .s1-hi."""
    from kabinet import nastrojki
    oid = dobavit_zadachu(okruzhenie["baza"], tekst="Отзыв для правки", data="2026-12-08")
    adm(kl)
    t = kl.get(f"/otzyv/{oid}").text
    assert '<p class="preduprezhdenie krasnoe" data-ne-sohraneno role="alert" hidden>Ответ изменён, но не сохранён.' in t
    css = (nastrojki.KOREN / "kabinet" / "static" / "stil.css").read_text(encoding="utf-8")
    assert ".preduprezhdenie.krasnoe { background: #d92c2c; color: #ffffff; }" in css
    assert ".s1-hi { background: #d92c2c; color: #ffffff; }" in css               # цвет уже есть в кабинете


# ---------- просроченная задача от управляющего - в «Просрочено» ----------

def test_v22_prosrochennaya_ot_upravlyayushchego(kl, okruzhenie):
    """Каждый просроченный отзыв - в красной рамке, в какой бы группе он ни стоял; от управляющего - тоже в
    просроченных: на главной она в «Просрочено» с серой пометкой «от управляющего»; на «Все задачи» групп «Просрочено»
    нет - там она в «От управляющего»; везде в красной рамке и с красной «Просрочено»."""
    oid = dobavit_zadachu(okruzhenie["baza"], tekst="ПРОСРОЧЕНА от управляющего", data="2026-12-05",
                          peredal="управляющий", peredano_kogda="2026-12-06T10:00:00+05:00",
                          peredano_kommentarij="Ответьте", srok="2026-12-07T23:59:59+05:00")
    adm(kl)
    for put, gruppa_kod in (("/spisok", "prosrocheno"), ("/spisok/vse", "ot-upravlyayushchego")):
        t = kl.get(put).text
        i = t.index(f'id="spisok-{gruppa_kod}"')
        j = t.find('id="spisok-', i + 10)
        gruppa = t[i:j if j > 0 else len(t)]
        assert f'<a class="stroka stroka-upr prosrochen" href="/otzyv/{oid}"' in gruppa, put
        assert t.count(f'href="/otzyv/{oid}"') == 1, put                       # в группах задач - только в этой
        assert '<span class="metka-upr s1-hi">Просрочено с 08.12</span>' in stroka_spiska(t, oid), put
    assert '<span class="metka-upr s1-ser">от управляющего</span>' in stroka_spiska(kl.get("/spisok").text, oid)


# ---------- «Старых отвечено за последние 7 дней» у управляющего - ссылка ----------

def test_p32_starye_otvecheno_ssylka_u_upravlyayushchego(kl, okruzhenie):
    """Число = строкам списка = заголовку; ноль - не ссылка; то же число, что у администратора в «За неделю»."""
    baza = okruzhenie["baza"]
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    assert "<p>Старых отвечено за последние 7 дней: 0</p>" in t                      # ноль - не ссылка
    oid = dobavit_zadachu(baza, tekst="СТАРЫЙ отвечен", data="2026-10-01", staryj=1, novyj=0, status="otvechena",
                          zakryl="администратор", zakryto="2026-12-09T10:00:00+05:00",
                          opublikovano_kogda="2026-12-09T10:00:00+05:00")
    dobavit_zadachu(baza, tekst="СТАРЫЙ давно", data="2026-10-01", staryj=1, novyj=0, status="otvechena",
                    zakryl="администратор", zakryto="2026-11-20T10:00:00+05:00")
    t = kl.get("/upravlyayushchij").text
    ssylka = '<a class="chislo-ssylka" href="/upravlyayushchij/otzyvy?vid=starye_otvecheno&amp;period=mesyac">1</a>'
    assert f"<p>Старых отвечено за последние 7 дней: {ssylka}</p>" in t
    s = kl.get("/upravlyayushchij/otzyvy", params={"vid": "starye_otvecheno", "period": "mesyac"}).text
    assert "Старых отвечено (1) — последние 7 дней" in s and f'href="/otzyv/{oid}"' in s and s.count('href="/otzyv/') == 1
    kl.get("/vyhod")
    adm(kl)
    assert 'data-chislo="starye">1</a>' in kl.get("/spisok").text                   # у администратора то же число


# ---------- пустые группы списков задач не показываются; на дашборде числа на местах ----------

def test_v36_pustye_gruppy_ne_pokazyvayutsya(kl, okruzhenie):
    """В списках задач пустые группы не показываются (пример - «От управляющего (0)» на «Все задачи»); на главной строки
    чисел остаются, ноль - обычный текст."""
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="ПЛОХОЙ открытый", data="2026-12-09", put="плохой")
    adm(kl)
    for put in ("/spisok/vse", "/spisok"):
        t = kl.get(put).text
        assert 'id="spisok-ot-upravlyayushchego"' not in t and "От управляющего (0)" not in t, put
        assert f'href="/otzyv/{oid}"' in t, put
    vse = kl.get("/spisok/vse").text
    assert 'id="spisok-horoshie"' not in vse and 'id="spisok-plohie"' in vse
    assert "Старых отвечено</div>" in kl.get("/spisok").text and '<span data-chislo="starye">0</span>' in kl.get("/spisok").text   # плитки; числа - на месте
    kl.get("/vyhod")
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    assert "<p>Старых отвечено за последние 7 дней: 0</p>" in t and "Повысили оценку после ответа: 0" in t


# ---------- «Удалено с площадки за 7 дней: N (плохих X, хороших Y)» в «Требует вашего внимания» ----------

def _udalen(baza, kogda, **polya):
    import sqlite3
    from contextlib import closing
    oid = dobavit_zadachu(baza, data="2026-11-20", **polya)
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        conn.execute("UPDATE otvety SET udalen_kogda = ? WHERE otzyv_id = ?", (kogda, oid))
    return oid


def obzor(t: str) -> str:
    i = t.index('id="obzor"')
    return t[i:t.index("</section>", i)]


def test_v34_udaleno_za_7_dnej_u_upravlyayushchego(kl, okruzhenie):
    """Строка только при N > 0; число - ссылка на те же отзывы; плохой / хороший - по разбору текста."""
    baza = okruzhenie["baza"]
    upr(kl)
    assert "Удалено с площадки за 7 дней" not in kl.get("/upravlyayushchij").text
    plohoj = _udalen(baza, "2026-12-09T06:00:00+05:00", tekst="Удалён плохой", put="плохой", zvezd=1)
    horoshij = _udalen(baza, "2026-12-04T06:00:00+05:00", tekst="Удалён хороший", put="хороший", zvezd=5, status="otvechena")
    _udalen(baza, "2026-11-25T06:00:00+05:00", tekst="Удалён давно", put="плохой")                 # раньше 7 дней
    prochij = _udalen(baza, "2026-12-08T06:00:00+05:00", tekst="Удалён прочий", put="не про нас")
    t = kl.get("/upravlyayushchij").text
    # строки «Удалено с площадки за 7 дней» в «Требует вашего внимания» больше нет; в статистике - одно число за период
    # (месяц: все четыре), ссылка - на свёрнутый список «Удалённые с площадки» внизу страницы
    assert "Удалено с площадки за 7 дней" not in t and 'id="udaleno-nedelya"' not in t
    assert ('Удалено с площадки: <a class="chislo-ssylka" href="#spisok-udalennye" data-chislo="udaleno">4</a>') in obzor(t)
    niz = t[t.index('id="spisok-udalennye"'):]
    assert re.search(r'id="spisok-udalennye">\s*<details>', t) and "Удалённые с площадки" in niz
    assert niz.count('href="/otzyv/') == 4 and t.index('id="spisok-vypolneno"') < t.index('id="spisok-udalennye"')
    s = kl.get("/upravlyayushchij/izmeneniya", params={"vid": "udaleny", "okno": "7"}).text
    assert "Отзывов удалено с площадки (3) — последние 7 дней" in s and "с 04.12.2026 по 10.12.2026" in s
    for oid in (plohoj, horoshij, prochij):
        assert f'href="/otzyv/{oid}"' in s
    assert s.count('href="/otzyv/') == 3
    # без okno - прежний список за период (30 дней): там и давний
    assert "Отзывов удалено с площадки (4)" in kl.get("/upravlyayushchij/izmeneniya", params={"vid": "udaleny"}).text
