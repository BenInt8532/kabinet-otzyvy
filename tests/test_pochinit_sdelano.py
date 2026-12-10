"""scripts/pochinit_sdelano.py: старые «Сделано» (zakryl «администратор», пустой отправленный текст, отзыв «не про нас» /
«не жалоба» без черновика) -> «Закрыто без ответа»; настоящий «Опубликовал» не трогается; повторный запуск ничего не меняет."""
from __future__ import annotations

import importlib.util
import sqlite3
from contextlib import closing
from pathlib import Path

from kabinet import baza as modul_bazy
from kabinet import obshchee
from tests.conftest import dobavit_zadachu

import pytest

_PUT = Path(__file__).resolve().parent.parent / "scripts" / "pochinit_sdelano.py"
if not _PUT.is_file():
    pytest.skip("разовый скрипт scripts/pochinit_sdelano.py в репозиторий не входит", allow_module_level=True)
_spec = importlib.util.spec_from_file_location("pochinit_sdelano", _PUT)
pochinit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pochinit)

KOGDA = "2026-12-01T13:20:00+05:00"
ZAKRYTA = {"status": "otvechena", "zakryl": "администратор", "opublikovano_kogda": KOGDA, "zakryto": KOGDA,
           "otpravlen_kogda": KOGDA}


def _zhurnal_opublikoval(baza, oid):
    with closing(sqlite3.connect(str(baza))) as c, c:
        c.execute("INSERT INTO zhurnal (otzyv_id, klinika_id, rol, kogda, deystvie, pole, bylo, stalo) "
                  "VALUES (?, 1, 'administrator', ?, 'opublikoval', 'status', 'otkryta', 'otvechena')", (oid, KOGDA))


def _baza(tmp_path):
    baza = tmp_path / "kabinet.db"
    with closing(sqlite3.connect(str(baza))) as c, c:
        modul_bazy.sozdat_shemu(c)
        c.execute("INSERT INTO kliniki (id, kod, nazvanie) VALUES (1, 'a', 'Клиника А')")
    sdelano = dobavit_zadachu(baza, put="не про нас", ne_pro_nas=1, otvet="", otpravlen="", **ZAKRYTA)
    sdelano_zh = dobavit_zadachu(baza, put="не жалоба", otvet="", otpravlen="", **ZAKRYTA)
    opublikoval = dobavit_zadachu(baza, put="плохой", otvet="Спасибо за отзыв", otpravlen="Спасибо за отзыв", **ZAKRYTA)
    # «Опубликовал» с пустым черновиком у обычного отзыва (не «не про нас») - не «Сделано»
    pustoj = dobavit_zadachu(baza, put="хороший", otvet="", otpravlen="", **ZAKRYTA)
    # до снимка отправленного текста его нет (NULL) - признака нет, не трогается
    bez_snimka = dobavit_zadachu(baza, put="не про нас", ne_pro_nas=1, otvet="",
                                 **{**ZAKRYTA, "otpravlen_kogda": None})
    otkryta = dobavit_zadachu(baza, put="не про нас", ne_pro_nas=1, otvet="")
    for oid in (sdelano, sdelano_zh, opublikoval, pustoj, bez_snimka):
        _zhurnal_opublikoval(baza, oid)
    return baza, {"sdelano": sdelano, "sdelano_zh": sdelano_zh, "opublikoval": opublikoval, "pustoj": pustoj,
                  "bez_snimka": bez_snimka, "otkryta": otkryta}


def _stroki(baza):
    with closing(sqlite3.connect(str(baza))) as c:
        c.row_factory = sqlite3.Row
        z = {r["otzyv_id"]: dict(r) for r in c.execute("SELECT * FROM zadachi")}
        v = {r["otzyv_id"]: dict(r) for r in c.execute("SELECT * FROM otvety")}
        j = [dict(r) for r in c.execute("SELECT * FROM zhurnal ORDER BY id")]
    return z, v, j


def test_pokaz_nichego_ne_menyaet(tmp_path):
    baza, ids = _baza(tmp_path)
    do = _stroki(baza)
    itog = pochinit.main([str(baza)])[0]
    assert itog["najdeno"] == sorted([ids["sdelano"], ids["sdelano_zh"]])
    assert itog["ispravleno"] == 0 and itog["kopiya"] is None
    assert _stroki(baza) == do


def test_sdelano_ispravlyaetsya_opublikoval_net(tmp_path):
    baza, ids = _baza(tmp_path)
    z_do, v_do, j_do = _stroki(baza)
    itog = pochinit.main(["--primenit", "--kopii", str(tmp_path / "kopii"), str(baza)])[0]
    assert itog["ispravleno"] == 2
    kopiya = Path(itog["kopiya"])
    assert kopiya.is_file()
    with closing(sqlite3.connect(str(kopiya))) as c:   # копия - база до правки
        assert c.execute("SELECT zakryl FROM zadachi WHERE otzyv_id = ?", (ids["sdelano"],)).fetchone()[0] == "администратор"

    z, v, j = _stroki(baza)
    for kl in ("sdelano", "sdelano_zh"):
        oid = ids[kl]
        assert z[oid]["status"] == "otvechena"
        assert z[oid]["zakryl"] == obshchee.ZAKRYL_NE_NUZHEN
        assert z[oid]["opublikovano_kogda"] is None
        assert z[oid]["zakryto"] == KOGDA                     # дата закрытия прежняя
        assert v[oid]["otpravlen"] is None and v[oid]["otpravlen_kogda"] is None
        # остальные поля задачи не менялись
        assert {k: x for k, x in z[oid].items() if k not in ("zakryl", "opublikovano_kogda")} == \
               {k: x for k, x in z_do[oid].items() if k not in ("zakryl", "opublikovano_kogda")}
    for kl in ("opublikoval", "pustoj", "bez_snimka", "otkryta"):
        assert z[ids[kl]] == z_do[ids[kl]] and v[ids[kl]] == v_do[ids[kl]]

    assert j[:len(j_do)] == j_do                              # старый журнал не меняется
    novye = j[len(j_do):]
    assert len(novye) == 4 and {r["rol"] for r in novye} == {"система"}
    assert {(r["otzyv_id"], r["pole"], r["stalo"]) for r in novye} == {
        (ids["sdelano"], "zakryl", obshchee.ZAKRYL_NE_NUZHEN),
        (ids["sdelano"], "prichina", "Закрыто без ответа: отзыв не про клинику"),
        (ids["sdelano_zh"], "zakryl", obshchee.ZAKRYL_NE_NUZHEN),
        (ids["sdelano_zh"], "prichina", "Закрыто без ответа: отзыв не жалоба"),
    }


def test_povtornyj_zapusk_nichego_ne_menyaet(tmp_path):
    baza, _ids = _baza(tmp_path)
    pochinit.main(["--primenit", "--kopii", str(tmp_path / "kopii"), str(baza)])
    posle = _stroki(baza)
    itog = pochinit.main(["--primenit", "--kopii", str(tmp_path / "kopii2"), str(baza)])[0]
    assert itog["najdeno"] == [] and itog["ispravleno"] == 0 and itog["kopiya"] is None
    assert _stroki(baza) == posle
    assert not (tmp_path / "kopii2").exists()


def test_otkrytye_snova_tolko_pokazyvayutsya(tmp_path):
    """«Сделано», которое сверка с площадкой открыла снова: в отчёте отдельно, не правится."""
    baza, _ids = _baza(tmp_path)
    oid = dobavit_zadachu(baza, put="не про нас", ne_pro_nas=1, otvet="", otpravlen="", otpravlen_kogda=KOGDA,
                          status="otkryta", net_na_ploshchadke="2026-12-07")
    _zhurnal_opublikoval(baza, oid)
    with closing(sqlite3.connect(str(baza))) as c, c:
        c.execute("INSERT INTO zhurnal (otzyv_id, klinika_id, rol, kogda, deystvie, pole, bylo, stalo) VALUES "
                  "(?, 1, 'система', '2026-12-07T10:00:00+05:00', 'net_otveta_na_ploshchadke', 'status', 'otvechena', "
                  "'otkryta')", (oid,))
    do = _stroki(baza)[0][oid]
    itog = pochinit.main(["--primenit", "--kopii", str(tmp_path / "kopii"), str(baza)])[0]
    assert [s["otzyv_id"] for s in itog["otkryty_snova"]] == [oid]
    assert oid not in itog["najdeno"]
    assert _stroki(baza)[0][oid] == do


def test_staraya_shema_bez_snimka_ne_pravitsya(tmp_path):
    """Схема без снимка (нет otvety.otpravlen) - признака нет, база не меняется."""
    baza = tmp_path / "staraya.db"
    with closing(sqlite3.connect(str(baza))) as c, c:
        c.execute("CREATE TABLE otvety (otzyv_id INTEGER, otvet TEXT, tekst_admin TEXT)")
        c.execute("CREATE TABLE zadachi (id INTEGER PRIMARY KEY, otzyv_id INTEGER, status TEXT, zakryl TEXT)")
        c.execute("INSERT INTO zadachi (otzyv_id, status, zakryl) VALUES (1, 'otvechena', 'администратор')")
    itog = pochinit.main(["--primenit", "--kopii", str(tmp_path / "kopii"), str(baza)])[0]
    assert itog["dostupen"] is False and itog["ispravleno"] == 0
    with closing(sqlite3.connect(str(baza))) as c:
        assert c.execute("SELECT zakryl FROM zadachi").fetchone()[0] == "администратор"
