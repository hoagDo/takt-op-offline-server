def encode_varint(value):
    value = int(value) & 0xffffffffffffffff
    out = bytearray()
    while value > 0x7f:
        out.append((value & 0x7f) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def encode_int(field_number, value):
    if field_number < 1:
        raise ValueError("protobuf field numbers start at 1")
    return encode_varint((field_number << 3) | 0) + encode_varint(value)


def encode_string(field_number, value):
    if field_number < 1:
        raise ValueError("protobuf field numbers start at 1")
    value = value.encode("utf-8") if isinstance(value, str) else bytes(value)
    return encode_varint((field_number << 3) | 2) + encode_varint(len(value)) + value


def encode_int64_map(field_number, values):
    return b"".join(
        encode_string(field_number, encode_int(1, int(key)) + encode_int(2, int(value)))
        for key, value in values.items()
    )


def decode_varint(data, pos):
    value = shift = 0
    for _ in range(10):
        if pos >= len(data):
            break
        byte = data[pos]
        pos += 1
        value |= (byte & 0x7f) << shift
        if byte < 0x80:
            return value, pos
        shift += 7
    raise ValueError("invalid protobuf varint")


def protobuf_fields(data):
    pos = 0
    while pos < len(data):
        tag, pos = decode_varint(data, pos)
        field_num, wire_type = tag >> 3, tag & 7
        if not field_num:
            raise ValueError("invalid protobuf field number")
        if wire_type == 0:
            value, pos = decode_varint(data, pos)
        elif wire_type == 2:
            size, pos = decode_varint(data, pos)
            if pos + size > len(data):
                raise ValueError("truncated protobuf field")
            value, pos = data[pos:pos + size], pos + size
        elif wire_type == 1:
            if pos + 8 > len(data):
                raise ValueError("truncated protobuf fixed64")
            value, pos = data[pos:pos + 8], pos + 8
        elif wire_type == 5:
            if pos + 4 > len(data):
                raise ValueError("truncated protobuf fixed32")
            value, pos = data[pos:pos + 4], pos + 4
        else:
            raise ValueError(f"unsupported protobuf wire type {wire_type}")
        yield field_num, wire_type, value


def repeated_ints(request_bytes, field_num):
    values = []
    for field, wire_type, value in protobuf_fields(request_bytes):
        if field != field_num:
            continue
        if wire_type == 0:
            values.append(value)
        elif wire_type == 2:
            pos = 0
            while pos < len(value):
                item, pos = decode_varint(value, pos)
                values.append(item)
    return values
