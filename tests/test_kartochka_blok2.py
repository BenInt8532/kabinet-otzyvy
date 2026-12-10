"""Карточка отзыва: раскладка блоков и кнопка «Открыть на площадке».

- Вся информация по отзыву скомпонована на странице, «было → стало» и рекомендации - выпадающими блоками: шапка (не
  больше трёх меток, срок не дублируется) + «Что сделать» -> 1 отзыв (было → стало, комментарии свёрнуты) -> 2 ответ
  клиники на площадке -> 3 «Рекомендации к ответу» (раскрыт, пока задача открыта у своей роли) -> 4 действия -> 5
  «Пациент вышел на связь» (свёрнуто) -> 6 заметки. Служебные пометки таблицы тем не показываются.
- Кнопка «Открыть на площадке» рабочая: есть такой отзыв - переводит на него, нет - показывает ошибку; у демо -
  страница-заглушка кабинета.
"""
from __future__ import annotations

import re
import sqlite3
from contextlib import closing

import pytest

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import marshruty_kartochka as mk
from kabinet import obshchee


def admin(klient, klinika=1):
    assert vojti(klient, klinika, "администратор", PAROL_ADMIN).status_code == 303


def upr(klient, klinika=1):
    assert vojti(klient, klinika, "управляющий", PAROL_UPRAV).status_code == 303


def klinika(baza, klinika_id=1, **polya):
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        for pole, znachenie in polya.items():
            conn.execute(f"UPDATE kliniki SET {pole} = ? WHERE id = ?", (znachenie, klinika_id))   # pole - из теста


def knopka(t: str) -> tuple[str, str]:
    """(адрес, подсказка под кнопкой) «Открыть на площадке»."""
    m = re.search(r'<a class="b main" href="([^"]+)" target="_blank" rel="noopener noreferrer" data-ploshchadka>'
                  r'Открыть на площадке</a>', t)
    p = re.search(r'<p class="podskazka-ploshchadki">Открыть на площадке: ([^<]*)</p>', t)
    assert m, "нет кнопки «Открыть на площадке»"
    return m.group(1), (p.group(1) if p else "")


def rekomendacii_otkryty(t: str) -> bool:
    m = re.search(r'<details class="rekomendacii"( open)? id="rekomendacii">', t)
    assert m, "нет блока «Рекомендации: что писать, чего не писать»"
    return bool(m.group(1))


# ---------- порядок блоков ----------

@pytest.mark.parametrize("rol", ["администратор", "управляющий"])
def test_poryadok_blokov(klient, okruzhenie, rol):
    """Все блоки сразу: изменённый отзыв с ответом клиники на площадке, прежним ответом и комментариями 2ГИС."""
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, zvezd=1, bylo_zvezd=4, bylo_tekst="Было неплохо", bylo_data="2026-11-20",
                          pl_data="2026-11-21", pl_tekst="Спасибо за отзыв ОТВЕТ-ПЛ", zadacha_obratilsya="Позвонить")
    with closing(sqlite3.connect(str(baza))) as conn, conn:
        conn.execute("INSERT INTO otvety_pl_istoriya (otzyv_id, pl_tekst, pl_data, prichina, kogda) VALUES (?, ?, ?, ?, ?)",
                     (oid, "Прежний ответ ПРЕЖН", "2026-11-19", "zamenen", "2026-11-21T10:00:00+05:00"))
    (admin if rol == "администратор" else upr)(klient)
    t = klient.get(f"/otzyv/{oid}").text
    # слева - отзыв (тёмный фон), справа - работа
    poryadok = ['<div class="darkband">', '<aside class="kolonka-otzyv">', '<section class="blok-otzyv">',
                '<details class="izmenenie-otzyva', '<section class="blok-otvet-ploshchadki">', "ОТВЕТ-ПЛ",
                "<summary>Прежние ответы клиники на площадке (1)</summary>", '<section class="svyaz-blok" id="obratilsya">',
                "</aside>", '<div class="kolonka-rabota">', "<h4>Что сделать</h4>", '<details class="rekomendacii"',
                "<h4>Что писать</h4>", "<h4>Чего не писать</h4>", "<h4>Вариант ответа</h4>",
                ">Открыть на площадке</a>", "<summary>Заметки (не публикуются)</summary>"]   # рекомендации над ответом
    mesta = [t.index(m) for m in poryadok]
    assert mesta == sorted(mesta), list(zip(poryadok, mesta))
    # «Автор изменил отзыв» свёрнуто; таблица «Было / Стало»: оценка строкой, текст - «было» над «стало»
    izm = re.search(r'<details class="izmenenie-otzyva[^"]*" id="izmenenie">\s*<summary>(.*?)</summary>(.*?)</details>',
                    t, re.S)
    assert izm and izm.group(1) == "Автор изменил отзыв"
    telo = izm.group(2)
    assert "<th>Оценка</th>" in telo and "★★★★☆ 4" in telo and "★☆☆☆☆ 1" in telo
    assert telo.index("Было (20.11.2026)") < telo.index("Стало (") and "«Было неплохо»" in telo
    assert telo.index('<div class="bylo">') < telo.index('<div class="stalo">')
    # блоков прежней карточки нет
    for staroe in ("Что важно", "Проверка черновика", "В черновике нарушений нет", "Действия управляющего",
                   '<div class="side">', 'class="cols"', "было → стало"):      # «Рекомендации к ответу» - снова
        assert staroe not in t, staroe


def test_shapka_ne_bolshe_treh_metok_i_bez_sroka(klient, okruzhenie):
    """Шапка: вид, срочность без даты («Просрочено»), «Автор написал снова…»; «ИИ не обработал» и «Неподтверждённый на
    2ГИС» - строкой в блоке отзыва; срок - только в «Что сделать»."""
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, srok="2026-01-02T23:59:59+05:00", ne_razobran=1, nepodtverzhden=1, zvezd=1,
                          bylo_zvezd=4, bylo_tekst="Было неплохо", pl_data="2026-01-01", pl_tekst="Спасибо")
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    shapka = t[t.index('<div class="darkband">'):t.index('<div class="kartochka-kolonki">')]
    metki_shapki = re.findall(r'<(?:span|a) class="prio [^"]*"[^>]*>([^<]*)</(?:span|a)>', shapka)
    assert metki_shapki == ["Плохой отзыв", "Просрочено", "Автор изменил отзыв · 4★ → 1★"]
    assert "Просрочено с" not in shapka and "Ответить до" not in shapka
    sdelat = t[t.index("<h4>Что сделать</h4>"):t.index('<section class="blok chernovik-blok">')]
    assert "Просрочено с 03.01" in sdelat
    otzyv = t[t.index('<section class="blok-otzyv">'):]
    assert otzyv.index("ИИ не обработал") < otzyv.index("</section>")
    assert otzyv.index("Неподтверждённый на 2ГИС") < otzyv.index("</section>")


# ---------- «Рекомендации к ответу»: раскрыт / свёрнут ----------

def test_rekomendacii_vsegda_svernuty(klient, okruzhenie):
    """Справа: черновик первым, сразу под ним кнопки, рекомендации свёрнуты - у обеих ролей и
    при любом статусе (было: раскрыты, пока задача открыта)."""
    baza = okruzhenie["baza"]
    otkryta = dobavit_zadachu(baza)
    korotkij = dobavit_zadachu(baza, status="korotkij_opublikovan", srok_polnyj="2026-12-30T23:59:59+05:00",
                               korotkij_opublikovan_kogda="2026-12-01T10:00:00+05:00")
    otvechena = dobavit_zadachu(baza, status="otvechena", zakryl="администратор",
                                opublikovano_kogda="2026-12-01T10:00:00+05:00")
    bez_otveta = dobavit_zadachu(baza, status="otvechena", zakryl=obshchee.ZAKRYL_NE_NUZHEN, put="не про нас",
                                 ne_pro_nas=1, otvet="", zakryto="2026-12-01T10:00:00+05:00")
    peredana = dobavit_zadachu(baza, status="peredana", peredal="администратор", peredano_kogda="2026-12-01T09:00:00+05:00",
                               peredano_kommentarij="Пусть решит управляющий")
    u_upr = dobavit_zadachu(baza, komu="upravlyayushchij", opasnyj='["vred"]')
    vse = (otkryta, korotkij, otvechena, bez_otveta, peredana, u_upr)
    admin(klient)
    for oid in vse:
        assert not rekomendacii_otkryty(klient.get(f"/otzyv/{oid}").text), oid
    t = klient.get(f"/otzyv/{bez_otveta}").text
    assert "Закрыто без ответа: отзыв не про клинику" in t[t.index("<h4>Вариант ответа</h4>"):]
    klient.post("/vyhod")
    upr(klient)
    for oid in vse:
        assert not rekomendacii_otkryty(klient.get(f"/otzyv/{oid}").text), oid


# ---------- служебные подсказки таблицы тем ----------

def test_sluzhebnye_podskazki_skryty(klient, okruzhenie):
    baza = okruzhenie["baza"]
    tolko = dobavit_zadachu(baza, podskazka="без задачи — статистика")
    smeshannaya = dobavit_zadachu(baza, podskazka="нельзя: карту не править; не угадывать автора. без задачи — статистика")
    hvost = dobavit_zadachu(baza, podskazka="исправить карточки всех площадок — задача с отметкой «сделано»")
    obychnaya = dobavit_zadachu(baza, podskazka="посмотреть расписание врача в тот день")
    admin(klient)
    for oid in (tolko, smeshannaya, hvost, obychnaya):
        t = klient.get(f"/otzyv/{oid}").text
        for sluzhebnoe in ("без задачи", "статистика", "задача с отметкой", "«сделано»"):
            assert sluzhebnoe not in t, (oid, sluzhebnoe)
    # подсказка-действие темы - «Разобраться: …» в «Что сделать»
    assert "Разобраться: нельзя: карту не править; не угадывать автора.</div>" in klient.get(f"/otzyv/{smeshannaya}").text
    assert "Разобраться: исправить карточки всех площадок.</div>" in klient.get(f"/otzyv/{hvost}").text
    assert "Разобраться: посмотреть расписание врача в тот день.</div>" in klient.get(f"/otzyv/{obychnaya}").text
    with closing(sqlite3.connect(str(baza))) as conn:                          # данные не правятся
        assert conn.execute("SELECT podskazka FROM razbor WHERE otzyv_id = ?", (tolko,)).fetchone()[0] == \
            "без задачи — статистика"


def test_bez_sluzhebnogo():
    assert mk.bez_sluzhebnogo("без задачи — статистика") == ""
    assert mk.bez_sluzhebnogo("решить вручную; суть копится") == ""
    assert mk.bez_sluzhebnogo("кнопка «не отвечать» с причиной") == ""
    assert mk.bez_sluzhebnogo("уточнить у ресепшена, где сбой") == "уточнить у ресепшена, где сбой"


# ---------- кнопка «Открыть на площадке» ----------

def test_knopka_ssylka_na_otzyv(klient, okruzhenie):
    baza = okruzhenie["baza"]
    klinika(baza, url_otzyvov="https://2gis.kz/almaty/firm/70000001012345678/tab/reviews")
    oid = dobavit_zadachu(baza, nomer_otzyva="123456789")
    admin(klient)
    adres, podskazka = knopka(klient.get(f"/otzyv/{oid}").text)
    assert adres == "https://2gis.kz/almaty/firm/70000001012345678/tab/reviews/review/123456789"
    assert podskazka == "откроется этот отзыв на площадке"


def test_knopka_stranica_kliniki_s_datoj(klient, okruzhenie):
    baza = okruzhenie["baza"]
    god = obshchee.seychas().year
    oid = dobavit_zadachu(baza, data=f"{god}-01-05")
    staryj = dobavit_zadachu(baza, data=f"{god - 1}-03-07")
    admin(klient)
    assert knopka(klient.get(f"/otzyv/{oid}").text) == (
        "https://example.test/a", "откроется страница отзывов клиники — найдите отзыв от 05.01")
    assert knopka(klient.get(f"/otzyv/{staryj}").text)[1].endswith(f"найдите отзыв от 07.03.{god - 1}")


def test_knopka_bez_ssylki_zaglushka(klient, okruzhenie):
    baza = okruzhenie["baza"]
    klinika(baza, url_otzyvov="")
    god = obshchee.seychas().year
    oid = dobavit_zadachu(baza, data=f"{god}-02-09", tekst="Текст отзыва БЕЗ-ССЫЛКИ")
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert knopka(t) == (f"/otzyv/{oid}/ploshchadka", "")
    assert "ссылка не найдена" not in t and "neaktivnaya" not in t                  # кнопка выглядит рабочей
    z = klient.get(f"/otzyv/{oid}/ploshchadka")
    assert z.status_code == 200
    assert "Ссылка на этот отзыв не найдена — откройте площадку и найдите отзыв от 09.02" in z.text
    assert "Текст отзыва БЕЗ-ССЫЛКИ" in z.text and f'href="/otzyv/{oid}">Вернуться к отзыву</a>' in z.text
    assert "Демо" not in z.text


def test_knopka_yandeks_ne_vedet_na_2gis(klient, okruzhenie):
    """У клиники в базе один адрес отзывов - 2ГИС; отзыву Яндекса он не подходит - страница-заглушка."""
    baza = okruzhenie["baza"]
    klinika(baza, url_otzyvov="https://2gis.kz/almaty/firm/70000001012345678/tab/reviews")
    oid = dobavit_zadachu(baza, ploshchadka="Яндекс")
    admin(klient)
    assert knopka(klient.get(f"/otzyv/{oid}").text)[0] == f"/otzyv/{oid}/ploshchadka"


@pytest.mark.parametrize("ploshchadka, gde", [("2ГИС", "на 2ГИС"), ("Яндекс", "в Яндекс Картах")])
def test_knopka_demo_klinika(klient, okruzhenie, ploshchadka, gde):
    baza = okruzhenie["baza"]
    klinika(baza, kod="test-clinic")                       # выдуманная клиника демо (kliniki.json)
    oid = dobavit_zadachu(baza, ploshchadka=ploshchadka, zvezd=2, data="2026-11-30", tekst="Долго ждали ТЕКСТ-ЗГ")
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert knopka(t) == (f"/otzyv/{oid}/ploshchadka", "")
    assert "демо" not in re.sub(r"<[^>]+>", " ", t).lower()                        # в карточке слова «демо» нет
    z = klient.get(f"/otzyv/{oid}/ploshchadka").text
    assert f"<h1>Демо: здесь откроется отзыв {gde}</h1>" in z
    assert ("В демо-версии клиника выдуманная, поэтому отзыва на площадке нет. В рабочей версии кнопка открывает этот "
            "отзыв на площадке — там вставляют ответ, потом в кабинете нажимают «Опубликовал».") in z
    assert "30.11.2026" in z and "★★☆☆☆ 2 из 5" in z and "Долго ждали ТЕКСТ-ЗГ" in z
    assert f'href="/otzyv/{oid}">Вернуться к отзыву</a>' in z
    assert "–" not in z                                                             # без «–»


def test_zaglushka_tolko_svoej_klinike(klient, okruzhenie):
    baza = okruzhenie["baza"]
    klinika(baza, kod="test-clinic")
    oid = dobavit_zadachu(baza)
    chuzhoj = dobavit_zadachu(baza, klinika_id=2)
    r = klient.get(f"/otzyv/{oid}/ploshchadka")                          # не вошедший
    assert r.status_code in (303, 401, 403) and "Демо" not in r.text
    admin(klient)
    assert klient.get(f"/otzyv/{oid}/ploshchadka").status_code == 200
    assert klient.get(f"/otzyv/{chuzhoj}/ploshchadka").status_code == 404
    klient.post("/vyhod")
    upr(klient)
    assert klient.get(f"/otzyv/{oid}/ploshchadka").status_code == 200
    assert klient.get(f"/otzyv/{chuzhoj}/ploshchadka").status_code == 404


def test_zaglushka_pri_ssylke_perenapravlyaet(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"])
    admin(klient)
    r = klient.get(f"/otzyv/{oid}/ploshchadka")
    assert r.status_code == 303 and r.headers["location"] == "https://example.test/a"


def test_dejstviya_upravlyayushchego_v_bloke_dejstvij(klient, okruzhenie):
    """У управляющего «Опубликовал», «Передать администратору», «Проверьте» и «Пациент вышел на связь» - внутри блока
    «Действия», без отдельного заголовка «Действия управляющего»; кнопка одна - «Просмотрено»."""
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, status="otvechena", zakryl="администратор", kopiya_upr='["grubost"]',
                          opublikovano_kogda=obshchee.seychas().isoformat(timespec="seconds"), obratilsya="da")
    upr(klient)
    t = klient.get(f"/otzyv/{oid}").text
    # у управляющего та же раскладка; его блок - внизу правой колонки, перед заметками
    prava = t[t.index('<div class="kolonka-rabota">'):t.index('<details open class="zametki"')]
    for chast in ('<summary class="b">Передать администратору</summary>', "<h4>Проверьте ответ администратора</h4>", ">Просмотрено</button>",
                  "<h4>Пациент вышел на связь</h4>", ">Просмотрено</button>"):
        assert chast in prava, chast
    assert prava.index("Передать администратору") < prava.index('<section class="blok blok-upr" id="prosmotreno-upr">')
    # одна кнопка «Просмотрено» вместо «Проверил» и «Видел» - и на проверке, и при связи; тёмная
    assert "Действия управляющего" not in t and t.count(">Просмотрено</button>") == 1
    assert '<button type="submit" class="b main">Просмотрено</button>' in prava
    assert ">Проверил</button>" not in t and ">Видел</button>" not in t
