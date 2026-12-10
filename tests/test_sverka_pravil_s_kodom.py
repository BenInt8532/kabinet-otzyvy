"""Сверка правил кабинета с кодом.

1. Пустые подразделы: у управляющего пустые части «Требует вашего внимания» видны с текстом «… нет», у администратора
   (чтобы не перегружать) - спрятаны.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import razdel, schet, vidimo
from test_otvety_ploshchadki import baza_s_klinikami, chislo, zadacha  # noqa: F401  (фикстура набора)
from test_udalennye import log, stroka_2gis, stroka_loga_2gis, tablica
from kabinet import izmeneniya, metki, obshchee, udalennye

SEJCHAS = datetime(2026, 12, 1, 12, 0, tzinfo=obshchee.TZ)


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


def _adm(kl):
    assert vojti(kl, 1, "администратор", PAROL_ADMIN).status_code == 303


def _upr(kl):
    assert vojti(kl, 1, "управляющий", PAROL_UPRAV).status_code == 303


# ---------- 1. пустые подразделы у управляющего: в блоке скрыты, в строке ссылок наверху видны ----------

def test_1_pustye_chasti_upravlyayushchego_vidny(kl):
    _upr(kl)
    t = kl.get("/upravlyayushchij").text
    for kod in ("otvetit", "idet-razbor", "razobrat", "prosrocheno-admin", "svyaz"):
        assert f'id="spisok-{kod}"' not in t, kod
        assert f'<span class="ssylka-razdela nol" data-razdel="{kod}">' in t, kod
    assert "Сейчас ничего не требует вашего внимания" in t and "Просмотрено (0)" not in vidimo(t)
    # порядок частей прежний: «Ответить» → «Идёт разбор» → «Проверить» (в строке ссылок)
    assert t.index('data-razdel="otvetit"') < t.index('data-razdel="idet-razbor"') < t.index('data-razdel="razobrat"')


# ---------- 2. цвета: опасное, срочное и отрицательное - красный, среднее - серый, зелёный - хорошие отзывы; синий -
# только «Пациент вышел на связь»; срок обычный - серым, просроченный - красным ----------

KOREN = Path(__file__).resolve().parent.parent / "kabinet"
KRASNYJ, SERYJ_RAMKA, ZELENYJ, SINIJ = "#d92c2c", "#9aa5ad", "#2f9e5b", "#3a66c9"


def _css(imya):
    return re.sub(r"/\*.*?\*/", "", (KOREN / "static" / imya).read_text(encoding="utf-8"), flags=re.S)


@pytest.mark.parametrize("polya, tekst", [
    ({"status": "peredana", "komu": "upravlyayushchij"}, "У управляющего"),
    ({"status": "otvechena", "zakryl": "администратор"}, "Отвечено"),
])
def test_2_kartochka_nejtralnye_metki_serye(kl, okruzhenie, polya, tekst):
    oid = dobavit_zadachu(okruzhenie["baza"], **polya)
    _adm(kl)
    t = kl.get(f"/otzyv/{oid}").text
    assert f'<span class="prio s1-ser">{tekst}</span>' in t


def test_2_kartochka_bez_sroka_tolko_v_chto_sdelat(kl, okruzhenie):
    """Срок в шапке не дублируется - «Без срока» только в «Что сделать», не меткой."""
    oid = dobavit_zadachu(okruzhenie["baza"], staryj=1, novyj=0)
    _adm(kl)
    t = kl.get(f"/otzyv/{oid}").text
    shapka = t[t.index('<div class="darkband">'):t.index('<div class="kartochka-kolonki">')]
    assert "Без срока" not in shapka
    assert '<div class="t">Без срока</div>' in t


def test_2_kartochka_bez_sroka_bez_krasnoj_metki(kl, okruzhenie):
    """Открытый отзыв без срока: в шапке карточки нет красной метки срочности."""
    oid = dobavit_zadachu(okruzhenie["baza"], staryj=1, novyj=0)
    _adm(kl)
    t = kl.get(f"/otzyv/{oid}").text
    shapka = t[t.index('<div class="darkband">'):t.index('<div class="kartochka-kolonki">')]
    assert 'class="prio s1-hi"' not in shapka


def test_2_uhod_krasnyj_no_ne_srochnyj():
    cvet = {t: c for _, t, c in metki.METKI}
    assert cvet["Ушёл к другим"] == cvet["Может уйти"] == "krasnyj"
    mozhet = metki.bejdzh("Может уйти", "krasnyj")
    assert mozhet["klass"] == "s1-hi"
    # красная по цвету, но плохой отзыв без других меток не становится «срочным» (уровень, красное число, порядок)
    assert metki.uroven([mozhet]) == 2 and metki.uroven([mozhet, metki.bejdzh("Риск для здоровья", "krasnyj")]) == 0


def test_2_otzyv_udalen_krasnyj_v_stroke_kak_v_kartochke():
    z = {"udalen_kogda": "2026-12-01T10:00:00", "bylo_zvezd": None, "zvezd": 2, "bylo_tekst": None, "tekst": "x"}
    m = izmeneniya.metki_izmeneniya(z)
    assert [(x["tekst"], x["klass"]) for x in m] == [("Отзыв удалён", "s1-hi")]
    karta = (KOREN / "templates" / "kartochka.html").read_text(encoding="utf-8")
    assert 'class="preduprezhdenie krasnoe otzyv-udalen"' in karta


def test_2_css_metki_ramki_plashki():
    upr, stil = _css("upravlyayushchij.css"), _css("stil.css")
    # «Передан администратору» / «У администратора» - серые, как прочие нейтральные метки
    assert ".metka-peredan { background: #e1e7ea; color: var(--mut);" in upr
    # нейтральные блоки, «Проверить», «Статистика за период» / «За неделю» - серые полосы; срочные - красные
    assert f".spisok-upr:not(.chast) > details {{ border-left: 5px solid {SERYJ_RAMKA}; }}" in upr
    assert f".spisok-upr.chast.seraya summary.spisok-zagolovok {{ border-left: 5px solid {SERYJ_RAMKA};" in upr
    assert re.search(rf"\.blok \{{[^}}]*border-left: 5px solid {SERYJ_RAMKA}", upr)
    assert f".spisok-upr.srochnyj:not(.chast) > details {{ border-left-color: {KRASNYJ}; }}" in upr
    # зелёная полоса разрешена у «Кого хвалят» (хорошее); в «Требует внимания» зелёного по-прежнему нет
    assert "zelenaya" not in (KOREN / "templates" / "_vnimanie.html").read_text(encoding="utf-8")
    # зелёная полоса - только «Хорошие» отзывы; зелёная заливка графика - только «Хорошие» и «За что хвалят»
    zelenye = sorted(s.strip() for s, telo in re.findall(r"([^{}]+)\{([^{}]*)\}", upr) if ZELENYJ in telo)
    assert zelenye == [".kv-h", ".spisok-upr.chast.zelenaya summary.spisok-zagolovok",   # «Кого хвалят»
                       ".spisok-upr.spisok-horoshie:not(.chast) > details,\n.spisok-upr.spisok-horoshie.srochnyj:not(.chast) > details",
                       "svg .chast-h", "svg .polosa-zalivka.zelenaya"], zelenye
    # «Отвечено» на графике - серая
    assert ".kv-o { background: #c3ccd2; }" in upr and "svg .chast-o { fill: #c3ccd2; }" in upr
    # синий - только «Пациент вышел на связь»: рамка части и метка «Итог» внутри неё; вне части «Итог» серый
    assert ".metka-itog { background: #e1e7ea; color: var(--mut); }" in upr
    assert "#spisok-svyaz .metka-itog { background: #e6edfa; color: #2c4f9e; }" in upr
    siniye = [s.strip() for s, telo in re.findall(r"([^{}]+)\{([^{}]*)\}", upr) if SINIJ in telo or "#2c4f9e" in telo]
    assert siniye == [".spisok-upr.chast.sinyaya summary.spisok-zagolovok", "#spisok-svyaz .metka-itog"], siniye
    # плашки «Сохранено/Передано…» и «… передал управляющему» - серые; бирюзового фона у меток и плашек нет
    for klass in (".soobshchenie", ".peredano", ".metka-peredan", ".metka-itog"):
        telo = re.search(re.escape(klass) + r" \{([^}]*)\}", stil + upr).group(1)
        assert "accbg" not in telo and "--acc)" not in telo, klass



def test_2_legenda_grafika_otstupy():
    """Между пунктами легенды 20 px, квадратик вплотную к надписи, пункт не рвётся."""
    upr = _css("upravlyayushchij.css")
    assert re.search(r"\.legenda \{[^}]*display: flex; flex-wrap: wrap; gap: 4px 20px;", upr)
    assert ".legenda .punkt { white-space: nowrap; }" in upr
    assert re.search(r"\.kv \{[^}]*margin: 0 5px 0 0;", upr)


# ---------- 3. нет в полном сборе: «Отзыв удалён», задача закрывается; вернулся -
# пометка снимается, задача открывается снова тому же хозяину и с тем статусом, что был до закрытия ----------

def _sbor(baza, papka, nomera, imya):
    return udalennye.zagruzit(tablica(papka, [stroka_2gis(n) for n in nomera], imya=imya + ".csv"),
                              log(papka, stroka_loga_2gis(len(nomera), len(nomera)), imya=imya + ".txt"), "2ГИС", baza)


@pytest.mark.parametrize("polya", [
    {"status": "otkryta"},
    {"status": "otkryta", "peredal": "администратор", "tekst_admin": "Правка администратора"},     # работали люди
    {"status": "peredana", "komu": "administrator", "peredal": "администратор", "peredano_kogda": "2026-11-21T10:00:00+05:00"},
    {"status": "korotkij_opublikovan", "korotkij_opublikovan_kogda": "2026-11-22T10:00:00+05:00",
     "srok_polnyj": "2026-11-29T23:59:59+05:00"},
])
def test_3_udalen_zakryvaet_lyuboj_nezakrytyj_vernulsya_tot_zhe_status(baza_s_klinikami, tmp_path, polya):
    zhivoj = dobavit_zadachu(baza_s_klinikami, data="2026-11-10", zvezd=4, tekst="Отзыв номер n1, всё хорошо", staryj=0,
                             novyj=1, nomer_otzyva="n1")
    ud = dobavit_zadachu(baza_s_klinikami, data="2026-11-20", zvezd=1, tekst="Потом удалили", staryj=0, novyj=1,
                         nomer_otzyva="n2", **polya)
    do = zadacha(baza_s_klinikami, ud)
    _sbor(baza_s_klinikami, tmp_path, ["n1"], "s1")
    z = zadacha(baza_s_klinikami, ud)
    assert (z["status"], z["zakryl"]) == ("otvechena", "ploshchadka") and z["zakryto"]
    assert z["komu"] == do["komu"] and zadacha(baza_s_klinikami, zhivoj)["status"] == "otkryta"
    # вернулся, ответа клиники нет - прежний статус, тот же хозяин, сроки прежние
    itog = _sbor(baza_s_klinikami, tmp_path, ["n1", "n2"], "s2")
    posle = zadacha(baza_s_klinikami, ud)
    assert itog["kliniki"]["a"]["otkryto_vernulos"] == 1
    for pole in ("status", "komu", "opublikovano_kogda", "srok", "srok_polnyj", "peredal", "korotkij_opublikovan_kogda"):
        assert posle[pole] == do[pole], pole
    assert (posle["zakryto"], posle["zakryl"]) == (None, None)


def test_3_zakrytaya_lyudmi_ne_menyaetsya(baza_s_klinikami, tmp_path):
    """Задача уже закрыта ответом из кабинета - удаление её не трогает (журнала закрытия нет)."""
    dobavit_zadachu(baza_s_klinikami, data="2026-11-10", zvezd=4, tekst="Отзыв номер n1", nomer_otzyva="n1")
    ud = dobavit_zadachu(baza_s_klinikami, data="2026-11-20", zvezd=1, tekst="Потом удалили", nomer_otzyva="n2",
                         status="otvechena", zakryl="администратор", zakryto="2026-11-21T10:00:00+05:00",
                         opublikovano_kogda="2026-11-21T10:00:00+05:00")
    _sbor(baza_s_klinikami, tmp_path, ["n1"], "s1")
    z = zadacha(baza_s_klinikami, ud)
    assert (z["status"], z["zakryl"]) == ("otvechena", "администратор")
    assert chislo(baza_s_klinikami, "SELECT COUNT(*) FROM zhurnal WHERE otzyv_id = ? AND deystvie = ?", ud,
                  "otzyv_udalen_zadacha_zakryta") == 0


# ---------- 4. у администратора при сути метки темы нет ----------

def test_4_stroka_administratora_sut_bez_temy():
    z = {"otzyv_id": 1, "data": "2026-11-30", "zvezd": 2, "tekst": "Долго ждала приёма у врача", "status": "otkryta",
         "komu": "administrator", "staryj": 1, "sut_kratko": "Долгое ожидание приёма"}
    s = metki.stroka_administratora(z, SEJCHAS, "Очередь")
    assert s["pro_chto"] == "Долгое ожидание приёма"
    assert "Очередь" not in [m["tekst"] for m in s["metki"]] and "s1-tema" not in [m["klass"] for m in s["metki"]]
    # сути нет - как раньше: «тема: первые слова» и метка темы
    bez = metki.stroka_administratora({**z, "sut_kratko": ""}, SEJCHAS, "Очередь")
    assert bez["pro_chto"].startswith("Очередь: Долго ждала") and ("Очередь", "s1-tema") in [(m["tekst"], m["klass"]) for m in bez["metki"]]


# ---------- 5. ссылка на главную не нужна - на странице ошибки у вошедшего её нет ----------

def test_5_oshibka_bez_ssylki_na_glavnuyu(kl):
    _adm(kl)
    t = kl.get("/otzyv/999999").text
    assert 'class="polosa-menyu"' in t and "На главную" not in t
    _upr(kl)
    t = kl.get("/net-takoj-stranicy").text
    assert 'class="polosa-menyu"' in t and "На главную" not in t


# ---------- 6. «было → стало»: у «Было» - дата той версии, у «Стало» - дата правки (было: дата первой публикации) ----------

def test_6_bylo_stalo_daty(kl, okruzhenie):
    import sqlite3
    from contextlib import closing
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, data="2026-11-25", zvezd=4, tekst="Всё хорошо", status="otvechena", zakryl="администратор",
                          opublikovano_kogda="2026-11-26T10:00:00+05:00", zakryto="2026-11-26T10:00:00+05:00")
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("UPDATE otvety SET pl_data = '2026-11-26' WHERE otzyv_id = ?", (oid,))
        assert izmeneniya.primenit_izmenenie(conn, oid, 2, "Стало хуже, перезвоните", "2026-11-28") in ("pereotkryt", "posle_otveta")
        izmeneniya.primenit_izmenenie(conn, oid, 1, "Совсем плохо, никто не перезвонил", "2026-11-30")
    _adm(kl)
    t = kl.get(f"/otzyv/{oid}").text
    # таблица «Было (дата) / Стало (дата)», текст - «было» над «стало»
    bylo = re.search(r'<div class="bylo"><p class="podpis-bs">Было \(([^)]*)\)', t).group(1)
    stalo = re.search(r'<div class="stalo"><p class="podpis-bs">Стало \(([^)]*)\)', t).group(1)
    assert (bylo, stalo) == ("28.11.2026", "30.11.2026")       # «Было» - версия от 28.11, «Стало» - правка 30.11


# ---------- хороший отзыв - метка зелёная ----------

def test_7_horoshij_otzyv_zelenyj():
    z = {"otzyv_id": 1, "data": "2026-11-30", "zvezd": 5, "tekst": "Спасибо", "status": "otkryta", "komu": "administrator",
         "staryj": 1}
    assert [(m["tekst"], m["klass"]) for m in metki.stroka_administratora(z, SEJCHAS, "Хороший отзыв")["metki"]] == \
        [("Хороший отзыв", "s1-horoshij")]
    assert [m["klass"] for m in metki.stroka_administratora(z, SEJCHAS, "Очередь")["metki"]] == ["s1-tema"]   # прочие - серые
    stil = _css("stil.css")
    assert ".s1-horoshij { background: #2f9e5b; color: #ffffff; }" in stil
    assert ".metka-horoshij { background: #2f9e5b; color: #ffffff; }" in stil
    assert "svg .chast-h { fill: #2f9e5b; }" in _css("upravlyayushchij.css")        # тот же зелёный, что «Хорошие» на графике


# ---------- главная администратора: порядок групп, наверху сводка без списка отзывов; каждый просроченный отзыв в
# красной рамке, в какой бы группе он ни стоял, от управляющего - тоже в просроченных; «От управляющего» - серым и в
# нижнем блоке; ссылка «посмотреть все задачи» ----------

def _kody_grupp(t):
    return re.findall(r'<section class="spisok-upr[^"]*" id="spisok-([a-z-]+)">', t)


def _gruppa(t, kod):
    i = t.index(f'id="spisok-{kod}"')
    return t[i:t.index("</section>", i)]


def test_8_glavnaya_administratora_poryadok_i_prosrochennye(kl, okruzhenie):
    baza = okruzhenie["baza"]
    pomoshch = dobavit_zadachu(baza, tekst="ПОМОЩЬ", pomoshch_seychas=1, srok="2026-12-01T23:59:59+05:00")
    prosr = dobavit_zadachu(baza, tekst="ПРОСРОЧЕНА СВОЯ", srok="2026-11-30T23:59:59+05:00", data="2026-11-29")
    novaya = dobavit_zadachu(baza, tekst="НОВАЯ", srok="2026-12-03T23:59:59+05:00")
    ot_upr_prosr = dobavit_zadachu(baza, tekst="ПРОСРОЧЕНА ОТ УПР", data="2026-11-28", peredal="управляющий",
                                   peredano_kogda="2026-11-29T10:00:00+05:00", srok="2026-11-30T12:00:00+05:00",
                                   opasnyj='["vred"]')
    ot_upr = dobavit_zadachu(baza, tekst="ОТ УПР В СРОК", data="2026-11-30", peredal="управляющий",
                             peredano_kogda="2026-11-30T10:00:00+05:00", srok="2026-12-05T23:59:59+05:00",
                             kopiya_upr='["grubost"]')
    korotkij = dobavit_zadachu(baza, tekst="КОРОТКИЙ", status="korotkij_opublikovan",
                               korotkij_opublikovan_kogda="2026-11-30T10:00:00+05:00", srok_polnyj="2026-12-07T23:59:59+05:00")
    peredana = dobavit_zadachu(baza, tekst="ПЕРЕДАНА", status="peredana", peredal="администратор",
                               peredano_kogda="2026-11-30T10:00:00+05:00")
    _adm(kl)
    t = kl.get("/spisok").text
    # «За неделю» - наверху, только числа (строк отзывов внутри нет)
    nedelya = t[t.index('id="za-nedelyu"'):t.index("</section>", t.index('id="za-nedelyu"'))]
    assert t.index('id="za-nedelyu"') < t.index('id="spisok-')
    assert 'class="stroka' not in nedelya and "Передано управляющему" in nedelya and "Просрочено сейчас" in nedelya
    assert _kody_grupp(t) == ["pomoshch", "prosrocheno", "novye", "ot-upravlyayushchego", "idet-razbor", "peredannye"]
    # просроченная от управляющего - в «Просрочено» (с серой пометкой), в «От управляющего» её нет
    p = _gruppa(t, "prosrocheno")
    assert f'href="/otzyv/{prosr}"' in p and f'href="/otzyv/{ot_upr_prosr}"' in p
    assert '<span class="metka-upr s1-ser">от управляющего</span>' in p
    ou = _gruppa(t, "ot-upravlyayushchego")
    assert f'href="/otzyv/{ot_upr}"' in ou and f'href="/otzyv/{ot_upr_prosr}"' not in ou
    # «От управляющего» - серая полоса и серое число (как «Идёт разбор»), даже если у строк красные метки
    assert 'class="spisok-upr" id="spisok-ot-upravlyayushchego"' in t and "est-krasnye" not in ou
    # красная рамка - у каждой просроченной строки, у остальных нет
    for oid in (prosr, ot_upr_prosr):
        assert re.search(rf'<a class="stroka stroka-upr prosrochen" href="/otzyv/{oid}"', t), oid
    for oid in (pomoshch, novaya, ot_upr, korotkij, peredana):
        assert re.search(rf'<a class="stroka stroka-upr" href="/otzyv/{oid}"', t), oid
    assert ".stroka.prosrochen { border: 2px solid #d92c2c; }" in _css("upravlyayushchij.css")
    # «Все задачи» и список «Просрочено сейчас» - тоже в красной рамке
    vse = kl.get("/spisok/vse").text
    assert re.search(rf'<a class="stroka stroka-upr prosrochen" href="/otzyv/{prosr}"', vse)
    spisok = kl.get("/spisok/otzyvy", params={"vid": "prosrocheno"}).text
    assert re.search(rf'<a class="stroka stroka-upr prosrochen" href="/otzyv/{prosr}"', spisok)


def test_8_starye_knopki_v_odnu_stroku(kl, okruzhenie):
    baza = okruzhenie["baza"]
    for i in range(3):
        dobavit_zadachu(baza, tekst=f"СТАРЫЙ {i}", staryj=1, novyj=0, data=f"2026-10-0{i + 1}")
    _adm(kl)
    t = kl.get("/spisok").text
    forma = t[t.index('action="/spisok/vzyat-eshche"'):t.index("</form>", t.index('action="/spisok/vzyat-eshche"'))]
    # «Сегодня взято X из 15» убрано; кнопка «Взять ещё 5» - первой
    assert "Сегодня взято" not in forma and forma.index("Взять ещё 5") < forma.index("Посмотреть все задачи")
    assert "Посмотреть все отзывы" not in t
    assert t.index('id="spisok-starye"') < t.index("Старых без ответа:")


# ---------- «Автор повысил оценку» ----------

def test_9_povysil_zelenyj():          # «лучше» - зелёная (была синяя)
    z = {"udalen_kogda": None, "bylo_zvezd": 2, "zvezd": 5, "bylo_tekst": "плохо", "tekst": "хорошо"}
    assert [(x["tekst"], x["klass"]) for x in izmeneniya.metki_izmeneniya(z)] == [("Изменил отзыв · 2★ → 5★", "s1-zel")]
    assert [x["klass"] for x in izmeneniya.metki_izmeneniya({**z, "zvezd": 1})] == ["s1-hi"]          # понизил - красная
    assert [x["klass"] for x in izmeneniya.metki_izmeneniya({**z, "bylo_zvezd": 1, "zvezd": 3})] == ["s1-zel"]   # повысил - зелёная
    # тот же синий, что рамка «Пациент вышел на связь»
    assert ".s1-sin { background: #3a66c9;" in _css("stil.css") and SINIJ in _css("upravlyayushchij.css")


# ---------- сроки управляющего - рекомендации: метки «Срок ответа вышел» у него нет, рекомендованный срок висит
# ----------

def test_10_rekomendaciya_upravlyayushchemu(kl, okruzhenie):
    baza = okruzhenie["baza"]
    svezhij = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="СВЕЖИЙ опасный", opasnyj='["vred"]', data="2026-12-01")
    staryj = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="ДАВНИЙ опасный", opasnyj='["vred"]', data="2026-11-28")
    # задача администратора, переданная управляющему, со старым (прошедшим) сроком администратора
    peredana = dobavit_zadachu(baza, tekst="ПЕРЕДАНА со сроком", status="peredana", peredal="администратор",
                               peredano_kogda="2026-11-29T10:00:00+05:00", srok="2026-11-29T23:59:59+05:00")
    _upr(kl)
    t = kl.get("/upravlyayushchij").text
    assert "Срок ответа вышел" not in t and "больше суток без ответа" not in t
    from ekran_upr import metki_stroki
    assert ("Желательно до 02.12", "s1-ser") in metki_stroki(t, svezhij)
    assert ("Желательно до 29.11", "s1-ser") in metki_stroki(t, staryj)
    assert ("Риск для здоровья", "s1-hi") in metki_stroki(t, staryj)                 # опасность - красная, как была
    # карточка: серая рекомендация вместо «больше суток без ответа»
    assert "Желательно до 02.12" in kl.get(f"/otzyv/{svezhij}").text
    k = kl.get(f"/otzyv/{staryj}").text
    assert "Желательно до 29.11" in k and "больше суток без ответа" not in k
    assert "Срок ответа вышел" not in kl.get(f"/otzyv/{peredana}").text
    # плитка: «из них ждут больше суток: N» - N ссылкой на эти отзывы; в списке опасных залежавшиеся первыми
    assert re.search(r'из них ждут больше суток: <a class="chislo-ssylka" href="/upravlyayushchij/otzyvy\?vid=opasnye_dolgo', t)
    dolgo = kl.get("/upravlyayushchij/otzyvy", params={"vid": "opasnye_dolgo"}).text
    assert f'href="/otzyv/{staryj}"' in dolgo and f'href="/otzyv/{svezhij}"' not in dolgo and "(1) — сейчас" in dolgo
    vse = kl.get("/upravlyayushchij/otzyvy", params={"vid": "opasnye"}).text
    assert vse.index(f'href="/otzyv/{staryj}"') < vse.index(f'href="/otzyv/{svezhij}"')
    # плитка красная при N > 0 - как была
    assert 'class="plitka plitka-opasnye krasnaya"' in t
