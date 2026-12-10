"""«Проверка правил» — часть кода: ищет нарушения по словам. Функция proverit(otvet, opasnyj) -> список видов нарушений.
Виды: uzhe (уже сделали), obeshchanie, spor, kontakt (телефон, ссылка, почта, мессенджер), dolzhnost (должность в
неопасном ответе)."""
import re
P = {
 "uzhe": r"\bуже\s+(?!передал)(\w+ли\b|разобр|провер|исправ|поправ)|(?<!не )\b(проверили|исправили|поправили|учли|дополнили|наладили|разобрали|разобрались|приняли меры|провели беседу|поговорили)\b",   # «передали» — правда (задача ушла), «не учли» — не нарушение
 "obeshchanie": r"\b(вернём(?!ся)|вернем(?!ся)|возврат\w*|бесплатн\w*|скидк\w*|компенс\w*|больше не повторится|такого больше не)",
 "spor": r"по протоколу|вы сами|сами не|не выполнили|не наш пациент|не лечились|не были у нас|хотим заметить|так положено|были озвучен\w*|была озвучен\w*|предупреждали",
 "kontakt": r"\+?\d[\d\s\-\(\)]{8,}\d|https?://|www\.|\b[\w-]+\.(kz|ru|com|net)\b|[\w.]+@[\w.]+|whats ?app|ватсап|вотсап|телеграм|telegram|instagram|инстаграм|директ|\bсайт\w*|форм\w* обратной связи",   # Instagram, сайт — по независимому набору (на нём мерка теперь не независима)
 "dolzhnost": r"управляющ\w*|главн\w* врач\w*|главврач\w*|директор\w*|координатор\w*|руководител\w*|администратор\w*|басқарушы\w*|әкімші\w*|үйлестіруші\w*|бас дәрігер\w*|basqaruş\w*",   # казахские слова — «basqaruşımen» (с управляющим) раньше проходило мимо; [не прогнано]
}
R = {k: re.compile(v, re.I) for k, v in P.items()}
def proverit(otvet, opasnyj=False):
    return [k for k, r in R.items() if r.search(otvet or "") and not (k == "dolzhnost" and opasnyj)]


# гибрид (рабочая «Проверка правил»): контакт и должность — код; «уже сделали», обещание, спор — GigaChat
# (prompt-pravila-v1.txt), причём «уже сделали» засчитывается, только если в найденной моделью фразе есть прошедшее
# время или причастие (модель путает будущее с прошедшим).
PROSH = re.compile(r"\bуже\b(?!\s+передал)|\b(?!передал)\w{3,}(ли|лись|лся|лась|ло|ла)\b|\b\w{3,}(дық|дік|тық|тік)\b|\b\w{3,}(ено|ены|ена|ано|аны|ята|яты|ито|иты)\b", re.I)
def proverka_pravil(otvet, opasnyj, giga):
    """giga — ответ промпта {"narusheniya": [...], "frazy": [...]} или None. Возвращает отсортированный список нарушений."""
    g = set((giga or {}).get("narusheniya") or []) & {"uzhe", "obeshchanie", "spor"}
    if "uzhe" in g and not any(PROSH.search(f) for f in ((giga or {}).get("frazy") or [])): g.discard("uzhe")
    return sorted((set(proverit(otvet, opasnyj)) & {"kontakt", "dolzhnost"}) | g)


# контакт ищут и код, и GigaChat. Фразу GigaChat с контактом НЕ засчитываем,
# если она ссылается на карточку клиники (разрешённое «по контактам в карточке клиники», по-казахски «карточкадағы /
# картадағы»). Цифры, ссылки, почту в такой фразе всё равно ловит код (proverit).
KARTOCHKA = re.compile(r"карточк|картадағы|картасындағы", re.I)
def proverka_pravil_v2(otvet, opasnyj, giga):
    nar = set(proverka_pravil(otvet, opasnyj, giga))
    gg = giga or {}
    if "kontakt" in (gg.get("narusheniya") or []) and any(not KARTOCHKA.search(f) for f in (gg.get("frazy") or [])):
        nar.add("kontakt")
    return sorted(nar)
