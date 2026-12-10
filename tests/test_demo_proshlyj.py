"""Полная демо-база (кабинеты максимально полные, чтобы показать, как выглядят все случаи):
«У автора есть прошлый отзыв» - у настоящего отзыва только среди настоящих, у демо - только среди демо той же клиники.
"""
from __future__ import annotations

from conftest import dobavit_zadachu
from kabinet import importer, izmeneniya, obshchee


def proshlyj(baza, oid):
    with obshchee.soedinenie(baza) as conn:
        r = izmeneniya.proshlyj_otzyv_avtora(conn, 1, oid)
        return r["id"] if r else None


def test_02_proshlyj_otzyv_demo_i_nastoyashchie_ne_smeshivayutsya(okruzhenie):
    importer.importirovat_vse()            # клиники А и Б
    baza = okruzhenie["baza"]
    nast_rannij = dobavit_zadachu(baza, avtor_id="u-1", data="2026-11-01", demo=0)
    demo_rannij = dobavit_zadachu(baza, avtor_id="u-1", data="2026-11-05", demo=1)
    nast_novyj = dobavit_zadachu(baza, avtor_id="u-1", data="2026-11-20", demo=0)
    demo_novyj = dobavit_zadachu(baza, avtor_id="u-1", data="2026-11-21", demo=1)
    dobavit_zadachu(baza, klinika_id=2, avtor_id="u-1", data="2026-11-02", demo=1)     # другая клиника - не в счёт
    assert proshlyj(baza, nast_novyj) == nast_rannij          # настоящий - только среди настоящих (как было)
    assert proshlyj(baza, demo_novyj) == demo_rannij          # демо - только среди демо той же клиники
    assert proshlyj(baza, demo_rannij) is None
