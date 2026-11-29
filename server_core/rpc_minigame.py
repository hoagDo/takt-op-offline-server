"""Tea Break and ADV minigame RPC handlers."""

_MINIGAME_TABLES = {
    "WordPuzzle": "WordPuzzleMaster",
    "CatchDoll": "CatchDollMaster",
    "FruitCut": "FruitCutMaster",
    "Sliding": "SlidingMaster",
    "Rhythm": "RhythmMaster",
    "Reasoning": "ReasoningMaster",
    "Tracing": "TracingMaster",
    "Fish": "FishTypeMaster",
    "DrinkMakingPuzzle": "PuzzleDrinkMakingMaster",
    "ExplorePuzzle": "PuzzleExploreMaster",
    "GachaMachinePuzzle": "PuzzleGachaMachineMaster",
}


def _minigame_level(method, values, load):
    table_name = next((table for key, table in _MINIGAME_TABLES.items()
                       if key.lower() in method.lower()), None)
    tables = [(table_name, load(table_name))] if table_name else [
        (table, load(table)) for table in _MINIGAME_TABLES.values()
    ]
    for name, rows in tables:
        for row in rows:
            level_id = int(row.get("levelID", 160001 if name == "FishTypeMaster" else 0))
            if level_id and level_id in values:
                return name, level_id
    if not table_name:
        return None, 0
    for name, rows in tables:
        for row in rows:
            row_ids = {int(row.get("id", 0)), int(row.get("fishID", 0)), int(row.get("puzzleExploreMasterId", 0))}
            if row_ids & values:
                fallback_id = int(row.get("puzzleExploreMasterId", 0)) or int(row.get("id", 0))
                return name, int(row.get("levelID", 160001 if name == "FishTypeMaster" else fallback_id))
    return None, 0


def handle_minigame_rpc(method, request, save, uid, common_pb, system_info, now_ts, api):
    fields = list(api["protobuf_fields"](request))
    ints = [(field, int(value)) for field, wire, value in fields if wire == 0]
    load = api["load_master_rows"]
    encode_string = api["encode_string"]
    encode_int = api["encode_int"]
    encode_int64_map = api["encode_int64_map"]
    refresh = api.get("_refresh_common_pb")
    response_common = lambda: (refresh(common_pb, save, uid, now_ts)
                               if callable(refresh) else common_pb)

    def response(*extra):
        return encode_string(1, response_common()) + encode_string(2, system_info) + b"".join(extra)

    if method.endswith(".Teabreak/MakeDrinkV1"):
        recipes = {int(row["id"]): row for row in load("PuzzleDrinkMakingMaster")}
        accessories = {int(row["id"]) for row in load("PuzzleDrinkAccessoryMaster")}
        drink_types = {int(row["id"]) for row in load("PuzzleDrinkTypeMaster")}
        recipe_id = next((value for _, value in ints if value in recipes), 0)
        accessory_id = next((value for field, value in ints
                             if field != 1 and value in accessories), 0)
        recipe = recipes.get(recipe_id)
        if not recipe or int(recipe.get("drinkVariety", 0)) not in drink_types or not accessory_id:
            api["log"]("[!] Rejected Teabreak/MakeDrinkV1: unknown recipe or accessory")
            return response()

        if accessory_id in recipe.get("favoredAccessories", []):
            reward_key = "sLevelRewards"
        elif accessory_id in recipe.get("normalAccessories", []):
            reward_key = "aLevelRewards"
        elif accessory_id in recipe.get("unsuitableAccessories", []):
            reward_key = "bLevelRewards"
        else:
            api["log"](f"[!] Rejected Teabreak/MakeDrinkV1: accessory {accessory_id} is not valid for recipe {recipe_id}")
            return response()

        costs = api["_content_counts"](recipe.get("costs", []))
        rewards = api["_content_counts"](recipe.get(reward_key, []))
        if not api["_consume_contents"](save, costs):
            api["log"](f"[!] Rejected Teabreak/MakeDrinkV1: insufficient ingredients for recipe {recipe_id}")
            return response()
        api["apply_offline_rewards"](save, rewards)
        api["update_save_data"]({"inventory": save.get("inventory", {}),
                                 **api["offline_reward_updates"](save)})
        return response(encode_int(3, recipe_id), encode_int64_map(4, rewards))

    if method.endswith(".Teabreak/ServeDrinkV1"):
        bonds_master = {int(row["id"]): row for row in load("BattleCharacterBondMaster")}
        character_id = next((value for _, value in ints if value in bonds_master), 0)
        drink_ids = {int(item_id) for row in load("PuzzleDrinkMakingMaster")
                     for key in ("sLevelRewards", "aLevelRewards", "bLevelRewards")
                     for item_id in api["_content_counts"](row.get(key, []))}
        drink_id = next((value for field, value in ints if field != 1 and value in drink_ids), 0)
        character = bonds_master.get(character_id)
        drink = next((row for row in load("ItemMaster") if int(row["id"]) == drink_id), None)
        owned = any(int(row.get("id", 0)) == character_id and int(row.get("unlocked", True))
                    for row in save.get("characters", []))
        if not character or not drink or not owned:
            api["log"]("[!] Rejected Teabreak/ServeDrinkV1: unknown or unowned character/drink")
            return response()

        taste = next((kind for kind in ("favorite", "like", "normal")
                      if drink_id in character.get(kind + "Teabreak", [])), "normal")
        if not api["_consume_contents"](save, {drink_id: 1}):
            api["log"](f"[!] Rejected Teabreak/ServeDrinkV1: drink {drink_id} is not owned")
            return response()

        bonds = save.setdefault("bonds", {})
        bond = bonds.setdefault(str(character_id), {"bonds": 0, "talk_level": 1,
                                                     "created_at": now_ts})
        drink_exp = int(drink.get("exp", 0))
        if taste == "favorite":
            drink_exp = max(int(item.get("exp", 0)) for item in load("ItemMaster")
                            if int(item.get("id", 0)) in drink_ids)
        bond["bonds"] = int(bond.get("bonds", 0)) + drink_exp
        bond["updated_at"] = now_ts
        api["update_save_data"]({"inventory": save.get("inventory", {}), "bonds": bonds})
        return response(encode_int(3, character_id), encode_int(4, drink_id),
                        encode_int(5, drink_exp), encode_string(6, taste))

    if method.endswith(".Minigame/FinishTurtleGameV1"):
        turtle_ids = {int(row["id"]) for row in load("AdvTurtleGameMaster")}
        character_id = next((value for _, value in ints if value in turtle_ids), 0)
        puzzle = next((row for row in load("PuzzleExploreMaster")
                       if int(row.get("typeId", 0)) == 13 and
                       int(row.get("battleCharacterMasterId", 0)) == character_id), None)
        owned = any(int(row.get("id", 0)) == character_id and int(row.get("unlocked", True))
                    for row in save.get("characters", []))
        if not character_id or not puzzle or not owned:
            api["log"]("[!] Rejected Minigame/FinishTurtleGameV1: unknown or unowned character")
            return response()

        progress = save.setdefault("progress", {})
        state = progress.get("turtle_game")
        if not isinstance(state, dict):
            state = progress["turtle_game"] = {}
        claimed = state.get("claimed_rewards")
        if not isinstance(claimed, list):
            claimed = state["claimed_rewards"] = []
        puzzle_id = int(puzzle["id"])
        first = (api["_content_counts"](puzzle.get("firstRewards", []))
                 if puzzle_id not in claimed else {})
        win = bool(next((value for field, value in ints if field != 1), 1))
        rewards = api["_content_counts"](puzzle.get("winRewards" if win else "loseRewards", []))
        response_first = dict(first)
        bond_gain = first.pop(121000002, 0)
        if bond_gain:
            bond = save.setdefault("bonds", {}).setdefault(str(character_id), {
                "bonds": 0, "talk_level": 1, "created_at": now_ts,
            })
            bond["bonds"] = int(bond.get("bonds", 0)) + bond_gain
            bond["updated_at"] = now_ts
        api["apply_offline_rewards"](save, first, rewards)
        if puzzle_id not in claimed:
            claimed.append(puzzle_id)
        updates = {"progress": progress, **api["offline_reward_updates"](save)}
        if save.get("bonds"):
            updates["bonds"] = save["bonds"]
        api["update_save_data"](updates)
        return response(encode_int64_map(3, rewards), encode_int64_map(4, response_first))

    if "Finish" in method and (".Puzzle/" in method or ".Minigame/" in method):
        table_name, level_id = _minigame_level(method, {value for _, value in ints}, load)
        if not table_name or not level_id:
            api["log"](f"[!] Rejected {method}: unknown minigame or level")
            return response()
        puzzle = next((row for row in load("PuzzleExploreMaster")
                       if int(row.get("id", 0)) == level_id), None)
        state = save.get("minigames")
        if not isinstance(state, dict):
            state = save["minigames"] = {}
        claimed = state.setdefault("claimed_first_clear", [])
        completed = state.setdefault("completed", [])
        key = f"{table_name}:{level_id}"
        rewards = {}
        if key not in claimed:
            rewards = (api["_content_counts"](puzzle.get("firstRewards", [])) if puzzle else {})
            # shortcut: grant 1000 coins when no first-clear reward is configured, replace when per-game rewards are recovered.
            rewards = rewards or {106000001: 1000}
            api["apply_offline_rewards"](save, rewards)
            claimed.append(key)
        if key not in completed:
            completed.append(key)
        updates = {"minigames": state, **api["offline_reward_updates"](save)}
        api["update_save_data"](updates)
        return response(encode_int(3, level_id), encode_int64_map(4, rewards))

    return response()
