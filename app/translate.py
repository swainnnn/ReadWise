# -*- coding: utf-8 -*-
"""句子翻译与 AI 语境释义：优先调用大模型；没有配置就退回离线逐词直译（并在结果里标注）。"""
import hashlib
import json
import re
import urllib.request

from app import db, dict as dict_layer, nlp

PHRASES = [
    ("in order to", "为了"), ("as a result of", "由于"), ("as a result", "因此"),
    ("according to", "根据"), ("such as", "例如"), ("for example", "例如"),
    ("more and more", "越来越多"), ("at the same time", "同时"),
    ("on the other hand", "另一方面"), ("in fact", "事实上"),
    ("by contrast", "相比之下"), ("in addition", "此外"), ("in other words", "换句话说"),
    ("because of", "由于"), ("regardless of", "不管"), ("instead of", "而不是"),
    ("in terms of", "就…而言"), ("a number of", "许多"), ("the number of", "…的数量"),
    ("be able to", "能够"), ("play a role", "起作用"), ("take part in", "参加"),
    ("in the long run", "从长远看"), ("at least", "至少"), ("rather than", "而不是"),
    ("due to", "由于"), ("apart from", "除了"), ("in spite of", "尽管"),
    ("is not", "不是"), ("was not", "不是"), ("are not", "不是"),
    ("do not", "不"), ("does not", "不"), ("did not", "没有"),
    ("for most", "对于大多数"), ("look up", "查阅"), ("looked up", "查阅"),
    ("tend to", "倾向于"), ("ask you to", "让你"), ("a few", "少数"),
    ("used to", "过去常常"), ("depend on", "依赖"), ("rely on", "依靠"),
]

SKIP_WORDS = {"the", "a", "an"}

FUNC_WORDS = {
    "be": "是", "is": "是", "are": "是", "was": "是", "were": "是", "been": "是",
    "not": "不", "no": "没有", "and": "和", "or": "或者", "but": "但是",
    "of": "的", "to": "去", "in": "在", "on": "在", "at": "在", "for": "为了",
    "with": "与", "by": "由", "from": "从", "that": "那个", "this": "这个",
    "these": "这些", "those": "那些", "it": "它", "they": "他们", "we": "我们",
    "you": "你", "he": "他", "she": "她", "i": "我", "will": "将", "would": "会",
    "can": "能够", "could": "能够", "may": "可能", "must": "必须", "should": "应该",
    "has": "有", "have": "有", "had": "有过", "do": "做", "does": "做", "did": "做了",
    "there": "那里", "here": "这里", "as": "作为", "than": "比", "so": "所以",
    "if": "如果", "when": "当", "while": "当", "because": "因为", "although": "虽然",
    "more": "更", "most": "最", "very": "非常", "only": "只", "also": "也",
    "who": "谁", "whom": "谁", "whose": "谁的", "which": "哪一个", "what": "什么",
    "them": "他们", "their": "他们的", "its": "它的", "up": "向上", "down": "向下",
    "out": "向外", "off": "离开", "again": "再次", "per": "每", "via": "经由",
    "across": "穿过", "against": "反对", "within": "在…之内", "among": "在…之中",
    "behind": "在…之后", "beyond": "超越", "toward": "朝向", "upon": "在…之上",
    "yet": "然而", "ever": "曾经", "why": "为什么", "both": "两者都", "either": "任一",
}

OFFLINE_NOTE = "未配置大模型，当前为离线逐词直译，仅供参考"


def _llm_config():
    s = db.get_settings()
    return {
        "enabled": s.get("llm_enabled", "0") == "1",
        "base_url": s.get("llm_base_url", "").rstrip("/"),
        "api_key": s.get("llm_api_key", ""),
        "model": s.get("llm_model", "gpt-4o-mini"),
        "timeout": float(s.get("llm_timeout", "8") or 8),
    }


def _cache_key(prefix, *parts):
    """内容哈希：跨进程稳定（不能用内置 hash，它随机化）。"""
    raw = "\u0001".join(parts).encode("utf-8")
    return prefix + hashlib.sha1(raw).hexdigest()[:20]


def _llm_translate(sentence, cfg):
    payload = {
        "model": cfg["model"],
        "messages": [
            {"role": "system", "content":
             "你是英译中翻译引擎。只输出译文，不要解释、不要加引号。"
             "译文要符合中文表达习惯：可以调整语序、补出省略的主语，避免逐字硬译；"
             "专有名词与术语保持准确。保持原文语气与标点。"},
            {"role": "user", "content": sentence},
        ],
        "temperature": 0.2,
    }
    req = urllib.request.Request(
        cfg["base_url"] + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + cfg["api_key"]},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=cfg["timeout"]) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"].strip()


def _llm_chat(messages, cfg, temperature=0.3):
    payload = {"model": cfg["model"], "messages": messages, "temperature": temperature}
    req = urllib.request.Request(
        cfg["base_url"] + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + cfg["api_key"]},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=cfg["timeout"]) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"].strip()


def _extract_json(text):
    """模型偶尔会包 ```json ... ```，这里宽松地抠出第一个对象。"""
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def _gloss(sentence):
    """离线逐词直译：短语优先，其次词库义项，最后原词占位。"""
    text = " " + sentence + " "
    lower = text.lower()
    for en, cn in PHRASES:
        lower = lower.replace(" " + en + " ", " " + cn + " ")
    tokens = re.findall(r"[\u4e00-\u9fa5]+|[A-Za-z]+(?:['\u2019-][A-Za-z]+)*|[.,;:!?]", lower)
    out = []
    prev = ""
    be_pending = False
    for tok in tokens:
        if re.match(r"[\u4e00-\u9fa5]", tok):
            out.append(tok)
            continue
        if tok in ".,;:!?":
            if be_pending:
                out.append("是")
                be_pending = False
            out.append({".": "。", ",": "，", ";": "；", ":": "：", "!": "！", "?": "？"}[tok])
            continue
        low = tok.lower()
        if low in SKIP_WORDS:
            continue
        if low in ("was", "were", "is", "are", "be", "been", "am"):
            be_pending = True
            prev = low
            continue
        if low in FUNC_WORDS:
            if be_pending:
                out.append("是")
                be_pending = False
            out.append(FUNC_WORDS[low])
            prev = low
            continue

        entry = dict_layer.get(low)
        lemma, _ = nlp.lemmatize(low)
        if not entry and lemma != low:
            entry = dict_layer.get(lemma)
        meaning = ""
        if entry:
            meaning = entry["cn"].split("；")[0].split("，")[0]
        elif low.endswith("ly") and len(low) > 4:
            base = dict_layer.get(low[:-2]) or dict_layer.get(low[:-2] + "e")
            if base:
                meaning = base["cn"].split("；")[0].split("，")[0] + "地"

        if not meaning:
            if be_pending:
                out.append("是")
                be_pending = False
            out.append("[" + tok + "]")
        else:
            is_adv = low.endswith("ly") or (entry is not None and entry["pos"].startswith("adv"))
            if be_pending and not is_adv:
                participle = low.endswith("ed") or (entry is not None and entry["pos"].startswith("v"))
                out.append("被" if participle else "是")
                be_pending = False
            out.append(meaning)
        prev = low

    text_out = re.sub(r"\s+", "", "".join(out))
    if sentence.strip().endswith((".", "!", "?")) and text_out and text_out[-1] not in "！？。；，：":
        text_out += "。"
    return text_out


def translate(sentence, use_cache=True):
    sentence = (sentence or "").strip()
    if not sentence:
        return {"text": "", "provider": "none", "note": ""}
    key = _cache_key("tr:", sentence)
    if use_cache:
        hit = db.cache_get(key)
        if hit:
            hit["cached"] = True
            return hit

    cfg = _llm_config()
    if cfg["enabled"] and cfg["api_key"] and cfg["base_url"]:
        try:
            text = _llm_translate(sentence, cfg)
            result = {"text": text, "provider": "llm", "note": ""}
            db.cache_set(key, result)
            return result
        except Exception as exc:  # 超时、额度、网络问题都走降级
            result = {"text": _gloss(sentence), "provider": "offline",
                      "note": "大模型调用失败（%s），已降级为离线直译" % type(exc).__name__}
            return result
    result = {"text": _gloss(sentence), "provider": "offline", "note": OFFLINE_NOTE}
    return result


EXPLAIN_PROMPT = (
    "你是英语词汇教练，服务对象是中国大学生。给定一个单词和它所在的句子，请只输出一个 JSON 对象，"
    "不要输出任何其它文字，格式为："
    '{"cn":"该单词在此句中的中文释义（10-25字，结合语境）",'
    '"pos":"该单词在此句中的词性，用 n./v./adj./adv. 这类缩写",'
    '"why":"一句话说明它在句中为什么是这个意思（30字内）",'
    '"example_en":"一个新的英文例句",'
    '"example_cn":"该例句的中文翻译"}'
)


def explain(word, sentence, use_cache=True):
    """AI 语境释义：只在用户点击时调用，结果缓存。"""
    word = (word or "").strip()
    sentence = (sentence or "").strip()
    if not word:
        return {"ok": False, "reason": "缺少单词"}
    cfg = _llm_config()
    if not (cfg["enabled"] and cfg["api_key"] and cfg["base_url"]):
        return {"ok": False, "reason": "尚未配置大模型"}

    key = _cache_key("ex:", word.lower(), sentence[:200])
    if use_cache:
        hit = db.cache_get(key)
        if hit:
            hit["cached"] = True
            return hit

    user = "单词：%s\n所在句子：%s" % (word, sentence or "（无上下文，按常见义项处理）")
    try:
        raw = _llm_chat([{"role": "system", "content": EXPLAIN_PROMPT},
                         {"role": "user", "content": user}], cfg, temperature=0.2)
    except Exception as exc:
        return {"ok": False, "reason": "调用失败：%s" % type(exc).__name__}

    data = _extract_json(raw) or {}
    cn = (data.get("cn") or "").strip()
    if not cn:
        return {"ok": False, "reason": "模型返回格式异常", "raw": raw[:200]}
    result = {
        "ok": True,
        "word": word,
        "cn": cn,
        "pos": (data.get("pos") or "").strip(),
        "why": (data.get("why") or "").strip(),
        "example_en": (data.get("example_en") or "").strip(),
        "example_cn": (data.get("example_cn") or "").strip(),
        "provider": "llm",
        "model": cfg["model"],
    }
    db.cache_set(key, result)
    return result


DICT_PROMPT = (
    "你是英汉词典编辑。给定一个单词，只输出一个 JSON 对象，不要输出任何其它文字，格式为："
    '{"cn":"1-2 个最常用的中文义项，用「；」分隔，20字以内",'
    '"pos":"最常用的词性，用 n./v./adj./adv./prep./conj./pron. 这类缩写",'
    '"example_en":"一个适合大学生的英文例句",'
    '"example_cn":"该例句的中文翻译"}'
)


def dict_fallback_enabled():
    s = db.get_settings()
    if s.get("llm_dict_fallback", "1") != "1":
        return False
    cfg = _llm_config()
    return bool(cfg["enabled"] and cfg["api_key"] and cfg["base_url"])


def enrich_word(word, use_cache=True):
    """词库没有收录时，让大模型补一条词典释义（按单词缓存，跨文章复用）。"""
    word = (word or "").strip()
    if not word:
        return {"ok": False, "reason": "缺少单词"}
    cfg = _llm_config()
    if not (cfg["enabled"] and cfg["api_key"] and cfg["base_url"]):
        return {"ok": False, "reason": "尚未配置大模型"}

    key = _cache_key("dic:", word.lower())
    if use_cache:
        hit = db.cache_get(key)
        if hit:
            hit["cached"] = True
            return hit

    try:
        raw = _llm_chat([{"role": "system", "content": DICT_PROMPT},
                         {"role": "user", "content": "单词：" + word}], cfg, temperature=0.2)
    except Exception as exc:
        return {"ok": False, "reason": "调用失败：%s" % type(exc).__name__}

    data = _extract_json(raw) or {}
    cn = (data.get("cn") or "").strip()
    if not cn:
        return {"ok": False, "reason": "模型返回格式异常"}
    result = {
        "ok": True,
        "word": word,
        "cn": cn,
        "pos": (data.get("pos") or "").strip(),
        "example_en": (data.get("example_en") or "").strip(),
        "example_cn": (data.get("example_cn") or "").strip(),
        "provider": "llm",
        "model": cfg["model"],
    }
    db.cache_set(key, result)
    return result


def test_llm():
    cfg = _llm_config()
    if not (cfg["enabled"] and cfg["api_key"] and cfg["base_url"]):
        return {"ok": False, "message": "尚未填写完整的服务地址与密钥"}
    try:
        text = _llm_translate("Reading builds vocabulary.", cfg)
        return {"ok": True, "message": "连接成功", "sample": text}
    except Exception as exc:
        return {"ok": False, "message": "%s: %s" % (type(exc).__name__, exc)}

