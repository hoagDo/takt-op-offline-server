import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from protocol.protobuf_utils import encode_int, encode_string, protobuf_fields, repeated_ints


class ProtobufUtilsTests(unittest.TestCase):
    def test_varint_and_length_delimited_fields(self):
        payload = encode_int(1, 300) + encode_string(2, "offline ✓")
        self.assertEqual(list(protobuf_fields(payload)), [(1, 0, 300), (2, 2, "offline ✓".encode())])

    def test_packed_and_unpacked_repeated_ints(self):
        payload = encode_int(3, 7) + encode_string(3, b"\x08\x09")
        self.assertEqual(repeated_ints(payload, 3), [7, 8, 9])

    def test_rejects_truncated_field(self):
        with self.assertRaises(ValueError):
            list(protobuf_fields(b"\x0a\x04x"))


if __name__ == "__main__":
    unittest.main()
