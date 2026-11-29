import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from server_core import client_bootstrap


class ClientBootstrapTests(unittest.TestCase):
    def test_retries_the_configured_mumu_serial_after_adb_daemon_start(self):
        state_calls = 0
        connect_calls = 0
        serial = client_bootstrap.DEVICE_SERIAL

        def fake_adb(*args, **kwargs):
            nonlocal state_calls
            if args == ("get-state",):
                state_calls += 1
                if state_calls < 3:
                    return SimpleNamespace(
                        returncode=1,
                        stdout="",
                        stderr=(
                            "* daemon not running; starting now at tcp:5037\n"
                            "* daemon started successfully\n"
                            f"error: device '{serial}' not found"
                        ) if state_calls == 1 else f"error: device '{serial}' not found",
                    )
                return SimpleNamespace(returncode=0, stdout="device\n", stderr="")
            if args[:3] == ("shell", "su", "-c") and args[3].startswith("iptables "):
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            if args == ("shell", "test -f /data/local/tmp/re.zyg.fri/config.json && echo yes"):
                return SimpleNamespace(returncode=1, stdout="", stderr="")
            if args == ("shell", "pidof", "frida-server"):
                return SimpleNamespace(returncode=0, stdout="123\n", stderr="")
            if args == ("shell", "pidof", client_bootstrap.GAME_PACKAGE):
                return SimpleNamespace(returncode=0, stdout="456\n", stderr="")
            raise AssertionError(f"Unexpected ADB call: {args!r}")

        def fake_connect(command, **kwargs):
            nonlocal connect_calls
            self.assertEqual(command, [client_bootstrap.ADB_PATH, "connect", serial])
            self.assertEqual(kwargs["timeout"], 3)
            connect_calls += 1
            if connect_calls == 1:
                return SimpleNamespace(returncode=1, stdout="", stderr="device not found")
            return SimpleNamespace(returncode=0, stdout=f"connected to {serial}", stderr="")

        process = SimpleNamespace(poll=lambda: None)
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(client_bootstrap.os.path, "isfile", return_value=True),
                patch.object(client_bootstrap, "adb", side_effect=fake_adb),
                patch.object(client_bootstrap.subprocess, "run", side_effect=fake_connect),
                patch.object(client_bootstrap.subprocess, "Popen", return_value=process),
                patch.object(client_bootstrap.time, "sleep"),
                patch.object(client_bootstrap, "LOG_FILE", str(Path(directory) / "server.log")),
                patch.object(client_bootstrap, "AUTH_BRIDGE_PATH", str(Path(directory) / "bridge.js")),
                patch.object(client_bootstrap, "log"),
            ):
                result = client_bootstrap.start_game_bridge()

        self.assertIs(result, process)
        self.assertEqual(state_calls, 3)
        self.assertEqual(connect_calls, 2)


if __name__ == "__main__":
    unittest.main()
