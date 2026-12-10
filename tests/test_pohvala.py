"""Темы похвалы v3: колонка razbor.temy_pohvaly, загрузка разметки, «За что хвалят» на обзоре, «Кого хвалят», узел
razmetit_novye. GigaChat не вызывается: chat - заглушка (conftest запрещает вызов по умолчанию)."""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_UPRAV, dobavit_zadachu, vojti
from svodka_pomoshch import novaya_baza, soedinenie
from kabinet import baza as modul_bazy
from kabinet import kopiya, nastrojki, obshchee, pohvala, svodka

SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)
OBSHCHIE = "Общие слова („спасибо“, „всё отлично“)"          # серая полоса вместо строки под графиком


def kto(*imena):
    return json.dumps({"razbor": {"kto": [{"kak_v_otzyve": i, "status": "naiden"} for i in imena]}}, ensure_ascii=False)


def hor(baza, tekst, pohvaly=None, data="2026-12-05", **polya):
    if pohvaly is not None:
        polya["temy_pohvaly"] = json.dumps(pohvaly, ensure_ascii=False)
    return dobavit_zadachu(baza, put="хороший", zvezd=5, tekst=tekst, data=data, **polya)


def pohvaly(baza, otzyv_id):
    with closing(sqlite3.connect(str(baza))) as conn:
        r = conn.execute("SELECT temy_pohvaly FROM razbor WHERE otzyv_id = ?", (otzyv_id,)).fetchone()
    return None if r[0] is None else json.loads(r[0])


# ---------- миграция ----------

def test_migraciya_dobavlyaet_kolonku(tmp_path):
    put = tmp_path / "staraya.db"
    with closing(sqlite3.connect(str(put))) as conn, conn:
        conn.executescript(modul_bazy.SHEMA)                    # схема без поздних колонок
        assert "temy_pohvaly" not in {r[1] for r in conn.execute("PRAGMA table_info(razbor)")}
        conn.execute("INSERT INTO kliniki (id, kod, nazvanie) VALUES (1, 'a', 'А')")
        conn.execute("INSERT INTO otzyvy (id, klinika_id, klyuch) VALUES (1, 1, 'k1')")
        conn.execute("INSERT INTO razbor (otzyv_id, put, temy) VALUES (1, 'хороший', '[\"ochered\"]')")
    with closing(sqlite3.connect(str(put))) as conn, conn:
        modul_bazy.sozdat_shemu(conn)
        modul_bazy.sozdat_shemu(conn)                           # повторно - без ошибок
        assert "temy_pohvaly" in {r[1] for r in conn.execute("PRAGMA table_info(razbor)")}
        assert conn.execute("SELECT temy_pohvaly, temy FROM razbor").fetchone() == (None, '["ochered"]')   # жалобы целы


# ---------- загрузка разметки ----------

def test_chistit_temy():
    assert pohvala.chistit_temy(["skorost", "xxx", "skorost", "drugoe", "bez_konkretiki"]) == ["skorost"]
    assert pohvala.chistit_temy(["bez_konkretiki"]) == ["bez_konkretiki"]
    assert pohvala.chistit_temy(["drugoe", "bez_konkretiki"]) == ["drugoe"]
    assert pohvala.chistit_temy(["rabota_vracha"]) == [] and pohvala.chistit_temy("skorost") == []


def test_zagruzka_cli(tmp_path, capsys):
    baza = novaya_baza(tmp_path)
    h1 = hor(baza, "Быстро и вежливо")
    h2 = hor(baza, "Просто спасибо")
    h3 = hor(baza, "Лишние коды")
    h4 = hor(baza, "Пустые темы")
    h5 = hor(baza, "Не в файле")
    plohoj = dobavit_zadachu(baza, put="плохой — ОПАСНЫЙ", tekst="Плохой")
    fajl = tmp_path / "razmetka.jsonl"
    stroki = [{"id": h1, "temy": ["skorost", "obshchenie", "drugoe"]},
              {"id": h2, "temy": ["bez_konkretiki"]},
              {"id": h3, "temy": ["rabota_vracha", "tseny", "tseny"]},
              {"id": h4, "temy": ["neizvestnyj"]},
              {"id": plohoj, "temy": ["skorost"]},
              {"id": 999999, "temy": ["skorost"]}]
    fajl.write_text("\n".join(json.dumps(s, ensure_ascii=False) for s in stroki) + "\n\nне json\n", encoding="utf-8")
    assert pohvala.main(["zagruzit", str(fajl), "--baza", str(baza)]) == 0
    vyvod = capsys.readouterr().out
    assert "записано 3; пропущено: нет отзыва 1, не хороший 1, пустые темы 1, битых строк 1" in vyvod
    assert pohvaly(baza, h1) == ["skorost", "obshchenie"]                 # drugoe убрана: есть другие темы
    assert pohvaly(baza, h2) == ["bez_konkretiki"]
    assert pohvaly(baza, h3) == ["tseny"]                                 # код не из v3 отброшен
    assert pohvaly(baza, h4) is None and pohvaly(baza, h5) is None
    assert pohvaly(baza, plohoj) is None                                  # плохому не пишется
    with closing(sqlite3.connect(str(baza))) as conn:
        assert conn.execute("SELECT temy FROM razbor WHERE otzyv_id = ?", (h1,)).fetchone()[0] == "[]"   # жалобы не тронуты


def test_zagruzka_baza_po_umolchaniyu(okruzhenie, capsys):
    """Без --baza - база кабинета (KABINET_BAZA)."""
    baza = okruzhenie["baza"]
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        modul_bazy.sozdat_shemu(conn)
        conn.execute("INSERT INTO kliniki (id, kod, nazvanie) VALUES (1, 'a', 'А')")
    h = hor(baza, "Не больно")
    fajl = okruzhenie["papka"] / "r.jsonl"
    fajl.write_text(json.dumps({"id": h, "temy": ["bez_boli"]}) + "\n", encoding="utf-8")
    assert pohvala.main(["zagruzit", str(fajl)]) == 0
    assert "записано 1" in capsys.readouterr().out and pohvaly(baza, h) == ["bez_boli"]


# ---------- обзор: «За что хвалят» ----------

def nabor(baza) -> dict:
    return {
        "h1": hor(baza, "Качественно и быстро", ["kachestvo_lecheniya", "skorost"], syroe=kto("Динара")),
        "h2": hor(baza, "Быстро", ["skorost"], data="2026-12-03", syroe=kto("Динары")),
        "h3": hor(baza, "Спасибо", ["bez_konkretiki"], syroe=kto("Ерлан")),
        "h4": hor(baza, "Подарили игрушку", ["drugoe"]),
        "h5": hor(baza, "Не размечен", temy='["obshchenie"]'),           # темы похвалы - не из razbor.temy
        "p1": dobavit_zadachu(baza, tekst="Плохой", data="2026-12-04", temy_pohvaly='["skorost"]'),
    }


def test_obzor_polosy_v3_i_stroka(tmp_path, monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)
    baza = novaya_baza(tmp_path)
    nabor(baza)
    with soedinenie(baza) as conn:
        h = svodka.za_period(conn, 1, "mesyac")["hvalyat"]
    assert [(t["kod"], t["pokaz"], len(t["otzyvy"]), t["polosa"]) for t in h["temy"]] == [
        ("skorost", "Скорость", 2, 100), ("kachestvo_lecheniya", "Качество лечения", 1, 50), ("drugoe", "Другое", 1, 50)]
    assert "bez_konkretiki" not in [t["kod"] for t in h["temy"]]             # не полоса
    assert (h["vsego"], h["razmecheno"], h["bez_konkretiki"]) == (5, 4, 1)
    ob = {k: v for k, v in h["obshchie"].items() if k != "otzyvy"}
    assert ob == {"pokaz": OBSHCHIE, "chislo": 1, "polosa": 50}   # масштаб общий с темами (макс. 2)
    assert len(h["obshchie"]["otzyvy"]) == 1                     # строки «Общих слов» - для перехода
    assert "stroka_bez_konkretiki" not in h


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
        assert vojti(c, 1, "управляющий", PAROL_UPRAV).status_code == 303
        yield c


def grafik(t: str) -> str:
    i = t.index('id="grafik-hvalyat"')
    return t[i:t.index("</figure>", i)]


def test_obzor_html(kl, okruzhenie):
    baza = okruzhenie["baza"]
    hor(baza, "Не размечен")
    g = grafik(kl.get("/upravlyayushchij").text)
    assert "У хороших отзывов за период темы похвал не определены" in g    # temy_pohvaly NULL - прежняя надпись
    assert "Общие слова" not in g and "Только общие слова" not in g
    nabor(baza)
    g = grafik(kl.get("/upravlyayushchij").text)
    polosy = re.findall(r'data-tema="([^"]+)" data-chislo="(\d+)"', g)
    assert polosy == [("Скорость", "2"), ("Качество лечения", "1"), ("Другое", "1")]   # «Общие слова» - не тема
    assert "Без конкретики" not in g and "не определены" not in g and "Только общие слова" not in g
    # последняя полоса - серая «Общие слова» с числом, отделена отступом (класс polosa-obshchie)
    ob = re.search(r'<div class="polosa-temy polosa-obshchie" id="pohvala-obshchie" data-chislo="(\d+)">.*?'
                   r'<span class="polosa-nazvanie">([^<]+)</span><span class="polosa-chislo">(\d+)</span>.*?'
                   r'<rect class="polosa-zalivka (\w+)" width="(\d+)"', g, re.S)
    assert ob.groups() == ("1", OBSHCHIE, "1", "seraya", "50")
    assert g.index('data-tema="Другое"') < g.index('id="pohvala-obshchie"')         # последняя, после «Другое»
    assert g.count('class="polosa-temy') == 4 and g.rindex('class="polosa-temy') == g.index('class="polosa-temy polosa-obshchie"')
    assert "<figcaption>За что хвалят (6 отзывов)</figcaption>" in g                 # все хорошие периода, не сумма тем
    css = (nastrojki.KOREN / "kabinet" / "static" / "upravlyayushchij.css").read_text(encoding="utf-8")
    assert "svg .polosa-zalivka.seraya { fill: #9aa5ad; }" in css and ".polosa-obshchie { margin-top: 14px; }" in css
    f = kl.get("/upravlyayushchij/otzyvy", params={"tema": "skorost", "vid": "hvalyat"}).text
    assert "Скорость — хвалят (2) — последние 30 дней" in f


def test_tolko_bez_konkretiki_bez_polos(tmp_path, monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)
    baza = novaya_baza(tmp_path)
    hor(baza, "Спасибо", ["bez_konkretiki"])
    hor(baza, "Всё отлично", ["bez_konkretiki"])
    with soedinenie(baza) as conn:
        h = svodka.za_period(conn, 1, "mesyac")["hvalyat"]
    assert h["temy"] == [] and {k: v for k, v in h["obshchie"].items() if k != "otzyvy"} == {
        "pokaz": OBSHCHIE, "chislo": 2, "polosa": 100} and len(h["obshchie"]["otzyvy"]) == 2


def test_bez_obshchih_slov_net_seroj_polosy(tmp_path, monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)
    baza = novaya_baza(tmp_path)
    hor(baza, "Быстро", ["skorost"])
    with soedinenie(baza) as conn:
        h = svodka.za_period(conn, 1, "mesyac")["hvalyat"]
    assert h["bez_konkretiki"] == 0 and h["obshchie"] is None


@pytest.mark.parametrize("horoshih, plohih, n_tekst, m_tekst", [
    (1, 2, "1 отзыв", "2 отзыва"), (5, 11, "5 отзывов", "11 отзывов"), (21, 0, "21 отзыв", "0 отзывов"),
    (4, 12, "4 отзыва", "12 отзывов")])
def test_zagolovki_chislo_otzyvov(tmp_path, monkeypatch, horoshih, plohih, n_tekst, m_tekst):
    """В заголовках - число хороших / плохих отзывов периода (не сумма тем), склонение по числу."""
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)
    baza = novaya_baza(tmp_path)
    for i in range(horoshih):
        hor(baza, f"Хороший {i}", ["skorost", "obshchenie"])          # две темы - а отзыв один
    for i in range(plohih):
        dobavit_zadachu(baza, tekst=f"Плохой {i}", data="2026-12-04")
    with soedinenie(baza) as conn:
        r = svodka.za_period(conn, 1, "mesyac")
    assert r["zagolovok_hvalyat"] == f"За что хвалят ({n_tekst})"
    assert r["zagolovok_zhaloby"] == f"На что жалуются ({m_tekst})"
    assert r["podpis_neskolko_tem"] == "в одном отзыве бывает несколько тем"
    it = r["itogi_nedel"]
    assert (it["horoshih"], it["plohih"]) == (horoshih, plohih)
    assert it["otvecheno"] + it["bez_otveta"] == horoshih + plohih


# ---------- «Кого хвалят» ----------

def test_kogo_hvalyat_temy_pohvaly(tmp_path, monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)
    baza = novaya_baza(tmp_path)
    nabor(baza)
    with soedinenie(baza) as conn:
        lyudi = svodka.za_period(conn, 1, "mesyac")["personal"]["hvalyat"]
    po_imeni = {c["podpis"]: c for c in lyudi}
    assert po_imeni["Динара"]["chislo"] == 2
    assert po_imeni["Динара"]["temy"] == [("Скорость", 2), ("Качество лечения", 1)]
    assert po_imeni["Ерлан"]["chislo"] == 1 and po_imeni["Ерлан"]["temy"] == []     # bez_konkretiki у человека не пишется
    stroki = [{"otzyv_id": 1, "razbor": {"kto": [{"kak_v_otzyve": "Айгерим", "status": "naiden"}]}, "den": "2026-12-01",
               "data": "01.12.2026", "zvezd": 5, "zvezdy": "★★★★★", "nachalo": "", "demo": False,
               "ui": {"pro_chto": "", "metki": [], "uroven": "", "den": ""}, "temy": ["obshchenie"],
               "temy_pohvaly": ["obyasneniya", "bez_konkretiki", "neizvestnyj"]}]
    assert kopiya.kogo_hvalyat(stroki)[0]["temy"] == [("Объяснили", 1)]        # темы жалоб (temy) не берутся


# ---------- узел razmetit_novye ----------

class Zaglushka:
    """chat(model, system, user, temperature, max_tokens, schema) -> (текст, ошибка, usage); запоминает вызовы."""

    def __init__(self, *otvety):
        self.otvety, self.vyzovy = list(otvety), []

    def __call__(self, model, system, user, **k):
        self.vyzovy.append({"model": model, "system": system, "user": user, **k})
        o = self.otvety.pop(0) if self.otvety else ('{"temy": ["obshchenie"]}', None, {})
        if isinstance(o, BaseException):
            raise o
        return o


def test_razmetit_novye_s_zaglushkoj(tmp_path, monkeypatch):
    monkeypatch.setattr(pohvala, "_spat", lambda s: None)
    baza = novaya_baza(tmp_path)
    a = hor(baza, "Приняли быстро, всё объяснили")
    b = hor(baza, "Хорошо лечат")
    pusto = hor(baza, "   ")
    uzhe = hor(baza, "Уже размечен", ["tseny"])
    ploh = dobavit_zadachu(baza, tekst="Плохой, не слать")
    oshibka = hor(baza, "Тут модель откажет")
    zaglushka = Zaglushka(
        ('```json\n{"temy": ["skorost", "obyasneniya", "drugoe", "xxx"]}\n```', None, {}),   # a: обёртка и лишние коды
        ("", "HTTP 429 Too Many Requests", {}), TimeoutError("таймаут"),                      # b: повторы
        ('{"temy": ["kachestvo_lecheniya"]}', None, {}),
        ("", "HTTP 400 bad request", {}))                                                     # oshibka: без повтора
    with soedinenie(baza) as conn:
        itog = pohvala.razmetit_novye(conn, chat=zaglushka, maskirovat=lambda t, shtat=(): (t, {}))
    assert (itog["vsego"], itog["razmecheno"], itog["oshibok"]) == (4, 3, 1)       # a, b, pusto, oshibka
    assert itog["po_klinikam"] == {"a": {"razmecheno": 3, "oshibok": 1}}
    assert pohvaly(baza, a) == ["skorost", "obyasneniya"] and pohvaly(baza, b) == ["kachestvo_lecheniya"]
    assert pohvaly(baza, pusto) == ["bez_konkretiki"]                         # без текста - без модели
    assert pohvaly(baza, uzhe) == ["tseny"] and pohvaly(baza, ploh) is None and pohvaly(baza, oshibka) is None
    teksty = [v["user"] for v in zaglushka.vyzovy]
    assert teksty == ["Приняли быстро, всё объяснили", "Хорошо лечат", "Хорошо лечат", "Хорошо лечат", "Тут модель откажет"]
    v = zaglushka.vyzovy[0]
    assert v["model"] == "GigaChat-3-Ultra" and v["temperature"] == 0.1 and v["max_tokens"] == 300
    assert v["schema"]["properties"]["temy"]["items"]["enum"] == list(svodka.TEMY_POHVAL)
    assert v["system"] == pohvala.PROMPT.read_text(encoding="utf-8")
    # второй вызов: размечать нечего, кроме отказанного
    with soedinenie(baza) as conn:
        assert pohvala.razmetit_novye(conn, chat=Zaglushka(), maskirovat=lambda t, shtat=(): (t, {}))["vsego"] == 1
    # промпт - копия v4 из исходного прогона (только чтение; файл вне репозитория) - сверка последней: без файла
    # остальные проверки теста уже прошли
    original = nastrojki.KOREN.parent / "ocenshik" / "progony" / "2026-12-02-pohvala" / "prompt-pohvala-v4.txt"
    if not original.is_file():
        pytest.skip("нет исходного промпта prompt-pohvala-v4.txt из папки прогонов (в репозиторий не входит): "
                    "сверка копии промпта с ним пропущена, остальные проверки теста пройдены")
    assert v["system"].strip() == original.read_text(encoding="utf-8").strip()


def test_razmetit_novye_maska(tmp_path):
    """Настоящая маска (obezlichivanie.maskirovat цепочки): имя из словаря в заглушку не приходит,
    имя сотрудника, найденного разбором, остаётся."""
    imena = sorted(i for i in pohvala._modul("KABINET_POHVALA_OBEZLICHIVANIE").IMENA if re.fullmatch(r"[а-яё]{4,10}", i))
    pacient, sotrudnik = imena[0].capitalize(), imena[-1].capitalize()
    baza = novaya_baza(tmp_path)
    hor(baza, f"Спасибо, лечил доктор {sotrudnik}. Со мной была {pacient}, ей тоже понравилось.", syroe=kto(sotrudnik))
    zaglushka = Zaglushka()
    with soedinenie(baza) as conn:
        assert pohvala.razmetit_novye(conn, chat=zaglushka)["razmecheno"] == 1
    user = zaglushka.vyzovy[0]["user"]
    assert pacient not in user and "[ИМЯ]" in user
    assert sotrudnik in user
