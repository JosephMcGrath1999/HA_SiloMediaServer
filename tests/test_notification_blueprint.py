from __future__ import annotations

from pathlib import Path
import unittest

import yaml


class EventNotificationBlueprintTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class BlueprintLoader(yaml.SafeLoader):
            pass

        BlueprintLoader.add_constructor(
            "!input",
            lambda loader, node: loader.construct_scalar(node),
        )
        blueprint_path = (
            Path(__file__).parent.parent
            / "blueprints"
            / "automation"
            / "silo_media_server"
            / "event_notifications.yaml"
        )
        with blueprint_path.open(encoding="utf-8") as blueprint_file:
            cls.blueprint = yaml.load(blueprint_file, Loader=BlueprintLoader)

    def test_mobile_destinations_accept_multiple_companion_notify_entities(self):
        mobile_input = self.blueprint["blueprint"]["input"]["mobile_notify_targets"]
        selector = mobile_input["selector"]["entity"]

        self.assertEqual(selector["domain"], "notify")
        self.assertEqual(selector["integration"], "mobile_app")
        self.assertTrue(selector["multiple"])
        self.assertEqual(mobile_input["default"], [])

    def test_each_mobile_destination_gets_styled_notification(self):
        mobile_repeat = next(
            action["repeat"]
            for action in self.blueprint["actions"]
            if "repeat" in action
        )
        self.assertEqual(
            mobile_repeat["for_each"], "{{ mobile_notify_targets }}"
        )
        sends = mobile_repeat["sequence"][0]["choose"]

        self.assertEqual(len(sends), 1)
        poster_data = sends[0]["sequence"][0]
        plain_data = mobile_repeat["sequence"][0]["default"][0]
        for action in (poster_data, plain_data):
            self.assertEqual(action["action"], "{{ repeat.item }}")
            self.assertIn("channel", action["data"]["data"])
            self.assertIn("group", action["data"]["data"])
            self.assertIn("notification_icon", action["data"]["data"])
            self.assertIn("notification_icon_color", action["data"]["data"])
            self.assertIn("color", action["data"]["data"])
        self.assertIn("image", poster_data["data"]["data"])
        self.assertNotIn("image", plain_data["data"]["data"])


if __name__ == "__main__":
    unittest.main()
