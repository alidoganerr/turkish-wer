"""Word error rate for Turkish speech recognition, split by where the errors come from.

A raw WER mixes real recognition errors with spelling conventions: İ/ı casing,
apostrophes before suffixes, circumflexes, "sen de" vs "sende", "3'te" vs
"üçte". This script applies the conventions one at a time and shows how much
of the WER each one accounts for.

    python3 turkish_wer.py ref.txt hyp.txt
"""

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter

__version__ = "0.2.0"

APOSTROPHES = "'’‘`´ʼ"
CIRCUMFLEX = str.maketrans("âîûÂÎÛ", "aiuAIU")


def lower_tr(text):
    """Lowercase with Turkish rules: I -> ı, İ -> i."""
    return text.replace("I", "ı").replace("İ", "i").lower()


def strip_punct(text):
    """Punctuation becomes a space, with two exceptions: inside a number
    ("3,5", "10:30") it is kept, and a hyphen between letters is dropped
    ("e-posta" -> "eposta"). Apostrophes are left for the next step."""
    out = []
    for k, ch in enumerate(text):
        cat = unicodedata.category(ch)
        prev = text[k - 1] if k else ""
        nxt = text[k + 1] if k + 1 < len(text) else ""
        if ch in APOSTROPHES or ch.isspace() or cat[0] in "LN" or cat == "Mn":
            out.append(ch)
        elif prev.isdigit() and nxt.isdigit():
            out.append(ch)
        elif ch == "-" and prev.isalpha() and nxt.isalpha():
            pass
        else:
            out.append(" ")
    return "".join(out)


def drop_apostrophes(text):
    marks = "[%s]" % re.escape(APOSTROPHES)
    text = re.sub("(?<=\\w)%s(?=\\w)" % marks, "", text)
    return re.sub(marks, " ", text)


def fold_circumflex(text):
    return text.translate(CIRCUMFLEX)


# Each step is applied on top of the ones before it, in this order.
STEPS = [
    ("case", "İ/ı-aware lowercase", lower_tr),
    ("punct", "punctuation removed", strip_punct),
    ("apostrophe", "apostrophes inside words removed", drop_apostrophes),
    ("circumflex", "â î û folded to a i u", fold_circumflex),
]
STEP_NAMES = [s[0] for s in STEPS]


def normalize(text, steps=STEP_NAMES):
    text = unicodedata.normalize("NFC", text)
    for name, _, fn in STEPS:
        if name in steps:
            text = fn(text)
    return text


def tokens(text):
    return text.split()


def _trim(a, b):
    """Drop the common start and end of two sequences."""
    head = 0
    while head < min(len(a), len(b)) and a[head] == b[head]:
        head += 1
    tail = 0
    while tail < min(len(a), len(b)) - head and a[len(a) - 1 - tail] == b[len(b) - 1 - tail]:
        tail += 1
    return head, tail


def align(ref, hyp):
    """Levenshtein alignment. Returns a list of (op, ref_word, hyp_word),
    op being 'ok', 'sub', 'del' or 'ins'."""
    # matching ends need no table; this keeps long, mostly correct lines fast
    head, tail = _trim(ref, hyp)
    same_head = [("ok", w, w) for w in ref[:head]]
    same_tail = [("ok", w, w) for w in ref[len(ref) - tail:]]
    ref, hyp = ref[head:len(ref) - tail], hyp[head:len(hyp) - tail]
    n, m = len(ref), len(hyp)
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        d[i][0] = i
    for j in range(1, m + 1):
        d[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            cost = 0 if ref[i - 1] == hyp[j - 1] else 1
            d[i][j] = min(d[i - 1][j - 1] + cost, d[i - 1][j] + 1, d[i][j - 1] + 1)
    ops = []
    i, j = n, m
    while i or j:
        if i and j and d[i][j] == d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]):
            ops.append(("ok" if ref[i - 1] == hyp[j - 1] else "sub", ref[i - 1], hyp[j - 1]))
            i, j = i - 1, j - 1
        elif i and d[i][j] == d[i - 1][j] + 1:
            ops.append(("del", ref[i - 1], None))
            i -= 1
        else:
            ops.append(("ins", None, hyp[j - 1]))
            j -= 1
    ops.reverse()
    return same_head + ops + same_tail


def errors(ops):
    return sum(op != "ok" for op, _, _ in ops)


def edit_distance(a, b):
    head, tail = _trim(a, b)
    a, b = a[head:len(a) - tail], b[head:len(b) - tail]
    # two rows are enough when only the count is needed
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j - 1] + (x != y), prev[j] + 1, cur[j - 1] + 1))
        prev = cur
    return prev[-1]


def _boundaries(words):
    out, pos = set(), 0
    for w in words[:-1]:
        pos += len(w)
        out.add(pos)
    return out


def _spacing_span(ops, a, b):
    """If ops[a:b] differ only in where the spaces are, return how many
    spaces moved; otherwise 0."""
    refs = [r for _, r, _ in ops[a:b] if r is not None]
    hyps = [h for _, _, h in ops[a:b] if h is not None]
    if not refs or not hyps or "".join(refs) != "".join(hyps):
        return 0
    return min(len(_boundaries(refs) ^ _boundaries(hyps)), b - a)


def spacing_errors(ops):
    """Find errors that only come from writing words together or apart.

    "sen de" read as "sende" shows up as a substitution plus a deletion, and
    the aligner may put the two ops anywhere inside a run of errors. Each run
    of errors is checked as a whole first, then pair by pair. Returns
    (number of spaces added or dropped, positions in ops of the errors they
    explain).
    """
    cases, used = 0, set()
    k = 0
    while k < len(ops):
        if ops[k][0] == "ok":
            k += 1
            continue
        end = k
        while end < len(ops) and ops[end][0] != "ok":
            end += 1
        moved = _spacing_span(ops, k, end)
        if moved:
            cases += moved
            used.update(range(k, end))
        else:
            j = k
            while j < end - 1:
                moved = _spacing_span(ops, j, j + 2)
                if moved:
                    cases += moved
                    used.update((j, j + 1))
                    j += 2
                else:
                    j += 1
        k = end
    return cases, used


def has_digit(word):
    return word is not None and any(ch.isdigit() for ch in word)


def number_errors(ops):
    """Error ops where one side is written with digits: "3'te" vs "üçte",
    "2026" vs "iki bin yirmi altı". The script does not spell numbers out;
    it only counts these so you can see how much they weigh."""
    return sum(op != "ok" and (has_digit(r) or has_digit(h)) for op, r, h in ops)


SAME_START = 3


def same_start(ref_word, hyp_word):
    """True when the two words begin with the same three letters. Turkish
    adds suffixes to the end of a stem, so a substitution like "kitabı" ->
    "kitap" or "toplantıya" -> "toplantı" is often the right word with the
    wrong ending. Unrelated words can share a start too ("kalem", "kalp").
    Words with digits are left out: "2026" -> "2027" is not a suffix."""
    if has_digit(ref_word) or has_digit(hyp_word):
        return False
    return ref_word[:SAME_START] == hyp_word[:SAME_START]


def read_lines(path):
    """Lines of a UTF-8 file (a BOM is fine), without trailing blank lines."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            lines = [line.rstrip("\r\n") for line in f]
    except UnicodeDecodeError:
        raise ValueError("%s is not UTF-8 text" % path)
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def evaluate(refs, hyps, steps=STEP_NAMES):
    if len(refs) != len(hyps):
        raise ValueError("reference has %d lines, hypothesis has %d; the files must line up "
                         "one utterance per line" % (len(refs), len(hyps)))
    stages = [("raw", "as written", [])]
    done = []
    for name, label, _ in STEPS:
        if name in steps:
            done = done + [name]
            stages.append((name, label, done))

    # each stage is scored against its own token count, since a step can
    # change how many words the reference has
    rows = []
    prev = None
    for name, label, active in stages:
        pairs = [(tokens(normalize(r, active)), tokens(normalize(h, active)))
                 for r, h in zip(refs, hyps)]
        words = sum(len(rt) for rt, _ in pairs)
        if words == 0:
            raise ValueError("reference has no words" + (" after %s" % name if active else ""))
        errs = sum(errors(align(rt, ht)) for rt, ht in pairs)
        wer = errs / words
        rows.append({"step": name, "label": label, "words": words, "errors": errs, "wer": wer,
                     "change": None if prev is None else wer - prev})
        prev = wer

    # what is left after the last step
    subs, spacing_cases, spacing_ops, number_ops, char_errs, chars = Counter(), 0, 0, 0, 0, 0
    kinds, same_ops, other_subs = Counter(), 0, 0
    per_line = []
    for n, (r, h) in enumerate(zip(refs, hyps), 1):
        rn, hn = " ".join(tokens(normalize(r, done))), " ".join(tokens(normalize(h, done)))
        ops = align(tokens(rn), tokens(hn))
        moved, spaced = spacing_errors(ops)
        spacing_cases += moved
        spacing_ops += len(spaced)
        number_ops += number_errors(ops)
        for k, (op, rw, hw) in enumerate(ops):
            kinds[op] += 1
            if op == "sub" and k not in spaced:
                subs[(rw, hw)] += 1
                other_subs += 1
                same_ops += same_start(rw, hw)
        char_errs += edit_distance(rn, hn)
        chars += len(rn)
        e = errors(ops)
        if e:
            per_line.append({"line": n, "errors": e, "ref": rn, "hyp": hn})

    final = rows[-1]["errors"]
    return {
        "lines": len(refs),
        "ref_words": rows[0]["words"],
        "steps": rows,
        "cer": char_errs / chars if chars else 0.0,
        "spacing": {"cases": spacing_cases, "errors": spacing_ops,
                    "wer_without": (final - spacing_ops) / rows[-1]["words"]},
        "numbers": {"errors": number_ops},
        "kinds": {"substitutions": kinds["sub"], "deletions": kinds["del"], "insertions": kinds["ins"]},
        "same_start": {"errors": same_ops, "of": other_subs},
        "top_substitutions": [{"ref": a, "hyp": b, "count": k} for (a, b), k in subs.most_common(10)],
        "worst_lines": sorted(per_line, key=lambda x: -x["errors"])[:10],
    }


def pct(x):
    return "%.1f%%" % (100 * x)


def print_report(res, show, out):
    print("%d lines, %d reference words" % (res["lines"], res["ref_words"]), file=out)
    print("", file=out)
    for row in res["steps"]:
        change = "" if not row["change"] else "  (%+.1f)" % (100 * row["change"])
        print("  WER %7s%-9s %s" % (pct(row["wer"]), change, row["label"]), file=out)
    print("  CER %7s           after all steps" % pct(res["cer"]), file=out)
    print("", file=out)
    sp = res["spacing"]
    print("Written together or apart: %d cases, %d errors; WER without them %s"
          % (sp["cases"], sp["errors"], pct(sp["wer_without"])), file=out)
    print("Errors involving digits: %d" % res["numbers"]["errors"], file=out)
    k = res["kinds"]
    print("Substitutions %d, deletions %d, insertions %d"
          % (k["substitutions"], k["deletions"], k["insertions"]), file=out)
    ss = res["same_start"]
    print("Same first three letters, different ending: %d of %d substitutions outside spacing"
          % (ss["errors"], ss["of"]), file=out)
    if res["top_substitutions"]:
        print("", file=out)
        print("Most common substitutions:", file=out)
        for s in res["top_substitutions"]:
            print("  %3d  %s -> %s" % (s["count"], s["ref"], s["hyp"]), file=out)
    if show and res["worst_lines"]:
        print("", file=out)
        for w in res["worst_lines"][:show]:
            print("line %d (%d errors)" % (w["line"], w["errors"]), file=out)
            print("  ref: %s" % w["ref"], file=out)
            print("  hyp: %s" % w["hyp"], file=out)


def _count(text):
    n = int(text)
    if n < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return n


def main(argv=None, out=sys.stdout):
    ap = argparse.ArgumentParser(prog="turkish_wer", description=__doc__.splitlines()[0])
    ap.add_argument("ref", help="reference transcript, one utterance per line")
    ap.add_argument("hyp", help="recognizer output, same lines in the same order")
    ap.add_argument("--steps", default=",".join(STEP_NAMES),
                    help="normalization steps to apply, comma separated (default: %(default)s)")
    ap.add_argument("--show", type=_count, default=3, metavar="N",
                    help="print the N lines with the most errors (default: 3)")
    ap.add_argument("--json", action="store_true", help="print the result as JSON")
    ap.add_argument("--version", action="version", version=__version__)
    args = ap.parse_args(argv)

    steps = [s.strip() for s in args.steps.split(",") if s.strip()]
    unknown = [s for s in steps if s not in STEP_NAMES]
    if unknown:
        ap.error("unknown step %s; choose from %s" % (", ".join(unknown), ", ".join(STEP_NAMES)))
    try:
        res = evaluate(read_lines(args.ref), read_lines(args.hyp), steps)
    except (OSError, ValueError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    if args.json:
        json.dump(res, out, ensure_ascii=False, indent=2)
        out.write("\n")
    else:
        print_report(res, args.show, out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
