import unittest

from logic import plan_channel_events


class AnnouncementsTest(unittest.TestCase):
    def test_join(self):
        self.assertEqual(plan_channel_events(None, 101), ((101, "joined"),))

    def test_leave(self):
        self.assertEqual(plan_channel_events(101, None), ((101, "left"),))

    def test_move(self):
        self.assertEqual(
            plan_channel_events(101, 202),
            ((101, "left"), (202, "joined")),
        )

    def test_mute_and_deafen_change(self):
        self.assertEqual(plan_channel_events(101, 101), ())

    def test_leaves_disabled(self):
        self.assertEqual(plan_channel_events(101, None, False), ())
        self.assertEqual(plan_channel_events(101, 202, False), ((202, "joined"),))

    def test_no_channel(self):
        self.assertEqual(plan_channel_events(None, None), ())


if __name__ == "__main__":
    unittest.main()
