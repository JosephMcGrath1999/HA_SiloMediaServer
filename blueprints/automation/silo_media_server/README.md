# Silo Media Server - Event Notifications

This Home Assistant blueprint sends notifications for events reported by the
Silo Media Server integration. It can notify a mobile device through the
Home Assistant Companion App and one or more Android TV or Fire TV devices
through `notify` entities.

## Requirements

- Home Assistant 2024.12 or newer
- The Silo Media Server integration configured with an API key
- A **Silo Events** event entity created by the integration
- Android and TV notifications require the relevant integrations and notification
  platforms:
  - Mobile: Home Assistant Companion App integration
  - Android TV / Fire TV: the Notification for Android TV integration and
    its `notify` entities

The blueprint does not require the Android TV integration unless TV
destinations are selected. Mobile-only notifications continue to work on the
minimum supported Home Assistant version. The styled
`nfandroidtv.send_message` action was added in Home Assistant 2026.10; on older
versions the blueprint uses a matching legacy `notify` service when available,
or sends a text-only notification through the selected notify entities.

Catalog events may require an administrator monitoring key. Request and release
notifications require the selected Silo profile to have notification permissions.

## Import and create an automation

[Import this blueprint](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2FJosephMcGrath1999%2FHA_SiloMediaServer%2Fmain%2Fblueprints%2Fautomation%2Fsilo_media_server%2Fevent_notifications.yaml)

After importing:

1. Open **Settings > Automations & scenes > Blueprints**.
2. Select **Silo Media Server - Event Notifications**.
3. Select **Create Automation**.
4. Choose the Silo Events entity and configure the notification destinations.
5. Save and enable the automation.

You can also copy [the blueprint YAML](./event_notifications.yaml) into
`config/blueprints/automation/silo_media_server/` and restart Home Assistant.

## Configuration

| Input | Description |
|---|---|
| Silo Events entity | The Silo Events entity whose realtime or polling-fallback events trigger notifications. |
| Events to notify about | One or more Silo event types to handle. The default includes media added, request fulfilled, and episode available. |
| Mobile notification destinations | One or more Android Home Assistant Companion App notify entities. Leave empty to disable mobile notifications. |
| Mobile notification item URL | Optional Silo item URL template opened on tap. Use `{content_id}` and `{media_type}` placeholders. |
| Attach poster artwork | Adds a poster image to supported mobile and TV notifications. |
| Mobile notification channel | Android notification channel name. |
| Mobile notification group prefix | Prefix used for separate Android notification groups for movies and TV. |
| Custom notification icon | Optional MDI icon, such as `mdi:bell`. When empty, an event-specific icon is used. |
| Custom notification colour | Optional Android notification colour. When empty, an event-specific colour is used. |
| TV notification destinations | One or more `notify` entities, such as `notify.living_room_tv`. |
| TV notification background colour | Background colour used for Android TV / Fire TV notifications. |
| TV notification font size | Font size used for Android TV / Fire TV notifications. |
| TV notification transparency | Background transparency: 0%, 25%, 50%, 75%, or 100% (the values supported by NFAndroidTV). |
| TV notification position | Screen location for the popup: bottom-right, bottom-left, top-right, top-left, or center. |
| Custom notification title | Optional title that replaces the automatically generated title. |
| Custom notification message | Optional message that replaces the automatically generated message. |

After updating the blueprint, edit existing automations and select their mobile
notify entities again. The previous single-device selection cannot be carried
over to the new multi-destination input.

## Supported events

The blueprint can handle:

- Media added
- Media removed
- Media files changed
- Media metadata updated
- Request submitted
- Request approved
- Request declined
- Request fulfilled
- Episode available
- Watchlist available
- Other notification
- Unclassified event

When an episode is added, the blueprint uses episode details such as season,
episode, series title, and poster artwork. It suppresses the separate parent
series event that can accompany an episode addition to prevent duplicate
notifications.

## Notification behavior

- Notifications use the media title, episode code, and episode title when
  available.
- Mobile notifications are sent to every selected Companion App notify entity.
- Movie notifications and TV notifications are placed in separate Android
  notification groups.
- The mobile notification includes poster artwork when the selected event has
  one and **Attach poster artwork** is enabled.
- Mobile notifications open the configured item URL when tapped. The URL must
  match a route on your Silo server or app; an installed app opens it only if
  that app supports claiming the link.
- TV notifications use the configured background colour, font size, and
  transparency and popup position. They include poster artwork when available.
  Position is supported by the native NFAndroidTV action; notify integrations
  used as fallbacks may ignore it.
- TV poster downloads are written temporarily to Home Assistant's configured
  local media source and removed after the notification action completes. No
  Downloader integration or extra directory input is required. If the poster
  cannot be downloaded or verified, the TV notification is sent without it.
- If `local` is not a configured media source, the blueprint uses the only
  configured source when there is exactly one. With multiple custom media
  sources and no `local` source, TV notifications are sent without artwork.
- If no TV destinations are selected, the blueprint does not call any TV
  notification action and does not download poster artwork for TVs.
- If a custom title or message is configured, it replaces the generated value
  for both mobile and TV notifications.

## Troubleshooting

- **No events arrive:** confirm that the Silo Events entity exists and that the
  selected API key has access to the required event channel. The integration
  uses a catalog-polling fallback when realtime event capabilities are unavailable.
- **Request or release events are missing:** confirm notification permissions
  for the selected Silo profile.
- **Mobile notifications do not appear:** select a Companion App device and
  verify notification permissions and channel settings on the Android device.
- **TV notifications do not appear:** confirm that the Notification for Android
  TV integration is configured and that each selected destination is a valid
  `notify` entity.
- **No poster appears:** verify that the event includes poster details and that
  the poster URL is reachable from Home Assistant.
