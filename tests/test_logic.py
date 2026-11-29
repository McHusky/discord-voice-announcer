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
            ((101, "switched"), (202, "joined")),
        )

    def test_mute_and_deafen_change(self):
        self.assertEqual(plan_channel_events(101, 101), ())

    def test_leaves_disabled(self):
        self.assertEqual(plan_channel_events(101, None, False), ())
        self.assertEqual(plan_channel_events(101, 202, False), ((202, "joined"),))

    def test_join_only(self):
        self.assertEqual(plan_channel_events(None, 202, announce_mode="join"), ((202, "joined"),))
        self.assertEqual(plan_channel_events(101, None, announce_mode="join"), ())
        self.assertEqual(plan_channel_events(101, 202, announce_mode="join"), ((202, "joined"),))

    def test_leave_only(self):
        self.assertEqual(plan_channel_events(None, 202, announce_mode="leave"), ())
        self.assertEqual(plan_channel_events(101, None, announce_mode="leave"), ((101, "left"),))
        self.assertEqual(plan_channel_events(101, 202, announce_mode="leave"), ((101, "switched"),))
        self.assertEqual(plan_channel_events(101, None, False, "leave"), ((101, "left"),))

    def test_invalid_mode(self):
        with self.assertRaises(ValueError):
            plan_channel_events(None, 1, announce_mode="oops")

    def test_no_channel(self):
        self.assertEqual(plan_channel_events(None, None), ())


if __name__ == "__main__":
    unittest.main()
