import unittest

from config import load_settings, parse_bool, parse_channel_ids, parse_discord_id


MINIMUM_ENV = {"DISCORD_TOKEN": "not-a-real-token", "GUILD_ID": "123456789012345678"}


class ConfigTests(unittest.TestCase):
    def test_defaults(self):
        settings = load_settings(MINIMUM_ENV)
        self.assertEqual(settings.guild_id, 123456789012345678)
        self.assertEqual(settings.channel_ids, frozenset())
        self.assertTrue(settings.announce_leaves)
        self.assertEqual(settings.voice, "en-US-JennyNeural")
        self.assertEqual(settings.rate, "-5%")
        self.assertEqual(settings.log_level, "WARNING")

    def test_legacy_discord_guild_id(self):
        settings = load_settings({"DISCORD_TOKEN": "test", "DISCORD_GUILD_ID": "42"})
        self.assertEqual(settings.guild_id, 42)

    def test_channel_list(self):
        self.assertEqual(parse_channel_ids(" 1, 2 ,1 "), frozenset({1, 2}))

    def test_reject_invalid_ids(self):
        for value in ("", "0", "-3", "x", "1.5"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_discord_id(value, "GUILD_ID")
        for value in ("1,", ",1", "1,,2", "0", "a"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_channel_ids(value)

    def test_reject_missing_token(self):
        with self.assertRaises(ValueError):
            load_settings({"GUILD_ID": "123"})
        with self.assertRaises(ValueError):
            load_settings({"GUILD_ID": "123", "DISCORD_TOKEN": "YOUR_BOT_TOKEN"})

    def test_bool(self):
        self.assertFalse(parse_bool("False", "TEST"))
        self.assertTrue(parse_bool("yes", "TEST"))
        with self.assertRaises(ValueError):
            parse_bool("probably", "TEST")

    def test_custom_config(self):
        values = {**MINIMUM_ENV,
                  "VOICE_CHANNEL_IDS": "11,22",
                  "ANNOUNCE_LEAVES": "false",
                  "TTS_VOICE": "en-GB-SoniaNeural",
                  "TTS_RATE": "+10%",
                  "TTS_TIMEOUT_SECONDS": "15",
                  "LOG_LEVEL": "INFO"}
        config = load_settings(values)
        self.assertEqual(config.channel_ids, frozenset({11, 22}))
        self.assertFalse(config.announce_leaves)
        self.assertEqual(config.rate, "+10%")
        self.assertEqual(config.tts_timeout, 15)

    def test_invalid_tts_values(self):
        for key, value in (("TTS_RATE", "5"), ("TTS_RATE", "-120%"),
                           ("TTS_VOICE", ""), ("TTS_TIMEOUT_SECONDS", "0"),
                           ("TTS_TIMEOUT_SECONDS", "abc"), ("LOG_LEVEL", "nope")):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                load_settings({**MINIMUM_ENV, key: value})


if __name__ == "__main__":
    unittest.main()
