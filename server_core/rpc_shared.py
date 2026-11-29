def _content_counts(entries):
    costs = {}
    for entry in entries or []:
        if not entry:
            continue
        item_id, count = map(int, entry.split(":", 1))
        if item_id <= 0 or count < 0:
            raise ValueError(f"invalid content requirement {entry}")
        if count == 0:
            continue
        costs[item_id] = costs.get(item_id, 0) + count
    return costs


def _consume_contents(save, costs):
    items = save.setdefault("inventory", {}).setdefault("items", [])
    owned = {int(item.get("id", 0)): item for item in items}
    player = save.get("player", {})
    wallet_fields = {
        106000001: "coins",
        201000001: "paid_gems", 202000001: "free_gems",
        211000001: "paid_stones", 212000001: "free_stones",
    }
    aggregate_wallets = {
        107000001: ("free_gems", "paid_gems"),
        108000001: ("free_stones", "paid_stones"),
    }
    wallet_updates = {}
    item_updates = {}
    for item_id, count in costs.items():
        item_id, count = int(item_id), int(count)
        if item_id <= 0 or count <= 0:
            return False
        if item_id in aggregate_wallets:
            free_field, paid_field = aggregate_wallets[item_id]
            free = wallet_updates.get(free_field, int(player.get(free_field, 0)))
            paid = wallet_updates.get(paid_field, int(player.get(paid_field, 0)))
            from_free = min(free, count)
            from_paid = count - from_free
            if paid < from_paid:
                return False
            wallet_updates[free_field] = free - from_free
            wallet_updates[paid_field] = paid - from_paid
        elif item_id in wallet_fields:
            field = wallet_fields[item_id]
            balance = wallet_updates.get(field, int(player.get(field, 0)))
            if balance < count:
                return False
            wallet_updates[field] = balance - count
        else:
            item = owned.get(item_id)
            balance = item_updates.get(item_id, int(item.get("count", 0)) if item else 0)
            if balance < count:
                return False
            item_updates[item_id] = balance - count

    for field, balance in wallet_updates.items():
        player[field] = balance
    for item_id, balance in item_updates.items():
        owned[item_id]["count"] = balance
    if wallet_updates:
        save["player"] = player
    return True
