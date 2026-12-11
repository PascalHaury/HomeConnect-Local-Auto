# HomeConnect-Local-Auto

**Local control. Reliable connections. Independent development.**

[![Development releases](https://img.shields.io/github/v/release/PascalHaury/HomeConnect-Local-Auto?include_prereleases&label=release)](https://github.com/PascalHaury/HomeConnect-Local-Auto/releases)
[![CI](https://github.com/PascalHaury/HomeConnect-Local-Auto/actions/workflows/ci.yaml/badge.svg?branch=dev)](https://github.com/PascalHaury/HomeConnect-Local-Auto/actions/workflows/ci.yaml)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.4%2B-41BDF5)](https://www.home-assistant.io/)
[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

HomeConnect-Local-Auto is an independent Home Assistant integration for Bosch, Siemens and other compatible Home Connect appliances. It connects directly to your appliances over your local network, without relying on the Home Connect cloud for everyday monitoring and control.

The project focuses on reliability, straightforward setup and maintainable software — without additional containers, MQTT bridges or background services.

> **Development preview (`0.1.0-dev.5`):** Secretless Device Flow, appliance enumeration, TLS key retrieval and IDDF retrieval were verified by the owner against Home Connect EU production using this project's own registered client. This build integrates that workflow with automatic polling and multi-appliance setup. **Public Client ID distribution approval is pending:** the self-contained implementation is prepared locally and must not be published until the owner confirms provider distribution approval. Additional user accounts and physical appliance/endurance validation remain release gates. See [Device Flow status](docs/native-onboarding.md).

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

[![Add HomeConnect-Local-Auto to Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=PascalHaury&repository=HomeConnect-Local-Auto&category=integration)

Older Home Assistant versions:

[![Add HomeConnect-Local-Auto to HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=PascalHaury&repository=HomeConnect-Local-Auto&category=integration)

1. Open the **Marketplace** button above (or legacy **HACS**) and confirm adding the repository. The link includes the Integration category and works before the repository has been added.
2. Select a development pre-release from the [release page](https://github.com/PascalHaury/HomeConnect-Local-Auto/releases).
3. Download the integration and restart Home Assistant.

### 2. Add the integration and sign in

[![Set up HomeConnect-Local-Auto](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=homeconnect_local_auto)

Open **Settings > Devices & services > Add integration**, select **HomeConnect-Local-Auto**, then sign in.

Pair your appliances with your regular Home Connect account. Adding the integration opens Home Connect sign-in through Home Assistant’s native browser navigation. If your browser blocks it, use the prominent **Open website** button. The complete link already includes the authorization code; do not copy URLs or enter codes. Sign in normally and approve provider consent. MFA and CAPTCHA stay on the provider page.

Home Assistant detects authorization automatically, retrieves appliance profiles and local communication keys, then shows appliance selection without another Submit or confirmation step. No client secret, developer registration, copied redirect URL, external downloader or additional service is required. Only the EU production account workflow is verified. The installed integration includes its registered public application identifier. No client configuration is required.

### 3. Add your appliances

1. Select one or multiple supported appliances after native profile retrieval.
2. Let local discovery match their exact appliance IDs to addresses.
3. If an appliance is unavailable, retry with a local address, save its entry for automatic local reconnection later, or skip it while continuing the batch.

Once configured, monitoring and control take place entirely over your local network, including after cloud token expiry. There is no periodic cloud polling or recurring account authentication.

### Advanced fallback: existing profile ZIP

If you already possess a valid private openHAB-format ZIP, choose **Advanced: import an existing profile ZIP**. It remains optional and does not require developer credentials. See the [advanced import guide](docs/profile-import.md), which separately labels external tooling. Native login is the intended primary product workflow; it is not advertised as publicly available before Client ID distribution approval.

## Switching from Home Connect Local

You do not need to uninstall the original integration. HomeConnect-Local-Auto uses its own domain, installation directory, profile storage and registry records.

**Before local onboarding validation or importing a ZIP, disable the original integration's entry for that appliance.** Simultaneous connections to the same physical appliance have not yet been verified.

Existing configurations, entity IDs and automations are not automatically transferred. To switch back, disable the new appliance entry before re-enabling the original one.

See the [installation and rollback guide](docs/migration.md) for details.

## Development

HomeConnect-Local-Auto is maintained independently with its own development roadmap and release lifecycle.

| Branch | Purpose |
| --- | --- |
| `main` | Stable, explicitly approved releases |
| `dev` | Active development and pre-releases |

The first priority is Device Flow onboarding and its distribution approval gate, followed by physical appliance validation and remaining stability work.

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

See [reference notices](THIRD_PARTY_NOTICES.md) for the authentication/profile workflow references.
