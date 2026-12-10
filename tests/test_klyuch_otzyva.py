"""Ключ отзыва: два одинаковых коротких отзыва разных людей в один день - два отзыва;
миграция ключей существующей базы без потери данных и связей."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing

import pytest

from kabinet import baza as modul_bazy
from kabinet import importer


def zapis(**kw) -> dict:
    z = {"data": "2026-11-20", "zvezd": "5", "tekst": "", "put": "хороший", "pometki": [], "srok": "24 ч"}
    z.update(kw)
    return z


@pytest.fixture
def import_kliniki(okruzhenie):
    """Клиника «a» с файлом разбора в tmp; возвращает (путь файла, функция импорта)."""
    fajl = okruzhenie["papka"] / "konvejer3-demo-a.jsonl"
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    konfig[0]["istochnik"] = str(fajl)
    konfig = konfig[:1]
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")

    def zapisat(zapisi):
        fajl.write_text("\n".join(json.dumps(z, ensure_ascii=False) for z in zapisi) + "\n", encoding="utf-8")

    def importirovat():
        return importer.importirovat_vse(okruzhenie["baza"])[0]
    return zapisat, importirovat


def chislo(baza, sql, *args):
    with closing(sqlite3.connect(str(baza))) as conn:
        return conn.execute(sql, args).fetchone()[0]


def test_01_dva_odinakovyh_korotkih_otzyva_raznyh_avtorov(okruzhenie, import_kliniki):
    zapisat, importirovat = import_kliniki
    zapisat([zapis(), zapis()])                           # цепочка не передаёт автора: две одинаковые записи
    i = importirovat()
    assert i["dobavleno"] == 2
    assert chislo(okruzhenie["baza"], "SELECT COUNT(*) FROM otzyvy") == 2
    assert chislo(okruzhenie["baza"], "SELECT COUNT(*) FROM zadachi") == 2
    i = importirovat()                                    # повторный импорт ничего не плодит
    assert (i["dobavleno"], i["propushcheno"]) == (0, 2)


def test_02_avtor_i_ploshchadka_v_klyuche():
    a = importer.klyuch_otzyva("a", "2026-11-20", 5, "", "2ГИС", "анна")
    assert a != importer.klyuch_otzyva("a", "2026-11-20", 5, "", "2ГИС", "марат")
    assert a != importer.klyuch_otzyva("a", "2026-11-20", 5, "", "Яндекс", "анна")
    assert a != importer.klyuch_otzyva("a", "2026-11-20", 5, "", "2ГИС", "анна", 2)
    assert importer._avtor_zapisi({"автор": "  Анна   Иванова "}) == "анна иванова"


def test_03_perezapusk_ne_razobrannogo_popadaet_v_tu_zhe_stroku(okruzhenie, import_kliniki):
    zapisat, importirovat = import_kliniki
    zapisat([zapis(tekst="Хорошо", pometki=["GigaChat не ответил: не разобран"])])
    importirovat()
    perezapusk = okruzhenie["papka"] / "konvejer3-perezapusk-a.jsonl"
    perezapusk.write_text(json.dumps(zapis(tekst="Хорошо"), ensure_ascii=False) + "\n", encoding="utf-8")
    i = importirovat()
    assert (i["dobavleno"], i["obnovleno"]) == (0, 1)
    assert chislo(okruzhenie["baza"], "SELECT COUNT(*) FROM otzyvy") == 1


def test_04_migraciya_staryh_klyuchej_bez_poteri_svyazej(okruzhenie, import_kliniki):
    """База со старыми ключами (sha1(kod|data|zvezd|tekst), user_version 4): после миграции id, задачи, ответы и журнал
    те же; повторный импорт не дублирует ни одной строки, а склеенный прежде второй отзыв приходит отдельной строкой."""
    zapisat, importirovat = import_kliniki
    zapisat([zapis(tekst="Отлично"), zapis(tekst="Плохо", zvezd="1", put="плохой")])
    importirovat()
    baza = okruzhenie["baza"]
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        for oid, data, zvezd, tekst in conn.execute("SELECT id, data, zvezd, tekst FROM otzyvy").fetchall():
            staryj = hashlib.sha1(f"a|{data}|{zvezd}|{tekst}".encode("utf-8")).hexdigest()
            conn.execute("UPDATE otzyvy SET klyuch = ? WHERE id = ?", (staryj, oid))
        conn.execute("INSERT INTO zhurnal (otzyv_id, klinika_id, rol, kogda, deystvie) VALUES (1, 1, 'administrator', "
                     "'2026-12-01T10:00:00', 'x')")
        conn.execute("UPDATE otvety SET tekst_admin = 'Правка' WHERE otzyv_id = 2")
        conn.execute("PRAGMA user_version = 4")
    do = chislo(baza, "SELECT group_concat(id || ':' || zvezd, ',') FROM otzyvy")
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        modul_bazy.sozdat_shemu(conn)
        assert conn.execute("PRAGMA user_version").fetchone()[0] == modul_bazy.VERSIYA_SHEMY
    assert chislo(baza, "SELECT group_concat(id || ':' || zvezd, ',') FROM otzyvy") == do
    assert chislo(baza, "SELECT COUNT(*) FROM zhurnal WHERE otzyv_id = 1") == 1
    assert chislo(baza, "SELECT tekst_admin FROM otvety WHERE otzyv_id = 2") == "Правка"
    i = importirovat()
    assert (i["dobavleno"], i["propushcheno"]) == (0, 2)
    zapisat([zapis(tekst="Отлично"), zapis(tekst="Плохо", zvezd="1", put="плохой"), zapis(tekst="Отлично")])
    i = importirovat()
    assert i["dobavleno"] == 1 and chislo(baza, "SELECT COUNT(*) FROM otzyvy") == 3
    with closing(sqlite3.connect(str(baza))) as conn, conn:          # повторная миграция не запускается и ничего не меняет
        modul_bazy.sozdat_shemu(conn)
    assert importirovat()["dobavleno"] == 0


def test_05_skript_migracii_delaet_kopiyu_i_ne_sozdaet_pustuyu_bazu(okruzhenie, import_kliniki, tmp_path, capsys):
    import importlib.util
    spec = importlib.util.spec_from_file_location("migraciya_bazy", importer.nastrojki.KOREN / "scripts" / "migraciya_bazy.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert m.main([str(tmp_path / "net.db")]) == 2 and not (tmp_path / "net.db").exists()
    zapisat, importirovat = import_kliniki
    zapisat([zapis()])
    importirovat()
    assert m.main([str(okruzhenie["baza"])], tmp_path) == 0          # копия - во временную папку теста
    vyvod = capsys.readouterr().out
    assert "копия" in vyvod and "отзывов 1 (было 1)" in vyvod


def test_06_import_hranit_polnyj_tekst(okruzhenie, import_kliniki):
    """Отзыв ровно 1500 знаков: импорт текст не режет (резал старый разборщик, kabinet/sbor)."""
    zapisat, importirovat = import_kliniki
    dlinnyj = "Длинный отзыв. " * 150
    zapisat([zapis(tekst=dlinnyj)])
    importirovat()
    assert chislo(okruzhenie["baza"], "SELECT length(tekst) FROM otzyvy") == len(dlinnyj) > 1500
