# -*- coding: utf-8 -*-
"""词典层：内置词库 + 可选 ECDICT 扩展 + 词条组装（含词缀与近形词）。"""
import csv
import os
import re

from app import nlp
from app.affixes import PREFIXES, SUFFIXES
from data.dict_core import DICT as CORE_DICT

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
ECDICT_PATH = os.path.join(DATA_DIR, "ecdict.csv")

DICT = dict(CORE_DICT)
SOURCE = "内置核心词库"
LAST_ERROR = ""
# 常用词集合：内置词库 + ECDICT 里有词频排名或考试标签的词。
# 词缀拆解靠它避免把 moder（ECDICT 里的生僻词）当成 moderately 的词根。
COMMON = set(CORE_DICT)

ECDICT_POS = {
    "n": "n.", "v": "v.", "vt": "v.", "vi": "v.", "a": "adj.", "adj": "adj.",
    "ad": "adv.", "adv": "adv.", "prep": "prep.", "conj": "conj.", "pron": "pron.",
    "num": "num.", "art": "art.", "int": "interj.", "aux": "aux.", "abbr": "n.",
}


def _parse_ecdict_translation(text):
    """ECDICT 的 translation 形如 'n. 算法；[计] 算法'：拆出词性并清掉 [网络]/[医] 这类标签。"""
    first = text.split("；")[0].strip()
    pos, cn = "", first
    m = re.match(r"^([a-z]{1,5})\.\s*(.+)$", first)
    if m and m.group(1) in ECDICT_POS:
        pos = ECDICT_POS[m.group(1)]
        cn = m.group(2)
    cn = re.sub(r"\[[^\]]{0,8}\]", "", cn).strip(" ,，")
    cn = cn.replace(", ", "，").replace(",", "，")
    return pos, cn[:60]


def load_ecdict(path=ECDICT_PATH):
    """若能找到 ECDICT 的 csv（列：word,phonetic,definition,translation,...），就合并进来。"""
    global SOURCE
    if os.environ.get("READWISE_CORE_ONLY") == "1":
        return 0
    if not os.path.exists(path):
        return 0
    added = 0
    try:
        with open(path, "r", encoding="utf-8", errors="ignore", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                word = (row.get("word") or "").strip().lower()
                if not word or not word.isalpha() or len(word) > 24:
                    continue
                raw = (row.get("translation") or "").strip().replace("\\n", "；")
                raw = raw.split("\n")[0]
                if not raw:
                    continue
                # "(Carel)人名" 这类条目是专名占位，会让词缀拆解认错词根
                if raw.startswith("("):
                    continue
                # 有词频排名或考试标签的才算“常用词”，拆解词根时优先
                if (row.get("bnc") or "0") not in ("", "0") or \
                        (row.get("frq") or "0") not in ("", "0") or (row.get("tag") or "").strip():
                    COMMON.add(word)
                pos, cn = _parse_ecdict_translation(raw)
                if not cn:
                    continue
                # 内置词库优先：已有条目（人工校对过）不覆盖
                if word in CORE_DICT:
                    continue
                DICT[word] = {
                    "pos": pos,
                    "cn": cn,
                    "phonetic": (row.get("phonetic") or "").strip(),
                }
                added += 1
    except Exception as exc:
        globals()["LAST_ERROR"] = "%s: %s" % (type(exc).__name__, exc)
        return added
    if added:
        SOURCE = "内置核心词库 + ECDICT(%d)" % added
    return added


def load_dictionary():
    """启动时调用；也供 /api/dict/reload 热加载用。"""
    global WORD_COUNT, SOURCE
    DICT.clear()
    DICT.update(CORE_DICT)
    SOURCE = "内置核心词库"
    COMMON.clear()
    COMMON.update(CORE_DICT)
    load_ecdict()
    WORD_COUNT = len(DICT)
    nlp.bind_dictionary(DICT.keys(), {w: e.get("pos", "") for w, e in DICT.items()}, COMMON)
    return WORD_COUNT


def fingerprint():
    """词库指纹：变了就要让旧的词条卡缓存失效。"""
    return "d1-%d-%d-%d" % (len(DICT), len(PREFIXES), len(SUFFIXES))


WORD_COUNT = 0
load_dictionary()


def get(word):
    return DICT.get(word.lower())


def _edit_distance(a, b):
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if abs(la - lb) > 2:
        return 99
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [0] * lb
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
        prev = cur
    return prev[lb]


def similar_words(word, n=3):
    """编辑距离最近的候选词，供“未收录”时提示。"""
    w = word.lower()
    scored = []
    for cand in DICT:
        if abs(len(cand) - len(w)) > 2:
            continue
        if cand[:1] != w[:1]:
            continue
        d = _edit_distance(w, cand)
        if d <= 2:
            scored.append((d, cand))
    scored.sort()
    return [c for _d, c in scored[:n]]


def _affix_hint(parts):
    """把拆解结果拼成一句可读的释义提示。"""
    if not parts:
        return ""
    chunks = []
    for p in parts:
        if p["kind"] == "prefix":
            chunks.append(p["form"].rstrip("-") + "（" + p["text"].split("；")[0] + "）")
        elif p["kind"] == "root":
            chunks.append(p["form"] + ("（" + p["text"] + "）" if p["text"] else ""))
        else:
            chunks.append(p["form"])
    return " + ".join(chunks)


def lookup_card(raw_word, sentence=""):
    """组装一张词条卡片，这是 /api/lookup 的核心。"""
    word = raw_word.strip().strip(".,;:!?\"'()[]")
    if not word:
        return None
    low = word.lower()
    tokens = nlp.tokens_of(sentence) if sentence else []
    idx = None
    for i, t in enumerate(tokens):
        if t.lower() == low:
            idx = i
            break

    entry = get(low)
    lemma, lemma_note = nlp.lemmatize(word) if not entry else (low, "")
    base_entry = entry or get(lemma)
    form_note = ""
    contraction = None

    # 缩写 / 所有格：don't → do，it's → it，government's → government
    if not base_entry:
        norm = nlp.expand_contraction(low)
        if norm:
            base, aux, note = norm
            base_key = base if get(base) else nlp.lemmatize(base)[0]
            cand = get(base_key)
            if cand:
                base_entry, lemma, lemma_note = cand, base_key, note
                form_note = note
                contraction = {"base": base, "headword": base_key, "aux": aux, "note": note}

    if base_entry:
        if entry:
            pos, pos_cn, conf, pos_src = nlp.resolve_pos(word, base_entry["pos"], tokens, idx)
        else:
            # 变形词 / 缩写词：词性按变形标注，释义取原形
            pos, pos_cn, formed = nlp.surface_pos(low, lemma, base_entry["pos"])
            form_note = form_note or formed
            conf, pos_src = 0.78, ("缩写" if contraction else "词形")
        cn = base_entry["cn"]
        phonetic = base_entry.get("phonetic", "")
    else:
        pos, pos_cn, conf, pos_src = nlp.resolve_pos(word, "", tokens, idx)
        cn = ""
        phonetic = ""

    # 先拆用户选中的原形（能保留 -ed/-s 这类词形信息），拆不动再退到原形词
    affix = nlp.decompose(low)
    if not affix["parts"] and lemma != low:
        affix = nlp.decompose(lemma)
    _fill_root_meaning(affix, low)

    card = {
        "word": word,
        "lemma": lemma if lemma != low else "",
        "lemma_note": lemma_note,
        "form_note": form_note,
        "pos": pos,
        "pos_cn": pos_cn,
        "pos_confidence": round(conf, 2),
        "pos_source": pos_src,
        "phonetic": phonetic,
        "cn": cn,
        "in_dict": bool(base_entry),
        "affix": affix,
        "affix_hint": _affix_hint(affix["parts"]),
        "sentence": sentence,
        "candidates": [] if base_entry else similar_words(word),
        "contraction": contraction,
        "source": SOURCE,
    }
    if not base_entry:
        card["note"] = "词库未收录，以下为词缀与形态推测"
    elif affix["parts"] and not affix["confident"]:
        card["note"] = affix["note"]
    return card


def _short_cn(text, limit=14):
    """取释义的义项一，供词缀拆解里的词根标注使用。"""
    first = (text or "").split("；")[0].strip()
    first = first.split("，")[0].split("(")[0].strip(" ,，")
    return first[:limit]


def _fill_root_meaning(affix, headword):
    """拆解里的词根也要给释义——否则像 moderately 只剩 -ate/-ly 两个词缀，
    用户看不到 moder 是什么意思。词根本身就是被查单词时不用重复。"""
    parts = (affix or {}).get("parts") or []
    for p in parts:
        if p["kind"] != "root":
            continue
        if p["form"] == headword:
            continue
        entry = get(p["form"])
        if not entry:
            continue
        meaning = _short_cn(entry["cn"])
        if meaning:
            p["text"] = (entry.get("pos", "") + " " + meaning).strip()
            p["note"] = ""
    return affix


def stats():
    return {
        "words": WORD_COUNT,
        "source": SOURCE,
        "prefixes": len(PREFIXES),
        "suffixes": len(SUFFIXES),
        "spacy": nlp.SPACY_READY,
    }
