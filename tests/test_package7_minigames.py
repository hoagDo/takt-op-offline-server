import sys
import unittest
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from protocol.protobuf_utils import encode_int, protobuf_fields
from server_core import rpc_api
from server_core.rpc_minigame import handle_minigame_rpc
from server_core.rpc_shared import _content_counts
from server_core.storage import apply_offline_rewards, load_master_rows, offline_reward_updates


class MinigameEngineTests(unittest.TestCase):
    def test_all_eight_minigames_record_first_clear_and_pay_once(self):
        cases = [
            ("Puzzle/FinishWordPuzzleV1", 10001),
            ("Minigame/FinishCatchDollV1", 90001),
            ("Minigame/FinishFruitCutV1", 70001),
            ("Minigame/FinishSlidingV1", 60001),
            ("Minigame/FinishRhythmV1", 40001),
            ("Minigame/FinishReasoningV1", 110001),
            ("Minigame/FinishTracingV1", 12001),
            ("Minigame/FinishFishV1", 1001),
        ]
        save = {"player": {"coins": 0}, "inventory": {"items": []}}
        writes = []
        api = {
            "protobuf_fields": protobuf_fields,
            "encode_int": rpc_api.encode_int,
            "encode_string": rpc_api.encode_string,
            "encode_int64_map": rpc_api.encode_int64_map,
            "load_master_rows": load_master_rows,
            "_content_counts": _content_counts,
            "apply_offline_rewards": apply_offline_rewards,
            "offline_reward_updates": offline_reward_updates,
            "update_save_data": writes.append,
            "log": lambda _: None,
            "_refresh_common_pb": lambda *_: b"fresh-common",
        }

        for rpc_name, level_id in cases:
            handle_minigame_rpc(
                f"/takasho.schema.score.player_api.{rpc_name}", encode_int(1, level_id),
                save, "10001", b"common", b"system", 123, api,
            )
        self.assertEqual(len(save["minigames"]["completed"]), 8)
        self.assertEqual(save["player"]["coins"], 8000)

        handle_minigame_rpc(
            "/takasho.schema.score.player_api.Puzzle/FinishWordPuzzleV1", encode_int(1, 10001),
            save, "10001", b"common", b"system", 124, api,
        )
        self.assertEqual(save["player"]["coins"], 8000)
        self.assertEqual(len(save["minigames"]["claimed_first_clear"]), 8)
        self.assertEqual(len(writes), 9)


if __name__ == "__main__":
    unittest.main()
