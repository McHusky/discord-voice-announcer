import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class UnraidTemplateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = ET.parse(ROOT / "unraid-templates" / "discord-voice-announcer.xml").getroot()

    def test_container_values(self):
        self.assertEqual(self.root.tag, "Container")
        self.assertEqual(self.root.findtext("Repository"), "ghcr.io/mchusky/discord-voice-announcer:latest")
        self.assertEqual(self.root.findtext("Network"), "bridge")
        self.assertEqual(self.root.findtext("Privileged"), "false")

    def test_security_runtime(self):
        extras = self.root.findtext("ExtraParams")
        for keyword in ("--init", "--read-only", "--tmpfs /tmp:", "--log-driver=local", "--log-opt max-size=10m", "--cap-drop=ALL", "--security-opt=no-new-privileges:true"):
            with self.subTest(keyword=keyword):
                self.assertIn(keyword, extras)

    def test_no_ports_or_volumes(self):
        self.assertIsNone(self.root.find("Port"))
        self.assertIsNone(self.root.find("Volume"))

    def test_required_variables(self):
        configs = {elem.get("Target"): elem for elem in self.root.findall("Config")}
        self.assertEqual(configs["DISCORD_TOKEN_JOIN"].get("Mask"), "true")
        self.assertEqual(configs["DISCORD_TOKEN_JOIN"].get("Required"), "true")
        self.assertEqual(configs["GUILD_ID"].get("Required"), "true")
        self.assertEqual(configs["TTS_VOICE"].get("Default"), "en-US-JennyNeural")
        self.assertEqual(configs["DISCORD_TOKEN_LEAVE"].get("Mask"), "true")
        self.assertEqual(configs["DISCORD_TOKEN_LEAVE"].get("Required"), "true")

    def test_single_paired_template(self):
        self.assertFalse((ROOT / "unraid-templates" / "discord-voice-announcer-leave.xml").exists())
        configs = {c.get("Target"): c for c in self.root.findall("Config")}
        self.assertNotIn("ANNOUNCE_MODE", configs)
        self.assertEqual(configs["LOG_LEVEL"].get("Default"), "INFO")
        self.assertEqual(self.root.findtext("Name"), "discord-voice-announcer")

    def test_consistent_pair_tokens_across_deployment_files(self):
        # Both deployment paths must use the same variable names as config.py.
        configs = {node.get("Target") for node in self.root.findall("Config")}
        compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
        example = (ROOT / ".env.example").read_text(encoding="utf-8")
        config_source = (ROOT / "config.py").read_text(encoding="utf-8")
        for key in ("DISCORD_TOKEN_JOIN", "DISCORD_TOKEN_LEAVE"):
            self.assertIn(key, configs)
            self.assertIn(f"      {key}: ${{{key}:?", compose)
            self.assertIn(f"{key}=", example)
            self.assertIn(f'"{key}"', config_source)
        self.assertNotIn("ANNOUNCE_MODE", configs)
        self.assertNotIn("ANNOUNCE_MODE:", compose)
        self.assertNotIn("DISCORD_TOKEN:", compose)

    def test_moderator_move_deployment_complete(self):
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        workflow = (ROOT / ".github/workflows/docker-publish.yml").read_text(encoding="utf-8")
        self.assertIn("move_audit.py", dockerfile)
        self.assertIn("move_audit.py", workflow)
        self.assertIn("View Audit Log", self.root.findtext("Requires"))
        self.assertTrue((ROOT / "move_audit.py").is_file())

    def test_all_files_present(self):
        for file_name in ("Dockerfile", "compose.yaml", "README.md", "UNRAID_SETUP_DE.md", "LICENSE", "icon.png", ".github/workflows/docker-publish.yml"):
            self.assertTrue((ROOT / file_name).exists(), file_name)


if __name__ == "__main__":
    unittest.main()
