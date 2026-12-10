"""План 01-03, задача 1: карточка отзыва и её действия (правка, «Опубликовал» в два этапа, передача, итог)."""
from __future__ import annotations

import html
import re
import sqlite3
from contextlib import closing
from datetime import datetime

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import obshchee

KLINIKA_A, KLINIKA_B = 1, 2


def zapros(baza, sql, *args):
    with closing(sqlite3.connect(str(baza))) as conn:
        return conn.execute(sql, args).fetchall()


def admin(klient, klinika=KLINIKA_A):
    assert vojti(klient, klinika, "администратор", PAROL_ADMIN).status_code == 303


def bez_form_administratora(tekst_html: str, otzyv_id: int) -> None:
    """Адреса форм администратора - action="/otzyv/{id}/..." (кавычка перед первым слэшем: формы управляющего ведут на
    /upravlyayushchij/otzyv/..., это другие адреса).

    «Изменить» (/otzyv/{id}/izmenit) общая: управляющий тоже правит черновик -
    её наличие проверяют сами тесты. «Обратился» (/otzyv/{id}/obratilsya) тоже общая: у плохих и опасных форма
    показывается обеим ролям всегда."""
    for deistvie in ("opublikoval", "peredat"):
        assert f'action="/otzyv/{otzyv_id}/{deistvie}"' not in tekst_html, deistvie


def chernovik_iz(tekst_html: str) -> str:
    m = re.search(r"<textarea[^>]*data-chernovik[^>]*>(.*?)</textarea>", tekst_html, re.S)
    assert m, "в карточке нет textarea с data-chernovik"
    return html.unescape(m.group(1)).lstrip("\n")


def test_01_bloki_rekomendacii_i_chernovik(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], tekst="Полный текст жалобы ПЛ-1", podskazka="Извинитесь коротко ПЛ-1",
                          obrazec="Образец ответа ПЛ-1", otvet="Черновик ПЛ-1", temy_nazvaniya='["Ожидание"]')
    admin(klient)
    r = klient.get(f"/otzyv/{oid}")
    assert r.status_code == 200
    # «Рекомендации к ответу» - свёрнуты, прямо над «Вариантом ответа»; подсказка-действие темы - «Разобраться: …» в
    # «Что сделать»; блоков «Что важно» и «Проверка черновика» нет
    for tekst in ("<summary>Рекомендации к ответу</summary>", "Что писать", "Чего не писать", "Вариант ответа",
                  "Полный текст жалобы ПЛ-1", "Разобраться: извинитесь коротко ПЛ-1."):
        assert tekst in r.text
    for tekst in ("Что важно", "Проверка черновика", "Особых указаний нет"):
        assert tekst not in r.text, tekst
    assert "Образец ответа ПЛ-1" not in r.text           # образец на экране не показывается
    assert chernovik_iz(r.text) == "Черновик ПЛ-1"
    assert "В черновике нарушений нет" not in r.text and "narusheniya-chernovika" not in r.text   # нарушений нет - ничего
    assert '<details class="rekomendacii" id="rekomendacii">' in r.text      # свёрнуты всегда
    assert r.text.index('<details class="rekomendacii"') < r.text.index("<h4>Вариант ответа</h4>")


def test_02_pometki_proverki_pravil(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], narusheniya='["obeshchanie", "kontakt"]',
                          pometki='["проверка правил: contact, obeshchanie — позвоните нам по номеру 555"]')
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert "есть обещание" in t and "есть контакты" in t
    assert "позвоните нам по номеру 555" in t
    assert "В черновике нарушений нет" not in t
    # нарушения - красным списком сразу под черновиком
    i = t.index('class="narusheniya-chernovika"')
    assert t.index("data-chernovik") < i and "есть обещание" in t[i:i + 400]


def test_03_ne_razobran_preduprezhdenie(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], ne_razobran=1, pometki='["не разобран: GigaChat не ответил"]')
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert "ИИ не обработал" in t and "Автоматический разбор не сработал" in t and "GigaChat" not in t.split("<main")[1].split("model-razbora")[0].replace("GigaChat не ответил", "")


def test_04_izmenit_sohranyaetsya_i_kopiruetsya(klient, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, otvet="Старый черновик")
    admin(klient)
    r = klient.post(f"/otzyv/{oid}/izmenit", data={"tekst": "  Новый текст ответа  "})
    assert r.status_code == 303 and r.headers["location"] == f"/otzyv/{oid}"
    assert chernovik_iz(klient.get(f"/otzyv/{oid}").text) == "Новый текст ответа"
    tekst_admin, izmeneno = zapros(baza, "SELECT tekst_admin, izmeneno FROM otvety WHERE otzyv_id = ?", oid)[0]
    assert tekst_admin == "Новый текст ответа" and izmeneno
    assert "data-izmenit" in klient.get(f"/otzyv/{oid}").text and "data-kopirovat" in klient.get(f"/otzyv/{oid}").text


def test_05_izmenit_pustoj_ili_dlinnyj_tekst(klient, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, otvet="Прежний черновик")
    admin(klient)
    for tekst in ("   ", "я" * 4001):
        r = klient.post(f"/otzyv/{oid}/izmenit", data={"tekst": tekst})
        assert r.status_code == 400
        assert "Текст ответа пуст или слишком длинный" in r.text
    assert zapros(baza, "SELECT tekst_admin FROM otvety WHERE otzyv_id = ?", oid)[0][0] is None
    assert chernovik_iz(klient.get(f"/otzyv/{oid}").text) == "Прежний черновик"


def test_06_opublikoval_dva_etapa(klient, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, korotkij="Короткий ответ ДВА", otvet="Полный ответ ДВА подробный",
                          srok="2026-12-02T23:59:00+05:00", srok_polnyj="2026-12-04T23:59:00+05:00")
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert chernovik_iz(t) == "Короткий ответ ДВА"
    assert "Полный ответ ДВА подробный" in t and ">Опубликовал короткий</button>" in t
    klient.post(f"/otzyv/{oid}/izmenit", data={"tekst": "Короткий ответ ДВА, поправлен"})
    # первый этап: короткий опубликован, задача остаётся со сроком полного
    r = klient.post(f"/otzyv/{oid}/opublikoval")
    assert r.status_code == 303 and r.headers["location"] == f"/otzyv/{oid}"
    status, kogda, zakryto = zapros(baza, "SELECT status, korotkij_opublikovan_kogda, zakryto FROM zadachi WHERE otzyv_id = ?", oid)[0]
    assert status == "korotkij_opublikovan" and kogda and zakryto is None
    assert zapros(baza, "SELECT tekst_admin FROM otvety WHERE otzyv_id = ?", oid)[0][0] is None
    t = klient.get(f"/otzyv/{oid}").text
    assert chernovik_iz(t) == "Полный ответ ДВА подробный"
    # второй этап закрывает задачу
    r = klient.post(f"/otzyv/{oid}/opublikoval")
    assert r.status_code == 303 and r.headers["location"] == "/spisok"
    status, kogda, zakryto = zapros(baza, "SELECT status, opublikovano_kogda, zakryto FROM zadachi WHERE otzyv_id = ?", oid)[0]
    assert status == "otvechena" and kogda and zakryto


def test_07_opublikoval_odin_etap_i_bez_otveta(klient, okruzhenie):
    baza = okruzhenie["baza"]
    obychnaya = dobavit_zadachu(baza, otvet="Обычный ответ")
    bez_otveta = dobavit_zadachu(baza, put="не про нас", ne_pro_nas=1, otvet="", zadacha_tekst="Не отвечать, отзыв не про нас")
    admin(klient)
    t = klient.get(f"/otzyv/{bez_otveta}").text
    # вместо «Сделано» - «Закрыть без ответа»; «Опубликовал» у такого отзыва нет и не закрывает его
    assert "Закрыть без ответа" in t and "Не отвечать, отзыв не про нас" in t and "Сделано" not in t
    assert f'action="/otzyv/{bez_otveta}/opublikoval"' not in t
    r = klient.post(f"/otzyv/{obychnaya}/opublikoval")
    assert r.status_code == 303 and r.headers["location"] == "/spisok"
    assert zapros(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", obychnaya)[0][0] == "otvechena"
    r = klient.post(f"/otzyv/{bez_otveta}/opublikoval")
    assert r.status_code == 303 and zapros(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", bez_otveta)[0][0] == "otkryta"
    r = klient.post(f"/otzyv/{bez_otveta}/otvet-ne-nuzhen")
    assert r.status_code == 303 and r.headers["location"] == "/spisok"
    assert zapros(baza, "SELECT status, zakryl FROM zadachi WHERE otzyv_id = ?", bez_otveta)[0] == ("otvechena", "ответ не нужен")


def test_08_peredat_trebuet_kommentarij(klient, okruzhenie, monkeypatch):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="Отзыв для передачи")
    admin(klient)
    r = klient.post(f"/otzyv/{oid}/peredat", data={"kommentarij": "   "})
    assert r.status_code == 400 and "Напишите, почему передаёте" in r.text
    assert zapros(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0][0] == "otkryta"

    monkeypatch.setattr(obshchee, "seychas", lambda: datetime(2026, 12, 1, 10, 30, tzinfo=obshchee.TZ))
    r = klient.post(f"/otzyv/{oid}/peredat", data={"kommentarij": "Пациент угрожает судом"})
    assert r.status_code == 303 and r.headers["location"] == "/spisok?peredano=1"       # сообщение
    assert "Передано управляющему: 1 отзыв" in klient.get(r.headers["location"]).text
    status, peredal, kogda, komm = zapros(
        baza, "SELECT status, peredal, peredano_kogda, peredano_kommentarij FROM zadachi WHERE otzyv_id = ?", oid)[0]
    assert (status, peredal, komm) == ("peredana", "администратор", "Пациент угрожает судом") and kogda
    t = klient.get(f"/otzyv/{oid}").text
    # кто передал - словами; «Что сделать» без роли впереди
    assert "Администратор передал управляющему" in t and "Пациент угрожает судом" in t and "01.12 10:30" in t
    assert "У управляющего" in t and "Администратор: Сейчас" not in t  # «У управляющего» (было «Передан управляющему» / «Сейчас у управляющего»)
    assert "/opublikoval" not in t and "/peredat" not in t           # действий больше нет
    spisok = klient.get("/spisok").text                               # в списке строка, причина - в карточке
    assert f'href="/otzyv/{oid}"' in spisok[spisok.index("Вы передали управляющему"):]
    assert "Пациент угрожает судом" not in spisok
    # повторное «Опубликовал» по прямой ссылке переданный отзыв не закрывает
    klient.post(f"/otzyv/{oid}/opublikoval")
    assert zapros(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0][0] == "peredana"


def test_08b_peredat_teksty_oshibok(klient, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, tekst="Отзыв для передачи")
    zakrytaya = dobavit_zadachu(baza, tekst="Закрытый отзыв", status="otvechena")
    admin(klient)
    # комментарий длиннее 1000 знаков - тот же текст, что у управляющего
    r = klient.post(f"/otzyv/{oid}/peredat", data={"kommentarij": "а" * 1001})
    assert r.status_code == 400 and "Комментарий длиннее 1000 знаков" in r.text
    assert "Напишите, почему передаёте" not in r.text
    assert zapros(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", oid)[0][0] == "otkryta"
    # ровно 1000 знаков - передаётся
    r = klient.post(f"/otzyv/{oid}/peredat", data={"kommentarij": "а" * 1000})
    assert r.status_code == 303
    # повторная передача уже переданной задачи - говорит, что передана, а не закрыта
    r = klient.post(f"/otzyv/{oid}/peredat", data={"kommentarij": "Ещё раз"})
    assert r.status_code == 409 and "Задача уже передана управляющему" in r.text
    assert "уже закрыта" not in r.text
    # действительно закрытая задача - прежний текст
    assert zapros(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", zakrytaya)[0][0] == "otvechena"
    r = klient.post(f"/otzyv/{zakrytaya}/peredat", data={"kommentarij": "Передаю"})
    assert r.status_code == 409 and "Задача уже закрыта, передать её нельзя" in r.text


def test_09_obratilsya_sohranyaetsya(klient, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, zadacha_obratilsya="если пациент обратится — довести до решения")
    bez_zadachi = dobavit_zadachu(baza, put="хороший", zvezd=5)
    plohoj_bez_teksta = dobavit_zadachu(baza)
    admin(klient)
    # блок называется «Пациент вышел на связь» (было «Если пациент обратится»)
    assert 'id="obratilsya"' in klient.get(f"/otzyv/{oid}").text          # переключатель
    # у хорошего без текста «если пациент обратится» формы нет, у плохого - всегда
    assert 'id="obratilsya"' not in klient.get(f"/otzyv/{bez_zadachi}").text
    assert f'action="/otzyv/{plohoj_bez_teksta}/obratilsya"' in klient.get(f"/otzyv/{plohoj_bez_teksta}").text
    assert klient.post(f"/otzyv/{oid}/obratilsya", data={"obratilsya": "xx", "itog": ""}).status_code == 400
    r = klient.post(f"/otzyv/{oid}/obratilsya", data={"obratilsya": "da", "itog": "Записали на осмотр"})
    assert r.status_code == 303 and r.headers["location"] == f"/otzyv/{oid}?sohraneno=itog#obratilsya"   # «Сохранено»
    assert zapros(baza, "SELECT obratilsya, itog_obrashcheniya FROM zadachi WHERE otzyv_id = ?", oid)[0] == ("da", "Записали на осмотр")
    t = klient.get(f"/otzyv/{oid}").text
    # переключатель включён, текст - строкой в заметках
    assert "Пациент вышел на связь: Записали на осмотр" in t[t.index('id="zametki"'):] and "data-svyaz checked" in t


def test_10_otkryt_na_ploshchadke(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"])
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    m = re.search(r'<a class="b main" href="([^"]+)"([^>]*)>Открыть на площадке</a>', t)
    assert m and m.group(1) == "https://example.test/a"
    assert 'target="_blank"' in m.group(2) and "noopener" in m.group(2)


def test_11_chuzhaya_klinika_404(klient, okruzhenie):
    baza = okruzhenie["baza"]
    chuzhoj = dobavit_zadachu(baza, klinika_id=KLINIKA_B, otvet="Чужой черновик")
    admin(klient)
    assert klient.get(f"/otzyv/{chuzhoj}").status_code == 404
    for deistvie, dannye in (("izmenit", {"tekst": "взлом"}), ("opublikoval", {}),
                             ("peredat", {"kommentarij": "x"}), ("obratilsya", {"obratilsya": "da", "itog": ""})):
        assert klient.post(f"/otzyv/{chuzhoj}/{deistvie}", data=dannye).status_code == 404
    assert zapros(baza, "SELECT status, obratilsya FROM zadachi WHERE otzyv_id = ?", chuzhoj)[0] == ("otkryta", None)
    assert zapros(baza, "SELECT tekst_admin FROM otvety WHERE otzyv_id = ?", chuzhoj)[0][0] is None


def test_12_upravlyayushchij_ne_dejstvuet(klient, okruzhenie):
    baza = okruzhenie["baza"]
    peredannyj = dobavit_zadachu(baza, tekst="Переданный отзыв ПЕР", status="peredana", peredal="администратор",
                                 peredano_kogda="2026-12-01T09:00:00+05:00", peredano_kommentarij="Причина ПЕР")
    obychnyj = dobavit_zadachu(baza, tekst="Обычная задача администратора")
    assert vojti(klient, KLINIKA_A, "управляющий", PAROL_UPRAV).status_code == 303
    for deistvie, dannye in (("opublikoval", {}), ("peredat", {"kommentarij": "x"})):
        assert klient.post(f"/otzyv/{peredannyj}/{deistvie}", data=dannye).status_code == 403
    # управляющий может всё сам: «Обратился: да/нет» - и управляющему, на любой задаче своей клиники
    assert klient.post(f"/otzyv/{peredannyj}/obratilsya", data={"obratilsya": "da", "itog": ""}).status_code == 303
    # управляющий может всё сам: правка черновика - и управляющему,
    # в том числе переданного ему администратором
    assert klient.post(f"/otzyv/{peredannyj}/izmenit", data={"tekst": "Правка управляющего"}).status_code == 303
    assert zapros(baza, "SELECT tekst_admin FROM otvety WHERE otzyv_id = ?", peredannyj)[0][0] == "Правка управляющего"
    r = klient.get(f"/otzyv/{peredannyj}")
    assert r.status_code == 200 and "Причина ПЕР" in r.text
    bez_form_administratora(r.text, peredannyj)
    assert f'action="/otzyv/{peredannyj}/izmenit"' in r.text and "data-izmenit" in r.text
    # любая задача своей клиники открывается управляющему (план 02-01), без форм администратора, но с правкой
    r = klient.get(f"/otzyv/{obychnyj}")
    assert r.status_code == 200 and "Обычная задача администратора" in r.text
    bez_form_administratora(r.text, obychnyj)
    assert f'action="/otzyv/{obychnyj}/izmenit"' in r.text


def test_13_zadachi_upravlyayushchego_zakryty_dlya_administratora(klient, okruzhenie):
    baza = okruzhenie["baza"]
    opasnyj = dobavit_zadachu(baza, komu="upravlyayushchij", tekst="Опасный отзыв ОП", otvet="Черновик ОП")
    zakryta = dobavit_zadachu(baza, komu="upravlyayushchij", status="otvechena", tekst="Закрытая задача управляющего ЗК",
                              opublikovano_kogda="2026-12-01T09:00:00+05:00")
    admin(klient)
    # карточка задачи управляющего открывается администратору только для чтения
    t = klient.get(f"/otzyv/{opasnyj}").text
    assert "Опасный отзыв ОП" in t and "data-izmenit" not in t
    bez_form_administratora(t, opasnyj)
    for deistvie, dannye in (("izmenit", {"tekst": "x"}), ("opublikoval", {}), ("peredat", {"kommentarij": "x"})):
        assert klient.post(f"/otzyv/{opasnyj}/{deistvie}", data=dannye).status_code == 404
    # «Обратился» - можно у любого отзыва своей клиники
    assert klient.post(f"/otzyv/{opasnyj}/obratilsya", data={"obratilsya": "da", "itog": ""}).status_code == 303
    assert zapros(baza, "SELECT status FROM zadachi WHERE otzyv_id = ?", opasnyj)[0][0] == "otkryta"
    assert "Закрытая задача управляющего ЗК" not in klient.get("/otvechennye").text
    assert zakryta                                                     # задача на месте, просто не показывается


def test_14_ekranirovanie_kommentariya_i_chernovika(klient, okruzhenie):
    baza = okruzhenie["baza"]
    oid = dobavit_zadachu(baza, otvet="<b>жирный</b> черновик", zadacha_obratilsya="если обратится")
    admin(klient)
    # «да»: при «нет» комментарий итога не сохраняется
    klient.post(f"/otzyv/{oid}/obratilsya", data={"obratilsya": "da", "itog": "<script>alert(3)</script>"})
    t = klient.get(f"/otzyv/{oid}").text
    assert "<script>alert(3)" not in t and "&lt;script&gt;alert(3)" in t
    assert "<b>жирный</b>" not in t
    klient.post(f"/otzyv/{oid}/peredat", data={"kommentarij": "<script>alert(1)</script>"})
    t = klient.get(f"/otzyv/{oid}").text
    assert "<script>alert(1)" not in t and "&lt;script&gt;alert(1)" in t


def test_15a_zagolovok_otzyva_i_kavychki_u_obeih_rolej(klient, okruzhenie):
    """Слева «Отзыв о стоматологической клинике:», под ним текст отзыва в «…»; название клиники
    в этом заголовке не пишется. Карточка общая - у администратора и управляющего одинаково."""
    oid = dobavit_zadachu(okruzhenie["baza"], tekst="  Долго ждал приёма ТК-15\n")
    for vhod in (lambda: admin(klient),
                 lambda: vojti(klient, KLINIKA_A, "управляющий", PAROL_UPRAV)):
        vhod()
        t = klient.get(f"/otzyv/{oid}").text
        i = t.index('<section class="blok-otzyv">')                   # отзыв - в левой колонке
        side = t[i:t.index("</section>", i)]
        # на телефоне заголовок - «Отзыв» (второй span, виден только на узком экране)
        assert ('<h2><span class="zag-shirokij">Отзыв о стоматологической клинике:</span>'
                '<span class="zag-telefon">Отзыв</span></h2>') in side
        assert '<p class="polnyj-tekst tekst-otzyva">«Долго ждал приёма ТК-15»</p>' in side
        assert "Клиника А" not in side
        klient.post("/vyhod")


def test_15_horoshij_otzyv_detal_akcent_izbegat(klient, okruzhenie):
    syroe = '{"razbor": {"detal": "Хвалят администратора ДЕТАЛЬ", "akcent": "Подчеркнуть АКЦЕНТ", "izbegat": ["Не хвастаться ИЗБЕГАТЬ"]}}'
    oid = dobavit_zadachu(okruzhenie["baza"], zvezd=5, put="хороший", syroe=syroe, ubrano='["имя врача УБРАНО"]')
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert "Хороший отзыв" in t
    for tekst in ("Хвалят администратора ДЕТАЛЬ", "Подчеркнуть АКЦЕНТ", "Не хвастаться ИЗБЕГАТЬ",
                  "Из черновика автоматически убрано: имя врача УБРАНО"):
        assert tekst in t
