import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from protocol.protobuf_utils import encode_int, encode_int64_map, encode_string, protobuf_fields
from server_core import rpc_api
from server_core.rpc_minigame import handle_minigame_rpc
from server_core.rpc_shared import _content_counts, _consume_contents
from server_core.storage import apply_offline_rewards, load_master_rows, offline_reward_updates


class MinigameRpcTests(unittest.TestCase):
    def setUp(self):
        self.updates = []
        self.api = {
            "protobuf_fields": protobuf_fields,
            "encode_int": encode_int,
            "encode_string": encode_string,
            "encode_int64_map": encode_int64_map,
            "load_master_rows": load_master_rows,
            "_content_counts": _content_counts,
            "_consume_contents": _consume_contents,
            "apply_offline_rewards": apply_offline_rewards,
            "offline_reward_updates": offline_reward_updates,
            "update_save_data": self.updates.append,
            "log": lambda _: None,
            "_refresh_common_pb": lambda common, *_: b"fresh-common",
        }

    def test_make_drink_spends_recipe_cost_and_grants_grade_s_output(self):
        save = {"inventory": {"items": [{"id": 103002060, "count": 2}]}}
        request = encode_int(1, 101) + encode_int(2, 1)

        response = handle_minigame_rpc(
            "/takasho.schema.score.player_api.Teabreak/MakeDrinkV1", request,
            save, "10001", b"old-common", b"system", 123, self.api,
        )

        items = {row["id"]: row["count"] for row in save["inventory"]["items"]}
        self.assertEqual(items[103002060], 0)
        self.assertEqual(items[127000015], 1)
        self.assertIn(encode_int64_map(4, {127000015: 1}), response)
        self.assertEqual(self.updates[-1]["inventory"], save["inventory"])

    def test_favorite_drink_uses_max_recipe_drink_exp(self):
        save = {
            "characters": [{"id": 101000001, "unlocked": 1}],
            "inventory": {"items": [{"id": 127000016, "count": 1}]},
            "bonds": {"101000001": {"bonds": 66, "talk_level": 1}},
        }
        request = encode_int(1, 101000001) + encode_int(2, 127000016)

        response = handle_minigame_rpc(
            "/takasho.schema.score.player_api.Teabreak/ServeDrinkV1", request,
            save, "10001", b"old-common", b"system", 123, self.api,
        )

        max_recipe_exp = max(
            int(item["exp"])
            for item in load_master_rows("ItemMaster")
            if int(item["id"]) in {
                int(item_id)
                for recipe in load_master_rows("PuzzleDrinkMakingMaster")
                for key in ("sLevelRewards", "aLevelRewards", "bLevelRewards")
                for item_id in _content_counts(recipe.get(key, []))
            }
        )
        self.assertEqual(save["bonds"]["101000001"]["bonds"], 66 + max_recipe_exp)
        self.assertEqual(max(row["count"] for row in save["inventory"]["items"]), 0)
        self.assertIn((5, 0, max_recipe_exp), list(protobuf_fields(response)))
        self.assertEqual(self.updates[-1]["bonds"], save["bonds"])

    def test_like_and_normal_drinks_use_their_master_exp(self):
        for drink_id, expected_taste in ((127000018, "like"), (127000033, "normal")):
            with self.subTest(taste=expected_taste):
                item = next(row for row in load_master_rows("ItemMaster") if row["id"] == drink_id)
                save = {"characters": [{"id": 101000001, "unlocked": 1}],
                        "inventory": {"items": [{"id": drink_id, "count": 1}]}, "bonds": {}}
                request = encode_int(1, 101000001) + encode_int(2, drink_id)

                response = handle_minigame_rpc(
                    "/takasho.schema.score.player_api.Teabreak/ServeDrinkV1", request,
                    save, "10001", b"common", b"system", 123, self.api,
                )

                self.assertEqual(save["bonds"]["101000001"]["bonds"], item["exp"])
                self.assertIn((6, 2, expected_taste.encode()), list(protobuf_fields(response)))

    def test_turtle_game_grants_configured_first_reward_once_as_bond(self):
        save = {
            "characters": [{"id": 101000001, "unlocked": 1}],
            "inventory": {"items": []},
            "progress": {"turtle_game": {"claimed_rewards": []}},
            "bonds": {"101000001": {"bonds": 66, "talk_level": 1}},
        }
        request = encode_int(1, 101000001)
        method = "/takasho.schema.score.player_api.Minigame/FinishTurtleGameV1"

        handle_minigame_rpc(method, request, save, "10001", b"common", b"system", 123, self.api)
        self.assertEqual(save["bonds"]["101000001"]["bonds"], 166)
        self.assertEqual(save["progress"]["turtle_game"]["claimed_rewards"], [130002])
        self.assertFalse(any(item["id"] == 121000002 for item in save["inventory"]["items"]))

        handle_minigame_rpc(method, request, save, "10001", b"common", b"system", 124, self.api)
        self.assertEqual(save["bonds"]["101000001"]["bonds"], 166)
        self.assertEqual(save["progress"]["turtle_game"]["claimed_rewards"], [130002])


if __name__ == "__main__":
    unittest.main()
