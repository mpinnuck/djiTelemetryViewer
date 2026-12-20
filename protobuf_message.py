"""
protobuf_message.py  –  Minimal reader for the protobuf wire format.

DJI's telemetry is protobuf encoded and the schema is not published, so
fields are addressed by number. Zero values are omitted by the encoder, which
is why number() takes a default.
"""

import struct
from typing import Tuple


class ProtobufMessage:
    """One decoded message level; the first value wins for repeated fields."""

    def __init__(self, data: bytes = b''):
        self._fields = {}
        pos = 0
        while pos < len(data):
            key, pos = self._varint(data, pos)
            wire = key & 7
            if wire == 0:
                value, pos = self._varint(data, pos)
                if value >> 63:                 # negative int64
                    value -= 1 << 64
            elif wire == 1:
                value = struct.unpack_from('<d', data, pos)[0]
                pos += 8
            elif wire == 2:
                size, pos = self._varint(data, pos)
                value = data[pos:pos + size]
                pos += size
            elif wire == 5:
                value = struct.unpack_from('<f', data, pos)[0]
                pos += 4
            else:
                raise ValueError('Unrecognised telemetry format.')
            self._fields.setdefault(key >> 3, value)

    @staticmethod
    def _varint(data: bytes, pos: int) -> Tuple[int, int]:
        result = shift = 0
        while True:
            byte = data[pos]
            pos += 1
            result |= (byte & 0x7F) << shift
            if byte < 0x80:
                return result, pos
            shift += 7
            if shift > 63:
                raise ValueError('Unrecognised telemetry format.')

    @classmethod
    def packed_varints(cls, data: bytes) -> list:
        values, pos = [], 0
        while pos < len(data):
            value, pos = cls._varint(data, pos)
            values.append(value)
        return values

    def has(self, field: int) -> bool:
        return field in self._fields

    def number(self, field: int, default=0):
        value = self._fields.get(field, default)
        return default if isinstance(value, bytes) else value

    def raw(self, field: int) -> bytes:
        value = self._fields.get(field, b'')
        return value if isinstance(value, bytes) else b''

    def message(self, *path: int) -> 'ProtobufMessage':
        """Nested message; an empty one if any step is missing."""
        node = self
        for field in path:
            node = ProtobufMessage(node.raw(field))
        return node
