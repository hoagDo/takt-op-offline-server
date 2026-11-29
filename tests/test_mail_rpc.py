import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from protocol.protobuf_utils import protobuf_fields
from server_core.protocol import BOOTSTRAP_COMMON_KEY, encode_string
from server_core.rpc_api import (TakashoGenericRpcHandler, _claim_mail_rewards, _local_mails,
                                 _player_mail_proto, _read_mail)
from protocol.codec import unpack


class LocalMailTests(unittest.TestCase):
    def test_mail_can_be_read_and_claimed_only_once(self):
        save = {"player": {"stamina": 990, "free_stones": 3}, "inventory": {"items": []}}
        request = encode_string(1, "offline-welcome-1")
        with patch("server_core.storage.update_save_data") as persist:
            mail = _local_mails(save, "10001", 1234)[0]
            mail_fields = list(protobuf_fields(_player_mail_proto(mail, "10001")))
            self.assertIn((2, 2, b"offline-welcome-1"), mail_fields)
            self.assertIn((4, 2, b"global_mail_sender"), mail_fields)
            self.assertIn((36, 2, b"Welcome, Conductor!"), mail_fields)
            self.assertIn((37, 2, b"Your offline restoration starter gift is ready to collect."), mail_fields)
            self.assertIn((52, 0, 1234 + 30 * 86400), mail_fields)
            self.assertEqual(len(_read_mail(request, save, "10001", 1235)), 1)
            claimed, rewards = _claim_mail_rewards(request, save, "10001", 1236)
            self.assertEqual(len(claimed), 1)
            self.assertEqual(rewards, {212000001: 5000, 110000001: 500, 115000001: 20})
            self.assertEqual((save["player"]["free_stones"], save["player"]["stamina"]), (5003, 999))
            self.assertEqual(save["inventory"]["items"], [{"id": 115000001, "count": 20}])
            self.assertEqual(_claim_mail_rewards(request, save, "10001", 1237), ([], {}))
            self.assertTrue(save["mails"][0]["claimed_at"])
            self.assertEqual(persist.call_count, 3)

    @patch("server_core.storage.update_save_data")
    @patch("server_core.rpc_api.server_timestamp", return_value=1234)
    @patch("server_core.rpc_api.load_save_data", return_value={"player": {"uid": "10001"}})
    def test_live_mail_get_rpc_returns_welcome_mail(self, _save, _time, _persist):
        class Call:
            method = "/takasho.schema.score.player_api.Mail/GetMails"

        class Context:
            def set_code(self, _code):
                pass

        rpc = TakashoGenericRpcHandler().service(Call())
        response = unpack(rpc.unary_unary(b"", Context()), BOOTSTRAP_COMMON_KEY)
        fields = list(protobuf_fields(response))
        self.assertEqual([(field, wire) for field, wire, _ in fields], [(1, 2), (2, 2)])
        mail = next(value for field, _, value in fields if field == 1)
        self.assertIn((21, 2, b"Welcome, Conductor!"), list(protobuf_fields(mail)))


if __name__ == "__main__":
    unittest.main()
