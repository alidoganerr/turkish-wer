# turkish-wer

[![test](https://github.com/alidoganerr/turkish-wer/actions/workflows/test.yml/badge.svg)](https://github.com/alidoganerr/turkish-wer/actions/workflows/test.yml)

Word error rate for Turkish speech recognition, with the errors split by where they come from.

A WER number on Turkish text mixes two things: words the model actually got wrong, and differences in how the same words are written. `İstanbul'a` and `istanbula`, `hâlâ` and `hala`, `sen de` and `sende` all count as errors. This script applies the spelling conventions one at a time, so you can see how much of the WER each one accounts for and what is left after them.

One Python file, standard library only, Python 3.9 or newer.

## Running it

Give it two UTF-8 text files with one utterance per line, the reference first:

```
python3 turkish_wer.py example/ref.txt example/hyp.txt
```

```
8 lines, 50 reference words

  WER   56.0%          as written
  WER   44.0%  (-12.0) İ/ı-aware lowercase
  WER   26.0%  (-18.0) punctuation removed
  WER   20.0%  (-6.0)  apostrophes inside words removed
  WER   16.0%  (-4.0)  â î û folded to a i u
  CER    2.2%           after all steps

Written together or apart: 3 cases, 6 errors; WER without them 4.0%
Errors involving digits: 1
Substitutions 5, deletions 3, insertions 0
Same first three letters, different ending: 1 of 2 substitutions outside spacing

Most common substitutions:
    1  3te -> üçte
    1  şeyiyle -> şeyle

line 2 (2 errors)
  ref: toplantıyı salı gününe aldık sen de gel
  hyp: toplantıyı salı gününe aldık sende gel
...
```

Options:

```
--steps case,punct      apply only some of the steps (default: all four)
--show N                print the N lines with the most errors (default 3)
--json                  print everything as JSON
```

The steps are cumulative and run in a fixed order, so the size of each drop depends on the steps before it. To see one step alone, pass only that step, for example `--steps circumflex`.

Each row is scored against the reference word count after that row's steps, since removing a lone `-` or `...` changes how many words there are.

Lines are aligned one by one, and the time grows with the square of the line length. Utterance-sized lines are instant; a whole transcript on a single line of a few thousand words takes about a minute.

## What each step does

- `case`: lowercase with Turkish rules. Python's `str.lower()` turns `İ` into `i` plus a combining dot, which then never matches a plain `i`, and it turns `I` into `i` instead of `ı`.
- `punct`: punctuation becomes spaces, except inside numbers (`3,5` and `10:30` stay as they are) and hyphens between letters, which are dropped (`e-posta` becomes `eposta`). Apostrophes are left for the next step.
- `apostrophe`: an apostrophe inside a word is dropped (`Ankara'ya` becomes `ankaraya`), any other apostrophe becomes a space. Curly quotes and the other common apostrophe characters count too.
- `circumflex`: `â î û` become `a i u`.

Text is NFC-normalized first, also in the "as written" row, so a circumflex typed as a separate combining mark is handled the same way.

CER is computed after all steps, on the lines as printed, so spaces count as characters.

## What it reports but doesn't fix

Words written together or apart. ASR output often writes `sen de` as `sende`, `bir şey` as `birşey`, `eder misiniz` as `edermisiniz`, or the other way round. These are not normalized, because `sende` can also be a correct word. Instead the script finds error runs where the letters match and only the spaces moved, counts them, and gives the WER you would get without them. A case is one space added or dropped; it usually costs two errors in WER, a substitution plus a deletion or insertion.

Wrong endings. Turkish words are a stem plus suffixes, and a recognizer often gets the stem right and the ending wrong: `kitabı` as `kitap`, `şeyiyle` as `şeyle`. The script counts substitutions where both words start with the same three letters, leaving out the ones already counted as spacing and words with digits. It's a rough count: unrelated words can share a start (`kalem`, `kalp`), and a stem shorter than three letters (`ev`, `eve`) is missed.

The substitution, deletion and insertion counts cover every error left after the steps, spacing cases included, so they add up to the last WER row. With `--json` they are under `kinds`, and the ending count is under `same_start`.

Numbers. `3'te` against `üçte` is an error here, and the script only counts how many errors have a digit on one side. This count can overlap with the spacing count. If you want numbers spelled out before scoring, run both files through [trnorm](https://github.com/ysdede/trnorm) first.

## Tests

```
python3 -m unittest
```

MIT license.
