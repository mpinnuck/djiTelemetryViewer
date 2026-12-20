"""
mp4_track_reader.py  –  Locates the samples of one data track in an MP4 file.

Only the MP4 index (the 'moov' box) is read; video data is never touched, so
a multi-gigabyte clip costs a few small reads.
"""

import os
import struct
from typing import BinaryIO, List, Optional, Tuple


class TrackNotFoundError(ValueError):
    """The file has no track of the requested type."""


class Mp4TrackReader:
    """Reads the sample table of the track with the given four-character tag.

    After construction:
      samples : list of (file offset, size) in frame order
      fps     : average samples per second (0.0 if unknown)
    """

    def __init__(self, file: BinaryIO, tag: bytes):
        self._file = file
        self._tag = tag
        self.samples: List[Tuple[int, int]] = []
        self.fps = 0.0
        self._load()

    # ------------------------------------------------------------------
    def _load(self):
        size = os.fstat(self._file.fileno()).st_size
        moov = self._find(0, size, b'moov')
        if not moov:
            raise ValueError('This is not a complete MP4 file '
                             '(the recording may have been cut short).')
        for kind, start, end in self._boxes(*moov):
            if kind != b'trak':
                continue
            stbl = self._find(start, end, b'mdia', b'minf', b'stbl')
            stsd = self._payload(stbl, b'stsd') if stbl else None
            if stsd is None or stsd[12:16] != self._tag:
                continue
            self.samples = self._sample_list(stbl)
            self.fps = self._average_fps(start, end)
            return
        raise TrackNotFoundError('No DJI telemetry track in this file. Only original '
                                 'camera files carry it; editing or re-encoding removes it.')

    def _boxes(self, start: int, end: int):
        """Yield (type, payload start, payload end) for each box in a range."""
        pos = start
        while pos + 8 <= end:
            self._file.seek(pos)
            head = self._file.read(16)
            if len(head) < 8:
                return
            size, kind = struct.unpack('>I4s', head[:8])
            header = 8
            if size == 1 and len(head) == 16:
                size, header = struct.unpack('>Q', head[8:16])[0], 16
            elif size == 0:
                size = end - pos
            if size < header:
                return
            yield kind, pos + header, min(pos + size, end)
            pos += size

    def _find(self, start: int, end: int, *path: bytes) -> Optional[Tuple[int, int]]:
        for wanted in path:
            for kind, a, b in self._boxes(start, end):
                if kind == wanted:
                    start, end = a, b
                    break
            else:
                return None
        return start, end

    def _payload(self, parent: Tuple[int, int], name: bytes) -> Optional[bytes]:
        found = self._find(*parent, name)
        if not found:
            return None
        self._file.seek(found[0])
        return self._file.read(found[1] - found[0])

    def _sample_list(self, stbl: Tuple[int, int]) -> List[Tuple[int, int]]:
        stsz = self._payload(stbl, b'stsz')
        fixed, count = struct.unpack('>II', stsz[4:12])
        sizes = [fixed] * count if fixed else struct.unpack(f'>{count}I', stsz[12:12 + 4 * count])

        table, code = self._payload(stbl, b'co64'), 'Q'
        if table is None:
            table, code = self._payload(stbl, b'stco'), 'I'
        chunks = struct.unpack('>I', table[4:8])[0]
        width = struct.calcsize('>' + code)
        offsets = struct.unpack(f'>{chunks}{code}', table[8:8 + chunks * width])

        stsc = self._payload(stbl, b'stsc')
        runs = [struct.unpack('>III', stsc[8 + 12 * i:20 + 12 * i])
                for i in range(struct.unpack('>I', stsc[4:8])[0])]

        result: List[Tuple[int, int]] = []
        for r, (first, per_chunk, _) in enumerate(runs):
            stop = runs[r + 1][0] - 1 if r + 1 < len(runs) else chunks
            for chunk in range(first - 1, stop):
                pos = offsets[chunk]
                for _ in range(per_chunk):
                    if len(result) >= count:
                        return result
                    size = sizes[len(result)]
                    result.append((pos, size))
                    pos += size
        return result

    def _average_fps(self, start: int, end: int) -> float:
        mdhd = self._find(start, end, b'mdia', b'mdhd')
        if not mdhd:
            return 0.0
        self._file.seek(mdhd[0])
        data = self._file.read(mdhd[1] - mdhd[0])
        if data[0] == 1:
            timescale, duration = struct.unpack('>IQ', data[20:32])
        else:
            timescale, duration = struct.unpack('>II', data[12:20])
        return len(self.samples) * timescale / duration if duration else 0.0
