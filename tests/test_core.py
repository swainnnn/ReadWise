# -*- coding: utf-8 -*-
"""核心逻辑测试：词缀、词形、断句、词条、出题与判分。

运行： python -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import unittest

# 测试使用独立数据库，避免清空真实数据
os.environ.setdefault("READWISE_DB", os.path.join(tempfile.gettempdir(), "readwise_test.db"))
# 单元测试只跑内置词库，行为确定、启动快（ECDICT 由接口测试覆盖）
os.environ["READWISE_CORE_ONLY"] = "1"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import db, dict as dict_layer, nlp, quiz, translate  # noqa: E402


class TestNLP(unittest.TestCase):
    def test_split_sentences(self):
        text = ("Dr. Smith paid 3.5 dollars. The report was criticized, e.g. "
                "for its tone. Was it fair? Yes!")
        got = nlp.split_sentences(text)
        self.assertEqual(len(got), 4, got)
        self.assertTrue(got[0].startswith("Dr. Smith"))
        self.assertTrue(got[-1].endswith("Yes!"))

    def test_parse_article(self):
        art = nlp.parse_article("First sentence here. Second one!\n\nNew paragraph.")
        self.assertEqual(len(art["paragraphs"]), 2)
        self.assertEqual(art["sentence_count"], 3)
        self.assertEqual(art["paragraphs"][1]["sentences"][0]["id"], "p1s0")

    def test_lemmatize(self):
        cases = {"studies": "study", "stopped": "stop", "created": "create",
                 "readers": "reader", "went": "go", "children": "child"}
        for word, base in cases.items():
            self.assertEqual(nlp.lemmatize(word)[0], base, word)

    def test_decompose_known_chains(self):
        cases = {
            "undoubtedly": ["un-", "doubt", "-ed", "-ly"],
            "careless": ["care", "-less"],
            "inequality": ["in-", "equal", "-ity"],
            "improvement": ["improve", "-ment"],
            "readers": ["read", "-er", "-s"],
        }
        for word, expected in cases.items():
            parts = [p["form"] for p in nlp.decompose(word)["parts"]]
            self.assertEqual(parts, expected, word)

    def test_decompose_rejects_false_prefix(self):
        # improve 不能拆成 im- + prove
        parts = [p["form"] for p in nlp.decompose("improvement")["parts"]]
        self.assertEqual(parts[0], "improve")

    def test_decompose_rebuilds_word(self):
        for word in ("unbelievable", "reorganization", "misunderstanding",
                     "carefully", "sustainable", "effectively"):
            d = nlp.decompose(word)
            self.assertTrue(d["parts"], word)
            root_part = next(p for p in d["parts"] if p["kind"] == "root")
            root = root_part["form"]
            if root_part["note"] == "去 e":
                root = root[:-1]
            rebuilt = root
            for p in d["parts"]:
                if p["kind"] == "prefix":
                    rebuilt = p["form"].rstrip("-") + rebuilt
                elif p["kind"] != "root":
                    rebuilt += p["form"].lstrip("-")
            self.assertEqual(rebuilt, word, (word, rebuilt))


class TestDictionary(unittest.TestCase):
    def test_lookup_known_word(self):
        card = dict_layer.lookup_card("undoubtedly", "It was undoubtedly a mistake.")
        self.assertTrue(card["in_dict"])
        self.assertEqual(card["pos"], "adv.")
        self.assertIn("无疑", card["cn"])
        self.assertTrue(card["affix"]["parts"])

    def test_lookup_inflected(self):
        card = dict_layer.lookup_card("criticized", "The report was criticized.")
        self.assertEqual(card["lemma"], "criticize")
        self.assertTrue(card["cn"])

    def test_lookup_unknown_word(self):
        card = dict_layer.lookup_card("blorptastic", "")
        self.assertFalse(card["in_dict"])
        self.assertEqual(card["cn"], "")

    def test_contractions(self):
        cases = {
            "don't": ("do", "做"),
            "isn't": ("be", "是"),
            "won't": ("will", "将"),
            "hasn't": ("have", "有"),
            "it's": ("it", "它"),
            "government's": ("government", "政府"),
            "we're": ("we", "我们"),
            "they've": ("they", "他们"),
        }
        for word, (base, cn_part) in cases.items():
            card = dict_layer.lookup_card(word, "")
            self.assertTrue(card["in_dict"], word)
            self.assertEqual(card["lemma"], base, word)
            self.assertIn(cn_part, card["cn"], word)
            self.assertTrue(card["contraction"], word)

    def test_possessive_plural(self):
        card = dict_layer.lookup_card("readers'", "Readers' views differ.")
        self.assertTrue(card["in_dict"])

    def test_similar_words(self):
        cands = dict_layer.similar_words("criticiz")
        self.assertIn("criticize", cands)


class TestTranslate(unittest.TestCase):
    def test_offline_gloss(self):
        res = translate.translate("The report was widely criticized.", use_cache=False)
        self.assertEqual(res["provider"], "offline")
        self.assertTrue(res["text"])
        self.assertTrue(any("\u4e00" <= ch <= "\u9fff" for ch in res["text"]))


class TestQuiz(unittest.TestCase):
    def setUp(self):
        db.init()
        db.reset()
        for i, (w, pos, cn) in enumerate([
            ("undoubtedly", "adv.", "无疑地"), ("careless", "adj.", "粗心的"),
            ("improvement", "n.", "改善"), ("sustainable", "adj.", "可持续的"),
            ("criticize", "v.", "批评"), ("readable", "adj.", "可读的"),
        ]):
            db.add_favorite({"word": w, "pos": pos, "cn": cn, "affix": {"parts": [
                {"kind": "root", "form": w[:4], "text": ""}]}, "sentence": "s%d" % i}, 1)

    def test_build_and_grade(self):
        favs = db.list_favorites()
        questions, answers, err = quiz.build_questions(favs, count=4, direction="mixed", seed=7)
        self.assertIsNone(err)
        self.assertEqual(len(questions), 4)
        for q in questions:
            self.assertNotIn("answer", q)
            if q["mode"] == "choice":
                self.assertEqual(len(q["options"]), 4 - (0 if len(favs) >= 4 else 1))
                labels = [o["label"] for o in q["options"]]
                self.assertEqual(len(labels), len(set(labels)))  # 选项不重复

        pid = quiz.new_paper_id()
        db.save_paper(pid, {"questions": questions, "answers": answers, "meta": {}})
        paper = db.get_paper(pid)
        submitted = {}
        for q, a in zip(questions, answers):
            submitted[q["qid"]] = ({"key": a["answer"]} if q["mode"] == "choice"
                                   else {"text": a["answer"]})
        res = quiz.grade(paper, submitted)
        self.assertEqual(res["correct"], 4)
        self.assertEqual(res["accuracy"], 1.0)

    def test_distractors_prefer_same_pos(self):
        favs = db.list_favorites()
        questions, answers, err = quiz.build_questions(favs, count=6, direction="en2cn", seed=3)
        self.assertIsNone(err)
        for q in questions:
            self.assertEqual(len(q["options"]), 4)

    def test_grade_records_stats(self):
        favs = db.list_favorites()
        target = favs[0]
        db.record_quiz_result(target["word"], True)
        db.record_quiz_result(target["word"], True)
        after = [f for f in db.list_favorites() if f["word"] == target["word"]][0]
        self.assertEqual(after["correct"], 2)
        self.assertEqual(after["status"], "mastered")


class TestDB(unittest.TestCase):
    def setUp(self):
        db.init()
        db.reset()

    def test_article_and_records(self):
        art = nlp.parse_article("The report was widely criticized. It was an overstatement.")
        aid = db.add_article("t", "text", art)
        self.assertIsNotNone(aid)
        card = dict_layer.lookup_card("overstatement", "It was an overstatement.")
        db.upsert_record(card, aid)
        db.upsert_record(card, aid)
        rows = db.list_records(article_id=aid)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["count"], 2)
        db.delete_article(aid)
        self.assertEqual(db.list_records(article_id=aid), [])

    def test_favorites_conflict_updates(self):
        card = {"word": "careless", "pos": "adj.", "cn": "粗心的", "affix": {}, "sentence": ""}
        db.add_favorite(card, None)
        card["cn"] = "粗心的；不小心的"
        db.add_favorite(card, None)
        favs = db.list_favorites()
        self.assertEqual(len(favs), 1)
        self.assertIn("不小心的", favs[0]["cn"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
