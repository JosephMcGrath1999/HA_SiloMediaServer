# ha-silo

Home Assistant custom integration for Silo Media Server.

## Development status

This repository is under active development. The integration currently provides
configuration entry setup, API-key validation, reauthentication, polling, and
basic server/library/session entities.

Playback start and control surfaces are capability-gated and will only be
exposed after a compatible Silo playback client protocol is verified.
