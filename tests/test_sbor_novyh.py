"""Свой сбор новых отзывов: отбор новых, чтение novye-файлов импортом, площадка отзыва,
--bez-gigachat без цепочки. Без сети, браузера и GigaChat: subprocess.run подменён."""
from __future__ import annotations

import csv
import json
import sqlite3
import subprocess
from contextlib import closing
from datetime import date, datetime

import pytest

from kabinet import importer, obshchee, pohvala, sbor_novyh

SEGODNYA = date(2026, 12, 2)


def stroka(data, zvezd, tekst, avtor="", ploshchadka="2ГИС"):
    return {"город": "Алматы", "клиника": "Клиника А", "файл": "001-2gis", "автор": avtor, "звёзд": str(zvezd),
            "дата": data, "tekst": tekst, "ploshchadka": ploshchadka}


# --- отбор новых ---

def test_otbor_novyh_po_baze_i_30_dnyam():
    baza = [{"data": "2026-11-28", "zvezd": 5, "avtor": "Айгуль", "tekst": "Отличная клиника, врач [имя] всё объяснил"},
            {"data": "2026-11-29", "zvezd": 1, "avtor": None, "tekst": "Долго ждала приёма, никто не извинился"}]
    stroki = [
        stroka("2026-11-28", 5, "Отличная клиника, врач Марат всё объяснил 3 посещения", "Айгуль"),   # есть (текст обезличен)
        stroka("2026-11-29", 1, "Долго ждала приёма, никто не извинился", "Сауле"),     # есть: автора в базе нет - по тексту
        stroka("2026-11-28", 5, "Отличная клиника, врач Марат всё объяснил", "Другой"),   # другой автор - новый
        stroka("2026-11-30", 2, "Нагрубили на ресепшене", "Ерлан"),                       # новый
        stroka("2026-11-30", 2, "Нагрубили на ресепшене", "Ерлан"),                       # копия карточки - одна строка
        stroka("2026-10-01", 1, "Старый плохой отзыв", "Ольга"),                          # старше 30 дней
        stroka("", 3, "Без даты", "Ира"),
    ]
    novye = sbor_novyh.otobrat_novye(stroki, baza, SEGODNYA)
    assert [(r["дата"], r["автор"]) for r in novye] == [("2026-11-28", "Другой"), ("2026-11-30", "Ерлан")]


def test_otbor_zvezdy_i_data_razlichayut():
    baza = [{"data": "2026-11-30", "zvezd": 4, "avtor": "", "tekst": "Хорошо"}]
    assert len(sbor_novyh.otobrat_novye([stroka("2026-11-30", 5, "Хорошо")], baza, SEGODNYA)) == 1
    assert len(sbor_novyh.otobrat_novye([stroka("2026-12-01", 4, "Хорошо")], baza, SEGODNYA)) == 1
    assert sbor_novyh.otobrat_novye([stroka("2026-11-30", 4, "Хорошо")], baza, SEGODNYA) == []


def test_otzyvy_bazy_net_fajla(tmp_path):
    assert sbor_novyh.otzyvy_bazy(tmp_path / "net.db", "a") == []
    assert not (tmp_path / "net.db").exists()


# --- площадка ---

@pytest.mark.parametrize("vhod, itog", [("yandex", "Яндекс"), ("Яндекс", "Яндекс"), ("2gis", "2ГИС"), ("2ГИС", "2ГИС"),
                                        ("", "2ГИС"), (None, "2ГИС")])
def test_ploshchadka_otzyva(vhod, itog):
    assert importer.ploshchadka_otzyva(vhod) == itog


# --- импорт novye-файлов ---

def zapis(data, zvezd, tekst, **dop):
    return {"data": data, "zvezd": str(zvezd), "tekst": tekst, "razbor": {"otsenka_po_tekstu": zvezd}, "pometki": [],
            "put": "плохой", "komu": "координатор", "srok": "до конца следующего дня", "temy": [], "opasnyj": [],
            "ushel": False, "otvet": "Черновик", **dop}


def napisat(put, zapisi):
    put.write_text("".join(json.dumps(z, ensure_ascii=False) + "\n" for z in zapisi), encoding="utf-8")


def istochnik_a(okruzhenie, papka):
    """Клинике A - istochnik в папке papka (рядом с ним лягут novye-файлы)."""
    papka.mkdir(parents=True, exist_ok=True)
    fajl = papka / "konvejer3-demo-a.jsonl"
    napisat(fajl, [zapis("2026-11-26", 2, "старый из разбора")])
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    konfig[0]["istochnik"] = str(fajl)
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    return fajl


def zapros(okruzhenie, sql, *args):
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn:
        return conn.execute(sql, args).fetchall()


def test_import_chitaet_novye_fajly_i_ploshchadku(okruzhenie):
    papka = okruzhenie["papka"] / "cep"
    istochnik_a(okruzhenie, papka)
    napisat(papka / "konvejer3-novye-a-20261202-0600.jsonl", [zapis("2026-12-01", 1, "новый с 2ГИС")])
    napisat(papka / "konvejer3-novye-a-20261202-0600-yandex.jsonl", [zapis("2026-12-01", 2, "новый с Яндекса")])
    napisat(papka / "konvejer3-novye-a-20261202-1300.jsonl", [zapis("2026-12-02", 3, "поле площадки", ploshchadka="yandex")])
    napisat(papka / "konvejer3-novye-ab-20261202-0600.jsonl", [zapis("2026-12-01", 1, "чужая клиника ab")])
    napisat(papka / "konvejer3-novye-a-proba.jsonl", [zapis("2026-12-01", 1, "не та метка")])
    a = next(i for i in importer.importirovat_vse() if i["kod"] == "a")
    assert a["dobavleno"] == 4
    assert dict(zapros(okruzhenie, "SELECT tekst, ploshchadka FROM otzyvy WHERE klinika_id = 1")) == {
        "старый из разбора": "2ГИС", "новый с 2ГИС": "2ГИС", "новый с Яндекса": "Яндекс", "поле площадки": "Яндекс"}
    # повторный импорт ничего не дублирует
    assert next(i for i in importer.importirovat_vse() if i["kod"] == "a")["dobavleno"] == 0


def test_import_novye_bez_fajla_razbora(okruzhenie):
    papka = okruzhenie["papka"] / "cep2"
    papka.mkdir()
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    konfig[0]["istochnik"] = str(papka / "konvejer3-demo-a.jsonl")      # файла разбора ещё нет
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    napisat(papka / "konvejer3-novye-a-20261202-0600-yandex.jsonl", [zapis("2026-12-01", 2, "только свежий")])
    a = next(i for i in importer.importirovat_vse() if i["kod"] == "a")
    assert a["dobavleno"] == 1 and not a["primechanie"]


# --- весь прогон с подменённым subprocess ---

VREMYA_SBORA_TEST = "2026-12-02 05:50:00"        # когда «собрана» клиника в подменённом сборщике


def _pisat_csv(put, polya, stroki):
    with open(put, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=polya, delimiter=";", extrasaction="ignore")
        w.writeheader()
        w.writerows(stroki)


POLYA_2GIS = ["город", "клиника", "файл", "автор", "отзывов_у_автора", "звёзд", "дата", "изменён", "подтверждён",
              "посещений", "nepodtv_u_kliniki", "tekst", "id_2gis", "id_avtora", "podtverzhden", "data_sozdaniya",
              "data_pravki"]
POLYA_YANDEX = ["город", "клиника", "файл", "автор", "avtor_id", "отзывов_у_автора", "звёзд", "дата", "изменён",
                "ploshchadka", "tekst", "id_отзыва"]
POLYA_OTVETOV = ["город", "клиника", "файл", "автор", "дата", "звёзд", "текст", "ответ", "ответ_полный", "дата_ответа",
                 "дней", "есть_ответ", "изменён", "изменён_дата", "avtor_id"]
POLYA_KOMM = ["город", "клиника", "id_2gis_otzyva", "id_kommentariya", "otzyv_avtor", "otzyv_data", "avtor", "id_avtora",
              "kto", "data", "data_pravki", "oficialnyj", "skryt", "istochnik", "tekst", "файл"]


class Podmena:
    """Вместо subprocess.run - новый сборщик с перехватом (kabinet/sbor/sbor_2gis_perehvat.py, sbor_yandex_perehvat.py):
    сбор пишет запись NNN-*.jsonl (с временем сбора), разбор - таблицы отзывов, ответов, комментариев и строки
    «счётчик / собрано» в лог; цепочка - jsonl. Команды и окружение запоминаются."""

    def __init__(self, tablicy: dict, cepochka_papka):
        self.tablicy, self.cepochka_papka, self.vyzovy = tablicy, cepochka_papka, []

    def __call__(self, komanda, stdout=None, stderr=None, env=None, cwd=None, timeout=None):
        from pathlib import Path
        assert komanda[1:4] == ["-I", "-X", "utf8"], komanda          # вывод сборщика - UTF-8 и при -I
        komanda = komanda[:2] + komanda[4:]                              # дальше - как раньше, без -X utf8
        self.vyzovy.append({"komanda": komanda, "env": env, "cwd": cwd})
        skript = komanda[2].replace("\\", "/").rsplit("/", 1)[-1]
        if skript == "sbor_2gis_perehvat.py" and komanda[3] == "sbor":
            spisok, papka = komanda[4], Path(komanda[5])
            papka.mkdir(parents=True, exist_ok=True)
            for n, r in enumerate([r for r in csv.reader(open(spisok, encoding="utf-8"), delimiter=";") if r], 1):
                (papka / f"{n:03d}-2gis-api.jsonl").write_text(json.dumps(
                    {"sobytie": "klinika", "gorod": r[0], "klinika": r[1], "vremya": VREMYA_SBORA_TEST},
                    ensure_ascii=False) + "\n", encoding="utf-8")
                (papka / f"{n:03d}-2gis.html").write_text("<html></html>", encoding="utf-8")
        elif skript == "sbor_2gis_perehvat.py" and komanda[3] == "razbor":
            prefiks = komanda[5]
            _pisat_csv(f"{prefiks}.csv", POLYA_2GIS, self.tablicy.get("2gis", []))
            _pisat_csv(f"{prefiks}-otvety-kabinet.csv", POLYA_OTVETOV, self.tablicy.get("otvety", []))
            _pisat_csv(f"{prefiks}-otvety-kabinet-nepodtv.csv", POLYA_OTVETOV, self.tablicy.get("otvety_nepodtv", []))
            _pisat_csv(f"{prefiks}-kommentarii.csv", POLYA_KOMM, self.tablicy.get("kommentarii", []))
            if stdout is not None:
                stdout.write(self.tablicy.get("log_2gis", ""))
        elif skript == "sbor_yandex_perehvat.py":
            spisok, papka = komanda[3], Path(komanda[4])
            papka.mkdir(parents=True, exist_ok=True)
            for n, r in enumerate([r for r in csv.reader(open(spisok, encoding="utf-8"), delimiter=";") if r], 1):
                (papka / f"{n:03d}-yandex-perehvat.jsonl").write_text(json.dumps(
                    {"istochnik": "vstroennye", "klinika": r[1], "vremya": VREMYA_SBORA_TEST}, ensure_ascii=False) + "\n",
                    encoding="utf-8")
            _pisat_csv(papka / "otzyvy.csv", POLYA_YANDEX, self.tablicy.get("yandex", []))
            _pisat_csv(papka / "otvety-kabinet.csv", POLYA_OTVETOV, self.tablicy.get("otvety_yandex", []))
            (papka / "log-20261202-0550.txt").write_text(self.tablicy.get("log_yandex", ""), encoding="utf-8")
        elif skript == "konvejer_a2_v3.py":
            metka = komanda[-1]
            novye = list(csv.DictReader(open(env["PEREZAPUSK"], encoding="utf-8-sig"), delimiter=";"))
            vyhod = Path(env["CEPOCHKA_VYHOD"])              # папку результатов цепочке передаёт кабинет
            assert vyhod != self.cepochka_papka
            vyhod.mkdir(parents=True, exist_ok=True)
            napisat(vyhod / f"konvejer3-{metka}.jsonl",
                    [zapis(r["дата"], r["звёзд"], r["tekst"]) for r in novye])
        return subprocess.CompletedProcess(komanda, 0)


def t_stroka(fajl, data, zvezd, tekst, avtor):
    return {"город": "?", "клиника": "?", "файл": fajl, "автор": avtor, "звёзд": str(zvezd), "дата": data, "tekst": tekst}


@pytest.fixture
def sbor(okruzhenie, monkeypatch):
    cep = okruzhenie["papka"] / "cep"
    istochnik_a(okruzhenie, cep)
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    konfig[0]["url_yandex"] = "https://example.test/ya-a"
    konfig[1]["url_otzyvov"] = ""         # клиника Б без ссылок - не собирается
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("KABINET_SBOR_PAPKA", str(okruzhenie["papka"] / "sbor"))
    monkeypatch.setenv("KABINET_SBOR_PY", str(okruzhenie["papka"] / "py.exe"))
    monkeypatch.setenv("KABINET_SBOR_SKRIPTY", str(okruzhenie["papka"] / "skripty"))
    monkeypatch.setenv("KABINET_SBOR_CEPOCHKA", str(cep / "konvejer_a2_v3.py"))
    monkeypatch.setenv("KABINET_SBOR_VYHOD", str(okruzhenie["papka"] / "vyhod-cepochki"))   # не рядом с цепочкой
    monkeypatch.setenv("OTBOR_DEMO", "1")      # цепочке не передаётся
    monkeypatch.setattr(obshchee, "seychas", lambda: datetime(2026, 12, 2, 6, 0, tzinfo=obshchee.TZ))
    podmena = Podmena({
        "2gis": [t_stroka("001-2gis", "2026-11-26", 2, "старый из разбора", "Ольга"),        # уже в базе
                 t_stroka("001-2gis", "2026-12-01", 1, "Нагрубили на ресепшене", "Ерлан")],
        "yandex": [t_stroka("001-yandex", "2026-12-01", 5, "Всё понравилось", "Дина"),
                   t_stroka("001-yandex", "2026-09-01", 1, "Давний отзыв", "Пётр")],
    }, cep)
    monkeypatch.setattr(sbor_novyh.subprocess, "run", podmena)
    # узел тем похвалы: маска без словаря имён (её проверяет test_pohvala), GigaChat - заглушкой в самих тестах
    monkeypatch.setattr(pohvala, "_maskirovat", lambda tekst, shtat=(): (tekst, {}))
    return podmena


def chat_pohvaly(vyzovy):
    def chat(model, system, user, **k):
        vyzovy.append(user)
        return '{"temy": ["obshchenie"]}', None, {}
    return chat


def test_bez_gigachat_ne_vyzyvaet_cepochku(okruzhenie, sbor):
    importer.importirovat_vse()
    itogi, papka = sbor_novyh.sobrat(bez_gigachat=True)
    skripty = [v["komanda"][2].replace("\\", "/").rsplit("/", 1)[-1] for v in sbor.vyzovy]
    assert "konvejer_a2_v3.py" not in skripty
    # старые сборщики не вызываются: сервер собирает новым сборщиком
    # с перехватом (2ГИС: сбор + разбор одним скриптом; Яндекс: сбор с разбором)
    assert skripty == ["sbor_2gis_perehvat.py", "sbor_2gis_perehvat.py", "sbor_yandex_perehvat.py"]
    a = next(i for i in itogi if i["kod"] == "a")
    assert (a["stranic"], a["strok"], a["novyh"], a["razobrano"], a["importirovano"], a["oshibki"]) == (2, 4, 2, 0, 0, [])
    assert [i["kod"] for i in itogi] == ["a", "b"] and next(i for i in itogi if i["kod"] == "b")["strok"] == 0
    # страницы, таблицы, списки и новые - в папке прогона
    assert (papka / "novye-a-2gis.csv").is_file() and (papka / "novye-a-yandex.csv").is_file()
    assert (papka / "itog.txt").read_text(encoding="utf-8").startswith("Клиника А: страниц 2, строк 4, новых 2, правок 0")
    # список сбора и окружение сбора
    sbor_2gis, razbor_2gis = sbor.vyzovy[0], sbor.vyzovy[1]
    # -I не читает PYTHONIOENCODING - кодировка вывода флагом -X utf8 (проверяет Podmena при каждом вызове)
    assert sbor_2gis["komanda"][1] == "-I" and sbor_2gis["komanda"][3] == "sbor" and sbor_2gis["komanda"][6:] == ["300"]
    assert razbor_2gis["komanda"][3] == "razbor" and razbor_2gis["komanda"][4] == sbor_2gis["komanda"][5]
    assert sbor_2gis["env"]["SBOR_OKNO"] == "1"
    assert sbor.vyzovy[2]["komanda"][3:] == [str(papka / "spisok-yandex.csv"), str(papka / "stranicy-yandex"), "300"]
    # время сбора - из записи сборщика, в итоге клиники
    assert a["sbor"]["vremya_2gis"] == a["sbor"]["vremya_yandex"] == "2026-12-02T05:50:00"
    assert (papka / "spisok-2gis.csv").read_text(encoding="utf-8").strip() == "Алматы;Клиника А;2gis;https://example.test/a"
    # база не тронута: только прежний импорт
    assert zapros(okruzhenie, "SELECT COUNT(*) FROM otzyvy WHERE klinika_id = 1")[0][0] == 1


def test_polnyj_progon_s_cepochkoj_i_importom(okruzhenie, sbor):
    importer.importirovat_vse()
    tekstam = []
    itogi, papka = sbor_novyh.sobrat(kody=["a"], chat_pohvaly=chat_pohvaly(tekstam))
    assert [i["kod"] for i in itogi] == ["a"]
    # после импорта - темы похвалы всем хорошим без разметки: ни одного NULL у хороших
    assert zapros(okruzhenie, "SELECT COUNT(*) FROM razbor WHERE put LIKE 'хороший%' AND temy_pohvaly IS NULL")[0][0] == 0
    horoshih = zapros(okruzhenie, "SELECT COUNT(*) FROM razbor r JOIN otzyvy o ON o.id = r.otzyv_id "
                                  "WHERE r.put LIKE 'хороший%' AND trim(o.tekst) != ''")[0][0]
    assert len(tekstam) == horoshih
    cepochki = [v for v in sbor.vyzovy if v["komanda"][2].endswith("konvejer_a2_v3.py")]
    assert len(cepochki) == 2
    for v in cepochki:
        assert v["env"]["GIGA_MODEL"] == "GigaChat-3-Ultra" and v["env"]["RAZBOR_MX"] == "2000"
        assert v["env"]["RAZBOR_RP"] == "1.1" and "OTBOR_DEMO" not in v["env"]
        assert v["komanda"][4:7] == ["Алматы", "Клиника А", "4"]
    assert [v["komanda"][-1] for v in cepochki] == ["novye-a-20261202-0600", "novye-a-20261202-0600-yandex"]
    a = itogi[0]
    assert (a["novyh"], a["razobrano"], a["importirovano"], a["oshibki"]) == (2, 2, 2, [])
    assert dict(zapros(okruzhenie, "SELECT tekst, ploshchadka FROM otzyvy WHERE klinika_id = 1 AND data = '2026-12-01'")) == {
        "Нагрубили на ресепшене": "2ГИС", "Всё понравилось": "Яндекс"}
    # второй прогон: всё уже в базе (автора у новых в базе нет - сравнение по тексту)
    itogi2, _ = sbor_novyh.sobrat(kody=["a"], chat_pohvaly=chat_pohvaly(tekstam))
    assert itogi2[0]["novyh"] == 0


def test_neizvestnaya_klinika(okruzhenie, sbor):
    assert sbor_novyh.sobrat(kody=["net-takoj"]) == ([], None)
    assert sbor.vyzovy == []


def test_sboj_sbora_v_itoge(okruzhenie, sbor, monkeypatch):
    def upal(komanda, **_):
        raise FileNotFoundError("нет питона")
    monkeypatch.setattr(sbor_novyh.subprocess, "run", upal)
    itogi, _ = sbor_novyh.sobrat(kody=["a"], bez_gigachat=True)
    assert any("сбор 2ГИС: код -1 FileNotFoundError" in o for o in itogi[0]["oshibki"])
    assert "ошибки:" in sbor_novyh.stroka_itoga(itogi[0])


# --- правки отзывов и ответы клиник в своём сборе ---

def test_pravka_ne_novyj_otzyv_a_tot_zhe(okruzhenie, sbor):
    """Строка «изменён» автора, у которого в базе один отзыв с тем же НОМЕРОМ автора площадки, - не новый отзыв: правка
    применяется к той же строке, ответ клиники с площадки загружается; новый отзыв того же автора без пометки - отдельный."""
    importer.importirovat_vse()
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn, conn:
        conn.execute("UPDATE otzyvy SET avtor = 'Ольга', avtor_id = 'o-1' WHERE tekst = 'старый из разбора'")
    pravka = {**t_stroka("001-2gis", "2026-12-01", 1, "Переписала: стало хуже, врач нагрубил", "Ольга"), "изменён": "1", "id_avtora": "o-1"}
    sbor.tablicy["2gis"] = [pravka, t_stroka("001-2gis", "2026-12-01", 1, "Нагрубили на ресепшене", "Ерлан")]
    sbor.tablicy["otvety"] = [
        {"город": "Алматы", "клиника": "Клиника А", "файл": "001-2gis", "автор": "Ольга", "дата": "2026-12-01", "звёзд": "1",
         "текст": "Переписала: стало хуже, врач нагрубил", "ответ": "Нам жаль", "ответ_полный": "Нам жаль",
         "дата_ответа": "2026-11-27", "есть_ответ": "1", "изменён": "1", "изменён_дата": "2026-12-01", "avtor_id": "o-1"}]
    sbor.tablicy["yandex"] = []
    itogi, papka = sbor_novyh.sobrat(kody=["a"], chat_pohvaly=chat_pohvaly([]))
    a = itogi[0]
    assert (a["pravok"], a["novyh"], a["izmeneno"], a["otvetov"]) == (1, 1, 1, 1)
    rows = zapros(okruzhenie, "SELECT o.zvezd, o.tekst, z.status, v.bylo_zvezd FROM otzyvy o JOIN zadachi z ON z.otzyv_id = o.id "
                              "JOIN otvety v ON v.otzyv_id = o.id WHERE o.avtor = 'Ольга'")
    assert rows == [(1, "Переписала: стало хуже, врач нагрубил", "otkryta", 2)]          # та же строка, «было» - 2★
    assert zapros(okruzhenie, "SELECT COUNT(*) FROM otzyvy WHERE klinika_id = 1")[0][0] == 2   # + новый отзыв Ерлана
    assert (papka / "itog-otvety.txt").is_file()
    # имя автора нового отзыва - из таблицы сбора
    assert zapros(okruzhenie, "SELECT avtor FROM otzyvy WHERE tekst = 'Нагрубили на ресепшене'") == [("Ерлан",)]


def test_pravka_bez_nomera_avtora_ne_skleivaetsya_po_imeni(okruzhenie, sbor):
    """Автор ищется по номеру, не по имени. У 2ГИС номера автора в таблице нет: строка
    «изменён» с тем же ИМЕНЕМ не считается правкой отзыва базы (идёт как новая), «было -> стало» не появляется."""
    importer.importirovat_vse()
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn, conn:
        conn.execute("UPDATE otzyvy SET avtor = 'Ольга' WHERE tekst = 'старый из разбора'")
    pravka = {**t_stroka("001-2gis", "2026-12-01", 1, "Переписала: стало хуже, врач нагрубил", "Ольга"), "изменён": "1"}
    sbor.tablicy["2gis"] = [pravka]
    sbor.tablicy["otvety"] = [
        {"город": "Алматы", "клиника": "Клиника А", "файл": "001-2gis", "автор": "Ольга", "дата": "2026-12-01", "звёзд": "1",
         "текст": "Переписала: стало хуже, врач нагрубил", "ответ": "Нам жаль", "ответ_полный": "Нам жаль",
         "дата_ответа": "2026-11-27", "есть_ответ": "1", "изменён": "1", "изменён_дата": "2026-12-01"}]
    sbor.tablicy["yandex"] = []
    itogi, _papka = sbor_novyh.sobrat(kody=["a"], chat_pohvaly=chat_pohvaly([]))
    assert (itogi[0]["pravok"], itogi[0]["izmeneno"]) == (0, 0)
    assert zapros(okruzhenie, "SELECT v.bylo_zvezd FROM otzyvy o JOIN otvety v ON v.otzyv_id = o.id "
                              "WHERE o.tekst = 'старый из разбора'") == [(None,)]


def test_puti_po_umolchaniyu_vnutri_kabineta(monkeypatch):
    for k in ("KABINET_SBOR_SKRIPTY", "KABINET_SBOR_PROKRUTOK"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("KABINET_BEZ_ENV_FAJLOV", "1")
    p = sbor_novyh.puti()
    assert p.skripty == (sbor_novyh.nastrojki.KOREN / "kabinet" / "sbor").resolve() and p.prokrutok == "300"
    for imya in sbor_novyh.SKRIPTY_SBORA.values():
        assert (p.skripty / imya).is_file()
        # копия нового сборщика: шапка с источником и источники способа сохранены
        tekst = (p.skripty / imya).read_text(encoding="utf-8")
        assert tekst.startswith('"""КОПИЯ В КАБИНЕТЕ') and ("github.com" in tekst)
    monkeypatch.setenv("KABINET_SBOR_PROKRUTOK", "500")
    assert sbor_novyh.puti().prokrutok == "500"


def test_otvet_kliniki_yandeksa_zakryvaet_zadachu(okruzhenie, sbor):
    """Если ответ уже стоит - у нас это отвеченный; Яндекс собирается так же полно.
    Ответ клиники на Яндексе грузится тем же путём, что 2ГИС: задача закрыта площадкой, ответ в otvety.pl_* с площадкой
    «Яндекс»; ответ Яндекса не закрывает отзыв 2ГИС с тем же текстом."""
    importer.importirovat_vse()
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn, conn:
        conn.execute("UPDATE otzyvy SET ploshchadka = 'Яндекс', avtor_id = 'y-42' WHERE tekst = 'старый из разбора'")
        data, zvezd = conn.execute("SELECT substr(data, 1, 10), zvezd FROM otzyvy WHERE tekst = 'старый из разбора'").fetchone()
    sbor.tablicy["2gis"], sbor.tablicy["otvety"], sbor.tablicy["yandex"] = [], [], []
    # текст в таблице другой (в базе обезличен), но тот же день, звёзды и номер автора площадки - тот же отзыв
    sbor.tablicy["otvety_yandex"] = [
        {"город": "Алматы", "клиника": "Клиника А", "файл": "001-yandex", "автор": "Ольга", "avtor_id": "y-42", "дата": data,
         "звёзд": str(zvezd), "текст": "Иван Иванович всё сделал плохо", "ответ": "Нам жаль, напишите нам",
         "ответ_полный": "Нам жаль, напишите нам", "дата_ответа": data, "есть_ответ": "1", "изменён": "0"}]
    itogi, papka = sbor_novyh.sobrat(kody=["a"], chat_pohvaly=chat_pohvaly([]))
    assert itogi[0]["otvetov"] == 1, itogi[0]
    assert zapros(okruzhenie, "SELECT z.status, z.zakryl, v.pl_tekst, v.pl_ploshchadka FROM otzyvy o "
                              "JOIN zadachi z ON z.otzyv_id = o.id JOIN otvety v ON v.otzyv_id = o.id "
                              "WHERE o.tekst = 'старый из разбора'") == [
        ("otvechena", "ploshchadka", "Нам жаль, напишите нам", "Яндекс")]
    assert "Ответы Яндекс" in (papka / "itog-otvety.txt").read_text(encoding="utf-8")


# --- новый сборщик с перехватом: номера, комментарии, удалённые, время сбора ---

LOG_2GIS_POLNYJ = ("001-2gis Клиника А: счётчик 1, сервер total_count(rated=true) 1, rated=false 0, в html "
                   "total/totalForRequest 1/1; собрано 1 (основной раздел 1, неподтверждённых 0, раздел ? 0), с номером 1, "
                   "с автором 1, ответов 0\n")


def _odna_stroka_2gis(nomer="r-1", avtor_id="u-1"):
    return {**t_stroka("001-2gis", "2026-12-01", 1, "Нагрубили на ресепшене", "Ерлан"), "id_2gis": nomer,
            "id_avtora": avtor_id, "podtverzhden": "да", "data_sozdaniya": "2026-12-01",
            "город": "Алматы", "клиника": "Клиника А"}       # как пишет разбор нового сборщика


def test_novyj_sbor_nomer_otzyva_i_kommentarii(okruzhenie, sbor):
    """Новый отзыв 2ГИС получает номер отзыва и номер автора из сбора; комментарии ветки грузятся и привязываются по
    номеру отзыва; «собрано» в таблицах ответов и комментариев - время сбора из записи сборщика, не время загрузки."""
    importer.importirovat_vse()
    sbor.tablicy.update({"2gis": [_odna_stroka_2gis()], "yandex": [], "log_2gis": LOG_2GIS_POLNYJ, "kommentarii": [
        {"город": "Алматы", "клиника": "Клиника А", "id_2gis_otzyva": "r-1", "id_kommentariya": "c-1", "kto": "автор отзыва",
         "avtor": "Ерлан", "data": "2026-12-01", "oficialnyj": "0", "skryt": "0", "tekst": "Жду ответа", "файл": "001-2gis"}]})
    itogi, papka = sbor_novyh.sobrat(kody=["a"], chat_pohvaly=chat_pohvaly([]))
    a = itogi[0]
    assert (a["novyh"], a["importirovano"], a["kommentariev"], a["oshibki"]) == (1, 1, 1, [])
    assert zapros(okruzhenie, "SELECT nomer_otzyva, avtor_id FROM otzyvy WHERE tekst = 'Нагрубили на ресепшене'") == [
        ("r-1", "u-1")]
    assert zapros(okruzhenie, "SELECT k.nomer, k.tekst FROM kommentarii k JOIN otzyvy o ON o.id = k.otzyv_id "
                              "WHERE o.nomer_otzyva = 'r-1'") == [("c-1", "Жду ответа")]
    for f in ("kommentarii-2gis.csv", "otvety-2gis.csv"):
        with open(papka / f, encoding="utf-8-sig") as fh:
            assert "собрано" in next(csv.reader(fh, delimiter=";"))
    with open(papka / "kommentarii-2gis.csv", encoding="utf-8-sig") as fh:
        assert [r["собрано"] for r in csv.DictReader(fh, delimiter=";")] == ["2026-12-02T05:50:00"]
    assert "Комментарии 2ГИС:" in (papka / "itog-otvety.txt").read_text(encoding="utf-8")
    assert "2ГИС: счётчик 1, собрано 1, полный, собран 2026-12-02T05:50:00" in sbor_novyh.stroka_itoga(a)


def _udalennyj_v_baze(okruzhenie):
    """Отзыв базы с номером площадки r-old, которого в сборе нет."""
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn, conn:
        conn.execute("UPDATE otzyvy SET nomer_otzyva = 'r-old' WHERE tekst = 'старый из разбора'")


def _udalen(okruzhenie):
    return zapros(okruzhenie, "SELECT v.udalen_kogda IS NOT NULL FROM otzyvy o LEFT JOIN otvety v ON v.otzyv_id = o.id "
                              "WHERE o.tekst = 'старый из разбора'")[0][0]


def test_novyj_sbor_udalennye_tolko_pri_polnom(okruzhenie, sbor):
    """Удалённые ищутся по номеру отзыва и помечаются, только если сбор полный (счётчик на странице = собрано)."""
    importer.importirovat_vse()
    _udalennyj_v_baze(okruzhenie)
    nepolnyj = LOG_2GIS_POLNYJ.replace("счётчик 1,", "счётчик 5,")
    sbor.tablicy.update({"2gis": [_odna_stroka_2gis()], "yandex": [], "log_2gis": nepolnyj})
    itogi, _ = sbor_novyh.sobrat(kody=["a"], chat_pohvaly=chat_pohvaly([]))
    assert itogi[0]["udaleno"] == 0 and not _udalen(okruzhenie)
    assert "НЕПОЛНЫЙ (счётчик 5 ≠ собрано в основном разделе 1)" in sbor_novyh.stroka_itoga(itogi[0])
    sbor.tablicy["log_2gis"] = LOG_2GIS_POLNYJ
    itogi, papka = sbor_novyh.sobrat(kody=["a"], chat_pohvaly=chat_pohvaly([]))
    assert itogi[0]["udaleno"] == 1 and _udalen(okruzhenie)
    assert "Удалённые 2ГИС:" in (papka / "itog-otvety.txt").read_text(encoding="utf-8")


def test_bez_razbora_pishet_otvety_bez_cepochki(okruzhenie, sbor):
    """--bez-razbora: цепочка GigaChat не вызывается, новые не импортируются; ответы клиник грузятся в базу."""
    importer.importirovat_vse()
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn, conn:
        data, zvezd = conn.execute("SELECT substr(data, 1, 10), zvezd FROM otzyvy WHERE tekst = 'старый из разбора'").fetchone()
    sbor.tablicy.update({"2gis": [_odna_stroka_2gis()], "yandex": [], "otvety": [
        {"город": "Алматы", "клиника": "Клиника А", "файл": "001-2gis", "автор": "", "дата": data, "звёзд": str(zvezd),
         "текст": "старый из разбора", "ответ": "Спасибо", "ответ_полный": "Спасибо", "дата_ответа": data,
         "есть_ответ": "1", "изменён": "0"}]})
    itogi, _ = sbor_novyh.sobrat(kody=["a"], bez_razbora=True)
    skripty = [v["komanda"][2].replace("\\", "/").rsplit("/", 1)[-1] for v in sbor.vyzovy]
    assert "konvejer_a2_v3.py" not in skripty
    assert (itogi[0]["novyh"], itogi[0]["importirovano"], itogi[0]["otvetov"]) == (1, 0, 1)
    assert zapros(okruzhenie, "SELECT COUNT(*) FROM otzyvy WHERE klinika_id = 1")[0][0] == 1
    assert zapros(okruzhenie, "SELECT pl_tekst FROM otvety v JOIN otzyvy o ON o.id = v.otzyv_id "
                              "WHERE o.tekst = 'старый из разбора'") == [("Спасибо",)]
    assert "без разбора GigaChat" in sbor_novyh.stroka_itoga(itogi[0])


def test_papka_progona_ne_sobiraet_zanovo(okruzhenie, sbor, tmp_path):
    """--papka: клиники, уже собранные в этой папке, заново не собираются (разбор и загрузка - повторяются)."""
    sbor.tablicy.update({"2gis": [_odna_stroka_2gis()], "yandex": []})
    papka = tmp_path / "progon"
    sbor_novyh.sobrat(kody=["a"], bez_gigachat=True, papka=papka)
    sbor.vyzovy.clear()
    itogi, p2 = sbor_novyh.sobrat(kody=["a"], bez_gigachat=True, papka=papka)
    assert p2 == papka
    assert [(v["komanda"][2].replace("\\", "/").rsplit("/", 1)[-1], v["komanda"][3]) for v in sbor.vyzovy] == [
        ("sbor_2gis_perehvat.py", "razbor")]
    assert itogi[0]["stranic"] == 2 and itogi[0]["strok"] == 1


def test_vremya_sbora_iz_zapisi(tmp_path):
    f = tmp_path / "001-2gis-api.jsonl"
    f.write_text('{"sobytie": "klinika", "vremya": "2026-12-02 13:05:07"}\n{"sobytie": "otvet"}\n', encoding="utf-8")
    assert sbor_novyh.vremya_sbora(f) == "2026-12-02T13:05:07"
    assert sbor_novyh.vremya_sbora(tmp_path / "net.jsonl") == ""
    (tmp_path / "pusto.jsonl").write_text('{"sobytie": "klinika"}\n', encoding="utf-8")
    assert sbor_novyh.vremya_sbora(tmp_path / "pusto.jsonl") == ""


def test_vyvod_podprocessa_v_utf8_pri_I(tmp_path):
    """С -I PYTHONIOENCODING не действует: лог разбора 2ГИС был бы в cp1251 и строка «счётчик /
    собрано» не читалась бы (сбор 2ГИС всегда «неполный»). С PY_FLAGI вывод - UTF-8."""
    import sys
    log = tmp_path / "log.txt"
    kod, _ = sbor_novyh._zapusk([sys.executable, *sbor_novyh.PY_FLAGI, "-c", "print('001-2gis Клиника: счётчик 1')"], log)
    assert kod == 0 and "001-2gis Клиника: счётчик 1" in log.read_text(encoding="utf-8")


# --- клиника с клиниками-источниками (демо Test Clinic): поле "istochniki" ---

def _s_istochnikami(okruzhenie, sbor, monkeypatch=None, cherez_okruzhenie=False, s_daty="2026-11-01"):
    """Клинике A - список из двух источников (1: 2ГИС и Яндекс, 2: только 2ГИС); строки таблиц - по источникам."""
    spisok = [{"nazvanie": "Источник 1", "url_2gis": "https://example.test/i1", "url_yandex": "https://example.test/ya-i1",
               "s_daty": s_daty},
              {"nazvanie": "Источник 2", "url_2gis": "https://example.test/i2", "url_yandex": "", "s_daty": s_daty}]
    f = okruzhenie["papka"] / "istochniki.json"
    if s_daty is None:             # даты начала в списке нет
        for ist in spisok:
            del ist["s_daty"]
    f.write_text(json.dumps(spisok, ensure_ascii=False), encoding="utf-8")
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    if cherez_okruzhenie:          # путь из KABINET_DEMO_ISTOCHNIKI сильнее поля
        konfig[0]["istochniki"] = "net/takogo.json"
        monkeypatch.setenv("KABINET_DEMO_ISTOCHNIKI", str(f))
    else:
        konfig[0]["istochniki"] = str(f)
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    sbor.tablicy.update({
        "2gis": [t_stroka("001-2gis", "2026-11-26", 2, "старый из разбора", "Ольга"),       # уже в базе клиники A
                 t_stroka("001-2gis", "2026-12-01", 1, "Долго ждала приёма", "Ерлан"),
                 t_stroka("002-2gis", "2026-11-30", 5, "Отличный врач, всё объяснил", "Мира"),
                 t_stroka("002-2gis", "2026-10-01", 1, "Старше 30 дней", "Пётр"),
                 # тот же текст, что у отзыва клиники A в базе, но другая дата (в демо-наборе даты сдвинуты)
                 t_stroka("002-2gis", "2026-11-28", 2, "Старый из разбора!", "Ольга")],
        "yandex": [t_stroka("001-yandex", "2026-12-01", 4, "Хорошо, но дорого", "Дина")],
    })


def test_istochniki_bez_gigachat(okruzhenie, sbor):
    _s_istochnikami(okruzhenie, sbor)
    importer.importirovat_vse()
    itogi, papka = sbor_novyh.sobrat(kody=["a"], bez_gigachat=True)
    # в списке сбора - источники (не ссылки клиники A), в 1 поток - тем же сборщиком
    assert (papka / "spisok-2gis.csv").read_text(encoding="utf-8").splitlines() == [
        ";Источник 1;2gis;https://example.test/i1", ";Источник 2;2gis;https://example.test/i2"]
    assert (papka / "spisok-yandex.csv").read_text(encoding="utf-8").splitlines() == [
        ";Источник 1;yandex;https://example.test/ya-i1"]
    po_kodu = {i["kod"]: i for i in itogi}
    assert list(po_kodu) == ["a-i1", "a-i2", "a"]
    assert po_kodu["a-i1"]["nazvanie"] == "Источник 1 -> Клиника А"
    # новые - по базе клиники A: «старый из разбора» уже там, «Старше 30 дней» - не новый
    assert (po_kodu["a-i1"]["novyh"], po_kodu["a-i2"]["novyh"], po_kodu["a"]["novyh"]) == (2, 1, 3)
    assert (po_kodu["a"]["stranic"], po_kodu["a"]["strok"]) == (3, 6)
    # повтор текста из базы с другой датой - не новый; раньше даты начала - нет
    assert (po_kodu["a"]["do_daty"], po_kodu["a"]["dublej"]) == (0, 1)
    # строки для цепочки - с городом и названием клиники A
    assert {(r["город"], r["клиника"]) for r in sbor_novyh.chitat_tablicu(papka / "novye-a-i2-2gis.csv")} == {
        ("Алматы", "Клиника А")}
    assert zapros(okruzhenie, "SELECT COUNT(*) FROM otzyvy WHERE klinika_id = 1")[0][0] == 1


def test_istochniki_novye_v_bazu_kliniki(okruzhenie, sbor):
    _s_istochnikami(okruzhenie, sbor)
    importer.importirovat_vse()
    itogi, _ = sbor_novyh.sobrat(kody=["a"], chat_pohvaly=chat_pohvaly([]))
    cepochki = [v for v in sbor.vyzovy if v["komanda"][2].endswith("konvejer_a2_v3.py")]
    # по цепочке на источник и площадку; файл - на клинику A (его читает импорт), хвост i<N> - номер источника
    assert [v["komanda"][-1] for v in cepochki] == [
        "novye-a-20261202-0600-i1", "novye-a-20261202-0600-i1-yandex", "novye-a-20261202-0600-i2"]
    assert all(v["komanda"][4:6] == ["Алматы", "Клиника А"] for v in cepochki)
    # штат для обезличивания - из отзывов своего источника: таблица «все отзывы» у каждого своя
    assert cepochki[0]["komanda"][3] != cepochki[2]["komanda"][3]
    a = next(i for i in itogi if i["kod"] == "a")
    assert (a["novyh"], a["razobrano"], a["importirovano"], a["oshibki"]) == (3, 3, 3, [])
    assert dict(zapros(okruzhenie, "SELECT tekst, ploshchadka FROM otzyvy WHERE klinika_id = 1 AND data >= '2026-11-30'")) == {
        "Долго ждала приёма": "2ГИС", "Отличный врач, всё объяснил": "2ГИС", "Хорошо, но дорого": "Яндекс"}
    # клиник-источников в базе нет
    assert [r[0] for r in zapros(okruzhenie, "SELECT kod FROM kliniki ORDER BY kod")] == ["a", "b"]
    # второй прогон: всё уже в базе клиники A
    itogi2, _ = sbor_novyh.sobrat(kody=["a"], chat_pohvaly=chat_pohvaly([]))
    assert next(i for i in itogi2 if i["kod"] == "a")["novyh"] == 0


def test_istochniki_put_iz_okruzheniya(okruzhenie, sbor, monkeypatch):
    _s_istochnikami(okruzhenie, sbor, monkeypatch, cherez_okruzhenie=True)
    itogi, _ = sbor_novyh.sobrat(kody=["a"], bez_gigachat=True)
    assert [i["kod"] for i in itogi] == ["a-i1", "a-i2", "a"]


def test_istochniki_net_fajla(okruzhenie, sbor):
    konfig = json.loads(okruzhenie["kliniki"].read_text(encoding="utf-8"))
    konfig[0]["istochniki"] = str(okruzhenie["papka"] / "net-fajla.json")
    okruzhenie["kliniki"].write_text(json.dumps(konfig, ensure_ascii=False), encoding="utf-8")
    itogi, _ = sbor_novyh.sobrat(kody=["a"], bez_gigachat=True)
    assert [i["kod"] for i in itogi] == ["a"]
    assert itogi[0]["oshibki"] == ["список клиник-источников net-fajla.json: FileNotFoundError"]
    assert sbor.vyzovy == []          # своих ссылок клиники A не собираем


def test_import_hvost_istochnika_v_imeni(okruzhenie):
    papka = okruzhenie["papka"] / "cep3"
    istochnik_a(okruzhenie, papka)
    napisat(papka / "konvejer3-novye-a-20261202-0600-i2.jsonl", [zapis("2026-12-01", 1, "источник 2, 2ГИС")])
    napisat(papka / "konvejer3-novye-a-20261202-0600-i2-yandex.jsonl", [zapis("2026-12-01", 2, "источник 2, Яндекс")])
    a = next(i for i in importer.importirovat_vse() if i["kod"] == "a")
    assert a["dobavleno"] == 3
    assert dict(zapros(okruzhenie, "SELECT tekst, ploshchadka FROM otzyvy WHERE klinika_id = 1 AND data = '2026-12-01'")) == {
        "источник 2, 2ГИС": "2ГИС", "источник 2, Яндекс": "Яндекс"}


def test_istochniki_tolko_s_daty_nachala(okruzhenie, sbor):
    """В демо - только отзывы источника с даты начала; отброшенные - в итоге."""
    _s_istochnikami(okruzhenie, sbor, s_daty="2026-12-01")
    importer.importirovat_vse()
    itogi, papka = sbor_novyh.sobrat(kody=["a"], bez_gigachat=True)
    po_kodu = {i["kod"]: i for i in itogi}
    # «Отличный врач» (30.11) и повтор текста (28.11) - раньше даты начала; 01.12 - два отзыва источника 1
    assert (po_kodu["a-i2"]["novyh"], po_kodu["a-i2"]["do_daty"]) == (0, 2)
    assert (po_kodu["a"]["novyh"], po_kodu["a"]["do_daty"], po_kodu["a"]["dublej"]) == (2, 2, 0)
    assert "раньше даты начала 2, повторов текста 0" in (papka / "itog.txt").read_text(encoding="utf-8")


def test_istochniki_bez_daty_s_pervogo_zapuska(okruzhenie, sbor):
    """Нет даты начала - день первого полного запуска: проверка её не пишет, полный сбор вписывает в файл."""
    _s_istochnikami(okruzhenie, sbor, s_daty=None)
    f = okruzhenie["papka"] / "istochniki.json"
    importer.importirovat_vse()
    itogi, _ = sbor_novyh.sobrat(kody=["a"], bez_gigachat=True)
    assert next(i for i in itogi if i["kod"] == "a")["novyh"] == 0          # сегодня (02.12) новых нет
    assert all("s_daty" not in ist for ist in json.loads(f.read_text(encoding="utf-8")))
    sbor_novyh.sobrat(kody=["a"], chat_pohvaly=chat_pohvaly([]))
    assert [ist["s_daty"] for ist in json.loads(f.read_text(encoding="utf-8"))] == ["2026-12-02", "2026-12-02"]
    assert zapros(okruzhenie, "SELECT COUNT(*) FROM otzyvy WHERE klinika_id = 1")[0][0] == 1


def test_obychnaya_klinika_bez_daty_nachala(okruzhenie, sbor):
    """Обычная клиника - отбор как раньше (30 дней), полей источника в итоге нет."""
    importer.importirovat_vse()
    itogi, _ = sbor_novyh.sobrat(kody=["a"], bez_gigachat=True)
    assert itogi[0]["novyh"] == 2 and "do_daty" not in itogi[0]
