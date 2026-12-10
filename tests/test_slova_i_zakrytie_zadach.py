"""Слова и закрытие задач.

1. Состояние «короткий ответ опубликован, нужен полный» везде называется «Ждёт полного ответа»; в карточке «Короткий
   ответ опубликован. Полный — до ДД.ММ»; над черновиками «Короткий ответ» / «Полный ответ»; слово «разбор» - только за
   ИИ.
2. Одна метка «Автор написал снова» (: хуже - красная, : лучше - зелёная, без уточнения - серая).
3. Сроки словами: «Ответить до ДД.ММ», «Просрочено с ДД.ММ», «Без срока»; управляющему
   «Желательно до ДД.ММ».
4. Две кнопки закрытия: «Опубликовал» и «Закрыть без ответа» (причину кабинет пишет сам).
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import timedelta

from conftest import dobavit_zadachu
from kabinet import otvety_ploshchadki as op
from test_otvety_ploshchadki import SEJCHAS, TEKST, csv_fajl, klient_pl, vhod, zapis  # noqa: F401
from test_publikaciya_dva_etapa import dvuhetapnaya, ids, novyj, stroka

STARYE_NAZVANIYA = ("Идёт разбор", "Короткий ответ, полный — позже", "первый этап", "второй этап",
                    "Полный ответ — второй этап")


def _bez_staryh(t: str) -> None:
    for slova in STARYE_NAZVANIYA:
        assert slova not in t, slova


# ---------- 1. «Ждёт полного ответа» ----------

def test_1_kartochka_dvuh_etapov(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dvuhetapnaya(baza)
    vhod(klient_pl, "администратор")
    t = klient_pl.get(f"/otzyv/{oid}").text
    # подпись этапа - под заголовком «Вариант ответа»
    assert 'class="etap-otveta">Короткий ответ</p>' in t and "<summary>Полный ответ</summary>" in t
    _bez_staryh(t)
    klient_pl.post(f"/otzyv/{oid}/opublikoval", data={"status_bylo": "otkryta"})
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "korotkij_opublikovan"
    t = klient_pl.get(f"/otzyv/{oid}").text
    assert "Короткий ответ опубликован. Полный — до 17.12" in t and 'class="etap-otveta">Полный ответ</p>' in t
    _bez_staryh(t)
    spisok = klient_pl.get("/spisok").text
    assert ids(spisok, "idet-razbor") == [oid] and "Ждёт полного ответа" in spisok
    _bez_staryh(spisok)
    vse = klient_pl.get("/otzyvy?period=vse").text
    assert "Ждёт полного ответа (1)" in vse
    _bez_staryh(vse)


def test_1_upravlyayushchij_i_grafik(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dvuhetapnaya(baza, komu="administrator")
    vhod(klient_pl, "администратор")
    klient_pl.post(f"/otzyv/{oid}/opublikoval", data={"status_bylo": "otkryta"})
    vhod(klient_pl, "управляющий")
    for adres in ("/upravlyayushchij", "/upravlyayushchij/vse?period=vse"):
        t = klient_pl.get(adres).text
        assert "Ждёт полного ответа" in t, adres
        _bez_staryh(t)
    # на графике три части - «Ждёт полного ответа» входит в «Отвечено» (= плитке «Ответили на отзывы»)
    assert "</span>Ждёт полного ответа — " not in klient_pl.get("/upravlyayushchij").text
    assert "</span>Закрыто без ответа — " in klient_pl.get("/upravlyayushchij").text


def test_1_razbor_ostaetsya_za_ii(klient_pl, okruzhenie):
    oid = novyj(okruzhenie["baza"], ne_razobran=1)
    vhod(klient_pl, "администратор")
    assert "Автоматический разбор не сработал" in klient_pl.get(f"/otzyv/{oid}").text


# ---------- 2. «Автор написал снова» ----------
# шесть меток - одна: «: хуже» (красная), «: лучше» (зелёная), без уточнения (серая)

STARYE_METKI = ("Написал снова, недоволен", "Пациент написал снова", "Автор понизил оценку", "Автор повысил оценку",
                "Автор изменил отзыв", "Правка отзыва после ответа")   # «Автор дописал комментарий» вернулся


def test_2_odna_metka_po_ocenke():
    from kabinet import izmeneniya
    z = {"bylo_zvezd": 3, "bylo_tekst": "Долго ждал приёма", "zvezd": 3, "tekst": "Долго ждал приёма!", "udalen_kogda": None}
    def m(**kw):
        return [(x["tekst"], x["klass"]) for x in izmeneniya.metki_izmeneniya({**z, **kw})]
    # «Изменил отзыв · было★ → стало★» вместо «Автор написал снова: хуже / лучше»
    assert m(zvezd=1) == [("Изменил отзыв · 3★ → 1★", "s1-hi")]
    assert m(zvezd=5) == [("Изменил отзыв · 3★ → 5★", "s1-zel")]
    assert m() == [("Изменил отзыв · 3★ → 3★", "s1-ser")]                              # опечатка, оценка та же
    assert m(tekst="Совсем другой длинный текст: хамили и не вернули деньги") == [("Изменил отзыв · 3★ → 3★", "s1-ser")]


def test_2_metki_i_kartochka(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    huzhe = dobavit_zadachu(baza, data="2026-11-20", zvezd=1, novyj=1, otvet="Черновик", bylo_zvezd=4, bylo_tekst="Было неплохо", pl_data="2026-11-21",
                  pl_tekst="Спасибо за отзыв", kopiya_upr='["napisal_snova"]')
    dopisal = novyj(baza, avtor_dopisal="2026-12-09", pl_data="2026-11-21", pl_tekst="Спасибо за отзыв")
    vhod(klient_pl, "администратор")
    sp = klient_pl.get("/spisok").text
    # изменённый - «Изменил отзыв · 4★ → 1★» красной; комментарий автора 2ГИС - прежняя серая «Автор написал снова»
    assert 's1-hi">Изменил отзыв · 4★ → 1★</span>' in sp and 's1-ser">Автор дописал комментарий</span>' in sp  # «Автор дописал комментарий» (было «Автор написал снова»)
    karta = klient_pl.get(f"/otzyv/{huzhe}").text
    # в шапке карточки - «Автор изменил отзыв · 4★ → 1★», по нажатию - таблица «было / стало»
    assert "Автор изменил отзыв · 4★ → 1★" in karta and '<details class="izmenenie-otzyva' in karta
    assert "Автор дописал комментарий (09.12.2026)" in klient_pl.get(f"/otzyv/{dopisal}").text
    vhod(klient_pl, "управляющий")
    glav = klient_pl.get("/upravlyayushchij").text + klient_pl.get("/upravlyayushchij/vse?period=vse").text
    # управляющему - та же метка (причина копии «napisal_snova» с оценками из otvety.bylo_zvezd)
    assert 's1-hi">Изменил отзыв · 4★ → 1★</span>' in glav and "Автор написал снова: хуже" not in glav
    for t in (sp, karta, glav):
        for star in STARYE_METKI:
            if t is karta and star == "Автор изменил отзыв":
                continue          # в карточке снова слова «Автор изменил отзыв»
            assert star not in t, star


def test_2_metka_v_stroke_odin_raz():
    from kabinet.obshchee import shablony
    makros = shablony.env.get_template("_metki.html").module.metki
    spisok = [{"tekst": "Автор написал снова", "klass": "s1-ser"}, {"tekst": "Автор написал снова", "klass": "s1-ser"},
              {"tekst": "Хороший отзыв", "klass": "s1-horoshij"}]
    html = str(makros(spisok))
    assert html.count("Автор написал снова") == 1 and "Хороший отзыв" in html


# ---------- 3. Сроки словами ----------
# администратору - «Ответить до ДД.ММ», «Просрочено с ДД.ММ», «Без срока»;
# управляющему - «Желательно до ДД.ММ». Правила сроков прежние

STARYE_SROKI = ("Рекомендуем ответить", "Рекомендовали ответить", "рекомендуем ответить", "из архива, без срока",
                "сегодня до", "Срок: нет", "срок был", "(срок от управляющего)", "полный ответ до", "Ответить — ")


def test_3_slova_sroka():
    from datetime import datetime
    from kabinet import obshchee, sroki
    seychas = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)
    assert sroki.slova_sroka(None, seychas) == "Без срока"
    assert sroki.slova_sroka(sroki.konec_dnya(seychas.date()), seychas) == "Ответить до 10.12"
    assert sroki.slova_sroka(sroki.konec_dnya(datetime(2026, 12, 9).date()), seychas) == "Просрочено с 10.12"
    assert sroki.zhelatelno_do(sroki.konec_dnya(datetime(2026, 12, 9).date())) == "Желательно до 09.12"
    # пометка «3 дня» убрана: одно число про полный ответ - 7 дней
    assert not hasattr(sroki, "DNEJ_DO_POLNOGO")
    srok, polnyj = sroki.vychislit_sroki("2026-12-05", "24 ч, " + sroki.POLNYJ_MARKER, "administrator", True)
    assert (srok.date().isoformat(), polnyj.date().isoformat()) == ("2026-12-06", "2026-12-12")


def test_3_kartochka_i_spisok_administratora(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    v_srok = novyj(baza, srok="2026-12-11T23:59:59+05:00")
    prosrochen = novyj(baza, srok="2026-12-09T23:59:59+05:00")
    staryj = dobavit_zadachu(baza, data="2026-10-01", novyj=0, staryj=1)
    ot_upr = novyj(baza, srok="2026-12-12T23:59:59+05:00", srok_upr="2026-12-12T23:59:59+05:00")
    vhod(klient_pl, "администратор")
    ozhidaemo = {v_srok: "Ответить до 11.12", prosrochen: "Просрочено с 10.12", staryj: "Без срока",
                 ot_upr: "Ответить до 12.12 — срок от управляющего"}
    for oid, slova in ozhidaemo.items():
        t = klient_pl.get(f"/otzyv/{oid}").text
        assert slova in t, (oid, slova)
        for star in STARYE_SROKI:
            assert star not in t, star
    sp = klient_pl.get("/spisok").text + klient_pl.get("/spisok/vse").text
    assert "Ответить до 11.12" in sp and "Просрочено с 10.12" in sp and "Ответить до 12.12 — срок от управляющего" in sp
    for star in STARYE_SROKI:
        assert star not in sp, star


def test_3_upravlyayushchij_zhelatelno(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, data="2026-12-09", komu="upravlyayushchij", opasnyj='["vred"]', novyj=1)
    vhod(klient_pl, "управляющий")
    for t in (klient_pl.get(f"/otzyv/{oid}").text, klient_pl.get("/upravlyayushchij").text):
        assert "Желательно до 10.12" in t
        for star in STARYE_SROKI:
            assert star not in t, star


# ---------- 4. Две кнопки закрытия: «Опубликовал» и «Закрыть без ответа» ----------
# ответ копируют на площадку и нажимают «Опубликовал»; без ответа - отдельная кнопка

def _ne_pro_nas(baza, **kw) -> int:
    kw.setdefault("put", "не про нас")
    return dobavit_zadachu(baza, data="2026-11-20", zvezd=2, tekst=TEKST, put=kw.pop("put"), ne_pro_nas=1, otvet="",
                           staryj=0, novyj=1, **kw)


def test_4_ne_pro_nas_zakryt_bez_otveta_i_sverka_ne_vozvrashchaet(klient_pl, okruzhenie):
    """«Сделано» шло через «Опубликовал» (zakryl «администратор») - считалось ответом, и через
    5 дней сверка с площадкой открывала задачу снова «На площадке ответа нет». Теперь - «Закрыть без ответа»."""
    baza = okruzhenie["baza"]
    oid = _ne_pro_nas(baza)
    vhod(klient_pl, "администратор")
    t = klient_pl.get(f"/otzyv/{oid}").text
    assert ">Закрыть без ответа</button>" in t and "Причина запишется сама: отзыв не про клинику" in t
    assert ">Сделано<" not in t and f'action="/otzyv/{oid}/opublikoval"' not in t
    # старая вкладка с «Сделано» (POST «Опубликовал») ответом не закрывает
    klient_pl.post(f"/otzyv/{oid}/opublikoval", data={"status_bylo": "otkryta"})
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0] == "otkryta"
    assert klient_pl.post(f"/otzyv/{oid}/otvet-ne-nuzhen").headers["location"] == "/spisok"
    z = stroka(baza, "SELECT status, zakryl, opublikovano_kogda, zakryto FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["zakryl"], z["opublikovano_kogda"]) == ("otvechena", "ответ не нужен", None) and z["zakryto"]
    assert stroka(baza, "SELECT stalo FROM zhurnal WHERE otzyv_id = ? AND pole = 'prichina'", oid)[0] == (
        "Закрыто без ответа: отзыв не про клинику")
    assert klient_pl.post(f"/otzyv/{oid}/otvet-ne-nuzhen").status_code == 303           # повторное нажатие
    assert stroka(baza, "SELECT COUNT(*) FROM zhurnal WHERE otzyv_id = ? AND pole = 'status'", oid)[0] == 1
    karta = klient_pl.get(f"/otzyv/{oid}").text
    assert "Закрыто без ответа: отзыв не про клинику" in karta and "правка без смысла" not in karta
    # через 5 дней сбор не видит ответа на площадке - задача остаётся закрытой (на площадке не проверяется)
    kogda = (SEJCHAS - timedelta(days=6)).isoformat(timespec="seconds")
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        conn.execute("UPDATE zadachi SET zakryto = ? WHERE otzyv_id = ?", (kogda, oid))
    op.zagruzit(csv_fajl(okruzhenie["papka"], [zapis(есть_ответ="0", дата_ответа="", ответ="")]), baza, ploshchadka="2ГИС")
    z = stroka(baza, "SELECT status, zakryl, net_na_ploshchadke FROM zadachi WHERE otzyv_id = ?", oid)
    assert (z["status"], z["zakryl"], z["net_na_ploshchadke"]) == ("otvechena", "ответ не нужен", None)


def test_4_knopka_tolko_v_treh_sluchayah(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    obychnyj = novyj(baza)
    ne_zhaloba = _ne_pro_nas(baza, put="не жалоба")
    chuzhaya = _ne_pro_nas(baza, komu="upravlyayushchij")
    vhod(klient_pl, "администратор")
    t = klient_pl.get(f"/otzyv/{obychnyj}").text
    assert "Закрыть без ответа" not in t and ">Опубликовал</button>" in t
    klient_pl.post(f"/otzyv/{obychnyj}/otvet-ne-nuzhen")                                # прямой POST без повода
    assert stroka(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", obychnyj)[0] == "otkryta"
    assert klient_pl.post(f"/otzyv/{chuzhaya}/otvet-ne-nuzhen").status_code == 404     # не своей роли
    assert "Закрыть без ответа" not in klient_pl.get(f"/otzyv/{chuzhaya}").text
    klient_pl.post(f"/otzyv/{ne_zhaloba}/otvet-ne-nuzhen")
    assert "Закрыто без ответа: отзыв не жалоба" in klient_pl.get(f"/otzyv/{ne_zhaloba}").text
    vhod(klient_pl, "управляющий")      # отдельной страницы «Отвеченные» нет: те же слова - в карточке у управляющего
    kartochka = klient_pl.get(f"/otzyv/{ne_zhaloba}").text
    assert "Закрыто без ответа: отзыв не жалоба" in kartochka and "закрыт без ответа" not in kartochka


def test_4_plitka_i_vse_otzyvy(klient_pl, okruzhenie):
    from kabinet import obshchee, svodka
    baza = okruzhenie["baza"]
    kw = dict(data="2026-12-05", zvezd=1, tekst=TEKST, novyj=1, put="плохой")
    otvechen = dobavit_zadachu(baza, status="otvechena", zakryl="администратор", opublikovano_kogda="2026-12-06T10:00:00+05:00",
                               zakryto="2026-12-06T10:00:00+05:00", **kw)
    na_ploshchadke = dobavit_zadachu(baza, status="otvechena", zakryl="ploshchadka", zakryto="2026-12-06T10:00:00+05:00", **kw)
    bez_otveta = dobavit_zadachu(baza, status="otvechena", zakryl=obshchee.ZAKRYL_NE_NUZHEN,
                                 zakryto="2026-12-06T10:00:00+05:00", **kw)
    otkryt = dobavit_zadachu(baza, **kw)
    with obshchee.soedinenie(baza) as conn:
        ohvat = svodka.za_period(conn, 1, "mesyac")["merila"]["ohvat"]["plohie"]
    # процент - из отзывов, которым нужен ответ: закрытый без ответа не в числителе и не в знаменателе
    assert (ohvat["x"], ohvat["y"]) == (2, 3)
    vhod(klient_pl, "администратор")
    for adres, rol in (("/otzyvy?period=vse", "администратор"), ("/upravlyayushchij/vse?period=vse", "управляющий")):
        vhod(klient_pl, rol)
        t = klient_pl.get(adres).text
        i = t.index('id="chast-zakryto-bez-otveta"')
        chast = t[i:]
        otv = t[t.index('id="chast-otvechennye"'):i]
        assert "Закрыто без ответа (1)" in chast and f'href="/otzyv/{bez_otveta}"' in chast, adres
        assert f'href="/otzyv/{bez_otveta}"' not in otv and f'href="/otzyv/{otvechen}"' in otv, adres
        assert f'href="/otzyv/{na_ploshchadke}"' in otv and f'href="/otzyv/{otkryt}"' not in otv, adres
