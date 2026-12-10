"""Мобильная вёрстка обоих кабинетов (360-430 px) - только CSS (@media 600 и 820 px), разметка та же. Простые проверки:
медиазапросы есть, ключевые правила на месте. Сам вид - глазами в браузере (здесь не проверяется).
"""
from __future__ import annotations

import re

import pytest

from kabinet import nastrojki

STATIC = nastrojki.KOREN / "kabinet" / "static"


def blok(css: str, zapros: str) -> str:
    """Тело медиазапроса (по совпадению скобок)."""
    i = css.index(zapros)
    i = css.index("{", i) + 1
    glubina, j = 1, i
    while glubina:
        glubina += {"{": 1, "}": -1}.get(css[j], 0)
        j += 1
    return css[i:j - 1]


@pytest.fixture(scope="module")
def css():
    return {"stil": (STATIC / "stil.css").read_text(encoding="utf-8"),
            "upr": (STATIC / "upravlyayushchij.css").read_text(encoding="utf-8")}


def test_01_mediazaprosy_est(css):
    for imya in ("stil", "upr"):
        assert "@media (max-width: 820px)" in css[imya], imya
        assert "@media (max-width: 600px)" in css[imya], imya


def test_02_otstupy_shrift_i_palec(css):
    t = blok(css["stil"], "@media (max-width: 600px)")
    assert re.search(r"\.soderzhimoe \{ padding: 12px 12px", t)                       # края 12 px
    assert ".stroka" in t and "font-size: 15px" in t                                   # текст не меньше 15 px
    assert re.search(r"\.b, \.knopka \{ min-height: 44px;", t)                          # кнопки под палец
    assert re.search(r"\.stroka \{ min-height: 44px;", t)                              # строки-ссылки
    assert re.search(r"details summary \{ min-height: 44px;", t)
    assert "max-width: 100%" in t                                                      # без горизонтальной прокрутки
    s820 = blok(css["stil"], "@media (max-width: 820px)")
    assert ".cols { grid-template-columns: 1fr; }" in s820                              # карточка - колонки друг под другом
    assert re.search(r"\.soderzhimoe \{ padding: 14px 12px", s820)


def test_03_tablica_grafiki_plitki_panel(css):
    t = blok(css["upr"], "@media (max-width: 600px)")
    assert ".tablica-tem thead { display: none; }" in t
    assert re.search(r"\.tablica-tem tr \{\s*display: grid; grid-template-columns: repeat\(4, minmax\(0, 1fr\)\)", t)
    assert '.tablica-tem th[scope="row"] { grid-column: 1 / -1;' in t                  # тема - строкой сверху
    assert "content: attr(data-podpis)" in t                                           # числа с подписями
    assert ".plitki { grid-template-columns: repeat(2, minmax(0, 1fr));" in t           # плитки по две
    assert ".panel-vybora" in t
    s820 = blok(css["upr"], "@media (max-width: 820px)")
    assert ".grafiki { grid-template-columns: minmax(0, 1fr); }" in s820                # графики друг под другом
    assert ".lipkij-period-podpis { display: none; }" in s820                           # полоса периода компактная
    assert "svg.stolbiki { display: block; width: 100%;" in css["upr"]                  # SVG во всю ширину
    assert re.search(r"\.panel-vybora \{\s*position: fixed; left: 0; right: 0; bottom: 0;", css["upr"])


def test_04_period_odnoj_strokoj(css):
    """Переключатель периода - одной строкой слева направо, сегменты одинаковой ширины, и на телефоне."""
    assert re.search(r"\.period \{\s*display: inline-flex; flex-wrap: nowrap;", css["upr"])
    assert re.search(r"\.period \.b \{\s*flex: 1 1 0;[^}]*min-height: 42px;", css["upr"])
    s820 = blok(css["upr"], "@media (max-width: 820px)")
    assert "flex-direction: column" not in s820.split(".tema-stroka")[0]                 # не столбиком


def test_05_tablica_podpisi_kak_v_shapke(klient, okruzhenie):
    """Подписи чисел на телефоне - те же слова, что в шапке таблицы (названия не расходятся)."""
    from conftest import PAROL_UPRAV, dobavit_zadachu, vojti
    dobavit_zadachu(okruzhenie["baza"], temy='["ochered"]', temy_nazvaniya='["Очередь"]')
    assert vojti(klient, 1, "управляющий", PAROL_UPRAV).status_code == 303
    t = klient.get("/upravlyayushchij").text
    shapka = re.findall(r'<th scope="col">([^<]+)</th>', t)[1:]
    podpisi = re.findall(r'<td class="[\w-]+" data-podpis="([^"]+)">', t)[:4]
    assert shapka == podpisi == ["За период", "За 12 мес.", "Ушли к другим", "Могут уйти"]
