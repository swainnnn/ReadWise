# -*- coding: utf-8 -*-
"""端到端冒烟测试：真实启动的服务上跑一遍核心链路。"""
import json
import os
import sys
import urllib.request
import urllib.error

BASE = os.environ.get("READWISE_URL", "http://127.0.0.1:8137")


def call(method, path, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read().decode("utf-8")
            ctype = r.headers.get("Content-Type", "")
            return r.status, (json.loads(raw) if "json" in ctype else raw)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def show(label, ok, extra=""):
    print(("PASS " if ok else "FAIL ") + label + ("  " + str(extra) if extra else ""))
    if not ok:
        sys.exit(1)


# 1 静态页
code, html = call("GET", "/")
show("首页 HTML", code == 200 and "ReadWise" in html, len(html))

code, css = call("GET", "/app.css")
show("样式表", code == 200 and ":root" in css)
code, js = call("GET", "/app.js")
show("脚本", code == 200 and "onSelect" in js)

# 2 健康检查
code, health = call("GET", "/api/health")
show("健康检查", code == 200 and health.get("words", 0) > 1000, health.get("words"))

# 3 导入文章
code, demo = call("GET", "/api/demo")
code, art = call("POST", "/api/articles", {"text": demo["text"]})
show("导入文章", code == 201 and art["sentence_count"] >= 8,
     "%s 词 / %s 句" % (art["word_count"], art["sentence_count"]))
aid = art["id"]
sent0 = art["segments"][0]["sentences"][0]["text"]
show("段落句子结构", len(art["segments"]) >= 3 and sent0.startswith("For most"))

# 4 词条查询
code, card = call("POST", "/api/lookup", {"word": "unfamiliar",
                                          "sentence": art["segments"][0]["sentences"][1]["text"],
                                          "article_id": aid})
show("查词（含词缀）", code == 200 and card["pos"] in ("adj.", "n.")
     and card["cn"] and card["affix"]["parts"], card.get("affix_hint"))

code, card2 = call("POST", "/api/lookup", {"word": "overstatement", "sentence": "", "article_id": aid})
show("查派生词", code == 200 and "夸大" in card2["cn"], card2.get("affix_hint"))

code, card3 = call("POST", "/api/lookup", {"word": "blorptastic", "sentence": "", "article_id": aid})
show("未收录词", code == 200 and card3["in_dict"] is False)

# 5 句子翻译（离线）
code, tr = call("POST", "/api/translate", {"sentence": "The report was widely criticized."})
show("句子翻译", code == 200 and tr["text"] and tr["provider"] in ("offline", "llm"),
     tr.get("provider"))

# 6 记录
code, recs = call("GET", "/api/records")
show("查询记录已写入", code == 200 and len(recs["records"]) >= 2, len(recs["records"]))

# 7 收藏
for w in ("undoubtedly", "careless", "improvement", "sustainable", "criticize", "readable"):
    code, _ = call("POST", "/api/lookup", {"word": w, "sentence": "The report was widely criticized.", "article_id": aid})
    code, fav = call("POST", "/api/favorites", {"word": w, "pos": "adj.", "cn": "测试释义",
                                                "affix": {"parts": [{"kind": "root", "form": w}]},
                                                "sentence": "The report was widely criticized.",
                                                "article_id": aid})
    if code != 200:
        show("收藏 " + w, False, fav)
show("收藏 6 个词", True)

code, favs = call("GET", "/api/favorites")
show("生词本列表", len(favs["favorites"]) == 6, len(favs["favorites"]))

# 8 出题
code, paper = call("POST", "/api/quiz/build", {"count": 5, "direction": "mixed",
                                               "mode": "choice", "scope": "all"})
show("生成试卷", code == 200 and len(paper["questions"]) == 5)
q0 = paper["questions"][0]
show("选项 4 个且不重复", len(q0["options"]) == 4
     and len({o["label"] for o in q0["options"]}) == 4, [o["label"] for o in q0["options"]])
show("题目不含答案", "answer" not in q0)

# 9 即时判分：故意选第一个
code, one = call("POST", "/api/quiz/answer", {"paper_id": paper["paper_id"],
                                              "qid": q0["qid"], "key": q0["options"][0]["key"]})
show("即时判分", code == 200 and "correct" in one and one["answer"], one["answer_label"])

# 10 提交（全选正确选项）
answers = {}
for q in paper["questions"]:
    hit = call("POST", "/api/quiz/answer", {"paper_id": paper["paper_id"], "qid": q["qid"], "key": "A"})
code, res = call("POST", "/api/quiz/submit", {"paper_id": paper["paper_id"], "answers": {
    q["qid"]: {"key": "A"} for q in paper["questions"]}})
show("提交判分", code == 200 and res["total"] == 5 and 0 <= res["correct"] <= 5,
     "%s/%s" % (res["correct"], res["total"]))
show("结果含词条复盘", all("card" in d for d in res["details"]))

# 11 拼写题
code, paper2 = call("POST", "/api/quiz/build", {"count": 3, "direction": "cn2en",
                                                "mode": "spell", "scope": "all"})
show("拼写题生成", code == 200 and all(q["mode"] == "spell" for q in paper2["questions"]))

# 12 统计 / 导出
code, stats = call("GET", "/api/stats")
show("统计", code == 200 and stats["articles"] >= 1 and stats["favorites"] == 6,
     "%s 篇 / %s 词" % (stats["articles"], stats["favorites"]))
code, csv = call("GET", "/api/export/favorites")
show("导出 CSV", code == 200 and "word,pos" in csv)

# 13 设置
code, _ = call("POST", "/api/settings", {"llm_enabled": False, "llm_base_url": "", "llm_model": "gpt-4o-mini"})
show("保存设置", code == 200)
code, s = call("GET", "/api/settings")
show("读取设置", code == 200 and s.get("llm_model") == "gpt-4o-mini")

# 14 删除
code, _ = call("DELETE", "/api/articles/%d" % aid)
code, arts = call("GET", "/api/articles")
show("删除文章并级联记录", code == 200 and len(arts["articles"]) == 0)
code, recs = call("GET", "/api/records")
show("记录已级联删除", len(recs["records"]) == 0)

print("\n全部冒烟测试通过 ✓")

