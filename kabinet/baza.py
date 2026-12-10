"""Схема SQLite кабинета: PRAGMA user_version = VERSIYA_SHEMY (ниже).

SHEMA - основа фазы 1; колонки, добавленные позже, дописывает sozdat_shemu в старые и новые базы.
JSON-поля хранятся текстом (json.dumps с ensure_ascii=False).
"""
from __future__ import annotations

import sqlite3

VERSIYA_SHEMY = 5     # 2: колонка otzyvy.demo; 3: копия управляющему; 4: история версий отзыва;
                      # 5: ключ отзыва с площадкой, автором и номером (ключи пересчитываются один раз)
NEIZVESTNO = "неизвестно"   # модель / версия промпта / время разбора, когда их неоткуда взять

SHEMA = """
CREATE TABLE IF NOT EXISTS kliniki (
    id INTEGER PRIMARY KEY,
    kod TEXT NOT NULL UNIQUE,
    nazvanie TEXT NOT NULL,
    gorod TEXT NOT NULL DEFAULT '',
    ploshchadka TEXT NOT NULL DEFAULT '',
    url_otzyvov TEXT NOT NULL DEFAULT '',
    podpis TEXT NOT NULL DEFAULT '',
    podklyuchena TEXT,
    istochnik TEXT NOT NULL DEFAULT '',
    primechanie TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS otzyvy (
    id INTEGER PRIMARY KEY,
    klinika_id INTEGER NOT NULL REFERENCES kliniki(id),
    klyuch TEXT NOT NULL UNIQUE,
    ploshchadka TEXT NOT NULL DEFAULT '',
    data TEXT,
    zvezd INTEGER,
    tekst TEXT NOT NULL DEFAULT '',
    novyj INTEGER NOT NULL DEFAULT 0,
    sozdano TEXT,
    demo INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS razbor (
    otzyv_id INTEGER PRIMARY KEY REFERENCES otzyvy(id),
    ocenka INTEGER,
    put TEXT NOT NULL DEFAULT '',
    komu TEXT NOT NULL DEFAULT 'administrator',
    srok_tekst TEXT NOT NULL DEFAULT '',
    temy TEXT NOT NULL DEFAULT '[]',
    temy_nazvaniya TEXT NOT NULL DEFAULT '[]',
    zona TEXT NOT NULL DEFAULT '',
    opasnyj TEXT NOT NULL DEFAULT '[]',
    ushel INTEGER NOT NULL DEFAULT 0,
    predlozhenie INTEGER NOT NULL DEFAULT 0,
    ne_pro_nas INTEGER NOT NULL DEFAULT 0,
    yazyk TEXT NOT NULL DEFAULT '',
    pomoshch_seychas INTEGER NOT NULL DEFAULT 0,
    prosit_svyaz INTEGER NOT NULL DEFAULT 0,
    ne_razobran INTEGER NOT NULL DEFAULT 0,
    pometki TEXT NOT NULL DEFAULT '[]',
    podskazka TEXT NOT NULL DEFAULT '',
    sut_drugoe TEXT NOT NULL DEFAULT '',
    zadacha_tekst TEXT NOT NULL DEFAULT '',
    zadacha_obratilsya TEXT NOT NULL DEFAULT '',
    syroe TEXT NOT NULL DEFAULT '{}',
    kopiya_upr TEXT
);

CREATE TABLE IF NOT EXISTS otvety (
    otzyv_id INTEGER PRIMARY KEY REFERENCES otzyvy(id),
    obrazec TEXT NOT NULL DEFAULT '',
    chernovik TEXT NOT NULL DEFAULT '',
    posle_redaktora TEXT NOT NULL DEFAULT '',
    otvet TEXT NOT NULL DEFAULT '',
    korotkij TEXT,
    narusheniya TEXT NOT NULL DEFAULT '[]',
    ubrano TEXT NOT NULL DEFAULT '[]',
    tekst_admin TEXT,
    izmeneno TEXT
);

CREATE TABLE IF NOT EXISTS zadachi (
    id INTEGER PRIMARY KEY,
    otzyv_id INTEGER NOT NULL UNIQUE REFERENCES otzyvy(id),
    klinika_id INTEGER NOT NULL REFERENCES kliniki(id),
    komu TEXT NOT NULL DEFAULT 'administrator',
    staryj INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'otkryta'
        CHECK (status IN ('otkryta', 'korotkij_opublikovan', 'otvechena', 'peredana')),
    srok TEXT,
    srok_polnyj TEXT,
    vydano_den TEXT,
    peredal TEXT,
    peredano_kogda TEXT,
    peredano_kommentarij TEXT,
    obratilsya TEXT CHECK (obratilsya IS NULL OR obratilsya IN ('da', 'net')),
    itog_obrashcheniya TEXT,
    korotkij_opublikovan_kogda TEXT,
    opublikovano_kogda TEXT,
    sozdano TEXT,
    zakryto TEXT,
    zakryl TEXT,
    upr_razobrano TEXT,
    upr_zametka TEXT
);

CREATE TABLE IF NOT EXISTS vydacha_den (
    klinika_id INTEGER NOT NULL REFERENCES kliniki(id),
    den TEXT NOT NULL,
    avto INTEGER NOT NULL DEFAULT 0,
    eshche INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (klinika_id, den)
);

CREATE INDEX IF NOT EXISTS ix_zadachi_klinika_status ON zadachi(klinika_id, status);
CREATE INDEX IF NOT EXISTS ix_otzyvy_klinika_data ON otzyvy(klinika_id, data);
"""


def prostavit_obratilsya_kogda(conn: sqlite3.Connection) -> int:
    """У отметок «Пациент вышел на связь: да», поставленных до колонки obratilsya_kogda, даты нет - часть «Пациент вышел
    на связь» их показывала, а «Статистика за период» не считала. Дата берётся:
    1) из журнала - последняя запись, где поле obratilsya стало «da» (время перехода в «да»; повторное «да» поле не
       меняет и строки с полем не пишет - то же правило, что у маршрута «Обратился»);
    2) иначе - закрытие задачи, последняя правка ответа, последняя запись журнала по отзыву, публикация, передача,
       создание задачи (первое непустое).
    Трогает только отметки «да» без даты; повторный запуск ничего не меняет. Возвращает число исправленных задач."""
    kursor = conn.execute(
        "UPDATE zadachi SET obratilsya_kogda = COALESCE("
        " (SELECT j.kogda FROM zhurnal j WHERE j.otzyv_id = zadachi.otzyv_id AND j.deystvie = 'obratilsya'"
        "    AND j.pole = 'obratilsya' AND j.stalo = 'da' ORDER BY j.id DESC LIMIT 1),"
        " NULLIF(zakryto, ''),"
        " (SELECT NULLIF(v.izmeneno, '') FROM otvety v WHERE v.otzyv_id = zadachi.otzyv_id),"
        " (SELECT j.kogda FROM zhurnal j WHERE j.otzyv_id = zadachi.otzyv_id ORDER BY j.id DESC LIMIT 1),"
        " NULLIF(opublikovano_kogda, ''), NULLIF(peredano_kogda, ''), NULLIF(sozdano, '')) "
        "WHERE obratilsya = 'da' AND COALESCE(obratilsya_kogda, '') = ''")
    return kursor.rowcount


def sozdat_shemu(conn: sqlite3.Connection) -> None:
    """Создаёт таблицы и индексы, если их ещё нет; ставит PRAGMA user_version.

    Старые базы получают колонку otzyvy.demo: 1 = демо-отзыв, добавленный из другой клиники; 0 = настоящий отзыв
    клиники.
"""
    versiya_bazy = conn.execute("PRAGMA user_version").fetchone()[0]
    conn.executescript(SHEMA)
    if "demo" not in {r[1] for r in conn.execute("PRAGMA table_info(otzyvy)")}:
        conn.execute("ALTER TABLE otzyvy ADD COLUMN demo INTEGER NOT NULL DEFAULT 0")
    # роль того, кто нажал «Опубликовал»; в базах, созданных раньше, колонки ещё нет
    if "zakryl" not in {r[1] for r in conn.execute("PRAGMA table_info(zadachi)")}:
        conn.execute("ALTER TABLE zadachi ADD COLUMN zakryl TEXT")
    # причины копии управляющему и «Разобрал» с внутренней заметкой.
    # razbor.kopiya_upr: NULL = «причины ещё не посчитаны» (importer.prostavit_kopii дозаполняет), JSON-список кодов =
    # посчитано.
    if "kopiya_upr" not in {r[1] for r in conn.execute("PRAGMA table_info(razbor)")}:
        conn.execute("ALTER TABLE razbor ADD COLUMN kopiya_upr TEXT")
    # короткая суть отзыва от GigaChat («про что»); NULL = суть не получена, importer.prostavit_sut дозаполняет из
    # файлов сути
    if "sut_kratko" not in {r[1] for r in conn.execute("PRAGMA table_info(razbor)")}:
        conn.execute("ALTER TABLE razbor ADD COLUMN sut_kratko TEXT")
    stolbcy_zadach = {r[1] for r in conn.execute("PRAGMA table_info(zadachi)")}
    # kabinet/svyaz.py: itog_kod - итог обращения выбором из трёх (NULL - не выбран; старый
    # свободный текст остаётся в itog_obrashcheniya как комментарий), obratilsya_kogda - когда отметили «Пациент вышел
    # на связь: да», upr_videl / upr_videl_zametka - «Видел» управляющего и его необязательная заметка
    for kolonka in ("upr_razobrano", "upr_zametka", "itog_kod", "obratilsya_kogda", "upr_videl",
                    "upr_videl_zametka"):          # имена - константы кода
        if kolonka not in stolbcy_zadach:
            conn.execute(f"ALTER TABLE zadachi ADD COLUMN {kolonka} TEXT")
    # внутренние заметки по отзыву - лента администратора и управляющего (не публикуются);
    # vid: NULL - заметка, 'administratoru' / 'upravlyayushchemu' - комментарий передачи в эту сторону
    conn.execute(
        "CREATE TABLE IF NOT EXISTS zametki ("
        " id INTEGER PRIMARY KEY,"
        " otzyv_id INTEGER NOT NULL REFERENCES otzyvy(id),"
        " klinika_id INTEGER NOT NULL REFERENCES kliniki(id),"
        " rol TEXT NOT NULL,"
        " kogda TEXT NOT NULL,"
        " tekst TEXT NOT NULL,"
        " vid TEXT)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_zametki_otzyv ON zametki(otzyv_id, id)")
    # имя автора из таблиц сбора отзывов (kabinet/avtory.py); NULL - ещё не искали (импорт дозаполняет), '' - искали, не
    # нашли
    if "avtor" not in {r[1] for r in conn.execute("PRAGMA table_info(otzyvy)")}:
        conn.execute("ALTER TABLE otzyvy ADD COLUMN avtor TEXT")
    # номер автора площадки (Яндекс: /maps/user/<ID>); по нему, а не по имени, связываются отзывы одного автора (правка
    # того же отзыва, «прошлый отзыв»). NULL - ещё не искали, '' - номера нет (2ГИС в сохранённой странице номера автора
    # не даёт): такие отзывы с другими не связываются
    if "avtor_id" not in {r[1] for r in conn.execute("PRAGMA table_info(otzyvy)")}:
        conn.execute("ALTER TABLE otzyvy ADD COLUMN avtor_id TEXT")
    # номер отзыва на площадке (2ГИС - id_2gis, Яндекс - id_отзыва / reviewId; kabinet/udalennye.py): удалённые отзывы
    # ищутся по нему, а не по ключу дата+звёзды+текст. NULL - номера нет (старые записи, сбор без номера): такой отзыв
    # удалённым не помечается
    if "nomer_otzyva" not in {r[1] for r in conn.execute("PRAGMA table_info(otzyvy)")}:
        conn.execute("ALTER TABLE otzyvy ADD COLUMN nomer_otzyva TEXT")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_otzyvy_nomer ON otzyvy(klinika_id, ploshchadka, nomer_otzyva)")
    # казахский отзыв: tekst остаётся оригиналом, перевод на русский - рядом. perevod_kto - чей перевод («Яндекс» /
    # «GigaChat»): какой источник лучше, не решено, поэтому источник хранится, ничего не зашито (kabinet/perevod.py)
    for kolonka in ("perevod", "perevod_kto", "perevod_kogda"):
        if kolonka not in {r[1] for r in conn.execute("PRAGMA table_info(otzyvy)")}:
            conn.execute(f"ALTER TABLE otzyvy ADD COLUMN {kolonka} TEXT")       # имя - константа кода
    # модель и версия промпта у каждого разбора. Импорт берёт их из записи цепочки,
    # иначе из имени файла прогона, иначе «неизвестно»; у разборов, лежавших в базе до миграции, - «неизвестно»
    # (DEFAULT)
    stolbcy_razbora = {r[1] for r in conn.execute("PRAGMA table_info(razbor)")}
    for kolonka in ("model", "prompt_versiya", "razobrano_kogda"):     # имена - константы кода
        if kolonka not in stolbcy_razbora:
            conn.execute(f"ALTER TABLE razbor ADD COLUMN {kolonka} TEXT NOT NULL DEFAULT '{NEIZVESTNO}'")
    # темы похвалы v3 хорошего отзыва (kabinet/pohvala.py) - JSON-список кодов; NULL - ещё не
    # размечено (загрузка разметки или узел GigaChat дозаполняют). Темы жалоб (razbor.temy) - отдельно, не трогаются
    if "temy_pohvaly" not in stolbcy_razbora:
        conn.execute("ALTER TABLE razbor ADD COLUMN temy_pohvaly TEXT")
    # ответ клиники, уже опубликованный на площадке (kabinet/otvety_ploshchadki.py): отзыв с таким ответом - отвеченный.
    # Хранится отдельно от ответа администратора: текст как есть (2ГИС показывает
    # его обрезанным ~130 знаков), дата ответа, признак «обрезан площадкой» и дата, когда пациент изменил отзыв (если
    # известна)
    stolbcy_otvetov = {r[1] for r in conn.execute("PRAGMA table_info(otvety)")}
    # pl_ploshchadka - с какой площадки загружен ответ (NULL - старые загрузки, тогда ответы шли только с 2ГИС)
    for kolonka, tip in (("pl_tekst", "TEXT"), ("pl_data", "TEXT"), ("pl_obrezan", "INTEGER NOT NULL DEFAULT 0"),
                         ("pl_izmenen", "TEXT"), ("pl_ploshchadka", "TEXT")):            # имена и типы - константы кода
        if kolonka not in stolbcy_otvetov:
            conn.execute(f"ALTER TABLE otvety ADD COLUMN {kolonka} {tip}")
    # 6 случаев «пациент написал снова» (kabinet/izmeneniya.py): прежние текст, звёзды и дата отзыва до изменения, прежний
    # отзыв (bylo_otzyv_id) и дата, когда загрузка увидела, что отзыв удалён с площадки
    for kolonka, tip in (("bylo_tekst", "TEXT"), ("bylo_zvezd", "INTEGER"), ("bylo_data", "TEXT"),
                         ("bylo_otzyv_id", "INTEGER"), ("udalen_kogda", "TEXT")):          # имена и типы - константы кода
        if kolonka not in stolbcy_otvetov:
            conn.execute(f"ALTER TABLE otvety ADD COLUMN {kolonka} {tip}")
    # изменение ловится на ТОМ ЖЕ отзыве: история версий отзыва - прежние текст,
    # звёзды и дата хранятся здесь, сама строка otzyvy обновляется до новой версии (одна строка, одна задача);
    # zadachi.srok_ot - дата изменения, от которой считается срок переоткрытой задачи (NULL - срок от даты отзыва)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS istoriya_otzyva ("
        " id INTEGER PRIMARY KEY,"
        " otzyv_id INTEGER NOT NULL REFERENCES otzyvy(id),"
        " klinika_id INTEGER NOT NULL REFERENCES kliniki(id),"
        " uvideno TEXT NOT NULL,"
        " izmenen_data TEXT NOT NULL,"
        " bylo_data TEXT, bylo_zvezd INTEGER, bylo_tekst TEXT,"
        " stalo_zvezd INTEGER, stalo_tekst TEXT,"
        " posle_otveta INTEGER NOT NULL DEFAULT 0,"
        " istochnik TEXT NOT NULL DEFAULT '')")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_istoriya_otzyv ON istoriya_otzyva(otzyv_id, id)")
    # ключи записей цепочки, которые уже применены к существующему отзыву (разбор изменённой версии, kabinet/sbor_novyh.py):
    # импорт такие записи не заводит новой строкой
    conn.execute("CREATE TABLE IF NOT EXISTS klyuchi_izmenenij (klyuch TEXT PRIMARY KEY, otzyv_id INTEGER NOT NULL "
                 "REFERENCES otzyvy(id))")
    if "srok_ot" not in {r[1] for r in conn.execute("PRAGMA table_info(zadachi)")}:
        conn.execute("ALTER TABLE zadachi ADD COLUMN srok_ot TEXT")
    # хранятся три текста ответа. Снимок текста, отправленного из кабинета, в момент
    # «Опубликовал» (otpravlen - полный, otpravlen_korotkij - короткий первый этап); zadachi.net_na_ploshchadke - дата
    # сбора, который не нашёл на площадке ответа, опубликованного из кабинета (задача возвращена); история ответов
    # клиники на площадке - прежний текст не затирается (замена, снятие с площадки)
    stolbcy_otvetov = {r[1] for r in conn.execute("PRAGMA table_info(otvety)")}
    for kolonka in ("otpravlen", "otpravlen_korotkij", "otpravlen_kogda"):                   # имена - константы кода
        if kolonka not in stolbcy_otvetov:
            conn.execute(f"ALTER TABLE otvety ADD COLUMN {kolonka} TEXT")
    if "net_na_ploshchadke" not in {r[1] for r in conn.execute("PRAGMA table_info(zadachi)")}:
        conn.execute("ALTER TABLE zadachi ADD COLUMN net_na_ploshchadke TEXT")
    # срок, который управляющий поставил при «Передать администратору» (ISO, по
    # Алматы); NULL - срок модуля. Если поставлен - он и есть срок задачи (zadachi.srok), у администратора - «срок от
    # управляющего».
    # nepodtverzhden: отзыв из раздела 2ГИС «Неподтверждённые» (podtverzhden = нет в сборе) - 1; работа с ним обычная,
    # на экране пометка
    if "nepodtverzhden" not in {r[1] for r in conn.execute("PRAGMA table_info(otzyvy)")}:
        conn.execute("ALTER TABLE otzyvy ADD COLUMN nepodtverzhden INTEGER NOT NULL DEFAULT 0")
    if "srok_upr" not in {r[1] for r in conn.execute("PRAGMA table_info(zadachi)")}:
        conn.execute("ALTER TABLE zadachi ADD COLUMN srok_upr TEXT")
    # «Автор дописал комментарий» (правило площадок, строка «Переписка»): дата комментария автора 2ГИС после ответа клиники,
    # его ставит загрузка комментариев (kabinet/kommentarii.py); NULL - нет
    if "avtor_dopisal" not in {r[1] for r in conn.execute("PRAGMA table_info(zadachi)")}:
        conn.execute("ALTER TABLE zadachi ADD COLUMN avtor_dopisal TEXT")
    # изменённый автором отзыв разбирается заново целиком (kabinet/izmeneniya.py);
    # razbor.pererazbor: NULL - не изменялся, 1 - ждёт разбора новой версии, 2 - новая версия разобрана заново
    if "pererazbor" not in {r[1] for r in conn.execute("PRAGMA table_info(razbor)")}:
        conn.execute("ALTER TABLE razbor ADD COLUMN pererazbor INTEGER")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS otvety_pl_istoriya ("
        " id INTEGER PRIMARY KEY,"
        " otzyv_id INTEGER NOT NULL REFERENCES otzyvy(id),"
        " pl_tekst TEXT, pl_data TEXT, pl_ploshchadka TEXT,"
        " prichina TEXT NOT NULL,"          # zamenen - клиника переписала ответ; snyat - ответа больше нет на площадке; иное - служебное
        " kogda TEXT NOT NULL)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_otvety_pl_istoriya ON otvety_pl_istoriya(otzyv_id, id)")
    # комментарии 2ГИС в ветке отзыва: kabinet/kommentarii.py; nomer - id комментария площадки (повторная загрузка не
    # дублирует)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS kommentarii ("
        " id INTEGER PRIMARY KEY,"
        " otzyv_id INTEGER NOT NULL REFERENCES otzyvy(id),"
        " klinika_id INTEGER NOT NULL REFERENCES kliniki(id),"
        " ploshchadka TEXT NOT NULL,"
        " nomer TEXT NOT NULL UNIQUE,"
        " kto TEXT NOT NULL,"               # клиника / автор отзыва / 2ГИС / другой - как в сборе
        " avtor TEXT, data TEXT, data_pravki TEXT,"
        " oficialnyj INTEGER NOT NULL DEFAULT 0, skryt INTEGER NOT NULL DEFAULT 0,"
        " tekst TEXT, zagruzheno TEXT NOT NULL)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_kommentarii_otzyv ON kommentarii(otzyv_id, id)")
    # журнал изменений по действиям человека (kabinet/zhurnal.py); bylo / stalo - текст, NULL - «не было значения»
    conn.execute(
        "CREATE TABLE IF NOT EXISTS zhurnal ("
        " id INTEGER PRIMARY KEY,"
        " otzyv_id INTEGER NOT NULL REFERENCES otzyvy(id),"
        " klinika_id INTEGER NOT NULL REFERENCES kliniki(id),"
        " rol TEXT NOT NULL,"
        " kogda TEXT NOT NULL,"
        " deystvie TEXT NOT NULL,"
        " pole TEXT,"
        " bylo TEXT,"
        " stalo TEXT)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_zhurnal_otzyv ON zhurnal(otzyv_id, id)")
    prostavit_obratilsya_kogda(conn)
    if versiya_bazy < 5:
        # ключ отзыва с площадкой, автором и номером одинаковой записи - пересчёт ключей существующих строк (id и все
        # связи остаются); один раз, до поднятия user_version
        from . import importer
        importer.perevesti_klyuchi(conn)
    conn.execute(f"PRAGMA user_version = {VERSIYA_SHEMY}")  # константа, не ввод пользователя
    conn.commit()
