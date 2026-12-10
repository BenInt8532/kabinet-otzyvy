"""Правила площадок → что делает модуль: все случаи из правил площадок обрабатываются, всё записывается в сбор.

(1) комментарии 2ГИС - в test_kommentarii_2gis.py, здесь не проверяются.
(2) Яндекс: если автор отредактирует отзыв, сервис удалит официальный ответ - пропавший ответ Яндекса = снят площадкой
    после правки отзыва; задача снова открыта, кто бы ни отвечал; ответ в истории, не удалён.
(3) старый отзыв с ответом клиники - во всех списках, в очередь ответа не идёт.
"""
from __future__ import annotations

import pytest

from test_otvety_ploshchadki import (POLYA, SEJCHAS, TEKST, _proverit, csv_fajl, klient_pl, starij, vhod,  # noqa: F401
                                     zadacha, zagruzit_v, zapis)
from kabinet import otvety_ploshchadki as op


# ---------- (2) Яндекс: ответ снят после правки отзыва ----------

@pytest.mark.parametrize("zakryl", ["ploshchadka", "администратор"])
def test_2_yandeks_snyal_otvet_zadacha_otkryta(klient_pl, okruzhenie, tmp_path, zakryl):
    baza = okruzhenie["baza"]
    oid = starij(baza, ploshchadka="Яндекс")
    op.zagruzit(csv_fajl(tmp_path, [zapis(файл="001-yandex")]), baza, ploshchadka="Яндекс")
    if zakryl != "ploshchadka":                     # ответ публиковали из кабинета, сбор его увидел
        from contextlib import closing
        import sqlite3
        with closing(sqlite3.connect(str(baza))) as conn, conn:
            conn.execute("UPDATE zadachi SET zakryl = ? WHERE otzyv_id = ?", (zakryl, oid))
    assert zadacha(baza, oid)["status"] == "otvechena"
    op.zagruzit(csv_fajl(tmp_path, [zapis(файл="001-yandex", есть_ответ="0", дата_ответа="", ответ="")], "b.csv"), baza,
                sbor_polnyj=True, ploshchadka="Яндекс")
    z = zadacha(baza, oid)
    assert (z["status"], z["zakryl"], z["pl_tekst"]) == ("otkryta", None, None)
    vhod(klient_pl, "администратор")
    t = klient_pl.get(f"/otzyv/{oid}").text
    assert "снят площадкой после правки отзыва" in t and "Здравствуйте, нам жаль" in t      # ответ не удалён - в истории


def test_2_2gis_snyatyj_otvet_kak_bylo(klient_pl, okruzhenie, tmp_path):
    """2ГИС ответ при правке не удаляет: пропавший ответ 2ГИС - не «снят после правки»; ответ из кабинета, которого на
    площадке нет дольше 5 дней, возвращает задачу («На площадке ответа нет»)."""
    baza = okruzhenie["baza"]
    oid = starij(baza)
    zagruzit_v(okruzhenie, [zapis()])
    from contextlib import closing
    import sqlite3
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        conn.execute("UPDATE zadachi SET zakryl = 'администратор' WHERE otzyv_id = ?", (oid,))
    op.zagruzit(csv_fajl(tmp_path, [zapis(есть_ответ="0", дата_ответа="", ответ="")], "b.csv"), baza, sbor_polnyj=True)
    z = zadacha(baza, oid)
    assert (z["status"], z["net_na_ploshchadke"]) == ("otkryta", "2026-12-10")
    with closing(sqlite3.connect(str(baza))) as conn:
        assert conn.execute("SELECT prichina FROM otvety_pl_istoriya WHERE otzyv_id = ?", (oid,)).fetchall() == [("snyat",)]


# ---------- (3) старый с ответом клиники: в списках есть, в очереди нет ----------

def test_3_staryj_s_otvetom_v_spiskah_no_ne_v_ocheredi(klient_pl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = starij(baza, kopiya_upr='["opasnyj"]', komu="upravlyayushchij")
    zagruzit_v(okruzhenie, [zapis()])
    assert (zadacha(baza, oid)["status"], zadacha(baza, oid)["zakryl"]) == ("otvechena", "ploshchadka")
    assert _proverit(baza) == ([], [])                                       # не в «Проверить»
    vhod(klient_pl, "администратор")
    assert f'href="/otzyv/{oid}"' not in klient_pl.get("/spisok").text      # не в задачах на сегодня
    assert f'href="/otzyv/{oid}"' in klient_pl.get("/otzyvy").text          # в «Все отзывы клиники»
    t = klient_pl.get(f"/otzyv/{oid}").text
    assert t.index("Ответ клиники на площадке") < t.index("Предложенный ответ — показать")
