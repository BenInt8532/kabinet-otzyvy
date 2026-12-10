"""Правки по браузерной проверке: метка срочной помощи в строке администратора, подсказки тем обычным языком, темы
рекомендаций отдельными строками, синяя полоса блока «Пациент вышел на связь», задача разбора с заглавной буквы."""
from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

from conftest import PAROL_ADMIN, dobavit_zadachu, vojti
from kabinet import obshchee

KOREN = Path(__file__).resolve().parent.parent


def admin(klient, klinika=1):
    assert vojti(klient, klinika, "администратор", PAROL_ADMIN).status_code == 303


# ---------- 1: «Нужна срочная помощь» в строке администратора вместе со сроком ----------

def test_pomoshch_i_srok_v_stroke_admina(klient, okruzhenie):
    srok = (obshchee.seychas() + timedelta(hours=3)).isoformat(timespec="seconds")
    dobavit_zadachu(okruzhenie["baza"], tekst="СРОЧНО нужна помощь", pomoshch_seychas=1, srok=srok)
    admin(klient)
    t = klient.get("/spisok/vse").text
    i = t.index("СРОЧНО нужна помощь")
    stroka = t[t.rfind("<li", 0, i):t.find("</li>", i)]
    assert stroka.count("Нужна срочная помощь") == 1
    assert "Ответить до" in stroka


# ---------- 2: подсказка опасного отзыва полными фразами ----------

def test_podskazka_bez_sokrashchenij_v_istochnikah():
    for put in ("demo/nabor-test-clinic.json", "cepochka/konvejer_a2_v3.py"):
        tekst = (KOREN / put).read_text(encoding="utf-8")
        assert "нельзя: карту не править" not in tekst, put
        # фразы про карту, деньги за удаление и автора убраны; про юриста - полной фразой
        assert "Если пациент пишет о суде или о вреде здоровью, до ответа покажите отзыв юристу." in tekst, put


def test_temy_rekomendacij_otdelnymi_strokami(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], temy_nazvaniya='["Плохой результат лечения", "Грубость"]')
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    spisok = re.search(r'<ul class="chto-pisat-pravila">(.*?)</ul>', t, re.S).group(1)
    assert "Тема: Плохой результат лечения" in spisok
    assert "</li><li>" not in spisok


# ---------- 3: синяя полоса блока «Пациент вышел на связь» ----------

def test_svyaz_blok_sinij():
    stil = (KOREN / "kabinet/static/stil.css").read_text(encoding="utf-8")
    upr = (KOREN / "kabinet/static/upravlyayushchij.css").read_text(encoding="utf-8")
    sinij = re.search(r"\.chast\.sinyaya[^{]*\{[^}]*solid (#[0-9a-f]{6})", upr).group(1)
    assert re.search(r"\.svyaz-blok \{[^}]*border-left: 5px solid " + sinij, stil)


# ---------- 4: задача разбора - отдельная фраза с заглавной ----------

def test_ne_pro_nas_s_zaglavnoj(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], put="не про нас", ne_pro_nas=1, zvezd=1, otvet="",
                          zadacha_tekst="пожаловаться площадке: отзыв не об этой организации")
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert "пожаловаться площадке" not in t
    assert '<div class="t t-dop">Пожаловаться площадке: отзыв не об этой организации</div>' in t
    assert "Ответ не нужен.</strong> Пожаловаться площадке" in t
