"""Группы списка, значимость старых, выдача 5/15 в день, окна 12/12 месяцев (было 12/3), подписи сроков."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta

from kabinet import baza as modul_bazy
from kabinet import obshchee, ochered
from conftest import dobavit_zadachu

SEJCHAS = datetime(2026, 11, 28, 12, 0, tzinfo=obshchee.TZ)
DEN = date(2026, 12, 1)


def z(**pol):
    osnova = {"komu": "administrator", "status": "otkryta", "staryj": 0, "pomoshch_seychas": 0, "srok": None,
              "srok_polnyj": None, "vydano_den": None, "zvezd": 2, "data": "2026-11-26", "tekst": "текст",
              "opasnyj": "[]", "prosit_svyaz": 0, "ushel": 0}
    return {**osnova, **pol}


def nazvaniya(gruppy):
    return [n for n, _ in gruppy]


# ---------- группы без БД ----------

def test_nazvaniya_i_poryadok_grupp():
    g = ochered.razlozhit_po_gruppam([], SEJCHAS)
    assert nazvaniya(g) == ["Нужна срочная помощь", "Просрочено", "Новые — по сроку", "Старые на сегодня"]


def test_raspredelenie_po_gruppam():
    pomoshch = z(id=1, pomoshch_seychas=1, srok="2026-11-28T23:59:59+05:00")
    prosrocheno = z(id=2, srok="2026-11-27T23:59:59+05:00")
    po_sroku = z(id=3, srok="2026-11-29T23:59:59+05:00")
    staryj_vydan = z(id=4, staryj=1, vydano_den="2026-11-28")
    staryj_ne_vydan = z(id=5, staryj=1)
    g = dict(ochered.razlozhit_po_gruppam([pomoshch, prosrocheno, po_sroku, staryj_vydan, staryj_ne_vydan], SEJCHAS))
    assert [x["id"] for x in g["Нужна срочная помощь"]] == [1]
    assert [x["id"] for x in g["Просрочено"]] == [2]
    assert [x["id"] for x in g["Новые — по сроку"]] == [3]
    assert [x["id"] for x in g["Старые на сегодня"]] == [4]       # 5 - нигде


def test_korotkij_opublikovan_deistvuet_srok_polnogo():
    zadacha = z(id=1, status="korotkij_opublikovan", srok="2026-11-27T23:59:59+05:00", srok_polnyj="2026-11-29T23:59:59+05:00")
    g = dict(ochered.razlozhit_po_gruppam([zadacha], SEJCHAS))
    assert [x["id"] for x in g["Новые — по сроку"]] == [1] and g["Просрочено"] == []


def test_chuzhoe_i_zakrytoe_ne_v_gruppah():
    vse = [z(id=1, komu="upravlyayushchij", srok="2026-11-29T23:59:59+05:00"),
           z(id=2, status="otvechena", srok="2026-11-29T23:59:59+05:00"),
           z(id=3, status="peredana", srok="2026-11-29T23:59:59+05:00")]
    assert all(spisok == [] for _, spisok in ochered.razlozhit_po_gruppam(vse, SEJCHAS))


def test_bez_sroka_posle_zadach_so_srokom():
    bez = z(id=1, srok=None, data="2026-11-27")
    so_srokom = z(id=2, srok="2026-11-30T23:59:59+05:00", data="2026-11-25")
    pozdnij = z(id=3, srok="2026-12-01T23:59:59+05:00")
    g = dict(ochered.razlozhit_po_gruppam([bez, pozdnij, so_srokom], SEJCHAS))
    assert [x["id"] for x in g["Новые — по сроку"]] == [2, 3, 1]


def test_starye_plohie_po_znachimosti_potom_horoshie():
    staryj = dict(staryj=1, vydano_den="2026-11-28")
    a = z(id=1, zvezd=5, data="2026-11-20", **staryj)                                         # хороший
    b = z(id=2, zvezd=2, data="2026-10-01", **staryj)                                         # плохой, старее
    c = z(id=3, zvezd=1, data="2026-11-10", **staryj)                                         # плохой, свежее
    d = z(id=4, zvezd=3, data="2026-06-01", prosit_svyaz=1, **staryj)                        # плохой с флагом - первым
    g = dict(ochered.razlozhit_po_gruppam([a, b, c, d], SEJCHAS))
    assert [x["id"] for x in g["Старые на сегодня"]] == [4, 3, 2, 1]


def test_znachimost_flag_potom_svezhest_potom_dlina():
    s = z(id=1, data="2026-11-10", tekst="короткий")
    t = z(id=2, data="2026-11-10", tekst="длинный текст отзыва")
    u = z(id=3, data="2026-11-20", tekst="x")
    v = z(id=4, data="2026-01-01", opasnyj='["vred"]')
    assert [x["id"] for x in sorted([s, t, u, v], key=ochered.znachimost)] == [4, 3, 2, 1]


def test_metki_sroka():
    assert ochered.metka_sroka(z(pomoshch_seychas=1, srok="2026-11-28T23:59:59+05:00"), SEJCHAS) == ("Ответить до 28.11", "metka-srochno")
    assert ochered.metka_sroka(z(srok="2026-11-27T23:59:59+05:00"), SEJCHAS) == ("Просрочено с 28.11", "metka-prosrocheno")
    assert ochered.metka_sroka(z(srok="2026-11-29T23:59:59+05:00"), SEJCHAS) == ("Ответить до 29.11", "metka-srok")
    kor = z(status="korotkij_opublikovan", srok="2026-11-27T23:59:59+05:00", srok_polnyj="2026-11-30T23:59:59+05:00")
    assert ochered.metka_sroka(kor, SEJCHAS) == ("Ответить до 30.11", "metka-srok")
    assert ochered.metka_sroka(z(staryj=1), SEJCHAS) == ("Без срока", "metka")
    assert ochered.metka_sroka(z(), SEJCHAS) == ("Без срока", "metka")


def test_konstanty_pravil():
    assert (ochered.DNEVNAYA_NORMA, ochered.SHAG_ESHCHE, ochered.MAKS_V_DEN) == (5, 5, 15)
    assert (ochered.OKNO_PLOHIH_MES, ochered.OKNO_HOROSHIH_MES) == (12, 12)


# ---------- выдача на временной БД ----------

def podgotovit(okruzhenie):
    baza = okruzhenie["baza"]
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        modul_bazy.sozdat_shemu(conn)
        for i, kod in ((1, "a"), (2, "b")):
            conn.execute("INSERT INTO kliniki (id, kod, nazvanie, podklyuchena) VALUES (?, ?, ?, '2026-11-25')", (i, kod, f"Клиника {kod}"))
    return baza


def napolnit(baza):
    """20 плохих в окне, 3 хороших за 2 месяца, плохой и хороший 13 месяцев назад (вне окна 12 месяцев)."""
    plohie = []
    for i in range(20):
        plohie.append(dobavit_zadachu(baza, staryj=1, novyj=0, zvezd=1 + i % 3,
                                      data=(DEN - timedelta(days=10 + i)).isoformat(), tekst=f"плохой {i} " + "я" * i))
    horoshie = [dobavit_zadachu(baza, staryj=1, novyj=0, zvezd=5, data=f"2026-10-{10 + i:02d}", tekst=f"хороший {i}") for i in range(3)]
    staryj_plohoj = dobavit_zadachu(baza, staryj=1, novyj=0, zvezd=1, data="2025-11-01", tekst="плохой 13 месяцев назад")
    staryj_horoshij = dobavit_zadachu(baza, staryj=1, novyj=0, zvezd=5, data="2025-11-02", tekst="хороший 13 месяцев назад")
    return plohie, horoshie, staryj_plohoj, staryj_horoshij


def vydano(baza):
    with closing(sqlite3.connect(str(baza))) as conn:
        return {r[0] for r in conn.execute("SELECT otzyv_id FROM zadachi WHERE vydano_den IS NOT NULL")}


def test_vydacha_5_5_5_0_v_odin_den(okruzhenie):
    baza = podgotovit(okruzhenie)
    napolnit(baza)
    with obshchee.soedinenie(baza) as conn:
        assert ochered.vydat_starye(conn, 1, DEN) == 5
        assert ochered.vydat_starye(conn, 1, DEN) == 0           # автоматически - раз в день
        assert ochered.schetchiki(conn, 1, DEN) == {"v_ocheredi": 18, "vydano_segodnya": 5, "mozhno_eshche": 5}
        assert [ochered.vydat_starye(conn, 1, DEN, eshche=True) for _ in range(4)] == [5, 5, 0, 0]   # 5 + 5 + 5 = 15, дальше нельзя
        assert ochered.schetchiki(conn, 1, DEN) == {"v_ocheredi": 8, "vydano_segodnya": 15, "mozhno_eshche": 0}
    assert len(vydano(baza)) == 15


def test_pervye_pyat_po_znachimosti_s_flagom_riska(okruzhenie):
    baza = podgotovit(okruzhenie)
    plohie, *_ = napolnit(baza)
    # самый старый из плохих (i=19, 20 дней назад + 10) с просьбой связаться должен выйти первым
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        conn.execute("UPDATE razbor SET prosit_svyaz = 1 WHERE otzyv_id = ?", (plohie[19],))
    with obshchee.soedinenie(baza) as conn:
        ochered.vydat_starye(conn, 1, DEN)
    assert vydano(baza) == {plohie[19], plohie[0], plohie[1], plohie[2], plohie[3]}   # флаг + 4 самых свежих


def test_vzyat_eshche_v_pervyj_raz_snachala_avto(okruzhenie):
    baza = podgotovit(okruzhenie)
    napolnit(baza)
    with obshchee.soedinenie(baza) as conn:
        assert ochered.vydat_starye(conn, 1, DEN, eshche=True) == 5
        assert ochered.schetchiki(conn, 1, DEN)["vydano_segodnya"] == 10


def test_nesdelannye_perehodyat_na_zavtra(okruzhenie):
    baza = podgotovit(okruzhenie)
    napolnit(baza)
    with obshchee.soedinenie(baza) as conn:
        ochered.vydat_starye(conn, 1, DEN)
        ochered.vydat_starye(conn, 1, DEN, eshche=True)
        ochered.vydat_starye(conn, 1, DEN, eshche=True)
        assert conn.execute("SELECT COUNT(*) FROM zadachi WHERE vydano_den IS NOT NULL").fetchone()[0] == 15
        zavtra = DEN + timedelta(days=1)
        assert ochered.vydat_starye(conn, 1, zavtra) == 0          # все 15 открыты
        otkryte = [r[0] for r in conn.execute("SELECT id FROM zadachi WHERE vydano_den IS NOT NULL ORDER BY id")]
        for zid in otkryte[:13]:
            conn.execute("UPDATE zadachi SET status = 'otvechena' WHERE id = ?", (zid,))
        posle = zavtra + timedelta(days=1)
        assert ochered.vydat_starye(conn, 1, posle) == 3           # 2 открытых + 3 = 5


def test_okna_horoshie_posle_plohih_starye_ne_vydayutsya(okruzhenie):
    baza = podgotovit(okruzhenie)
    plohie, horoshie, staryj_plohoj, staryj_horoshij = napolnit(baza)
    vsego = 0
    with obshchee.soedinenie(baza) as conn:
        for sdvig in range(10):
            den = DEN + timedelta(days=sdvig)
            n = ochered.vydat_starye(conn, 1, den)
            vsego += n
            vyd = {r[0] for r in conn.execute("SELECT otzyv_id FROM zadachi WHERE vydano_den = ?", (den.isoformat(),))}
            if vyd & set(horoshie):    # хорошие пошли в выдачу - значит, плохих в окне не осталось
                ostalos = conn.execute(
                    "SELECT COUNT(*) FROM zadachi z JOIN otzyvy o ON o.id = z.otzyv_id "
                    "WHERE z.vydano_den IS NULL AND o.zvezd <= 3 AND o.id != ?", (staryj_plohoj,)).fetchone()[0]
                assert ostalos == 0
            conn.execute("UPDATE zadachi SET status = 'otvechena' WHERE vydano_den IS NOT NULL")
        assert ochered.schetchiki(conn, 1, DEN + timedelta(days=9))["v_ocheredi"] == 0
    assert vsego == 23                                              # 20 плохих + 3 хороших
    assert staryj_plohoj not in vydano(baza)                        # плохой старше 12 месяцев - никогда
    assert staryj_horoshij not in vydano(baza)                      # хороший старше 12 месяцев - никогда


def test_vydacha_tolko_svoej_kliniki(okruzhenie):
    baza = podgotovit(okruzhenie)
    napolnit(baza)
    chuzhoj = dobavit_zadachu(baza, klinika_id=2, staryj=1, novyj=0, zvezd=1, data="2026-11-20")
    with obshchee.soedinenie(baza) as conn:
        ochered.vydat_starye(conn, 1, DEN)
    assert chuzhoj not in vydano(baza)
