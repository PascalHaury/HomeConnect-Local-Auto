# HomeConnect-Local-Auto

**Local control. Reliable connections. Independent development.**

[![Development releases](https://img.shields.io/github/v/release/PascalHaury/HomeConnect-Local-Auto?include_prereleases&label=release)](https://github.com/PascalHaury/HomeConnect-Local-Auto/releases)
[![CI](https://github.com/PascalHaury/HomeConnect-Local-Auto/actions/workflows/ci.yaml/badge.svg?branch=dev)](https://github.com/PascalHaury/HomeConnect-Local-Auto/actions/workflows/ci.yaml)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.4%2B-41BDF5)](https://www.home-assistant.io/)
[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

HomeConnect-Local-Auto is an independent Home Assistant integration for Bosch, Siemens and other compatible Home Connect appliances. It connects directly to your appliances over your local network, without relying on the Home Connect cloud for everyday monitoring and control.

The project focuses on reliability, straightforward setup and maintainable software — without additional containers, MQTT bridges or background services.

> **Development preview:** Automated regression tests are available, but physical appliance endurance testing is still pending. Initial setup currently requires a profile ZIP. Integrated automatic profile retrieval is under development.

## Features

- **Local control** — direct appliance communication without recurring cloud access.
- **Automatic discovery** — local appliance discovery using mDNS / Zeroconf.
- **Reliable reconnection** — bounded retries, exponential backoff and connection timeouts.
- **Appliance isolation** — independent connection management and resource cleanup.
- **Native Home Assistant integration** — devices, entities, services and diagnostics.
- **Independent installation** — designed to coexist with Home Connect Local without replacing its files or configuration.
- **No extra infrastructure** — runs directly inside Home Assistant.

## Installation

**Requirements:** Home Assistant 2026.4.0 or newer, HACS / Marketplace and a compatible Home Connect appliance. See the [roadmap](ROADMAP.md) for tested Home Assistant versions.

### 1. Install the integration

[![Open HomeConnect-Local-Auto in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?repository=HomeConnect-Local-Auto&owner=PascalHaury)

1. Add **HomeConnect-Local-Auto** as a custom repository, using the Integration category if prompted.
2. Select a development pre-release from the [release page](https://github.com/PascalHaury/HomeConnect-Local-Auto/releases).
3. Download the integration and restart Home Assistant.

### 2. Obtain your appliance profiles

If you already have a compatible openHAB-format profile ZIP, you can reuse it.

Otherwise, pair your appliances with your Home Connect account and export their profiles using the [Home Connect Profile Downloader](https://github.com/bruestel/homeconnect-profile-downloader). Select **openHAB** as the export format.

Keep the ZIP private. It contains appliance communication keys.

### 3. Add your appliances

[![Set up HomeConnect-Local-Auto](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=homeconnect_local_auto)

1. Upload your profile ZIP.
2. Select the appliance you want to configure.
3. Enter its local hostname or IP address if requested.
4. Repeat for additional appliances.

Once configured, normal appliance communication takes place entirely over your local network.

## Switching from Home Connect Local

You do not need to uninstall the original integration. HomeConnect-Local-Auto uses its own domain, installation directory, profile storage and registry records.

**Before importing a profile, disable the original integration's entry for that appliance.** Simultaneous connections to the same physical appliance have not yet been verified.

Existing configurations, entity IDs and automations are not automatically transferred. To switch back, disable the new appliance entry before re-enabling the original one.

See the [installation and rollback guide](docs/migration.md) for details.

## Development

HomeConnect-Local-Auto is maintained independently with its own development roadmap and release lifecycle.

| Branch | Purpose |
| --- | --- |
| `main` | Stable, explicitly approved releases |
| `dev` | Active development and pre-releases |

Current priorities include connection stability, physical appliance validation and integrated profile retrieval.

- [Releases](https://github.com/PascalHaury/HomeConnect-Local-Auto/releases)
- [Changelog](CHANGELOG.md)
- [Roadmap](ROADMAP.md)
- [Hardware validation](docs/hardware-validation.md)

## Support & bug reports

Found a problem or have a feature request? Use the [issue tracker](https://github.com/PascalHaury/HomeConnect-Local-Auto/issues).

For bug reports, include the integration version, Home Assistant version, appliance type, reproduction steps and relevant redacted logs or diagnostics. Never share profile ZIPs, passwords, tokens or communication keys.

## License & attribution

Released under the [MIT License](LICENSE).

HomeConnect-Local-Auto originated from Home Connect Local by chris-mc1 and is now developed independently. Original copyright and license notices are preserved.
