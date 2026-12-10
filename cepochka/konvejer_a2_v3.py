import os
"""Сквозной конвейер модуля А2 «Отзывы», версия 2 (рабочая логика для программирования кабинета).
По каждому отзыву клиники:
  обезличивание (код; штат — из отзывов самой клиники) → «Разбор отзыва» (v6: хороший/плохой, не про нас, поля для хорошего)
  ├─ не про нас → без ответа; координатору задача пожаловаться площадке
  ├─ хороший → «Ответ на хороший» (v4 + банк фраз)
  └─ плохой → «Опасный?» (srochno-v3) → «Тема жалобы» (temy-v11) → «Ушёл?» (ushel) → код: строка таблицы v4 (кому, срок, свяжитесь, варианты, подсказка)
             → «Ответ на плохой» (plohoj-v4: подстраивает вариант таблицы; казахский — переводит)
  → «Редактор тайны» (v3) → «Проверка правил» (код + промпт; только помечает) → подпись → человеку
Накрутка «+» клиники — как в v1 (программа v1d + GigaChat «Накрутка по досье» v3a).
Запуск: GIGA_NO_SSL_VERIFY=1 python konvejer_a2_v2.py <отзывы.csv> "<город>" "<начало названия клиники>" <сколько последних> <метка>
Выход: konvejer2-<метка>.json, konvejer2-<метка>.md."""
import csv, json, os, random, re, sys, time
from collections import Counter, defaultdict
from pathlib import Path
# Копия цепочки внутри модуля: код (gigachat_api, obezlichivanie, kod_pravil) - в этой папке, промпты - в prompty/,
# таблица тем и банк фраз - в tablicy/. Результаты (konvejer3-<метка>.jsonl, konvejer2-<метка>.json/.md,
# log-sboi-gigachat.jsonl) - в папку CEPOCHKA_VYHOD (кабинет передаёт её сам), по умолчанию <модуль>/data/cepochka
# (data/ в git не идёт). Список клиник с накруткой - не часть модуля: нет файла - накрутка «net».
D = Path(__file__).parent; PROMPTY = D / "prompty"; TABLICY = D / "tablicy"
VYHOD = Path(os.environ.get("CEPOCHKA_VYHOD") or (D.parent / "data" / "cepochka")); VYHOD.mkdir(parents=True, exist_ok=True)
SPISOK_NAKRUTKI = D / "algoritm-v1d-kliniki.csv"
sys.path.insert(0, str(D))
import gigachat_api as g
from obezlichivanie import maskirovat
from kod_pravil import proverka_pravil_v2 as proverka_pravil
M = os.environ.get("GIGA_MODEL", "GigaChat-3-Ultra")   # сравнение моделей (AI Studio: GIGA_BACKEND=aistudio)
f_csv, gorod, klinika, N, metka = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5]
csv.field_size_limit(10**9)
tok = Counter()

def spasti_nachalo(txt, schema):
    """«Разбор» зацикливается в одном текстовом поле до max_tokens, JSON обрывается. Берём поля, пришедшие ЦЕЛИКОМ до
    срыва: числа, true/false, законченные строки и массивы строк. Возвращает dict с пометкой _spaseno или None."""
    if not txt: return None
    out = {}
    for k in schema.get("properties", {}):
        m = re.search(r'"%s"\s*:\s*(-?\d+|true|false|"(?:[^"\\]|\\.)*"|\[(?:\s*"(?:[^"\\]|\\.)*"\s*,?)*\s*\])\s*[,}\n]' % re.escape(k), txt)
        if m:
            try: out[k] = json.loads(m.group(1))
            except Exception: pass
    if not all(k in out for k in schema.get("required", []) if k != "sut"): return None   # «суть» не обязательна для спасения — без неё разбор не теряем
    out["_spaseno"] = True
    return out


def chat(system, user, t, schema, mx=1500, spasat=False, rp=None):
    for popytka in range(7):
        try: txt, err, usage = g.chat(M, system, user, temperature=t, max_tokens=mx, schema=schema, repetition_penalty=rp)
        except OSError as e: txt, err, usage = None, f"timed out (сеть: {e})", {}   # таймаут на получении токена ронял бы весь прогон — повтор
        for k, v in (usage or {}).items():
            if isinstance(v, int): tok[k] += v
        if err and ("429" in err or "HTTP 5" in err or "timed out" in str(err).lower()): time.sleep(20 * (popytka + 1)); continue
        if not err and not (txt or "").strip() and popytka < 2: time.sleep(5); continue   # AI Studio иногда отдаёт пустой ответ без ошибки — повтор
        break
    m = re.search(r"\{.*\}", txt or "", re.S)
    try:
        if m: return json.loads(m.group(0))
    except Exception: pass
    # причина сбоя пишется: что вернул GigaChat (иначе «не разобран» без объяснения)
    with open(VYHOD / "log-sboi-gigachat.jsonl", "a", encoding="utf-8") as _f:
        _f.write(json.dumps({"vremya": time.strftime("%Y-%m-%d %H:%M:%S"), "max_tokens": mx, "oshibka": err, "usage": usage,
                             "dlina": len(txt or ""), "nachalo": (txt or "")[:300], "konec": (txt or "")[-300:],
                             "spaseno": bool(spasat and spasti_nachalo(txt, schema))}, ensure_ascii=False) + "\n")
    return spasti_nachalo(txt, schema) if spasat else None

# --- промпты (рабочие версии)
rd = lambda p: p.read_text(encoding="utf-8")
P_RAZBOR = rd(PROMPTY / os.environ.get("RAZBOR", "prompt-razbor-v7.txt"))   # суть по умолчанию - заменить здесь "prompt-razbor-v7.txt" на "prompt-razbor-v7-sut.txt"; разово - RAZBOR=prompt-razbor-v7-sut.txt; v8-g4 - под GigaChat 4
USLUGI = ["лечение кариеса и каналов", "удаление и хирургия", "имплантация", "протезирование, коронки", "ортодонтия, брекеты", "чистка и гигиена", "детская стоматология", "рентген, снимки"]   # общий список стоматологии, пока нет карточки клиники
P_OTVET = rd(PROMPTY / "prompt-otvet-v4.txt")
P_OPAS = rd(PROMPTY / "prompt-srochno-v4.txt")   # + sterilnost, pomoshch_seychas, chek = махинации
P_TEMY = rd(PROMPTY / ("prompt-temy-" + os.environ.get("TEMY", "v14") + ".txt"))   # v13
P_USHEL = rd(PROMPTY / os.environ.get("USHEL", "prompt-ushel-v2.txt"))
P_PLOH = rd(PROMPTY / "prompt-plohoj-v4b.txt")   # v4b «кириллицей»: v3 на казахский плохой отзыв копировал русские варианты, v4 - нет
YAZ_RU = {"russkij": "русский", "kazahskij": "казахский", "drugoj": "русский"}
P_RED = rd(PROMPTY / "prompt-redaktor-v3.txt")
P_PRAV = rd(PROMPTY / os.environ.get("PRAVILA", "prompt-pravila-v1.txt"))
P_NAK = rd(PROMPTY / "prompt-nakrutka-modeli-v3a.txt")
BANK = json.loads(rd(TABLICY / "bank-fraz.json"))
TAB = json.loads(rd(TABLICY / "tablica-v5.json"))
TZ = ["kachestvo", "diagnoz", "bol_na_prieme", "grubost", "vrach_ne_obyasnil", "smena_vracha", "dokumenty", "yazyk", "zapis", "ozhidanie", "ne_dozvonitsya", "otkaz",
      "usloviya_priema", "grafik", "navyazyvanie", "tsenu_ne_nazvali", "obeshchali_ne_to", "bez_soglasiya", "oplata_bez_cheka", "dorogo", "garantiya", "deti",
      "chistota_osnashchenie", "bez_prichiny", "drugoe", "ne_zhaloba"]
S = {"type": "string"}; B = {"type": "boolean"}
SCH_RAZBOR = {"type": "object", "properties": {"otsenka_po_tekstu": {"type": "integer", "enum": [1, 2, 3, 4, 5]}, "ne_pro_nas": B,
    "predlozhenie": B, "predlozhenie_sut": S,   # перенесены в начало — до текстовых полей, где GigaChat зацикливается
    "zamechanie_vid": {"type": "string", "enum": ["net", "ispravimoe", "tsena_bolshe", "dorogo_no_stoit", "dorogo", "pravila"]},
    "yazyk": {"type": "string", "enum": ["russkij", "kazahskij", "drugoj"]}, "detal": S, "akcent": S, "izbegat": S,
    # промпт v6 выдаёт и темы/флаги — без них в схеме ответ не проходил и терялся. Поля нужны схеме, конвейер их не
    # использует.
    "temy": {"type": "array", "items": S}, "temy_zhalob": {"type": "array", "items": S, "maxItems": 3}, "flagi": {"type": "array", "items": S}, "grubost_kto": S, "vid_uslugi": S,
    "tsitata_zhaloby": S, "zamechanie_tsitata": S, "sut_drugoe": S, "chto_eto": S, "kto": {"type": "array", "items": {"type": "object", "properties": {"kak_v_otzyve": S, "status": S}}},
    },   # v7 (predlozhenie, predlozhenie_sut — в начале схемы)
    "required": ["otsenka_po_tekstu", "ne_pro_nas", "predlozhenie", "yazyk"]}   # без required GigaChat поле predlozhenie не выдаёт
if "## 6б. Суть (sut)" in P_RAZBOR:   # промпт с «сутью одной строкой» (prompt-razbor-v7-sut.txt) — поле sut
    # сразу после predlozhenie_sut, до длинных текстовых полей, где GigaChat зацикливается; required — как predlozhenie (без него поле не выдавал).
    # Промпт без этого раздела (v7, v8-g4, v9-g4) — схема прежняя, байт в байт.
    _pr = {}
    for _k, _v in SCH_RAZBOR["properties"].items():
        _pr[_k] = _v
        if _k == "predlozhenie_sut": _pr["sut"] = S
    SCH_RAZBOR = {**SCH_RAZBOR, "properties": _pr, "required": SCH_RAZBOR["required"] + ["sut"]}
SCH_OPAS = {"type": "object", "properties": {"vred": B, "ugroza": B, "soglasie": B, "chek": B, "sterilnost": B, "pomoshch_seychas": B, "svyaz": B, "dovod": S}, "required": ["vred", "ugroza", "soglasie", "chek", "sterilnost", "pomoshch_seychas", "svyaz", "dovod"]}
SCH_TEMY = {"type": "object", "properties": {"temy_zhalob": {"type": "array", "items": {"type": "string", "enum": TZ}, "maxItems": 3}, "grubost_kto": S, "vid_uslugi": S, "sut_drugoe": S}, "required": ["temy_zhalob"]}
SCH_USHEL = {"type": "object", "properties": {"ushel": B, "dovod": S}, "required": ["ushel", "dovod"]}
SCH_TXT = {"type": "object", "properties": {"otvet": S}, "required": ["otvet"]}
SCH_RED = {"type": "object", "properties": {"tekst": S, "ubrano": {"type": "array", "items": S}}, "required": ["tekst", "ubrano"]}
SCH_PRAV = {"type": "object", "properties": {"narusheniya": {"type": "array", "items": {"type": "string", "enum": ["uzhe", "obeshchanie", "spor", "kontakt", "dolzhnost"]}}, "frazy": {"type": "array", "items": S}}, "required": ["narusheniya", "frazy"]}
SCH_NAK = {"type": "object", "properties": {"verdikt": {"type": "string", "enum": ["net", "slaboe", "silnoe"]}, "dolya": {"type": "integer"}, "dovody": {"type": "array", "items": S}}, "required": ["verdikt", "dolya", "dovody"]}
ZAPRET = re.compile(r"зуб|пломб|удал[еёия]|имплант|канал|корон|брекет|протез|нерв|анестез|укол|рентген|снимк|кариес|пульпит|чистк|отбел|десн|\d|\bруб(?:л|\.|\b)|тенге|₸|https?:|www\.|@|\+7", re.I)
ZAKON = re.compile(r"закон|незаконн|по закону|прав потребител|заң", re.I)
METKI_2GIS = re.compile(r"\s*\d+\s+посещени\w*|\s*Отзыв подтверждён")
VID_RU = {"vred": "вред здоровью", "ugroza": "угроза", "soglasie": "без согласия", "chek": "махинации с оплатой", "sterilnost": "стерильность"}
PORYADOK = ["kachestvo", "diagnoz", "bol_na_prieme", "deti", "garantiya", "grubost", "navyazyvanie", "obeshchali_ne_to", "tsenu_ne_nazvali", "vrach_ne_obyasnil", "smena_vracha",
            "zapis", "otkaz", "ne_dozvonitsya", "ozhidanie", "usloviya_priema", "grafik", "dokumenty", "yazyk", "chistota_osnashchenie", "dorogo", "drugoe", "bez_prichiny"]
KOROTKO = re.sub(r"^\d+\s+", "", klinika).split(",")[0].strip()
PODPIS = f"Команда клиники «{KOROTKO}»"

# --- сбор: отзывы клиники
VSE = [r for r in csv.DictReader(open(f_csv, encoding="utf-8-sig"), delimiter=";") if r["город"] == gorod and r["клиника"].startswith(klinika) and r["дата"]]
assert len({r["клиника"] for r in VSE}) == 1, f"клиника не найдена однозначно: {sorted({r['клиника'] for r in VSE})[:5]}"
klinika = VSE[0]["клиника"]
vid = set(); VSE2 = []
for r in sorted(VSE, key=lambda r: r["дата"]):   # копии одного отзыва (2ГИС показывает карточки подряд)
    k = (r["автор"], r["дата"], (r["tekst"] or "")[:200])
    if k not in vid: vid.add(k); VSE2.append(r)
VSE = VSE2; NOVYE = VSE[-N:]
if os.environ.get("OTBOR_DEMO"):   # к ответу — плохие за 12 мес. и хорошие за 3 мес.; штат клиники по-прежнему из всех её отзывов
    NOVYE = [r for r in VSE if (r["звёзд"] in ("1", "2", "3") and r["дата"] >= "2025-12-01") or (r["звёзд"] in ("4", "5") and r["дата"] >= "2026-09-01")]
    NOVYE.sort(key=lambda r: (r["звёзд"] not in ("1", "2", "3"), -int(r["дата"].replace("-", ""))))   # сначала плохие, свежие первыми
if os.environ.get("PEREZAPUSK"):   # перегон только «не разобранных»; штат и накрутка — по всем отзывам клиники
    _vyb = {(x["дата"], x["звёзд"], x["tekst"]) for x in csv.DictReader(open(os.environ["PEREZAPUSK"], encoding="utf-8-sig"), delimiter=";")}
    NOVYE = [r for r in NOVYE if (r["дата"], r["звёзд"], r["tekst"]) in _vyb]
    print("перезапуск: выбрано", len(NOVYE), "из", len(_vyb), file=sys.stderr)

# --- штат из отзывов клиники (без списка штата модуль работает)
OTCH = re.compile(r"\b([А-ЯЁ][а-яё]{2,14})\s+([А-ЯЁ][а-яё]+(?:овна|евна|ична|инична|ович|евич|ьич|овича|евича|овны|евны|кызы|улы))\b")
ROL = re.compile(r"(врач|доктор|стоматолог|хирург|ортодонт|терапевт|ортопед|имплантолог|ассистент|администратор|медсестр|медбике|ресепшн|ресепшен|специалист|главврач|дәрігер)\w*", re.I)
shtat, avt = set(), defaultdict(set)
for r in VSE:
    t = r["tekst"] or ""
    for m in OTCH.finditer(t): shtat.add(m.group(1)); shtat.add(m.group(2))
    for m in re.finditer(r"\b[А-ЯЁ][а-яё]{2,14}\b", t):
        avt[m.group(0)].add(r["автор"])
        if ROL.search(t[max(0, m.start() - 40): m.end() + 25]): shtat.add(m.group(0))
shtat |= {w for w, a in avt.items() if len(a) >= 3}
SHTAT = sorted(shtat)

# --- накрутка «+», как в v1
kod = {(r["город"], r["клиника"], r["направление"]): r["степень"] for r in csv.DictReader(open(SPISOK_NAKRUTKI, encoding="utf-8-sig"), delimiter=";")} if SPISOK_NAKRUTKI.is_file() else {}   # нет списка - у всех клиник «net»
nakrutka = {"plus": {"kod": kod.get((gorod, klinika, "plus"), "net"), "gigachat": None, "itog": "net"}}; OKNA = set()
if nakrutka["plus"]["kod"] != "net":
    from datetime import date as _d, timedelta as _t
    pos = max(r["дата"] for r in VSE); L = [r for r in VSE if r["дата"] >= f"{int(pos[:4]) - 1}{pos[4:]}"]
    dni = Counter(r["дата"] for r in L); plot = {d for d, _ in dni.most_common(3)}
    random.seed(1); a = random.sample([r for r in L if r["дата"] in plot], min(20, sum(1 for r in L if r["дата"] in plot)))
    b = random.sample([r for r in L if r["дата"] not in plot], min(20, sum(1 for r in L if r["дата"] not in plot)))
    st = lambda r: f"- {r['дата']} | {r['звёзд']}★ | автор ({r['отзывов_у_автора']} отз.) | подтв {r['подтверждён'] or '—'} | {maskirovat(r['tekst'][:300], SHTAT)[0]}"
    dos = "\n".join(["# Клиника", "", f"Отзывов у клиники за последние 12 месяцев: {len(L)}.", "", "## Отзывы из трёх самых плотных дней последних 12 месяцев (до 20)"]
                    + [st(r) for r in sorted(a, key=lambda r: r["дата"])] + ["", "## Случайные отзывы из остальных дней последних 12 месяцев (до 20)"] + [st(r) for r in sorted(b, key=lambda r: r["дата"])])
    v = chat(P_NAK, dos, 0.1, SCH_NAK, 800) or {}
    nakrutka["plus"].update(gigachat=v.get("verdikt"), dovody=v.get("dovody"), itog="silnoe" if v.get("verdikt") == "silnoe" else "slaboe")
    OKNA = {str(_d.fromisoformat(x) + _t(days=k)) for x in plot for k in range(7)}

# --- по каждому новому отзыву
out, last, rot = [], [], Counter()
for r in NOVYE:
    ishodnyj = METKI_2GIS.sub("", r["tekst"] or "").strip()   # исходный текст - только в запись (для базы кабинета), в GigaChat не идёт
    tekst, zam = maskirovat(ishodnyj, SHTAT)
    rz = chat(P_RAZBOR, json.dumps({"klinika": klinika, "uslugi": USLUGI, "sotrudniki": SHTAT, "otzyv": {"tekst": tekst}}, ensure_ascii=False), 0.1, SCH_RAZBOR, int(os.environ.get("RAZBOR_MX", "1500")),
              spasat=True, rp=float(os.environ.get("RAZBOR_RP", "0")) or None) or {}   # зацикливание — спасаем начало, штраф за повторы
    ots = rz.get("otsenka_po_tekstu") or 0; pom = []
    if rz.get("_spaseno"): pom.append("разбор неполный: GigaChat зациклился, ответ оборвался — взяты поля до срыва")
    if not ots:
        pom.append("не разобран (GigaChat не ответил) — проверьте"); ots = int(r["звёзд"]) if r["звёзд"].isdigit() else 0
    if len(tekst) < 40 and r["звёзд"].isdigit() and ots and abs(int(r["звёзд"]) - ots) >= 2:
        pom.append(f"короткий текст: по тексту {ots}, звёзд {r['звёзд']} — маршрут по звёздам"); ots = int(r["звёзд"])
    rec = {"data": r["дата"], "zvezd": r["звёзд"], "tekst": tekst, "tekst_ishodnyj": ishodnyj, "zamaskirovano": zam, "razbor": rz, "pometki": pom}
    if isinstance(rz.get("sut"), str) and rz["sut"].strip(): rec["sut"] = rz["sut"].strip()   # суть одной строкой — верхним полем для импорта кабинета; старый промпт её не даёт — поля нет
    yazyk = rz.get("yazyk", "russkij")
    if rz.get("ne_pro_nas"):
        rec.update(put="не про нас", komu="координатор", srok="—", zadacha="пожаловаться площадке: отзыв не об этой организации", otvet="", chernovik="", posle_redaktora="", narusheniya=[]); out.append(rec); open(VYHOD / f"konvejer3-{metka}.jsonl", "a", encoding="utf-8").write(json.dumps(rec, ensure_ascii=False) + "\n"); continue   # «не про нас»/«не жалоба» тоже пишутся в файл (и в кабинет); поля узлов пустые — запись того же вида, что у всех
    if ots >= 4:   # хороший
        rec.update(put="хороший" + (" (окно всплеска накрутки — не отвечать до проверки человеком)" if nakrutka["plus"]["itog"] == "silnoe" and r["звёзд"] == "5" and r["дата"] in OKNA else ""), komu="координатор", srok="24 ч")
        vidz = rz.get("zamechanie_vid", "net") if ots == 4 else "net"
        # грубость при любом пути должна попасть к управляющему: у хорошего с замечанием — узел «Тема», чтобы грубость
        # внутри хорошего отзыва дошла до управляющего (кабинет берёт грубость из temy при любом пути)
        if rz.get("zamechanie_vid", "net") != "net" or rz.get("zamechanie_tsitata"):
            _tm = chat(P_TEMY, tekst, 0.1, SCH_TEMY, 600) or {}
            _t = [t for t in (_tm.get("temy_zhalob") or []) if t not in ("ne_zhaloba", "bez_prichiny")]
            if _t: rec["temy"] = _t
            if "grubost" in _t: pom.append("хороший отзыв, но есть грубость — управляющему")
        fraza = (BANK.get(vidz) or [""])[0] if yazyk == "russkij" else ""
        u = json.dumps({"otzyv": tekst, "razbor": {k: rz.get(k, "") for k in ("detal", "akcent", "izbegat", "yazyk")}, "FRAZA_O_ZAMECHANII": fraza,
                        "NE_NACHINAJ_S": sorted({" ".join(re.findall(r"[\wёЁ]+", x.lower())[:3]) for x in last[:10]})}, ensure_ascii=False)
        t2 = None
        for _ in range(4):
            t2, err, usage = g.chat(M, P_OTVET, u, temperature=0.7)
            if err and ("429" in err or "HTTP 5" in err): time.sleep(30); continue
            break
        chern = (t2 or "").strip().strip("«»\"").strip()
        if fraza and fraza not in chern: chern = (chern + " " + fraza).strip()
        last.insert(0, chern); rec["obrazec"] = ""
    else:   # плохой
        op = chat(P_OPAS, tekst, 0.1, SCH_OPAS, 400) or {}
        vidy = [k for k in ("vred", "ugroza", "soglasie", "chek", "sterilnost") if op.get(k)]
        tm = chat(P_TEMY, tekst, 0.1, SCH_TEMY, 600) or {}
        temy = sorted([t for t in (tm.get("temy_zhalob") or []) if t not in ("ne_zhaloba",)], key=lambda t: PORYADOK.index(t) if t in PORYADOK else 99) or (["ne_zhaloba"] if "ne_zhaloba" in (tm.get("temy_zhalob") or []) else ["bez_prichiny"])
        if not tm: pom.append("тема не определена (сбой) — проверьте")
        us = (chat(P_USHEL, tekst, 0.1, SCH_USHEL, 300) or {}).get("ushel")
        glav = temy[0]
        if glav in ("bez_soglasiya", "oplata_bez_cheka") and not vidy: vidy = ["soglasie" if glav == "bez_soglasiya" else "chek"]   # тема-риск без флага — считаем опасной
        row = TAB["temy"].get(glav) or TAB["temy"].get("drugoe")
        if glav == "ozhidanie" and re.search(r"недел|месяц|ждал[аи]? (приёма|приема|записи)", tekst, re.I): row = TAB["temy"]["ozhidanie_nedeli"]
        if glav == "zapis" and re.search(r"без очереди|своих|пропуска", tekst, re.I): row = TAB["temy"]["zapis_ochered"]
        if glav == "ne_zhaloba" and rz.get("predlozhenie"):   # «не жалоба» с пожеланием — короткий ответ-благодарность; само пожелание уходит управляющему по полю predlozhenie
            # ответ хорошего отзыва пишет GigaChat, узел «Ответ» (P_OTVET, правило «пиши на языке отзыва» - казахский
            # тоже)
            _rz = {k: rz.get(k, "") for k in ("detal", "izbegat", "yazyk")}   # первый прогон №12: без этого ответ не упоминал пожелание → акцент задаём кодом
            _rz["akcent"] = f"пациент высказал пожелание: {rz.get('predlozhenie_sut') or 'см. отзыв'} — поблагодарить за него и сказать, что пожелание передали руководству клиники; ничего не обещать"
            u = json.dumps({"otzyv": tekst, "razbor": _rz, "FRAZA_O_ZAMECHANII": "",
                            "NE_NACHINAJ_S": sorted({" ".join(re.findall(r"[\wёЁ]+", x.lower())[:3]) for x in last[:10]})}, ensure_ascii=False)
            t2 = None
            for _ in range(4):
                t2, err, usage = g.chat(M, P_OTVET, u, temperature=0.7)
                if err and ("429" in err or "HTTP 5" in err): time.sleep(30); continue
                break
            otv = (t2 or "").strip().strip("«»\"").strip()
            if not otv: pom.append("ответ не написан (сбой GigaChat) — напишите сами")
            else: last.insert(0, otv)
            rec.update(put="не жалоба", komu="координатор", srok="24 ч", temy=temy, zadacha="поблагодарить за пожелание (оно передано управляющему)")
            if otv:   # тот же хвост, что у всех: Редактор → Проверка правил → подпись
                red = chat(P_RED, json.dumps({"chernovik": otv, "sotrudniki": SHTAT, "najdeno_kodom": [m.group(0) for m in ZAPRET.finditer(otv)]}, ensure_ascii=False), 0.1, SCH_RED, 700) or {}
                itog = red.get("tekst") or otv
                pr = chat(P_PRAV, "опасный: нет\nОтвет клиники: " + itog, 0.1, SCH_PRAV, 400) or {}
                nar = proverka_pravil(itog, False, pr)
                if nar: pom.append("проверка правил: " + ", ".join(nar))
                rec.update(chernovik=otv, posle_redaktora=itog, ubrano=red.get("ubrano"), narusheniya=nar, otvet=itog + "\n\n" + PODPIS)
            else: rec["otvet"] = ""
            out.append(rec); open(VYHOD / f"konvejer3-{metka}.jsonl", "a", encoding="utf-8").write(json.dumps(rec, ensure_ascii=False) + "\n"); continue
        if glav == "ne_zhaloba":
            rec.update(put="не жалоба", komu="координатор", srok="—", temy=temy, zadacha="ответить на вопрос или «не отвечать» с причиной", otvet="", chernovik="", posle_redaktora="", narusheniya=[]); out.append(rec); open(VYHOD / f"konvejer3-{metka}.jsonl", "a", encoding="utf-8").write(json.dumps(rec, ensure_ascii=False) + "\n"); continue   # «не про нас»/«не жалоба» тоже пишутся в файл (и в кабинет); поля узлов пустые — запись того же вида, что у всех
        if vidy:
            komu, srok, svyaz = "УПРАВЛЯЮЩИЙ (опасный: " + ", ".join(VID_RU[v] for v in vidy) + ")", "без срока — напоминание", True
            varianty = TAB["opasnye"][vidy[0]]
            # в подсказке опасных - только что писать; постоянных фраз-запретов нет
            podsk = "Если пациент пишет о суде или о вреде здоровью, до ответа покажите отзыв юристу. " + row["podskazka"]
        else:
            komu, srok, svyaz = "координатор", "до конца следующего дня + полный за 3 дня" if row["razbor"] else "до конца следующего дня", row["svyazhites"]
            varianty, podsk = row["varianty"], row["podskazka"]
        if op.get("svyaz"): pom.append("просит связаться — срочно ресепшену/координатору")
        if op.get("pomoshch_seychas") and not vidy and not us:   # «ушёл к другому» — не «сейчас» (ушёл лечиться в другое место - помощь сейчас не нужна)
            srok = "СРОЧНО, в тот же день"; pom.append("нужна помощь сейчас — связаться сегодня; управляющий видит отзыв и ответ")
            varianty = [TAB["metki"]["pomoshch_seychas"]["otvet"].replace("вас беспокоит {chto}", "вас беспокоит то, о чём вы пишете")]
        if not vidy and ZAKON.search(tekst): podsk += "; пациент ссылается на закон — согласуйте ответ с управляющим"
        dobavit = []
        if us: dobavit.append(TAB["metki"]["ushel_svyaz" if svyaz else "ushel_bez"]); pom.append("ушёл к другим → модуль возврата")
        # фраза «прочитали и остальные замечания» — только если есть тема из другой зоны (при одной по сути жалобе из
        # двух тем одной зоны она звучит странно). Требует проверки человеком.
        if any((TAB["temy"].get(t) or {}).get("zona") != row["zona"] for t in temy[1:]): dobavit.append(TAB["metki"]["neskolko_tem"])
        obrazec = varianty[rot[glav] % len(varianty)] if varianty else ""; rot[glav] += 1
        js = chat(P_PLOH, json.dumps({"otzyv": tekst, "tema": row["nazvanie"], "drugie_temy": [(TAB["temy"].get(t) or {}).get("nazvanie", t) for t in temy[1:]], "varianty": varianty,
                                      "svyazhites": svyaz, "opasnyj": ", ".join(VID_RU[v] for v in vidy), "yazyk": YAZ_RU.get(yazyk, "русский"), "dobavit": dobavit}, ensure_ascii=False), 0.5, SCH_TXT, 700) or {}
        chern = js.get("otvet") or (obrazec + (" " + " ".join(dobavit) if dobavit else ""))
        if not js.get("otvet"): pom.append("черновик GigaChat не получен — подставлен образец")
        rec.update(put="плохой" + (" — ОПАСНЫЙ" if vidy else ""), komu=komu, srok=srok, temy=temy, opasnyj=vidy, ushel=bool(us), zona=row["zona"], podskazka=podsk, obrazec=obrazec,
                   sut_drugoe=tm.get("sut_drugoe", ""), zadacha_obratilsya=("если пациент выйдет на связь — довести до решения; отметить «вышел на связь: да/нет, чем закончилось»" if svyaz else ""))
    red = chat(P_RED, json.dumps({"chernovik": chern, "sotrudniki": SHTAT, "najdeno_kodom": [m.group(0) for m in ZAPRET.finditer(chern)]}, ensure_ascii=False), 0.1, SCH_RED, 700) or {}
    itog = red.get("tekst") or chern
    opas_otv = bool(rec.get("opasnyj"))
    pr = chat(P_PRAV, ("опасный: да" if opas_otv else "опасный: нет") + "\nОтвет клиники: " + itog, 0.1, SCH_PRAV, 400) or {}
    nar = proverka_pravil(itog, opas_otv, pr)   # гибрид: контакт и должность — код; уже/обещание/спор — GigaChat, «уже» — если во фразе прошедшее время
    if nar: pom.append("проверка правил: " + ", ".join(nar) + (" — " + "; ".join(pr.get("frazy") or [])[:200] if pr.get("frazy") else ""))
    if ZAPRET.search(itog): pom.append("после редактора осталось: " + ", ".join(sorted({m.group(0) for m in ZAPRET.finditer(itog)})))
    rec.update(chernovik=chern, posle_redaktora=itog, ubrano=red.get("ubrano"), narusheniya=nar, otvet=(itog + "\n\n" + PODPIS) if itog else "")
    out.append(rec)
    with open(VYHOD / f"konvejer3-{metka}.jsonl", "a", encoding="utf-8") as _f: _f.write(json.dumps(rec, ensure_ascii=False) + "\n")   # сохраняем по ходу — долгий прогон не теряется при сбое

(VYHOD / f"konvejer2-{metka}.json").write_text(json.dumps({"klinika": klinika, "shtat_iz_otzyvov": SHTAT, "nakrutka": nakrutka, "otzyvy": out, "tokeny": dict(tok)}, ensure_ascii=False, indent=1), encoding="utf-8")
md = [f"# Конвейер А2 v2: {gorod}, {klinika} — последние {len(out)} отзывов", "", f"Накрутка «+»: программа {nakrutka['plus']['kod']}, GigaChat {nakrutka['plus']['gigachat']} → **{nakrutka['plus']['itog']}**. Штат из отзывов: {len(SHTAT)} имён.", ""]
for i, o in enumerate(out, 1):
    md += [f"## {i}. {o['data']}, {o['zvezd']}★ — {o['put']}", "", f"> {o['tekst'][:600]}", "", f"- Кому: {o.get('komu')}; срок: {o.get('srok')}" + (f"; темы: {o.get('temy')}; зона: {o.get('zona')}" if o.get("temy") else "")]
    if o.get("podskazka"): md.append(f"- Подсказка: {o['podskazka']}")
    if o.get("zadacha"): md.append(f"- Задача: {o['zadacha']}")
    if o.get("obrazec"): md.append(f"- Образец из таблицы: {o['obrazec']}")
    if o.get("chernovik"): md += [f"- Черновик GigaChat: {o['chernovik']}", f"- После редактора: {o.get('posle_redaktora', '')}"]
    if o["pometki"]: md.append(f"- Пометки: {'; '.join(o['pometki'])}")
    md.append("")
md.append(f"Токены: {dict(tok)}")
(VYHOD / f"konvejer2-{metka}.md").write_text("\n".join(md), encoding="utf-8")
print(f"{metka}: отзывов {len(out)}; пути {Counter(o['put'] for o in out)}; пометок {sum(len(o['pometki']) for o in out)}; токены {dict(tok)}")
