"""Изменённый автором отзыв разбирается заново целиком (хороший/плохой, тема,
«опасный?», «ушёл?», черновик); хозяин задачи не меняется; новая версия опасная - копия управляющему; пока разбора нет -
состояние «ИИ не обработал» (как у отзыва без разбора); демо-отзывы GigaChat не вызывают. GigaChat в тестах не
вызывается: запись цепочки пишется файлом (как её пишет konvejer_a2_v3.py)."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest

from conftest import PAROL_ADMIN, dobavit_zadachu, vojti
from kabinet import importer, izmeneniya, kopiya, obshchee

SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)
HOROSHIJ = "Всё отлично, врач внимательный, спасибо за лечение"
PLOHOJ = "Врач нагрубил, лечение не помогло, больше не приду"


@pytest.fixture(autouse=True)
def vremya(monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)


def baza_s_importom(okruzhenie):
    importer.importirovat_vse()          # клиники из конфига (и отзывы файла разбора клиники А)
    return okruzhenie["baza"]


def stroka(baza, oid, sql_polya, tablica="razbor"):
    with closing(sqlite3.connect(str(baza))) as conn:
        conn.row_factory = sqlite3.Row
        return dict(conn.execute(f"SELECT {sql_polya} FROM {tablica} WHERE {'id' if tablica == 'otzyvy' else 'otzyv_id'} = ?",
                                 (oid,)).fetchone())                                     # имена - константы теста


def izmenit(baza, oid, zvezd, tekst, data="2026-12-09"):
    with obshchee.soedinenie(baza) as conn:
        return izmeneniya.primenit_izmenenie(conn, oid, zvezd, tekst, data, "otvety")


def zapis_cepochki(data, zvezd, tekst, **dop):
    z = {"data": data, "zvezd": str(zvezd), "tekst": tekst, "razbor": {"otsenka_po_tekstu": zvezd}, "pometki": [],
         "put": "плохой", "komu": "координатор", "srok": "до конца следующего дня", "temy": [], "opasnyj": [],
         "ushel": False, "otvet": "Новый черновик", "chernovik": "Новый черновик"}
    z.update(dop)
    return z


def pererazobrat(baza, tmp_path, zapisi, ploshchadka="2ГИС", imya="konvejer3-pererazbor-a-20261210-1200.jsonl"):
    f = tmp_path / imya
    f.write_text("".join(json.dumps(z, ensure_ascii=False) + "\n" for z in zapisi), encoding="utf-8")
    with obshchee.soedinenie(baza) as conn:
        klinika = conn.execute("SELECT * FROM kliniki WHERE kod = 'a'").fetchone()
        return importer.importirovat_pererazbor(conn, klinika, f, ploshchadka)


def zadacha(baza, oid):
    return stroka(baza, oid, "komu, status, srok, srok_polnyj, staryj", "zadachi")


def test_01_horoshij_stal_plohim_tema_i_put_novye_hozyain_tot_zhe(okruzhenie, tmp_path):
    baza = baza_s_importom(okruzhenie)
    oid = dobavit_zadachu(baza, data="2026-12-08", zvezd=5, tekst=HOROSHIJ, put="хороший", temy='["vnimanie"]',
                          temy_nazvaniya='["Внимание"]', otvet="Спасибо за тёплый отзыв", komu="administrator")
    assert izmenit(baza, oid, 1, PLOHOJ) == "izmenen"                 # до ответа клиники: задача как была
    zhdet = stroka(baza, oid, "put, temy, temy_nazvaniya, ne_razobran, pererazbor")
    assert zhdet == {"put": "", "temy": "[]", "temy_nazvaniya": "[]", "ne_razobran": 1, "pererazbor": 1}
    assert stroka(baza, oid, "otvet", "otvety") == {"otvet": ""}        # черновик к прежней версии не показывается
    do = zadacha(baza, oid)
    itog = pererazobrat(baza, tmp_path, [zapis_cepochki("2026-12-08", 1, PLOHOJ, temy=["grubost"])])
    assert itog == {"primeneno": 1, "ne_najdeno": 0, "nepolnyh": 0}
    r = stroka(baza, oid, "put, temy, ne_razobran, pererazbor, kopiya_upr")
    assert (r["put"], json.loads(r["temy"]), r["ne_razobran"], r["pererazbor"]) == ("плохой", ["grubost"], 0, 2)
    assert stroka(baza, oid, "otvet", "otvety") == {"otvet": "Новый черновик"}
    # грубость у нового отзыва делает хозяином управляющего; у изменённого хозяин не меняется - и после импорта
    assert zadacha(baza, oid) == do and do["komu"] == "administrator"
    importer.importirovat_vse()
    assert zadacha(baza, oid)["komu"] == "administrator"
    assert stroka(baza, oid, "COUNT(*) AS n", "otzyvy")["n"] == 1         # новый отзыв не заведён


def test_02_plohoj_stal_horoshim(okruzhenie, tmp_path):
    baza = baza_s_importom(okruzhenie)
    oid = dobavit_zadachu(baza, data="2026-12-08", zvezd=1, tekst=PLOHOJ, put="плохой", temy='["grubost"]',
                          kopiya_upr='["grubost"]', komu="upravlyayushchij", ushel=1)
    izmenit(baza, oid, 5, HOROSHIJ)
    pererazobrat(baza, tmp_path, [zapis_cepochki("2026-12-08", 5, HOROSHIJ, put="хороший", temy=[], ushel=False)])
    r = stroka(baza, oid, "put, ushel, kopiya_upr, temy_pohvaly, pererazbor")
    assert (r["put"], r["ushel"], json.loads(r["kopiya_upr"]), r["temy_pohvaly"], r["pererazbor"]) == ("хороший", 0, [], None, 2)
    importer.importirovat_vse()
    assert zadacha(baza, oid)["komu"] == "upravlyayushchij"            # задача остаётся у того, кто её ведёт


def test_03_stal_opasnym_kopiya_upravlyayushchemu(okruzhenie, tmp_path):
    baza = baza_s_importom(okruzhenie)
    oid = dobavit_zadachu(baza, data="2026-12-08", zvezd=4, tekst=HOROSHIJ, put="хороший", kopiya_upr="[]")
    izmenit(baza, oid, 1, "После лечения началось воспаление, лицо опухло")
    pererazobrat(baza, tmp_path, [zapis_cepochki("2026-12-08", 1, "После лечения началось воспаление, лицо опухло",
                                                 opasnyj=["vred"], komu="координатор")])
    kody = kopiya.iz_kolonki(stroka(baza, oid, "kopiya_upr")["kopiya_upr"])
    assert "opasnyj" in kody and kopiya.podpisi(kody) == ["опасный"]
    assert zadacha(baza, oid)["komu"] == "administrator"


def test_04_napisal_snova_ne_teryaetsya_pri_pererazbore(okruzhenie, tmp_path):
    baza = baza_s_importom(okruzhenie)
    oid = dobavit_zadachu(baza, data="2026-12-08", zvezd=2, tekst=PLOHOJ, kopiya_upr='["grubost", "napisal_snova"]')
    izmenit(baza, oid, 1, PLOHOJ + ", ещё и деньги не вернули")
    assert kopiya.iz_kolonki(stroka(baza, oid, "kopiya_upr")["kopiya_upr"]) == ["napisal_snova"]
    pererazobrat(baza, tmp_path, [zapis_cepochki("2026-12-08", 1, PLOHOJ + ", ещё и деньги не вернули", temy=["grubost"])])
    assert kopiya.iz_kolonki(stroka(baza, oid, "kopiya_upr")["kopiya_upr"]) == ["grubost", "napisal_snova"]


def test_05_zhdet_razbora_na_ekrane_ii_ne_obrabotal_bez_staroj_temy(okruzhenie, klient):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, data="2026-12-08", zvezd=5, tekst=HOROSHIJ, put="хороший", temy='["vnimanie"]',
                          temy_nazvaniya='["Внимательный персонал"]', otvet="Спасибо за тёплый отзыв")
    vojti(klient, 1, "администратор", PAROL_ADMIN)
    assert "Внимательный персонал" in klient.get(f"/otzyv/{oid}").text
    izmenit(baza, oid, 1, PLOHOJ)
    karta = klient.get(f"/otzyv/{oid}").text
    assert "ИИ не обработал" in karta
    assert "Внимательный персонал" not in karta and "Спасибо за тёплый отзыв" not in karta
    assert "pererazbor" not in karta and "GigaChat" not in karta.split("<main")[1].split("model-razbora")[0]
    spisok = klient.get("/spisok").text
    assert "ИИ не обработал" in spisok and "Внимательный персонал" not in spisok


def test_06_povtornyj_import_ne_vozvrashchaet_razbor_prezhnej_versii(okruzhenie):
    """Запись цепочки в файле разбора клиники - про прежнюю версию; «ждёт разбора» ею не заменяется (как «не разобран»)."""
    baza = baza_s_importom(okruzhenie)
    with closing(sqlite3.connect(str(baza))) as conn:
        oid, data = conn.execute("SELECT id, data FROM otzyvy WHERE klinika_id = 1 AND tekst LIKE 'Ждали приём%'").fetchone()
    izmenit(baza, oid, 5, HOROSHIJ)
    importer.importirovat_vse()
    assert stroka(baza, oid, "put, ne_razobran, pererazbor") == {"put": "", "ne_razobran": 1, "pererazbor": 1}
    assert [r["id"] for r in _zhdut(baza)] == [oid]


def _zhdut(baza):
    with obshchee.soedinenie(baza) as conn:
        return izmeneniya.zhdut_razbora(conn, 1)


def test_07_demo_ne_razbiraetsya_zanovo(okruzhenie, tmp_path):
    baza = baza_s_importom(okruzhenie)
    oid = dobavit_zadachu(baza, data="2026-12-08", zvezd=5, tekst=HOROSHIJ, put="хороший", temy='["vnimanie"]', demo=1,
                          otvet="Спасибо")
    izmenit(baza, oid, 1, PLOHOJ)
    assert stroka(baza, oid, "put, temy, ne_razobran, pererazbor") == {
        "put": "хороший", "temy": '["vnimanie"]', "ne_razobran": 0, "pererazbor": None}
    assert stroka(baza, oid, "otvet", "otvety") == {"otvet": "Спасибо"}
    assert _zhdut(baza) == []
    # запись цепочки к демо-отзыву не применяется (он не ждёт разбора)
    assert pererazobrat(baza, tmp_path, [zapis_cepochki("2026-12-08", 1, PLOHOJ)])["ne_najdeno"] == 1


def test_08_sopostavlenie_po_tekstu_pri_odinakovyh_date_i_zvezdah(okruzhenie, tmp_path):
    baza = baza_s_importom(okruzhenie)
    a = dobavit_zadachu(baza, data="2026-12-08", zvezd=5, tekst="Хорошо", put="хороший")
    b = dobavit_zadachu(baza, data="2026-12-08", zvezd=5, tekst="Нормально", put="хороший")
    izmenit(baza, a, 2, "Долго ждали, администратор не извинилась")
    izmenit(baza, b, 2, "Цены выросли, никто не предупредил заранее")
    itog = pererazobrat(baza, tmp_path, [zapis_cepochki("2026-12-08", 2, "Цены выросли, никто не предупредил заранее",
                                                        temy=["dorogo"])])
    assert itog["primeneno"] == 1
    assert json.loads(stroka(baza, b, "temy")["temy"]) == ["dorogo"] and stroka(baza, a, "pererazbor")["pererazbor"] == 1


# ---------- свой сбор: изменённый отзыв идёт той же цепочкой, что и новые (subprocess подменён, GigaChat не вызывается) ----

from test_sbor_novyh import chat_pohvaly, sbor, t_stroka  # noqa: E402,F401  (фикстура и помощники того же набора)
from kabinet import sbor_novyh  # noqa: E402


def test_09_sbor_razbiraet_izmenennyj_toj_zhe_cepochkoj(okruzhenie, sbor):
    importer.importirovat_vse()
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn, conn:
        conn.execute("UPDATE otzyvy SET avtor = 'Ольга', avtor_id = 'o-1' WHERE tekst = 'старый из разбора'")
        oid, komu_do = conn.execute("SELECT o.id, z.komu FROM otzyvy o JOIN zadachi z ON z.otzyv_id = o.id "
                                    "WHERE o.tekst = 'старый из разбора'").fetchone()
    novyj = "Переписала: стало хуже, врач нагрубил"
    sbor.tablicy["2gis"] = [{**t_stroka("001-2gis", "2026-12-01", 1, novyj, "Ольга"), "изменён": "1", "id_avtora": "o-1"}]
    sbor.tablicy["otvety"] = [
        {"город": "Алматы", "клиника": "Клиника А", "файл": "001-2gis", "автор": "Ольга", "дата": "2026-12-01", "звёзд": "1",
         "текст": novyj, "ответ": "", "ответ_полный": "", "дата_ответа": "", "есть_ответ": "0", "изменён": "1",
         "изменён_дата": "2026-12-01", "avtor_id": "o-1"}]
    sbor.tablicy["yandex"] = []
    itogi, papka = sbor_novyh.sobrat(kody=["a"], chat_pohvaly=chat_pohvaly([]))
    a = itogi[0]
    assert (a["izmeneno"], a["pererazobrano"], a["oshibki"]) == (1, 1, [])
    cepochki = [v for v in sbor.vyzovy if v["komanda"][2].endswith("konvejer_a2_v3.py")]
    assert [v["komanda"][-1] for v in cepochki] == ["pererazbor-a-20261202-0600"]          # новых нет - только изменённый
    v = cepochki[0]
    assert v["env"]["GIGA_MODEL"] == "GigaChat-3-Ultra" and "OTBOR_DEMO" not in v["env"]
    assert v["env"]["PEREZAPUSK"] == str(papka / "pererazbor-a-2gis.csv")
    r = stroka(okruzhenie["baza"], oid, "put, ne_razobran, pererazbor")
    assert r == {"put": "плохой", "ne_razobran": 0, "pererazbor": 2}
    assert stroka(okruzhenie["baza"], oid, "otvet", "otvety") == {"otvet": "Черновик"}
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn:
        assert conn.execute("SELECT COUNT(*) FROM otzyvy WHERE klinika_id = 1").fetchone()[0] == 1     # новый не заведён
        assert conn.execute("SELECT komu FROM zadachi WHERE otzyv_id = ?", (oid,)).fetchone()[0] == komu_do
    assert "изменённых разобрано заново 1" in (papka / "itog.txt").read_text(encoding="utf-8")
    # следующий сбор: разбирать уже нечего
    sbor.vyzovy.clear()
    itogi2, _ = sbor_novyh.sobrat(kody=["a"], chat_pohvaly=chat_pohvaly([]))
    assert itogi2[0]["pererazobrano"] == 0
    assert not [v for v in sbor.vyzovy if v["komanda"][2].endswith("konvejer_a2_v3.py")]


def test_10_bez_razbora_izmenennyj_zhdet(okruzhenie, sbor):
    importer.importirovat_vse()
    with closing(sqlite3.connect(str(okruzhenie["baza"]))) as conn, conn:
        conn.execute("UPDATE otzyvy SET avtor = 'Ольга', avtor_id = 'o-1' WHERE tekst = 'старый из разбора'")
    sbor.tablicy["2gis"] = [{**t_stroka("001-2gis", "2026-12-01", 1, "Стало хуже", "Ольга"), "изменён": "1", "id_avtora": "o-1"}]
    sbor.tablicy["otvety"] = [
        {"город": "Алматы", "клиника": "Клиника А", "файл": "001-2gis", "автор": "Ольга", "дата": "2026-12-01", "звёзд": "1",
         "текст": "Стало хуже", "ответ": "", "ответ_полный": "", "дата_ответа": "", "есть_ответ": "0", "изменён": "1",
         "изменён_дата": "2026-12-01", "avtor_id": "o-1"}]
    sbor.tablicy["yandex"] = []
    sbor_novyh.sobrat(kody=["a"], bez_razbora=True)
    assert not [v for v in sbor.vyzovy if v["komanda"][2].endswith("konvejer_a2_v3.py")]
    assert len(_zhdut(okruzhenie["baza"])) == 1
