"""В базе кабинета - исходный текст отзыва, в GigaChat - только обезличенный (kabinet/ishodnyj_tekst.py, импорт,
темы похвалы, скрипт починки уже загруженных отзывов)."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing

from kabinet import importer, ishodnyj_tekst, obshchee, pohvala

ISHODNYJ = "Спасибо Гаухар за лечение, звонила по номеру +7 777 123 45 67"
OBEZL = "Спасибо [ИМЯ] за лечение, звонила по номеру [ТЕЛЕФОН]"


def _zapis(**dop) -> dict:
    return {"data": "2026-11-20", "zvezd": "5", "tekst": OBEZL, "zamaskirovano": {"[ИМЯ]": 1, "[ТЕЛЕФОН]": 1},
            "razbor": {"otsenka_po_tekstu": 5}, "pometki": [], "put": "хороший", "komu": "координатор",
            "srok": "до конца следующего дня", "temy": [], "otvet": "Спасибо!", **dop}


def _import(okruzhenie, zapisi: list[dict], dop_kliniki: dict | None = None):
    f = okruzhenie["papka"] / "cepochka.jsonl"
    f.write_text("\n".join(json.dumps(z, ensure_ascii=False) for z in zapisi), encoding="utf-8")
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    konfig[0]["istochnik"] = str(f)
    konfig[0].update(dop_kliniki or {})
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    importer.importirovat_vse(okruzhenie["baza"], okruzhenie["kliniki"])
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn:
        return conn.execute("SELECT o.id, o.tekst, o.klyuch, r.syroe FROM otzyvy o JOIN razbor r ON r.otzyv_id = o.id "
                            "WHERE o.klinika_id = 1").fetchall()


def test_podhodit_i_obezlichen():
    assert ishodnyj_tekst.obezlichen(OBEZL) and not ishodnyj_tekst.obezlichen(ISHODNYJ)
    assert ishodnyj_tekst.podhodit(OBEZL, ISHODNYJ + " 3 посещения")          # хвост 2ГИС цепочка убирает
    assert not ishodnyj_tekst.podhodit(OBEZL, "Спасибо Гаухар за лечение")
    assert not ishodnyj_tekst.podhodit(ISHODNYJ, ISHODNYJ)                       # без меток - не обезличенный


def test_import_kladet_ishodnyj_tekst_iz_zapisi(okruzhenie):
    (oid, tekst, klyuch, syroe), = _import(okruzhenie, [_zapis(tekst_ishodnyj=ISHODNYJ)])
    assert tekst == ISHODNYJ                                                     # в базе - исходный
    assert json.loads(syroe)["tekst"] == OBEZL                                   # запись цепочки - обезличенная
    # ключ отзыва - по обезличенному тексту записи, как раньше (повторный импорт тех же файлов не задваивает)
    assert klyuch == importer.klyuch_otzyva("a", "2026-11-20", "5", OBEZL, "2ГИС", "", 1)


def test_import_bez_polya_vosstanavlivaet_iz_tablicy_sbora(okruzhenie, monkeypatch):
    monkeypatch.delenv("KABINET_BEZ_IMEN", raising=False)
    csv_f = okruzhenie["papka"] / "sbor.csv"
    csv_f.write_text("город;клиника;автор;звёзд;дата;tekst\n"
                     f"Алматы;001 Клиника А;Автор;5;2026-11-20;{ISHODNYJ} 2 посещения\n"
                     "Алматы;001 Клиника А;Другой;5;2026-11-20;Совсем другой отзыв\n", encoding="utf-8-sig")
    (oid, tekst, _k, _s), = _import(okruzhenie, [_zapis()], {"istochnik_csv": str(csv_f), "nazvanie_v_csv": "001 Клиника А"})
    assert tekst == ISHODNYJ


def test_neodnoznachno_ne_menyaetsya(okruzhenie, monkeypatch):
    monkeypatch.delenv("KABINET_BEZ_IMEN", raising=False)
    csv_f = okruzhenie["papka"] / "sbor.csv"
    korotkij = "Звоните [ТЕЛЕФОН]"
    csv_f.write_text("город;клиника;автор;звёзд;дата;tekst\n"
                     "Алматы;001 Клиника А;А;5;2026-11-20;Звоните +7 777 111 11 11\n"
                     "Алматы;001 Клиника А;Б;5;2026-11-20;Звоните +7 777 222 22 22\n", encoding="utf-8-sig")
    (oid, tekst, _k, _s), = _import(okruzhenie, [_zapis(tekst=korotkij)],
                                    {"istochnik_csv": str(csv_f), "nazvanie_v_csv": "001 Клиника А"})
    assert tekst == korotkij                       # два разных исходных - не угадываем


def test_v_gigachat_pohvaly_idet_obezlichennyj(okruzhenie):
    """Темы похвалы: в базе исходный текст, в GigaChat уходит то, что вернуло обезличивание."""
    _import(okruzhenie, [_zapis(tekst_ishodnyj=ISHODNYJ)])
    poslano = []

    def chat(model, system, user, **_k):
        poslano.append(user)
        return '{"temy": ["vrach"]}', "", {}

    def maskirovat(tekst, shtat=()):
        assert tekst == ISHODNYJ
        return OBEZL, {"[ИМЯ]": 1}

    with obshchee.soedinenie(okruzhenie["baza"]) as conn:
        pohvala.razmetit_novye(conn, chat=chat, maskirovat=maskirovat)
    assert poslano and all("Гаухар" not in t and "777" not in t for t in poslano)


def test_cepochka_v_gigachat_obezlichennyj_v_zapis_ishodnyj():
    """Цепочка: в запрос «Разбора» идёт обезличенный текст, исходный - только полем записи tekst_ishodnyj."""
    from pathlib import Path
    kod = (Path(__file__).resolve().parents[1] / "cepochka" / "konvejer_a2_v3.py").read_text(encoding="utf-8")
    assert 'tekst, zam = maskirovat(ishodnyj, SHTAT)' in kod
    assert '"otzyv": {"tekst": tekst}' in kod and '"tekst_ishodnyj": ishodnyj' in kod
    assert '"otzyv": {"tekst": ishodnyj}' not in kod


def test_skript_pochinki_pokaz_i_primenit(okruzhenie, monkeypatch, capsys, tmp_path):
    import importlib.util
    from pathlib import Path
    _import(okruzhenie, [_zapis()])                                   # старый прогон: в базе обезличенный
    sbor = tmp_path / "sbor" / "2026-12-01_0100"
    sbor.mkdir(parents=True)
    (sbor / "vse-a.csv").write_text("город;клиника;автор;звёзд;дата;tekst\n"
                                    f"Алматы;Клиника А;Автор;5;2026-11-20;{ISHODNYJ}\n", encoding="utf-8-sig")
    put = Path(__file__).resolve().parents[1] / "scripts" / "pochinit_tekst_otzyvov.py"
    spec = importlib.util.spec_from_file_location("pochinit_tekst_otzyvov", put)
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    baza = okruzhenie["baza"]
    argumenty = ["--baza", str(baza), "--kliniki", str(okruzhenie["kliniki"]), "--sbor", str(tmp_path / "sbor")]
    assert modul.main(argumenty) == 0
    vyvod = capsys.readouterr().out
    assert "станет: " + ISHODNYJ in vyvod and "Всего к замене: 1" in vyvod
    with closing(sqlite3.connect(str(baza))) as conn:
        assert conn.execute("SELECT tekst FROM otzyvy WHERE klinika_id = 1").fetchone()[0] == OBEZL   # показ не меняет
    assert modul.main(argumenty + ["--primenit"]) == 0
    with closing(sqlite3.connect(str(baza))) as conn:
        assert conn.execute("SELECT tekst FROM otzyvy WHERE klinika_id = 1").fetchone()[0] == ISHODNYJ
    kopii = list(baza.parent.glob(f"{baza.stem}-do-pochinki-*{baza.suffix}"))
    assert len(kopii) == 1
    with closing(sqlite3.connect(str(kopii[0]))) as conn:
        assert conn.execute("SELECT tekst FROM otzyvy WHERE klinika_id = 1").fetchone()[0] == OBEZL
