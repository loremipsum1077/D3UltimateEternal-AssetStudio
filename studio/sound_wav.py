"""Sound to WAV, from a PS4 or a Switch copy.

The game's sounds are FMOD sample banks (FSB5) beside each SoundBank file,
SoundBank\\<bank>\\0000.fsb and on, and its music plain Ogg Vorbis files (0000.ogg). Each
sample of a bank becomes one 16-bit WAV:

  PS4     ATRAC9 (codec 13), decoded by FFmpeg as NSD3Recomp's setup does
          (tools/ps4/ps4pack.py at9_decode_many; the game itself uses libatrac9)
  Switch  FMOD ADPCM (codec 16), decoded here as NSD3Recomp's sound host does
          (src/audio/fmod_host.cpp DecodeBankAdpcm)
          Vorbis (codec 15): FMOD keeps each bank's Vorbis setup packet in the game's
          program, not the bank; it is read from the copy's exefs/main (as NSD3Recomp's
          tools/extract_vorbis_setups.py does), the stream rebuilt as Ogg and decoded by FFmpeg
  music   Ogg Vorbis, decoded by FFmpeg

Nothing is cached: every sound is read from the player's archives when asked for.
"""
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

import numpy as np

import recomp_tools

recomp_tools.use("ps4")
import ps4pack  # noqa: E402

FSB_VORBIS, FSB_FADPCM, FSB_AT9, FSB_PCM16 = 15, 16, 13, 2


class SoundError(ValueError):
    pass


def wav(pcm, channels, rate):
    """16-bit little-endian PCM -> a WAV file."""
    return (b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, channels, rate, rate * channels * 2, channels * 2, 16)
            + b"data" + struct.pack("<I", len(pcm)) + pcm)


def sample_names(bank, count):
    """The sample names an FSB5 bank keeps, or None."""
    names = bank["names"]
    if len(names) < 4 * count:
        return None
    out = []
    for i in range(count):
        at = struct.unpack_from("<I", names, 4 * i)[0]
        end = names.find(b"\0", at)
        out.append(names[at:end if end >= 0 else len(names)].decode("latin1"))
    return out


# --- FMOD ADPCM -------------------------------------------------------------------------

_PREDICT = np.array([[0, 0], [60, 0], [122, 60], [115, 52], [98, 55], [0, 0], [0, 0]], np.int64)


def fadpcm(data, channels, frames):
    """FMOD ADPCM: 140-byte blocks of 256 samples for one channel, the channels taking turns;
    each block a predictor choice and scale per run of 32 samples, the two samples before
    it, then 4 bits a sample."""
    blocks = len(data) // (140 * channels)
    total = blocks * 256
    if frames:
        total = min(total, frames)
    if not total:
        raise SoundError("no ADPCM blocks")
    out = np.zeros((blocks * 256, channels), np.int16)
    raw = np.frombuffer(data[:blocks * channels * 140], np.uint8).reshape(blocks, channels, 140)
    for c in range(channels):
        h1 = h2 = 0
        for b in range(blocks):
            p = raw[b, c].tobytes()
            choices, scales, h1, h2 = struct.unpack_from("<IIhh", p)
            nib = np.frombuffer(p[12:], np.uint8)
            nib = np.stack([nib & 15, nib >> 4], -1).reshape(8, 32).astype(np.int64)
            frame = b * 256
            for run in range(8):
                c1, c2 = _PREDICT[((choices >> (run * 4)) & 15) % 7]
                shift = 22 - ((scales >> (run * 4)) & 15)
                vals = ((nib[run] << 28).astype(np.uint32).view(np.int32).astype(np.int64)) >> shift
                for k in range(32):
                    v = (int(vals[k]) - h2 * int(c2) + h1 * int(c1)) >> 6
                    v = 32767 if v > 32767 else -32768 if v < -32768 else v
                    out[frame + run * 32 + k, c] = v
                    h2, h1 = h1, v
    return out[:total].tobytes()


# --- Vorbis -------------------------------------------------------------------------------

def vorbis_setups(exe):
    """{setup id: packet}: the Vorbis setup packets FMOD keeps in the game's program, read the
    way NSD3Recomp's tools/extract_vorbis_setups.py reads them."""
    recomp_tools.use()
    from extract_data import Program
    p = Program(Path(exe))
    start, data = p.data
    setups = {}
    for addr, (_, _, target) in sorted(p.rel.items()):
        if not (start <= addr < start + len(data) - 16) or p.read(target, 7) != b"\x05vorbis":
            continue
        size, ident = struct.unpack_from("<II", p.read(addr + 8, 8))
        if ident > 0xFFFF and 0 < size < 0x10000:
            setups.setdefault(ident, p.read(target, size))
    return setups


def _crc_table():
    t = []
    for i in range(256):
        r = i << 24
        for _ in range(8):
            r = ((r << 1) ^ 0x04C11DB7) if r & 0x80000000 else (r << 1)
        t.append(r & 0xFFFFFFFF)
    return t


_CRC = _crc_table()


def _page(packet_data, granule, serial, seq, first=False, last=False):
    segs = []
    n = len(packet_data)
    while n >= 255:
        segs.append(255)
        n -= 255
    segs.append(n)
    head = struct.pack("<4sBBqIII", b"OggS", 0, (2 if first else 0) | (4 if last else 0),
                       granule, serial, seq, 0) + bytes([len(segs)]) + bytes(segs)
    page = bytearray(head + packet_data)
    crc = 0
    for b in page:
        crc = ((crc << 8) ^ _CRC[((crc >> 24) ^ b) & 0xFF]) & 0xFFFFFFFF
    struct.pack_into("<I", page, 22, crc)
    return bytes(page)


def fsb_vorbis_ogg(data, channels, rate, frames, setup):
    """An FSB Vorbis sample (packets each behind a 16-bit size) -> an Ogg Vorbis stream."""
    ident = (b"\x01vorbis" + struct.pack("<IBIiii", 0, channels, rate, 0, 0, 0) + bytes([0xB8, 1]))
    vendor = b"D3 Asset Studio"
    comment = b"\x03vorbis" + struct.pack("<I", len(vendor)) + vendor + struct.pack("<I", 0) + b"\x01"
    out = [_page(ident, 0, 1, 0, first=True), _page(comment, 0, 1, 1), _page(setup, 0, 1, 2)]
    packets = []
    at = 0
    while at + 2 <= len(data):
        n = struct.unpack_from("<H", data, at)[0]
        at += 2
        if not n or at + n > len(data):
            break
        packets.append(data[at:at + n])
        at += n
    if not packets:
        raise SoundError("no Vorbis packets")
    for i, pk in enumerate(packets):
        last = i == len(packets) - 1
        out.append(_page(pk, frames if last else -1, 1, 3 + i, last=last))
    return b"".join(out)


def ffmpeg_pcm(data, fmt, ffmpeg):
    with tempfile.TemporaryDirectory(prefix="d3-sound-") as d:
        src = os.path.join(d, "in")
        with open(src, "wb") as f:
            f.write(data)
        r = subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-f", fmt, "-i", src, "-f", "s16le",
                            "-acodec", "pcm_s16le", "pipe:1"], capture_output=True)
    if r.returncode or not r.stdout:
        raise SoundError(f"FFmpeg could not decode it: {r.stderr.decode(errors='replace').strip()[:200]}")
    return r.stdout


def ogg_info(data):
    """(channels, rate) of an Ogg Vorbis file's identification header."""
    at = data.find(b"\x01vorbis")
    if at < 0:
        raise SoundError("not Ogg Vorbis")
    return data[at + 11], struct.unpack_from("<I", data, at + 12)[0]


class Decoder:
    def __init__(self, platform, ffmpeg=None, exe=None):
        self.platform = platform
        self.ffmpeg = ffmpeg or shutil.which("ffmpeg")
        self.exe = exe
        self._setups = None

    def setups(self):
        if self._setups is None:
            if not self.exe or not os.path.isfile(self.exe):
                raise SoundError("Vorbis banks need the game's program (exefs/main) for their setups")
            self._setups = vorbis_setups(self.exe)
        return self._setups

    def need_ffmpeg(self):
        if not self.ffmpeg:
            raise SoundError("FFmpeg is needed for this codec")
        return self.ffmpeg

    def file(self, path, data):
        """A bank or music file -> [(name, wav bytes)]."""
        if path.lower().endswith(".ogg"):
            ch, rate = ogg_info(data)
            return [("", wav(ffmpeg_pcm(data, "ogg", self.need_ffmpeg()), ch, rate))]
        if data[:4] != b"FSB5":
            raise SoundError("not an FMOD sample bank")
        bank = ps4pack.fsb_parse(data)
        names = sample_names(bank, len(bank["samples"])) or [str(i) for i in range(len(bank["samples"]))]
        codec = bank["codec"]
        out = []
        if codec == FSB_AT9:
            pcms = ps4pack.at9_decode_many(bank["samples"], self.need_ffmpeg())
            for name, s, pcm in zip(names, bank["samples"], pcms):
                if isinstance(pcm, Exception):
                    raise SoundError(f"ATRAC9: {pcm}")
                out.append((name, wav(pcm, s["channels"], s["rate"])))
            return out
        for name, s in zip(names, bank["samples"]):
            if codec == FSB_FADPCM:
                pcm = fadpcm(s["data"], s["channels"], s["frames"])
            elif codec == FSB_VORBIS:
                setup_id = struct.unpack_from("<I", dict(s["chunks"])[11])[0]
                setup = self.setups().get(setup_id)
                if setup is None:
                    raise SoundError(f"no Vorbis setup {setup_id:#x} in the program")
                ogg = fsb_vorbis_ogg(s["data"], s["channels"], s["rate"], s["frames"], setup)
                pcm = ffmpeg_pcm(ogg, "ogg", self.need_ffmpeg())
                pcm = pcm[:s["frames"] * 2 * s["channels"]] if s["frames"] else pcm
            elif codec == FSB_PCM16:
                pcm = s["data"]
            else:
                raise SoundError(f"FSB codec {codec} is not decoded yet")
            out.append((name, wav(pcm, s["channels"], s["rate"])))
        return out
