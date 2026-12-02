# -*- coding: utf-8 -*-
"""出题引擎：干扰项从“同词性 / 同词缀 / 同文章”的收藏词里抽，保证选项有区分度。"""
import random
import re
import uuid

from app import db

LETTERS = "ABCD"


def _affix_key(affix):
    if not affix or not affix.get("parts"):
        return ""
    for p in affix["parts"]:
        if p["kind"] == "prefix":
            return p["form"].rstrip("-")
    for p in affix["parts"]:
        if p["kind"] == "suffix":
            return p["form"].lstrip("-")
    return ""


def _pool_for(target, pool):
    """给目标词挑干扰项：同词性 > 同词缀 > 同文章 > 其余。"""
    others = [f for f in pool if f["word"] != target["word"]]
    t_pos = target.get("pos") or ""
    t_affix = _affix_key(target.get("affix"))
    t_article = target.get("article_id")

    def rank(f):
        score = 0
        if f.get("pos") and f.get("pos") == t_pos:
            score += 4
        a = _affix_key(f.get("affix"))
        if t_affix and a and a == t_affix:
            score += 3
        if t_article and f.get("article_id") == t_article:
            score += 2
        return score

    ranked = sorted(others, key=rank, reverse=True)
    top = [f for f in ranked if rank(f) >= 4]
    mid = [f for f in ranked if 0 < rank(f) < 4]
    low = [f for f in ranked if rank(f) == 0]
    random.shuffle(top)
    random.shuffle(mid)
    random.shuffle(low)
    return top + mid + low


def _unique_labels(cands, key):
    seen, out = set(), []
    for c in cands:
        label = (c.get(key) or "").strip()
        if not label or label in seen:
            continue
        seen.add(label)
        out.append(c)
    return out


def _pick_distractors(target, pool, need, key, exclude_labels):
    ordered = _pool_for(target, pool)
    picked = []
    for cand in ordered:
        label = (cand.get(key) or "").strip()
        if not label or label in exclude_labels:
            continue
        if any(c["word"] == cand["word"] for c in picked):
            continue
        picked.append(cand)
        exclude_labels.add(label)
        if len(picked) >= need:
            break
    return picked


def build_questions(favorites, count=8, direction="mixed", mode="choice", seed=None):
    """返回 (questions, answers)。questions 不含答案，answers 只落库。"""
    if seed is not None:
        random.seed(seed)
    pool = [f for f in favorites if f.get("cn") and f.get("word")]
    if len(pool) < 2:
        return None, None, "至少需要 2 个带释义的收藏词才能出题"

    count = max(1, min(int(count), len(pool)))
    chosen = random.sample(pool, count)
    questions, answers = [], []

    for i, fav in enumerate(chosen):
        if direction == "cn2en":
            d = "cn2en"
        elif direction == "en2cn":
            d = "en2cn"
        else:
            d = "cn2en" if i % 2 == 0 else "en2cn"

        qid = "q%d" % (i + 1)
        target_label = fav["word"] if d == "cn2en" else fav["cn"]

        if mode == "spell" and d == "cn2en":
            questions.append({
                "qid": qid,
                "direction": d,
                "mode": "spell",
                "prompt_pos": fav.get("pos") or "",
                "prompt_cn": fav["cn"],
                "options": [],
            })
            answers.append({"qid": qid, "answer": fav["word"], "word": fav["word"],
                            "mode": "spell"})
            continue

        exclude = {target_label}
        if d == "cn2en":
            distractors = _pick_distractors(fav, pool, 3, "word", exclude)
            labels = [(fav["word"], True)] + [(c["word"], False) for c in distractors]
        else:
            distractors = _pick_distractors(fav, pool, 3, "cn", exclude)
            labels = [(fav["cn"], True)] + [(c["cn"], False) for c in distractors]

        options = [{"label": lab, "correct": ok} for lab, ok in labels]
        random.shuffle(options)
        opts, answer_key = [], None
        for idx, opt in enumerate(options):
            key = LETTERS[idx]
            opts.append({"key": key, "label": opt["label"]})
            if opt["correct"]:
                answer_key = key

        questions.append({
            "qid": qid,
            "direction": d,
            "mode": "choice",
            "prompt_pos": fav.get("pos") or "",
            "prompt_cn": fav["cn"] if d == "cn2en" else "",
            "prompt_word": fav["word"] if d == "en2cn" else "",
            "sentence": fav.get("sentence") or "",
            "options": opts,
        })
        answers.append({"qid": qid, "answer": answer_key, "word": fav["word"],
                        "mode": "choice"})
    return questions, answers, None


def _norm(text):
    return re.sub(r"[^a-z]", "", (text or "").lower())


def _answer_label(paper, q):
    """正确选项的可读文本（选择题返回选项文字，拼写题返回单词）。"""
    ans = next(a for a in paper["payload"]["answers"] if a["qid"] == q["qid"])
    if ans["mode"] == "spell":
        return ans["answer"]
    for opt in q["options"]:
        if opt["key"] == ans["answer"]:
            return opt["label"]
    return ans["answer"]


def grade_one(paper, qid, submitted):
    """即时判分：不改掌握状态，只在最终提交时回写。"""
    payload = paper["payload"]
    q = next((x for x in payload["questions"] if x["qid"] == qid), None)
    ans = next((a for a in payload["answers"] if a["qid"] == qid), None)
    if not q or not ans:
        return None
    if ans["mode"] == "spell":
        ok = _norm(submitted.get("text")) == _norm(ans["answer"]) and bool(_norm(submitted.get("text")))
    else:
        ok = (submitted.get("key") or "").upper() == ans["answer"]
    fav = db.list_favorites()
    card = next((f for f in fav if f["word"] == ans["word"]), {})
    return {
        "qid": qid,
        "correct": ok,
        "answer": ans["answer"],
        "answer_label": _answer_label(paper, q),
        "card": {
            "word": card.get("word", ans["word"]),
            "pos": card.get("pos", ""),
            "cn": card.get("cn", ""),
            "affix": card.get("affix", {}),
            "sentence": card.get("sentence", ""),
        },
    }


def grade(paper, submitted):
    """submitted: {qid: {"key":..., "text":...}} -> 每题结果 + 汇总"""
    payload = paper["payload"]
    answers = {a["qid"]: a for a in payload["answers"]}
    details = []
    correct_n = 0
    for q in payload["questions"]:
        qid = q["qid"]
        ans = answers[qid]
        sub = submitted.get(qid) or {}
        if ans["mode"] == "spell":
            ok = _norm(sub.get("text")) == _norm(ans["answer"]) and bool(_norm(sub.get("text")))
            user = sub.get("text") or ""
            right = ans["answer"]
        else:
            ok = (sub.get("key") or "").upper() == ans["answer"]
            user = sub.get("key") or ""
            right = ans["answer"]
        if ok:
            correct_n += 1
        fav = db.list_favorites()
        card = next((f for f in fav if f["word"] == ans["word"]), {})
        details.append({
            "qid": qid,
            "correct": ok,
            "user": user,
            "answer": right,
            "word": ans["word"],
            "card": {
                "word": card.get("word", ans["word"]),
                "pos": card.get("pos", ""),
                "cn": card.get("cn", ""),
                "affix": card.get("affix", {}),
                "sentence": card.get("sentence", ""),
            },
        })
        db.record_quiz_result(ans["word"], ok)

    total = len(payload["questions"])
    return {
        "total": total,
        "correct": correct_n,
        "accuracy": round(correct_n / total, 3) if total else 0,
        "details": details,
    }


def new_paper_id():
    return uuid.uuid4().hex[:12]
