from __future__ import annotations

import math
import random
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from lib import prompb  # noqa: E402


class VarintTests(unittest.TestCase):
    def test_roundtrip_values(self) -> None:
        for value in (0, 1, 127, 128, 300, 16384, 2**32, 2**63 - 1):
            encoded = prompb.encode_varint(value)
            decoded, offset = prompb.decode_varint(encoded, 0)
            self.assertEqual(decoded, value)
            self.assertEqual(offset, len(encoded))

    def test_negative_uses_64_bit_complement(self) -> None:
        encoded = prompb.encode_varint(-1)
        decoded, _ = prompb.decode_varint(encoded, 0)
        self.assertEqual(decoded, (1 << 64) - 1)


class SnappyTests(unittest.TestCase):
    def test_known_literal_block(self) -> None:
        self.assertEqual(prompb.snappy_compress(b"hello"), b"\x05\x10hello")

    def test_roundtrip_varied_lengths(self) -> None:
        rng = random.Random(7)
        payloads = [b"", b"a", b"abcabcabc", b"x" * 1000, bytes(rng.randrange(256) for _ in range(70000))]
        for payload in payloads:
            compressed = prompb.snappy_compress(payload)
            self.assertEqual(prompb.snappy_decompress(compressed), payload)

    def test_decompress_backreference_copy(self) -> None:
        # Uncompressed length 9, literal "abc", then copy-1 of length 6 at offset 3.
        compressed = b"\x09\x08abc\x09\x03"
        self.assertEqual(prompb.snappy_decompress(compressed), b"abcabcabc")

    def test_decompress_rejects_wrong_length(self) -> None:
        with self.assertRaises(ValueError):
            prompb.snappy_decompress(b"\x06\x10hello")


class ProtobufTests(unittest.TestCase):
    def test_write_request_contains_labels_and_samples(self) -> None:
        series = [
            ({"__name__": "demo_total", "service": "api"}, [(1797718500123, 1.5), (1797718501123, 2.5)]),
            ({"__name__": "demo_gauge"}, [(1797718500123, 3.25)]),
        ]
        raw = prompb.encode_write_request(series)
        outer = prompb._decode_fields(raw)
        self.assertEqual([field for field, _, _ in outer], [1, 1])
        first_payload = outer[0][2]
        self.assertIsInstance(first_payload, bytes)
        first_fields = prompb._decode_fields(first_payload)
        self.assertEqual([field for field, _, _ in first_fields], [1, 1, 2, 2])
        labels = dict(prompb._decode_label(value) for field, _, value in first_fields if field == 1)
        self.assertEqual(labels, {"__name__": "demo_total", "service": "api"})
        samples = [prompb._decode_sample(value) for field, _, value in first_fields if field == 2]
        self.assertEqual([(s.timestamp_ms, s.value) for s in samples], [(1797718500123, 1.5), (1797718501123, 2.5)])

    def test_read_request_fields(self) -> None:
        raw = prompb.encode_read_request([("__name__", "demo_total"), ("service", "api", 2)], 1000, 2000)
        outer = prompb._decode_fields(raw)
        self.assertEqual(len(outer), 1)
        self.assertEqual(outer[0][0], 1)
        query_fields = prompb._decode_fields(outer[0][2])  # type: ignore[arg-type]
        self.assertEqual([field for field, _, _ in query_fields], [1, 2, 3, 3])
        self.assertEqual(query_fields[0][2], 1000)
        self.assertEqual(query_fields[1][2], 2000)
        matcher0 = prompb._decode_fields(query_fields[2][2])  # type: ignore[arg-type]
        matcher1 = prompb._decode_fields(query_fields[3][2])  # type: ignore[arg-type]
        self.assertEqual([value for _, _, value in matcher0], [0, b"__name__", b"demo_total"])
        self.assertEqual([value for _, _, value in matcher1], [2, b"service", b"api"])

    def test_decode_read_response(self) -> None:
        label1 = prompb._string_field(1, "__name__") + prompb._string_field(2, "demo_total")
        label2 = prompb._string_field(1, "service") + prompb._string_field(2, "api")
        sample1 = prompb._double_field(1, 1.5) + prompb._varint_field(2, 1797718500123)
        sample2 = prompb._double_field(1, 2.5) + prompb._varint_field(2, 1797718501123)
        ts = (
            prompb._bytes_field(1, label1)
            + prompb._bytes_field(1, label2)
            + prompb._bytes_field(2, sample1)
            + prompb._bytes_field(2, sample2)
        )
        query_result = prompb._bytes_field(1, ts)
        response = prompb._bytes_field(1, query_result)
        decoded = prompb.decode_read_response(response)
        self.assertEqual(len(decoded), 1)
        self.assertEqual(decoded[0].labels, {"__name__": "demo_total", "service": "api"})
        self.assertEqual([(s.timestamp_ms, s.value) for s in decoded[0].samples], [(1797718500123, 1.5), (1797718501123, 2.5)])


if __name__ == "__main__":
    unittest.main()
