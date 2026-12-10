"""Подпись «Ответить» управляющего - пять частей и строки для сведения; «Все отзывы»
администратора с «Только мои ответы» - по дате ответа; страницы «Сотрудники» больше нет."""
from __future__ import annotations

import json
import re
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from ekran_upr import razdel, schet, stroki_ids, svedeniya
from kabinet import obshchee

SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)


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


# ---------- 1. «Ответить» = пять частей; срочные и переданные опасные - строки для сведения ----------

def test_otvetit_pyat_chastej_i_stroki_dlya_svedeniya(kl, okruzhenie):
    baza = okruzhenie["baza"]
    dobavit_zadachu(baza, komu="upravlyayushchij", opasnyj='["vred"]', kopiya_upr='["opasnyj"]', data="2026-12-09")
    peredam = dobavit_zadachu(baza, komu="upravlyayushchij", opasnyj='["ugroza"]', kopiya_upr='["opasnyj"]', data="2026-12-09")
    ot_admina = dobavit_zadachu(baza, status="peredana", peredal="администратор", data="2026-12-08",
                                peredano_kogda="2026-12-09T09:00:00+05:00", peredano_kommentarij="Причина")
    srochnyj = dobavit_zadachu(baza, pomoshch_seychas=1, srok="2026-12-10T23:59:59+05:00", data="2026-12-10")
    otvechen = dobavit_zadachu(baza, pomoshch_seychas=1, data="2026-12-08", status="otvechena", zakryl="администратор",
                               zakryto="2026-12-09T10:00:00+05:00", opublikovano_kogda="2026-12-09T10:00:00+05:00")
    assert vojti(kl, 1, "управляющий", PAROL_UPRAV).status_code == 303
    assert kl.post(f"/upravlyayushchij/otzyv/{peredam}/peredat", data={"kommentarij": "Позвоните"}).status_code == 303
    t = kl.get("/upravlyayushchij").text
    podpis = re.search(r'<p class="podpis-mut razbivka">([^<]+)</p>', t).group(1)
    assert podpis == "опасных: 1 · переданы вам администратором: 1"
    # число на кнопке = сумма частей подписи = строки «Ответить»; срочные и переданные опасные в него не входят
    assert schet(t, "otvetit") == sum(int(n) for n in re.findall(r": (\d+)", podpis)) == len(stroki_ids(t, "otvetit")) == 2
    assert ot_admina in stroki_ids(t, "otvetit") and srochnyj not in stroki_ids(t, "otvetit")
    sr, op = svedeniya(t, "srochnye-u-admina"), svedeniya(t, "opasnye-u-admina")
    # «<название>: N» без скобки, N и список - только ещё без ответа
    assert ">Нужна срочная помощь у администратора: 1</summary>" in sr
    assert f'href="/otzyv/{srochnyj}"' in sr and f'href="/otzyv/{otvechen}"' not in sr
    assert ">Опасных у администратора (вы передали): 1</summary>" in op and f'href="/otzyv/{peredam}"' in op
    # строки для сведения - серые (podpis-mut), не красные; лежат под подписью «Ответить»
    assert '<summary class="podpis-mut">Нужна срочная помощь' in t
    assert t.index('class="podpis-mut razbivka"') < t.index('id="svedeniya-srochnye-u-admina"') < t.index('id="spisok-zhaloby"')
    # строка ссылок: «Ответить N» = числу в заголовке части
    nav = t[t.index('id="ssylki-razdelov"'):t.index("</nav>", t.index('id="ssylki-razdelov"'))]
    assert re.search(r'data-razdel="otvetit">[^<]*<span class="ssylka-chislo">2</span>', nav)


def test_stroki_dlya_svedeniya_ne_vidny_pri_nule(kl, okruzhenie):
    dobavit_zadachu(okruzhenie["baza"], komu="upravlyayushchij", opasnyj='["vred"]', kopiya_upr='["opasnyj"]', data="2026-12-09")
    assert vojti(kl, 1, "управляющий", PAROL_UPRAV).status_code == 303
    t = kl.get("/upravlyayushchij").text
    assert svedeniya(t, "srochnye-u-admina") == "" and svedeniya(t, "opasnye-u-admina") == ""
    assert "у администратора" not in razdel(t, "otvetit")


# ---------- 2. «Только мои ответы» - период по дню ответа ----------

def _moi(baza):
    davnij = dobavit_zadachu(baza, tekst="ДАВНИЙ отзыв, ответ сегодня", data="2026-08-01", status="otvechena",
                             zakryl="администратор", zakryto="2026-12-10T09:15:00+05:00",
                             opublikovano_kogda="2026-12-10T09:15:00+05:00")
    svezhij_staryj_otvet = dobavit_zadachu(baza, tekst="СВЕЖИЙ отзыв", data="2026-12-01", status="otvechena",
                                           zakryl="администратор", zakryto="2026-09-01T10:00:00+05:00",
                                           opublikovano_kogda="2026-09-01T10:00:00+05:00")
    return davnij, svezhij_staryj_otvet


def test_tolko_moi_po_date_otveta(kl, okruzhenie):
    davnij, svezhij = _moi(okruzhenie["baza"])
    assert vojti(kl, 1, "администратор", PAROL_ADMIN).status_code == 303
    t = kl.get("/otzyvy?moi=1").text                                  # последние 30 дней - по дню ответа
    assert f'href="/otzyv/{davnij}"' in t and f'href="/otzyv/{svezhij}"' not in t
    assert "ответил 10.12 09:15" in t
    assert "(по дате ответа)" in t and '<label for="vse-s">Ответ с</label>' in t
    t = kl.get("/otzyvy?moi=1&s=2026-08-25&po=2026-09-05").text
    assert f'href="/otzyv/{svezhij}"' in t and f'href="/otzyv/{davnij}"' not in t and "ответил 01.09 10:00" in t


def test_bez_filtra_kak_ran_she_po_date_otzyva(kl, okruzhenie):
    davnij, svezhij = _moi(okruzhenie["baza"])
    assert vojti(kl, 1, "администратор", PAROL_ADMIN).status_code == 303
    t = kl.get("/otzyvy").text
    assert f'href="/otzyv/{svezhij}"' in t and f'href="/otzyv/{davnij}"' not in t
    assert "ответил " not in t and "(по дате ответа)" not in t and '<label for="vse-s">Отзыв с</label>' in t


# ---------- 7. страницы «Сотрудники» нет, раздел на главной остаётся ----------

def test_stranicy_sotrudniki_net(kl):
    assert vojti(kl, 1, "управляющий", PAROL_UPRAV).status_code == 303
    assert kl.get("/upravlyayushchij/sotrudniki").status_code == 404
    t = kl.get("/upravlyayushchij").text
    assert 'id="spisok-sotrudniki"' in t and "/upravlyayushchij/sotrudniki" not in t


# ---------- 3. подсказки тем обычным языком; служебные по-прежнему не показываются ----------

def test_podskazki_tem_obychnym_yazykom():
    from pathlib import Path
    from kabinet import marshruty_kartochka
    t = json.loads((Path(__file__).resolve().parents[1] / "cepochka" / "tablicy" / "tablica-v5.json").read_text(encoding="utf-8"))
    for kod, tema in t["temy"].items():
        p = tema["podskazka"]
        assert p[:1].isupper(), kod
        for zapret in ("→", "сюда", "решение 4", "решение 3", "varianty_", "/", "[пропуск"):
            assert zapret not in p, (kod, zapret)
    b = marshruty_kartochka.bez_sluzhebnogo
    for kod in ("dorogo", "drugoe", "ne_zhaloba"):                 # служебные - как и раньше, не показываются
        assert b(t["temy"][kod]["podskazka"]) == "", kod
    assert b(t["temy"]["grafik"]["podskazka"]) == "Исправьте карточки клиники на всех площадках"
    assert b(t["temy"]["vrach_ne_obyasnil"]["podskazka"]) == "Попросите врача объяснить, что произошло"
    assert "К этой теме" not in b(t["temy"]["obeshchali_ne_to"]["podskazka"])
