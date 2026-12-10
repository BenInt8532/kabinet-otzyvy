"""Правки карточки: значок площадки - ссылка, звёзды, порядок блоков и «Рекомендации к ответу», надпись
только-просмотра, «Предложенный ответ», «← Назад», заголовок блока отзыва на телефоне, черновик у открытой задачи с
ответом на площадке, заголовок вкладки, время отметки связи, снятие отметки только по «Сохранить», линия под шапкой,
переключатели 44 px на телефоне, рекомендации опасных без «как жить»."""
from __future__ import annotations

import re
from pathlib import Path

from conftest import PAROL_ADMIN, PAROL_UPRAV, dobavit_zadachu, vojti
from kabinet import marshruty_kartochka as mk

KOREN = Path(__file__).resolve().parent.parent
STIL = (KOREN / "kabinet/static/stil.css").read_text(encoding="utf-8")


def admin(klient):
    assert vojti(klient, 1, "администратор", PAROL_ADMIN).status_code == 303


def upr(klient):
    assert vojti(klient, 1, "управляющий", PAROL_UPRAV).status_code == 303


def blok(t: str, nachalo: str, konec: str) -> str:
    i = t.index(nachalo)
    return t[i:t.index(konec, i)]


def chto_sdelat(t: str) -> str:
    return blok(t, '<div class="blok goal">', "</div>\n\n")


def rekomendacii(t: str) -> str:
    return blok(t, '<details class="rekomendacii"', "</details>")


# ---------- значок площадки в шапке - ссылка туда же, куда «Открыть на площадке» ----------

def test_p7_znachok_ploshchadki_ssylka(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"])
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    href = re.search(r'<a class="b main" href="([^"]+)"[^>]*data-ploshchadka>', t).group(1)
    znachok = re.search(r'<a class="tag tag-ploshchadka" href="([^"]+)" target="_blank" rel="noopener noreferrer">2ГИС</a>', t)
    assert znachok and znachok.group(1) == href
    assert re.search(r"\.darkband a\.tag-ploshchadka \{[^}]*cursor: pointer", STIL)


# ---------- пустые звёзды - та же ★, полупрозрачная, крупнее ----------

def test_p8_zvezdy(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], zvezd=2)
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert '<span class="zv-polnye">★★</span><span class="zv-pustye">★★★</span></span> 2 из 5' in t
    assert "☆" not in blok(t, '<div class="darkband">', "</div>")
    assert re.search(r"\.zv-pustye \{ opacity: \.35; \}", STIL)
    assert re.search(r"\.tag-zvezdy \.zv \{ font-size: 15px;", STIL)      # 12.5 px шапки * 1,2


# ---------- «Что сделать» -> «Рекомендации к ответу» -> вариант ответа -> «Передать» -> заметки ----------

def test_p9_poryadok_blokov_admin(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"])
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    metki = ["<h4>Что сделать</h4>", "<summary>Рекомендации к ответу</summary>", "<h4>Вариант ответа</h4>",
             "Открыть на площадке</a>", "<summary class=\"b\">Передать управляющему</summary>", 'id="zametki"']
    poz = [t.index(m) for m in metki]
    assert poz == sorted(poz)
    assert "Рекомендации: что писать, чего не писать" not in t
    r = rekomendacii(t)
    assert "<h4>Что писать</h4>" in r and "<h4>Чего не писать</h4>" in r
    assert "<details class=\"rekomendacii\" id=\"rekomendacii\">" in t        # свёрнуты


def test_p9_poryadok_blokov_upr(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"])
    upr(klient)
    t = klient.get(f"/otzyv/{oid}").text
    metki = ["<h4>Что сделать</h4>", "<summary>Рекомендации к ответу</summary>", "<h4>Вариант ответа</h4>",
             "Передать администратору</summary>", 'id="zametki"']
    poz = [t.index(m) for m in metki]
    assert poz == sorted(poz)


# ---------- надпись только-просмотра - про связь только там, где переключатель ----------

def test_p10_nadpis_bez_pereklyuchatelya(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], put="хороший", zvezd=5, status="peredana", otvet="Спасибо!")
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert 'id="obratilsya"' not in t
    assert "Отзыв ведёт управляющий — только просмотр. Можно добавить заметку." in t
    assert "вышел ли пациент на связь" not in t


def test_p10_nadpis_s_pereklyuchatelem(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], status="peredana")
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert 'id="obratilsya"' in t
    assert "Можно отметить, вышел ли пациент на связь, и добавить заметку." in t


# ---------- «Предложенный ответ» вместо «Вариант ответа модуля» / «Черновик модуля» ----------

def test_p12_predlozhennyj_otvet(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], status="otvechena", zakryl="ploshchadka", zakryto="2026-12-05T10:00:00+05:00",
                          pl_tekst="Спасибо, разберёмся.", pl_data="2026-12-04", otvet="Черновик GigaChat",
                          tekst_admin="Правленый ответ")
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert "<summary>Предложенный ответ — показать</summary>" in t
    assert "Предложенный ответ до правки:" in t
    assert "Вариант ответа модуля" not in t and "Черновик модуля" not in t


# ---------- «← Назад» - туда, откуда открыли карточку ----------

def test_p14_nazad_iz_spiska_i_zapominaetsya(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"])
    admin(klient)
    t = klient.get(f"/otzyv/{oid}", headers={"referer": "http://testserver/spisok/vse?period=nedelya"}).text
    assert '<a class="nazad-k" href="/spisok/vse?period=nedelya">← Назад</a>' in t
    # после действия карточка открывается сама на себя (Referer - она же) - источник из сессии
    t = klient.get(f"/otzyv/{oid}", headers={"referer": f"http://testserver/otzyv/{oid}"}).text
    assert 'href="/spisok/vse?period=nedelya">← Назад' in t
    t = klient.get(f"/otzyv/{oid}").text
    assert 'href="/spisok/vse?period=nedelya">← Назад' in t
    # заметка: POST -> 303 на карточку; источник не теряется
    assert klient.post(f"/otzyv/{oid}/zametka", data={"tekst": "Проверка"}).status_code == 303
    t = klient.get(f"/otzyv/{oid}", headers={"referer": f"http://testserver/otzyv/{oid}"}).text
    assert 'href="/spisok/vse?period=nedelya">← Назад' in t


def test_p14_nazad_bez_istochnika_glavnaya(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"])
    admin(klient)
    assert 'class="nazad-k" href="/spisok"' in klient.get(f"/otzyv/{oid}").text
    # чужой хост и страница не из кабинета - не источник
    assert 'class="nazad-k" href="/spisok"' in klient.get(
        f"/otzyv/{oid}", headers={"referer": "http://zloj.example/spisok/vse"}).text
    assert 'class="nazad-k" href="/spisok"' in klient.get(
        f"/otzyv/{oid}", headers={"referer": "http://testserver/static/stil.css"}).text


def test_p14_nazad_upr_glavnaya_i_razdel(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"])
    upr(klient)
    assert 'class="nazad-k" href="/upravlyayushchij"' in klient.get(f"/otzyv/{oid}").text
    t = klient.get(f"/otzyv/{oid}", headers={"referer": "http://testserver/upravlyayushchij/vse"}).text
    assert 'class="nazad-k" href="/upravlyayushchij/vse"' in t


def test_p14_nazad_iz_drugoj_kartochki_ne_zatiraet(klient, okruzhenie):
    a = dobavit_zadachu(okruzhenie["baza"])
    b = dobavit_zadachu(okruzhenie["baza"])
    admin(klient)
    klient.get(f"/otzyv/{a}", headers={"referer": "http://testserver/otzyvy"})
    # из карточки A в карточку B - назад в A
    assert f'class="nazad-k" href="/otzyv/{a}"' in klient.get(f"/otzyv/{b}", headers={"referer": f"http://testserver/otzyv/{a}"}).text
    # вернулись в A из B - у A прежний источник
    assert 'class="nazad-k" href="/otzyvy"' in klient.get(f"/otzyv/{a}", headers={"referer": f"http://testserver/otzyv/{b}"}).text


def test_p14_nazad_css():
    assert re.search(r"@media \(min-width: 1100px\) \{[^@]*\.nazad-k \{ position: sticky;", STIL)


# ---------- заголовок тёмного блока на телефоне - «Отзыв» ----------

def test_p15_zagolovok_telefon(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"])
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert ('<h2><span class="zag-shirokij">Отзыв о стоматологической клинике:</span>'
            '<span class="zag-telefon">Отзыв</span></h2>') in t
    telefon = STIL[STIL.rindex("@media (max-width: 600px)"):]
    assert ".zag-shirokij { display: none; }" in telefon and ".zag-telefon { display: inline; }" in telefon


# ---------- открытая задача с ответом на площадке - черновик сразу, слева «Прежний ответ» ----------

def test_p18_otkrytaya_s_otvetom_chernovik_viden(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], pl_tekst="Старый ответ клиники", pl_data="2026-11-20",
                          otvet="Новый черновик ответа")
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert "<h4>Прежний ответ (20.11.2026)</h4>" in t
    chernovik = blok(t, '<section class="blok chernovik-blok">', "</section>")
    assert "Новый черновик ответа</textarea>" in chernovik
    assert "<details" not in chernovik.split("Новый черновик ответа")[0]
    assert "Предложенный ответ — показать" not in t


def test_p18_zhdet_polnogo_chernovik_polnogo_viden(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], status="korotkij_opublikovan", korotkij="Короткий",
                          korotkij_opublikovan_kogda="2026-12-05T10:00:00+05:00", srok_polnyj="2026-12-12T10:00:00+05:00",
                          pl_tekst="Короткий", pl_data="2026-12-05", otvet="Полный черновик ответа")
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    chernovik = blok(t, '<section class="blok chernovik-blok">', "</section>")
    assert '<p class="etap-otveta">Полный ответ</p>' in chernovik
    assert "Полный черновик ответа</textarea>" in chernovik
    assert "<details" not in chernovik.split("Полный черновик ответа")[0]
    assert "<h4>Прежний ответ (05.12.2026)</h4>" in t


def test_p18_zakrytaya_otvet_kliniki(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], status="otvechena", zakryl="ploshchadka", zakryto="2026-12-05T10:00:00+05:00",
                          pl_tekst="Ответ клиники", pl_data="2026-12-04")
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert "<h4>Ответ клиники на площадке (04.12.2026)</h4>" in t and "Прежний ответ" not in t


# ---------- заголовок вкладки ----------

def test_p20_zagolovok_vkladki(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"])
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert re.search(rf"<title>Отзыв №{oid}\b", t)


# ---------- «Отмечено ДД.ММ.ГГГГ ЧЧ:ММ» ----------

def test_p24_otmecheno_s_vremenem(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], obratilsya="da", obratilsya_kogda="2026-12-01T10:05:00+05:00")
    admin(klient)
    assert '<p class="svyaz-kogda">Отмечено 01.12.2026 10:05</p>' in klient.get(f"/otzyv/{oid}").text


def test_p24_vremya_otmetki():
    assert mk.vremya_otmetki("2026-12-01T10:05:00+05:00") == "01.12.2026 10:05"
    assert mk.vremya_otmetki("2026-12-01") == "01.12.2026"           # старая отметка без времени
    assert mk.vremya_otmetki(None) == ""


# ---------- выключение отметки - только по «Сохранить», с подсказкой ----------

def test_p25_snyatie_tolko_po_knopke(klient, okruzhenie):
    js = (KOREN / "kabinet/static/kabinet.js").read_text(encoding="utf-8")
    obrabotchik = js[js.index('matches("[data-svyaz]")'):]
    obrabotchik = obrabotchik[:obrabotchik.index("});")]
    assert "submit" not in obrabotchik
    assert re.search(r"\.forma-svyaz\.svyaz-otmechena:not\(:has\(\[data-svyaz\]:checked\)\) \.svyaz-snyat-podskazka "
                     r"\{ display: block; \}", STIL)
    oid = dobavit_zadachu(okruzhenie["baza"], obratilsya="da", obratilsya_kogda="2026-12-01T10:05:00+05:00")
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    forma = blok(t, '<form method="post" action="/otzyv/', "</form>")
    assert '<p class="svyaz-snyat-podskazka">Нажмите «Сохранить», чтобы снять отметку</p>' in forma
    assert "svyaz-snyat" in forma and "Вы уверены" not in t
    # снятие - по кнопке «Сохранить» (форма без флажка)
    assert klient.post(f"/otzyv/{oid}/obratilsya", data={"itog": ""}).status_code == 303
    assert 'class="forma-svyaz svyaz-otmechena"' not in klient.get(f"/otzyv/{oid}").text


# ---------- линия под шапкой, переключатели 44 px на телефоне ----------

def test_p27_liniya_pod_shapkoj():
    assert re.search(r"\.kartochka \.darkband \{ border-bottom: 1px solid rgba\(255, 255, 255, \.\d+\); \}", STIL)


def test_p6_pereklyuchateli_44_na_telefone():
    telefon = STIL[STIL.rindex("@media (max-width: 600px)"):]
    assert ".pereklyuchatel { min-height: 44px; }" in telefon
    assert ".pereklyuchatel { min-height" not in STIL[:STIL.rindex("@media (max-width: 600px)")]    # компьютер - как есть
    vse = (KOREN / "kabinet/templates/_vse_otzyvy.html").read_text(encoding="utf-8")
    assert 'class="pereklyuchatel' in vse          # «Только мои ответы» - тот же класс


# ---------- рекомендации опасных - только что писать ----------

STARAYA_PODSKAZKA = ("Не вносите исправления в медицинскую карту пациента. Если пациент пишет о суде или о вреде здоровью, "
                     "до ответа покажите отзыв юристу. Не предлагайте деньги за удаление отзыва. Не пытайтесь угадать, "
                     "кто автор отзыва.Попросите врача объяснить, что произошло. Если пациент обратится, предложите осмотр; "
                     "переделывать ли работу, решают врач и управляющий. Если лечение затянулось (брекеты, протез), "
                     "подойдёт ответ про долгое лечение; план лечения координатор может посмотреть сам")
UBRANNYE = ("медицинскую карту", "деньги за удаление", "угадать, кто автор")


def test_p29_istochniki_bez_trekh_fraz():
    for put in ("demo/nabor-test-clinic.json", "cepochka/konvejer_a2_v3.py"):
        tekst = (KOREN / put).read_text(encoding="utf-8")
        for fraza in UBRANNYE:
            assert fraza not in tekst, (put, fraza)
        assert "до ответа покажите отзыв юристу" in tekst, put


def test_p29_opasnyj_v_kartochke(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], put="плохой — ОПАСНЫЙ", opasnyj='["vred"]', komu="upravlyayushchij",
                          podskazka=STARAYA_PODSKAZKA)
    upr(klient)
    t = klient.get(f"/otzyv/{oid}").text
    for fraza in UBRANNYE:
        assert fraza not in t
    goal = chto_sdelat(t)
    assert '<div class="t t-dop yurist">До ответа покажите отзыв юристу</div>' in goal
    assert ('<div class="t t-dop razobratsya">Разобраться: попросите врача объяснить, что произошло. Если пациент '
            'обратится, предложите осмотр; переделывать ли работу, решают врач и управляющий. План лечения администратор '
            'может посмотреть сам.</div>') in goal
    r = rekomendacii(t)
    assert "Если лечение затянулось (брекеты, протез), подойдёт ответ про долгое лечение." in r
    assert "Попросите врача" not in r and "юрист" not in r.lower()
    assert t.count("покажите отзыв юристу") == 1


def test_p29_ne_opasnyj_podskazka_pro_tekst_v_rekomendaciyah(klient, okruzhenie):
    oid = dobavit_zadachu(okruzhenie["baza"], put="не жалоба", zvezd=4,
                          podskazka="Не пишите в ответе цены конкретного лечения и советы по лечению")
    admin(klient)
    t = klient.get(f"/otzyv/{oid}").text
    assert "Не пишите в ответе цены конкретного лечения и советы по лечению." in rekomendacii(t)
    goal = chto_sdelat(t)
    assert "Разобраться" not in goal and "yurist" not in goal


def test_p29_razdelit_podskazku():
    d, pro = mk.razdelit_podskazku("Сверьте, что обещали пациенту, с чеком. Если пациент ссылается на закон, согласуйте "
                                   "ответ с управляющим. Если речь об акции «бесплатно», объясните её условия, не споря")
    assert d == ("Сверьте, что обещали пациенту, с чеком. Если пациент ссылается на закон, согласуйте ответ с "
                 "управляющим.")
    assert pro == "Если речь об акции «бесплатно», объясните её условия, не споря."
    assert mk.razdelit_podskazku("") == ("", "")
