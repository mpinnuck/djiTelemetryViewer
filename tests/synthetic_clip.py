"""
synthetic_clip.py  –  Builds small MP4 files with a DJI-style telemetry track,
so the tests need no real footage.
"""

import math
import struct


def _varint(n):
    n &= (1 << 64) - 1
    out = b''
    while n > 127:
        out += bytes([n & 127 | 128])
        n >>= 7
    return out + bytes([n])


def integer(field, value):
    return _varint(field << 3) + _varint(value) if value else b''


def single(field, value):
    return _varint(field << 3 | 5) + struct.pack('<f', value) if value else b''


def double(field, value):
    return _varint(field << 3 | 1) + struct.pack('<d', value)


def message(field, body):
    return _varint(field << 3 | 2) + _varint(len(body)) + body


def ratio(field, num, den):
    return message(field, message(1, _varint(num) + _varint(den)))


def sample(index, fps=60000 / 1001, lat=None, lon=None, rel_alt=0.0, abs_alt=0.0,
           vel=(0.0, 0.0, 0.0), attitude=(0.0, 0.0, 0.0), gimbal=(0.0, 0.0)):
    """attitude = (pitch, roll, yaw), gimbal = (pitch, yaw), degrees."""
    ticks = 940_000_000 + round(index / fps * 1e6)
    position = b''
    if lat is not None:
        position = message(1, integer(1, 1) + double(2, math.radians(lat)) + double(3, math.radians(lon)))
    camera = (message(9, single(1, 730.0)) + ratio(10, 1, 667) + ratio(11, 18, 10)
              + message(32, integer(1, 6472)) + ratio(33, 8670, 1000))
    drone = (message(1, integer(6, ticks))
             + message(2, single(1, vel[0]) + single(2, vel[1]) + single(3, vel[2]))
             + message(3, b''.join(integer(i + 1, round(a * 10)) for i, a in enumerate(attitude)))
             + message(4, position + integer(2, round(abs_alt * 1000)))
             + message(5, single(1, rel_alt * 1000)))
    view = message(3, integer(1, round(gimbal[0] * 10)) + integer(3, round(gimbal[1] * 10)))
    return message(3, message(1, integer(1, index + 1) + integer(2, ticks))
                   + message(2, camera) + message(3, drone) + message(4, view))


def _box(kind, body):
    return struct.pack('>I4s', len(body) + 8, kind) + body


def write_clip(path, samples, tag=b'djmd', per_chunk=7, use_co64=True):
    ftyp = _box(b'ftyp', b'isom' + bytes(4))
    data, offsets, base = b'', [], len(ftyp) + 16
    for i in range(0, len(samples), per_chunk):
        data += b'video' * 9                        # other tracks sit between chunks
        offsets.append(base + len(data))
        data += b''.join(samples[i:i + per_chunk])
    n, chunks, tail = len(samples), len(offsets), len(samples) % per_chunk
    runs = [(1, per_chunk, 1)] + ([(chunks, tail, 1)] if tail and chunks > 1 else [])
    stbl = (_box(b'stsd', struct.pack('>II', 0, 1) + _box(tag, bytes(8)))
            + _box(b'stsz', struct.pack(f'>III{n}I', 0, 0, n, *map(len, samples)))
            + _box(b'stsc', struct.pack('>II', 0, len(runs)) + b''.join(struct.pack('>III', *r) for r in runs))
            + _box(b'co64' if use_co64 else b'stco',
                   struct.pack(f'>II{chunks}{"Q" if use_co64 else "I"}', 0, chunks, *offsets)))
    mdhd = _box(b'mdhd', struct.pack('>IIIIII', 0, 0, 0, 60000, n * 1001, 0))

    def track(table, header=b''):
        return _box(b'trak', _box(b'mdia', header + _box(b'minf', _box(b'stbl', table))))

    video = track(_box(b'stsd', struct.pack('>II', 0, 1) + _box(b'hvc1', b'')))
    with open(path, 'wb') as file:
        file.write(ftyp + struct.pack('>I4sQ', 1, b'mdat', len(data) + 16) + data
                   + _box(b'moov', video + track(stbl, mdhd)))
