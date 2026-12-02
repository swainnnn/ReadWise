# -*- coding: utf-8 -*-
"""HTTP 服务层：只用标准库，零安装即可运行。"""
import json
import mimetypes
import os
import re
import socket
import sys
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from app import db, dict as dict_layer, nlp, quiz as quiz_layer, translate

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(BASE_DIR, "static")

DEMO_TITLE = "Why Reading Still Beats Scrolling"
DEMO_TEXT = (
    "For most students, the hardest part of reading English is not the grammar. "
    "It is the constant interruption: you meet an unfamiliar word, leave the page, "
    "look it up somewhere else, and come back having lost the thread of the argument.\n\n"
    "The report was widely criticized as an undoubted overstatement, yet its central "
    "claim is hard to dismiss. Readers who look up twenty words in an article tend to "
    "remember only a few of them a week later, because the words were never connected "
    "to the sentence that made them matter.\n\n"
    "A more sustainable approach is to treat every lookup as a small investment. "
    "The word, the sentence that contained it, and the moment you met it are all data. "
    "If a system keeps that data, it can later ask you to produce the word again — "
    "not in a random list, but in the context where you first failed to understand it.\n\n"
    "This is also why the inequality between reading and testing is misleading. "
    "Reading without retrieval feels productive but fades quickly; testing without "
    "context feels pointless but sticks. The useful loop connects the two."
)


class Handler(BaseHTTPRequestHandler):
    server_version = "ReadWise/1.0"
    protocol_version = "HTTP/1.1"

    # ------------------------------------------------------------ plumbing
    def log_message(self, fmt, *args):
        if os.environ.get("READWISE_LOG"):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json_body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if not length:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def _error(self, code, message):
        self._send(code, {"error": message})

    # ------------------------------------------------------------ GET
    def do_GET(self):
        try:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)
            if path.startswith("/api/"):
                return self._api_get(path, qs)
            return self._static(path)
        except Exception:
            traceback.print_exc()
            self._error(500, "服务器内部错误")

    def _static(self, path):
        if path in ("/", ""):
            path = "/index.html"
        safe = os.path.normpath(path).lstrip("\\/")
        full = os.path.join(STATIC_DIR, safe)
        if not os.path.abspath(full).startswith(os.path.abspath(STATIC_DIR)) or not os.path.isfile(full):
            return self._error(404, "Not found")
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript",):
            ctype += "; charset=utf-8"
        with open(full, "rb") as fh:
            data = fh.read()
        self._send(200, data, ctype)

    def _api_get(self, path, qs):
        if path == "/api/health":
            return self._send(200, {"ok": True, "service": "readwise", **dict_layer.stats()})

        if path == "/api/stats":
            return self._send(200, {**db.stats(), "dict": dict_layer.stats()})

        if path == "/api/demo":
            return self._send(200, {"title": DEMO_TITLE, "text": DEMO_TEXT})

        if path == "/api/articles":
            return self._send(200, {"articles": db.list_articles()})

        m = re.match(r"^/api/articles/(\d+)$", path)
        if m:
            art = db.get_article(int(m.group(1)))
            if not art:
                return self._error(404, "文章不存在")
            return self._send(200, art)

        if path == "/api/records":
            aid = qs.get("article_id", [None])[0]
            q = qs.get("q", [""])[0]
            rows = db.list_records(int(aid) if aid else None, q or None)
            return self._send(200, {"records": rows})

        if path == "/api/favorites":
            status = qs.get("status", ["all"])[0]
            q = qs.get("q", [""])[0]
            return self._send(200, {"favorites": db.list_favorites(status, q or None)})

        if path == "/api/settings":
            s = db.get_settings()
            safe = {k: v for k, v in s.items() if "key" not in k}
            safe["llm_api_key_set"] = bool(s.get("llm_api_key"))
            return self._send(200, safe)

        if path == "/api/export/favorites":
            rows = db.list_favorites()
            lines = ["word,pos,meaning,status,correct,wrong,sentence"]
            for r in rows:
                sent = (r.get("sentence") or "").replace('"', '""')
                lines.append('"%s","%s","%s","%s",%d,%d,"%s"' % (
                    r["word"], r.get("pos") or "", (r.get("cn") or "").replace('"', '""'),
                    r.get("status") or "", r.get("correct") or 0, r.get("wrong") or 0, sent))
            body = "\ufeff" + "\n".join(lines) + "\n"
            return self._send(200, body, "text/csv; charset=utf-8", {
                "Content-Disposition": 'attachment; filename="readwise-favorites.csv"'})

        return self._error(404, "接口不存在")

    # ------------------------------------------------------------ POST
    def do_POST(self):
        try:
            parsed = urlparse(self.path)
            path = parsed.path
            body = self._json_body()
            if path.startswith("/api/"):
                return self._api_post(path, body)
            return self._error(404, "Not found")
        except Exception:
            traceback.print_exc()
            self._error(500, "服务器内部错误")

    def _api_post(self, path, body):
        if path == "/api/articles":
            text = (body.get("text") or "").strip()
            if len(text) < 20:
                return self._error(400, "正文太短，至少 20 个字符")
            title = (body.get("title") or "").strip()
            if not title:
                first = text.split("\n")[0].strip()
                title = (first[:38] + "…") if len(first) > 38 else (first or "未命名文章")
            segments = nlp.parse_article(text)
            aid = db.add_article(title, text, segments)
            art = db.get_article(aid)
            return self._send(201, art)

        if path == "/api/lookup":
            word = (body.get("word") or "").strip()
            sentence = (body.get("sentence") or "").strip()
            aid = body.get("article_id")
            if not word or not re.match(r"^[A-Za-z][A-Za-z'\u2019-]*$", word):
                return self._error(400, "请选中一个英文单词")
            key = "lk:%s|%s" % (word.lower(), sentence[:120])
            card = db.cache_get(key)
            if card:
                # 词库变了（补了词 / 装了 ECDICT）之后，旧卡不能再用
                now_in_dict = bool(dict_layer.get(card["word"].lower()))
                if card.get("in_dict") != now_in_dict:
                    card = None
                elif not (card.get("cn") or "").strip() and translate.dict_fallback_enabled():
                    card = None
            if not card:
                card = dict_layer.lookup_card(word, sentence)
                if not card:
                    return self._error(400, "无法解析该词")
                # 词库没收录时，若配了大模型就用它补一条释义（按词缓存，只在首查时花钱）。
                # 但如果已经有近形候选，说明多半是拼写/词形问题，直接给候选，
                # 不要让用户干等两三秒的模型调用。
                if (not card.get("in_dict") and not card.get("candidates")
                        and translate.dict_fallback_enabled()):
                    ex = translate.enrich_word(card["word"])
                    if ex.get("ok"):
                        card["cn"] = ex["cn"]
                        if ex.get("pos") in nlp.POS_CN:
                            card["pos"] = ex["pos"]
                            card["pos_cn"] = nlp.POS_CN[ex["pos"]]
                        card["ai_generated"] = True
                        card["ai_model"] = ex.get("model", "")
                        card["pos_source"] = "大模型"
                        card["pos_confidence"] = 0.9
                        card["example"] = {"en": ex.get("example_en", ""),
                                           "cn": ex.get("example_cn", "")}
                        card["note"] = "词库未收录，释义与例句由大模型生成"
                db.cache_set(key, card)
            db.upsert_record(card, int(aid) if aid else None)
            card["recorded"] = True
            return self._send(200, card)

        if path == "/api/translate":
            sentence = (body.get("sentence") or "").strip()
            if not sentence:
                return self._error(400, "句子为空")
            if len(sentence) > 800:
                return self._error(400, "句子过长")
            return self._send(200, translate.translate(sentence))

        if path == "/api/explain":
            word = (body.get("word") or "").strip()
            sentence = (body.get("sentence") or "").strip()
            if not word:
                return self._error(400, "缺少单词")
            return self._send(200, translate.explain(word, sentence))

        if path == "/api/favorites":
            word = (body.get("word") or "").strip().lower()
            if not word:
                return self._error(400, "缺少单词")
            card = {
                "word": word,
                "pos": body.get("pos") or "",
                "cn": body.get("cn") or "",
                "phonetic": body.get("phonetic") or "",
                "affix": body.get("affix") or {},
                "sentence": body.get("sentence") or "",
            }
            fav = db.add_favorite(card, body.get("article_id"))
            return self._send(200, fav)

        if path == "/api/favorites/status":
            target = body.get("word") or body.get("id")
            status = body.get("status") or "new"
            if status not in ("new", "practicing", "mastered"):
                return self._error(400, "状态不合法")
            db.set_favorite_status(target, status)
            return self._send(200, {"ok": True})

        if path == "/api/records/clear":
            aid = body.get("article_id")
            db.clear_records(int(aid) if aid else None)
            return self._send(200, {"ok": True})

        if path == "/api/quiz/build":
            scope = body.get("scope") or "all"
            status = None
            article_id = None
            if scope.startswith("status:"):
                status = scope.split(":", 1)[1]
            elif scope.startswith("article:"):
                article_id = int(scope.split(":", 1)[1])
            favs = db.list_favorites(status)
            if article_id:
                favs = [f for f in favs if f.get("article_id") == article_id]
            words = body.get("words")
            if words:
                wanted = {str(w).lower() for w in words}
                favs = [f for f in favs if f["word"] in wanted]
            questions, answers, err = quiz_layer.build_questions(
                favs,
                count=body.get("count") or 8,
                direction=body.get("direction") or "mixed",
                mode=body.get("mode") or "choice",
            )
            if err:
                return self._error(400, err)
            pid = quiz_layer.new_paper_id()
            db.save_paper(pid, {"questions": questions, "answers": answers,
                                "meta": {"direction": body.get("direction"),
                                         "mode": body.get("mode"), "scope": scope}})
            return self._send(200, {"paper_id": pid, "questions": questions})

        if path == "/api/quiz/answer":
            paper = db.get_paper(body.get("paper_id") or "")
            if not paper:
                return self._error(400, "试卷不存在或已过期")
            res = quiz_layer.grade_one(paper, body.get("qid") or "",
                                       {"key": body.get("key"), "text": body.get("text")})
            if not res:
                return self._error(400, "题目不存在")
            return self._send(200, res)

        if path == "/api/quiz/submit":
            pid = body.get("paper_id") or ""
            paper = db.get_paper(pid)
            if not paper:
                return self._error(400, "试卷不存在或已过期")
            result = quiz_layer.grade(paper, body.get("answers") or {})
            return self._send(200, result)

        if path == "/api/settings":
            mapping = {
                "llm_enabled": lambda v: "1" if v else "0",
                "llm_base_url": str,
                "llm_api_key": str,
                "llm_model": str,
                "llm_timeout": str,
                "llm_dict_fallback": lambda v: "1" if v else "0",
            }
            for key, cast in mapping.items():
                if key in body:
                    db.set_setting(key, cast(body[key]))
            return self._send(200, {"ok": True})

        if path == "/api/settings/test-llm":
            return self._send(200, translate.test_llm())

        if path == "/api/cache/clear":
            db.cache_clear()
            return self._send(200, {"ok": True})

        if path == "/api/dict/reload":
            t0 = time.time()
            try:
                words = dict_layer.load_dictionary()
            except Exception as exc:
                return self._error(500, "重新加载失败：%s" % exc)
            purged = db.cache_clear_prefix("lk:")
            db.set_setting("cache_dict_fp", dict_layer.fingerprint())
            return self._send(200, {
                "ok": True, "words": words, "source": dict_layer.SOURCE,
                "seconds": round(time.time() - t0, 1), "purged": purged,
            })

        return self._error(404, "接口不存在")

    # ------------------------------------------------------------ DELETE
    def do_DELETE(self):
        try:
            path = urlparse(self.path).path
            m = re.match(r"^/api/articles/(\d+)$", path)
            if m:
                db.delete_article(int(m.group(1)))
                return self._send(200, {"ok": True})
            m = re.match(r"^/api/records/(\d+)$", path)
            if m:
                db.delete_record(int(m.group(1)))
                return self._send(200, {"ok": True})
            m = re.match(r"^/api/favorites/(.+)$", path)
            if m:
                db.remove_favorite(m.group(1))
                return self._send(200, {"ok": True})
            return self._error(404, "接口不存在")
        except Exception:
            traceback.print_exc()
            self._error(500, "服务器内部错误")


def _port_in_use(host, port):
    """先探测端口。Windows 下 SO_REUSEADDR 允许两个进程绑同一端口，
    请求会被随机分给旧进程，改动看起来“没生效”，所以这里前置拦掉。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.5)
    try:
        s.connect((host, port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def serve(host="127.0.0.1", port=8137):
    if _port_in_use(host, port):
        print("端口 %d 已被占用：可能已经有一个 ReadWise 在运行。" % port)
        print("  · 换端口：python run.py --port 8000")
        print("  · 换实例：先关掉原来的那个（启动窗口 Ctrl+C）再启动")
        sys.exit(1)
    db.init()
    # 词库变了（补词 / 装了 ECDICT）就作废旧词条卡，否则会一直显示“未收录”
    fp = dict_layer.fingerprint()
    if db.get_setting("cache_dict_fp") != fp:
        purged = db.cache_clear_prefix("lk:")
        db.set_setting("cache_dict_fp", fp)
        if purged:
            print("词库指纹变化，已清理 %d 条旧词条缓存" % purged)
    httpd = ThreadingHTTPServer((host, port), Handler)
    print("ReadWise 已启动： http://%s:%d" % (host, port))
    print("词库：%s（%d 词）" % (dict_layer.SOURCE, dict_layer.WORD_COUNT))
    print("按 Ctrl+C 停止")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        httpd.server_close()


