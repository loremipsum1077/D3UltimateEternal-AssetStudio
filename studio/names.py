"""Names in the game's string lists, in every language, without copying a whole list.

NSD3Recomp's Loose Files mod reads strings.txt from the overlay folder, one entry a line,

    <StringList SNO>\t<label>\t<text>

and finds those before the game's own string lists, whatever language the game runs in;
strings.<locale>.txt (strings.frFR.txt) holds one language's own and is found first. So a new
monster or item name is one line: it shows in every language the copy has, in the user's text,
unless the user gave that language its own.

Pure Python: no game data, no Blender.
"""
import re

LOCALE = re.compile(r"^[a-z]{2}[A-Z]{2}$")
DEFAULT = "strings.txt"


def escape(text):
    return str(text).replace("\\", "\\\\").replace("\t", "\\t").replace("\r", "").replace("\n", "\\n")


def unescape(text):
    out, i = [], 0
    while i < len(text):
        c = text[i]
        if c == "\\" and i + 1 < len(text):
            i += 1
            c = {"n": "\n", "t": "\t"}.get(text[i], text[i])
        out.append(c)
        i += 1
    return "".join(out)


def file_name(locale=None):
    if locale is None:
        return DEFAULT
    if not LOCALE.match(locale):
        raise ValueError(f"{locale!r} is not a language code like frFR")
    return f"strings.{locale}.txt"


def parse_translations(text):
    """{locale: text} from "frFR=Nom; deDE=Name" (or one per line). Raises ValueError."""
    out = {}
    for part in re.split(r"[;\n]", text or ""):
        if not part.strip():
            continue
        locale, eq, value = part.partition("=")
        locale, value = locale.strip(), value.strip()
        if not eq or not value:
            raise ValueError(f"{part.strip()!r}: write a language and its text, like frFR=Nom")
        file_name(locale)
        out[locale] = value
    return out


class Names:
    """Names gathered for one overlay: (string list, label) -> text, and each language's."""

    def __init__(self):
        self.default = {}       # (sno, label) -> text
        self.languages = {}     # locale -> {(sno, label): text}

    def add(self, stringlist, label, text, translations=None):
        if not label or "\t" in label or "\n" in label:
            raise ValueError(f"{label!r} is not a string-list label")
        if not str(text).strip():
            raise ValueError(f"{label}: the text is empty")
        key = (int(stringlist), label)
        self.default[key] = str(text)
        for locale, own in (translations or {}).items():
            file_name(locale)
            self.languages.setdefault(locale, {})[key] = str(own)

    def __bool__(self):
        return bool(self.default or self.languages)

    def files(self):
        """{file name: text} for the top of the overlay folder."""
        out = {}
        for locale, rows in [(None, self.default)] + sorted(self.languages.items()):
            if rows:
                out[file_name(locale)] = "".join(
                    f"{sno}\t{label}\t{escape(text)}\n" for (sno, label), text in sorted(rows.items()))
        return out

    def merge(self, other):
        for key, text in other.default.items():
            self.default[key] = text
        for locale, rows in other.languages.items():
            self.languages.setdefault(locale, {}).update(rows)


def read(text):
    """{(sno, label): text} from one strings file's text."""
    out = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t", 2)
        if len(parts) == 3 and parts[0].isdigit():
            out[(int(parts[0]), parts[1])] = unescape(parts[2])
    return out

