"""От числа - к этим отзывам. Список переходов:
1. гистограммы «За что хвалят» / «На что жалуются» - вся строка темы, включая «Общие слова»;
2. плитка «Опасные отзывы без ответа»; 3. плитка «Хорошие отзывы»;
4. «Просрочено сейчас» (управляющий и «За неделю» администратора); 5. «Пациент вышел на связь… из них вернулись»;
6. «Старых без ответа» (обе роли); 7. «За неделю» администратора: новых, старых отвечено, передано управляющему.
Каждый переход: число на экране == числу строк в открывшемся списке; чужая клиника в списки не попадает. Не ссылки: доли
«в срок», «выдано/взято сегодня N из 15», график «Отзывы по неделям» и его легенда."""
from __future__ import annotations

import html
import json
import re
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import obshchee

SEJCHAS = datetime(2026, 12, 10, 12, 0, tzinfo=obshchee.TZ)
KLINIKA_A, KLINIKA_B = 1, 2
PROSHLO = "2026-12-09T23:59:59+05:00"
NEDAVNO = "2026-12-08T10:00:00+05:00"
STROKA = re.compile(r'<a class="stroka stroka-upr(?: prosrochen)?" href="/otzyv/(\d+)"')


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


def nabor(baza, klinika: int) -> dict:
    """По два-три отзыва на каждый переход; у клиники Б - такие же (их в списках клиники А быть не должно)."""
    k = {"klinika_id": klinika}
    hor = dict(put="хороший", zvezd=5, **k)
    i = {
        "hor1": dobavit_zadachu(baza, tekst="Хороший ЛЕЧЕНИЕ", temy_pohvaly='["kachestvo_lecheniya"]', data="2026-12-05", **hor),
        "hor2": dobavit_zadachu(baza, tekst="Хороший СПАСИБО", temy_pohvaly='["bez_konkretiki"]', data="2026-12-06", **hor),
        "hor3": dobavit_zadachu(baza, tekst="Хороший ДВА", temy_pohvaly='["kachestvo_lecheniya", "bez_konkretiki"]',
                                data="2026-12-07", **hor),
        "och1": dobavit_zadachu(baza, tekst="Очередь ОДИН", temy='["ochered"]', temy_nazvaniya='["Очередь"]',
                                data="2026-12-04", **k),
        "och2": dobavit_zadachu(baza, tekst="Очередь ДВА", temy='["ochered"]', temy_nazvaniya='["Очередь"]',
                                data="2026-12-03", **k),
        "bez_temy": dobavit_zadachu(baza, tekst="Плохой без темы", data="2026-12-02", **k),
        "opas": dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Опасный", opasnyj='["ugroza"]',
                                kopiya_upr='["opasnyj"]', data="2026-12-09", **k),
        "prosr": dobavit_zadachu(baza, tekst="Просроченный", srok=PROSHLO, data="2026-12-08", **k),
        "staryj1": dobavit_zadachu(baza, tekst="Старый ОДИН", staryj=1, novyj=0, data="2026-10-01", **k),
        "staryj2": dobavit_zadachu(baza, tekst="Старый ДВА", staryj=1, novyj=0, data="2026-09-01", **k),
        "svyaz1": dobavit_zadachu(baza, tekst="Связь вернулся", obratilsya="da", itog_kod="vernulsya",
                                  obratilsya_kogda=NEDAVNO, data="2026-12-01", **k),
        "svyaz2": dobavit_zadachu(baza, tekst="Связь решили", obratilsya="da", itog_kod="resheno",
                                  obratilsya_kogda=NEDAVNO, data="2026-12-01", **k),
        "otv_nov": dobavit_zadachu(baza, tekst="Новый отвечен", status="otvechena", srok=PROSHLO, zakryto=NEDAVNO,
                                   opublikovano_kogda=NEDAVNO, zakryl="администратор", data="2026-12-07", **k),
        "otv_star": dobavit_zadachu(baza, tekst="Старый отвечен", staryj=1, novyj=0, status="otvechena", zakryto=NEDAVNO,
                                    opublikovano_kogda=NEDAVNO, zakryl="администратор", data="2026-10-02", **k),
        "peredat": dobavit_zadachu(baza, tekst="Передать управляющему", srok="2026-12-12T23:59:59+05:00",
                                   data="2026-12-09", **k),
    }
    return i


def vojti_kak(kl, rol: str, klinika: int = KLINIKA_A):
    kl.post("/vyhod")
    parol = PAROL_UPRAV if rol == "управляющий" else PAROL_ADMIN
    assert vojti(kl, klinika, rol, parol).status_code == 303


def ssylki_chisel(t: str, put: str) -> list[tuple[str, int]]:
    """(адрес, число на экране): числа-ссылки и строки гистограмм (число - в polosa-chislo внутри ссылки)."""
    itog = [(html.unescape(a), int(n)) for a, n in
            re.findall(rf'<a class="chislo-ssylka" href="({re.escape(put)}\?[^"]+)"[^>]*>(\d+)</a>', t)]
    itog += [(html.unescape(a), int(n)) for a, n in
             re.findall(rf'<a class="polosa-ssylka" href="({re.escape(put)}\?[^"]+)">.*?<span class="polosa-chislo">(\d+)</span>',
                        t, re.S)]
    return itog


def proverit(kl, ssylki, chuzhie: set[int]) -> set[str]:
    """Каждая ссылка: число == строкам списка, в заголовке то же число, чужих отзывов нет. -> какие vid проверены."""
    vidy = set()
    for adres, n in ssylki:
        f = kl.get(adres)
        assert f.status_code == 200, adres
        ids = [int(x) for x in STROKA.findall(f.text)]
        assert len(ids) == n, (adres, n, ids)
        assert re.search(rf'<h1 id="zagolovok-filtra">[^<]*\({n}\) — ', f.text), adres
        assert not set(ids) & chuzhie, adres
        vidy.add(re.search(r"vid=(\w*)", adres).group(1) if "vid=" in adres else "")
    return vidy


def test_upravlyayushchij_kazhdyj_perehod(kl, okruzhenie):
    baza = okruzhenie["baza"]
    i = nabor(baza, KLINIKA_A)
    chuzhie = set(nabor(baza, KLINIKA_B).values())
    vojti_kak(kl, "администратор")
    assert kl.post(f"/otzyv/{i['peredat']}/peredat", data={"kommentarij": "Посмотрите"}).status_code == 303
    vojti_kak(kl, "управляющий")
    for period in ("mesyac", "god"):
        t = kl.get(f"/upravlyayushchij?period={period}").text
        ssylki = ssylki_chisel(t, "/upravlyayushchij/otzyvy") + ssylki_chisel(t, "/upravlyayushchij/svyaz")
        vidy = proverit(kl, ssylki, chuzhie)
        # список переходов: всё это - ссылки (ячейки таблицы жалоб - прежние ссылки, тоже проверены)
        assert {"hvalyat", "hvalyat_obshchie", "zhaloby", "opasnye", "horoshie", "prosrocheno", "starye_ostalos",
                ""} <= vidy and "vernuli" not in vidy, (period, vidy)      # «из них вернулись» убрано
    t = kl.get("/upravlyayushchij").text
    # «Общие слова» - отзывы с bez_konkretiki (2), «Хорошие» - все хорошие периода (3); «Тема не определена» - tema=
    ob = [n for a, n in ssylki_chisel(t, "/upravlyayushchij/otzyvy") if "vid=hvalyat_obshchie" in a]
    assert ob == [2]
    assert [n for a, n in ssylki_chisel(t, "/upravlyayushchij/otzyvy") if "vid=horoshie" in a] == [3]
    assert any("tema=&" in a and "vid=zhaloby" in a for a, _ in ssylki_chisel(t, "/upravlyayushchij/otzyvy"))
    # не ссылки: график по неделям, его легенда, доли «в срок» и «ответили»
    nedeli = t[t.index('id="grafik-nedeli"'):t.index("</figure>", t.index('id="grafik-nedeli"'))]
    assert "<a " not in nedeli
    for kod in ("vovremya", "ohvat"):
        plitka = t[t.index(f'plitka-{kod}'):t.index("</div>\n    </div>", t.index(f'plitka-{kod}'))]
        assert "<a " not in plitka, kod
    rabota = t[t.index("<h3>Работа администратора</h3>"):t.index('id="svyaz-chisla"')]
    stroka_v_srok = rabota[rabota.index("Все новые: ответили в срок"):]
    assert "<a " not in stroka_v_srok[:stroka_v_srok.index("</p>")]
    # чужая клиника и чужая роль
    assert kl.get("/upravlyayushchij/otzyvy", params={"vid": "nichego"}).status_code == 404
    assert kl.get("/spisok/otzyvy", params={"vid": "prosrocheno"}).status_code == 403
    vojti_kak(kl, "администратор")
    assert kl.get("/upravlyayushchij/otzyvy", params={"vid": "opasnye"}).status_code == 403


def test_administrator_kazhdyj_perehod(kl, okruzhenie):
    baza = okruzhenie["baza"]
    i = nabor(baza, KLINIKA_A)
    chuzhie = set(nabor(baza, KLINIKA_B).values())
    vojti_kak(kl, "администратор")
    assert kl.post(f"/otzyv/{i['peredat']}/peredat", data={"kommentarij": "Посмотрите"}).status_code == 303
    vojti_kak(kl, "администратор", KLINIKA_B)                   # у клиники Б - своя передача (в списки А не попадает)
    kl.post(f"/otzyv/{max(chuzhie)}/peredat", data={"kommentarij": "Чужая"})
    vojti_kak(kl, "администратор")
    t = kl.get("/spisok").text
    ssylki = ssylki_chisel(t, "/spisok/otzyvy")
    vidy = proverit(kl, ssylki, chuzhie)
    assert {"prosrocheno", "starye_ostalos", "nedelya_novye", "nedelya_starye", "nedelya_peredano"} <= vidy, vidy
    chisla = dict((re.search(r"vid=(\w+)", a).group(1), n) for a, n in ssylki)
    assert chisla["nedelya_peredano"] == 1 and chisla["nedelya_novye"] == 1 and chisla["nedelya_starye"] == 1
    assert chisla["prosrocheno"] == 1
    # те же списки, что у управляющего: «Просрочено сейчас» и «Старых без ответа» совпадают у ролей
    vojti_kak(kl, "управляющий")
    u = kl.get("/upravlyayushchij").text
    chisla_u = dict((re.search(r"vid=(\w+)", a).group(1), n) for a, n in ssylki_chisel(u, "/upravlyayushchij/otzyvy")
                    if "vid=prosrocheno" in a or "vid=starye_ostalos" in a)
    assert chisla_u == {"prosrocheno": chisla["prosrocheno"], "starye_ostalos": chisla["starye_ostalos"]}
    # не ссылка: «Сегодня взято N из 15»; неизвестный вид - 404
    vojti_kak(kl, "администратор")
    t = kl.get("/spisok").text
    if "Сегодня взято" in t:
        hvost = t[t.index("Сегодня взято"):]
        assert "<a " not in hvost[:hvost.index("</span>")]          # лимит дня - у кнопки «Взять ещё»
    assert kl.get("/spisok/otzyvy", params={"vid": "'; DROP"}).status_code == 404
    v_srok = t[t.index('id="za-nedelyu"'):]
    assert '<a class="chislo-ssylka"' not in v_srok[v_srok.find("из них в срок"):v_srok.find("</div>", v_srok.find("из них в срок"))]


def test_nol_ne_ssylka(kl, okruzhenie):
    vojti_kak(kl, "управляющий")
    t = kl.get("/upravlyayushchij").text
    assert ssylki_chisel(t, "/upravlyayushchij/otzyvy") == [] and "chislo-ssylka" not in t
    vojti_kak(kl, "администратор")
    t = kl.get("/spisok").text
    assert ssylki_chisel(t, "/spisok/otzyvy") == []
    assert 'data-chislo="prosrocheno">0<' in t                                      # ноль - текстом
