"""План 02-01, задача 3: администратор видит отзыв, переданный управляющим; выдача старых его не берёт."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import date, datetime

import pytest

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import razdel, schet
from kabinet import importer, obshchee, ochered

KLINIKA_A, KLINIKA_B, KLINIKA_V = 1, 2, 3
SEJCHAS = datetime(2026, 12, 1, 12, 0, tzinfo=obshchee.TZ)
SROK_OPASNOGO = "без срока — напоминание"
BLOK = ">От управляющего<"         # свёрнутый список, число в отдельном бейдже рядом с названием
PEREDANNYE = 'id="spisok-peredannye"'     # список «Переданы управляющему» (администратор передал сам)


@pytest.fixture
def vremya(monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)


def zapros(baza, sql, *args):
    with closing(sqlite3.connect(str(baza))) as conn:
        return conn.execute(sql, args).fetchall()


def upr(klient, klinika=KLINIKA_A):
    assert vojti(klient, klinika, "управляющий", PAROL_UPRAV).status_code == 303


def adm(klient, klinika=KLINIKA_A):
    assert vojti(klient, klinika, "администратор", PAROL_ADMIN).status_code == 303


def opasnyj(baza, **polya):
    return dobavit_zadachu(baza, komu="upravlyayushchij", srok_tekst=SROK_OPASNOGO, **polya)


def peredat_upr(klient, otzyv_id, kommentarij="Свяжитесь с пациентом"):
    r = klient.post(f"/upravlyayushchij/otzyv/{otzyv_id}/peredat", data={"kommentarij": kommentarij})
    assert r.status_code == 303
    return r


def peredat_adm(klient, otzyv_id, kommentarij="Нужен управляющий"):
    r = klient.post(f"/otzyv/{otzyv_id}/peredat", data={"kommentarij": kommentarij})
    assert r.status_code == 303
    return r


def blok(tekst):
    """Кусок страницы /spisok от заголовка блока «Переданы управляющим» до конца его секции."""
    i = tekst.index(BLOK)
    return tekst[i: tekst.index("</section>", i)]


def klinika_v(baza):
    """Третья клиника без файла разбора: чистая очередь старых, которую не засоряют записи из tests/dannye."""
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        conn.execute(
            "INSERT INTO kliniki (id, kod, nazvanie, gorod, ploshchadka, url_otzyvov, podpis, podklyuchena, istochnik, primechanie) "
            "VALUES (3, 'v', 'Клиника В', 'Алматы', '2ГИС', 'https://example.test/v', 'Подпись В', '2026-11-25', '', '')")


def starye(baza, kolichestvo, data_pervogo=10, **polya):
    """Старые плохие отзывы клиники В (данные раньше даты подключения), без флагов риска; даты по убыванию свежести."""
    return [dobavit_zadachu(baza, klinika_id=KLINIKA_V, zvezd=1, novyj=0, staryj=1, tekst=f"Старый {i}",
                            data=f"2026-10-{data_pervogo + kolichestvo - i:02d}", **polya) for i in range(kolichestvo)]


def test_01_blok_nad_gruppami_s_kto_kogda_pochemu(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    dobavit_zadachu(baza, tekst="Обычный для группы ГР", srok="2026-12-02T23:59:59+05:00")
    oid = opasnyj(baza, tekst="Опасный для блока БЛ", data="2026-11-30")
    adm(klient)
    assert BLOK not in klient.get("/spisok").text
    upr(klient)
    peredat_upr(klient, oid, "Свяжитесь сегодня КОММ")
    adm(klient)
    t = klient.get("/spisok").text
    assert schet(t, "ot-upravlyayushchego") == 1
    assert t.index(BLOK) > t.index('id="spisok-novye"')               # переданные управляющим - в нижнем блоке
    b = blok(t)
    assert "Опасный для блока БЛ" in b and "Ответить до 02.12<" in b and "Обычный для группы ГР" not in b
    assert "передал:" not in b and "почему:" not in b                 # кто и почему передал - в карточке
    assert t.count("Опасный для блока БЛ") == 1                         # в группах не дублируется
    assert f'href="/otzyv/{oid}"' in b
    karta = klient.get(f"/otzyv/{oid}").text
    assert ("Управляющий передал администратору</strong> 01.12 12:00" in karta
            and "Свяжитесь сегодня КОММ" in karta)


def test_02_avtoimport_ne_delaet_peredannyj_prosrochennym(klient, okruzhenie, vremya, monkeypatch):
    baza = okruzhenie["baza"]
    oid = opasnyj(baza, tekst="Опасный для импорта ИМП", data="2026-11-26")      # новый отзыв, дата давно позади
    upr(klient)
    peredat_upr(klient, oid)
    adm(klient)
    monkeypatch.setattr(importer, "POSLEDNIJ_IMPORT", float("-inf"))              # GET /spisok обязан запустить импорт
    t = klient.get("/spisok").text
    assert importer.POSLEDNIJ_IMPORT != float("-inf")
    b = blok(t)
    assert "Опасный для импорта ИМП" in b and "Ответить до 02.12<" in b and "просрочено" not in b.lower()   # срок от передачи, не от даты отзыва
    z = zapros(baza, "SELECT srok, srok_polnyj, komu, status FROM zadachi WHERE otzyv_id = ?", oid)[0]
    assert z == ("2026-12-02T23:59:59+05:00", None, "administrator", "otkryta")


def test_03_opublikoval_zakryvaet_i_ubiraet_iz_bloka(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = opasnyj(baza, tekst="Опасный на закрытие ЗАКР")
    upr(klient)
    peredat_upr(klient, oid)
    adm(klient)
    assert "Опасный на закрытие ЗАКР" in blok(klient.get("/spisok").text)
    r = klient.post(f"/otzyv/{oid}/opublikoval")
    assert r.status_code == 303 and r.headers["location"] == "/spisok"
    t = klient.get("/spisok").text
    assert "Опасный на закрытие ЗАКР" not in t and BLOK not in t
    assert zapros(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0][0] == "otvechena"


def test_04_krug_peredachi(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="Круговая задача КРУГ", srok="2026-12-02T23:59:59+05:00")
    adm(klient)
    peredat_adm(klient, oid, "К1 администратор")
    upr(klient)
    t = klient.get("/upravlyayushchij").text
    assert "Круговая задача КРУГ" in razdel(t, "vnimanie")
    karta = klient.get(f"/otzyv/{oid}").text                 # кто передал и почему - в карточке
    assert "У управляющего" in karta and "«К1 администратор»" in karta  # «У управляющего» (было «Передан управляющему» / «Сейчас у управляющего»)
    peredat_upr(klient, oid, "К2 управляющий")
    adm(klient)
    t = klient.get("/spisok").text
    assert "Круговая задача КРУГ" in blok(t)
    assert "К2 управляющий" in klient.get(f"/otzyv/{oid}").text      # почему передал - в карточке
    assert PEREDANNYE not in t                                       # список фазы 1 (status 'peredana') пуст
    peredat_adm(klient, oid, "К3 администратор")
    t = klient.get("/spisok").text
    assert BLOK not in t and "Круговая задача КРУГ" in t[t.index(PEREDANNYE):]
    upr(klient)
    t = klient.get("/upravlyayushchij").text
    assert "Круговая задача КРУГ" in razdel(t, "vnimanie")
    karta = klient.get(f"/otzyv/{oid}").text
    assert "У управляющего" in karta and "«К3 администратор»" in karta
    # прежние комментарии передач не теряются - лента заметок по порядку
    lenta = karta[karta.index('id="zametki"'):]
    assert lenta.index("К1 администратор") < lenta.index("К2 управляющий") < lenta.index("К3 администратор")
    z = zapros(baza, "SELECT status, komu, peredal FROM zadachi WHERE otzyv_id = ?", oid)[0]
    assert z == ("peredana", "administrator", "администратор")


def test_05_vydacha_starych_ne_beret_peredannyj(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    klinika_v(baza)
    sv = starye(baza, 5, data_pervogo=1)                 # пять старых, октябрь 1…5 дней по убыванию свежести
    peredannyj = opasnyj(baza, klinika_id=KLINIKA_V, tekst="Старый опасный ПЕРЕД", zvezd=1, data="2026-10-25",
                         novyj=0, staryj=1)             # самый свежий: без исключения он бы вытеснил самый старый из пяти
    upr(klient, KLINIKA_V)
    peredat_upr(klient, peredannyj)
    with obshchee.soedinenie() as conn:
        assert ochered.vydat_starye(conn, KLINIKA_V, date(2026, 12, 1)) == 5
    vydano = [r[0] for r in zapros(baza, "SELECT otzyv_id FROM zadachi WHERE vydano_den IS NOT NULL AND klinika_id = ?", KLINIKA_V)]
    assert sorted(vydano) == sorted(sv) and peredannyj not in vydano


def test_06_peredannyj_vydannyj_ne_umenshaet_normu(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    klinika_v(baza)
    vydannyj = dobavit_zadachu(baza, klinika_id=KLINIKA_V, zvezd=1, novyj=0, staryj=1, tekst="Выданный вчера",
                               data="2026-10-20", vydano_den="2026-12-01")
    starye(baza, 6)
    adm(klient, KLINIKA_V)
    peredat_adm(klient, vydannyj)                         # администратор -> управляющему
    upr(klient, KLINIKA_V)
    peredat_upr(klient, vydannyj)                         # управляющий -> обратно: peredal «управляющий»
    with obshchee.soedinenie() as conn:
        assert ochered.vydat_starye(conn, KLINIKA_V, date(2026, 12, 2)) == 5      # норма 5 нетронута
    assert zapros(baza, "SELECT COUNT(*) FROM zadachi WHERE klinika_id = ? AND vydano_den = '2026-12-02'", KLINIKA_V)[0][0] == 5


def test_07_chuzhaya_klinika_ne_vidna(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    chuzhoj = opasnyj(baza, tekst="Опасный клиники Б ЧУЖОЙ", klinika_id=KLINIKA_B)
    upr(klient, KLINIKA_B)
    peredat_upr(klient, chuzhoj, "Причина клиники Б ПРИЧБ")
    adm(klient, KLINIKA_A)
    t = klient.get("/spisok").text
    assert "ЧУЖОЙ" not in t and "ПРИЧБ" not in t and BLOK not in t
    adm(klient, KLINIKA_B)
    assert "Опасный клиники Б ЧУЖОЙ" in blok(klient.get("/spisok").text)


def test_08_komentarij_ekraniruetsya(klient, okruzhenie, vremya):
    baza = okruzhenie["baza"]
    oid = opasnyj(baza, tekst="Опасный для проверки экранирования")
    upr(klient)
    peredat_upr(klient, oid, "<script>alert(7)</script> причина")
    adm(klient)
    # передача попадает в «Переданы управляющим» с этим комментарием: комментарий коротко
    # в строке - экранирован
    s = klient.get("/spisok").text
    assert "<script>alert(7)" not in s and "Комментарий управляющего: «&lt;script&gt;alert(7)" in s
    t = klient.get(f"/otzyv/{oid}").text                                 # полностью - в карточке, тоже экранируется
    assert "<script>alert(7)" not in t and "&lt;script&gt;alert(7)" in t


def test_09_bez_peredannyh_bloka_net(klient, okruzhenie, vremya):
    dobavit_zadachu(okruzhenie["baza"], tekst="Обычная задача без передачи")
    adm(klient)
    t = klient.get("/spisok").text
    assert BLOK not in t and "Обычная задача без передачи" in t
