"""New sounds: a sound bank of Ogg Vorbis samples, and the SoundBank and Sound files.

A SoundBank file lists its samples; each sample is a file beside it,
SoundBank\\<bank's name>\\0000<extension>, the extension by the sample's compression
(SoundBankDefinition.cpp arSoundCompressionExtensions). The game's own banks are FMOD sample
banks (.fsb: ADPCM on the Switch, ATRAC9 on the PS4); a sample compressed as plain Vorbis
(SOUNDCOMPRESSION_VORBIS) is an ordinary Ogg Vorbis file, 0000.ogg, which NSD3Recomp's sound
host plays on every build (src/audio/fmod_host.cpp decodes Ogg Vorbis whatever the bank's
platform). The Loose Files mod finds the sample files by that path.

A Sound file plays one of its permutations, each naming a bank and a sample (by the sample's
hash), with a volume and pitch range; its falloff and priority are the Sound's own.

encode() turns a WAV, FLAC, MP3 or Ogg file into Ogg Vorbis with FFmpeg (libvorbis when the
FFmpeg has it; else FFmpeg's own Vorbis encoder, which writes stereo only). Blender writes
Ogg Vorbis itself (blender_body.export_scene, through aud), so the add-on needs no FFmpeg.
"""
import json
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

VORBIS = 3                 # SOUNDCOMPRESSION_VORBIS: <index>.ogg beside the bank
QUALITY = 75               # the game's own samples' compression quality field
FORMATS = {(1, 11025): 6, (1, 22050): 7, (1, 44100): 8,      # SoundFormat, 16-bit
           (2, 11025): 9, (2, 22050): 10, (2, 44100): 11}
RATE = 44100


class SoundError(ValueError):
    pass


def comp_and_format(channels, rate, compression=VORBIS, quality=QUALITY):
    """SoundSample.tCompAndFormatUnion: verified VO (bit 0), temporary VO (1), compression
    (2-11), quality (12-21), format (22-31)."""
    fmt = FORMATS.get((channels, rate))
    if fmt is None:
        raise SoundError(f"{channels} channel(s) at {rate} Hz: the game's sample formats are "
                         "mono or stereo at 11025, 22050 or 44100 Hz")
    return (compression << 2) | (quality << 12) | (fmt << 22)


def ogg_info(data):
    """(channels, rate, frames) of an Ogg Vorbis file, from its identification header and its
    last page's granule position."""
    if data[:4] != b"OggS":
        raise SoundError("not an Ogg file")
    at = data.find(b"\x01vorbis")
    if at < 0:
        raise SoundError("an Ogg file, but not Vorbis")
    channels = data[at + 11]
    rate = struct.unpack_from("<I", data, at + 12)[0]
    last = data.rfind(b"OggS")
    frames = struct.unpack_from("<q", data, last + 6)[0]
    if not 1 <= channels <= 2 or frames <= 0:
        raise SoundError("a sound is mono or stereo, and not empty")
    return channels, rate, frames


def ffmpeg_has_libvorbis(ffmpeg="ffmpeg"):
    try:
        out = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True,
                             timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return "libvorbis" in out


def encode(path, ffmpeg="ffmpeg", channels=None):
    """An audio file as Ogg Vorbis bytes at 44100 Hz. An Ogg Vorbis file at a rate the game
    has is taken as it is."""
    path = Path(path)
    data = path.read_bytes()
    if data[:4] == b"OggS":
        ch, rate, _ = ogg_info(data)
        if (ch, rate) in FORMATS:
            return data
    lib = ffmpeg_has_libvorbis(ffmpeg)
    if lib is None:
        raise SoundError("FFmpeg is needed to turn this file into Ogg Vorbis (or bring an .ogg)")
    if channels is None:
        channels = 1 if lib and _channels(path, ffmpeg) == 1 else 2
    if not lib:
        channels = 2       # FFmpeg's own Vorbis encoder writes stereo only
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "sound.ogg"
        codec = ["-c:a", "libvorbis", "-q:a", "5"] if lib else ["-c:a", "vorbis", "-strict", "-2"]
        run = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(path),
                              "-vn", "-ac", str(channels), "-ar", str(RATE), *codec, str(out)],
                             capture_output=True, text=True, timeout=300)
        if run.returncode or not out.is_file():
            raise SoundError(f"FFmpeg could not convert {path.name}: {run.stderr.strip()[-300:]}")
        return out.read_bytes()


def _channels(path, ffmpeg):
    probe = shutil.which("ffprobe") or str(Path(ffmpeg).with_name("ffprobe"))
    try:
        out = subprocess.run([probe, "-v", "error", "-select_streams", "a:0", "-show_entries",
                              "stream=channels", "-of", "json", str(path)],
                             capture_output=True, text=True, timeout=60).stdout
        return int(json.loads(out)["streams"][0]["channels"])
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError):
        return 2


def sample_hash(name):
    """A sample's hash, as a Sound's permutation names it: the game's string hash of its name."""
    h = 0
    for c in name.lower().encode("utf-8"):
        h = (h * 33 + (c - 256 if c > 127 else c)) & 0xFFFFFFFF
    return h - (1 << 32) if h >= 1 << 31 else h


def bank_doc(stock_bank, samples):
    """A SoundBank tree from a stock one's (its header), listing `samples`:
    [(hash, ogg bytes)]."""
    doc = {"header": stock_bank["header"], "root": stock_bank["root"], "data": dict(stock_bank["data"])}
    doc.pop("_layout", None)
    doc["data"].pop("_pad", None)      # the stock file's padding bytes: a new bank's are zero
    rows = []
    for h, ogg in samples:
        ch, rate, frames = ogg_info(ogg)
        rows.append({"dwHash": h, "tCompAndFormatUnion": comp_and_format(ch, rate),
                     "dwDecompressedSize": frames * ch * 2, "dwSampleSize": len(ogg)})
    doc["data"]["ptSoundSamples"] = rows
    if "nSoundSampleCount" in doc["data"]:
        doc["data"]["nSoundSampleCount"] = len(rows)
    return doc


def sound_doc(stock_sound, bank, h, volume_db=None, pitch_delta=None):
    """A Sound tree from a stock one's (falloff, priority, its first permutation's ranges),
    playing sample `h` of bank `bank`."""
    import copy
    doc = copy.deepcopy(stock_sound)
    doc.pop("_layout", None)
    data = doc["data"]
    perms = data.get("ptPermutations") or []
    if not perms:
        raise SoundError("the stock sound has no permutation to start from")
    p = dict(perms[0], snoSoundBank=bank, dwSampleHash=h, dwWeight=100)
    if volume_db is not None:
        p["flVolumeDBMin"], p["flVolumeDBDelta"] = float(volume_db), 0.0
    if pitch_delta is not None:
        p["flPitchSemitonesMin"], p["flPitchSemitonesDelta"] = -float(pitch_delta) / 2, float(pitch_delta)
    data["ptPermutations"] = [p]
    for k in ("nPermutationCount", "nPermutations"):
        if k in data:
            data[k] = 1
    return doc


def sample_path(bank_name, index=0):
    """Where a bank's sample goes in an overlay: SoundBank/<bank>/<index>.ogg."""
    return f"SoundBank/{bank_name}/{index:04d}.ogg"
