from __future__ import annotations

import struct
import time
import urllib.request
from dataclasses import dataclass
from typing import Iterable, Sequence


def encode_varint(value: int) -> bytes:
    if value < 0:
        value &= (1 << 64) - 1
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def decode_varint(data: bytes, offset: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        byte = data[offset]
        offset += 1
        result |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return result, offset
        shift += 7


def snappy_compress(data: bytes) -> bytes:
    """Encode a valid Snappy block using literal chunks only (no backreferences)."""
    out = bytearray(encode_varint(len(data)))
    offset = 0
    while offset < len(data):
        chunk = data[offset : offset + 65536]
        length_minus_one = len(chunk) - 1
        if length_minus_one < 60:
            out.append(length_minus_one << 2)
        elif length_minus_one < (1 << 8):
            out.append(60 << 2)
            out.append(length_minus_one)
        elif length_minus_one < (1 << 16):
            out.append(61 << 2)
            out.extend(length_minus_one.to_bytes(2, "little"))
        elif length_minus_one < (1 << 24):
            out.append(62 << 2)
            out.extend(length_minus_one.to_bytes(3, "little"))
        else:
            out.append(63 << 2)
            out.extend(length_minus_one.to_bytes(4, "little"))
        out.extend(chunk)
        offset += len(chunk)
    return bytes(out)


def snappy_decompress(data: bytes) -> bytes:
    expected, offset = decode_varint(data, 0)
    out = bytearray()
    while offset < len(data):
        tag = data[offset]
        offset += 1
        kind = tag & 0x03
        if kind == 0:
            length = tag >> 2
            if length >= 60:
                extra = length - 59
                length = int.from_bytes(data[offset : offset + extra], "little") + 1
                offset += extra
            else:
                length += 1
            out.extend(data[offset : offset + length])
            offset += length
        elif kind == 1:
            length = ((tag >> 2) & 0x07) + 4
            copy_offset = ((tag & 0xE0) << 3) | data[offset]
            offset += 1
            for _ in range(length):
                out.append(out[-copy_offset])
        elif kind == 2:
            length = (tag >> 2) + 1
            copy_offset = int.from_bytes(data[offset : offset + 2], "little")
            offset += 2
            for _ in range(length):
                out.append(out[-copy_offset])
        else:
            length = (tag >> 2) + 1
            copy_offset = int.from_bytes(data[offset : offset + 4], "little")
            offset += 4
            for _ in range(length):
                out.append(out[-copy_offset])
    if len(out) != expected:
        raise ValueError(f"snappy length mismatch: expected {expected}, got {len(out)}")
    return bytes(out)


def _key(field_number: int, wire_type: int) -> bytes:
    return encode_varint((field_number << 3) | wire_type)


def _bytes_field(field_number: int, value: bytes) -> bytes:
    return _key(field_number, 2) + encode_varint(len(value)) + value


def _string_field(field_number: int, value: str) -> bytes:
    return _bytes_field(field_number, value.encode("utf-8"))


def _varint_field(field_number: int, value: int) -> bytes:
    return _key(field_number, 0) + encode_varint(value)


def _double_field(field_number: int, value: float) -> bytes:
    return _key(field_number, 1) + struct.pack("<d", float(value))


@dataclass
class Label:
    name: str
    value: str


@dataclass
class Sample:
    value: float
    timestamp_ms: int


@dataclass
class TimeSeries:
    labels: dict[str, str]
    samples: list[Sample]


def encode_time_series(labels: dict[str, str], samples: Sequence[tuple[int, float]]) -> bytes:
    payload = bytearray()
    for name in sorted(labels):
        label_msg = _string_field(1, name) + _string_field(2, labels[name])
        payload.extend(_bytes_field(1, label_msg))
    for timestamp_ms, value in samples:
        sample_msg = _double_field(1, float(value)) + _varint_field(2, int(timestamp_ms))
        payload.extend(_bytes_field(2, sample_msg))
    return bytes(payload)


def encode_write_request(series: Iterable[tuple[dict[str, str], Sequence[tuple[int, float]]]]) -> bytes:
    payload = bytearray()
    for labels, samples in series:
        payload.extend(_bytes_field(1, encode_time_series(labels, samples)))
    return bytes(payload)


def encode_label_matcher(name: str, value: str, matcher_type: int = 0) -> bytes:
    return _varint_field(1, matcher_type) + _string_field(2, name) + _string_field(3, value)


def encode_read_request(matchers: Sequence[tuple[str, str, int] | tuple[str, str]], start_ms: int, end_ms: int) -> bytes:
    query = bytearray()
    query.extend(_varint_field(1, int(start_ms)))
    query.extend(_varint_field(2, int(end_ms)))
    for matcher in matchers:
        if len(matcher) == 3:
            name, value, matcher_type = matcher  # type: ignore[misc]
        else:
            name, value = matcher  # type: ignore[misc]
            matcher_type = 0
        query.extend(_bytes_field(3, encode_label_matcher(str(name), str(value), int(matcher_type))))
    return _bytes_field(1, bytes(query))


def _decode_fields(data: bytes) -> list[tuple[int, int, bytes | int]]:
    fields: list[tuple[int, int, bytes | int]] = []
    offset = 0
    while offset < len(data):
        key, offset = decode_varint(data, offset)
        field_number = key >> 3
        wire_type = key & 0x07
        if wire_type == 0:
            value, offset = decode_varint(data, offset)
            fields.append((field_number, wire_type, value))
        elif wire_type == 1:
            fields.append((field_number, wire_type, data[offset : offset + 8]))
            offset += 8
        elif wire_type == 2:
            length, offset = decode_varint(data, offset)
            fields.append((field_number, wire_type, data[offset : offset + length]))
            offset += length
        elif wire_type == 5:
            fields.append((field_number, wire_type, data[offset : offset + 4]))
            offset += 4
        else:
            raise ValueError(f"unsupported protobuf wire type {wire_type}")
    return fields


def _decode_label(data: bytes) -> tuple[str, str]:
    name = value = ""
    for field_number, _, field_value in _decode_fields(data):
        if field_number == 1 and isinstance(field_value, bytes):
            name = field_value.decode("utf-8")
        elif field_number == 2 and isinstance(field_value, bytes):
            value = field_value.decode("utf-8")
    return name, value


def _decode_sample(data: bytes) -> Sample:
    value = 0.0
    timestamp_ms = 0
    for field_number, wire_type, field_value in _decode_fields(data):
        if field_number == 1 and wire_type == 1 and isinstance(field_value, bytes):
            value = struct.unpack("<d", field_value)[0]
        elif field_number == 2 and isinstance(field_value, int):
            timestamp_ms = field_value
    return Sample(value=value, timestamp_ms=timestamp_ms)


def _decode_time_series(data: bytes) -> TimeSeries:
    labels: dict[str, str] = {}
    samples: list[Sample] = []
    for field_number, wire_type, field_value in _decode_fields(data):
        if field_number == 1 and wire_type == 2 and isinstance(field_value, bytes):
            name, value = _decode_label(field_value)
            labels[name] = value
        elif field_number == 2 and wire_type == 2 and isinstance(field_value, bytes):
            samples.append(_decode_sample(field_value))
    return TimeSeries(labels=labels, samples=samples)


def decode_read_response(data: bytes) -> list[TimeSeries]:
    series: list[TimeSeries] = []
    for field_number, wire_type, field_value in _decode_fields(data):
        if field_number == 1 and wire_type == 2 and isinstance(field_value, bytes):
            for inner_number, inner_wire, inner_value in _decode_fields(field_value):
                if inner_number == 1 and inner_wire == 2 and isinstance(inner_value, bytes):
                    series.append(_decode_time_series(inner_value))
    return series


def remote_write(
    url: str,
    series: Sequence[tuple[dict[str, str], Sequence[tuple[int, float]]]],
    *,
    timeout: float = 15.0,
    headers: dict[str, str] | None = None,
) -> tuple[int, float, str]:
    raw = encode_write_request(series)
    body = snappy_compress(raw)
    req_headers = {
        "Content-Encoding": "snappy",
        "Content-Type": "application/x-protobuf",
        "X-Prometheus-Remote-Write-Version": "0.1.0",
        "User-Agent": "prometheus-clickhouse-verifier/1.0",
    }
    if headers:
        req_headers.update(headers)
    request = urllib.request.Request(url, data=body, headers=req_headers, method="POST")
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = response.status
            text = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        status = exc.code
        text = exc.read().decode("utf-8", "replace")
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    return status, elapsed_ms, text


def remote_read(
    url: str,
    matchers: Sequence[tuple[str, str, int] | tuple[str, str]],
    start_ms: int,
    end_ms: int,
    *,
    timeout: float = 15.0,
) -> tuple[int, list[TimeSeries], str]:
    raw = encode_read_request(matchers, start_ms, end_ms)
    body = snappy_compress(raw)
    req_headers = {
        "Content-Encoding": "snappy",
        "Accept-Encoding": "snappy",
        "Content-Type": "application/x-protobuf",
    }
    request = urllib.request.Request(url, data=body, headers=req_headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = response.status
            response_body = response.read()
            encoding = (response.headers.get("Content-Encoding") or "").lower()
    except urllib.error.HTTPError as exc:
        return exc.code, [], exc.read().decode("utf-8", "replace")
    if "snappy" in encoding:
        response_body = snappy_decompress(response_body)
    elif not response_body:
        return status, [], ""
    try:
        return status, decode_read_response(response_body), ""
    except Exception as exc:  # noqa: BLE001
        return status, [], f"decode failed: {exc}"

