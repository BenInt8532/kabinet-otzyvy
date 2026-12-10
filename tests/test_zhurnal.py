"""Модель и версия промпта у каждого разбора (razbor.model / prompt_versiya /
razobrano_kogda) и журнал изменений zhurnal по действиям человека - в той же транзакции, что и изменение."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import baza as modul_bazy
from kabinet import importer, obshchee, zametki

KLINIKA_A = 1
SEJCHAS = datetime(2026, 12, 1, 12, 0, tzinfo=obshchee.TZ)
KOGDA = SEJCHAS.isoformat(timespec="seconds")
NEIZV = "неизвестно"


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


def adm(kl):
    assert vojti(kl, KLINIKA_A, "администратор", PAROL_ADMIN).status_code == 303


def upr(kl):
    assert vojti(kl, KLINIKA_A, "управляющий", PAROL_UPRAV).status_code == 303


def zhurnal(baza, otzyv_id=None) -> list[dict]:
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        sql = "SELECT otzyv_id, klinika_id, rol, kogda, deystvie, pole, bylo, stalo FROM zhurnal"
        args: tuple = ()
        if otzyv_id is not None:
            sql, args = sql + " WHERE otzyv_id = ?", (otzyv_id,)
        return [dict(r) for r in conn.execute(sql + " ORDER BY id", args)]


def polya(stroki) -> dict:
    """{pole: (bylo, stalo)} строк журнала."""
    return {s["pole"]: (s["bylo"], s["stalo"]) for s in stroki}


def zadacha(baza, otzyv_id) -> dict:
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return dict(conn.execute("SELECT * FROM zadachi WHERE otzyv_id = ?", (otzyv_id,)).fetchone())


def obshchie_polya(stroki, otzyv_id, rol, deystvie):
    assert stroki, "в журнале нет строк"
    for s in stroki:
        assert (s["otzyv_id"], s["klinika_id"], s["rol"], s["kogda"], s["deystvie"]) == (otzyv_id, KLINIKA_A, rol, KOGDA, deystvie)


# ---------- миграция ----------

def test_01_staraya_baza_poluchaet_kolonki_i_zhurnal(tmp_path):
    put = tmp_path / "staraya.db"
    with closing(sqlite3.connect(str(put))) as conn, conn:
        conn.executescript(modul_bazy.SHEMA)            # схема до миграций: ни model, ни zhurnal
        assert "model" not in {r[1] for r in conn.execute("PRAGMA table_info(razbor)")}
        conn.execute("INSERT INTO kliniki (id, kod, nazvanie) VALUES (1, 'a', 'А')")
        conn.execute("INSERT INTO otzyvy (id, klinika_id, klyuch) VALUES (1, 1, 'k1')")
        conn.execute("INSERT INTO razbor (otzyv_id, put) VALUES (1, 'плохой')")
        modul_bazy.sozdat_shemu(conn)
        r = conn.execute("SELECT model, prompt_versiya, razobrano_kogda FROM razbor WHERE otzyv_id = 1").fetchone()
        assert tuple(r) == (NEIZV, NEIZV, NEIZV)                          # уже лежавший разбор - «неизвестно»
        kolonki = [x[1] for x in conn.execute("PRAGMA table_info(zhurnal)")]
        assert kolonki == ["id", "otzyv_id", "klinika_id", "rol", "kogda", "deystvie", "pole", "bylo", "stalo"]
        modul_bazy.sozdat_shemu(conn)                     # повтор безопасен
        assert conn.execute("PRAGMA user_version").fetchone()[0] == modul_bazy.VERSIYA_SHEMY


# ---------- модель и версия промпта при импорте ----------

@pytest.mark.parametrize("imya, ozhidaemo", [
    ("konvejer3-klinika-g4-v9r.jsonl", {"model": "GigaChat-4-708B-A41B", "prompt_versiya": "v9r"}),
    ("konvejer3-demo-nabor-g4-v8.jsonl", {"model": "GigaChat-4-708B-A41B", "prompt_versiya": "v8"}),
    ("konvejer3-g4v9-2gis-test-clinic.jsonl", {"model": "GigaChat-4-708B-A41B", "prompt_versiya": "v9"}),
    ("konvejer3-demo-nabor-g35.jsonl", {"model": "GigaChat-3.5-Ultra-Reasoning"}),
    ("konvejer3-klinika-g3u.jsonl", {"model": "GigaChat-3-Ultra"}),
    ("konvejer3-novye-test-clinic-20261202-0147.jsonl", {"razobrano_kogda": "2026-12-02T01:47"}),
    ("konvejer3-demo-test-clinic.jsonl", {}),
    ("konvejer3-demo-nabor3.jsonl", {}),
    ("", {}),
])
def test_02_iz_imeni_fajla(imya, ozhidaemo):
    assert importer.iz_imeni_fajla(imya) == ozhidaemo


def _zapis(tekst, **dop):
    return {"data": "2026-11-28", "zvezd": "2", "tekst": tekst, "razbor": {"otsenka_po_tekstu": 2}, "pometki": [],
            "put": "плохой", "komu": "координатор", "srok": "до конца следующего дня", "temy": [], "opasnyj": [],
            "ushel": False, "otvet": "Черновик", **dop}


def test_03_import_zapolnyaet_model_iz_zapisi_imeni_ili_neizvestno(okruzhenie):
    fajl = okruzhenie["papka"] / "konvejer3-klinika-g4-v8.jsonl"
    fajl.write_text("\n".join(json.dumps(z, ensure_ascii=False) for z in (
        _zapis("ИЗ-ЗАПИСИ", model="GigaChat-Test", prompt_versiya="razbor-v10", razobrano_kogda="2026-12-02T03:00"),
        _zapis("ИЗ-ИМЕНИ"),
        _zapis("ЧАСТЬ-ИЗ-ЗАПИСИ", prompt_versiya="v11"),
    )) + "\n", encoding="utf-8")
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    konfig[0]["istochnik"] = str(fajl)
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    importer.importirovat_vse()
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn:
        po_tekstu = {r[0]: tuple(r[1:]) for r in conn.execute(
            "SELECT o.tekst, r.model, r.prompt_versiya, r.razobrano_kogda, o.klinika_id FROM otzyvy o "
            "JOIN razbor r ON r.otzyv_id = o.id")}
    assert po_tekstu["ИЗ-ЗАПИСИ"] == ("GigaChat-Test", "razbor-v10", "2026-12-02T03:00", 1)
    assert po_tekstu["ИЗ-ИМЕНИ"] == ("GigaChat-4-708B-A41B", "v8", NEIZV, 1)
    assert po_tekstu["ЧАСТЬ-ИЗ-ЗАПИСИ"] == ("GigaChat-4-708B-A41B", "v11", NEIZV, 1)
    # клиника Б - файл tests/dannye/klinika-b.jsonl: ни полей в записи, ни метки в имени
    b = [v for v in po_tekstu.values() if v[3] == 2]
    assert b and all(v[:3] == (NEIZV, NEIZV, NEIZV) for v in b)


def test_04_modeli_i_promta_na_ekrane_net(kl, okruzhenie):
    """Модель в черновике не нужна: техническая информация не выводится.
    Модель и версия промпта есть в базе, на карточке (обеих ролей) их нет; служебные пометки
    цепочки (остаток редактора, маршрут по звёздам, «GigaChat не ответил») - тоже нет."""
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="С моделью", pometki='["после редактора осталось: зуб", '
                          '"короткий текст: по тексту 1, звёзд 5 — маршрут по звёздам", "не разобран (GigaChat не ответил) — проверьте"]')
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        conn.execute("UPDATE razbor SET model = 'GigaChat-3-Ultra', prompt_versiya = 'v8' WHERE otzyv_id = ?", (oid,))
    adm(kl)
    t = kl.get(f"/otzyv/{oid}").text
    for slovo in ("подготовил ИИ", "GigaChat", "промпт", "model-razbora", "неизвестно", "после редактора",
                  "маршрут по звёздам"):
        assert slovo not in t, slovo
    with closing(sqlite3.connect(str(baza))) as conn:
        assert conn.execute("SELECT model, prompt_versiya FROM razbor WHERE otzyv_id = ?", (oid,)).fetchone() ==             ("GigaChat-3-Ultra", "v8")                                            # в базе остаются


# ---------- журнал: действия администратора ----------

def test_05_pravka_otveta(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza)
    adm(kl)
    assert kl.post(f"/otzyv/{oid}/izmenit", data={"tekst": " Новый текст "}).status_code == 303
    kl.post(f"/otzyv/{oid}/izmenit", data={"tekst": "Второй текст"})
    s = zhurnal(baza, oid)
    obshchie_polya(s, oid, "administrator", "pravka_otveta")
    assert [(x["pole"], x["bylo"], x["stalo"]) for x in s] == [("tekst_admin", None, "Новый текст"),
                                                                ("tekst_admin", "Новый текст", "Второй текст")]


def test_06_pravka_s_oshibkoj_ne_pishet_zhurnal(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza)
    adm(kl)
    assert kl.post(f"/otzyv/{oid}/izmenit", data={"tekst": "   "}).status_code == 400
    assert zhurnal(baza, oid) == []


def test_07_opublikoval_zakryvaet_zadachu(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza)
    adm(kl)
    assert kl.post(f"/otzyv/{oid}/opublikoval").status_code == 303
    s = zhurnal(baza, oid)
    obshchie_polya(s, oid, "administrator", "opublikoval")
    assert polya(s) == {"status": ("otkryta", "otvechena")}
    kl.post(f"/otzyv/{oid}/opublikoval")                   # повторное нажатие ничего не меняет - и журнал тоже
    assert len(zhurnal(baza, oid)) == 1


def test_08_korotkij_otvet(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, srok_polnyj="2026-12-04T23:59:59+05:00", korotkij="Коротко", tekst_admin="Правка")
    adm(kl)
    assert kl.post(f"/otzyv/{oid}/opublikoval").status_code == 303
    s = zhurnal(baza, oid)
    obshchie_polya(s, oid, "administrator", "opublikoval_korotkij")
    assert polya(s) == {"status": ("otkryta", "korotkij_opublikovan"), "tekst_admin": ("Правка", None)}
    # повторная отправка той же формы первого этапа (двойной клик, status_bylo=otkryta) задачу не закрывает
    assert kl.post(f"/otzyv/{oid}/opublikoval", data={"status_bylo": "otkryta"}).status_code == 303
    assert zadacha(baza, oid)["status"] == "korotkij_opublikovan"
    assert [x for x in zhurnal(baza, oid) if x["deystvie"] == "opublikoval"] == []
    # второй этап - полный ответ: форма страницы после первого этапа шлёт status_bylo=korotkij_opublikovan
    kl.post(f"/otzyv/{oid}/opublikoval", data={"status_bylo": "korotkij_opublikovan"})
    vtoroj = [x for x in zhurnal(baza, oid) if x["deystvie"] == "opublikoval"]
    assert polya(vtoroj) == {"status": ("korotkij_opublikovan", "otvechena")}


def test_08a_dvojnoj_klik_korotkij_forma_i_upravlyayushchij(kl, okruzhenie):
    """Проверка кода, H-1: в форме «Опубликовал» - скрытый текущий статус; у управляющего повтор первого этапа тоже не закрывает."""
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, srok_polnyj="2026-12-04T23:59:59+05:00", korotkij="Коротко")
    adm(kl)
    assert '<input type="hidden" name="status_bylo" value="otkryta">' in kl.get(f"/otzyv/{oid}").text
    upr(kl)
    assert '<input type="hidden" name="status_bylo" value="otkryta">' in kl.get(f"/otzyv/{oid}").text
    for _ in range(2):                                      # двойной клик: оба запроса со страницы, где статус «otkryta»
        assert kl.post(f"/upravlyayushchij/otzyv/{oid}/opublikoval", data={"status_bylo": "otkryta"}).status_code == 303
    assert zadacha(baza, oid)["status"] == "korotkij_opublikovan"
    assert [x["deystvie"] for x in zhurnal(baza, oid)] == ["opublikoval_korotkij"]


def test_08b_gonka_update_sveryaet_status(kl, okruzhenie):
    """Проверка кода, H-1: задача прочитана со статусом «otkryta», но до записи её уже изменили - UPDATE ничего не меняет,
    журнал не пишется."""
    from kabinet import marshruty_kartochka
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, srok_polnyj="2026-12-04T23:59:59+05:00", korotkij="Коротко")
    with obshchee.soedinenie(baza) as conn:
        z = dict(conn.execute("SELECT z.id, z.status, z.srok_polnyj, v.korotkij FROM zadachi z "
                              "LEFT JOIN otvety v ON v.otzyv_id = z.otzyv_id WHERE z.otzyv_id = ?", (oid,)).fetchone())
        assert marshruty_kartochka.opublikovat_zadachu(conn, z, oid, KLINIKA_A, "administrator", "администратор") \
            == "korotkij_opublikovan"
        # второй запрос с тем же устаревшим z (прочитан до первого UPDATE)
        assert marshruty_kartochka.opublikovat_zadachu(conn, z, oid, KLINIKA_A, "administrator", "администратор") is None
    assert zadacha(baza, oid)["status"] == "korotkij_opublikovan"
    assert [x["deystvie"] for x in zhurnal(baza, oid)] == ["opublikoval_korotkij"]


def test_09_peredacha_upravlyayushchemu(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza)
    adm(kl)
    assert kl.post(f"/otzyv/{oid}/peredat", data={"kommentarij": "Нужен руководитель"}).status_code == 303
    s = zhurnal(baza, oid)
    obshchie_polya(s, oid, "administrator", "peredal_upravlyayushchemu")
    assert polya(s) == {"status": ("otkryta", "peredana"), "peredano_kommentarij": (None, "Нужен руководитель")}


def test_10_peredacha_otkatyvaetsya_vmeste_s_zhurnalom(kl, okruzhenie, monkeypatch):
    """Запись в журнал - в той же транзакции: сбой после неё откатывает и изменение, и журнал."""
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza)
    adm(kl)

    def sboj(*a, **k):
        raise RuntimeError("сбой после записи журнала")
    monkeypatch.setattr(zametki, "dobavit", sboj)
    with pytest.raises(RuntimeError):
        kl.post(f"/otzyv/{oid}/peredat", data={"kommentarij": "Причина"})
    assert zhurnal(baza, oid) == [] and zadacha(baza, oid)["status"] == "otkryta"


@pytest.mark.parametrize("vhod, rol", [(adm, "administrator"), (upr, "upravlyayushchij")])
def test_11_obratilsya_i_itog(kl, okruzhenie, vhod, rol):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza)
    vhod(kl)
    assert kl.post(f"/otzyv/{oid}/obratilsya", data={"obratilsya": "da", "itog": "Пришёл, переделали"}).status_code == 303
    s = zhurnal(baza, oid)
    obshchie_polya(s, oid, rol, "obratilsya")
    # -19: в журнал идёт и время отметки «да» (по нему считает «Статистика»)
    p = polya(s)
    assert p.pop("obratilsya_kogda")[0] is None
    assert p == {"obratilsya": (None, "da"), "itog_obrashcheniya": (None, "Пришёл, переделали")}
    kl.post(f"/otzyv/{oid}/obratilsya", data={"obratilsya": "da", "itog": "Пришёл, переделали"})   # то же самое ещё раз
    posl = zhurnal(baza, oid)[-1]
    assert (posl["deystvie"], posl["pole"], posl["bylo"], posl["stalo"]) == ("obratilsya", None, None, None)


@pytest.mark.parametrize("vhod, rol", [(adm, "administrator"), (upr, "upravlyayushchij")])
def test_12_zametka(kl, okruzhenie, vhod, rol):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza)
    vhod(kl)
    assert kl.post(f"/otzyv/{oid}/zametka", data={"tekst": "Звонил, не берёт"}).status_code == 303
    s = zhurnal(baza, oid)
    obshchie_polya(s, oid, rol, "zametka")
    assert polya(s) == {"zametki": (None, "Звонил, не берёт")}


def test_13_vzyat_eshche(kl, okruzhenie):
    baza = okruzhenie["baza"]
    idy = [dobavit_zadachu(baza, staryj=1, novyj=0, data=f"2026-10-{d:02d}", tekst=f"Старый {d}") for d in range(1, 9)]
    adm(kl)
    assert kl.post("/spisok/vzyat-eshche").status_code == 303
    s = zhurnal(baza)
    vydany = {i for i in idy if zadacha(baza, i)["vydano_den"] == "2026-12-01"}
    # автоматическая выдача (5 в день) журнал не пишет; «Взять ещё» - по строке на каждый выданный отзыв
    assert len(vydany) == 8 and len(s) == 3
    for x in s:
        assert x["otzyv_id"] in vydany and (x["klinika_id"], x["kogda"]) == (KLINIKA_A, KOGDA)
        assert (x["rol"], x["deystvie"], x["pole"], x["bylo"], x["stalo"]) == (
            "administrator", "vzyat_eshche", "vydano_den", None, "2026-12-01")


# ---------- журнал: действия управляющего ----------

def test_14_upravlyayushchij_opublikoval(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, komu="upravlyayushchij", opasnyj='["vred"]')
    upr(kl)
    assert kl.post(f"/upravlyayushchij/otzyv/{oid}/opublikoval").status_code == 303
    s = zhurnal(baza, oid)
    obshchie_polya(s, oid, "upravlyayushchij", "opublikoval")
    assert polya(s) == {"status": ("otkryta", "otvechena")}


def test_15_upravlyayushchij_pravka_otveta(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza)
    upr(kl)
    assert kl.post(f"/otzyv/{oid}/izmenit", data={"tekst": "Ответ управляющего"}).status_code == 303
    s = zhurnal(baza, oid)
    obshchie_polya(s, oid, "upravlyayushchij", "pravka_otveta")
    assert polya(s) == {"tekst_admin": (None, "Ответ управляющего")}


def test_16_upravlyayushchij_peredal_opublikovannyj(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, komu="upravlyayushchij", status="otvechena", opublikovano_kogda="2026-11-30T10:00:00+05:00")
    upr(kl)
    assert kl.post(f"/upravlyayushchij/otzyv/{oid}/peredat", data={"kommentarij": "Перезвоните"}).status_code == 303
    s = zhurnal(baza, oid)
    obshchie_polya(s, oid, "upravlyayushchij", "peredal_administratoru")
    p = polya(s)
    assert p["komu"] == ("upravlyayushchij", "administrator") and p["status"] == ("otvechena", "otkryta")
    assert p["peredano_kommentarij"] == (None, "Перезвоните")
    assert p["srok"][0] is None and p["srok"][1] == zadacha(baza, oid)["srok"]


def test_17_peredat_neskolko(kl, okruzhenie):
    baza = okruzhenie["baza"]
    a, b = dobavit_zadachu(baza), dobavit_zadachu(baza)
    upr(kl)
    r = kl.post("/upravlyayushchij/peredat-neskolko", data={"otzyv_id": [str(a), str(b)], "kommentarij": "Разом"})
    assert r.status_code == 303
    for oid in (a, b):
        s = zhurnal(baza, oid)
        obshchie_polya(s, oid, "upravlyayushchij", "peredal_administratoru")
        assert polya(s) == {"peredano_kommentarij": (None, "Разом")}      # хозяин и статус те же - меняется комментарий


def test_18_razobral_i_zametka_upravlyayushchego(kl, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, kopiya_upr='["grubost"]', status="otvechena", opublikovano_kogda="2026-11-30T10:00:00+05:00")
    upr(kl)
    assert kl.post(f"/upravlyayushchij/otzyv/{oid}/razobral", data={"zametka": "Поговорил"}).status_code == 303
    s = zhurnal(baza, oid)
    obshchie_polya(s, oid, "upravlyayushchij", "razobral")
    assert polya(s) == {"upr_razobrano": (None, KOGDA), "upr_zametka": (None, "Поговорил")}
    kl.post(f"/upravlyayushchij/otzyv/{oid}/razobral", data={"zametka": "Уволен"})       # время первого «Разобрал» то же
    posl = zhurnal(baza, oid)[2:]
    assert polya(posl) == {"upr_zametka": ("Поговорил", "Уволен")}
