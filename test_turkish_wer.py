import contextlib
import io
import json
import os
import tempfile
import unittest

import turkish_wer as tw

HERE = os.path.dirname(os.path.abspath(__file__))


class NormalizeTest(unittest.TestCase):
    def test_turkish_lowercase(self):
        self.assertEqual(tw.lower_tr("IĞDIR İZMİR"), "ığdır izmir")
        # plain str.lower() leaves a combining dot after i
        self.assertNotEqual("İ".lower(), "i")

    def test_apostrophe_inside_word(self):
        self.assertEqual(tw.drop_apostrophes("Ankara'ya Ayşe’nin"), "Ankaraya Ayşenin")

    def test_apostrophe_as_quote(self):
        self.assertEqual(tw.drop_apostrophes("'merhaba'").split(), ["merhaba"])

    def test_punct_keeps_apostrophe(self):
        self.assertEqual(tw.strip_punct("3'te, tamam.").split(), ["3'te", "tamam"])

    def test_punct_inside_numbers_and_hyphens(self):
        self.assertEqual(tw.strip_punct("3,5 kg, 10:30'da e-posta").split(),
                         ["3,5", "kg", "10:30'da", "eposta"])
        self.assertEqual(tw.strip_punct("bir - iki").split(), ["bir", "iki"])

    def test_circumflex(self):
        self.assertEqual(tw.fold_circumflex("hâlâ kâr rûhî"), "hala kar ruhi")

    def test_decomposed_input(self):
        # "â" typed as a + combining circumflex
        self.assertEqual(tw.normalize("hâlâ"), "hala")

    def test_selected_steps(self):
        self.assertEqual(tw.normalize("İstanbul'a.", ["case"]), "istanbul'a.")
        self.assertEqual(tw.normalize("İstanbul'a.", []), "İstanbul'a.")


class AlignTest(unittest.TestCase):
    def test_counts(self):
        ops = tw.align("a b c d".split(), "a x c".split())
        self.assertEqual(tw.errors(ops), 2)
        self.assertEqual([o for o, _, _ in ops], ["ok", "sub", "ok", "del"])

    def test_trimmed_ends(self):
        ref, hyp = "a b c d e".split(), "a b x d e".split()
        ops = tw.align(ref, hyp)
        self.assertEqual([o for o, _, _ in ops], ["ok", "ok", "sub", "ok", "ok"])
        self.assertEqual([r for _, r, _ in ops], ref)

    def test_long_line_is_quick(self):
        import time
        words = ["kelime%d" % k for k in range(3000)]
        hyp = list(words)
        hyp[1500] = "yanlış"
        start = time.time()
        res = tw.evaluate([" ".join(words)], [" ".join(hyp)])
        self.assertEqual(res["steps"][-1]["errors"], 1)
        self.assertLess(time.time() - start, 5)

    def test_edit_distance(self):
        self.assertEqual(tw.edit_distance("kitap", "kitaplar"), 3)
        self.assertEqual(tw.edit_distance("", "abc"), 3)
        self.assertEqual(tw.edit_distance("ışık", "isik"), 3)

    def test_empty(self):
        self.assertEqual(tw.errors(tw.align([], ["a", "b"])), 2)
        self.assertEqual(tw.errors(tw.align(["a"], [])), 1)


class SpacingTest(unittest.TestCase):
    def spaced(self, ref, hyp):
        return tw.spacing_errors(tw.align(ref.split(), hyp.split()))[0]

    def test_joined(self):
        self.assertEqual(self.spaced("sen de gel", "sende gel"), 1)

    def test_split(self):
        self.assertEqual(self.spaced("birşey yok", "bir şey yok"), 1)

    def test_not_spacing(self):
        self.assertEqual(self.spaced("sen de gel", "sen gel"), 0)
        self.assertEqual(self.spaced("sen de gel", "senden gel"), 0)

    def test_mixed_with_real_error(self):
        self.assertEqual(self.spaced("sen de gel ve git", "sende gel e git"), 1)

    def test_two_in_one_line(self):
        self.assertEqual(self.spaced("sen de bir şey de", "sende birşey de"), 2)


class EvaluateTest(unittest.TestCase):
    def test_example_files(self):
        refs = tw.read_lines(os.path.join(HERE, "example", "ref.txt"))
        hyps = tw.read_lines(os.path.join(HERE, "example", "hyp.txt"))
        res = tw.evaluate(refs, hyps)
        self.assertEqual(res["ref_words"], 50)
        self.assertEqual([r["step"] for r in res["steps"]],
                         ["raw", "case", "punct", "apostrophe", "circumflex"])
        wers = [r["wer"] for r in res["steps"]]
        self.assertEqual(wers, sorted(wers, reverse=True))
        self.assertAlmostEqual(wers[-1], 8 / 50)
        self.assertEqual(res["spacing"]["cases"], 3)
        self.assertAlmostEqual(res["spacing"]["wer_without"], 2 / 50)
        self.assertEqual(res["numbers"]["errors"], 1)
        subs = {(s["ref"], s["hyp"]) for s in res["top_substitutions"]}
        self.assertIn(("3te", "üçte"), subs)
        self.assertNotIn(("de", "sende"), subs)
        k = res["kinds"]
        self.assertEqual(k["substitutions"] + k["deletions"] + k["insertions"],
                         res["steps"][-1]["errors"])
        self.assertEqual(res["same_start"], {"errors": 1, "of": 2})

    def test_kinds(self):
        res = tw.evaluate(["bir iki üç", "bir üç", "bir iki"], ["bir üç", "bir iki üç", "bir beş"])
        self.assertEqual(res["kinds"], {"substitutions": 1, "deletions": 1, "insertions": 1})

    def test_same_start(self):
        def same(ref, hyp):
            return tw.evaluate([ref], [hyp])["same_start"]["errors"]
        self.assertEqual(same("kitabı getirdim", "kitap getirdim"), 1)
        self.assertEqual(same("toplantıya geç kaldım", "toplantı geç kaldım"), 1)
        self.assertEqual(same("kalem aldım", "masa aldım"), 0)
        # two letters are too few to call it the same stem
        self.assertEqual(same("eve gittim", "evde gittim"), 0)
        # "sen de" read as "sende" is counted as spacing, not here
        self.assertEqual(same("sen de gel", "sende gel"), 0)
        self.assertEqual(same("2026 yılı", "2027 yılı"), 0)

    def test_identical(self):
        res = tw.evaluate(["Iğdır'a gittim."], ["ığdıra gittim"])
        self.assertEqual(res["steps"][-1]["errors"], 0)
        self.assertEqual(res["cer"], 0)
        self.assertEqual(res["worst_lines"], [])

    def test_hyphen_does_not_add_errors(self):
        res = tw.evaluate(["e-posta adresi"], ["eposta adresi"])
        self.assertEqual(res["steps"][-1]["errors"], 0)

    def test_line_mismatch(self):
        with self.assertRaises(ValueError):
            tw.evaluate(["a", "b"], ["a"])

    def test_empty_reference(self):
        with self.assertRaises(ValueError):
            tw.evaluate([""], ["a"])


class CliTest(unittest.TestCase):
    def files(self, ref, hyp):
        d = tempfile.mkdtemp()
        paths = []
        for name, lines in (("ref.txt", ref), ("hyp.txt", hyp)):
            p = os.path.join(d, name)
            with open(p, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
            paths.append(p)
        return paths

    def test_text_report(self):
        out = io.StringIO()
        code = tw.main(self.files(["Sen de gel."], ["sende gel"]), out)
        self.assertEqual(code, 0)
        self.assertIn("Written together or apart: 1 cases", out.getvalue())
        self.assertIn("Substitutions 1, deletions 1, insertions 0", out.getvalue())

    def test_json(self):
        out = io.StringIO()
        tw.main(self.files(["Hâlâ yok."], ["hala yok"]) + ["--json"], out)
        res = json.loads(out.getvalue())
        self.assertEqual(res["steps"][-1]["errors"], 0)
        self.assertEqual(res["steps"][-2]["errors"], 1)
        self.assertEqual(res["same_start"], {"errors": 0, "of": 0})

    def test_some_steps(self):
        out = io.StringIO()
        tw.main(self.files(["Hâlâ yok."], ["hala yok"]) + ["--steps", "case,punct", "--json"], out)
        res = json.loads(out.getvalue())
        self.assertEqual([r["step"] for r in res["steps"]], ["raw", "case", "punct"])

    def test_bad_step(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            tw.main(self.files(["a"], ["a"]) + ["--steps", "numbers"], io.StringIO())

    def test_bom_and_trailing_blank_lines(self):
        ref, hyp = self.files(["Merhaba dünya", "", ""], ["Merhaba dünya"])
        with open(ref, "rb") as f:
            data = f.read()
        with open(ref, "wb") as f:
            f.write(b"\xef\xbb\xbf" + data)
        out = io.StringIO()
        self.assertEqual(tw.main([ref, hyp, "--steps", "case", "--json"], out), 0)
        res = json.loads(out.getvalue())
        self.assertEqual(res["steps"][0]["errors"], 0)

    def test_not_utf8(self):
        ref, hyp = self.files(["a"], ["a"])
        with open(ref, "wb") as f:
            f.write("çalışma".encode("cp1254"))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(tw.main([ref, hyp], io.StringIO()), 2)
        self.assertIn("not UTF-8", err.getvalue())

    def test_negative_show(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            tw.main(self.files(["a"], ["a"]) + ["--show", "-1"], io.StringIO())

    def test_missing_file(self):
        with contextlib.redirect_stderr(io.StringIO()):
            code = tw.main(["/nonexistent/ref", "/nonexistent/hyp"], io.StringIO())
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
