"""Раскладка демо по клиникам, «кто» в «На разбор» карточки,
«Обратился: да/нет» управляющему.

Демо-набор (konvejer3-demo-nabor3.jsonl) только читается; нет файла (в репозиторий не входит) - тесты с ним пропускаются с причиной.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import importer, nastrojki, obshchee

DEMO_NABOR = (nastrojki.KOREN.parent / "ocenshik" / "progony" / "2026-11-29-a2-bloki" / "konvejer3-demo-nabor3.jsonl")
KLINIKA_A, KLINIKA_B = 1, 2
SEJCHAS = datetime(2026, 12, 1, 12, 0, tzinfo=obshchee.TZ)

# ---------- 1. раскладка демо ----------

def test_01_kliniki_json_odna_test_clinic():
    """Демо Test Clinic (одна клиника и один общий тестовый набор): в kliniki.json одна
    выдуманная клиника; общий демо-набор ей не подмешивается (раскладка пустая) - её отзывы из своего набора
    demo/nabor-test-clinic.json."""
    konfig = json.loads((nastrojki.KOREN / "kabinet" / "kliniki.json").read_text(encoding="utf-8"))
    assert [(k["kod"], k["nazvanie"], k.get("demo")) for k in konfig] == [("test-clinic", "Test Clinic", [])]
    assert importer.nomera_demo(konfig[0]) == set()


@pytest.fixture
def demo(okruzhenie, monkeypatch):
    if not DEMO_NABOR.is_file():
        pytest.skip("нет общего демо-набора konvejer3-demo-nabor3.jsonl из папки разбора (в репозиторий не входит)")
    monkeypatch.setenv("KABINET_DEMO_NABOR", str(DEMO_NABOR))
    monkeypatch.setattr(importer, "POSLEDNIJ_IMPORT", float("-inf"))
    return okruzhenie


def zadat_raskladku(okruzhenie, raskladka: dict) -> None:
    """raskladka: {kod: [номера] | None}; None - поля "demo" нет."""
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    for k in konfig:
        k.pop("demo", None)
        if raskladka.get(k["kod"]) is not None:
            k["demo"] = raskladka[k["kod"]]
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")


def demo_nomera_v_baze(baza, kod) -> set[int]:
    """Номера строк набора, которые есть в базе у клиники как демо."""
    zapisi = [json.loads(s) for s in DEMO_NABOR.read_text(encoding="utf-8").splitlines() if s.strip()]
    assert len(zapisi) == 18
    with closing(sqlite3.connect(str(baza))) as conn:
        kid = conn.execute("SELECT id FROM kliniki WHERE kod = ?", (kod,)).fetchone()[0]
        klyuchi = {r[0] for r in conn.execute("SELECT klyuch FROM otzyvy WHERE klinika_id = ? AND demo = 1", (kid,))}
    return {n for n, z in enumerate(zapisi, 1)
            if importer.klyuch_otzyva(kod, z.get("data"), z.get("zvezd"), z.get("tekst"), "2ГИС") in klyuchi}


def chisla_tablic(baza) -> dict:
    with closing(sqlite3.connect(str(baza))) as conn:
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]       # имя таблицы - константа теста
                for t in ("otzyvy", "razbor", "otvety", "zadachi")}


def test_02_raskladka_soblyudaetsya_bez_polya_vse(demo):
    zadat_raskladku(demo, {"a": [2, 8, 15], "b": None})
    importer.importirovat_vse(demo["baza"], demo["kliniki"])
    assert demo_nomera_v_baze(demo["baza"], "a") == {2, 8, 15}
    assert demo_nomera_v_baze(demo["baza"], "b") == set(range(1, 19))           # нет поля - все 18 (как раньше)
    with closing(sqlite3.connect(str(demo["baza"]))) as conn:                  # подпись клиники и пометка demo - как раньше
        otvety = [r[0] for r in conn.execute(
            "SELECT v.otvet FROM otvety v JOIN otzyvy o ON o.id = v.otzyv_id WHERE o.klinika_id = ? AND o.demo = 1", (KLINIKA_A,))]
    assert len(otvety) == 3 and all("Команда клиники «Клиника А»" in o for o in otvety)


def test_03_povtornyj_import_ubiraet_lishnie_i_dobavlyaet_nedostayushchie(demo):
    importer.importirovat_vse(demo["baza"], demo["kliniki"])                    # без раскладки - по 18
    assert demo_nomera_v_baze(demo["baza"], "a") == set(range(1, 19))
    with obshchee.soedinenie(demo["baza"]) as conn:                             # заметка на демо, которое уйдёт
        conn.execute("UPDATE zadachi SET upr_zametka = 'ЗАМЕТКА' WHERE otzyv_id IN "
                     "(SELECT id FROM otzyvy WHERE klinika_id = ? AND demo = 1)", (KLINIKA_A,))
    zadat_raskladku(demo, {"a": [1, 2, 3], "b": None})
    itogi = importer.importirovat_vse(demo["baza"], demo["kliniki"])
    assert demo_nomera_v_baze(demo["baza"], "a") == {1, 2, 3}
    assert demo_nomera_v_baze(demo["baza"], "b") == set(range(1, 19))           # у клиники без поля ничего не удалено
    ia = next(i for i in itogi if i["kod"] == "a")
    assert ia["udaleno_demo"] == 15 and "убрано демо не из раскладки 15" in importer.stroka_itoga(ia)
    n = chisla_tablic(demo["baza"])
    assert n["otzyvy"] == n["razbor"] == n["otvety"] == n["zadachi"]            # удалено вместе с задачами
    # недостающие добавляются: раскладку расширили
    zadat_raskladku(demo, {"a": [1, 2, 3, 4, 5], "b": None})
    itogi = importer.importirovat_vse(demo["baza"], demo["kliniki"])
    assert demo_nomera_v_baze(demo["baza"], "a") == {1, 2, 3, 4, 5}
    ia = next(i for i in itogi if i["kod"] == "a")
    assert ia["udaleno_demo"] == 0 and ia["dobavleno"] == 2
    # свои (не демо) отзывы клиники не тронуты
    with closing(sqlite3.connect(str(demo["baza"]))) as conn:
        assert conn.execute("SELECT COUNT(*) FROM otzyvy WHERE klinika_id = ? AND demo = 0", (KLINIKA_A,)).fetchone()[0] > 0


def test_04_bez_fajla_nabora_nichego_ne_udalyaetsya(demo, monkeypatch):
    zadat_raskladku(demo, {"a": [1, 2], "b": None})
    importer.importirovat_vse(demo["baza"], demo["kliniki"])
    monkeypatch.setenv("KABINET_DEMO_NABOR", "")                               # набор не читается - удалять не по чему
    importer.importirovat_vse(demo["baza"], demo["kliniki"])
    assert demo_nomera_v_baze(demo["baza"], "a") == {1, 2}


def test_05_ubrat_demo_po_prezhnemu_vse(demo):
    zadat_raskladku(demo, {"a": [1, 2, 3], "b": None})
    importer.importirovat_vse(demo["baza"], demo["kliniki"])
    assert importer.ubrat_demo(demo["baza"]) == 3 + 18


def test_05a_chistka_ne_udalyaet_rabotu_lyudej_i_propuskaet_nepolnyj_nabor(demo, monkeypatch, tmp_path):
    """Проверка кода, M-7: автоимпорт не стирает демо-отзыв с заметкой или журналом; испорченная строка набора - чистки нет."""
    from kabinet import zametki, zhurnal
    zadat_raskladku(demo, {"a": [1, 2, 3], "b": None})
    importer.importirovat_vse(demo["baza"], demo["kliniki"])
    with obshchee.soedinenie(demo["baza"]) as conn:
        idy = [r[0] for r in conn.execute("SELECT id FROM otzyvy WHERE klinika_id = ? AND demo = 1 ORDER BY id", (KLINIKA_A,))]
        zametki.dobavit(conn, idy[0], KLINIKA_A, "administrator", "ЗАМЕТКА ЛЮДЕЙ")
        zhurnal.zapisat(conn, idy[1], KLINIKA_A, "administrator", "pravka_otveta", "tekst_admin", None, "x")
    # 1) строка 1 набора испорчена -> набор неполный -> ничего не удаляем, в итоге - предупреждение
    stroki = DEMO_NABOR.read_text(encoding="utf-8").splitlines()
    isporchen = tmp_path / "nabor-isporchen.jsonl"
    isporchen.write_text("\n".join(["{испорчено"] + stroki[1:]) + "\n", encoding="utf-8")
    monkeypatch.setenv("KABINET_DEMO_NABOR", str(isporchen))
    itogi = importer.importirovat_vse(demo["baza"], demo["kliniki"])
    ia = next(i for i in itogi if i["kod"] == "a")
    assert ia["udaleno_demo"] == 0 and "чистка демо пропущена" in ia["primechanie"]
    assert demo_nomera_v_baze(demo["baza"], "a") == {1, 2, 3}
    # 2) набор целый, раскладку сузили до пустой - удаляется только отзыв без работы людей
    monkeypatch.setenv("KABINET_DEMO_NABOR", str(DEMO_NABOR))
    zadat_raskladku(demo, {"a": [], "b": None})
    itogi = importer.importirovat_vse(demo["baza"], demo["kliniki"])
    assert next(i for i in itogi if i["kod"] == "a")["udaleno_demo"] == 1
    with closing(sqlite3.connect(str(demo["baza"]))) as conn:
        ostalis = {r[0] for r in conn.execute("SELECT id FROM otzyvy WHERE klinika_id = ? AND demo = 1", (KLINIKA_A,))}
        assert ostalis == {idy[0], idy[1]}
        assert conn.execute("SELECT COUNT(*) FROM zametki WHERE otzyv_id = ?", (idy[0],)).fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM zhurnal WHERE otzyv_id = ?", (idy[1],)).fetchone()[0] >= 1


# ---------- карточка управляющего: «кто» и «Обратился» ----------

@pytest.fixture
def klient_pustoj(okruzhenie, monkeypatch):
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


OPUB = {"status": "otvechena", "opublikovano_kogda": "2026-11-30T10:00:00+05:00"}


def test_06_kto_lechenie_bez_imeni_vrach(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    lechenie = dobavit_zadachu(baza, kopiya_upr='["lechenie"]', tekst="Плохо вылечили", **OPUB,
                               syroe=json.dumps({"razbor": {"kto": [{"kak_v_otzyve": "девушки на ресепшене",
                                                                      "status": "bez_imeni"}]}}, ensure_ascii=False))
    s_imenem = dobavit_zadachu(baza, kopiya_upr='["lechenie"]', tekst="Лечение с именем", **OPUB,
                               syroe=json.dumps({"razbor": {"kto": [{"kak_v_otzyve": "Иванов Иван", "status": "naiden"}]}},
                                                ensure_ascii=False))
    dva = dobavit_zadachu(baza, kopiya_upr='["grubost", "lechenie"]', tekst="Грубость и лечение", **OPUB)
    assert vojti(klient_pustoj, KLINIKA_A, "управляющий", PAROL_UPRAV).status_code == 303
    # подпись «Кто в отзыве:»
    assert "Кто в отзыве: врач" in klient_pustoj.get(f"/otzyv/{lechenie}").text           # лечение без имени - врач
    assert "Кто в отзыве: Иванов Иван" in klient_pustoj.get(f"/otzyv/{s_imenem}").text
    assert "Кто в отзыве: не указано" in klient_pustoj.get(f"/otzyv/{dva}").text            # с грубостью - прежнее правило


def test_07_obratilsya_u_upravlyayushchego(klient_pustoj, okruzhenie):
    baza = okruzhenie["baza"]
    svoya = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Опасный ОБР", zadacha_obratilsya="если обратится — позвонить")
    admina = dobavit_zadachu(baza, tekst="Задача администратора ОБР", zadacha_obratilsya="если обратится — записать", **OPUB)
    chuzhaya = dobavit_zadachu(baza, klinika_id=KLINIKA_B, tekst="Чужая ОБР", zadacha_obratilsya="если обратится")
    assert vojti(klient_pustoj, KLINIKA_A, "управляющий", PAROL_UPRAV).status_code == 303
    for oid, itog in ((svoya, "Позвонил, договорились"), (admina, "Записали")):
        t = klient_pustoj.get(f"/otzyv/{oid}").text
        assert f'action="/otzyv/{oid}/obratilsya"' in t and 'name="obratilsya" value="da"' in t
        r = klient_pustoj.post(f"/otzyv/{oid}/obratilsya", data={"obratilsya": "da", "itog": itog})
        assert r.status_code == 303 and r.headers["location"] == f"/otzyv/{oid}?sohraneno=itog#obratilsya"
        with closing(sqlite3.connect(str(baza))) as conn:
            assert conn.execute("SELECT obratilsya, itog_obrashcheniya FROM zadachi WHERE otzyv_id = ?",
                                (oid,)).fetchone() == ("da", itog)
    assert klient_pustoj.post(f"/otzyv/{svoya}/obratilsya", data={"obratilsya": "xx"}).status_code == 400
    assert klient_pustoj.post(f"/otzyv/{chuzhaya}/obratilsya", data={"obratilsya": "da", "itog": ""}).status_code == 404
    # администратор отмечает «Обратился» у любого отзыва своей клиники
    assert vojti(klient_pustoj, KLINIKA_A, "администратор", PAROL_ADMIN).status_code == 303
    assert klient_pustoj.post(f"/otzyv/{svoya}/obratilsya", data={"obratilsya": "net", "itog": ""}).status_code == 303
    assert klient_pustoj.post(f"/otzyv/{chuzhaya}/obratilsya", data={"obratilsya": "net", "itog": ""}).status_code == 404


# ---------- демо-случаи двух этапов своим файлом свежего сбора ----------

def test_g3_demo_v_fajle_novyh_ne_ubiraetsya(demo, monkeypatch):
    import shutil
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)
    papka = demo["papka"] / "a2"
    papka.mkdir()
    konfig = json.loads(demo["kliniki"].read_text(encoding="utf-8"))
    for k in konfig:
        shutil.copy2(k["istochnik"], papka / f"konvejer3-demo-{k['kod']}.jsonl")
        k["istochnik"] = str(papka / f"konvejer3-demo-{k['kod']}.jsonl")
        k["demo"] = [2]
    demo["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    zapis = json.loads(DEMO_NABOR.read_text(encoding="utf-8").splitlines()[5])        # строка 6: «полный за 3 дня»
    zapis.update(data="2026-12-01", demo=True, ploshchadka="2ГИС")
    (papka / "konvejer3-novye-a-20261202-1410-demo.jsonl").write_text(json.dumps(zapis, ensure_ascii=False) + "\n",
                                                                       encoding="utf-8")
    for _ in range(2):                                   # повторный импорт не удаляет и не дублирует
        importer.importirovat_vse(demo["baza"], demo["kliniki"])
        with closing(sqlite3.connect(str(demo["baza"]))) as conn:
            r = conn.execute("SELECT o.demo, z.srok_polnyj, z.staryj FROM otzyvy o JOIN zadachi z ON z.otzyv_id = o.id "
                             "WHERE o.klinika_id = ? AND o.data = '2026-12-01'", (KLINIKA_A,)).fetchall()
        assert len(r) == 1 and r[0][0] == 1 and r[0][1] and r[0][2] == 0
