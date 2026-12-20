from __future__ import annotations

import json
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
            self.assertIn("notify.mobile_app_", action["action"])
            self.assertIn("repeat.item.split", action["action"])
            self.assertIn("replace('mobile_app_', '')", action["action"])
            self.assertIn("channel", action["data"]["data"])
            self.assertIn("group", action["data"]["data"])
            self.assertIn("notification_icon", action["data"]["data"])
            self.assertIn("notification_icon_color", action["data"]["data"])
            self.assertIn("color", action["data"]["data"])
        self.assertIn("image", poster_data["data"]["data"])
        self.assertNotIn("image", plain_data["data"]["data"])
        for action in (poster_data, plain_data):
            self.assertIn("url", action["data"]["data"])
            self.assertIn("clickAction", action["data"]["data"])

    def test_mobile_item_url_template_uses_content_id_and_type(self):
        mobile_input = self.blueprint["blueprint"]["input"]["mobile_click_url"]
        self.assertIn("{content_id}", mobile_input["description"])
        self.assertIn("{media_type}", mobile_input["description"])

        variables = next(
            action["variables"]
            for action in self.blueprint["actions"]
            if "variables" in action
            and "mobile_click_url" in action["variables"]
        )
        self.assertIn("{content_id}", variables["mobile_click_url"])
        self.assertIn("{media_type}", variables["mobile_click_url"])

    def test_tv_position_is_exposed_and_passed_to_service(self):
        position_input = self.blueprint["blueprint"]["input"]["tv_position"]
        self.assertEqual(position_input["default"], "bottom-right")
        self.assertEqual(
            position_input["selector"]["select"]["options"],
            ["bottom-right", "bottom-left", "top-right", "top-left", "center"],
        )

        tv_action = next(
            choice["sequence"][0]
            for action in self.blueprint["actions"]
            for choice in action.get("choose", [])
            if choice.get("sequence")
            and choice["sequence"][0].get("action") == "silo.send_tv_notification"
        )
        self.assertEqual(tv_action["data"]["position"], "{{ tv_position }}")

        integration_init = (
            Path(__file__).parent.parent
            / "custom_components"
            / "silo"
            / "__init__.py"
        )
        with integration_init.open(encoding="utf-8") as init_file:
            service_schema = init_file.read()
        self.assertIn(
            'vol.Optional("position", default="bottom-right")',
            service_schema,
        )

    def test_tv_transparency_uses_nfandroidtv_supported_values(self):
        transparency_input = self.blueprint["blueprint"]["input"]["tv_transparency"]
        self.assertEqual(transparency_input["default"], 0)
        self.assertEqual(
            [
                option["value"]
                for option in transparency_input["selector"]["select"]["options"]
            ],
            ["0", "25", "50", "75", "100"],
        )

        tv_action = next(
            choice["sequence"][0]
            for action in self.blueprint["actions"]
            for choice in action.get("choose", [])
            if choice.get("sequence")
            and choice["sequence"][0].get("action") == "silo.send_tv_notification"
        )
        self.assertEqual(
            tv_action["data"]["transparency"],
            "{{ tv_transparency | int(0) }}",
        )

    def test_tv_action_has_developer_tools_metadata(self):
        component_dir = (
            Path(__file__).parent.parent / "custom_components" / "silo"
        )
        with (component_dir / "services.yaml").open(encoding="utf-8") as services_file:
            services = yaml.safe_load(services_file)

        action = services["send_tv_notification"]
        self.assertIn("entity_id", action["fields"])
        self.assertIn("title", action["fields"])
        self.assertIn("message", action["fields"])
        self.assertIn("position", action["fields"])
        self.assertEqual(action["fields"]["position"]["default"], "bottom-right")
        self.assertEqual(
            action["fields"]["entity_id"]["selector"]["entity"]["domain"],
            "notify",
        )
        self.assertTrue(
            action["fields"]["entity_id"]["selector"]["entity"]["multiple"]
        )

    def test_tv_action_has_localized_strings(self):
        component_dir = (
            Path(__file__).parent.parent / "custom_components" / "silo"
        )
        with (component_dir / "strings.json").open(encoding="utf-8") as strings_file:
            strings = json.load(strings_file)
        with (
            component_dir / "translations" / "en.json"
        ).open(encoding="utf-8") as translations_file:
            translations = json.load(translations_file)

        for metadata in (strings, translations):
            action = metadata["services"]["send_tv_notification"]
            self.assertEqual(action["name"], "Send TV notification")
            self.assertIn("entity_id", action["fields"])
            self.assertIn("position", action["fields"])


if __name__ == "__main__":
    unittest.main()
