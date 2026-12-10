"""У администратора открытых старых одновременно не больше 15; при 15 «Взять ещё» неактивна."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import date

from conftest import dobavit_zadachu
from kabinet import ochered
from kabinet.baza import sozdat_shemu

DEN = date(2026, 12, 10)


def _staryj(baza, **polya):
    return dobavit_zadachu(baza, novyj=0, staryj=1, zvezd=2, data="2026-11-01", **polya)


def _soedinenie(baza):
    conn = sqlite3.connect(str(baza))
    conn.row_factory = sqlite3.Row
    sozdat_shemu(conn)
    return conn


def test_potolok_pyatnadcat_otkrytyh_starykh(klient, okruzhenie):
    baza = okruzhenie["baza"]
    for _ in range(15):
        _staryj(baza, vydano_den="2026-12-09")          # 15 уже висят открытыми (выданы вчера)
    for _ in range(10):
        _staryj(baza)                                    # ещё 10 ждут в очереди
    with closing(_soedinenie(baza)) as conn:
        sch = ochered.schetchiki(conn, 1, DEN)
        assert sch["v_ocheredi"] >= 10 and sch["mozhno_eshche"] == 0             # «Взять ещё» неактивна
        assert ochered.vydat_starye(conn, 1, DEN, eshche=True) == 0
        conn.execute("UPDATE zadachi SET status = 'otvechena' WHERE vydano_den IS NOT NULL AND id IN "
                     "(SELECT id FROM zadachi WHERE vydano_den IS NOT NULL LIMIT 3)")        # разобрали три
        sch = ochered.schetchiki(conn, 1, DEN)
        assert sch["mozhno_eshche"] == 3                                           # до потолка осталось три
        assert ochered.vydat_starye(conn, 1, DEN, eshche=True) == 3
        assert ochered.schetchiki(conn, 1, DEN)["mozhno_eshche"] == 0


# ---------- текст после «Взять ещё», когда выдать нельзя: причина различается ----------

def test_tekst_upor_potolok_otkrytyh(klient, okruzhenie):
    from kabinet import marshruty_spisok
    baza = okruzhenie["baza"]
    for _ in range(15):
        _staryj(baza, vydano_den="2026-12-09")          # 15 взятых висят открытыми, сегодня ничего не выдано
    for _ in range(3):
        _staryj(baza)
    with closing(_soedinenie(baza)) as conn:
        assert ochered.vydat_starye(conn, 1, DEN, eshche=True) == 0
        upor = ochered.upor_starykh(conn, 1, DEN)
        sch = ochered.schetchiki(conn, 1, DEN)
    assert upor == "potolok"
    assert marshruty_spisok._soobshchenie("0", sch, upor) == "Сначала ответьте на взятые 15"


def test_tekst_upor_dnevnoj_predel(klient, okruzhenie):
    from kabinet import marshruty_spisok
    baza = okruzhenie["baza"]
    for _ in range(20):
        _staryj(baza)
    with closing(_soedinenie(baza)) as conn, conn:
        ochered.vydat_starye(conn, 1, DEN)
        vydano = 0
        for _ in range(5):
            vydano += ochered.vydat_starye(conn, 1, DEN, eshche=True)
        conn.execute("UPDATE zadachi SET status = 'otvechena' WHERE vydano_den IS NOT NULL")   # открытых взятых нет
        upor = ochered.upor_starykh(conn, 1, DEN)
        sch = ochered.schetchiki(conn, 1, DEN)
    assert sch["vydano_segodnya"] == 15 and upor == "den"
    assert marshruty_spisok._soobshchenie("0", sch, upor) == "Сегодня уже взяли 15"
    assert marshruty_spisok._soobshchenie("0", sch, "") == "Сегодня уже взяли 15"
