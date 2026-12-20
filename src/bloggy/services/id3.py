"""Write ID3v2.3 tags so a downloaded narration MP3 is a ready podcast episode.

Players, podcast hosts and phones read the title, author, show, description, link and cover
art from these tags. Only the frames Bloggy fills are written; any ID3v2 tag already at the
start of the file is replaced.
"""

from __future__ import annotations

import struct


def _syncsafe(size: int) -> bytes:
    return bytes(
        [(size >> 21) & 0x7F, (size >> 14) & 0x7F, (size >> 7) & 0x7F, size & 0x7F]
    )


def _frame(frame_id: str, body: bytes) -> bytes:
    # ID3v2.3 frame sizes are plain 32-bit big-endian integers (not syncsafe).
    return frame_id.encode("ascii") + struct.pack(">I", len(body)) + b"\x00\x00" + body


def _text(value: str) -> bytes:
    # Encoding 1: UTF-16 with a byte-order mark, which every ID3v2.3 reader understands.
    return b"\x01" + value.encode("utf-16")


def _strip_existing(data: bytes) -> bytes:
    if (
        len(data) >= 10
        and data[:3] == b"ID3"
        and data[3] in (2, 3, 4)
        and all(byte < 0x80 for byte in data[6:10])
    ):
        size = (data[6] << 21) | (data[7] << 14) | (data[8] << 7) | data[9]
        footer = 10 if data[5] & 0x10 else 0
        return data[10 + size + footer :]
    return data


def tag_mp3(
    data: bytes,
    *,
    title: str,
    artist: str = "",
    album: str = "",
    comment: str = "",
    url: str = "",
    year: str = "",
    cover: bytes | None = None,
    cover_mime: str = "image/png",
) -> bytes:
    """Return ``data`` with an ID3v2.3 tag carrying the given fields in front of it."""
    frames: list[bytes] = []
    if title:
        frames.append(_frame("TIT2", _text(title)))
    if artist:
        frames.append(_frame("TPE1", _text(artist)))
    if album:
        frames.append(_frame("TALB", _text(album)))
    if year:
        frames.append(_frame("TYER", _text(year)))
    frames.append(_frame("TCON", _text("Podcast")))
    if comment:
        # Encoding, language, empty description (terminated), then the text.
        empty_description = "".encode("utf-16") + b"\x00\x00"
        frames.append(
            _frame("COMM", b"\x01eng" + empty_description + comment.encode("utf-16"))
        )
    if url:
        frames.append(_frame("WOAS", url.encode("latin-1", "replace")))
    if cover:
        # Encoding, MIME type, picture type 3 (front cover), empty description, image.
        frames.append(
            _frame("APIC", b"\x00" + cover_mime.encode("ascii") + b"\x00\x03\x00" + cover)
        )
    body = b"".join(frames)
    header = b"ID3\x03\x00\x00" + _syncsafe(len(body))
    return header + body + _strip_existing(data)
