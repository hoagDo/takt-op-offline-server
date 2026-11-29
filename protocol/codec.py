"""Takasho transport recovered from retained ARM64 code, pending client validation.

Evidence: artifacts/recovery_20261017/takasho_native.json. This module does
not launch the game or change its files. Snappy encoding uses standard literal
chunks, so compression is unnecessary for a local server.
"""

import base64
import hashlib
import hmac
import secrets
import struct

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


_SNAPPY_HEADER = b'\xff\x06\x00\x00sNaPpY'
_TOKEN_KEY = bytes.fromhex('7cf8b8bef6611ac7030518e8f106d7a126549b5b9141e319fff2bf24c8b36442')
_TOKEN_NONCE = bytes.fromhex('7a44925c2fc613832cdff45e')
_TOKEN_SIGMA = bytes.fromhex('7a475d52545156437b7a6b70565d2f54')
_ROUND_GAPS = bytes.fromhex('01030401010303020403020201040402')


def _transform_token(data):
    if len(data) != 32:
        raise ValueError('ServerToken must contain exactly 32 bytes')
    key = struct.unpack('<8I', _TOKEN_KEY)
    nonce = struct.unpack('<3I', _TOKEN_NONCE)
    mixed = (((key[0] + key[5]) ^ key[7]) + ((nonce[0] + nonce[1]) ^ nonce[2])) & 0xffffffff
    index = ((mixed >> 2) & 1) | ((mixed >> 7) & 2) | ((mixed >> 13) & 4) | ((mixed >> 2) & 8)
    initial = list(struct.unpack('<4I', _TOKEN_SIGMA) + key + (0,) + nonce)
    state = initial.copy()

    def quarter(a, b, c, d):
        for left, right, target, rotate in [(a, b, d, 16), (c, d, b, 12),
                                           (a, b, d, 8), (c, d, b, 7)]:
            state[left] = (state[left] + state[right]) & 0xffffffff
            value = state[target] ^ state[left]
            state[target] = ((value << rotate) | (value >> (32 - rotate))) & 0xffffffff

    for _ in range(10 - _ROUND_GAPS[index]):
        for positions in [(0, 4, 8, 12), (1, 5, 9, 13), (2, 6, 10, 14), (3, 7, 11, 15),
                          (0, 5, 10, 15), (1, 6, 11, 12), (2, 7, 8, 13), (3, 4, 9, 14)]:
            quarter(*positions)
    stream = struct.pack('<16I', *((x + y) & 0xffffffff for x, y in zip(initial, state)))
    return bytes(x ^ y for x, y in zip(data, stream))


def parse_server_token(token):
    """Recover the CommonKey using the game's custom ChaCha constants/rounds."""
    token = token.replace('-', '+').replace('_', '/')
    return _transform_token(base64.b64decode(token + '=' * (-len(token) % 4), validate=True))


def make_server_token(common_key):
    return base64.urlsafe_b64encode(_transform_token(common_key)).decode().rstrip('=')


def _masked_crc(data):
    crc = 0xffffffff
    for value in data:
        crc ^= value
        for _ in range(8):
            crc = (crc >> 1) ^ (0x82f63b78 if crc & 1 else 0)
    crc ^= 0xffffffff
    return (((crc >> 15) | (crc << 17)) + 0xa282ead8) & 0xffffffff


def _snappy_frame(data):
    result = bytearray(_SNAPPY_HEADER)
    # shortcut: literal chunks cost extra bytes; add compression if local bandwidth matters.
    for start in range(0, len(data), 65536):
        chunk = data[start:start + 65536]
        result.append(1)
        result.extend((len(chunk) + 4).to_bytes(3, 'little'))
        result.extend(struct.pack('<I', _masked_crc(chunk)))
        result.extend(chunk)
    return bytes(result)


def _snappy_raw(data):
    size = shift = pos = 0
    while pos < len(data) and shift < 35:
        value = data[pos]
        pos += 1
        size |= (value & 127) << shift
        if not value & 128:
            break
        shift += 7
    else:
        raise ValueError('Invalid Snappy length')
    if size > 65536:
        raise ValueError('Snappy chunk exceeds 64 KiB')
    result = bytearray()
    while pos < len(data):
        tag = data[pos]
        pos += 1
        kind = tag & 3
        if kind == 0:
            count = tag >> 2
            if count >= 60:
                width = count - 59
                if pos + width > len(data):
                    raise ValueError('Truncated Snappy literal length')
                count = int.from_bytes(data[pos:pos + width], 'little')
                pos += width
            count += 1
            if pos + count > len(data):
                raise ValueError('Truncated Snappy literal')
            result.extend(data[pos:pos + count])
            pos += count
        else:
            width = (1, 2, 4)[kind - 1]
            if pos + width > len(data):
                raise ValueError('Truncated Snappy copy')
            distance = int.from_bytes(data[pos:pos + width], 'little')
            pos += width
            count = (tag >> 2) + 1
            if kind == 1:
                distance |= (tag & 224) << 3
                count = ((tag >> 2) & 7) + 4
            if not 0 < distance <= len(result) or len(result) + count > size:
                raise ValueError('Invalid Snappy copy')
            for _ in range(count):
                result.append(result[-distance])
        if len(result) > size:
            raise ValueError('Snappy output exceeds declared length')
    if len(result) != size:
        raise ValueError('Snappy length mismatch')
    return bytes(result)


def _snappy_unframe(data):
    if not data.startswith(_SNAPPY_HEADER):
        raise ValueError('Invalid Snappy stream identifier')
    pos = len(_SNAPPY_HEADER)
    result = bytearray()
    while pos < len(data):
        if pos + 4 > len(data):
            raise ValueError('Truncated Snappy frame')
        kind = data[pos]
        size = int.from_bytes(data[pos + 1:pos + 4], 'little')
        pos += 4
        chunk = data[pos:pos + size]
        if len(chunk) != size:
            raise ValueError('Truncated Snappy chunk')
        pos += size
        if kind >= 128:
            continue
        if kind not in (0, 1) or size < 4:
            raise ValueError('Unsupported Snappy chunk')
        expected = int.from_bytes(chunk[:4], 'little')
        chunk = _snappy_raw(chunk[4:]) if kind == 0 else chunk[4:]
        if len(chunk) > 65536 or _masked_crc(chunk) != expected:
            raise ValueError('Invalid Snappy checksum or chunk size')
        result.extend(chunk)
        if len(result) > 16 * 1024 * 1024:
            raise ValueError('Decoded payload exceeds 16 MiB')
    return bytes(result)


def _aes(data, key, iv, decrypt=False):
    if len(key) != 32 or len(iv) != 16:
        raise ValueError('Takasho requires a 32-byte key and 16-byte IV')
    cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
    if decrypt:
        operation = cipher.decryptor()
        data = operation.update(data) + operation.finalize()
        unpadder = padding.PKCS7(128).unpadder()
        return unpadder.update(data) + unpadder.finalize()
    padder = padding.PKCS7(128).padder()
    data = padder.update(data) + padder.finalize()
    operation = cipher.encryptor()
    return operation.update(data) + operation.finalize()


def pack(data, common_key, iv=None):
    """Encode bytes using the inferred original Packer format."""
    iv = secrets.token_bytes(16) if iv is None else iv
    digest = hmac.digest(common_key + iv, data, hashlib.sha256)
    return iv + _aes(_snappy_frame(digest + data), common_key, iv)


def unpack(packet, common_key):
    """Decode bytes and reject invalid padding, Snappy CRC, or message hash."""
    if len(packet) < 32 or len(packet) % 16:
        raise ValueError('Invalid Takasho packet length')
    iv = packet[:16]
    plain = _snappy_unframe(_aes(packet[16:], common_key, iv, decrypt=True))
    if len(plain) < 32:
        raise ValueError('Missing Takasho message hash')
    digest, data = plain[:32], plain[32:]
    if not hmac.compare_digest(digest, hmac.digest(common_key + iv, data, hashlib.sha256)):
        raise ValueError('Takasho message hash mismatch')
    return data


def decrypt_master_password(encoded, common_key):
    """GetMasterDataPwd: base64(IV16 + AES-CBC ciphertext), then UTF-8."""
    packet = base64.b64decode(encoded, validate=True)
    if len(packet) < 32 or len(packet) % 16:
        raise ValueError('Invalid encrypted master-data password')
    return _aes(packet[16:], common_key, packet[:16], decrypt=True).decode('utf-8')
