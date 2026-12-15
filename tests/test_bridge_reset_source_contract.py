from pathlib import Path
import re
import unittest


SOURCE = Path(__file__).resolve().parents[1] / "tools" / "bridge_src" / "AIBridge.cs"


class BridgeResetSourceContract(unittest.TestCase):
    def test_reset_hides_message_box_before_native_restart(self):
        source = SOURCE.read_text(encoding="utf-8")
        match = re.search(r"static string ResetBoard\(\)(.*?)\n        }", source, re.S)
        self.assertIsNotNone(match, "ResetBoard implementation should exist")
        body = match.group(1)
        hide = body.index('FindAnywhere("MessageBoxOverlay")')
        restart = body.index('restart.Invoke(player, null)')
        self.assertLess(hide, restart)
        self.assertIn("overlay.Visible = false", body)
        self.assertIn("InvalidateRound()", body[restart:])


if __name__ == "__main__":
    unittest.main()
