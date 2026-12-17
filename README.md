# ha-silo

Home Assistant integration for [Silo Media Server](https://github.com/Silo-Server/silo-server).

<p align="center">
  <img src="custom_components/silo/brand/icon.png" alt="Silo logo" width="160">
</p>

![HACS Custom Repository](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)
![Home Assistant](https://img.shields.io/badge/Home%20Assistant-Custom%20Integration-41BDF5.svg)

## Overview

`ha-silo` connects a Silo Media Server to Home Assistant so you can monitor the
server, library, registered devices, and playback activity from a single integration.

The integration uses Silo's native `/api/v2` API with API-key authentication and
async `aiohttp` requests. It also uses Home Assistant's config and options flows,
data update coordinator, device registry, entity registry, and reauthentication.
Its logo is bundled in the Home Assistant custom-integration brand directory and
is displayed by Home Assistant 2026.3 and newer.

## Current features

- Silo server UI configuration
- API-key validation and reauthentication
- Configurable polling interval
- Server availability binary sensor
- Movie and TV-series catalog and library count sensors
- Episode and per-library item counts
- Active playback-session count, playback state, session details, and stream
  progress
- Last-added movie, series, episode, and media title, with the latest five
  additions as attributes
- Watchlist and favourites counts
- Server realtime-monitoring enabled binary sensor and per-library monitoring
  status sensors
- Per-library enabled and configured realtime-monitoring binary sensors
- Enabled/disabled library totals, highest available resolution, and last
  completed scan timestamps
- Server health and build information, API error count, library storage/file
  totals, playback insights, profile viewing-statistics count, and recent watch
  history
- Download status and preparation metrics, background job counts, scan status,
  and per-library scan queues
- API response time and last successful API update
- Silo event entity for new/removed media, file changes, request lifecycle
  notifications, and profile release notifications. Media events include
  `media_name`, `poster_url`, and `episode_name` when available.
- Optional upcoming movie and episode calendar sensors with release attributes
- Library discovery
- Native Home Assistant Media browser for movies, TV shows, collections, and
  recently added content, including artwork and paginated catalog browsing
- Media Source search for movies and TV shows on Home Assistant versions that
  support native Media Source search
- Session and device endpoint discovery
- Device and library entities in the Home Assistant device registry

## Planned features

- Release notifications
- Registered Silo device-to-HASS entity mapping
- Realtime playback lifecycle events
- Media-player playback controls
- Initiating playback on compatible Silo clients
- Library scans and metadata refresh services
- Per-quality media statistics and detailed storage breakdowns, where supported

## Requirements

- A running Silo Media Server
- A Silo API key
- Home Assistant 2024.12 or newer
- HACS, or a manual installation under `custom_components`

Use an administrator API key for administrative monitoring, devices, active
sessions, library scanning, and server health. Other API operations follow Silo's
account, profile, role, and scope permissions.

## Installation

### HACS

1. Open HACS in Home Assistant.
2. Open **Integrations**.
3. Search for **Silo Media Server** and download it.
4. Restart Home Assistant.
5. Go to **Settings > Devices & services**, then **Add integration**.

Until this repository is included in the HACS default store, add it through
**HACS > Integrations > Custom repositories** using this repository URL and
select **Integration** as the category.

### Manual installation

1. Download or clone this repository.
2. Copy `custom_components/silo` into your Home Assistant
   `config/custom_components/` directory.
3. Restart Home Assistant.
4. Add **Silo Media Server** through **Settings > Devices & services**.

## Configuration

Enter:

- Your Silo server URL, including `http://` or `https://`
- Your Silo API key
- The Silo profile to use when prompted (selected automatically when the key
  can access only one profile)

You can update the API key and server URL through reconfiguration or
reauthentication. The integration also provides options for polling, calendar
support, and advanced diagnostics. Enable **Advanced diagnostics** in the
integration's Configure options to add the API response time and last successful
API update sensors. Operational monitoring entities are categorized as
diagnostics in Home Assistant.

API keys begin with `sa_` and act as the account or profile that owns them.
Keys have the same role and scope restrictions as that account. The integration
discovers profiles through `/api/v2/profiles` and sends the selected profile ID
in `X-Profile-Id` on subsequent requests.

The Silo Events entity listens to the Silo realtime socket. New-media catalog
events require an administrator monitoring key; request and release
notifications require the selected profile's notification permissions.

## Automation blueprints

- [Silo Media Server - Event Notifications](./blueprints/automation/silo_media_server/README.md)
  sends mobile and Android TV / Fire TV notifications for Silo catalog, request,
  episode, and watchlist events.

## Supported API areas

| Area | Status |
|---|---|
| Authentication and account validation | Confirmed |
| Library discovery | Confirmed |
| Catalog, movies, series, and episodes | Confirmed |
| Collections and recently added content | Confirmed |
| Calendar and upcoming releases | Confirmed |
| Registered devices | Confirmed |
| Active playback sessions | Confirmed |
| Session lifecycle realtime events | Confirmed |
| Playback plan and delivery capabilities | Confirmed |
| Library scanning and metadata refresh | Confirmed |
| Server health and diagnostics | Confirmed |

## Playback compatibility

Playback start creates a Silo playback decision and can return a playback plan.
It does not prove that every destination device can receive and execute that plan.

The integration therefore does not claim universal support for Android TV,
Chromecast, browsers, or other devices. Playback initiation and control will remain
capability-gated until a complete compatible client delivery flow is verified.

The native Media browser is browse-only for now. This integration does not yet
have a playback manager or Home Assistant player-to-Silo device capability
mapping, so catalog entries are not marked playable and media resolution fails
explicitly rather than creating a Silo session that may not be playable on the
selected destination. Artwork uses the short-lived URLs returned by Silo; the
integration API key is never added to an image URL.

## Development status

This project is under active development. The first implementation provides
configuration, validation, reauthentication, polling, server availability,
library discovery, and basic library/session sensors.

Feature availability can vary by Silo server version and API-key permissions.
The integration respects Silo's role and profile restrictions and handles
authentication, connection, and unavailable administrative endpoints separately.

## Statistics availability

Administrative statistics use Silo's documented `/api/v2` endpoints and are
available only when the configured API key has the required permissions. The
integration reports combined media storage, media-file totals, playback
completion rate, recent history, download preparation state, and retained
background jobs where those values are provided.

The current API does not provide exact aggregate values for separate movie and
TV storage, missing or unreadable files, distinct watched/unwatched movie and
episode totals, or the requested media-quality breakdowns and file-size/bitrate
averages. Its download-preparation endpoint reports active/queued/retrying/
paused work and recent failures, but not completed transcodes. The API also
provides recent additions without defining a time window for a “recently added”
total. These values are not represented as fabricated zeroes or estimates.

## Troubleshooting

- **Invalid API key:** confirm the key exists and has not been revoked.
- **Cannot connect:** verify the URL, protocol, port, reverse proxy, and network
  access from Home Assistant.
- **Missing sessions or devices:** use an administrator API key with the required
  monitoring or session-control scopes.
- **Features missing:** some features require a newer Silo server or a supported
  playback client.

## Contributing

Contributions, bug reports, and feature requests are welcome. When reporting an
issue, include:

- Your Home Assistant and integration versions
- Your Silo server version
- Relevant Home Assistant logs
- Whether the API key is account-, profile-, or admin-scoped
- Steps to reproduce the issue

Do not include API keys or credentials in reports or logs.

## Support development

If this integration helps you, please consider supporting development.

<a href="https://paypal.me/JosephMcG" target="_blank" rel="noopener noreferrer">
  <img src="https://www.paypalobjects.com/en_US/i/btn/btn_donateCC_LG.gif" alt="Donate with PayPal">
</a>

The same PayPal donation link is also available through this repository's
**Sponsor** button.

## Links

- [Silo Media Server](https://github.com/Silo-Server/silo-server)
- [Silo documentation](https://github.com/Silo-Server/silo-server/tree/main/docs)
- [Silo API documentation](https://github.com/Silo-Server/silo-server/blob/main/docs/api-docs.md)

## License

This project is distributed under the MIT License. See [LICENSE](./LICENSE).
