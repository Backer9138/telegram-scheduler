import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class PackagingPolicyTests(unittest.TestCase):
    def test_portable_build_excludes_unused_network_modules(self):
        text = (ROOT / "packaging" / "build_portable.ps1").read_text(encoding="utf-8")
        self.assertIn("'--exclude-module', 'PySide6.QtNetwork'", text)
        self.assertIn("'--exclude-module', 'PySide6.QtNetworkAuth'", text)
        self.assertIn("qtuiotouchplugin.dll", text)
        self.assertIn("Qt6Network.dll", text)
        self.assertIn("packaging\\firewall_block.ps1", text)

    def test_firewall_helper_is_targeted_and_block_only(self):
        text = (ROOT / "packaging" / "firewall_block.ps1").read_text(encoding="utf-8")
        self.assertIn("TelegramScheduler Inbound Block (GUI)", text)
        self.assertIn("TelegramScheduler Inbound Block (CLI)", text)
        self.assertIn("-Direction Inbound -Action Block", text)
        self.assertIn("SupportsShouldProcess", text)
        self.assertNotIn("Set-NetFirewallProfile", text)
        self.assertNotIn("NotifyOnListen", text)
        self.assertNotIn("-Action Allow", text)
        self.assertIn("Join-Path $PSScriptRoot 'TelegramScheduler.exe'", text)

    def test_readmes_document_firewall_and_smartscreen(self):
        for name in ("README.md", "README.zh-CN.md", "README.en.md"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertIn("firewall_block.ps1", text)
            self.assertIn("SmartScreen", text)
            self.assertIn("firewall", text.lower())


if __name__ == "__main__":
    unittest.main()
