"""План 02-03, задача 3: «Работа администратора», просрочки, мерила и CLI сверки чисел с базой."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_UPRAV, vojti
from ekran_upr import razdel, schet, stroki_ids
from kabinet import importer, nastrojki, obshchee, sroki, svodka
from svodka_pomoshch import SEGODNYA_TEKST, SEJCHAS, novaya_baza, otzyv, soedinenie


def vidimyj_tekst(t: str) -> str:
    """Видимый текст страницы одной строкой: теги - пробелы, пробелы схлопнуты (для плиток «Обзора за период»)."""
    import html
    import re
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t)))

SEGODNYA = datetime.fromisoformat(SEGODNYA_TEKST).date()      # 2026-12-10, «сейчас» - 12:00 того же дня
DALEKO = datetime(2028, 3, 10, 12, 0, tzinfo=obshchee.TZ)
Z = "T23:59:59+05:00"
REAL_PAPKA = nastrojki.KOREN / "cepochka" / "tablicy"     # таблица тем цепочки модуля
SEJCHAS_REAL = datetime(2026, 12, 2, 12, 0, tzinfo=obshchee.TZ)


@pytest.fixture(autouse=True)
def vremya(monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS)


@pytest.fixture
def bd(tmp_path):
    return novaya_baza(tmp_path)


def za(baza, kod="mesyac", klinika=1):
    with soedinenie(baza) as conn:
        return svodka.za_period(conn, klinika, kod, SEGODNYA)


def novaya(bd, data, srok_den=None, **polya):
    """Новая задача администратора со сроком «до конца srok_den» (YYYY-MM-DD)."""
    if srok_den:
        polya["srok"] = srok_den + Z
    return otzyv(bd, data, **polya)


def staraya(bd, data, **polya):
    return otzyv(bd, data, staryj=1, novyj=0, **polya)


def test_01_otvecheno_v_srok_primer_plana(bd):
    novaya(bd, "2026-12-08", "2026-12-09", status="otvechena", opublikovano_kogda="2026-12-09T10:00:00+05:00", zakryto="2026-12-09T10:00:00+05:00")  # в срок
    novaya(bd, "2026-12-07", "2026-12-08", status="otvechena", opublikovano_kogda="2026-12-09T09:00:00+05:00", zakryto="2026-12-09T09:00:00+05:00")  # после срока
    novaya(bd, "2026-12-07", "2026-12-08")                                                   # открыта, срок прошёл
    novaya(bd, "2026-12-09", "2026-12-10")                                                   # открыта, срок впереди - в зачёт не идёт
    novaya(bd, "2026-12-07", "2026-12-08", status="peredana", peredal="администратор")      # передана - решение у управляющего
    staraya(bd, "2026-12-07", status="otvechena", opublikovano_kogda="2026-12-08T10:00:00+05:00")    # старая: срока нет
    novaya(bd, "2026-12-08", "2026-12-09", klinika_id=2, status="otvechena", opublikovano_kogda="2026-12-09T10:00:00+05:00")   # чужая клиника
    novaya(bd, "2026-12-07", "2026-12-08", komu="upravlyayushchij")                         # задача управляющего
    r = za(bd)
    assert r["rabota"]["v_srok"] == {"x": 1, "y": 3, "procent": 33, "tekst": "1 из 3 (33%)"}


def test_02_dva_etapa_korotkij_i_polnyj(bd):
    def para(data, polnyj_den, **polya):
        return otzyv(bd, data, srok=("2026-12-08" if data == "2026-12-07" else "2026-12-06") + Z,
                     srok_polnyj=polnyj_den + Z, **polya)

    para("2026-12-07", "2026-12-10", status="otvechena", korotkij_opublikovan_kogda="2026-12-08T10:00:00+05:00",
         opublikovano_kogda="2026-12-10T09:00:00+05:00")                                     # оба этапа в срок
    para("2026-12-07", "2026-12-10", status="otvechena", korotkij_opublikovan_kogda="2026-12-09T10:00:00+05:00",
         opublikovano_kogda="2026-12-10T09:00:00+05:00")                                     # короткий опоздал
    para("2026-12-07", "2026-12-10", status="otvechena", korotkij_opublikovan_kogda="2026-12-08T10:00:00+05:00",
         opublikovano_kogda="2026-12-11T09:00:00+05:00")                                     # полный опоздал
    para("2026-12-07", "2026-12-10", status="korotkij_opublikovan", korotkij_opublikovan_kogda="2026-12-08T10:00:00+05:00")   # полный ещё впереди
    para("2026-12-05", "2026-12-08", status="korotkij_opublikovan", korotkij_opublikovan_kogda="2026-12-06T10:00:00+05:00")   # полный срок прошёл
    para("2026-12-07", "2026-12-10")                                                         # короткий этап пропущен, срок короткого прошёл
    para("2026-12-07", "2026-12-10", status="otvechena", opublikovano_kogda="2026-12-08T10:00:00+05:00")       # закрыто одним ответом в срок
    r = za(bd)
    assert r["rabota"]["v_srok"]["tekst"] == "2 из 6 (33%)"
    # просрочено сейчас: полный срок прошёл; короткий пропущен; «короткий опубликован» с полным в будущем - не просрочена
    assert r["rabota"]["prosrocheno_seychas"] == 2 and len(r["prosrocheno"]) == 2


def test_03_prosrocheno_spisok_i_granicy(bd):
    pozdno = novaya(bd, "2026-12-07", "2026-12-08", tekst="Позже всех")
    davno = novaya(bd, "2026-11-01", "2026-11-02", tekst="Давняя просрочка")          # вне месяца - «сейчас» от периода не зависит
    novaya(bd, "2026-12-09", "2026-12-10")                                             # срок сегодня до 23:59 - ещё не просрочена
    staraya(bd, "2026-05-01", srok="2026-05-02" + Z)                                   # старые срока не имеют: даже при мусоре в srok
    novaya(bd, "2026-12-07", "2026-12-08", status="otvechena", opublikovano_kogda="2026-12-08T10:00:00+05:00")
    novaya(bd, "2026-12-07", "2026-12-08", klinika_id=2)
    novaya(bd, "2026-12-07", "2026-12-08", komu="upravlyayushchij")
    otzyv(bd, "2026-12-07")                                                            # без срока
    for kod in ("mesyac", "god"):
        r = za(bd, kod)
        assert r["rabota"]["prosrocheno_seychas"] == 2
        assert [s["otzyv_id"] for s in r["prosrocheno"]] == [davno, pozdno]            # от самого давнего срока
    s = za(bd)["prosrocheno"][1]
    assert s["srok_byl"] == "Просрочено с 09.12" and s["data"] == "07.12.2026" and s["zvezdy"] == "★★" and "Позже всех" in s["nachalo"]


def test_04_starye_ostalos_okna_i_peredannye(bd):
    staraya(bd, "2026-03-01")                                                 # плохой, в окне 12 месяцев
    staraya(bd, "2025-12-10")                                                 # плохой, ровно начало окна
    staraya(bd, "2025-11-01")                                                 # плохой, вне окна
    # окно хороших - тоже 12 месяцев (было 3)
    staraya(bd, "2026-10-01", put="хороший")                                  # хороший, в окне
    staraya(bd, "2026-06-01", put="хороший")                                  # хороший, 6 месяцев - теперь в окне
    staraya(bd, "2025-12-10", put="хороший")                                  # хороший, ровно начало окна 12 месяцев
    staraya(bd, "2025-11-01", put="хороший")                                  # хороший, вне окна 12 месяцев
    staraya(bd, "2026-03-02", peredal="управляющий")                          # передан управляющим - не хвост
    staraya(bd, "2026-03-03", status="otvechena", zakryto="2026-01-01T10:00:00+05:00")      # уже разобран
    staraya(bd, "2026-03-04", status="korotkij_opublikovan")                  # ещё открыт
    staraya(bd, "2026-03-05", komu="upravlyayushchij")                        # опасный: не работа администратора
    staraya(bd, "2026-03-06", klinika_id=2)
    novaya(bd, "2026-12-08", "2026-12-09")                                    # новая - не хвост
    assert za(bd)["rabota"]["staryh_ostalos"] == 6               # плохих 2 + хороших 3 + короткий опубликован 1


def test_05_razobrano_za_nedelyu(bd):
    staraya(bd, "2026-03-01", status="otvechena", zakryto="2026-12-09T10:00:00+05:00")      # вчера
    staraya(bd, "2026-03-01", status="otvechena", zakryto="2026-12-03T12:00:00+05:00")      # ровно неделю назад - входит
    staraya(bd, "2026-03-01", status="otvechena", zakryto="2026-12-03T11:59:00+05:00")      # на минуту раньше
    staraya(bd, "2026-03-01")                                                               # открыта
    novaya(bd, "2026-12-08", "2026-12-09", status="otvechena", zakryto="2026-12-09T10:00:00+05:00", opublikovano_kogda="2026-12-09T10:00:00+05:00")  # новая
    staraya(bd, "2026-03-01", status="otvechena", zakryto="2026-12-09T10:00:00+05:00", klinika_id=2)
    assert za(bd)["rabota"]["razobrano_za_nedelyu"] == 2


def test_06_skorost_i_mediana(bd):
    novaya(bd, "2026-12-08", "2026-12-09", status="otvechena", sozdano="2026-12-08T08:00:00+05:00",
           opublikovano_kogda="2026-12-09T10:00:00+05:00", zakryto="2026-12-09T10:00:00+05:00")       # плохой в срок, 26 ч
    novaya(bd, "2026-12-08", "2026-12-09", status="otvechena", sozdano="2026-12-08T08:00:00+05:00",
           opublikovano_kogda="2026-12-10T08:00:00+05:00", zakryto="2026-12-10T08:00:00+05:00")       # плохой поздно, 48 ч
    novaya(bd, "2026-12-08", "2026-12-09", put="хороший", status="otvechena", sozdano="2026-12-08T09:00:00+05:00",
           opublikovano_kogda="2026-12-09T09:00:00+05:00", zakryto="2026-12-09T09:00:00+05:00")       # хороший в срок, 24 ч
    novaya(bd, "2026-12-08", "2026-12-09")                                                           # открыта, срок (до 23:59 9-го) прошёл
    m = za(bd)["merila"]["skorost"]
    assert (m["x"], m["y"], m["tekst"]) == (1, 3, "1 из 3 (33%)")        # плохие: в срок, поздно, просрочена открытая
    assert m["mediana_chasov"] == 26.0                                  # медиана 24, 26, 48


def test_07_ohvat_plohie_i_horoshie(bd):
    novaya(bd, "2026-12-08", "2026-12-09", status="otvechena")
    novaya(bd, "2026-12-08", "2026-12-09", status="korotkij_opublikovan")
    novaya(bd, "2026-12-08", "2026-12-09")                                            # плохой без ответа
    staraya(bd, "2026-12-08", status="otvechena")                                     # старые в охват тоже входят
    otzyv(bd, "2026-12-08", put="хороший", status="otvechena")
    otzyv(bd, "2026-12-08", put="хороший")
    otzyv(bd, "2026-12-08", put="не про нас", status="otvechena")                     # не считаются
    otzyv(bd, "2026-12-08", put="не жалоба", status="otvechena")
    otzyv(bd, "2026-12-08", status="otvechena", klinika_id=2)
    o = za(bd)["merila"]["ohvat"]
    assert o["plohie"]["tekst"] == "3 из 4 (75%)" and o["horoshie"]["tekst"] == "1 из 2 (50%)"


def test_08_opasnye_bez_vnimaniya(bd):
    otzyv(bd, "2026-12-08", komu="upravlyayushchij")                                   # новый, больше суток
    otzyv(bd, "2026-12-09", komu="upravlyayushchij")                                   # новый, срок суток до конца 10-го
    otzyv(bd, "2026-12-10", komu="upravlyayushchij", status="korotkij_opublikovan")
    staraya(bd, "2026-05-01", komu="upravlyayushchij")                                 # старый: только в «N»
    staraya(bd, "2025-12-09", komu="upravlyayushchij")                                 # вне 12 месяцев
    otzyv(bd, "2026-12-01", komu="upravlyayushchij", status="otvechena")               # закрыт
    otzyv(bd, "2026-12-08", komu="upravlyayushchij", klinika_id=2)
    m = za(bd, "mesyac")["merila"]["opasnye_bez_vnimaniya"]
    assert m == {"n": 4, "k": 1}
    assert za(bd, "god")["merila"]["opasnye_bez_vnimaniya"] == m                       # от периода не зависит


def test_09_net_dannyh_vmesto_nulya(bd):
    r = za(bd)
    assert r["rabota"]["v_srok"]["tekst"] == "нет данных за период" and r["rabota"]["v_srok"]["procent"] is None
    m = r["merila"]
    assert m["skorost"]["tekst"] == "нет данных за период" and m["skorost"]["mediana_chasov"] is None
    assert m["ohvat"]["plohie"]["tekst"] == m["ohvat"]["horoshie"]["tekst"] == "нет данных за период"
    assert (r["rabota"]["prosrocheno_seychas"], r["rabota"]["staryh_ostalos"], r["rabota"]["razobrano_za_nedelyu"]) == (0, 0, 0)
    assert m["opasnye_bez_vnimaniya"] == {"n": 0, "k": 0}


def test_10_chuzhaya_klinika_ne_menyaet_ni_odnogo_chisla(bd):
    def nabor(klinika):
        novaya(bd, "2026-12-08", "2026-12-09", klinika_id=klinika, status="otvechena", opublikovano_kogda="2026-12-09T10:00:00+05:00", sozdano="2026-12-08T08:00:00+05:00")
        novaya(bd, "2026-12-07", "2026-12-08", klinika_id=klinika)
        staraya(bd, "2026-03-01", klinika_id=klinika)
        staraya(bd, "2026-03-01", klinika_id=klinika, status="otvechena", zakryto="2026-12-09T10:00:00+05:00")
        otzyv(bd, "2026-12-08", klinika_id=klinika, komu="upravlyayushchij")
    nabor(1)
    do = {k: za(bd, "god")[k] for k in ("rabota", "prosrocheno", "merila", "vsego", "plohih")}
    nabor(2)
    nabor(2)
    assert {k: za(bd, "god")[k] for k in do} == do
    assert za(bd, "god", klinika=2)["rabota"]["prosrocheno_seychas"] == 2


# ---------- экран ----------

@pytest.fixture
def ekran(klient, okruzhenie, monkeypatch):
    monkeypatch.setattr(obshchee, "seychas", lambda: DALEKO)
    assert vojti(klient, 1, "управляющий", PAROL_UPRAV).status_code == 303
    return klient, okruzhenie["baza"]


def test_11_ekran_rabota_i_merila_poryadok_razdelov(ekran):
    klient, baza = ekran
    otzyv(baza, "2028-03-07", srok="2028-03-08" + Z, status="otvechena", opublikovano_kogda="2028-03-08T10:00:00+05:00",
          zakryto="2028-03-08T10:00:00+05:00", sozdano="2028-03-07T08:00:00+05:00")
    prosr = otzyv(baza, "2028-03-08", srok="2028-03-09" + Z, tekst="Просроченный ПРОСР")
    otzyv(baza, "2027-12-01", staryj=1, novyj=0)                                                       # хвост
    otzyv(baza, "2027-12-01", staryj=1, novyj=0, status="otvechena", zakryto="2028-03-08T10:00:00+05:00")   # разобрано
    otzyv(baza, "2028-03-07", komu="upravlyayushchij")
    t = klient.get("/upravlyayushchij").text
    # основа «в срок» и «старые» названы словами
    for s in ("Работа администратора", "Все новые: ответили в срок — 1 из 2 (50%)", "Просрочено сейчас: 1",
              "Просрочено с 10.03", "Просроченный ПРОСР", "Старые отзывы (до подключения) без ответа: 1",
              "Старых отвечено за последние 7 дней: 1", "Обычно отвечают за 26.0 ч"):
        assert s in vidimyj_tekst(t), s                                       # числа - ссылки
    # вместо «Мерила» - плитки простым языком, те же числа
    v = vidimyj_tekst(t)
    # основа плитки - в названии («Плохие: …»); опасные - сейчас, от периода не зависят
    for s in ("Плохие: ответили в срок 1 из 2",
              "Ответили на отзывы все отзывы за период: на плохие 1 из 3 на хорошие: за период нет",
              "Опасные отзывы без ответа 1 сейчас, не зависит от периода; из них ждут больше суток: 1"):
        assert s in v, s
    assert '<div class="plitka plitka-opasnye krasnaya">' in t                 # больше нуля - красным
    for staroe in ("Мерила", "Скорость", "Охват", "Опасные без внимания"):
        assert staroe not in t, staroe
    assert "Разобрано за неделю" not in t and "Ваша работа" not in t     # счётчик убран
    for kod in ("nehvatka", "zhaloby", "vnimanie"):                     # обзор - шапка над списками
        assert t.index(f'id="spisok-{kod}"') > t.index("<h2>Статистика за период</h2>")
    idx = [t.index(x) for x in ("<h2>Статистика за период</h2>", "Работа администратора", 'id="spisok-vnimanie"')]
    assert idx == sorted(idx)
    assert f'href="/otzyv/{prosr}"' in t and klient.get(f"/otzyv/{prosr}").status_code == 200
    # в «Работе администратора» только число, список - часть «Просрочено администратором» в «Требует внимания»
    stat = t[t.index("<h2>Статистика за период</h2>"):t.index('id="spisok-vnimanie"')]
    # число - ссылка на список просроченных (страница /upravlyayushchij/otzyvy?vid=prosrocheno)
    assert "Просрочено сейчас: 1" in vidimyj_tekst(stat) and f'href="/otzyv/{prosr}"' not in stat and "Просрочено с 10.03" not in stat
    assert "vid=prosrocheno" in stat
    chast = razdel(t, "prosrocheno-admin")
    assert schet(t, "prosrocheno-admin") == 1 and stroki_ids(t, "prosrocheno-admin") == [prosr]
    assert "Просрочено с 10.03" in chast and "Просроченный ПРОСР" in chast and "spisok-zagolovok est-krasnye" in chast
    assert "▲" not in t and "▼" not in t and "по сравнению" not in t


def test_12_ekran_net_dannyh_i_ekranirovanie(ekran):
    klient, baza = ekran
    t = klient.get("/upravlyayushchij").text
    # вместо «нет данных за период» - почему считать нечего
    assert ("Все новые: ответили в срок — новых отзывов с ответом или вышедшим сроком за период не было" in t
            and "Просрочено сейчас: 0" in t and "нет данных за период" not in t)
    # пустая часть «Просрочено администратором» не выводится; наверху - серый 0 не ссылкой
    assert 'id="spisok-prosrocheno-admin"' not in t
    assert '<span class="ssylka-razdela nol" data-razdel="prosrocheno-admin">' in t
    otzyv(baza, "2028-03-08", srok="2028-03-09" + Z, tekst="<script>alert(5)</script> ПРОС")
    t = klient.get("/upravlyayushchij").text
    assert "<script>alert(5)" not in t and "&lt;script&gt;alert(5)" in t


# ---------- CLI ----------

def test_13_cli_pechataet_chisla_bez_tekstov(bd, capsys):
    novaya(bd, "2026-12-08", "2026-12-09", tekst="СЕКРЕТНЫЙ-ТЕКСТ-ОТЗЫВА", status="otvechena", opublikovano_kogda="2026-12-09T10:00:00+05:00")
    novaya(bd, "2026-12-07", "2026-12-08", tekst="СЕКРЕТНЫЙ-ТЕКСТ-ДВА")
    assert svodka.main(["--baza", str(bd), "--klinika", "a", "--period", "god"]) == 0
    vyvod = capsys.readouterr().out
    assert "СЕКРЕТНЫЙ" not in vyvod
    stroki = vyvod.splitlines()
    for nachalo in ("Отзывов: 2", "Плохих: 2 (100%)", "Отвечено в срок: 1 из 2 (50%)", "Просрочено сейчас: 1", "Старых осталось: 0",
                    "Старых отвечено за неделю: 0", "Разобрано за неделю (управляющий): 0", "Охват: плохие 1 из 2 (50%)", "Опасные без внимания: 0 (новых больше суток: 0)",
                    "Скорость:", "Обращений к руководству: 0", "Чего не хватает:", "Ушли к другим: 0"):
        assert any(s.startswith(nachalo) for s in stroki), nachalo


def test_14_cli_oshibki(bd, tmp_path, capsys):
    assert svodka.main(["--baza", str(bd), "--klinika", "net-takoj"]) == 2
    assert "не найдена" in capsys.readouterr().out
    pustaya = tmp_path / "pustaya.db"
    sqlite3.connect(str(pustaya)).close()
    assert svodka.main(["--baza", str(pustaya), "--klinika", "a"]) == 2
    assert "не похожа" in capsys.readouterr().out


def test_15_cli_chisla_ravny_ekranu(bd, capsys):
    novaya(bd, "2026-12-08", "2026-12-09")
    novaya(bd, "2026-12-07", "2026-12-08", ushel=1)
    r = za(bd, "kvartal")
    assert svodka.main(["--baza", str(bd), "--klinika", "a", "--period", "kvartal"]) == 0
    vyvod = capsys.readouterr().out
    assert f"Отзывов: {r['vsego']}" in vyvod and f"Просрочено сейчас: {r['rabota']['prosrocheno_seychas']}" in vyvod
    assert f"Ушли к другим: {r['ushli']['vsego']}" in vyvod and r["ushli"]["vsego"] == 1


# ---------- настоящие данные ----------

def _sql(baza, sql, *args):
    with closing(sqlite3.connect(str(baza))) as conn:
        return conn.execute(sql, args).fetchall()


def test_16_realnye_dannye_chisla_ravny_nezavisimym_sql(okruzhenie, monkeypatch):
    """Демо Test Clinic: на файлах Test Clinic (обезличенные записи настоящего разбора) вместо файлов двух
    настоящих клиник."""
    from demo_test_clinic import KOD as kod, konfig_test_clinic
    monkeypatch.setattr(obshchee, "seychas", lambda: SEJCHAS_REAL)
    monkeypatch.setattr(importer, "POSLEDNIJ_IMPORT", float("-inf"))
    monkeypatch.setenv("KABINET_KLINIKI", str(konfig_test_clinic(okruzhenie["papka"] / "razbor", SEJCHAS_REAL.date())))
    if (REAL_PAPKA / "tablica-v5.json").exists():
        monkeypatch.setenv("KABINET_TABLICA", str(REAL_PAPKA / "tablica-v5.json"))
    baza = okruzhenie["papka"] / "real.db"
    importer.importirovat_vse(baza)
    kid = _sql(baza, "SELECT id FROM kliniki WHERE kod = ?", kod)[0][0]
    segodnya = SEJCHAS_REAL.date()
    nach = (segodnya - timedelta(days=365)).isoformat()
    nach_goda = sroki.minus_mesyacy(segodnya, 12).isoformat()
    sej = segodnya.isoformat()
    assert nach == nach_goda
    # два настоящих плохих отзыва администратора получают ответ с известным временем
    dva = [r[0] for r in _sql(baza, "SELECT z.id FROM zadachi z JOIN otzyvy o ON o.id = z.otzyv_id JOIN razbor r ON r.otzyv_id = o.id "
                                    "WHERE z.klinika_id = ? AND z.komu = 'administrator' AND z.status = 'otkryta' AND substr(r.put, 1, 6) = 'плохой' "
                                    "AND substr(o.data, 1, 10) >= ? ORDER BY z.id LIMIT 2", kid, nach)]
    assert len(dva) == 2
    otvet = (SEJCHAS_REAL - timedelta(hours=2)).isoformat(timespec="seconds")
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        for zid in dva:
            conn.execute("UPDATE zadachi SET status = 'otvechena', opublikovano_kogda = ?, zakryto = ? WHERE id = ?", (otvet, otvet, zid))

    with soedinenie(baza) as conn:
        r = svodka.za_period(conn, kid, "god")
    period = "substr(o.data, 1, 10) BETWEEN ? AND ?"
    assert r["vsego"] == _sql(baza, f"SELECT COUNT(*) FROM otzyvy o WHERE o.klinika_id = ? AND {period}", kid, nach, sej)[0][0] > 0
    plohih = _sql(baza, f"SELECT COUNT(*) FROM otzyvy o JOIN razbor r ON r.otzyv_id = o.id WHERE o.klinika_id = ? AND {period} "
                        "AND substr(r.put, 1, 6) = 'плохой'", kid, nach, sej)[0][0]
    assert r["plohih"] == plohih > 0
    assert sum(t["chislo"] for t in r["temy"]) == plohih
    assert r["ushli"]["vsego"] == _sql(baza, f"SELECT COUNT(*) FROM otzyvy o JOIN razbor r ON r.otzyv_id = o.id WHERE o.klinika_id = ? AND {period} AND r.ushel = 1",
                                       kid, nach, sej)[0][0]
    # у управляющего ещё грубость и «к руководству»; опасный - по маршруту цепочки (r.komu)
    opasnye = _sql(baza, "SELECT COUNT(*) FROM zadachi z JOIN otzyvy o ON o.id = z.otzyv_id JOIN razbor r ON r.otzyv_id = o.id "
                         "WHERE z.klinika_id = ? AND z.komu = 'upravlyayushchij' AND r.komu = 'upravlyayushchij' "
                         f"AND z.status IN ('otkryta', 'korotkij_opublikovan') AND {period}", kid, nach_goda, sej)[0][0]
    assert r["merila"]["opasnye_bez_vnimaniya"]["n"] == opasnye
    bolshe_sutok = _sql(baza, "SELECT COUNT(*) FROM zadachi z JOIN otzyvy o ON o.id = z.otzyv_id JOIN razbor r ON r.otzyv_id = o.id "
                              "WHERE z.klinika_id = ? AND z.komu = 'upravlyayushchij' AND r.komu = 'upravlyayushchij' "
                              "AND z.status IN ('otkryta', 'korotkij_opublikovan') AND z.staryj = 0 AND substr(o.data, 1, 10) <= ?",
                        kid, (segodnya - timedelta(days=2)).isoformat())[0][0]
    assert r["merila"]["opasnye_bez_vnimaniya"]["k"] == bolshe_sutok
    x_plohie = _sql(baza, f"SELECT COUNT(*) FROM zadachi z JOIN otzyvy o ON o.id = z.otzyv_id JOIN razbor r ON r.otzyv_id = o.id "
                          f"WHERE z.klinika_id = ? AND {period} AND substr(r.put, 1, 6) = 'плохой' AND z.status IN ('otvechena', 'korotkij_opublikovan')",
                    kid, nach, sej)[0][0]
    assert x_plohie >= 2 and r["merila"]["ohvat"]["plohie"]["x"] == x_plohie and r["merila"]["ohvat"]["plohie"]["y"] == plohih
    granica = (SEJCHAS_REAL - timedelta(days=7)).isoformat(timespec="seconds")
    razobrano = _sql(baza, "SELECT COUNT(*) FROM zadachi WHERE klinika_id = ? AND komu = 'administrator' AND staryj = 1 "
                           "AND status = 'otvechena' AND zakryto >= ?", kid, granica)[0][0]
    assert r["rabota"]["razobrano_za_nedelyu"] == razobrano
    # сквозь страницу: числа на экране те же
    monkeypatch.setenv("KABINET_BAZA", str(baza))
    from kabinet.app import app
    with TestClient(app, follow_redirects=False) as klient:
        assert vojti(klient, kid, "управляющий", PAROL_UPRAV).status_code == 303
        t = klient.get("/upravlyayushchij?period=god").text
    # строка периода и плитки «Обзора за период» - те же числа
    assert f"): {r['vsego']} отзыв" in t and f", плохих {plohih} ({r['dolya_plohih']}%)" in t
    v = vidimyj_tekst(t)
    assert f"Опасные отзывы без ответа {opasnye}" in v
    assert (bolshe_sutok == 0) or f"из них ждут больше суток: {bolshe_sutok}" in v
    assert (f"Ответили на отзывы все отзывы за период: на плохие {x_plohie} из {plohih}") in v      # основа подписана
