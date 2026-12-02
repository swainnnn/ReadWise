# -*- coding: utf-8 -*-
"""SQLite 数据层：文章、查询记录、收藏、试卷、缓存、配置。"""
import json
import os
import sqlite3
import threading
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
# 测试可以用 READWISE_DB 指向独立的库，避免清掉真实数据
DB_PATH = os.environ.get("READWISE_DB") or os.path.join(DATA_DIR, "readwise.db")

_local = threading.local()
_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS articles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    text TEXT NOT NULL,
    segments TEXT NOT NULL,
    word_count INTEGER DEFAULT 0,
    sentence_count INTEGER DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    word TEXT NOT NULL,
    lemma TEXT,
    pos TEXT,
    cn TEXT,
    sentence TEXT,
    article_id INTEGER,
    count INTEGER DEFAULT 1,
    created_at TEXT NOT NULL,
    last_at TEXT NOT NULL,
    UNIQUE(word, article_id)
);
CREATE TABLE IF NOT EXISTS favorites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    word TEXT NOT NULL UNIQUE,
    pos TEXT,
    cn TEXT,
    phonetic TEXT,
    affix TEXT,
    sentence TEXT,
    article_id INTEGER,
    status TEXT DEFAULT 'new',
    correct INTEGER DEFAULT 0,
    wrong INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    last_quiz_at TEXT
);
CREATE TABLE IF NOT EXISTS papers (
    id TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cache (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def now():
    return datetime.now().isoformat(timespec="seconds")


def conn():
    c = getattr(_local, "conn", None)
    if c is None:
        os.makedirs(DATA_DIR, exist_ok=True)
        c = sqlite3.connect(DB_PATH, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        _local.conn = c
    return c


def init():
    with _lock:
        c = conn()
        c.executescript(SCHEMA)
        c.commit()


def reset():
    """仅用于测试：清空所有业务表。"""
    with _lock:
        c = conn()
        for t in ("articles", "records", "favorites", "papers", "cache"):
            c.execute("DELETE FROM " + t)
        c.commit()


def _rows(sql, args=()):
    return [dict(r) for r in conn().execute(sql, args).fetchall()]


def _one(sql, args=()):
    r = conn().execute(sql, args).fetchone()
    return dict(r) if r else None


# ------------------------------------------------------------------ articles
def add_article(title, text, segments):
    c = conn()
    with _lock:
        cur = c.execute(
            "INSERT INTO articles(title,text,segments,word_count,sentence_count,created_at)"
            " VALUES(?,?,?,?,?,?)",
            (title, text, json.dumps(segments["paragraphs"], ensure_ascii=False),
             segments["word_count"], segments["sentence_count"], now()),
        )
        c.commit()
        return cur.lastrowid


def list_articles():
    return _rows(
        "SELECT a.id,a.title,a.word_count,a.sentence_count,a.created_at,"
        " (SELECT COUNT(*) FROM records r WHERE r.article_id=a.id) AS record_count"
        " FROM articles a ORDER BY a.created_at DESC"
    )


def get_article(aid):
    row = _one("SELECT * FROM articles WHERE id=?", (aid,))
    if row:
        row["segments"] = json.loads(row["segments"])
    return row


def delete_article(aid):
    c = conn()
    with _lock:
        c.execute("DELETE FROM articles WHERE id=?", (aid,))
        c.execute("DELETE FROM records WHERE article_id=?", (aid,))
        c.commit()


# ------------------------------------------------------------------ records
def upsert_record(card, article_id):
    c = conn()
    word = card["word"].lower()
    ts = now()
    with _lock:
        row = c.execute(
            "SELECT id,count FROM records WHERE word=? AND IFNULL(article_id,0)=?",
            (word, article_id or 0),
        ).fetchone()
        if row:
            c.execute(
                "UPDATE records SET count=count+1,last_at=?,sentence=COALESCE(NULLIF(?,''),sentence),"
                " pos=?,cn=? WHERE id=?",
                (ts, card.get("sentence", ""), card["pos"], card["cn"], row["id"]),
            )
        else:
            c.execute(
                "INSERT INTO records(word,lemma,pos,cn,sentence,article_id,count,created_at,last_at)"
                " VALUES(?,?,?,?,?,?,1,?,?)",
                (word, card.get("lemma", ""), card["pos"], card["cn"],
                 card.get("sentence", ""), article_id, ts, ts),
            )
        c.commit()


def list_records(article_id=None, q=None, limit=300):
    sql = ("SELECT r.*, a.title AS article_title FROM records r"
           " LEFT JOIN articles a ON a.id=r.article_id WHERE 1=1")
    args = []
    if article_id:
        sql += " AND r.article_id=?"
        args.append(article_id)
    if q:
        sql += " AND (r.word LIKE ? OR r.cn LIKE ?)"
        args += ["%" + q + "%", "%" + q + "%"]
    sql += " ORDER BY r.last_at DESC LIMIT ?"
    args.append(limit)
    rows = _rows(sql, args)
    fav = {r["word"] for r in _rows("SELECT word FROM favorites")}
    for r in rows:
        r["favorite"] = r["word"] in fav
    return rows


def delete_record(rid):
    c = conn()
    with _lock:
        c.execute("DELETE FROM records WHERE id=?", (rid,))
        c.commit()


def clear_records(article_id=None):
    c = conn()
    with _lock:
        if article_id:
            c.execute("DELETE FROM records WHERE article_id=?", (article_id,))
        else:
            c.execute("DELETE FROM records")
        c.commit()


# ------------------------------------------------------------------ favorites
def add_favorite(card, article_id):
    c = conn()
    word = card["word"].lower()
    with _lock:
        c.execute(
            "INSERT INTO favorites(word,pos,cn,phonetic,affix,sentence,article_id,created_at)"
            " VALUES(?,?,?,?,?,?,?,?)"
            " ON CONFLICT(word) DO UPDATE SET pos=excluded.pos, cn=excluded.cn,"
            " phonetic=excluded.phonetic, affix=excluded.affix,"
            " sentence=COALESCE(NULLIF(excluded.sentence,''),favorites.sentence)",
            (word, card["pos"], card["cn"], card.get("phonetic", ""),
             json.dumps(card.get("affix", {}), ensure_ascii=False),
             card.get("sentence", ""), article_id, now()),
        )
        c.commit()
        return _one("SELECT * FROM favorites WHERE word=?", (word,))


def list_favorites(status=None, q=None):
    sql = ("SELECT f.*, a.title AS article_title FROM favorites f"
           " LEFT JOIN articles a ON a.id=f.article_id WHERE 1=1")
    args = []
    if status and status != "all":
        sql += " AND f.status=?"
        args.append(status)
    if q:
        sql += " AND (f.word LIKE ? OR f.cn LIKE ?)"
        args += ["%" + q + "%", "%" + q + "%"]
    sql += " ORDER BY f.created_at DESC"
    rows = _rows(sql, args)
    for r in rows:
        try:
            r["affix"] = json.loads(r["affix"]) if r["affix"] else {}
        except Exception:
            r["affix"] = {}
    return rows


def remove_favorite(word_or_id):
    c = conn()
    with _lock:
        if isinstance(word_or_id, int) or str(word_or_id).isdigit():
            c.execute("DELETE FROM favorites WHERE id=?", (int(word_or_id),))
        else:
            c.execute("DELETE FROM favorites WHERE word=?", (str(word_or_id).lower(),))
        c.commit()


def set_favorite_status(word_or_id, status):
    c = conn()
    with _lock:
        if str(word_or_id).isdigit():
            c.execute("UPDATE favorites SET status=? WHERE id=?", (status, int(word_or_id)))
        else:
            c.execute("UPDATE favorites SET status=? WHERE word=?", (status, str(word_or_id).lower()))
        c.commit()


def record_quiz_result(word, correct):
    c = conn()
    ts = now()
    with _lock:
        row = c.execute("SELECT id,correct,wrong FROM favorites WHERE word=?", (word,)).fetchone()
        if not row:
            return
        ok = row["correct"] + (1 if correct else 0)
        bad = row["wrong"] + (0 if correct else 1)
        if ok >= 2 and bad == 0:
            status = "mastered"
        elif ok + bad == 0:
            status = "new"
        else:
            status = "practicing"
        c.execute(
            "UPDATE favorites SET correct=?,wrong=?,status=?,last_quiz_at=? WHERE id=?",
            (ok, bad, status, ts, row["id"]),
        )
        c.commit()


# ------------------------------------------------------------------ papers
def save_paper(pid, payload):
    c = conn()
    with _lock:
        c.execute("INSERT OR REPLACE INTO papers(id,payload,created_at) VALUES(?,?,?)",
                  (pid, json.dumps(payload, ensure_ascii=False), now()))
        c.commit()


def get_paper(pid):
    row = _one("SELECT * FROM papers WHERE id=?", (pid,))
    if not row:
        return None
    row["payload"] = json.loads(row["payload"])
    return row


# ------------------------------------------------------------------ cache
def cache_get(key):
    row = _one("SELECT value FROM cache WHERE key=?", (key,))
    return json.loads(row["value"]) if row else None


def cache_set(key, value):
    c = conn()
    with _lock:
        c.execute("INSERT OR REPLACE INTO cache(key,value,created_at) VALUES(?,?,?)",
                  (key, json.dumps(value, ensure_ascii=False), now()))
        c.commit()


def cache_clear():
    c = conn()
    with _lock:
        c.execute("DELETE FROM cache")
        c.commit()


def cache_clear_prefix(prefix):
    """只清某一类缓存（例如换词库后清掉词条卡 lk:）。"""
    c = conn()
    with _lock:
        cur = c.execute("DELETE FROM cache WHERE key LIKE ?", (prefix + "%",))
        c.commit()
        return cur.rowcount


# ------------------------------------------------------------------ settings
def get_setting(key, default=None):
    row = _one("SELECT value FROM settings WHERE key=?", (key,))
    return row["value"] if row else default


def set_setting(key, value):
    c = conn()
    with _lock:
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (key, value))
        c.commit()


def get_settings():
    return {r["key"]: r["value"] for r in _rows("SELECT key,value FROM settings")}


# ------------------------------------------------------------------ stats
def stats():
    a = _one("SELECT COUNT(*) AS c FROM articles")["c"]
    r = _one("SELECT COUNT(*) AS c, IFNULL(SUM(count),0) AS n FROM records")
    f = _one("SELECT COUNT(*) AS c FROM favorites")["c"]
    by_status = {row["status"]: row["c"] for row in
                 _rows("SELECT status, COUNT(*) AS c FROM favorites GROUP BY status")}
    return {
        "articles": a,
        "records": r["c"],
        "lookups": r["n"],
        "favorites": f,
        "status": by_status,
    }
