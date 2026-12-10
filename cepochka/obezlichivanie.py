"""Обезличивание текста отзыва до отправки в модель: персональные данные → метки на входе.
Маскирует: телефоны → [ТЕЛЕФОН], почту → [ПОЧТА], ИИН (12 цифр) → [ИИН], номер карты (16 цифр) → [КАРТА], ссылки →
[ССЫЛКА], имена людей не из штата → [ИМЯ] (словарь имён — tablicy/imena.txt: имена из поля «автор» отзывов открытых
площадок, без самих отзывов и клиник; выписывается скриптом scripts/vypisat_imena.py; сотрудники клиники остаются — их
ищет «Разбор»). Обратная подстановка не нужна: в ответ клиники имена и контакты не идут. Модуль: maskirovat(tekst,
shtat) -> (tekst, zamen). Проверка: python obezlichivanie.py <таблица.csv> — в 60 настоящих отзывов код подставляет придуманные данные
и считает, что поймано."""
import csv, random, re
from collections import Counter
from pathlib import Path
D = Path(__file__).parent
# словарь имён - список в файле модуля (одно имя на строку, строчными); таблицы отзывов, из которых он выписан, в модуль не входят
FAJL_IMEN = D / "tablicy" / "imena.txt"
csv.field_size_limit(10**9)
TEL = re.compile(r"(?<!\d)(?:\+7|8|7)[\s\-(]*\d{3}[\s\-)]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}(?!\d)")
POCHTA = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
IIN = re.compile(r"(?<!\d)\d{12}(?!\d)")
KARTA = re.compile(r"(?<!\d)(?:\d{4}[\s-]?){3}\d{4}(?!\d)")
SSYLKA = re.compile(r"https?://\S+|www\.\S+|\b\w+\.(?:ru|kz|com|рф)\b/?\S*")
NE_IMENA = {"доктор", "врач", "спасибо", "здравствуйте", "клиника", "стоматология", "очень", "всем", "большое", "огромное", "отличная", "хорошая",
            "добрый", "день", "лечение", "администратор", "главврач", "мама", "папа", "дочь", "сын", "надежда", "любовь", "вера", "роза", "лилия", "слава"}


def slovar_imen():
    """Имена из файла tablicy/imena.txt (публичные имена авторов отзывов; как построен - scripts/vypisat_imena.py)."""
    return set(FAJL_IMEN.read_text(encoding="utf-8").split())


IMENA = slovar_imen()


def maskirovat(t, shtat=()):
    zam = Counter()
    for rx, metka in ((POCHTA, "[ПОЧТА]"), (SSYLKA, "[ССЫЛКА]"), (KARTA, "[КАРТА]"), (IIN, "[ИИН]"), (TEL, "[ТЕЛЕФОН]")):
        t, n = rx.subn(metka, t); zam[metka] += n
    svoi = {w.lower() for s in shtat for w in re.findall(r"[А-ЯЁа-яё]{3,}", s)}
    def imya(m):
        w = m.group(0)
        osnova = re.sub(r"(ой|ей|ою|ая|ую|е|у|ы|и|а|я|ом|ем)$", "", w.lower())
        if w.lower() in svoi or osnova in svoi or any(s.startswith(osnova) for s in svoi if len(osnova) >= 4): return w
        if w.lower() in IMENA or any(osnova + o in IMENA for o in ("", "а", "я", "й")):
            zam["[ИМЯ]"] += 1; return "[ИМЯ]"
        return w
    t = re.sub(r"(?<![.!?]\s)(?<!^)\b[А-ЯЁ][а-яё]{2,14}\b", imya, t)   # слова с заглавной не в начале предложения
    return t, {k: v for k, v in zam.items() if v}


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        raise SystemExit("Использование: python obezlichivanie.py <таблица отзывов .csv; разделитель «;», колонка «текст»>")
    random.seed(9)
    V = [r["текст"] for r in csv.DictReader(open(sys.argv[1], encoding="utf-8-sig"), delimiter=";")]
    shtat = ["Иванова Мария Петровна", "Сергей Ким"]
    IM = ["Анна", "Мадина", "Ерлан", "Тимур", "Ольга", "Айгерим", "Дмитрий", "Наталья"]
    vstavki = {"tel": lambda: random.choice(["+7 701 234 56 78", "8(777)123-45-67", "87011234567"]), "pochta": lambda: "aigul.k" + str(random.randint(1, 99)) + "@mail.ru",
               "iin": lambda: "".join(random.choice("0123456789") for _ in range(12)), "imya": lambda: random.choice(IM)}
    lov = Counter(); vsego = Counter(); shtat_poteryan = 0; lozhnyh = 0
    for t in random.sample(V, 60):
        chist, z0 = maskirovat(t, shtat); lozhnyh += z0.get("[ИМЯ]", 0)   # имена в исходном тексте — без эталона, считаем отдельно
        vid = random.choice(list(vstavki)); x = vstavki[vid]()
        t2 = t + (f" Моя дочь {x} очень боялась." if vid == "imya" else f" Мой номер {x}, перезвоните." if vid == "tel" else f" Пишите на {x}." if vid == "pochta" else f" ИИН {x}.")
        t2 += " Лечила доктор Иванова."
        m, _ = maskirovat(t2, shtat); vsego[vid] += 1; lov[vid] += x not in m
        shtat_poteryan += "Иванова" not in m
    print(f"поймано подставленного: " + ", ".join(f"{k} {lov[k]}/{vsego[k]}" for k in vsego) + f"; имя сотрудника из штата сохранено {60 - shtat_poteryan}/60; "
          f"замен [ИМЯ] в исходных текстах (без эталона — проверить глазами) {lozhnyh}; имён в словаре {len(IMENA)}")
