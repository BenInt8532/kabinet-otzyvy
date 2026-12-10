"""Импорт v2: сроки, короткий ответ, обновление «не разобранных», пересчёт открытых, новые клиники без правок кода."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest

from kabinet import importer, obshchee

NE_RAZOBRAN = "не разобран (GigaChat не ответил) — проверьте"
SROK_OBYCHNYJ = "до конца следующего дня"
SROK_RAZBOR = "до конца следующего дня + полный за 3 дня"


def zapis(data, zvezd, tekst, srok=SROK_OBYCHNYJ, pometki=None, komu="координатор", put="плохой", otvet="Черновик", **dop):
    return {"data": data, "zvezd": str(zvezd), "tekst": tekst, "razbor": {"otsenka_po_tekstu": zvezd},
            "pometki": pometki or [], "put": put, "komu": komu, "srok": srok, "temy": [], "opasnyj": [],
            "ushel": False, "otvet": otvet, **dop}


def napisat(put, zapisi, konec=""):
    put.write_text("".join(json.dumps(z, ensure_ascii=False) + "\n" for z in zapisi) + konec, encoding="utf-8")


def klinika_a(okruzhenie, zapisi, konec=""):
    """Подставляет клинике A свой jsonl (клиника Б остаётся на файле из tests/dannye)."""
    fajl = okruzhenie["papka"] / "a.jsonl"
    napisat(fajl, zapisi, konec)
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    konfig[0]["istochnik"] = str(fajl)
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    return fajl


def zapros(okruzhenie, sql, *args):
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn:
        return conn.execute(sql, args).fetchall()


SEJCHAS = datetime(2026, 11, 27, 12, 0, tzinfo=obshchee.TZ)


@pytest.fixture
def vremya(monkeypatch):
    """«Сейчас» зафиксировано (27.11): отзывы от 26.11 - новые (не старше 7 дней, importer.SVEZHIJ_DNEJ) в любой день
    прогона; без этого тесты сроков падали бы через неделю - отзывы становились бы старыми."""
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)


def itog_a(itogi):
    return next(i for i in itogi if i["kod"] == "a")


def test_povtornyj_import_dobavlyaet_tolko_novye(okruzhenie):
    z1, z2 = zapis("2026-11-26", 2, "первый плохой"), zapis("2026-11-27", 1, "второй плохой")
    fajl = klinika_a(okruzhenie, [z1, z2])
    pervyj = itog_a(importer.importirovat_vse())
    assert pervyj["dobavleno"] == 2
    vtoroj = importer.importirovat_vse()
    assert itog_a(vtoroj)["dobavleno"] == 0 and itog_a(vtoroj)["propushcheno"] == 2
    assert "добавлено 0" in importer.stroka_itoga(itog_a(vtoroj))
    napisat(fajl, [z1, z2, zapis("2026-11-28", 3, "третий, файл подрос")])      # растущий файл
    assert itog_a(importer.importirovat_vse())["dobavleno"] == 1
    assert zapros(okruzhenie, "SELECT COUNT(*) FROM otzyvy WHERE klinika_id = 1")[0][0] == 3


def test_nedopisannaya_stroka_nepolnaya(okruzhenie):
    klinika_a(okruzhenie, [zapis("2026-11-26", 2, "целая")], konec='{"data": "2026-11-27", "zvezd": "2", "tekst": "недопис')
    a = itog_a(importer.importirovat_vse())
    assert a["dobavleno"] == 1 and a["nepolnyh"] == 1


def test_ne_razobran_zamenyaetsya_razobrannym(okruzhenie):
    ne_razobrannyj = zapis("2026-11-27", 1, "Долго ждал и ушёл", pometki=[NE_RAZOBRAN], otvet="")
    fajl = klinika_a(okruzhenie, [ne_razobrannyj])
    importer.importirovat_vse()
    otzyv = zapros(okruzhenie, "SELECT id FROM otzyvy WHERE tekst = 'Долго ждал и ушёл'")[0][0]
    assert zapros(okruzhenie, "SELECT ne_razobran FROM razbor WHERE otzyv_id = ?", otzyv)[0][0] == 1
    # администратор успел поправить текст ответа
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn, conn:
        conn.execute("UPDATE otvety SET tekst_admin = 'Моя правка', izmeneno = '2026-11-28T10:00:00+05:00' WHERE otzyv_id = ?", (otzyv,))
    # цепочка прислала разобранную запись (тот же data/zvezd/tekst, без пометки), теперь для управляющего
    razobrannyj = zapis("2026-11-27", 1, "Долго ждал и ушёл", komu="УПРАВЛЯЮЩИЙ (опасный: вред)", otvet="Новый черновик",
                        srok="без срока — напоминание", opasnyj=["vred"])
    napisat(fajl, [razobrannyj])
    a = itog_a(importer.importirovat_vse())
    assert a["obnovleno"] == 1 and a["dobavleno"] == 0 and a["propushcheno"] == 0
    assert zapros(okruzhenie, "SELECT ne_razobran, komu FROM razbor WHERE otzyv_id = ?", otzyv)[0] == (0, "upravlyayushchij")
    assert zapros(okruzhenie, "SELECT otvet, tekst_admin, izmeneno FROM otvety WHERE otzyv_id = ?", otzyv)[0] == (
        "Новый черновик", "Моя правка", "2026-11-28T10:00:00+05:00")
    assert zapros(okruzhenie, "SELECT komu, srok FROM zadachi WHERE otzyv_id = ?", otzyv)[0] == ("upravlyayushchij", None)
    # ещё один запуск ничего не меняет
    assert itog_a(importer.importirovat_vse())["obnovleno"] == 0


def test_obnovlenie_ne_zatiraet_status_zadachi(okruzhenie):
    """T-01-10: уже закрытая задача остаётся закрытой и у того же адресата; «разобран» назад в «не разобран» не меняется."""
    fajl = klinika_a(okruzhenie, [zapis("2026-11-27", 1, "Плохо", pometki=[NE_RAZOBRAN], otvet="")])
    importer.importirovat_vse()
    otzyv = zapros(okruzhenie, "SELECT id FROM otzyvy WHERE tekst = 'Плохо'")[0][0]
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn, conn:
        conn.execute("UPDATE zadachi SET status = 'otvechena' WHERE otzyv_id = ?", (otzyv,))
    napisat(fajl, [zapis("2026-11-27", 1, "Плохо", komu="УПРАВЛЯЮЩИЙ (опасный: вред)", otvet="Разобран")])
    importer.importirovat_vse()
    assert zapros(okruzhenie, "SELECT status, komu FROM zadachi WHERE otzyv_id = ?", otzyv)[0] == ("otvechena", "administrator")
    assert zapros(okruzhenie, "SELECT otvet FROM otvety WHERE otzyv_id = ?", otzyv)[0][0] == "Разобран"
    # потом цепочка снова прислала бы «не разобран» - разобранную запись это не затирает
    napisat(fajl, [zapis("2026-11-27", 1, "Плохо", pometki=[NE_RAZOBRAN], otvet="")])
    assert itog_a(importer.importirovat_vse())["obnovleno"] == 0
    assert zapros(okruzhenie, "SELECT ne_razobran FROM razbor WHERE otzyv_id = ?", otzyv)[0][0] == 0


def test_sroki_i_korotkij_otvet_zapisany(vremya, okruzhenie):
    klinika_a(okruzhenie, [
        zapis("2026-11-26", 2, "с разбором", srok=SROK_RAZBOR),
        zapis("2026-11-26", 1, "срочно", srok="СРОЧНО, в тот же день", pometki=["нужна помощь сейчас — связаться сегодня"]),
        zapis("2026-11-26", 3, "не жалоба", srok="—", put="не жалоба"),
        zapis("2026-11-26", 5, "хороший", srok="24 ч", put="хороший"),
        zapis("2026-10-01", 2, "старый плохой", srok=SROK_RAZBOR),
    ])
    importer.importirovat_vse()

    def stroka(tekst):
        return zapros(okruzhenie,
                      "SELECT z.srok, z.srok_polnyj, z.staryj, v.korotkij FROM zadachi z JOIN otzyvy o ON o.id = z.otzyv_id "
                      "JOIN otvety v ON v.otzyv_id = o.id WHERE o.tekst = ?", tekst)[0]

    srok, polnyj, staryj, korotkij = stroka("с разбором")
    assert (srok, polnyj, staryj) == ("2026-11-27T23:59:59+05:00", "2026-12-03T23:59:59+05:00", 0)
    assert korotkij.startswith("Спасибо, что написали.") and korotkij.endswith("Команда клиники «Клиника А»")
    assert "\n\n" in korotkij
    assert stroka("срочно")[:3] == ("2026-11-26T23:59:59+05:00", None, 0) and stroka("срочно")[3] is None
    assert stroka("не жалоба")[:3] == (None, None, 0)
    assert stroka("хороший")[:2] == ("2026-11-27T23:59:59+05:00", None)
    assert stroka("старый плохой")[:3] == (None, None, 1)


def test_tretya_klinika_bez_pravok_koda(okruzhenie):
    tretij = okruzhenie["papka"] / "c.jsonl"
    napisat(tretij, [zapis("2026-11-26", 2, "из третьей клиники")])
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    konfig.append({"kod": "c", "nazvanie": "Клиника В", "gorod": "Алматы", "ploshchadka": "2ГИС", "url_otzyvov": "https://example.test/c",
                   "podpis": "Команда клиники «Клиника В»", "podklyuchena": "2026-11-25", "istochnik": str(tretij), "primechanie": ""})
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    c = next(i for i in importer.importirovat_vse() if i["kod"] == "c")
    assert c["dobavleno"] == 1
    assert zapros(okruzhenie, "SELECT COUNT(*) FROM otzyvy o JOIN kliniki k ON k.id = o.klinika_id WHERE k.kod = 'c'")[0][0] == 1


def test_otsutstvuyushchij_fajl_bez_oshibki(okruzhenie):
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    konfig[0]["istochnik"] = str(okruzhenie["papka"] / "net-takogo.jsonl")
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    a = itog_a(importer.importirovat_vse())
    assert a["primechanie"] == "файл разбора ещё не создан" and a["dobavleno"] == 0
    assert "файл разбора ещё не создан" in importer.stroka_itoga(a)


def test_podklyuchena_pereschityvaet_novye_i_sroki(vremya, okruzhenie):
    klinika_a(okruzhenie, [zapis("2026-11-26", 2, "пересчёт", srok=SROK_RAZBOR)])
    importer.importirovat_vse()
    sql = ("SELECT o.novyj, z.staryj, z.srok, z.srok_polnyj, z.vydano_den FROM zadachi z JOIN otzyvy o ON o.id = z.otzyv_id "
           "WHERE o.tekst = 'пересчёт'")
    assert zapros(okruzhenie, sql)[0] == (1, 0, "2026-11-27T23:59:59+05:00", "2026-12-03T23:59:59+05:00", None)
    importer.importirovat_vse(podklyuchena="2026-11-27")          # отзыв стал старым
    assert zapros(okruzhenie, sql)[0] == (0, 1, None, None, None)
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn, conn:
        conn.execute("UPDATE zadachi SET vydano_den = '2026-11-28'")
    importer.importirovat_vse(podklyuchena="2026-11-20")          # снова новый, выдача старых не трогается
    assert zapros(okruzhenie, sql)[0] == (1, 0, "2026-11-27T23:59:59+05:00", "2026-12-03T23:59:59+05:00", "2026-11-28")
