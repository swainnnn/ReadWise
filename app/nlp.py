# -*- coding: utf-8 -*-
"""分词、断句、词形还原、词性判定与词缀拆解。

这一层对应开题报告里的“智能能力层”。默认实现是纯规则版本（零依赖、可离线），
如果环境里装了 spaCy 与 en_core_web_sm，会自动切换到 spaCy 做词性标注与词形还原。
"""
import re

from app.affixes import PREFIXES, SUFFIXES, ROOTS, IRREGULAR

try:  # 可选依赖：装了就用，没装就走规则
    import spacy  # type: ignore

    _NLP = None
    try:
        _NLP = spacy.load("en_core_web_sm")
    except Exception:
        _NLP = None
except Exception:  # pragma: no cover
    spacy = None  # type: ignore
    _NLP = None

SPACY_READY = _NLP is not None

POS_CN = {
    "n.": "名词", "v.": "动词", "adj.": "形容词", "adv.": "副词",
    "prep.": "介词", "conj.": "连词", "pron.": "代词", "num.": "数词",
    "art.": "冠词", "interj.": "感叹词", "aux.": "助动词",
}

WORD_RE = re.compile(r"[A-Za-z]+(?:['\u2019-][A-Za-z]+)*")

ABBREV = {
    "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "etc", "e.g", "i.e",
    "u.s", "u.k", "fig", "no", "inc", "ltd", "co", "cf", "al", "approx", "dept",
}

# 这些词是整体词义，拆开反而误导，直接跳过词缀拆解
NO_DECOMPOSE = {
    "understand", "undertake", "university", "interest", "important",
    "upset", "utter", "under", "upon", "unless", "until", "uncle",
}


def split_sentences(paragraph):
    """把一段文字切成句子，尽量避开 Mr. / e.g. / 3.5 这类假句号。"""
    text = paragraph.strip()
    if not text:
        return []
    out, buf = [], ""
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        buf += ch
        if ch in ".!?":
            # 省略号、缩写、小数点都不算句子边界
            if ch == "." and i + 1 < n and text[i + 1].isdigit():
                i += 1
                continue
            if ch == "." and i > 0 and text[i - 1].isdigit():
                i += 1
                continue
            tail = buf[:-1].strip().split()
            last = tail[-1].lower().rstrip(".") if tail else ""
            rest = text[i + 1:i + 4].lstrip()
            boundary = (rest == "") or (rest[:1].isupper()) or rest[:1] in "\"\u201c\u2018("
            if last in ABBREV or (len(last) == 1 and last.isalpha()):
                boundary = False
            if boundary:
                out.append(buf.strip())
                buf = ""
        i += 1
    if buf.strip():
        out.append(buf.strip())
    return [s for s in out if s]


def parse_article(text):
    """切段落、切句子，生成稳定的段落号与句号（供前端定位划词位置）。"""
    raw_paras = [p.strip() for p in re.split(r"\n\s*\n", text.replace("\r\n", "\n")) if p.strip()]
    if len(raw_paras) <= 1:  # 没有空行时按单换行切
        raw_paras = [p.strip() for p in text.replace("\r\n", "\n").split("\n") if p.strip()]
    paragraphs = []
    total_words = 0
    for pi, para in enumerate(raw_paras):
        sents = []
        for si, sent in enumerate(split_sentences(para)):
            words = WORD_RE.findall(sent)
            total_words += len(words)
            sents.append({"id": f"p{pi}s{si}", "text": sent, "words": len(words)})
        paragraphs.append({"index": pi, "sentences": sents})
    return {
        "paragraphs": paragraphs,
        "sentence_count": sum(len(p["sentences"]) for p in paragraphs),
        "word_count": total_words,
    }


# ---------------------------------------------------------------- lemmatize
def _spacy_lemma(token):
    if not SPACY_READY:
        return None
    doc = _NLP(token)
    if len(doc) == 1:
        return doc[0].lemma_.lower()
    return None


def lemmatize(word):
    """返回 (原形, 词形说明)。失败时原样返回。"""
    w = word.lower().strip("'\u2019-")
    if not w:
        return word, ""
    if w in IRREGULAR:
        return IRREGULAR[w], "不规则变化"

    lemma = _spacy_lemma(w)
    if lemma and lemma != w and lemma != "-pron-":
        return lemma, "spaCy 词形还原"

    rules = [
        (r"(.+)ies$", lambda m: m.group(1) + "y", "复数：-ies → y"),
        (r"(.+)ves$", lambda m: m.group(1) + "f", "复数：-ves → f"),
        (r"(.+[^s])s$", lambda m: m.group(1), "复数或第三人称单数：去 -s"),
        (r"(.+)ied$", lambda m: m.group(1) + "y", "过去式：-ied → y"),
        (r"(.+)ed$", lambda m: m.group(1), "过去式或过去分词：去 -ed"),
        (r"(.+)ying$", lambda m: m.group(1) + "ie", "现在分词：-ying → ie"),
        (r"(.+)ing$", lambda m: m.group(1), "现在分词：去 -ing"),
        (r"(.+)est$", lambda m: m.group(1), "最高级：去 -est"),
        (r"(.+)er$", lambda m: m.group(1), "比较级：去 -er"),
    ]
    for pattern, fn, note in rules:
        m = re.match(pattern, w)
        if not m:
            continue
        cand = fn(m)
        for variant in (cand, cand + "e", cand[:-1] if len(cand) > 2 and cand[-1] == cand[-2] else None):
            if variant and variant in _DICT_WORDS:
                return variant, note
    return w, ""


_DICT_WORDS = set()
_POS_MAP = {}
_COMMON = set()


def expand_contraction(word):
    """把 don't / it's / government's 这类缩写与所有格还原成可查的形式。

    返回 (base, aux, note) 或 None。base 用于查词库，note 用于卡片提示。
    """
    w = word.lower().replace("\u2019", "'").strip("'")
    if "'" not in w:
        return None
    if w.endswith("n't"):
        base = w[:-3]
        base = {"wo": "will", "ca": "can", "sha": "shall", "ai": "be"}.get(base, base)
        if base.endswith("s") and base[:-1] in _DICT_WORDS:  # isn't / wasn't / hasn't
            pass
        return base, "not", "否定缩写：" + base + " not"
    for suf, aux, note in (
        ("'re", "are", "缩写：are"),
        ("'ve", "have", "缩写：have"),
        ("'ll", "will", "缩写：will"),
        ("'d", "would", "缩写：would / had"),
        ("'m", "am", "缩写：am"),
        ("'s", "", "所有格 / is / has 的缩写"),
    ):
        if w.endswith(suf):
            base = w[: -len(suf)]
            if not base:
                return None
            return base, aux, note
    return None


def bind_dictionary(words, pos_map=None, common=None):
    """由 dict 层注入词典词表、词性表与“常用词”集合，供还原与拆解做校验。"""
    _DICT_WORDS.clear()
    _DICT_WORDS.update(words)
    _POS_MAP.clear()
    if pos_map:
        _POS_MAP.update(pos_map)
    _COMMON.clear()
    _COMMON.update(common if common is not None else _DICT_WORDS)


def in_dictionary(word):
    return word.lower() in _DICT_WORDS


# ---------------------------------------------------------------- POS
NOUN_TRIGGERS = {"the", "a", "an", "this", "that", "these", "those", "my", "your",
                 "his", "her", "its", "our", "their", "some", "any", "no", "every",
                 "each", "another", "such", "both", "many", "much", "few", "several"}
ADJ_TRIGGERS = {"very", "so", "too", "quite", "rather", "extremely", "highly",
                "really", "more", "most", "less", "least", "fairly", "pretty"}
MODALS = {"will", "would", "can", "could", "may", "might", "must", "shall", "should",
          "do", "does", "did", "not", "to", "cannot"}


def _suffix_pos(word):
    """按后缀猜词性，返回候选列表。"""
    out = []
    for suf, (pos, _cn, kind) in sorted(SUFFIXES.items(), key=lambda kv: -len(kv[0])):
        if len(word) > len(suf) + 2 and word.endswith(suf):
            if kind == "inflect":
                if suf == "er":
                    continue
                if suf in ("ed", "ing", "s", "es", "est"):
                    out.append("v." if suf != "est" else "adj.")
            else:
                out.append(pos.split("/")[0])
            if out:
                break
    return out


def guess_pos(word, tokens=None, index=None):
    """返回 (词性, 中文词性名, 置信度 0-1)。"""
    w = word.lower()
    if tokens and index is not None:
        prev = tokens[index - 1].lower() if index > 0 else ""
        nxt = tokens[index + 1].lower() if index + 1 < len(tokens) else ""
    else:
        prev = nxt = ""

    # 上下文优先，因为同一个词在不同句子里词性不同
    if prev in NOUN_TRIGGERS and not w.endswith("ly"):
        return "n.", POS_CN["n."], 0.86
    if prev in ADJ_TRIGGERS:
        return ("adv." if w.endswith("ly") else "adj."), POS_CN["adv." if w.endswith("ly") else "adj."], 0.8
    if prev in MODALS and not w.endswith(("ed", "ing", "ly")):
        return "v.", POS_CN["v."], 0.82
    if nxt == "of":
        return "n.", POS_CN["n."], 0.78

    cands = _suffix_pos(w)
    if cands:
        cand = cands[0]
        return cand, POS_CN.get(cand, cand), 0.72
    return "n.", POS_CN["n."], 0.4


def resolve_pos(word, dict_pos, tokens=None, index=None):
    """词库词性 + 上下文/后缀 综合判断。dict_pos 形如 "n./v."。"""
    options = [p.strip() for p in dict_pos.split("/") if p.strip()] if dict_pos else []
    ctx_pos, ctx_cn, conf = guess_pos(word, tokens, index)
    if len(options) == 1:
        return options[0], POS_CN.get(options[0], options[0]), max(conf, 0.9), "词库"
    if options and ctx_pos in options:
        return ctx_pos, POS_CN.get(ctx_pos, ctx_pos), 0.85, "上下文"
    if options:
        return options[0], POS_CN.get(options[0], options[0]), 0.6, "词库首义"
    return ctx_pos, ctx_cn, conf, "推测"


def surface_pos(surface, lemma, lemma_pos):
    """变形词（-s/-ed/-ing）的词性：以原形词性为基准，标注词形。"""
    s = surface.lower()
    lp = (lemma_pos or "").split("/")[0].strip()
    if s.endswith("ing"):
        return "v./adj.", "动词的 -ing 形式（可作形容词）", "现在分词/动名词"
    if s.endswith("ed") and not s.endswith("eed"):
        return "v./adj.", "动词的 -ed 形式（可作形容词）", "过去式/过去分词"
    if s.endswith("s") and not s.endswith("ss"):
        if lp.startswith("n"):
            return "n.", "名词（复数）", "复数"
        if lp.startswith("v"):
            return "v.", "动词（第三人称单数）", "第三人称单数"
    return (lemma_pos or "n."), POS_CN.get(lp or "n.", "名词"), ""


# ---------------------------------------------------------------- affixes
def _rescue(root):
    """拼写补偿：双写辅音、去 e、y/i 互换。"""
    cands = [root]
    if len(root) > 2 and root[-1] == root[-2]:
        cands.append(root[:-1])
    if len(root) > 2 and root[-1] == "i":
        cands.append(root[:-1] + "y")
    if len(root) > 2 and root[-2] == "i":
        cands.append(root[:-2] + "y")
    cands.append(root + "e")
    return cands


def _best_root(stem):
    """词干 → 词库里的原形。多个候选时优先常用词：
    ECDICT 里 argu、carel 这类生僻/人名条目会抢先命中，把 argue、care 挤掉。"""
    hits = []
    for cand in _rescue(stem):
        if cand in _DICT_WORDS:
            hits.append((2 if cand in _COMMON else 1, cand, True))
        elif cand in ROOTS:
            hits.append((0, cand, False))
    if not hits:
        return None, False
    hits.sort(key=lambda h: -h[0])
    _rank, cand, is_word = hits[0]
    return cand, is_word


def _spelling_note(stem, root):
    """说明词干与词库原形之间的拼写变化。"""
    if stem == root:
        return ""
    if stem + "e" == root:
        return "去 e"
    if len(stem) == len(root) + 1 and stem[:-1] == root and stem[-1] == stem[-2]:
        return "双写辅音"
    if len(stem) == len(root) and stem[:-1] + "y" == root and stem[-1] == "i":
        return "y 变 i"
    if stem[:-1] == root:
        return "去词尾字母"
    return "拼写调整"


def _pick_root_part(root, is_word, spelling):
    if is_word:
        return {"kind": "root", "form": root, "text": "", "note": spelling}
    return {"kind": "root", "form": root, "text": ROOTS[root][0],
            "note": "词根 · " + ROOTS[root][1]}


def _suffix_matches(stem, min_root=3):
    """所有能从这个词尾剥下来的后缀（长的在前）。"""
    out = [s for s in SUFFIXES if len(stem) - len(s) >= min_root and stem.endswith(s)]
    out.sort(key=len, reverse=True)
    return out


def _chains(body):
    """枚举 0~2 层后缀组合，返回 [(剥下的后缀列表, 词干), ...]。"""
    chains = [([], body)]
    for s1 in _suffix_matches(body):
        stem1 = body[: -len(s1)]
        chains.append(([s1], stem1))
        for s2 in _suffix_matches(stem1):
            chains.append(([s1, s2], stem1[: -len(s2)]))
    return chains


def decompose(word):
    """拆解词缀，返回 {parts, root, confident, note}。

    拆完后会把 prefix + 词干 + 后缀 拼回原词做校验，拼不回来就不接受这次拆解。
    """
    w = word.lower().strip("'\u2019-")
    if not w or len(w) < 4 or w in NO_DECOMPOSE:
        return {"parts": [], "root": None, "confident": False, "note": ""}

    best = None
    candidates = [""] + sorted(PREFIXES, key=len, reverse=True)
    for pre in candidates:
        if pre and not w.startswith(pre):
            continue
        if pre and len(w) - len(pre) < 3:
            continue
        body = w[len(pre):]
        if len(body) < 3:
            continue
        # 从词尾依次剥后缀（最外层先剥），最多两层
        for suffixes, stem in _chains(body):
            if not pre and not suffixes:  # 没有任何词缀，不算拆解
                continue
            if len(stem) < 3:
                continue
            # 结构校验：前缀 + 词干 + 后缀必须原样拼回原词
            if pre + stem + "".join(reversed(suffixes)) != w:
                continue
            root, is_word = _best_root(stem)
            if not root:
                continue
            # 英语里不会连着两个屈折后缀：happiness 是 happy+ness，
            # 不能被拆成 hap-pin + -es + -s；感叹 -er 若是施动者则算构词
            inflections = 0
            for suf in suffixes:
                if SUFFIXES[suf][2] != "inflect":
                    continue
                if suf == "er" and _POS_MAP.get(root, "").startswith("v"):
                    continue
                inflections += 1
            if inflections > 1:
                continue
            spelling = _spelling_note(stem, root)
            # 词根占比越高，说明拆解越“贴合”整词（避免 improve 被拆成 im+prove）；
            # 词根是常用词再加一档，避免 ECDICT 里的生僻词（如 moder）抢走真正的词根
            score = ((2.0 if is_word else 0.0) + len(suffixes)
                     + (0.25 if pre else 0) + 3.0 * (len(root) / len(w))
                     + (1.0 if root in _COMMON else 0.0))
            if spelling:
                score -= 0.4
            if best is None or score > best[0]:
                best = (score, pre, root, is_word, spelling, list(reversed(suffixes)))

    if not best:
        return {"parts": [], "root": None, "confident": False, "note": ""}

    _score, pre, root, is_word, spelling, suffixes = best
    parts = []
    if pre:
        parts.append({"kind": "prefix", "form": pre + "-", "text": PREFIXES[pre][0],
                      "note": PREFIXES[pre][1]})
    parts.append(_pick_root_part(root, is_word, spelling))
    for suf in suffixes:
        pos, cn, kind = SUFFIXES[suf]
        if suf == "er":  # -er 既可能是比较级，也可能是“…的人／物”
            base_pos = _POS_MAP.get(root, "")
            if base_pos.startswith("adj"):
                parts.append({"kind": "inflect", "form": "-er", "text": "形容词比较级：更…",
                              "note": "inflect"})
                continue
            parts.append({"kind": "deriv", "form": "-er", "text": "名词后缀：做…的人或物",
                          "note": "n."})
            continue
        parts.append({"kind": kind, "form": "-" + suf, "text": cn, "note": pos})
    confident = is_word or bool(pre)
    note = "" if is_word else "词根义为推测，仅供参考"
    return {"parts": parts, "root": root, "confident": confident, "note": note}


def sentence_of(text, start, end):
    """给定选区在全文中的位置，返回它所在的句子。"""
    sent = split_sentences(text)
    pos = 0
    for s in sent:
        idx = text.find(s, pos)
        if idx < 0:
            continue
        if idx <= start and end <= idx + len(s):
            return s
        pos = idx + len(s)
    return ""


def tokens_of(sentence):
    return WORD_RE.findall(sentence)
