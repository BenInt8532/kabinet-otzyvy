"""Казахский отзыв - оригинал в тексте, рядом перевод на русский, чтобы понимать, о чём.

Чей перевод показывать - не решено,
поэтому хранится источник и показывается подписью, а перевод другого источника без --zamenit не заменяется.
kabinet/perevod.py.
"""
from __future__ import annotations

import csv
import json
import sqlite3
from contextlib import closing

from conftest import dobavit_zadachu
from kabinet import perevod as pv
from test_otvety_ploshchadki import klient_pl, vhod  # noqa: F401

KAZ = "Дәрігерге көп рахмет, қызмет көрсету жоғары деңгейде, тісім ауырмайды"
RUS = "Большое спасибо врачу, обслуживание на высоком уровне, зуб не болит"


def stroka(baza, sql, *p):
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(sql, p).fetchone()


def zapisat(baza, oid, tekst, kto, zamenit=False):
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        conn.row_factory = sqlite3.Row
        return pv.zapisat(conn, oid, tekst, kto, zamenit)


def kaz_otzyv(baza, **kw) -> int:
    kw.setdefault("tekst", KAZ)
    return dobavit_zadachu(baza, data="2026-12-05", zvezd=2, staryj=0, novyj=1, srok="2026-12-11T23:59:00+05:00", **kw)


def test_kazahskij_tri_bukvy():
    assert pv.kazahskij(KAZ)
    assert not pv.kazahskij("Спасибо врачу, всё хорошо")
    assert not pv.kazahskij("Рахмет, жақсы")            # две казахские буквы - мало
    assert pv.kazahskij("ҚАЗАҚША ЖАЗЫЛҒАН")               # заглавные тоже


def test_zapisat_istochnik_ne_zamenyaetsya_bez_razresheniya(okruzhenie, klient_pl):
    baza = okruzhenie["baza"]
    oid = kaz_otzyv(baza)
    assert zapisat(baza, oid, RUS, pv.YANDEX) == "zapisan"
    assert zapisat(baza, oid, RUS, pv.YANDEX) == "uzhe_byl"
    assert zapisat(baza, oid, "Другой перевод", pv.GIGACHAT) == "drugoj_istochnik"
    r = stroka(baza, "SELECT perevod, perevod_kto, tekst FROM otzyvy WHERE id = ?", oid)
    assert (r["perevod"], r["perevod_kto"], r["tekst"]) == (RUS, pv.YANDEX, KAZ)      # оригинал не тронут
    assert zapisat(baza, oid, "Другой перевод", pv.GIGACHAT, zamenit=True) == "obnovlen"
    assert stroka(baza, "SELECT perevod_kto FROM otzyvy WHERE id = ?", oid)[0] == pv.GIGACHAT
    assert zapisat(baza, oid, "  ", pv.GIGACHAT) == "pusto"


def test_kartochka_original_i_perevod_bez_podpisi_istochnika(okruzhenie, klient_pl):
    baza = okruzhenie["baza"]
    oid = kaz_otzyv(baza)
    bez = kaz_otzyv(baza, tekst="Қызмет жақсы, рақмет бәріне")
    zapisat(baza, oid, RUS, pv.GIGACHAT)
    for rol in ("администратор", "управляющий"):
        vhod(klient_pl, rol)
        t = klient_pl.get(f"/otzyv/{oid}").text
        i_orig, i_zag, i_per = t.find(KAZ), t.find("Перевод на русский:"), t.find(RUS)
        assert 0 < i_orig < i_zag < i_per                       # оригинал, под ним «Перевод на русский:» и текст
        # технической информации на экране нет - чей перевод не пишется (источник - в базе)
        for tehn in ("perevod_kto", "GigaChat", "Яндекса", "None"):
            assert tehn not in t
        assert "Перевод на русский:" not in klient_pl.get(f"/otzyv/{bez}").text
    zapisat(baza, oid, RUS, pv.YANDEX, zamenit=True)
    t = klient_pl.get(f"/otzyv/{oid}").text
    assert "Перевод на русский:" in t and "Перевод Яндекса" not in t
    assert stroka(baza, "SELECT perevod_kto FROM otzyvy WHERE id = ?", oid)[0] == pv.YANDEX


def test_stroka_spiska_perevod_pod_originalom(okruzhenie, klient_pl):
    baza = okruzhenie["baza"]
    oid = kaz_otzyv(baza)
    s_sutyu = kaz_otzyv(baza, tekst=KAZ + " екінші", sut_kratko="Благодарность врачу")
    zapisat(baza, oid, RUS, pv.GIGACHAT)
    zapisat(baza, s_sutyu, RUS + " (2)", pv.GIGACHAT)
    vhod(klient_pl, "администратор")
    t = klient_pl.get("/spisok").text
    assert f"Перевод на русский: {RUS}" in t and "Перевод GigaChat" not in t
    # строка показывает суть (уже по-русски) - перевода в строке нет, он в карточке
    assert RUS + " (2)" not in t
    vhod(klient_pl, "управляющий")
    t = klient_pl.get("/upravlyayushchij/vse").text
    assert f"Перевод на русский: {RUS}" in t


def _yandex_csv(papka, stroki):
    polya = ["город", "клиника", "файл", "tekst", "id_отзыва", "yazyk", "perevod_ru"]
    put = papka / "001-yandex-otzyvy.csv"
    with open(put, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=polya, delimiter=";")
        w.writeheader()
        w.writerows([{"город": "Алматы", "клиника": "001 Клиника А", "файл": "001-yandex", **s} for s in stroki])
    return put


def test_zagruzka_perevoda_yandeksa_iz_csv_i_perehvata(okruzhenie, klient_pl):
    baza = okruzhenie["baza"]
    papka = okruzhenie["papka"] / "yandex"
    papka.mkdir()
    a = kaz_otzyv(baza, ploshchadka="Яндекс", nomer_otzyva="ya-1")
    b = kaz_otzyv(baza, ploshchadka="Яндекс", nomer_otzyva="ya-2", tekst=KAZ + " тағы")
    _yandex_csv(papka, [{"tekst": KAZ, "id_отзыва": "ya-1", "yazyk": "kk", "perevod_ru": RUS},
                        {"tekst": KAZ + " тағы", "id_отзыва": "ya-2", "yazyk": "kk", "perevod_ru": ""},
                        {"tekst": KAZ, "id_отзыва": "ya-9", "yazyk": "kk", "perevod_ru": "Чужой"},
                        {"tekst": "Всё хорошо", "id_отзыва": "ya-3", "yazyk": "ru", "perevod_ru": ""}])
    # в csv пусто - перевод из перехвата страницы (JSON страницы строкой внутри записи)
    stranica = {"data": {"reviews": [{"reviewId": "ya-2", "text": KAZ + " тағы", "textLanguage": "kk",
                                      "textTranslations": {"ru": "Перевод из перехвата", "en": "x"}}]}}
    (papka / "001-yandex-perehvat.jsonl").write_text(json.dumps({"telo": json.dumps(stranica, ensure_ascii=False)},
                                                                ensure_ascii=False) + "\n", encoding="utf-8")
    s = pv.zagruzit_yandex(papka, baza)
    assert (s["kazahskih_v_sbore"], s["zapisan"], s["net_v_baze"], s["bez_perevoda"]) == (3, 2, 1, 0)
    assert stroka(baza, "SELECT perevod, perevod_kto FROM otzyvy WHERE id = ?", a)[:] == (RUS, pv.YANDEX)
    assert stroka(baza, "SELECT perevod FROM otzyvy WHERE id = ?", b)[0] == "Перевод из перехвата"


def test_zagruzka_fajla_gigachat(okruzhenie, klient_pl):
    baza = okruzhenie["baza"]
    oid = kaz_otzyv(baza)
    izm = kaz_otzyv(baza, tekst=KAZ + " өзгерді")
    sboj = kaz_otzyv(baza, tekst=KAZ + " қате")
    klyuchi = {i: stroka(baza, "SELECT klyuch FROM otzyvy WHERE id = ?", i)[0] for i in (oid, izm, sboj)}
    zapisi = [
        {"klyuch": klyuchi[oid], "tekst_sha1": pv.sha_teksta(KAZ), "perevod": RUS, "kto": pv.GIGACHAT, "err": None},
        {"klyuch": klyuchi[izm], "tekst_sha1": pv.sha_teksta("старый текст"), "perevod": "x", "kto": pv.GIGACHAT,
         "err": None},
        {"klyuch": klyuchi[sboj], "tekst_sha1": "", "perevod": None, "kto": pv.GIGACHAT, "err": "HTTP 429"},
        {"klyuch": "net-takogo", "tekst_sha1": "", "perevod": "y", "kto": pv.GIGACHAT, "err": None},
        {"klyuch": klyuchi[sboj], "tekst_sha1": "", "perevod": KAZ, "kto": pv.GIGACHAT, "err": None},   # не переведён
    ]
    put = okruzhenie["papka"] / "perevod.jsonl"
    put.write_text("\n".join(json.dumps(z, ensure_ascii=False) for z in zapisi) + "\n", encoding="utf-8")
    s = pv.zagruzit_fajl(put, baza)
    assert (s["zapisan"], s["tekst_izmenilsya"], s["sboj_perevoda"], s["net_v_baze"], s["ne_pereveden"]) == (1, 1, 1, 1, 1)
    assert stroka(baza, "SELECT perevod FROM otzyvy WHERE id = ?", sboj)[0] is None
    assert stroka(baza, "SELECT perevod, perevod_kto FROM otzyvy WHERE id = ?", oid)[:] == (RUS, pv.GIGACHAT)
    assert stroka(baza, "SELECT perevod FROM otzyvy WHERE id = ?", izm)[0] is None
    assert pv.zagruzit_fajl(put, baza)["uzhe_byl"] == 1                   # повторная загрузка ничего не меняет
