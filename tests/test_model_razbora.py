"""Модель разбора: свой сбор пишет рядом с файлом цепочки meta.json, импорт берёт модель
оттуда; у уже загруженных строк «неизвестно» модель проставляет команда importer --prostavit-model."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing

from conftest import dobavit_zadachu
from kabinet import importer, sbor_novyh


def _zapis(tekst):
    return {"data": "2026-12-01", "zvezd": "2", "tekst": tekst, "razbor": {"otsenka_po_tekstu": 2}, "pometki": [],
            "put": "плохой", "srok": "до конца следующего дня", "otvet": "Черновик"}


def test_01_meta_sbora_i_import(okruzhenie):
    papka = okruzhenie["papka"]
    istochnik = papka / "konvejer3-demo-a.jsonl"
    istochnik.write_text(json.dumps(_zapis("ИЗ-ИСТОЧНИКА"), ensure_ascii=False) + "\n", encoding="utf-8")
    novye = papka / "konvejer3-novye-a-20261202-0600.jsonl"
    novye.write_text(json.dumps(_zapis("ИЗ-СБОРА"), ensure_ascii=False) + "\n", encoding="utf-8")
    sbor_novyh.zapisat_meta(novye, {"GIGA_MODEL": "GigaChat-3-Ultra", "RAZBOR": "prompt-razbor-v7.txt"})
    assert json.loads((papka / "konvejer3-novye-a-20261202-0600.meta.json").read_text(encoding="utf-8")) == {
        "model": "GigaChat-3-Ultra", "prompt_versiya": "v7"}
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))[:1]
    konfig[0]["istochnik"] = str(istochnik)
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    importer.importirovat_vse()
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn:
        po_tekstu = {r[0]: tuple(r[1:]) for r in conn.execute(
            "SELECT o.tekst, r.model, r.prompt_versiya, r.razobrano_kogda FROM otzyvy o JOIN razbor r ON r.otzyv_id = o.id")}
    assert po_tekstu["ИЗ-СБОРА"] == ("GigaChat-3-Ultra", "v7", "2026-12-02T06:00")
    assert po_tekstu["ИЗ-ИСТОЧНИКА"][0] == "неизвестно"                  # без сведений - честно «неизвестно»


def test_02_meta_bez_razbor_tolko_model(tmp_path):
    f = tmp_path / "konvejer3-novye-a-20261202-0600-yandex.jsonl"
    sbor_novyh.zapisat_meta(f, {"GIGA_MODEL": "GigaChat-3-Ultra"})
    assert importer.meta_fajla(f) == {"model": "GigaChat-3-Ultra"}
    (tmp_path / "konvejer3-novye-a-20261202-0600-yandex.meta.json").write_text("{битый", encoding="utf-8")
    assert importer.meta_fajla(f) == {}


def test_03_komanda_prostavit_model(okruzhenie, capsys):
    baza = okruzhenie["baza"]
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        from kabinet import baza as modul_bazy
        modul_bazy.sozdat_shemu(conn)
        conn.execute("INSERT INTO kliniki (id, kod, nazvanie) VALUES (1, 'a', 'Клиника А')")
    a = dobavit_zadachu(baza, tekst="Без модели")
    b = dobavit_zadachu(baza, tekst="С моделью")
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        conn.execute("UPDATE razbor SET model = 'GigaChat-4-708B-A41B' WHERE otzyv_id = ?", (b,))
    assert importer.main(["--baza", str(baza), "--prostavit-model"]) == 0
    assert "проставлена строкам разбора: 1" in capsys.readouterr().out
    with closing(sqlite3.connect(str(baza))) as conn:
        modeli = dict(conn.execute("SELECT otzyv_id, model FROM razbor").fetchall())
    assert modeli == {a: "GigaChat-3-Ultra", b: "GigaChat-4-708B-A41B"}
    assert importer.main(["--baza", str(baza), "--prostavit-model"]) == 0          # повтор ничего не меняет
    assert "проставлена строкам разбора: 0" in capsys.readouterr().out
