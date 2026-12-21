#!/usr/bin/env python3
"""Maintenance of qml/translations.js.

  translations.py check             missing keys and placeholder mismatches
  translations.py missing DIR       write DIR/<lang>.todo.json: English text
                                    of every key a language lacks
  translations.py merge DIR         add the keys of DIR/<lang>.json to the
                                    catalogue of <lang> (created if absent);
                                    a key that is already translated is kept

British English (the "en" object) is the source. A catalogue only ever
holds keys that exist in English.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(HERE, "..", "qml", "translations.js")
ENTRY = re.compile(r'^\s*"([A-Za-z0-9_]+)"\s*:\s*("(?:[^"\\]|\\.)*")\s*,?\s*$')
PLACEHOLDER = re.compile(r"%\d")


def load():
    with open(FILE, encoding="utf-8") as f:
        return f.read().split("\n")


def blocks(lines):
    """name -> (first line of entries, line of the closing brace)."""
    out = {}
    start = lines.index("var en = {")
    out["en"] = (start + 1, lines.index("}", start))
    cat = lines.index("var catalogs = {")
    end = lines.index("}", cat)
    i = cat + 1
    while i < end:
        m = re.match(r'^    "([A-Za-z-]+)": \{$', lines[i])
        if m:
            j = i + 1
            while lines[j] not in ("    },", "    }"):
                j += 1
            out[m.group(1)] = (i + 1, j)
            i = j
        i += 1
    return out, end


def entries(lines, span):
    d = {}
    for line in lines[span[0]:span[1]]:
        m = ENTRY.match(line)
        if m:
            d[m.group(1)] = json.loads(m.group(2))
    return d


def render(key, value, indent):
    return '%s"%s": %s' % (indent, key, json.dumps(value, ensure_ascii=False))


def add(lines, span, new, indent):
    """Insert entries before the closing brace of a block."""
    last = span[1] - 1
    while last >= span[0] and not ENTRY.match(lines[last]):
        last -= 1
    if last >= span[0] and not lines[last].rstrip().endswith(","):
        lines[last] = lines[last].rstrip() + ","
    text = [render(k, v, indent) + "," for k, v in new.items()]
    text[-1] = text[-1][:-1]
    lines[span[1]:span[1]] = text


def cmd_check():
    lines = load()
    spans, _ = blocks(lines)
    en = entries(lines, spans["en"])
    bad = 0
    for lang, span in spans.items():
        if lang == "en":
            continue
        d = entries(lines, span)
        missing = [k for k in en if k not in d]
        unknown = [k for k in d if k not in en]
        wrong = [k for k in d if k in en and
                 sorted(PLACEHOLDER.findall(d[k])) != sorted(PLACEHOLDER.findall(en[k]))]
        if missing or unknown or wrong:
            bad += 1
            print("%-8s missing %d, unknown %d, placeholders %s"
                  % (lang, len(missing), len(unknown), wrong or "ok"))
    print("%d keys, %d languages, %d with remarks" % (len(en), len(spans) - 1, bad))
    return 0


def cmd_missing(directory, langs):
    lines = load()
    spans, _ = blocks(lines)
    en = entries(lines, spans["en"])
    os.makedirs(directory, exist_ok=True)
    for lang in langs or [l for l in spans if l != "en"]:
        have = entries(lines, spans[lang]) if lang in spans else {}
        todo = {k: v for k, v in en.items() if k not in have}
        with open(os.path.join(directory, lang + ".todo.json"), "w", encoding="utf-8") as f:
            json.dump(todo, f, ensure_ascii=False, indent=1)
        print(lang, len(todo))
    return 0


def cmd_merge(directory):
    lines = load()
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".json") or name.endswith(".todo.json"):
            continue
        lang = name[:-5]
        with open(os.path.join(directory, name), encoding="utf-8") as f:
            data = json.load(f)
        spans, end = blocks(lines)
        en = entries(lines, spans["en"])
        if lang not in spans and lang != "en":
            # new catalogue at the end of "catalogs"
            prev = end - 1
            if lines[prev] == "    }":
                lines[prev] = "    },"
            lines[end:end] = ['    "%s": {' % lang, "    }"]
            spans, end = blocks(lines)
        have = entries(lines, spans[lang])
        new, skipped = {}, 0
        for k, v in data.items():
            if lang != "en" and k not in en:
                skipped += 1
                continue
            if k in have or not isinstance(v, str) or v == "":
                continue
            if lang != "en" and sorted(PLACEHOLDER.findall(v)) != sorted(PLACEHOLDER.findall(en[k])):
                print("%s: placeholders differ in %s - left out" % (lang, k))
                continue
            new[k] = v
        if new:
            add(lines, spans[lang], new, "    " if lang == "en" else "        ")
        print("%-8s +%d (unknown keys ignored: %d)" % (lang, len(new), skipped))
    with open(FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["check"]:
        sys.exit(cmd_check())
    if a[:1] == ["missing"] and len(a) >= 2:
        sys.exit(cmd_missing(a[1], a[2:]))
    if a[:1] == ["merge"] and len(a) == 2:
        sys.exit(cmd_merge(a[1]))
    print(__doc__)
    sys.exit(2)
