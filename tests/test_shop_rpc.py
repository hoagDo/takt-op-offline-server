import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from protocol.codec import pack, unpack
from protocol.protobuf_utils import encode_int, encode_string, protobuf_fields
from server_core.protocol import BOOTSTRAP_COMMON_KEY
from server_core.rpc_api import TakashoGenericRpcHandler

SHOP_PURCHASE = "/takasho.schema.score.player_api.Shop/PurchaseV1"
SHOP_PRODUCTS = "/takasho.schema.score.player_api.Shop/GetShopProductsInfoV1"


class ShopRpcTests(unittest.TestCase):
    @staticmethod
    def _shop_row(row_id, **overrides):
        row = {
            "id": row_id, "shopMasterId": 18, "show": True,
            "costType": 1, "costId": 201000001, "discountedPrice": 0,
            "rebateContent": 0, "giftDiamond": [],
            "purchaseLimit": 9999, "purchaseCountLimitType": 5,
        }
        row.update(overrides)
        return row

    @staticmethod
    def _save(**player):
        values = {"uid": "10001", "level": 60, "free_gems": 0, "paid_gems": 0,
                  "free_stones": 0, "paid_stones": 0}
        values.update(player)
        return {"player": values, "progress": {}, "inventory": {"items": []}}

    def _call(self, method, request=b""):
        class Context:
            def set_code(self, _code):
                pass

        rpc = TakashoGenericRpcHandler().service(type("Call", (), {"method": method})())
        packed = pack(request, BOOTSTRAP_COMMON_KEY) if request else b""
        return list(protobuf_fields(unpack(rpc.unary_unary(packed, Context()), BOOTSTRAP_COMMON_KEY)))

    def _purchase(self, save, products, product_id, count=1, items=None, drops=None,
                  battle_characters=None, equipments=None, monthly_passes=None):
        by_id = {int(row["id"]): row for row in products}
        item_by_id = {int(row["id"]): row for row in (items or [])}
        drop_by_id = {int(row["id"]): row for row in (drops or [])}

        def get_row(table, row_id):
            if table == "ShopProductMaster":
                return by_id.get(int(row_id))
            if table == "ItemMaster":
                return item_by_id.get(int(row_id))
            if table == "DropMaster":
                return drop_by_id.get(int(row_id))
            return None

        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.storage.get_master_row", side_effect=get_row),
              patch("server_core.storage.load_master_rows",
                    side_effect=lambda name: {
                        "ShopProductMaster": products,
                        "ItemMaster": items or [],
                        "DropMaster": drops or [],
                        "BattleCharacterMaster": battle_characters or [],
                        "EquipmentMaster": equipments or [],
                        "MonthlyPassMaster": monthly_passes or [],
                    }.get(name, [])),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.update_save_data") as save_update):
            response = self._call(SHOP_PURCHASE, encode_int(1, product_id) + encode_int(2, count))
        return response, save_update

    def test_cash_product_costs_paid_rainbow_at_ten_per_rmb(self):
        # 6 RMB cash product transformed to its 10-per-RMB paid Rainbow price.
        # ShopUtil.HaveItemCount resolves costId=201000001 through aggregate wallet
        # 107000001 (free first, then paid), so keep free Rainbow empty here to
        # isolate the paid-Rainbow spend.
        products = [
            self._shop_row(50101, shopMasterId=17, contentId=103002044, contentAmount=2,
                           discountedPrice=60, purchaseLimit=3),
        ]
        save = self._save(paid_gems=60, free_gems=0)

        _, save_update = self._purchase(save, products, 50101)

        self.assertEqual(save["player"]["paid_gems"], 0)
        self.assertEqual(save["player"]["free_gems"], 0)
        self.assertEqual(save["inventory"]["items"], [{"id": 103002044, "count": 2}])
        self.assertEqual(save["progress"]["shop_purchases"], {"50101": 1})
        save_update.assert_called_once()
        self.assertEqual(save_update.call_args.args[0]["player"], save["player"])

    def test_cash_product_costs_free_rainbow_through_aggregate_wallet(self):
        # ShopUtil.HaveItemCount: ContentMaster 201000001 and 202000001 both query
        # aggregate wallet 107000001, so a costId=201000001 product is paid with
        # free Rainbow before paid Rainbow.
        products = [
            self._shop_row(50102, shopMasterId=17, contentId=103002044, contentAmount=2,
                           discountedPrice=60, purchaseLimit=3),
        ]
        save = self._save(free_gems=60, paid_gems=0)

        _, save_update = self._purchase(save, products, 50102)

        self.assertEqual(save["player"]["free_gems"], 0)
        self.assertEqual(save["player"]["paid_gems"], 0)
        self.assertEqual(save["inventory"]["items"], [{"id": 103002044, "count": 2}])
        self.assertEqual(save["progress"]["shop_purchases"], {"50102": 1})
        save_update.assert_called_once()

    def test_cash_product_rejects_insufficient_aggregate_rainbow_without_mutation(self):
        # 20 free + 39 paid Rainbow is 59 of the 60 required by aggregate wallet 107000001.
        products = [
            self._shop_row(50103, shopMasterId=17, contentId=103002044, contentAmount=2,
                           discountedPrice=60, purchaseLimit=3),
        ]
        save = self._save(free_gems=20, paid_gems=39)
        before = copy.deepcopy(save)

        _, save_update = self._purchase(save, products, 50103)

        self.assertEqual(save, before)
        save_update.assert_not_called()

    def test_random_three_star_character_pack_unlocks_a_character(self):
        products = [self._shop_row(
            41046, shopMasterId=35, contentId=139020041, contentAmount=1,
            discountedPrice=10, purchaseLimit=1,
        )]
        items = [{"id": 139020041, "contentType": 139, "dropMasterId": 139020041}]
        candidates = [{
            "id": 101000037, "name": "Musicart", "rarity": 3, "battleCharacterCategory": 0,
            "isOpen": 1, "tempCharacter": 0, "initialLv": 1, "initialRank": 1,
            "initialGrade": 1,
        }]
        save = self._save(paid_gems=10)
        save["characters"] = []

        with patch("server_core.rpc_player.random.choice", return_value=101000037):
            _, save_update = self._purchase(
                save, products, 41046, items=items, battle_characters=candidates,
            )

        self.assertEqual([row["id"] for row in save["characters"]], [101000037])
        self.assertEqual(save["player"]["paid_gems"], 0)
        self.assertEqual(save["progress"]["shop_purchases"], {"41046": 1})
        self.assertEqual(save_update.call_args.args[0]["characters"], save["characters"])

    def test_random_three_star_equipment_pack_grants_equipment(self):
        products = [self._shop_row(
            41047, shopMasterId=35, contentId=139020042, contentAmount=1,
            discountedPrice=10, purchaseLimit=1,
        )]
        items = [{"id": 139020042, "contentType": 139, "dropMasterId": 139020042}]
        equipment = {"id": 102000001, "rarity": 3, "initialGrade": 1, "initialRank": 1}
        save = self._save(paid_gems=10)
        save["equipments"] = []

        with patch("server_core.rpc_player.random.choice", return_value=102000001):
            _, save_update = self._purchase(
                save, products, 41047, items=items, equipments=[equipment],
            )

        self.assertEqual([row["id"] for row in save["equipments"]], [102000001])
        self.assertEqual(save["player"]["paid_gems"], 0)
        self.assertEqual(save["progress"]["shop_purchases"], {"41047": 1})
        self.assertEqual(save_update.call_args.args[0]["equipments"], save["equipments"])

    def test_monthly_pass_purchase_populates_common_and_grants_bonus(self):
        products = [self._shop_row(
            9008, shopMasterId=19, contentId=137000001, contentAmount=1,
            costId=201000001, discountedPrice=300, region=1, purchaseLimit=9999,
        )]
        monthly_passes = [{
            "id": 1, "region": 1, "shopProductMasterId": 9008,
            "contents": ["212000001:65", "123000001:2"],
            "bonus": ["202000001:300"],
        }]
        save = self._save(paid_gems=300)

        response, save_update = self._purchase(
            save, products, 9008, monthly_passes=monthly_passes,
        )

        self.assertEqual(save["player"]["paid_gems"], 0)
        self.assertEqual(save["player"]["free_gems"], 300)
        self.assertEqual(save["progress"]["monthly_pass"]["expire_at"], 1719792000)
        self.assertEqual(save["progress"]["monthly_pass"]["contents"], monthly_passes[0]["contents"])
        self.assertNotIn(137000001, [item["id"] for item in save["inventory"]["items"]])
        common = next(value for field, wire, value in response if field == 1 and wire == 2)
        monthly_info = next(value for field, wire, value in protobuf_fields(common)
                            if field == 34 and wire == 2)
        credit_info = next(value for field, wire, value in protobuf_fields(common)
                           if field == 36 and wire == 2)
        self.assertEqual(list(protobuf_fields(credit_info)), [])
        expire_raw = next(value for field, wire, value in protobuf_fields(monthly_info)
                          if field == 3 and wire == 0)
        self.assertEqual((expire_raw >> 1) ^ -(expire_raw & 1), 1719792000)
        save_update.assert_called_once()

    def test_cash_package_resolves_item_drop_and_grants_fixed_drop(self):
        products = [self._shop_row(
            17034, shopMasterId=17, contentId=139000028, contentAmount=1,
            discountedPrice=10, purchaseLimit=3,
        )]
        items = [{"id": 139000028, "contentType": 139, "dropMasterId": 139000023}]
        drops = [{
            "id": 139000023, "randomDrop": [], "pickNum": 0,
            "fixedDrop": ["106000001:20000"],
        }]
        save = self._save(paid_gems=10, free_gems=0)

        _, save_update = self._purchase(save, products, 17034, items=items, drops=drops)

        self.assertEqual(save["player"]["paid_gems"], 0)
        self.assertEqual(save["player"]["free_gems"], 0)
        self.assertEqual(save["player"]["coins"], 20000)
        self.assertEqual(save["progress"]["shop_purchases"], {"17034": 1})
        save_update.assert_called_once()
        self.assertEqual(save_update.call_args.args[0]["player"], save["player"])

    def test_rainbow_topup_costs_thirty_times_content_in_aggregate_regular_echomond(self):
        products = [self._shop_row(
            33001, shopMasterId=33, contentId=201000001, contentAmount=60,
            costId=212000001, discountedPrice=1800, rebateContent=212000001,
        )]
        save = self._save(free_stones=1000, paid_stones=800)

        _, save_update = self._purchase(save, products, 33001)

        self.assertEqual((save["player"]["free_stones"], save["player"]["paid_stones"]), (0, 0))
        self.assertEqual(save["player"]["paid_gems"], 60)
        self.assertEqual(save["player"]["free_gems"], 0)
        self.assertEqual(save["progress"]["shop_purchases"], {"33001": 1})
        save_update.assert_called_once()

    def test_rainbow_topup_price_is_thirty_regular_per_rainbow(self):
        products = [self._shop_row(
            55001, contentId=201000001, contentAmount=30,
            costId=212000001, discountedPrice=900,
        )]
        save = self._save(free_stones=500, paid_stones=400)

        _, save_update = self._purchase(save, products, 55001)

        self.assertEqual((save["player"]["free_stones"], save["player"]["paid_stones"]), (0, 0))
        self.assertEqual(save["player"]["paid_gems"], 30)
        self.assertEqual(save["progress"]["shop_purchases"], {"55001": 1})
        save_update.assert_called_once()

    def test_rainbow_topup_keeps_paid_and_rebate_rewards(self):
        products = [self._shop_row(
            10002, contentId=201000001, contentAmount=300,
            costId=212000001, discountedPrice=9000,
            rebateContent=202000001, giftDiamond=["202000001:30"],
        )]
        save = self._save(free_stones=4000, paid_stones=5000)

        _, save_update = self._purchase(save, products, 10002)

        self.assertEqual((save["player"]["free_stones"], save["player"]["paid_stones"]), (0, 0))
        self.assertEqual(save["player"]["paid_gems"], 300)
        self.assertEqual(save["player"]["free_gems"], 30)
        self.assertEqual(save["progress"]["shop_purchases"], {"10002": 1})
        save_update.assert_called_once()

    def test_cash_product_rejects_insufficient_paid_rainbow_without_mutation(self):
        # With no free Rainbow the aggregate wallet 107000001 is purely paid Rainbow.
        products = [self._shop_row(
            50101, shopMasterId=17, contentId=103002044, contentAmount=2,
            discountedPrice=60, purchaseLimit=3,
        )]
        save = self._save(paid_gems=59, free_gems=0)
        before = copy.deepcopy(save)

        _, save_update = self._purchase(save, products, 50101)

        self.assertEqual(save, before)
        save_update.assert_not_called()

    def test_rainbow_topup_rejects_insufficient_regular_echomond_without_mutation(self):
        products = [self._shop_row(
            33001, shopMasterId=33, contentId=201000001, contentAmount=60,
            costId=212000001, discountedPrice=1800, rebateContent=212000001,
        )]
        save = self._save(free_stones=1000, paid_stones=799, paid_gems=1000)
        before = copy.deepcopy(save)

        _, save_update = self._purchase(save, products, 33001)

        self.assertEqual(save, before)
        save_update.assert_not_called()

    def test_purchase_rejects_nonpositive_count_without_mutation(self):
        products = [self._shop_row(
            50101, shopMasterId=17, contentId=103002044, contentAmount=2,
            discountedPrice=60, purchaseLimit=3,
        )]
        save = self._save(paid_gems=60)
        before = copy.deepcopy(save)

        _, save_update = self._purchase(save, products, 50101, count=0)

        self.assertEqual(save, before)
        save_update.assert_not_called()

    def test_purchase_rejects_reached_limit_without_mutation(self):
        products = [self._shop_row(
            50101, shopMasterId=17, contentId=103002044, contentAmount=2,
            discountedPrice=60, purchaseLimit=2,
        )]
        save = self._save(paid_gems=60)
        save["progress"]["shop_purchases"] = {"50101": 2}
        before = copy.deepcopy(save)

        _, save_update = self._purchase(save, products, 50101)

        self.assertEqual(save, before)
        save_update.assert_not_called()

    def test_product_list_returns_every_visible_item_for_shop(self):
        products = [
            {"id": 17023, "shopMasterId": 17, "show": True},
            {"id": 17024, "shopMasterId": 17, "show": True},
            {"id": 17025, "shopMasterId": 17, "show": False},
            {"id": 18001, "shopMasterId": 18, "show": True},
        ]
        save = self._save()
        before = copy.deepcopy(save)

        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.storage.load_master_rows", return_value=products),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.update_save_data") as save_update):
            response = self._call(SHOP_PRODUCTS, encode_int(1, 17))

        rows = [value for field, wire, value in response if field == 1 and wire == 2]
        product_ids = [next(value for field, _, value in protobuf_fields(row) if field == 1)
                       for row in rows]
        self.assertEqual(product_ids, [17023, 17024])
        self.assertEqual(response[-1][0:2], (2, 2))
        save_update.assert_not_called()
        self.assertEqual(save, before)

    def test_shop_catalog_and_products_use_master_ids_without_purchases(self):
        save = {"player": {"uid": "10001", "level": 60}, "progress": {}, "characters": []}
        before = copy.deepcopy(save)
        masters = {
            "ShopMaster": [
                {"id": 19, "shopDisplay": True, "requirePlayerLevel": 1},
                {"id": 37, "shopDisplay": True, "requirePlayerLevel": 1},
                {"id": 99, "shopDisplay": False, "requirePlayerLevel": 1},
                {"id": 100, "shopDisplay": True, "requirePlayerLevel": 99},
            ],
            "ShopProductMaster": [
                {"id": 9008, "shopMasterId": 19, "show": True},
                {"id": 9009, "shopMasterId": 37, "show": True},
                {"id": 9010, "shopMasterId": 37, "show": False},
            ],
        }

        class Context:
            def set_code(self, _code):
                pass

        handler = TakashoGenericRpcHandler()

        def call(method, request=b""):
            rpc = handler.service(type("Call", (), {"method": method})())
            packed = pack(request, BOOTSTRAP_COMMON_KEY) if request else b""
            return list(protobuf_fields(unpack(rpc.unary_unary(packed, Context()), BOOTSTRAP_COMMON_KEY)))

        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.storage.load_master_rows", side_effect=lambda name: masters.get(name, [])),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.update_save_data") as save_update):
            shops = call("/takasho.schema.score.player_api.Shop/GetShopInfoV1")
            products = call("/takasho.schema.score.player_api.Shop/GetShopProductsInfoV1",
                            encode_int(1, 37) + encode_string(2, "GOOGLE65002002"))

        shop_rows = [value for field, wire, value in shops if field == 1 and wire == 2]
        shop_ids = [next(value for field, _, value in protobuf_fields(row) if field == 1)
                    for row in shop_rows]
        self.assertEqual(shop_ids, [19, 37])
        product_rows = [value for field, wire, value in products if field == 1 and wire == 2]
        product_values = [dict((field, value) for field, wire, value in protobuf_fields(row) if wire == 0)
                          for row in product_rows]
        self.assertEqual(product_values, [{1: 9009, 2: 0, 5: 0, 6: 37, 7: 0}])
        self.assertEqual(shops[-1][0:2], (2, 2))
        self.assertEqual(products[-1][0:2], (2, 2))
        save_update.assert_not_called()
        self.assertEqual(save, before)

    def test_shop_purchase_issues_bill_claimed_idempotently_and_cancels_cleanly(self):
        products = [
            self._shop_row(999991, shopMasterId=20, contentId=140000001, contentAmount=1,
                           costType=1, costId=212000001, discountedPrice=680, purchaseLimit=1),
        ]
        stages = [{"id": 1002, "stageLevel": 2, "battlePassSeasonId": 1, "shopProductMasterId": 999991}]
        save = self._save(free_stones=1000)

        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.storage.get_master_row", side_effect=lambda t, r: products[0] if t == "ShopProductMaster" and int(r) == 999991 else None),
              patch("server_core.storage.load_master_rows",
                    side_effect=lambda name: {
                        "ShopProductMaster": products,
                        "BattlePassSeasonStageMaster": stages,
                    }.get(name, [])),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.update_save_data")):
            resp = self._call(SHOP_PURCHASE, encode_int(1, 999991) + encode_int(2, 1))
            bill_id = next(v.decode("utf-8") for f, w, v in resp if f == 4 and w == 2)
            self.assertTrue(bill_id.startswith("BILL-10001-999991-"))
            self.assertEqual(save["player"]["free_stones"], 320)
            self.assertEqual(save["progress"]["battle_pass"]["purchased_stage_ids"], [1002])

            claim1 = self._call("/takasho.schema.score.player_api.Wallet/ClaimBillV1", encode_string(1, bill_id))
            claim2 = self._call("/takasho.schema.score.player_api.Wallet/ClaimBillV1", encode_string(1, bill_id))
            self.assertEqual(save["player"]["free_stones"], 320)
            self.assertEqual(save["progress"]["shop_bills"][bill_id]["status"], "claimed")
            self.assertTrue(any(f == 1 and w == 2 for f, w, _ in claim1))
            self.assertTrue(any(f == 2 and w == 2 for f, w, _ in claim1))
            self.assertTrue(any(f == 1 and w == 2 for f, w, _ in claim2))

            # Issued bill cancelled before claiming refunds free_stones and rolls back purchase count
            products2 = [self._shop_row(17001, shopMasterId=17, contentId=212000001, contentAmount=10,
                                        costType=1, costId=212000001, discountedPrice=100, purchaseLimit=5)]
            with patch("server_core.storage.get_master_row", side_effect=lambda t, r: products2[0] if t == "ShopProductMaster" and int(r) == 17001 else None):
                resp2 = self._call(SHOP_PURCHASE, encode_int(1, 17001) + encode_int(2, 1))
                bill2 = next(v.decode("utf-8") for f, w, v in resp2 if f == 4 and w == 2)
                self.assertEqual(save["player"]["free_stones"], 230)
                cancel_resp = self._call(
                    "/takasho.schema.score.player_api.Wallet/CancelBillV1",
                    encode_string(1, bill2) + encode_string(2, "cancelled"),
                )
                self.assertEqual(cancel_resp, [])
                self.assertEqual(save["player"]["free_stones"], 330)
                self.assertEqual(save["progress"]["shop_bills"][bill2]["status"], "cancelled")
                self.assertNotIn("17001", save["progress"]["shop_purchases"])

    def test_battle_pass_purchase_level_spends_free_stones_and_updates_level(self):
        seasons = [{
            "region": 1, "id": 1, "stageCount": 2, "maxLevel": 50,
            "startTime": "20230918", "endTime": "20991018",
            "purchaseCost": ["108000001:100"], "expLevel": 100,
        }]
        save = self._save(free_stones=350)
        save["player"]["region"] = 1

        with (patch("server_core.rpc_api.load_save_data", return_value=save),
              patch("server_core.storage.load_master_rows",
                    side_effect=lambda name: seasons if name == "BattlePassSeasonMaster" else []),
              patch("server_core.rpc_api.server_timestamp", return_value=1717200000),
              patch("server_core.storage.update_save_data")):
            resp = self._call("/takasho.schema.score.player_api.BattlePass/PurchaseLevelV1", encode_int(1, 2))
        values = {f: v for f, w, v in resp if w == 0}
        self.assertEqual(values.get(1), 1)
        self.assertEqual(values.get(2), 1)
        self.assertTrue(any(f == 3 and w == 2 for f, w, _ in resp))
        self.assertTrue(any(f == 4 and w == 2 for f, w, _ in resp))
        self.assertEqual(save["player"]["free_stones"], 150)
        self.assertEqual(save["progress"]["battle_pass"]["level"], 3)

    def test_http_iap_product_exposes_all_lcx_products_in_free_echomond(self):
        from api.http_api import _offline_iap_products
        items = _offline_iap_products()
        by_id = {item["productId"]: item for item in items}
        self.assertGreaterEqual(len(by_id), 140)
        self.assertEqual(by_id["bp"]["priceCode"], "Free Echomond")
        self.assertEqual(by_id["bp"]["price"], 680.0)
        self.assertEqual(by_id["monthnew"]["displayPrice"], "300 Free Echomond")


if __name__ == "__main__":
    unittest.main()
