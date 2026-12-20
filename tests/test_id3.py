"""Downloaded narration MP3s carry ID3 tags, so they work as podcast episodes."""

from __future__ import annotations

import struct

from bloggy.services.id3 import tag_mp3

AUDIO = b"\xff\xfb\x90\x00" + b"\x00" * 64


def _frames(tagged: bytes) -> dict[str, bytes]:
    assert tagged[:5] == b"ID3\x03\x00"
    size = (tagged[6] << 21) | (tagged[7] << 14) | (tagged[8] << 7) | tagged[9]
    body, rest = tagged[10 : 10 + size], tagged[10 + size :]
    assert rest == AUDIO
    frames: dict[str, bytes] = {}
    pos = 0
    while pos < len(body):
        frame_id = body[pos : pos + 4].decode()
        (length,) = struct.unpack(">I", body[pos + 4 : pos + 8])
        frames[frame_id] = body[pos + 10 : pos + 10 + length]
        pos += 10 + length
    return frames


def test_tag_mp3_writes_episode_fields_and_cover() -> None:
    tagged = tag_mp3(
        AUDIO,
        title="Why p-values mislead",
        artist="Ada",
        album="ML Notes",
        comment="A short summary.",
        url="https://site.example/p-values",
        year="2026",
        cover=b"\x89PNGcover",
    )
    frames = _frames(tagged)
    assert frames["TIT2"] == b"\x01" + "Why p-values mislead".encode("utf-16")
    assert frames["TPE1"][1:].decode("utf-16") == "Ada"
    assert frames["TALB"][1:].decode("utf-16") == "ML Notes"
    assert frames["TYER"][1:].decode("utf-16") == "2026"
    assert frames["TCON"][1:].decode("utf-16") == "Podcast"
    assert frames["COMM"].startswith(b"\x01eng") and "A short summary.".encode("utf-16") in frames[
        "COMM"
    ]
    assert frames["WOAS"] == b"https://site.example/p-values"
    assert frames["APIC"] == b"\x00image/png\x00\x03\x00\x89PNGcover"


def test_tag_mp3_replaces_an_existing_tag_and_skips_empty_fields() -> None:
    once = tag_mp3(AUDIO, title="First")
    twice = tag_mp3(once, title="Second")
    frames = _frames(twice)
    assert frames["TIT2"][1:].decode("utf-16") == "Second"
    assert set(frames) == {"TIT2", "TCON"}
