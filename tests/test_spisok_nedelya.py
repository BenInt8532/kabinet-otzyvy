"""Экран администратора «Задачи на сегодня», числа групп в скобках, блок «За неделю».

Время заморожено (фикстура chistyj): 28.11.2026 12:00 по Алматы; граница недели - 21.11.2026 12:00 включительно. Числа
блока считают те же функции, что «Работа администратора» управляющего (svodka), поэтому «Просрочено сейчас» и «Старых
отвечено» обязаны совпасть с его «Просрочено сейчас» и «Старых отвечено за неделю». Строки блока - «Новых отвечено» (+
«из них в срок», если новых больше 0), «Старых отвечено», «Просрочено сейчас», «Передано управляющему»; длинной серой
подписи и строки «Старых закрыто» нет.
"""
from __future__ import annotations

import html as html_mod
import re
import sqlite3
from contextlib import closing

from conftest import PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import schet
from kabinet import svodka
from test_spisok import baza, chistyj, starye, vojti_admin  # noqa: F401 - chistyj: клиент без файлов клиник

Z = "T23:59:59+05:00"


def zadacha(**pol):
    return dobavit_zadachu(baza(), **pol)


def otvechena(data, srok_den, zakryto, **pol):
    """Новая задача администратора, закрытая ответом в zakryto (ISO со смещением)."""
    return zadacha(data=data, srok=srok_den + Z, status="otvechena", opublikovano_kogda=zakryto, zakryto=zakryto, **pol)


def v_zhurnal(otzyv_id, kogda, rol="administrator", deystvie="peredal_upravlyayushchemu", klinika_id=1, pole="status"):
    with closing(sqlite3.connect(str(baza()))) as conn, conn:
        conn.execute("INSERT INTO zhurnal (otzyv_id, klinika_id, rol, kogda, deystvie, pole, bylo, stalo) "
                     "VALUES (?, ?, ?, ?, ?, ?, 'otkryta', 'peredana')", (otzyv_id, klinika_id, rol, kogda, deystvie, pole))


def chislo(t: str, kod: str) -> int:
    m = re.search(rf'data-chislo="{kod}">(\d+)<', t)
    assert m, kod
    return int(m.group(1))


def blok(t: str) -> str:
    i = t.index('id="za-nedelyu"')
    return t[i:t.index("</section>", i)]


def vidimyj(t: str) -> str:
    return re.sub(r"\s+", " ", html_mod.unescape(re.sub(r"<[^>]+>", "", t)))


# ---------- заголовок и числа в скобках ----------

def test_01_zagolovok_i_chisla_v_skobkah(chistyj):
    zadacha(tekst="ПОМОЩЬ", data="2026-11-28", pomoshch_seychas=1, srok="2026-11-28" + Z)
    zadacha(tekst="ПРОСРОЧЕН", data="2026-11-26", srok="2026-11-27" + Z)
    zadacha(tekst="НОВЫЙ раз", data="2026-11-28", srok="2026-11-29" + Z)
    zadacha(tekst="НОВЫЙ два", data="2026-11-28", srok="2026-11-30" + Z)
    starye(3)
    vojti_admin(chistyj)
    t = chistyj.get("/spisok").text
    # заголовок вкладки - «Главная»
    assert "<h1>Задачи на сегодня</h1>" in t and "<title>Главная" in t and "Отзывы к ответу" not in t
    v = vidimyj(t)
    for s in ("Нужна срочная помощь (1)", "Просрочено (1)", "Новые (2)", "Старые (3)"):
        assert s in v, s
    assert "Старые на сегодня" not in t
    assert '<span class="spisok-nazvanie">Новые</span> <span class="v-skobkah">(<span class="schet s1-ser">2</span>)</span>' in t
    assert '<span class="v-skobkah">(<span class="schet s1-hi">1</span>)</span>' in t        # красное число - красным
    assert [schet(t, k) for k in ("pomoshch", "prosrocheno", "novye", "starye")] == [1, 1, 2, 3]
    # наверху сводка без списка отзывов - блок «За неделю» выше групп; кнопки - под «Старыми», в одной строке
    assert t.index('id="za-nedelyu"') < t.index('id="spisok-starye"') < t.index("Взять ещё") < t.index("Посмотреть все задачи")


def test_02_u_upravlyayushchego_chislo_tozhe_v_skobkah(chistyj):
    """Единый стиль: число в шапке выпадающего списка - в скобках и у управляющего; плашек больше нет."""
    zadacha(tekst="НА РАЗБОР", data="2026-11-28", komu="upravlyayushchij", srok="2026-11-29" + Z)
    assert vojti(chistyj, 1, "управляющий", PAROL_UPRAV).status_code == 303
    t = chistyj.get("/upravlyayushchij").text
    summary = re.findall(r'<summary class="spisok-zagolovok[^"]*">.*?</summary>', t, re.S)
    assert summary and all('class="v-skobkah"' in s for s in summary if 'class="schet' in s)
    assert not re.search(r'</span><span class="schet', t)                          # плашки сразу за названием нет


def test_03_pustye_gruppy_kak_ranshe(chistyj):
    vojti_admin(chistyj)
    t = chistyj.get("/spisok").text
    assert "На сегодня задач нет" in t and re.search(r'id="spisok-', t) is None
    b = blok(t)
    assert [chislo(b, k) for k in ("novye", "starye", "prosrocheno", "peredano")] == [0, 0, 0, 0]
    assert "в срок" not in vidimyj(b) and 'data-chislo="v-srok"' not in b      # новых 0 - без «из них в срок»


# ---------- блок «За неделю» ----------

def nabor():
    """Подготовленные данные; ожидаемо: новых отвечено 3, в срок 2, старых отвечено 1, просрочено 1, передано 2."""
    i = {}
    i["vovremya"] = otvechena("2026-11-24", "2026-11-25", "2026-11-25T10:00:00+05:00")       # в срок
    i["pozdno"] = otvechena("2026-11-23", "2026-11-24", "2026-11-26T10:00:00+05:00")         # после срока
    i["granica"] = otvechena("2026-11-20", "2026-11-22", "2026-11-21T12:00:00+05:00")        # ровно 7 суток - входит, в срок
    i["za_granicej"] = otvechena("2026-11-20", "2026-11-22", "2026-11-21T11:59:59+05:00")    # на секунду раньше - нет
    i["staryj"] = zadacha(data="2026-11-02", staryj=1, novyj=0, status="otvechena",
                          opublikovano_kogda="2026-11-27T10:00:00+05:00", zakryto="2026-11-27T10:00:00+05:00")
    i["staryj_davno"] = zadacha(data="2026-11-01", staryj=1, novyj=0, status="otvechena",
                                opublikovano_kogda="2026-11-20T10:00:00+05:00", zakryto="2026-11-20T10:00:00+05:00")
    i["chuzhoj"] = otvechena("2026-11-24", "2026-11-25", "2026-11-25T10:00:00+05:00", klinika_id=2)
    i["upr"] = otvechena("2026-11-24", "2026-11-25", "2026-11-25T10:00:00+05:00", komu="upravlyayushchij")
    i["prosrochen"] = zadacha(tekst="ПРОСРОЧЕН неделя", data="2026-11-26", srok="2026-11-27" + Z)
    i["vperedi"] = zadacha(data="2026-11-28", srok="2026-11-29" + Z)
    i["chuzhoj_prosrochen"] = zadacha(data="2026-11-26", srok="2026-11-27" + Z, klinika_id=2)
    # передачи управляющему (журнал): 6 дней назад - да, 8 дней назад - нет, ровно 7 суток - да;
    # одна передача пишет строку на каждое поле - считается один раз; чужое действие и чужая клиника - нет
    i["per_6"] = zadacha(data="2026-11-20", status="peredana", peredal="администратор")
    v_zhurnal(i["per_6"], "2026-11-22T10:00:00+05:00")
    v_zhurnal(i["per_6"], "2026-11-22T10:00:00+05:00", pole="peredano_kommentarij")
    i["per_7"] = zadacha(data="2026-11-20", status="peredana", peredal="администратор")
    v_zhurnal(i["per_7"], "2026-11-21T12:00:00+05:00")
    i["per_8"] = zadacha(data="2026-11-19", status="peredana", peredal="администратор")
    v_zhurnal(i["per_8"], "2026-11-20T10:00:00+05:00")
    v_zhurnal(i["vperedi"], "2026-11-27T10:00:00+05:00", rol="upravlyayushchij", deystvie="peredal_administratoru")
    v_zhurnal(i["chuzhoj"], "2026-11-27T10:00:00+05:00", klinika_id=2)
    return i


def test_04_kazhdoe_chislo_i_granica_nedeli(chistyj):
    i = nabor()
    vojti_admin(chistyj)
    b = blok(chistyj.get("/spisok").text)
    assert chislo(b, "novye") == 3                # vovremya, pozdno, granica
    assert chislo(b, "v-srok") == 2               # vovremya, granica; старый в «в срок» не входит
    assert chislo(b, "prosrocheno") == 1
    assert chislo(b, "peredano") == 2             # per_6 (две строки журнала - один отзыв), per_7 (ровно 7 суток)
    assert chislo(b, "starye") == 1               # staryj
    # сводка без списка отзывов - строк в блоке нет, просроченный - в группе «Просрочено» в красной рамке
    assert 'class="stroka' not in b
    t = chistyj.get("/spisok").text
    assert f'<a class="stroka stroka-upr prosrochen" href="/otzyv/{i["prosrochen"]}"' in t
    assert f'href="/otzyv/{i["chuzhoj_prosrochen"]}"' not in t


def test_07_poryadok_i_teksty_strok(chistyj):
    """Порядок и тексты строк; серой подписи и «Старых закрыто» нет."""
    nabor()
    vojti_admin(chistyj)
    b = blok(chistyj.get("/spisok").text)
    v = vidimyj(b)
    stroki = ["Новых отвечено 3 из них в срок 2", "Старых отвечено 1", "Просрочено сейчас 1", "Передано управляющему 2"]   # плитки
    pozicii = [v.index(s) for s in stroki]
    assert pozicii == sorted(pozicii)
    assert "ПРОСРОЧЕН неделя" not in v                                     # сводка без списка отзывов
    assert "Старых закрыто" not in v and "podpis-mut" not in b and "срока нет" not in v
    assert not re.search(r"(?<!Новых )(?<!Старых )Отвечено:", v)                 # прежней общей строки нет


def test_08_novye_plyus_starye_ravno_prezhnemu_otvecheno(chistyj):
    """N + M = прежнее «Отвечено» (все задачи администратора, закрытые ответом за 7 дней)."""
    nabor()
    with closing(sqlite3.connect(str(baza()))) as conn:
        conn.row_factory = sqlite3.Row
        n = svodka.rabota_za_nedelyu(conn, 1)
    assert n["otvecheno"] == 4                                                   # vovremya, pozdno, granica, staryj
    assert n["novye_otvecheno"] + n["starye_zakryto"] == n["otvecheno"]
    vojti_admin(chistyj)
    b = blok(chistyj.get("/spisok").text)
    assert chislo(b, "novye") + chislo(b, "starye") == n["otvecheno"]


def test_09_tolko_starye_bez_v_srok(chistyj):
    """Новых за неделю нет, старые есть: «Новых отвечено: 0» без «из них в срок», «Старых отвечено: 1»."""
    zadacha(data="2026-11-02", staryj=1, novyj=0, status="otvechena",
            opublikovano_kogda="2026-11-27T10:00:00+05:00", zakryto="2026-11-27T10:00:00+05:00")
    vojti_admin(chistyj)
    b = blok(chistyj.get("/spisok").text)
    v = vidimyj(b)
    assert "Новых отвечено 0 Старых отвечено 1" in v and "в срок" not in v


def test_05_peredacha_cherez_kartochku_schitaetsya(chistyj):
    oid = zadacha(data="2026-11-28", srok="2026-11-29" + Z)
    vojti_admin(chistyj)
    r = chistyj.post(f"/otzyv/{oid}/peredat", data={"kommentarij": "Грозит судом"})
    assert r.status_code == 303
    b = blok(chistyj.get("/spisok").text)
    assert chislo(b, "peredano") == 1


def test_06_sovpadaet_s_upravlyayushchim(chistyj):
    nabor()
    vojti_admin(chistyj)
    b = blok(chistyj.get("/spisok").text)
    assert vojti(chistyj, 1, "управляющий", PAROL_UPRAV).status_code == 303
    u = re.sub(r"<[^>]+>", "", chistyj.get("/upravlyayushchij").text)          # числа - ссылки
    assert f"Просрочено сейчас: {chislo(b, 'prosrocheno')}" in u
    assert f"Старых отвечено за последние 7 дней: {chislo(b, 'starye')}" in u
    # «Отвечено в срок» управляющего - за период по дате отзыва, у администратора - за 7 дней по дате ответа; числа в срок
    # из одного правила (_v_srok): все «в срок» недели - отзывы этого месяца, поэтому их не больше, чем у управляющего
    m = re.search(r"Все новые: ответили в срок — (\d+) из (\d+)", u)
    assert m and chislo(b, "v-srok") <= int(m.group(1))
