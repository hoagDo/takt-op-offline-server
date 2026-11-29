"""Compatibility entry point for the modular offline server."""
from server_core import app, config, protocol, rpc_api, storage
from server_core.config import (ADB_PATH, AUTH_BRIDGE_PATH, BASE_DIR, CERT_FILE, DEVICE_SERIAL, FRIDA_PATH,
                                FRIDA_SERVER_PATH, GAME_PACKAGE, GRPC_INSECURE_PORT, GRPC_SSL_PORT, HTTP_PORT,
                                HTTPS_PORT, KEY_FILE, LOG_FILE, MASTERDATA_DIR, OFFLINE_SERVER_TIME_DEFAULT,
                                SAVE_FILE, server_timestamp)
from api.http_api import OfflineGameHandler, ThreadedHTTPServer, ThreadedHTTPSServer
from server_core.protocol import (BOOTSTRAP_COMMON_KEY, battle_deck_attrs_response, decode_varint, encode_int,
                                  encode_int64_map, encode_player_target, encode_string, encode_varint,
                                  make_encrypted_password, pack, parse_server_token, protobuf_fields, repeated_ints, unpack)
from server_core.rpc_api import TakashoGenericRpcHandler
from server_core.storage import load_master_rows, load_save_data, log, update_save_data, validate_masterdata
from offline_roster import OFFLINE_CHARACTER_IDS, client_character_id

if __name__ == "__main__":
    app.main()
