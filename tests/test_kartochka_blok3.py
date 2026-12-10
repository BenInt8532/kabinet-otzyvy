"""Карточка отзыва: раскладка в две колонки, кнопки, переключатель «Пациент вышел на
связь», «Автор изменил отзыв», стрелки сворачиваемых блоков, служебные пометки.

1. Отзыв слева, на тёмном фоне - выделяется.
2. Кнопки одинаковые; «Сохранить» тоже тёмная.
3. «Пациент вышел на связь» - не выпадающее меню, а переключатель вкл-выкл; с чем вышел на связь - пишется в общую ленту
   заметок.
4. «Автор изменил отзыв» - по нажатию открывается таблица «было / стало»; цифры - серым.
5. Стрелка слева у всех сворачиваемых блоков карточки.
6. Техническая информация не выводится - «ушёл к другим → модуль возврата» не показывается.
"""
from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

import pytest

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import marshruty_kartochka as mk
from kabinet import obshchee, svyaz

CSS = (Path(__file__).resolve().parent.parent / "kabinet" / "static" / "stil.css").read_text(encoding="utf-8")
JS = (Path(__file__).resolve().parent.parent / "kabinet" / "static" / "kabinet.js").read_text(encoding="utf-8")


def admin(klient):
    assert vojti(klient, 1, "администратор", PAROL_ADMIN).status_code == 303


def upr(klient):
    assert vojti(klient, 1, "управляющий", PAROL_UPRAV).status_code == 303


def zapros(baza, sql, *args):
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(sql, args).fetchall()


def zametki_iz(t: str) -> str:
    return t[t.index('id="zametki"'):]


# ---------- 1. раскладка ----------

def test_dve_kolonki_otzyv_sleva_na_temnom(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], tekst="Текст отзыва СЛЕВА")
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    sleva = t[t.index('<aside class="kolonka-otzyv">'):t.index("</aside>")]
    sprava = t[t.index('<div class="kolonka-rabota">'):]
    assert "Текст отзыва СЛЕВА" in sleva and 'id="obratilsya"' in sleva
    # справа: «Что сделать» -> рекомендации -> вариант ответа -> кнопки -> второстепенные -> заметки
    poryadok = ["<h4>Что сделать</h4>", '<details class="rekomendacii"', "<h4>Вариант ответа</h4>", "data-chernovik",
                ">Открыть на площадке</a>", ">Опубликовал</button>",
                '<summary class="b">Передать управляющему</summary>', '<details open class="zametki"']
    mesta = [sprava.index(m) for m in poryadok]
    assert mesta == sorted(mesta), list(zip(poryadok, mesta))
    # тёмный фон шапки, липкая колонка; на узком экране - одна колонка, отзыв сверху
    assert re.search(r"\.kolonka-otzyv \{[^}]*background: var\(--side\);[^}]*position: sticky;", CSS)
    assert re.search(r"@media \(max-width: 900px\) \{\s*\.kartochka-kolonki \{ grid-template-columns: 1fr;", CSS)


def test_u_upravlyayushchego_ta_zhe_raskladka(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], status="peredana", peredal="администратор",
                          peredano_kogda="2026-12-01T09:00:00+05:00", peredano_kommentarij="Сложный случай")
    upr(klient)
    t = klient.get(f"/otzyv/{oid}").text
    sprava = t[t.index('<div class="kolonka-rabota">'):]
    ryad = re.search(r'<div class="dejstviya glavnye">\s*<div class="ryad-knopok-k">(.*?)</div>', sprava, re.S).group(1)
    assert ">Открыть на площадке</a>" in ryad and 'action="/upravlyayushchij/otzyv/' in ryad and ">Опубликовал</button>" in ryad
    assert sprava.index("Передать администратору") < sprava.index('<details open class="zametki"')


# ---------- 2. кнопки ----------

def test_knopki_odnogo_klassa_glavnye_temnye(klient, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza)
    bez_otveta = dobavit_zadachu(baza, put="не про нас", ne_pro_nas=1, otvet="")
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    # «Открыть на площадке» и «Опубликовал» - рядом в одном ряду, обе главные (тёмные)
    ryad = re.search(r'<div class="dejstviya glavnye">\s*<div class="ryad-knopok-k">(.*?)</div>', t, re.S).group(1)
    assert re.search(r'<a class="b main" [^>]*data-ploshchadka>Открыть на площадке</a>', ryad)
    assert '<button type="submit" class="b main">Опубликовал</button>' in ryad
    assert '<button type="submit" class="b main" data-sohranit hidden>Сохранить</button>' in t        # «Сохранить» - тёмная
    assert '<summary class="b">Передать управляющему</summary>' in t                                 # второстепенная
    assert '<button type="submit" class="b">Закрыть без ответа</button>' in klient.get(f"/otzyv/{bez_otveta}").text
    # у всех кнопок один класс .b; на всех кнопках карточки - классы только из .b / .b main
    for m in re.finditer(r'<(?:button|a|summary)[^>]* class="(b[^"]*)"', t):
        assert m.group(1).split()[0] == "b" and set(m.group(1).split()) <= {"b", "main", "svyaz-snyat"}, m.group(0)
    # стиль: одна форма и размер, главная - тёмная заливка цвета шапки, остальные - белые с тёмной рамкой
    osnova = re.search(r"\.kartochka \.b \{([^}]*)\}", CSS).group(1)
    assert "min-height: 42px" in osnova and "border: 1.5px solid var(--side)" in osnova and "background: #fff" in osnova
    assert re.search(r"\.kartochka \.b\.main \{ background: var\(--side\);", CSS)


# ---------- 3. «Пациент вышел на связь» ----------

def test_svyaz_pereklyuchatel_vmesto_da_net(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"])
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    blok = t[t.index('<section class="svyaz-blok" id="obratilsya">'):t.index("</section>", t.index('id="obratilsya"'))]
    assert '<input type="checkbox" role="switch" name="obratilsya" value="da" data-svyaz>' in blok      # выключен
    assert "Пациент вышел на связь: да" not in blok and "Пациент вышел на связь: нет" not in blok
    assert "<details" not in blok and "С чем вышел на связь, что сказал" in blok
    assert '<button type="submit" class="b main">Сохранить</button>' in blok
    # поле и «Сохранить» - только при включённом переключателе; выключение сохранённой отметки сразу не отправляется -
    # только кнопкой «Сохранить» (test_kartochka_vid_i_poryadok.test_p25_snyatie_tolko_po_knopke)
    assert ".forma-svyaz:has([data-svyaz]:checked) .svyaz-podrobno { display: block; }" in CSS
    assert "forma.submit()" not in JS


def test_svyaz_cepochka_admin_zametka_upravlyayushchij_statistika(klient, okruzhenie):
    """Отметка администратора -> строка в заметках -> видно управляющему (заметка и «Видел») -> цифры статистики;
    снятие отметки -> «Отметка о связи снята», из статистики уходит."""
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza)
    segodnya = obshchee.seychas().date()
    period = ((segodnya - timedelta(days=7)).isoformat(), segodnya.isoformat())

    def statistika():
        with closing(sqlite3.connect(str(baza))) as conn:
            conn.row_factory = sqlite3.Row
            d = svyaz.za_period(conn, 1, *period, obshchee.seychas())
            return len(d["vse"]), len(svyaz.ne_videl(conn, 1, obshchee.seychas()))

    assert statistika() == (0, 0)
    admin(klient)
    r = klient.post(f"/otzyv/{oid}/obratilsya", data={"obratilsya": "da", "itog": "Позвонил, просит перезаписать к врачу"})
    assert r.status_code == 303 and r.headers["location"] == f"/otzyv/{oid}?sohraneno=itog#obratilsya"
    z = zapros(baza, "SELECT obratilsya, obratilsya_kogda, itog_obrashcheniya FROM zadachi WHERE otzyv_id = ?", oid)[0]
    assert z["obratilsya"] == "da" and z["obratilsya_kogda"] and z["itog_obrashcheniya"] == "Позвонил, просит перезаписать к врачу"
    t = klient.get(f"/otzyv/{oid}?sohraneno=itog").text
    assert "data-svyaz checked" in t and "Сохранено" in t
    zam = zametki_iz(t)
    assert "Администратор, " in zam and "Пациент вышел на связь: Позвонил, просит перезаписать к врачу" in zam
    assert statistika() == (1, 1)
    # повторное «Сохранить» с текстом - ещё строка в заметках, дата отметки та же
    klient.post(f"/otzyv/{oid}/obratilsya", data={"obratilsya": "da", "itog": "Записался на 12.12", "itog_kod": "vernulsya"})
    zam = zametki_iz(klient.get(f"/otzyv/{oid}").text)
    assert "Пациент вышел на связь: Записался на 12.12" in zam and "Итог:" not in zam
    assert zapros(baza, "SELECT obratilsya_kogda FROM zadachi WHERE otzyv_id = ?", oid)[0][0] == z["obratilsya_kogda"]
    assert statistika() == (1, 1)
    # управляющий видит отметку, итог и заметку администратора
    klient.post("/vyhod")
    upr(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert "<h4>Пациент вышел на связь</h4>" in t and "Итог:" not in t and ">Просмотрено</button>" in t
    assert "Администратор, " in zametki_iz(t) and "Позвонил, просит перезаписать к врачу" in zametki_iz(t)
    # снятие отметки управляющим
    klient.post(f"/otzyv/{oid}/obratilsya", data={})
    z = zapros(baza, "SELECT obratilsya, obratilsya_kogda, itog_kod FROM zadachi WHERE otzyv_id = ?", oid)[0]
    assert (z["obratilsya"], z["obratilsya_kogda"], z["itog_kod"]) == ("net", None, None)
    t = klient.get(f"/otzyv/{oid}").text
    assert "Управляющий, " in zametki_iz(t) and "Отметка о связи снята" in zametki_iz(t)
    assert 'data-svyaz checked' not in t
    assert statistika() == (0, 0)
    # выключенный и так - ничего не пишется
    n = len(zapros(baza, "SELECT id FROM zametki WHERE otzyv_id = ?", oid))
    klient.post(f"/otzyv/{oid}/obratilsya", data={"obratilsya": "net"})
    assert len(zapros(baza, "SELECT id FROM zametki WHERE otzyv_id = ?", oid)) == n


def test_svyaz_starye_zapisi(klient, okruzhenie):
    """Старое «нет» - переключатель выключен, в базе не стирается; старый текст поля итога без заметки - виден."""
    baza = okruzhenie["baza"]
    net = dobavit_zadachu(baza, obratilsya="net")
    da = dobavit_zadachu(baza, obratilsya="da", itog_obrashcheniya="Старый текст ДО-ПЕРЕКЛЮЧАТЕЛЯ",
                         obratilsya_kogda="2026-12-01T10:00:00+05:00")
    admin(klient)
    t = klient.get(f"/otzyv/{net}").text
    assert "data-svyaz checked" not in t and "svyaz-otmechena" not in t
    assert zapros(baza, "SELECT obratilsya FROM zadachi WHERE otzyv_id = ?", net)[0][0] == "net"
    t = klient.get(f"/otzyv/{da}").text
    assert "data-svyaz checked" in t and "Записано раньше: Старый текст ДО-ПЕРЕКЛЮЧАТЕЛЯ" in t
    assert "Отмечено 01.12.2026" in t
    # снятие отметки переносит старый текст в заметку - он не теряется
    klient.post(f"/otzyv/{da}/obratilsya", data={})
    assert "Отметка о связи снята (было записано: Старый текст ДО-ПЕРЕКЛЮЧАТЕЛЯ)" in zametki_iz(klient.get(f"/otzyv/{da}").text)


def test_svyaz_staryj_tekst():
    assert mk.svyaz_staryj_tekst("Позвонил", [{"tekst": "Пациент вышел на связь: Позвонил"}]) == ""
    assert mk.svyaz_staryj_tekst("Позвонил", [{"tekst": "другое"}]) == "Позвонил"
    assert mk.svyaz_staryj_tekst("", []) == ""


# ---------- 4. «Автор изменил отзыв» ----------

@pytest.mark.parametrize("bylo, stalo, klass", [(4, 2, "s1-hi"), (2, 5, "s1-zel"), (3, 3, "s1-ser")])
def test_metka_avtor_izmenil(klient, okruzhenie, bylo, stalo, klass):
    oid = dobavit_zadachu(okruzhenie["baza"], zvezd=stalo, bylo_zvezd=bylo, bylo_tekst="Совсем другой прежний текст отзыва",
                          tekst="Новый текст отзыва после правки автором", bylo_data="2026-11-20", pl_data="2026-11-21",
                          pl_tekst="Ответ клиники")
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    shapka = t[t.index('<div class="darkband">'):t.index('<div class="kartochka-kolonki">')]
    assert (f'<a class="prio {klass} metka-snova" href="#izmenenie" data-otkryt="izmenenie">'
            f"Автор изменил отзыв · {bylo}★ → {stalo}★</a>") in shapka
    assert "Автор написал снова" not in shapka
    # второй способ открыть - строка «▸ Автор изменил отзыв» под текстом отзыва (в левой колонке)
    sleva = t[t.index('<aside class="kolonka-otzyv">'):t.index("</aside>")]
    assert '<details class="izmenenie-otzyva' in sleva and "<summary>Автор изменил отзыв</summary>" in sleva
    assert "data-otkryt" in JS and "blok.open = true" in JS


def test_metka_kartochki_funkciya():
    assert mk.metka_izmeneniya_kartochki(4, 2)["klass"] == "s1-hi"
    assert mk.metka_izmeneniya_kartochki(2, 4)["klass"] == "s1-zel"
    assert mk.metka_izmeneniya_kartochki(3, 3) == {"tekst": "Автор изменил отзыв · 3★ → 3★", "cvet": "seryj",
                                                    "klass": "s1-ser", "yakor": "izmenenie"}


# ---------- 5. стрелки ----------

def test_strelki_sleva_u_svorachivaemyh_blokov():
    assert '.kartochka details > summary::before { content: "▸";' in CSS
    assert '.kartochka details[open] > summary::before { content: "▾"; }' in CSS
    assert ".kartochka details > summary::after { content: none; }" in CSS
    assert ".kartochka details > summary { justify-content: flex-start; gap: 8px; }" in CSS


# ---------- 6. служебные пометки ----------

def test_sluzhebnye_pometki_so_strelkoj_ne_pokazyvayutsya(klient, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, pometki='["ушёл к другим → модуль возврата", "просит связаться — срочно ресепшену", '
                                       '"тема не определена (сбой) — проверьте"]')
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert "модуль возврата" not in t and "ушёл к другим" not in t and "тема не определена" not in t
    assert "просит связаться" not in t        # «пациент просит связаться» в карточке не показывается
    assert "модуль возврата" in zapros(baza, "SELECT pometki FROM razbor WHERE otzyv_id = ?", oid)[0][0]   # база та же
    assert mk.sluzhebnaya_pometka("ушёл к другим → модуль возврата")
    assert not mk.sluzhebnaya_pometka("нужна помощь сейчас — связаться сегодня")
