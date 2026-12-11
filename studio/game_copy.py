"""Find the player's copy of Diablo III and read its files in place.

A copy is the console release's archives (CPKs), read where they are; nothing is unpacked:

  PS4     a dumped game folder (CPKs/, sce_sys/, eboot.bin), the base game and its update side
          by side, or either kept as a .zar (read through NSD3Recomp's tools/ps4/zar.py)
  Switch  the game's romfs (CPKs/ and Update/CPKs/), with any language packs found beside it

The game reads its base archives, then applies every patch in Update/CPKs in natural order
(SNOFilesApplyAllHotfixInFolder; Patch2_6_10 comes after Patch2_6_9), each with its own list of
added files (Misc/Hotfixes/<patch>.toc). The newest copy of a file wins. Files of the player's
language are the language archives' "<path>|enUS" entries.

The archive reader is NSD3Recomp's (tools/port10/cpk.py); the studio keeps no copy of it.
"""
import os
import re
import struct
from pathlib import Path

import recomp_tools

recomp_tools.use("port10")
recomp_tools.use("ps4")
import cpk  # noqa: E402
import zar  # noqa: E402

# SNO groups: number -> (name, extension). The extensions are the game's (SNOFiles.cpp
# cgszSNOExtensions); the names are its group definitions' and its archives' folder names.
GROUPS = {
    1: ("Actor", ".acr"), 2: ("Adventure", ".adv"), 3: ("AIBehavior", ".aib"),
    4: ("AIState", ".ais"), 5: ("AmbientSound", ".ams"), 6: ("Anim", ".ani"),
    7: ("Anim2D", ".an2"), 8: ("AnimSet", ".ans"), 9: ("Appearance", ".app"),
    10: ("Hero", ".hro"), 11: ("Cloth", ".clt"), 12: ("Conversation", ".cnv"),
    13: ("ConversationList", ".cnl"), 14: ("EffectGroup", ".efg"), 15: ("Encounter", ".enc"),
    17: ("Explosion", ".xpl"), 18: ("FlagSet", ".flg"), 19: ("Font", ".fnt"),
    20: ("GameBalance", ".gam"), 21: ("Globals", ".glo"), 22: ("LevelArea", ".lvl"),
    23: ("Light", ".lit"), 24: ("MarkerSet", ".mrk"), 25: ("Monster", ".mon"),
    26: ("Observer", ".obs"), 27: ("Particle", ".prt"), 28: ("Physics", ".phy"),
    29: ("Power", ".pow"), 31: ("Quest", ".qst"), 32: ("Rope", ".rop"), 33: ("Scene", ".scn"),
    34: ("SceneGroup", ".scg"), 35: ("Script", ".scr"), 36: ("ShaderMap", ".shm"),
    37: ("Shaders", ".shd"), 38: ("Shakes", ".shk"), 39: ("SkillKit", ".skl"),
    40: ("Sound", ".snd"), 41: ("SoundBank", ".sbk"), 42: ("StringList", ".stl"),
    43: ("Surface", ".srf"), 44: ("Textures", ".tex"), 45: ("Trail", ".trl"), 46: ("UI", ".ui"),
    47: ("Weather", ".wth"), 48: ("Worlds", ".wrl"), 49: ("Recipe", ".rcp"),
    51: ("Condition", ".cnd"), 52: ("TreasureClass", ".trs"), 53: ("Account", ".acc"),
    54: ("Conductor", ".con"), 55: ("TimedEvent", ".tme"), 56: ("Act", ".act"),
    57: ("Material", ".mat"), 58: ("QuestRange", ".qsr"), 59: ("Lore", ".lor"),
    60: ("Reverb", ".rev"), 61: ("PhysMesh", ".phm"), 62: ("Music", ".mus"),
    63: ("Tutorial", ".tut"), 64: ("BossEncounter", ".bos"), 65: ("ControlScheme", ".ctr"),
    66: ("Accolade", ".aco"), 67: ("AnimTree", ".ant"), 68: ("Vibrations", ".vib"),
    69: ("DungeonFinder", ".dfn"),
}
GROUP_BY_NAME = {name.lower(): number for number, (name, _) in GROUPS.items()}

LOCALE_PREFIX = re.compile(r"^([a-z]{2}[A-Z]{2})_(.+)$")
TOC_GROUPS = 70


def alphanum_key(name):
    """The game's hotfix order (alphanum: runs of digits compare by value)."""
    return [(0, int(p)) if p.isdigit() else (1, p) for p in re.findall(r"\d+|\D+", name) if p]


def read_toc(data):
    """CoreTOC.dat or a patch's .toc -> [(group, sno, name)]: 70 counts, 70 offsets, 70 full
    counts and the highest SNO, then per group its (group, sno, name offset) entries and names
    (SNOTOC::ReadTOC)."""
    head = TOC_GROUPS * 12 + 4
    if len(data) < head:
        raise ValueError("table of contents too short")
    counts = struct.unpack_from("<70I", data, 0)
    offsets = struct.unpack_from("<70I", data, TOC_GROUPS * 4)
    rows = []
    for g in range(TOC_GROUPS):
        start = head + offsets[g]
        names = start + counts[g] * 12
        for i in range(counts[g]):
            group, sno, at = struct.unpack_from("<iiI", data, start + i * 12)
            end = data.index(b"\0", names + at)
            rows.append((group, sno, data[names + at:end].decode("latin1")))
    return rows


def _isdir(path):
    return zar.isdir(str(path))


def _exists(path):
    return zar.exists(str(path))


def _listdir(path):
    return sorted(zar.listdir(str(path))) if _isdir(path) else []


class Archive:
    """One CPK, opened on first use."""

    def __init__(self, path, kind, locale=None):
        self.path = str(path)
        self.label = os.path.basename(self.path)
        self.kind = kind          # base, language or patch
        self.locale = locale
        self._cpk = None

    @property
    def cpk(self):
        if self._cpk is None:
            self._cpk = cpk.CPK(self.path)
        return self._cpk

    def names(self):
        return self.cpk.names

    def read(self, index):
        return self.cpk.get(index)

    def size(self, index):
        return self.cpk.info(index)[1]

    def close(self):
        if self._cpk is not None:
            self._cpk.f.close()
            self._cpk = None


class Copy:
    """A player's copy: its platform and archives in the order the game applies them."""

    def __init__(self, platform, folders, archives, source):
        self.platform = platform
        self.folders = folders
        self.archives = archives
        self.source = source

    def close(self):
        for a in self.archives:
            a.close()

    def describe(self):
        return {"platform": self.platform, "source": str(self.source),
                "folders": [str(f) for f in self.folders],
                "archives": [{"label": a.label, "path": a.path, "kind": a.kind,
                              "locale": a.locale} for a in self.archives]}


def _ps4_markers(folder):
    return any(_exists(os.path.join(str(folder), m)) for m in ("sce_sys", "eboot.bin", "sce_module"))


def detect(path):
    """('ps4' | 'switch', [game folders]) for a path the player points at."""
    path = str(path)
    if zar.split(path) or path.lower().endswith(".zar"):
        return "ps4", _ps4_folders(path)
    if _isdir(os.path.join(path, "romfs", "CPKs")):
        path = os.path.join(path, "romfs")
    if _isdir(os.path.join(path, "CPKs")):
        if _ps4_markers(path):
            return "ps4", _ps4_folders(path)
        return "switch", [path]
    # A folder holding the PS4 base game and its update side by side, or .zar files.
    subs = [os.path.join(path, n) for n in _listdir(path)]
    games = [s for s in subs if _isdir(os.path.join(s, "CPKs"))]
    zars = [s for s in subs if s.lower().endswith(".zar")]
    if games and any(_ps4_markers(g) for g in games) or zars:
        return "ps4", _ps4_folders(path)
    for s in subs:
        if _isdir(os.path.join(s, "romfs", "CPKs")):
            return "switch", [os.path.join(s, "romfs")]
    raise ValueError(f"no Diablo III copy found in {path}: point at a PS4 game folder or .zar, "
                     "or at a Switch romfs")


def _ps4_folders(path):
    """The base game and its newest update. Where several updates sit beside the game (another
    region's, an older one), only the newest of the base game's own title is used."""
    from ps4pack import game_folders, read_sfo
    folders = game_folders([str(path)])
    if not folders:
        raise ValueError(f"no PS4 game folder with CPKs/ in {path}")
    sfo = {f: read_sfo(f) or {} for f in folders}
    bases = [f for f in folders if sfo[f].get("CATEGORY") == "gd"]
    updates = [f for f in folders if str(sfo[f].get("CATEGORY", "")).startswith("gp")]
    if len(bases) == 1 and len(updates) > 1:
        title = sfo[bases[0]].get("TITLE_ID")
        own = [u for u in updates if sfo[u].get("TITLE_ID") == title] or updates

        def version(u):
            return [int(x) for x in re.findall(r"\d+", str(sfo[u].get("APP_VER", "0")))]
        folders = [bases[0], max(own, key=version)]
    return folders


def open_copy(path, platform=None, locale="enUS"):
    """The Copy at `path`. `platform` overrides the detection."""
    found, folders = detect(path)
    platform = platform or found
    archives = []
    base = {}
    if platform == "switch":
        from ps4game import language_pack_folders
        sources = [p for f in folders for p in language_pack_folders(f)]
        sources += [os.path.join(f, "CPKs") for f in folders]
    else:
        sources = [os.path.join(f, "CPKs") for f in folders]  # the update's copy wins
    for folder in sources:
        for name in _listdir(folder):
            if name.lower().endswith(".cpk"):
                base[name] = os.path.join(folder, name)
    for name, p in sorted(base.items()):
        m = LOCALE_PREFIX.match(name[:-4])
        if m:
            if m.group(1) == locale:
                archives.append(Archive(p, "language", m.group(1)))
        else:
            archives.append(Archive(p, "base"))
    patches = {}
    for f in folders:
        folder = os.path.join(f, "Update", "CPKs")
        for name in _listdir(folder):
            if name.lower().endswith(".cpk"):
                patches[name] = os.path.join(folder, name)
    for name in sorted((n for n in patches if not LOCALE_PREFIX.match(n[:-4])),
                       key=lambda n: alphanum_key(n[:-4])):
        archives.append(Archive(patches[name], "patch"))
        twin = f"{locale}_{name}"
        if twin in patches:
            archives.append(Archive(patches[twin], "patch-language", locale))
    if not any(a.label == "CoreCommon.cpk" for a in archives):
        raise ValueError(f"{path}: no CoreCommon.cpk, the archive with the game's file list")
    return Copy(platform, folders, archives, path)


def languages(path, platform=None):
    """The languages the copy at `path` has (["deDE", "enUS", ...]): its language archives."""
    found, folders = detect(path)
    platform = platform or found
    sources = [os.path.join(f, "CPKs") for f in folders]
    sources += [os.path.join(f, "Update", "CPKs") for f in folders]
    if platform == "switch":
        from ps4game import language_pack_folders
        sources += [p for f in folders for p in language_pack_folders(f)]
    found = set()
    for folder in sources:
        for name in _listdir(folder):
            m = LOCALE_PREFIX.match(name[:-4]) if name.lower().endswith(".cpk") else None
            if m:
                found.add(m.group(1))
    return sorted(found)


def sno_path(group, name):
    folder, ext = GROUPS[group]
    return f"{folder}\\{name}{ext}"


def build_entries(copy, progress=None):
    """Every SNO of the copy: {(group, sno): entry} with the archive and file the game reads it
    from, plus the files of SNO folders the tables of contents do not list."""
    names = {}       # lower-case path -> (archive number, index), the last archive winning
    locale_names = {}
    for n, archive in enumerate(copy.archives):
        if progress:
            progress(f"reading {archive.label}")
        for i, name in enumerate(archive.names()):
            path, bar, loc = name.partition("|")
            key = path.lower()
            if bar:
                if loc == (archive.locale or copy_locale(copy)):
                    locale_names[key] = (n, i)
            else:
                names[key] = (n, i)
    toc = {}
    core = next(a for a in copy.archives if a.label == "CoreCommon.cpk")
    data = core.cpk.find("CoreTOC.dat")
    if data is None:
        raise ValueError("CoreCommon.cpk has no CoreTOC.dat")
    for group, sno, name in read_toc(data):
        toc[(group, sno)] = (name, "CoreTOC")
    for archive in copy.archives:
        if archive.kind != "patch":
            continue
        data = archive.cpk.find(f"Misc\\Hotfixes\\{archive.label[:-4]}.toc")
        if data:
            for group, sno, name in read_toc(data):
                toc[(group, sno)] = (name, archive.label)
    entries = {}
    for (group, sno), (name, listed) in toc.items():
        if group not in GROUPS:
            continue
        key = sno_path(group, name).lower()
        where = locale_names.get(key) or names.get(key)
        entry = {"group": group, "sno": sno, "name": name, "listed": listed}
        if where:
            n, i = where
            entry.update(archive=n, index=i, size=copy.archives[n].size(i),
                         localized=key in locale_names)
        entries[(group, sno)] = entry
    return entries


def copy_locale(copy):
    for a in copy.archives:
        if a.locale:
            return a.locale
    return "enUS"
