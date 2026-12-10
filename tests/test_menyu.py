"""Меню в тёмной полосе - «Главная» · «Все отзывы» · «Отвеченные» у обеих ролей; пункт текущей страницы выделен
(aria-current="page"), на карточке отзыва - ни один; слова «Экран» нет
(иначе в шапке «Экран, Отвеченные», хотя смотрят не отвеченные).
"""
from __future__ import annotations

import re

import pytest

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti


def menyu(t: str) -> list[tuple[str, str, bool]]:
    nav = re.search(r'<nav class="polosa-menyu" aria-label="Разделы">(.*?)</nav>', t, re.S).group(1)
    return [(adres, nazvanie, bool(tek)) for adres, tek, nazvanie in
            re.findall(r'<a href="([^"]+)"( class="tekushchij" aria-current="page")?>([^<]+)</a>', nav)]


def vydelen(t: str) -> list[str]:
    return [n for _, n, tek in menyu(t) if tek]


@pytest.mark.parametrize("rol, parol, glavnaya, vse, podstranicy", [
    ("администратор", PAROL_ADMIN, "/spisok", "/otzyvy", ["/spisok/vse"]),
    ("управляющий", PAROL_UPRAV, "/upravlyayushchij", "/upravlyayushchij/vse",
     ["/upravlyayushchij/svyaz", "/upravlyayushchij/otzyvy?tema=x&vid=zhaloby",
      "/upravlyayushchij?period=god"]),
])
def test_01_vydelen_vernyj_punkt(klient, okruzhenie, rol, parol, glavnaya, vse, podstranicy):
    oid = dobavit_zadachu(okruzhenie["baza"])
    assert vojti(klient, 1, rol, parol).status_code == 303
    t = klient.get(glavnaya).text
    if rol == "администратор":
        # «Главная · Все отзывы»; /otvechennye ведёт во «Все отзывы» («Только мои ответы»)
        assert menyu(t) == [(glavnaya, "Главная", True), (vse, "Все отзывы", False)]
        assert vydelen(klient.get("/otvechennye", follow_redirects=True).text) == ["Все отзывы"]
    else:   # «Главная · Все отзывы» (прыжки - строкой ссылок на главной)
        assert menyu(t) == [(glavnaya, "Главная", True), (vse, "Все отзывы", False)]
    assert vydelen(klient.get(vse).text) == ["Все отзывы"]
    for adres in podstranicy:
        assert vydelen(klient.get(adres).text) == ["Главная"], adres
    k = klient.get(f"/otzyv/{oid}").text
    assert vydelen(k) == [] and len(menyu(k)) == 2                            # карточка - ни один не выделен
    for adres in (glavnaya, vse, f"/otzyv/{oid}"):
        nav = re.search(r'<nav class="polosa-menyu".*?</nav>', klient.get(adres).text, re.S).group(0)
        assert "Экран" not in nav and "Задачи" not in nav, adres


def test_02_stil_tekushchego(klient):
    from kabinet import nastrojki
    css = (nastrojki.KOREN / "kabinet" / "static" / "stil.css").read_text(encoding="utf-8")
    assert re.search(r"\.polosa-menyu a\.tekushchij \{ color: #fff; text-decoration: underline;", css)
