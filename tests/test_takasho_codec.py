import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from protocol import codec


class TakashoCodecTests(unittest.TestCase):
    def test_retained_game_token_and_native_constants(self):
        token = 'bPCxu1JLWoSG4LxzPT9AOJBpe0Yarsx1BM3xkytiG0s='
        self.assertEqual(codec.parse_server_token(token), b'9yUwgeXTX@uyBB^j%rRbSVDVUjEnHUjh')

    def test_server_token_roundtrip_and_length_validation(self):
        key = bytes(range(32))
        self.assertEqual(codec.parse_server_token(codec.make_server_token(key)), key)
        with self.assertRaises(ValueError):
            codec.parse_server_token('OFFLINE_MOCK_SERVER_TOKEN_10001')

    def test_crc32c_known_vector(self):
        crc = 0xe3069283
        expected = (((crc >> 15) | (crc << 17)) + 0xa282ead8) & 0xffffffff
        self.assertEqual(codec._masked_crc(b'123456789'), expected)

    def test_snappy_literal_and_copy_fixture(self):
        self.assertEqual(codec._snappy_raw(bytes.fromhex('06086162630a0300')), b'abcabc')
        self.assertEqual(codec._snappy_raw(bytes.fromhex('0500610101')), b'aaaaa')
        with self.assertRaises(ValueError):
            codec._snappy_raw(bytes.fromhex('06086162630a0400'))

    def test_packet_roundtrip_including_multichunk_and_utf8(self):
        key = bytes(range(32))
        iv = bytes(range(16))
        for data in [b'', '{"name":"Destiny — 運命"}'.encode(), bytes(range(256)) * 300]:
            with self.subTest(size=len(data)):
                packet = codec.pack(data, key, iv)
                self.assertEqual(codec.unpack(packet, key), data)

    def test_wrong_key_or_damage_is_rejected(self):
        packet = codec.pack(b'{"hide_gift_code":false}', bytes(range(32)), bytes(16))
        for damaged, key in [(packet, bytes(32)), (packet[:-1], bytes(range(32))),
                             (packet[:-17] + bytes([packet[-17] ^ 1]) + packet[-16:], bytes(range(32)))]:
            with self.assertRaises(ValueError):
                codec.unpack(damaged, key)


if __name__ == '__main__':
    unittest.main()
