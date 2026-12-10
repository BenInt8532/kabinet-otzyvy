"""Порядок дашборда управляющего, «Обзор за период» с плитками и графиками, таблица «На что жалуются и почему уходят» со
страницей-фильтром, «Что хвалят», полосы слева, маркеры списков, «Все отзывы клиники» обеих ролей.

Сначала цифры за период (графиками), потом «Требует вашего внимания», «Чего не хватает», «На что жалуются», «Кто
уходит». Заголовок «Обзор за период» с кнопками периода в
той же строке; числа таблицы - ссылки на отзывы; хорошие отзывы - плитка и «Что хвалят»; «Просмотреть все отзывы» без
блоков дашборда, «Без ответа» / «Отвеченные» -> «Плохие» / «Хорошие» по дате отзыва.
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import razdel, schet, stroki_ids, vidimo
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


def upr(kl):
    assert vojti(kl, 1, "управляющий", PAROL_UPRAV).status_code == 303


def adm(kl):
    assert vojti(kl, 1, "администратор", PAROL_ADMIN).status_code == 303


def vidimyj(t: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t)))


def bez_adresov(t: str) -> str:
    return re.sub(r'href="[^"]*"', "", t)


def obzor(t: str) -> str:
    i = t.index('id="obzor"')
    return t[i:t.index("</section>", i)]


def kto(*imena):
    return json.dumps({"razbor": {"kto": [{"kak_v_otzyve": i, "status": "naiden"} for i in imena]}}, ensure_ascii=False)


def nabor(baza) -> dict:
    """Плохие с темами и уходом, хорошие с темами похвал и именами, опасный у управляющего."""
    och = {"temy": '["ochered"]', "temy_nazvaniya": '["Очередь"]'}
    kach = {"temy": '["kachestvo"]', "temy_nazvaniya": '["Плохой результат лечения"]'}
    return {
        "och1": dobavit_zadachu(baza, tekst="Очередь ОДИН", data="2026-12-08", **och),
        "och2": dobavit_zadachu(baza, tekst="Очередь ДВА ушёл", data="2026-12-01", ushel=1, **och),
        "kach1": dobavit_zadachu(baza, tekst="Лечение ОДИН", data="2026-11-25", **kach),
        "kach2": dobavit_zadachu(baza, tekst="Лечение ДВА", data="2026-11-20", status="otvechena",
                                 opublikovano_kogda="2026-11-21T10:00:00+05:00", srok="2026-11-21T23:59:59+05:00", **kach),
        "kach3": dobavit_zadachu(baza, tekst="Лечение ТРИ", data="2026-11-18", srok="2026-11-19T23:59:59+05:00", **kach),
        "hor1": dobavit_zadachu(baza, put="хороший", zvezd=5, tekst="Хвалим ОДИН", data="2026-12-09",
                                temy_pohvaly='["kachestvo_lecheniya", "obshchenie"]', syroe=kto("Динара")),
        "hor2": dobavit_zadachu(baza, put="хороший", zvezd=5, tekst="Хвалим ДВА", data="2026-12-02", status="otvechena",
                                opublikovano_kogda="2026-12-03T10:00:00+05:00", temy_pohvaly='["kachestvo_lecheniya", "neizvestnaya_pohvala"]',
                                syroe=kto("Динары")),
        "opas": dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Опасный ОТКРЫТ", data="2026-12-09", opasnyj='["vred"]',
                                kopiya_upr='["opasnyj"]'),
        "davno": dobavit_zadachu(baza, tekst="Давний вне месяца", data="2026-09-01", **kach),
    }


# ---------- порядок блоков ----------

def test_01_poryadok_blokov(kl, okruzhenie):
    nabor(okruzhenie["baza"])
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    # порядок: жалобы, нехватка, «Сотрудники» (части «Кого хвалят» / «Кого ругают»),
    # «Выполнено важное за неделю» последним; кнопка «Просмотреть все отзывы» - под «Статистикой», перед вниманием.
    # Пустые части блока внимания не выводятся - в порядке только те, что есть в nabor
    metki = ['id="ssylki-razdelov"', "<h2>Статистика за период</h2>", 'id="spisok-vnimanie"',
             *[m for m in ('id="spisok-otvetit"', 'id="spisok-razobrat"', 'id="spisok-prosrocheno-admin"') if m in t],
             'id="spisok-zhaloby"', 'id="spisok-nehvatka"',
             'id="spisok-sotrudniki"', 'id="spisok-kogo_hvalyat"', 'id="spisok-kogo_rugayut"', 'id="spisok-vypolneno"']
    poz = [t.index(m) for m in metki]
    assert poz == sorted(poz), [m for m, _ in sorted(zip(metki, poz), key=lambda p: p[1])]
    # части - внутри блока «Сотрудники»; блока «Что хвалят» и кнопки «Сотрудники: на кого жалуются» нет
    s = t[t.index('id="spisok-sotrudniki"'):t.index('id="spisok-vypolneno"')]
    assert '<span class="spisok-nazvanie">Сотрудники</span>' in s
    assert 'id="spisok-kogo_hvalyat"' in s and 'id="spisok-kogo_rugayut"' in s
    assert 'id="spisok-hvalyat"' not in t and "Что хвалят" not in t and "на кого жалуются" not in t
    o = obzor(t)
    assert "<details" not in o                                                   # шапка не свёрнута
    for vnutri in ("Работа администратора", "Все новые: ответили в срок", "Просрочено сейчас:",
                   "Старые отзывы (до подключения) без ответа:",
                   'id="grafik-nedeli"', 'id="grafik-hvalyat"', 'id="grafik-zhaloby"', 'class="plitki"'):
        assert vnutri in o, vnutri
    for ubrano in ("Кто уходит и почему", "Отзывы под риском", "Под риском ухода", "Цифры за период", "Мерила"):
        assert ubrano not in t, ubrano


# ---------- шапка и плитки ----------

def test_02_shapka_obzora_i_period(kl, okruzhenie):
    nabor(okruzhenie["baza"])
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    # кнопки периода - в липкой полосе прямо над «Статистикой за период» (не внутри блока: sticky держится только в
    # родителе), полоса - прямой ребёнок main, одна на странице
    polosa = t[t.index('<div class="lipkij-period" id="period-polosa">'):t.index("</nav>", t.index('id="period-polosa"'))]
    assert 'aria-label="Период"' in polosa and t.count('aria-label="Период"') == 1
    assert re.search(r'<a class="b main" href="\?period=mesyac" aria-current="page">Месяц</a>', polosa)
    assert t.index('id="period-polosa"') < t.index('id="obzor"') and 'aria-label="Период"' not in obzor(t)
    main = t[t.index('<main class="soderzhimoe'):t.index('id="period-polosa"')]
    assert "<section" not in main and "<details" not in main and main.count("<div") == 1     # ребёнок main, не вложен
    assert "<h2>Статистика за период</h2>" in obzor(t)
    css = (nastrojki.KOREN / "kabinet" / "static" / "upravlyayushchij.css").read_text(encoding="utf-8")
    # полоса периода не липкая
    assert re.search(r"\.lipkij-period \{\s*position: static;", css)
    # за месяц (10.11-10.12): 5 плохих своих + опасный + 2 хороших = 8, плохих 6;
    # хорошие, плохие (и прочие, если есть) - сумма сходится с числом отзывов
    assert "За последние 30 дней (11.11–10.12): 8 отзывов: хороших 2, плохих 6 (75%)" in t          # ровно 30 дней (M-6)
    t = kl.get("/upravlyayushchij?period=kvartal").text
    assert "<h2>Статистика за период</h2>" in t                                       # заголовок постоянный
    assert "За последние 90 дней (12.09–10.12): 8 отзывов" in t                     # ровно 90 дней (M-6)
    # начало и конец в разных годах - даты с годом
    assert ("За последние 365 дней (11.12.2025–10.12.2026): 9 отзывов: хороших 2, плохих 7 (78%)"
            in kl.get("/upravlyayushchij?period=god").text)


def test_03_plitki_prostym_yazykom(kl, okruzhenie):
    upr(kl)
    v = vidimyj(obzor(kl.get("/upravlyayushchij").text))
    # основа плитки подписана, «ни одного ответа» больше не спорит с «Ответили на отзывы»;
    # основа в названии («Плохие: …»), нечего считать - словами, без прочерка
    assert "Плохие: ответили в срок Новых плохих отзывов с ответом или вышедшим сроком не было" in v
    assert "ни одного ответа" not in v and 'class="plitka-chislo">—<' not in obzor(kl.get("/upravlyayushchij").text)
    assert "нет данных за период" not in v
    assert "Все новые: ответили в срок — новых отзывов с ответом или вышедшим сроком за период не было" in v
    assert "Опасные отзывы без ответа 0" in v
    nabor(okruzhenie["baza"])
    t = kl.get("/upravlyayushchij").text
    v = vidimyj(obzor(t))
    # те же числа, что прежние мерила: в срок - плохие задачи администратора с решённым сроком (kach2 в срок, kach3 просрочен)
    assert "Плохие: ответили в срок 1 из 2" in v
    assert "Ответили на отзывы все отзывы за период: на плохие 1 из 6 на хорошие 1 из 2" in v
    assert "Опасные отзывы без ответа 1" in v and '<div class="plitka plitka-opasnye krasnaya">' in t
    assert "Хорошие отзывы 2 за период, ответили на 1" in v
    for slovo in ("Мерила", "Скорость", "Охват", "Опасные без внимания"):
        assert slovo not in t, slovo


def test_04_plitki_te_zhe_chisla_chto_svodka(kl, okruzhenie):
    from kabinet import svodka
    from svodka_pomoshch import soedinenie
    nabor(okruzhenie["baza"])
    with soedinenie(okruzhenie["baza"]) as conn:
        r = svodka.za_period(conn, 1, "mesyac")
    m = r["merila"]
    upr(kl)
    v = vidimyj(obzor(kl.get("/upravlyayushchij").text))
    assert f"Плохие: ответили в срок {m['skorost']['x']} из {m['skorost']['y']}" in v
    assert (f"на плохие {m['ohvat']['plohie']['x']} из {m['ohvat']['plohie']['y']} "
            f"на хорошие {m['ohvat']['horoshie']['x']} из {m['ohvat']['horoshie']['y']}") in v
    assert f"Опасные отзывы без ответа {m['opasnye_bez_vnimaniya']['n']}" in v


# ---------- графики без библиотек ----------

def test_05_grafik_po_nedelyam(kl, okruzhenie):
    nabor(okruzhenie["baza"])
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    g = t[t.index('id="grafik-nedeli"'):t.index("</figure>", t.index('id="grafik-nedeli"'))]
    nedeli = re.findall(r'<g class="nedelya" data-s="([\d-]+)" data-horoshih="(\d+)" data-plohih="(\d+)" '
                        r'data-otvecheno="(\d+)" data-bez-otveta="(\d+)" data-zakryto="(\d+)">', g)
    # календарные недели пн-вс, крайние обрезаны периодом 11.11-10.12 (ровно 30 дней)
    assert [n[0] for n in nedeli] == ["2026-11-11", "2026-11-16", "2026-11-23", "2026-11-30", "2026-12-07"]
    assert [(int(n[1]), int(n[2])) for n in nedeli] == [(0, 0), (0, 2), (0, 1), (1, 1), (1, 2)]
    # вниз - те же отзывы по ответу (kach2 и hor2 отвечены)
    assert [(int(n[3]), int(n[4])) for n in nedeli] == [(0, 0), (1, 1), (0, 1), (1, 1), (0, 3)]
    # легенда - простые подписи с итогами периода; отвечено + без ответа = хорошие + плохие;
    # пункт легенды - span.punkt (nowrap): на 390 px «Отвечено — 2» не рвётся на две строки
    assert ('<p class="legenda"><span class="punkt"><span class="kv kv-h"></span>Хорошие — 2</span> '
            '<span class="punkt"><span class="kv kv-p"></span>Плохие — 6</span> '
            '<span class="punkt"><span class="kv kv-o"></span>Отвечено — 2</span> '
            '<span class="punkt"><span class="kv kv-z"></span>Закрыто без ответа — 0</span> '   # три части
            '<span class="punkt"><span class="kv kv-b"></span>Без ответа — 6</span></p>') in g
    assert "shkala" not in g and "setka" not in g                                # шкалы нет
    assert re.search(r'<svg class="stolbiki" viewBox="0 0 50 200" preserveAspectRatio="none"', g)
    assert '<line class="os" x1="0" y1="100" x2="50" y2="100"' in g             # ось посередине
    assert "11.11" in g and "07.12" in g                                         # подписи недель
    # самая высокая неделя (1 + 2 = 3) - во всю высоту: плохие 67, хорошие 33
    assert '<rect class="chast-p" x="41" y="33" width="8" height="67">' in g and '<rect class="chast-h" x="41" y="0" width="8" height="33">' in g
    # вниз та же высота (100): без ответа 100 у оси, отвечено 0 - дальше от оси
    assert '<rect class="chast-b" x="41" y="100" width="8" height="100">' in g and '<rect class="chast-o" x="41" y="200" width="8" height="0">' in g
    # неделя 16.11: плохих 2 (у оси, вверх), отвечено 1 и без ответа 1 - серый у оси, оранжевый под ним
    assert '<rect class="chast-b" x="11" y="100" width="8" height="33">' in g and '<rect class="chast-o" x="11" y="133" width="8" height="34">' in g
    # порядок слоёв в каждой неделе: плохие, хорошие (вверх от оси), без ответа, отвечено (вниз от оси)
    for gr in re.findall(r'<g class="nedelya".*?</g>', g, re.S):
        assert re.findall(r'<rect class="(chast-\w)"', gr) == ["chast-p", "chast-h", "chast-b", "chast-z", "chast-o"]   # «закрыто без ответа» между
    css = (nastrojki.KOREN / "kabinet" / "static" / "upravlyayushchij.css").read_text(encoding="utf-8")
    for pravilo in ("svg .chast-p { fill: #d9625a; }", "svg .chast-h { fill: #2f9e5b; }",       # красный у оси, зелёный дальше
                    "svg .chast-b { fill: #9aa5ad; }", "svg .chast-o { fill: #c3ccd2; }", "svg .chast-z { fill: #5f6b76; }",       # серый у оси, оранжевый дальше
                    ".kv-p { background: #d9625a; }", ".kv-h { background: #2f9e5b; }",
                    ".kv-b { background: #9aa5ad; }", ".kv-o { background: #c3ccd2; }"):
        assert pravilo in css, pravilo
    for vneshnee in ('src="http', "cdn", "chart.js", "<canvas", "style="):
        assert vneshnee not in t.lower(), vneshnee
    t_god = kl.get("/upravlyayushchij?period=god").text
    n_god = re.findall(r'<g class="nedelya" data-s=', t_god)
    assert 52 <= len(n_god) <= 54
    podpisi = re.search(r'<div class="podpisi-nedel">(.*?)</div>', t_god, re.S).group(1)
    assert len(re.findall(r"<span>\d\d\.\d\d</span>", podpisi)) <= 6             # подписей немного - читается на телефоне


def test_06_grafik_o_chem_zhaluyutsya(kl, okruzhenie):
    nabor(okruzhenie["baza"])
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    g = t[t.index('id="grafik-zhaloby"'):t.index("</figure>", t.index('id="grafik-zhaloby"'))]
    polosy = re.findall(r'data-tema="([^"]+)" data-chislo="(\d+)">.*?<rect class="polosa-zalivka" width="(\d+)"', g, re.S)
    assert polosy == [("Плохой результат лечения", "3", "100"), ("Очередь", "2", "67"), ("Тема не определена", "1", "33")]


# ---------- таблица и страница-фильтр ----------

def stroka_tablicy(t: str, tema: str) -> dict:
    i = t.index(f'<tr data-tema="{tema}">')
    tr = t[i:t.index("</tr>", i)]
    return {k: (int(n), ssylka) for k, ssylka, n in
            re.findall(r'<td class="([\w-]+)"[^>]*>(?:<a class="chislo-ssylka" href="([^"]+)">)?(\d+)', tr)}


def test_07_tablica_o_chem_zhaluyutsya_i_kto_uhodit(kl, okruzhenie):
    i = nabor(okruzhenie["baza"])
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    r = razdel(t, "zhaloby")
    assert '<span class="spisok-nazvanie">На что жалуются и почему уходят</span>' in r and schet(t, "zhaloby") == 6
    # колонка «За год» рядом с «Жалоб»;
    # «Жалоб» / «За год» -> «За период» / «За 12 мес.»
    assert ("<th scope=\"col\">Тема</th><th scope=\"col\">За период</th><th scope=\"col\">За 12 мес.</th>"
            "<th scope=\"col\">Ушли к другим</th><th scope=\"col\">Могут уйти</th>") in r
    temy = re.findall(r'<tr data-tema="([^"]+)">', r)
    assert temy == ["Плохой результат лечения", "Очередь", "Тема не определена"]      # по жалобам
    kach = stroka_tablicy(r, "Плохой результат лечения")
    # за год 4: три за месяц + «Давний вне месяца» (01.09)
    assert {k: v[0] for k, v in kach.items()} == {"zhalob": 3, "za-god": 4, "ushli": 0, "mogut": 3}
    assert kach["ushli"][1] == ""                                                 # ноль - не ссылка
    assert "vid=god" in kach["za-god"][1] and "tema=kachestvo" in kach["za-god"][1]
    och = stroka_tablicy(r, "Очередь")
    assert {k: v[0] for k, v in och.items()} == {"zhalob": 2, "za-god": 2, "ushli": 1, "mogut": 1}
    # тема без кода: за год считается вместе с периодом (опасный открытый - плохой без темы)
    assert stroka_tablicy(r, "Тема не определена")["za-god"][0] == 1
    # метки «повторяется» и подписи про них нет; подпись про «За год» есть
    assert "повторяется" not in r.lower() and "«За 12 мес.» — за последние 12 месяцев" in r
    assert "темы без жалоб за период не показаны" in r
    assert "Ушли к другим (1)" in vidimo(r) and stroki_ids(t, "zhaloby") == [i["och2"]]
    assert "<details open" not in r[r.index('class="ushli-k-drugim"') - 20:]          # свёрнут (details без open)
    assert '<details class="ushli-k-drugim" id="ushli-k-drugim">' in r
    for kod in ("kachestvo", "ochered"):
        assert kod not in bez_adresov(t), kod


def test_08_chisla_tablicy_ravny_stranice_filtra(kl, okruzhenie):
    nabor(okruzhenie["baza"])
    upr(kl)
    for period in ("mesyac", "god"):
        t = kl.get(f"/upravlyayushchij?period={period}").text
        r = razdel(t, "zhaloby")          # блок «Что хвалят» с дашборда убран
        ssylki = re.findall(r'<a class="chislo-ssylka" href="([^"]+)">(\d+)</a>', r)
        assert len(ssylki) >= 6
        for adres, n in ssylki:
            adres = html.unescape(adres)
            assert f"period={period}" in adres
            f = kl.get(adres).text
            ids = re.findall(r'<a class="stroka stroka-upr(?: prosrochen)?" href="/otzyv/(\d+)"', f)
            assert len(ids) == int(n), (adres, n, ids)
            # «За год» - всегда 12 месяцев, остальные - выбранный период
            okno = "последние 12 месяцев" if "vid=god" in adres else r"последние \d+ дней"
            assert re.search(rf"<h1 id=\"zagolovok-filtra\">[^<]+ \({n}\) — {okno}</h1>", f), adres


def test_09_stranica_filtra(kl, okruzhenie):
    i = nabor(okruzhenie["baza"])
    upr(kl)
    f = kl.get("/upravlyayushchij/otzyvy", params={"tema": "kachestvo", "vid": "mogut", "period": "mesyac"})
    assert f.status_code == 200
    t = f.text
    assert '<h1 id="zagolovok-filtra">Плохой результат лечения — могут уйти (3) — последние 30 дней</h1>' in t
    assert "← На главную" not in t                  # ссылки «назад» нет, есть меню в шапке
    ids = [int(x) for x in re.findall(r'<a class="stroka stroka-upr(?: prosrochen)?" href="/otzyv/(\d+)"', t)]
    assert set(ids) == {i["kach1"], i["kach2"], i["kach3"]} and i["davno"] not in ids
    assert "kachestvo" not in bez_adresov(t)
    t = kl.get("/upravlyayushchij/otzyvy", params={"tema": "ochered", "vid": "ushli"}).text
    assert "Очередь — ушли к другим (1) — последние 30 дней" in t
    t = kl.get("/upravlyayushchij/otzyvy", params={"tema": "nichego", "vid": "zhaloby"}).text
    assert "Отзывов нет" in t and "nichego" not in bez_adresov(t)
    assert kl.get("/upravlyayushchij/otzyvy", params={"tema": "ochered", "vid": "'; DROP"}).status_code == 404
    adm(kl)
    assert kl.get("/upravlyayushchij/otzyvy", params={"tema": "ochered", "vid": "zhaloby"}).status_code == 403


def test_09a_za_god_ne_zavisit_ot_perioda_i_filtr(kl, okruzhenie):
    """«За год» - жалобы темы за 12 месяцев при любом выбранном периоде; ссылка открывает эти отзывы."""
    i = nabor(okruzhenie["baza"])
    upr(kl)
    for period in ("mesyac", "kvartal", "god"):
        r = razdel(kl.get(f"/upravlyayushchij?period={period}").text, "zhaloby")
        assert stroka_tablicy(r, "Плохой результат лечения")["za-god"][0] == 4, period
    f = kl.get("/upravlyayushchij/otzyvy", params={"tema": "kachestvo", "vid": "god", "period": "mesyac"}).text
    assert '<h1 id="zagolovok-filtra">Плохой результат лечения — жалобы за год (4) — последние 12 месяцев</h1>' in f
    ids = {int(x) for x in re.findall(r'<a class="stroka stroka-upr(?: prosrochen)?" href="/otzyv/(\d+)"', f)}
    assert ids == {i["kach1"], i["kach2"], i["kach3"], i["davno"]}
    assert "← На главную" not in f                  # ссылка на главную не нужна


# ---------- хорошие отзывы ----------

def test_10_chto_hvalyat_i_kogo(kl, okruzhenie):
    i = nabor(okruzhenie["baza"])
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    # блока «Что хвалят» нет; темы похвал - зелёный график «За что хвалят» в «Обзоре»,
    # люди - часть «Кого хвалят» блока «Сотрудники»
    assert 'id="spisok-hvalyat"' not in t and "Что хвалят" not in t
    g = t[t.index('id="grafik-hvalyat"'):t.index("</figure>", t.index('id="grafik-hvalyat"'))]
    temy = re.findall(r'data-tema="([^"]+)" data-chislo="(\d+)"', g)
    assert temy == [("Качество лечения", "2"), ("Как общаются", "1")]       # неизвестный код не показан
    assert "neizvestnaya_pohvala" not in t and "kachestvo_lecheniya" not in bez_adresov(t)
    assert "Динар" not in g                                                        # в графике тем людей нет
    k = razdel(t, "kogo_hvalyat")
    # числа в шапке части нет; у человека - число со словом «похвала» в нужном падеже
    assert '<span class="spisok-nazvanie">Кого хвалят</span></summary>' in k
    kogo = re.findall(r'<span class="sotrudnik-imya">([^<]+)</span> <span class="v-skobkah">\(<span class="schet s1-ser">([^<]+)</span>\)', k)
    assert kogo == [("Динара", "2 похвалы")]                                    # падежи склеены, как на «Сотрудники»
    assert "больше — выше" not in k
    assert set(stroki_ids(t, "kogo_hvalyat")) == {i["hor1"], i["hor2"]}
    f = kl.get("/upravlyayushchij/otzyvy", params={"tema": "kachestvo_lecheniya", "vid": "hvalyat"}).text
    assert "Качество лечения — хвалят (2) — последние 30 дней" in f        # страница-фильтр осталась
    from kabinet import svodka                                                    # темы похвалы v3
    assert list(svodka.TEMY_POHVAL) == ["kachestvo_lecheniya", "bez_boli", "obshchenie", "obyasneniya", "skorost", "zapis",
                                        "chestnost", "tseny", "chistota_osnashchenie", "deti", "drugoe", "bez_konkretiki"]
    assert svodka.TEMY_POHVAL["chistota_osnashchenie"] == "Чистота и оснащение" and svodka.TEMY_POHVAL["obshchenie"] == "Как общаются"


# ---------- полосы слева ----------

def test_11_polosy_sleva(kl, okruzhenie):
    nabor(okruzhenie["baza"])
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    klassy = {kod: klass for klass, kod in re.findall(r'<section class="(spisok-upr [^"]+)" id="spisok-(\w+)"', t)}
    assert "srochnyj" in klassy["vnimanie"]                                     # опасный открыт - красное
    assert "srochnyj" not in klassy["sotrudniki"] and "srochnyj" not in klassy["nehvatka"]
    # новый порядок - у «Обзора за период» красной полосы нет никогда, даже с красной плиткой и просрочкой
    assert 'class="obzor blok"' in t and "obzor blok srochnyj" not in t
    css = (nastrojki.KOREN / "kabinet" / "static" / "upravlyayushchij.css").read_text(encoding="utf-8")
    # нейтральные блоки - серая полоса (была зелёной)
    assert re.search(r"\.spisok-upr:not\(\.chast\) > details \{ border-left: 5px solid #9aa5ad; \}", css)
    assert re.search(r"\.spisok-upr\.srochnyj:not\(\.chast\) > details \{ border-left-color: #d92c2c; \}", css)
    # вид «Статистики» - общий класс .blok (он же у «За неделю» администратора); полоса серая у всех
    assert re.search(r"\.blok \{[^}]*border-left: 5px solid #9aa5ad", css)
    assert not re.search(r"\.obzor[^{]*\{[^}]*border-left", css)                # своего цвета у «Статистики» нет
    # «Проверить» - рамка слева серая (среднее; даже если внутри красные метки), «Просрочено администратором» - красная
    # (пустая «Проверить» не выводится; класс части - в шаблоне)
    shablon = (nastrojki.KOREN / "kabinet" / "templates" / "_vnimanie.html").read_text(encoding="utf-8")
    assert '<section class="spisok-upr chast na-razbor seraya" id="spisok-razobrat">' in shablon
    assert re.search(r"\.spisok-upr\.chast\.seraya summary\.spisok-zagolovok \{ border-left: 5px solid #9aa5ad;", css)
    assert '<section class="spisok-upr chast prosrocheno-admin krasnaya" id="spisok-prosrocheno-admin">' in t


# ---------- маркеры списков не налезают на текст ----------

def test_12_markery_spiskov_s_otstupom():
    """У .body li / .side li точка-маркер стоит абсолютно у левого края (stil.css); правило, которое переопределяет
    padding у li, обязано оставить слева место под неё (было «padding: 2px 0» - точка на первой букве)."""
    papka = nastrojki.KOREN / "kabinet" / "static"
    for imya in ("stil.css", "upravlyayushchij.css"):
        css = (papka / imya).read_text(encoding="utf-8")
        for selektor, telo in re.findall(r"([^{}]*\bli)\s*\{([^}]*)\}", css):
            m = re.search(r"padding:\s*([^;]+);", telo)
            if not m:
                continue
            chasti = m.group(1).split()
            levyj = chasti[{1: 0, 2: 1, 3: 1, 4: 3}[len(chasti)]]
            assert int(re.sub(r"\D", "", levyj) or 0) >= 12, (imya, selektor.strip(), m.group(1))


# ---------- «Все отзывы клиники» ----------

def chasti_i_gruppy(t: str, id_spiska: str) -> dict:
    s = razdel(t, id_spiska)
    itog = {}
    # у управляющего части и группы - details, у администратора - div
    for chast in re.split(r'<(?:div|details) class="vse-chast" id="chast-', s)[1:]:
        kod = chast[:chast.index('"')]
        for gruppa in re.split(r'<(?:div|details) class="vse-gruppa[^"]*" id="gruppa-', chast)[1:]:
            g = gruppa[:gruppa.index('"')]
            zagolovok = re.search(r"<h3>([^<]+)</h3>", gruppa).group(1)
            stroki = re.findall(r'<a class="stroka stroka-upr(?: prosrochen)?" href="/otzyv/(\d+)">\s*<span class="data">([\d.]+)</span>', gruppa)
            itog[g] = (zagolovok, [(int(a), d) for a, d in stroki])
        itog[kod] = re.search(r"<h2>([^<]+)</h2>", chast).group(1)
    return itog


def test_13_vse_otzyvy_upravlyayushchego(kl, okruzhenie):
    i = nabor(okruzhenie["baza"])
    upr(kl)
    t = kl.get("/upravlyayushchij/vse", params={"period": "vse"}).text
    # число - у выбранных дат, не в заголовке
    assert "<h1>Все отзывы клиники</h1>" in t and '<p class="itogi" id="itogi-vse">С 01.09.2026 по 10.12.2026 найдено: 9</p>' in t
    for blok in ("vnimanie", "razobrat", "nehvatka", "zhaloby", "hvalyat", "ushli", "vypolneno"):
        assert f'id="spisok-{blok}"' not in t, blok
    # «Без ответа» / «Отвеченные» и внутри «Плохие» / «Хорошие» - выпадающие, всё свёрнуто;
    # «Плохие» - красная полоса, «Хорошие» - зелёная (классы gruppa-plohie / gruppa-horoshie)
    s = razdel(t, "vse")
    assert "<details open" not in s
    assert '<details class="vse-chast" id="chast-bez-otveta">' in s and '<details class="vse-chast" id="chast-otvechennye">' in s
    for ch in ("bez-otveta", "otvechennye"):
        assert f'<details class="vse-gruppa gruppa-plohie" id="gruppa-{ch}-plohie">' in s
        assert f'<details class="vse-gruppa gruppa-horoshie" id="gruppa-{ch}-horoshie">' in s
    assert "<summary><h2>Без ответа (7)</h2></summary>" in s and "<summary><h3>Плохие (6)</h3></summary>" in s
    css = (nastrojki.KOREN / "kabinet" / "static" / "stil.css").read_text(encoding="utf-8")
    assert re.search(r"\.gruppa-plohie, \.otzyv-plohoj \{ border-left: 5px solid #d92c2c; \}", css)
    assert re.search(r"\.gruppa-horoshie, \.otzyv-horoshij \{ border-left: 5px solid #2f9e5b; \}", css)
    g = chasti_i_gruppy(t, "vse")
    assert g["bez-otveta"] == "Без ответа (7)" and g["otvechennye"] == "Отвеченные (2)"
    assert g["idet-razbor"] == "Ждёт полного ответа (0)"                                   # третья часть
    assert g["bez-otveta-plohie"][0] == "Плохие (6)" and g["bez-otveta-horoshie"][0] == "Хорошие (1)"
    assert g["otvechennye-plohie"][0] == "Плохие (1)" and g["otvechennye-horoshie"][0] == "Хорошие (1)"
    assert g["bez-otveta-plohie"][1] == [(i["opas"], "09.12.2026"), (i["och1"], "08.12.2026"), (i["och2"], "01.12.2026"),
                                         (i["kach1"], "25.11.2026"), (i["kach3"], "18.11.2026"), (i["davno"], "01.09.2026")]
    for kod in ("bez-otveta-plohie", "otvechennye-plohie", "bez-otveta-horoshie"):
        daty = [datetime.strptime(d, "%d.%m.%Y") for _, d in g[kod][1]]
        assert daty == sorted(daty, reverse=True), kod                           # новые сверху, дата - первой в строке
    assert "otvechennye-prochie" not in g
    # галочки массовой передачи - только в «Без ответа»
    assert t.count("data-galochka") == 7 and t.index('id="spisok-vse"') < t.index('id="forma-peredat"')
    otvechennye = t[t.index('id="chast-otvechennye"'):]
    assert "data-galochka" not in otvechennye[:otvechennye.index("</section>")]
    # фильтр дат один везде - кнопки «Неделя / Месяц / Квартал / Год / Всё
    # время» (было: кнопок нет, ссылка «за всё время»); даты заполнены, «Всё время» - от самого раннего отзыва
    assert [n for n in re.findall(r'<a class="b(?: main)?" href="/upravlyayushchij/vse\?period=\w+"[^>]*>([^<]+)</a>', t)] == [
        "Неделя", "Месяц", "Квартал", "Год", "Всё время"]
    assert 'id="vse-s" name="s" value="2026-09-01"' in t and 'id="vse-po" name="po" value="2026-12-10"' in t
    assert re.search(r'<a class="b main" href="/upravlyayushchij/vse\?period=vse" id="za-vse-vremya" aria-current="page">Всё время</a>', t)
    assert "Только мои ответы" not in t                                       # переключатель - только у администратора
    t = kl.get("/upravlyayushchij/vse").text                                    # по умолчанию - 30 дней, поля заполнены
    assert "С 11.11.2026 по 10.12.2026 найдено: 8" in t and "Последние 30 дней" not in t
    assert 'id="vse-s" name="s" value="2026-11-11"' in t and 'id="vse-po" name="po" value="2026-12-10"' in t
    assert "Сбросить" not in t
    assert ">Найти</button>" in t and "Поиск по имени и словам отзыва (в выбранных датах)" in t
    # после смены дат подпись - из выбранных дат
    assert "С 01.12.2026 по 08.12.2026 найдено: 3" in kl.get("/upravlyayushchij/vse",
                                                              params={"s": "2026-12-01", "po": "2026-12-08"}).text
    t = kl.get("/upravlyayushchij/vse", params={"s": "2026-12-01", "po": "2026-12-08"}).text
    assert set(stroki_ids(t, "vse")) == {i["och1"], i["och2"], i["hor2"]}
    t = kl.get("/upravlyayushchij/vse", params={"q": "лечение", "period": "vse"}).text
    assert set(stroki_ids(t, "vse")) == {i["kach1"], i["kach2"], i["kach3"]}


def test_14_vse_otzyvy_administratora(kl, okruzhenie):
    i = nabor(okruzhenie["baza"])
    dobavit_zadachu(okruzhenie["baza"], put="не про нас", ne_pro_nas=1, tekst="Не про нас ПРОЧИЙ", data="2026-12-05")
    adm(kl)
    t = kl.get("/otzyvy", params={"period": "vse"}).text
    assert "<h1>Все отзывы клиники</h1>" in t and "найдено: 10</p>" in t and "data-galochka" not in t
    g = chasti_i_gruppy(t, "otzyvy")
    assert g["bez-otveta"] == "Без ответа (8)" and g["otvechennye"] == "Отвеченные (2)"
    assert g["bez-otveta-prochie"][0] == "Прочие (1)" and g["bez-otveta-horoshie"][1] == [(i["hor1"], "09.12.2026")]
    for kod in ("bez-otveta-plohie", "otvechennye-plohie"):
        daty = [datetime.strptime(d, "%d.%m.%Y") for _, d in g[kod][1]]
        assert daty == sorted(daty, reverse=True), kod
    assert "С 11.11.2026 по 10.12.2026 найдено: 9" in kl.get("/otzyvy?period=mesyac").text
    assert 'href="/otzyvy?period=vse&amp;q=%D0%94"' in kl.get("/otzyvy", params={"q": "Д"}).text    # «Всё время» помнит поиск
    t = kl.get("/otzyvy").text
    # кнопки периода (было: без кнопок) + переключатель «Только мои ответы»
    assert '<nav class="period period-vse" aria-label="Период">' in t and 'id="za-vse-vremya"' in t
    assert 'id="vse-s" name="s" value="2026-11-11"' in t and 'id="tolko-moi"' in t


# ---------- ни «демо», ни кодов ----------

def test_15_net_demo_i_kodov(kl, okruzhenie):
    nabor(okruzhenie["baza"])
    dobavit_zadachu(okruzhenie["baza"], tekst="Демонстрационный", data="2026-12-07", demo=1, temy='["grubost"]',
                    temy_nazvaniya='["Грубость персонала"]')
    upr(kl)
    stranicy = [kl.get(u).text for u in ("/upravlyayushchij", "/upravlyayushchij?period=god", "/upravlyayushchij/vse",
                                          "/upravlyayushchij/otzyvy?tema=grubost&vid=zhaloby")]
    adm(kl)
    stranicy.append(kl.get("/otzyvy").text)
    for t in stranicy:
        v = vidimyj(t).lower().replace("демонстрационный", "")
        assert "демо" not in v
        assert not re.search(r"\b[a-z]+_[a-z_]+\b", vidimyj(t)), re.findall(r"\b[a-z]+_[a-z_]+\b", vidimyj(t))
        for kod in ("grubost", "kachestvo", "ochered", "kachestvo_lecheniya", "obshchenie"):
            assert kod not in bez_adresov(t), kod


# ---------- зеркальный график, подпись плитки, «За что хвалят», люди ----------

def test_16_zerkalnyj_grafik_summy(kl, okruzhenie):
    """Вниз - те же отзывы недели: отвечено + идёт разбор + без ответа = пришедшим; отвечено + идёт разбор - правило
    охвата плитки «Ответили на отзывы» (опубликован любой ответ)."""
    from kabinet import svodka
    from svodka_pomoshch import soedinenie
    nabor(okruzhenie["baza"])
    with soedinenie(okruzhenie["baza"]) as conn:
        for period in ("mesyac", "kvartal", "god"):
            r = svodka.za_period(conn, 1, period)
            for n in r["nedeli"]:
                # отвечено + закрыто без ответа + без ответа = пришедшим
                assert n["otvecheno"] + n["zakryto"] + n["bez_otveta"] == n["horoshih"] + n["plohih"], (period, n["s"])
                assert n["vysota_o"] + n["vysota_z"] + n["vysota_b"] == n["vysota_h"] + n["vysota_p"], (period, n["s"])
            ohvat = r["merila"]["ohvat"]
            # «Отвечено» графика = числитель плитки «Ответили на отзывы»
            assert sum(n["otvecheno"] for n in r["nedeli"]) == ohvat["plohie"]["x"] + ohvat["horoshie"]["x"], period
            assert (sum(n["horoshih"] + n["plohih"] - n["zakryto"] for n in r["nedeli"])
                    == ohvat["plohie"]["y"] + ohvat["horoshie"]["y"])
    upr(kl)
    g = kl.get("/upravlyayushchij").text
    assert "<title>30.11–06.12: хороших 1, плохих 1; отвечено 1, закрыто без ответа 0, без ответа 1</title>" in g


def test_17_plitka_opasnyh_na_segodnya(kl, okruzhenie):
    nabor(okruzhenie["baza"])
    upr(kl)
    for period in ("mesyac", "kvartal", "god"):
        t = kl.get(f"/upravlyayushchij?period={period}").text
        i = t.index('<div class="plitka plitka-opasnye')
        v = vidimyj(t[i:t.index("</div>\n", t.index('class="plitka-podpis', i))])
        # «на сегодня» и «за 12 месяцев» спорили - «сейчас, не зависит от периода»
        assert "Опасные отзывы без ответа 1 сейчас, не зависит от периода" in v, (period, v)


def test_18_grafik_za_chto_hvalyat_sleva(kl, okruzhenie):
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    g = t[t.index('id="grafik-hvalyat"'):t.index("</figure>", t.index('id="grafik-hvalyat"'))]
    assert "<figcaption>За что хвалят (0 отзывов)</figcaption>" in g and "Хороших отзывов за период нет" in g
    assert '<p class="podpis-grafika">в одном отзыве бывает несколько тем</p>' in g
    nabor(okruzhenie["baza"])
    t = kl.get("/upravlyayushchij").text
    # порядок в разметке: недели во всю ширину, потом «За что хвалят» (слева), потом «На что жалуются» (справа)
    assert t.index('id="grafik-nedeli"') < t.index('id="grafik-hvalyat"') < t.index('id="grafik-zhaloby"')
    assert '<figure class="grafik grafik-shirokij" id="grafik-nedeli">' in t
    g = t[t.index('id="grafik-hvalyat"'):t.index("</figure>", t.index('id="grafik-hvalyat"'))]
    polosy = re.findall(r'data-tema="([^"]+)" data-chislo="(\d+)">.*?<rect class="polosa-zalivka zelenaya" width="(\d+)"', g, re.S)
    assert polosy == [("Качество лечения", "2", "100"), ("Как общаются", "1", "50")]
    z = t[t.index('id="grafik-zhaloby"'):t.index("</figure>", t.index('id="grafik-zhaloby"'))]
    assert "zelenaya" not in z and '<rect class="polosa-zalivka" width=' in z     # жалобы - красные, как были
    # в заголовках - число отзывов периода (все хорошие / все плохие), под ним мелкая серая строка
    assert "<figcaption>За что хвалят (2 отзыва)</figcaption>" in g
    assert "<figcaption>На что жалуются (6 отзывов)</figcaption>" in z
    assert '<p class="podpis-grafika">в одном отзыве бывает несколько тем</p>' in z
    css = (nastrojki.KOREN / "kabinet" / "static" / "upravlyayushchij.css").read_text(encoding="utf-8")
    assert re.search(r"\.podpis-grafika \{[^}]*font-size: 12px;[^}]*color: var\(--mut\)", css)
    assert re.search(r"\.grafik-shirokij \{ grid-column: 1 / -1; \}", css)
    assert re.search(r"svg \.polosa-zalivka\.zelenaya \{ fill: #2f9e5b; \}", css)
    telefon = css[css.index("@media (max-width: 820px)"):]
    assert ".grafiki { grid-template-columns: minmax(0, 1fr); }" in telefon     # на телефоне - друг под другом


def lyudi_bloka(t: str, kod: str) -> list[tuple[str, int]]:
    k = razdel(t, kod)
    return [(html.unescape(re.sub(r"<[^>]+>", "", imya)).replace("(имя в отзывах не названо)", "").strip(), int(n))
            for imya, n in re.findall(r'<span class="sotrudnik-imya">(.*?)</span> <span class="v-skobkah">\(<span class="schet s1-ser">(\d+) [^<]+</span>', k, re.S)]


def test_19_kogo_hvalyat_i_kogo_rugayut(kl, okruzhenie):
    from kabinet import kopiya, svodka
    from svodka_pomoshch import soedinenie
    baza = okruzhenie["baza"]
    upr(kl)
    t = kl.get("/upravlyayushchij").text
    assert "В хороших отзывах за период сотрудники не названы" in razdel(t, "kogo_hvalyat")
    assert "В жалобах за период сотрудники не названы" in razdel(t, "kogo_rugayut")
    i = nabor(baza)
    grub = {"kopiya_upr": '["grubost"]', "temy_nazvaniya": '["Грубость персонала"]'}
    a1 = dobavit_zadachu(baza, tekst="Айгерим ОДИН", data="2026-12-05", syroe=kto("Айгерим"), **grub)
    a2 = dobavit_zadachu(baza, tekst="Айгерим ДВА", data="2026-11-28", syroe=kto("Айгерим"), **grub)
    a3 = dobavit_zadachu(baza, tekst="Айгерим давно", data="2026-08-10", syroe=kto("Айгерим"), **grub)
    lech = dobavit_zadachu(baza, tekst="Лечение без имени", data="2026-12-04", kopiya_upr='["lechenie"]')
    t = kl.get("/upravlyayushchij").text
    r = razdel(t, "kogo_rugayut")
    # числа в шапке части нет («сколько человек» читалось как «сколько раз ругают»)
    assert '<span class="spisok-nazvanie">Кого ругают</span></summary>' in r
    assert lyudi_bloka(t, "kogo_rugayut") == [("Айгерим", 2), ("Врач", 1)]           # за месяц; лечение без имени - врач
    assert "Айгерим (2 жалобы)" in vidimo(r) and "Врач (имя в отзывах не названо) (1 жалоба)" in vidimo(r)
    assert "На что жалуются: Грубость персонала (2)" in html.unescape(r)
    assert set(stroki_ids(t, "kogo_rugayut")) == {a1, a2, lech} and a3 not in stroki_ids(t, "kogo_rugayut")
    assert "Жалоб без указания, на кого: " in r
    assert "Жалобы считаются и в отзывах с хорошей оценкой" in r
    assert i["hor1"] not in stroki_ids(t, "kogo_rugayut")                            # хорошие - не жалобы
    h = razdel(t, "kogo_hvalyat")
    assert '<span class="spisok-nazvanie">Кого хвалят</span>' in h
    assert "За что хвалят: Качество лечения (2), Как общаются" in html.unescape(h)
    t_god = kl.get("/upravlyayushchij?period=god").text
    assert lyudi_bloka(t_god, "kogo_rugayut") == [("Айгерим", 3), ("Врач", 1)]       # период меняет числа
    # правила те же, что у страницы «Сотрудники» (общая часть kopiya._lyudi_zhalob): за год числа совпадают
    with soedinenie(baza) as conn:
        stranica = kopiya.sotrudniki(conn, 1)
        god = svodka.za_period(conn, 1, "god")["personal"]["rugayut"]
    assert [(c["podpis"], c["chislo"], c["temy"]) for c in stranica["lyudi"]] == \
           [(c["podpis"], c["chislo"], c["temy"]) for c in god["lyudi"]]
    assert stranica["bez_sotrudnika"] == god["bez_sotrudnika"]
    # «Кого хвалят» - первая часть блока «Сотрудники», «Кого ругают» - вторая; кнопки внизу нет
    assert t.index('id="spisok-sotrudniki"') < t.index('id="spisok-kogo_hvalyat"') < t.index('id="spisok-kogo_rugayut"')
    assert ">Сотрудники: на кого жалуются</a>" not in t
    assert kl.get("/upravlyayushchij/sotrudniki").status_code == 404           # отдельной страницы больше нет
