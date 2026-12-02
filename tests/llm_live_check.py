# -*- coding: utf-8 -*-
"""用真实 DeepSeek API 测试大模型功能：配置 -> 连通性 -> 翻译 -> 语境释义 -> 缓存。

用法：先启动服务，然后
    set DEEPSEEK_KEY=sk-...
    python tests/test_llm_live.py
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ.get("READWISE_URL", "http://127.0.0.1:8137")
KEY = os.environ.get("DEEPSEEK_KEY", "")
MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-flash")


def call(method, path, body=None, timeout=60):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8")), time.time() - t0
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8")), time.time() - t0


def show(label, ok, detail=""):
    print(("  PASS " if ok else "  FAIL ") + label + ("  " + detail if detail else ""))
    return ok


if not KEY:
    print("缺少 DEEPSEEK_KEY 环境变量")
    sys.exit(1)

fails = 0

print("1) 写入配置（密钥只落本机 SQLite）")
code, res, _ = call("POST", "/api/settings", {
    "llm_enabled": True,
    "llm_base_url": "https://api.deepseek.com",
    "llm_model": MODEL,
    "llm_api_key": KEY,
    "llm_timeout": "20",
})
fails += 0 if show("保存设置", code == 200, str(res)) else 1

code, s, _ = call("GET", "/api/settings")
fails += 0 if show("读回设置（不回传密钥）",
                   code == 200 and s.get("llm_enabled") == "1"
                   and s.get("llm_api_key_set") is True
                   and "llm_api_key" not in s,
                   "model=%s key_set=%s" % (s.get("llm_model"), s.get("llm_api_key_set"))) else 1

print("\n2) 应用内置的“测试连接”按钮接口")
code, res, dt = call("POST", "/api/settings/test-llm", {})
fails += 0 if show("POST /api/settings/test-llm", code == 200 and res.get("ok") is True,
                   "%.2fs | %s" % (dt, res.get("message", ""))) else 1
if res.get("sample"):
    print("        模型回显：", res["sample"])

print("\n3) 句子翻译走大模型")
sentence = "The report was widely criticized as an undoubted overstatement, yet its central claim is hard to dismiss."
code, tr, dt = call("POST", "/api/translate", {"sentence": sentence})
fails += 0 if show("POST /api/translate", code == 200 and tr.get("provider") == "llm",
                   "%.2fs | provider=%s" % (dt, tr.get("provider"))) else 1
print("        译文：", tr.get("text"))

print("\n4) 译文缓存（第二次应命中缓存，明显更快）")
code, tr2, dt2 = call("POST", "/api/translate", {"sentence": sentence})
fails += 0 if show("缓存命中", code == 200 and tr2.get("cached") is True and tr2["text"] == tr["text"],
                   "%.3fs（首次 %.2fs）" % (dt2, dt)) else 1

print("\n5) AI 语境释义（词条卡按钮接口）")
code, ex, dt = call("POST", "/api/explain", {
    "word": "overstatement",
    "sentence": sentence,
})
fails += 0 if show("POST /api/explain", code == 200 and ex.get("ok") is True,
                   "%.2fs | model=%s" % (dt, ex.get("model"))) else 1
if ex.get("ok"):
    print("        释义：", ex.get("cn"))
    print("        词性：", ex.get("pos"), "| 说明：", ex.get("why"))
    print("        例句：", ex.get("example_en"))
    print("        例句中文：", ex.get("example_cn"))

print("\n6) 语境释义缓存 + 换词再看一个")
code, ex2, dt2 = call("POST", "/api/explain", {"word": "overstatement", "sentence": sentence})
fails += 0 if show("语境释义缓存命中", code == 200 and ex2.get("cached") is True,
                   "%.3fs（首次 %.2fs）" % (dt2, dt)) else 1

code, ex3, dt3 = call("POST", "/api/explain", {
    "word": "dismiss",
    "sentence": "yet its central claim is hard to dismiss.",
})
fails += 0 if show("换词再查", code == 200 and ex3.get("ok") is True, "%.2fs" % dt3) else 1
if ex3.get("ok"):
    print("        dismiss：", ex3.get("cn"), "|", ex3.get("example_en"))

print("\n7) 降级演练：关闭大模型后应回落到离线直译")
call("POST", "/api/settings", {"llm_enabled": False})
code, tr3, _ = call("POST", "/api/translate", {"sentence": "Economics is not a hard science."})
fails += 0 if show("关闭后降级为 offline",
                   code == 200 and tr3.get("provider") == "offline",
                   "%s | %s" % (tr3.get("provider"), tr3.get("text"))) else 1

code, ex4, _ = call("POST", "/api/explain", {"word": "economics", "sentence": "Economics is not a hard science."})
fails += 0 if show("未启用时 explain 返回未配置",
                   code == 200 and ex4.get("ok") is False and "配置" in (ex4.get("reason") or ""),
                   ex4.get("reason")) else 1

print("\n8) 恢复启用")
call("POST", "/api/settings", {"llm_enabled": True})

print("\n结果：%s" % ("全部通过 ✓" if fails == 0 else "%d 项失败 ✗" % fails))
sys.exit(1 if fails else 0)
