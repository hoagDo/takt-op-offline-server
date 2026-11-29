from . import storage
from .protocol import encode_int, encode_string, protobuf_fields


def _local_mails(save, uid, now_ts):
    mails = save.setdefault("mails", [])
    if not mails:
        mails.append({
            "id": "offline-welcome-1",
            "title": "Welcome, Conductor!",
            "content": "Your offline restoration starter gift is ready to collect.",
            "rewards": {"212000001": 5000, "110000001": 500, "115000001": 20},
            "read_at": 0,
            "claimed_at": 0,
            "created_at": now_ts,
            "updated_at": now_ts,
        })
        storage.update_save_data({"mails": mails})
    return mails


def _player_mail_proto(mail, uid):
    fields = (
        encode_string(1, str(uid)) + encode_string(2, str(mail["id"])) +
        encode_int(3, 1) + encode_string(4, "global_mail_sender") +
        encode_string(5, "takt op. Symphony") +
        encode_string(21, mail["title"]) + encode_string(22, mail["content"]) +
        encode_string(36, mail["title"]) + encode_string(37, mail["content"])
    )
    fields += b"".join(encode_string(27, f"{item_id}:{count}")
                       for item_id, count in mail["rewards"].items())
    fields += (
        encode_int(51, int(mail["created_at"])) +
        encode_int(52, int(mail.get("expires_at", mail["created_at"] + 30 * 86400))) +
        encode_int(61, int(mail["read_at"])) +
        encode_int(63, int(mail["claimed_at"])) +
        encode_int(91, int(mail["created_at"])) +
        encode_int(92, int(mail["updated_at"]))
    )
    return fields


def _read_mail(mail_id, save, uid, now_ts):
    try:
        mail_id = next(value.decode("utf-8") for field, wire, value in protobuf_fields(mail_id)
                       if field == 1 and wire == 2)
    except (StopIteration, UnicodeDecodeError):
        return []
    mails = _local_mails(save, uid, now_ts)
    mail = next((item for item in mails if item["id"] == mail_id), None)
    if mail is None:
        return []
    mail["read_at"] = mail["read_at"] or now_ts
    mail["updated_at"] = now_ts
    storage.update_save_data({"mails": mails})
    return [mail]


def _claim_mail_rewards(request, save, uid, now_ts, claim_all=False):
    mails = _local_mails(save, uid, now_ts)
    try:
        mail_id = next(value.decode("utf-8") for field, wire, value in protobuf_fields(request)
                       if field == 1 and wire == 2)
    except (StopIteration, UnicodeDecodeError):
        mail_id = None
    claimed, rewards = [], {}
    for mail in mails:
        if mail["claimed_at"] or (not claim_all and mail["id"] != mail_id):
            continue
        mail["claimed_at"] = now_ts
        mail["read_at"] = mail["read_at"] or now_ts
        mail["updated_at"] = now_ts
        mail_rewards = {int(item_id): int(count) for item_id, count in mail["rewards"].items()}
        storage.apply_offline_rewards(save, mail_rewards)
        for item_id, count in mail_rewards.items():
            rewards[item_id] = rewards.get(item_id, 0) + count
        claimed.append(mail)
    if claimed:
        storage.update_save_data({"mails": mails, **storage.offline_reward_updates(save)})
    return claimed, rewards
