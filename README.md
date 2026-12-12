# HomeConnect-Local-Auto

> [!WARNING]
> **WORK IN PROGRESS**
>
> This project is currently under active development and is not yet
> considered production-ready.
>
> Features, behavior and configuration may change between releases.
> Unexpected issues and connection interruptions are possible.
>
> Development releases are available for early testing and feedback.
> A stable release has not yet been declared.

**Local control. Reliable connections. Independent development.**

[![Release](https://img.shields.io/github/v/release/PascalHaury/HomeConnect-Local-Auto?include_prereleases&label=release)](https://github.com/PascalHaury/HomeConnect-Local-Auto/releases)
[![CI](https://github.com/PascalHaury/HomeConnect-Local-Auto/actions/workflows/ci.yaml/badge.svg?branch=main)](https://github.com/PascalHaury/HomeConnect-Local-Auto/actions/workflows/ci.yaml)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.4%2B-41BDF5)](https://www.home-assistant.io/)
[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Status](https://img.shields.io/badge/status-work%20in%20progress-orange)](ROADMAP.md)
[![Based on Home Connect Local](https://img.shields.io/badge/based%20on-Home%20Connect%20Local-blue)](https://github.com/chris-mc1/homeconnect_local_hass)

## About

HomeConnect-Local-Auto is an independent Home Assistant integration
for Bosch, Siemens and other compatible Home Connect appliances.

It enables direct communication with appliances over your local
network, without relying on the Home Connect cloud for everyday
monitoring and control.

The project focuses on:

- Connection reliability
- Simple and automated setup
- Robust error handling and recovery
- Efficient resource management
- Native Home Assistant integration
- Long-term maintainability

No additional containers, MQTT bridges, external downloaders
or background services are required.

## Acknowledgments

HomeConnect-Local-Auto is built upon the great work of
[chris-mc1](https://github.com/chris-mc1), the creator of
[Home Connect Local](https://github.com/chris-mc1/homeconnect_local_hass).

Without the original project and its contributors,
HomeConnect-Local-Auto would not have been possible.

A sincere thank you to everyone who contributed to
this foundation!

## Features

- **Local communication**  
  Direct WebSocket communication with your appliances.

- **Native authentication**  
  Sign in using your existing Home Connect account directly
  through the Home Assistant setup flow.

- **Automatic profile retrieval**  
  Appliance profiles and local communication keys are
  retrieved during setup.

- **Automatic discovery**  
  Local appliance discovery using mDNS and Zeroconf.

- **Multi-appliance setup**  
  Configure multiple appliances within a single setup flow.

- **Connection stability**  
  Healthy connections are preserved independently of subsequent
  network discovery announcements.

- **Automatic endpoint recovery**  
  Alternative IPv4 and IPv6 addresses can be used when recovery
  through the last working endpoint fails.

- **Controlled reconnection**  
  Exponential backoff, connection timeouts and independent
  connection workers for each appliance.

- **Native Home Assistant integration**  
  Devices, entities, services and connection diagnostics.

- **Independent installation**  
  Does not overwrite the original Home Connect Local integration
  or its configuration.

- **No additional infrastructure**  
  Runs directly inside Home Assistant without external services
  or separate applications.

## Local Operation

The Home Connect cloud is used during initial authentication,
appliance profile retrieval and reauthentication when required.

Once configured, everyday appliance monitoring and control take
place directly over your local network.

- No periodic cloud polling
- No recurring cloud authentication during normal operation
- No external profile download service
- No additional infrastructure

Local communication continues after the initial cloud
access token expires.

## Installation

### Requirements

- Home Assistant 2026.4.0 or newer
- Home Assistant Marketplace or HACS
- A compatible Home Connect appliance
- An existing Home Connect account with paired appliances
- Local network access to the appliances

Native account onboarding has been verified against the
European Home Connect production environment.

### 1. Install the integration

[![Add HomeConnect-Local-Auto to Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=PascalHaury&repository=HomeConnect-Local-Auto&category=integration)

For installations using legacy HACS:

[![Add HomeConnect-Local-Auto to HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=PascalHaury&repository=HomeConnect-Local-Auto&category=integration)

1. Add the repository using the corresponding button.
2. Enable pre-releases if necessary.
3. Download the latest available release.
4. Restart Home Assistant.

Available versions and release notes can be found on the
[release page](https://github.com/PascalHaury/HomeConnect-Local-Auto/releases).

### 2. Add the integration

[![Set up HomeConnect-Local-Auto](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=homeconnect_local_auto)

Alternatively, navigate to:

**Settings > Devices & services > Add integration**

Search for **HomeConnect-Local-Auto**.

### 3. Authenticate

Sign in using your existing Home Connect account and approve
the authorization request.

The integration automatically handles authentication,
appliance enumeration and profile retrieval.

If your browser blocks automatic navigation, use the
provided **Open website** button.

No individual developer registration, manually configured
client credentials, copied authorization codes or external
profile downloaders are required.

### 4. Select your appliances

Select the appliances you want to configure.

The integration attempts to discover and connect to each
selected appliance automatically.

If an appliance is temporarily unavailable, it can be
configured for later connection, assigned a local address
manually or skipped.

Once setup is complete, the appliances and their supported
entities become available in Home Assistant.

### Advanced installation

Importing an existing compatible appliance profile ZIP remains
available as an optional fallback.

See the [profile import guide](docs/profile-import.md)
for further information.

## Switching from Home Connect Local

HomeConnect-Local-Auto uses its own integration domain,
configuration entries, profile storage and entity registry
identifiers.

The original integration does not need to be uninstalled.

> [!IMPORTANT]
> Simultaneous connections from both integrations to the same
> physical appliance have not yet been fully validated.
>
> Disable the original integration's entry for the appliance
> before configuring it with HomeConnect-Local-Auto.

Existing entities, configurations and automations are not
migrated automatically.

To switch back, disable the HomeConnect-Local-Auto entry
before re-enabling the original integration.

See the [migration and rollback guide](docs/migration.md)
for details.

## Project Status

HomeConnect-Local-Auto is under active development.

Development priorities include:

- Long-term connection stability
- Reliable automatic recovery
- Compatibility across different appliance types
- Robust resource and connection lifecycle management
- Continuous Home Assistant compatibility
- Extended physical appliance testing
- Straightforward and reliable onboarding
- Useful and privacy-conscious diagnostics

Automated tests are executed through GitHub Actions.
Physical appliance validation complements automated testing.

Compatibility with every Home Connect appliance, firmware
version and network configuration cannot currently be guaranteed.

Public distribution approval for the bundled Home Connect
application identifier remains an open release requirement.

See the [roadmap](ROADMAP.md) for current development priorities
and outstanding validation work.

## Development

HomeConnect-Local-Auto is maintained independently with its
own development roadmap and release lifecycle.

### Branches

| Branch | Purpose |
| --- | --- |
| `main` | Published and approved development or stable snapshots |
| `dev` | Active development and upcoming releases |

Development releases are marked as pre-releases on GitHub.

### Quality Assurance

The project uses automated validation and physical appliance
testing to evaluate changes.

Validation includes:

- Automated unit and regression tests
- Home Assistant compatibility testing
- Code formatting and static analysis
- Integration manifest validation
- Authentication and onboarding validation
- Connection lifecycle and recovery testing
- Physical appliance endurance testing

Passing automated tests does not guarantee compatibility
with every physical appliance or network environment.

### Development Resources

- [Releases](https://github.com/PascalHaury/HomeConnect-Local-Auto/releases)
- [Changelog](CHANGELOG.md)
- [Roadmap](ROADMAP.md)
- [Hardware validation](docs/hardware-validation.md)
- [Native onboarding](docs/native-onboarding.md)
- [Connection stability validation](docs/validation-connection-stability.md)

## AI-Assisted Development

This project is developed with the assistance of AI-powered
software development tools.

All changes are human-reviewed and validated through automated
testing and real-world appliance testing.

Project direction, architectural decisions, quality assurance
and release management remain under human responsibility.

## Support and Contributions

Bug reports, feature requests, independent code reviews and
constructive feedback are welcome.

Please use the
[GitHub issue tracker](https://github.com/PascalHaury/HomeConnect-Local-Auto/issues).

### Reporting an issue

When reporting a problem, include:

- Integration version
- Home Assistant version
- Appliance type and model
- Steps to reproduce the issue
- Expected and actual behavior
- Relevant logs or sanitized diagnostics

> [!CAUTION]
> Never share passwords, access tokens, communication keys,
> private appliance profiles or other sensitive information
> in public issues or discussions.

### Contributions

Contributions that improve reliability, compatibility,
maintainability, documentation or test coverage are welcome.

Please discuss major architectural changes through a GitHub
issue before submitting a pull request.

## License and Attribution

HomeConnect-Local-Auto is released under the
[MIT License](LICENSE).

This project originated from
[Home Connect Local by chris-mc1](https://github.com/chris-mc1/homeconnect_local_hass)
and is now developed and maintained independently.

Original copyright and license notices are preserved.

Additional acknowledgments, licenses and third-party references
can be found in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Disclaimer

This is an independent, community-developed open-source project.

It is not affiliated with, endorsed by or officially supported
by Home Connect, BSH, Bosch, Siemens or the Home Assistant project.

The software is provided as-is, without warranty, in accordance
with the MIT License.

All trademarks belong to their respective owners.