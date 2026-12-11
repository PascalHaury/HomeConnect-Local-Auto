# [HomeConnect-Local-Auto](https://github.com/PascalHaury/HomeConnect-Local-Auto)

HomeConnect-Local-Auto connects Home Connect appliances from Bosch, Siemens and other supported brands directly to Home Assistant over the local network. This independent integration is maintained in [PascalHaury/HomeConnect-Local-Auto](https://github.com/PascalHaury/HomeConnect-Local-Auto). Find development builds in this repository's [releases](https://github.com/PascalHaury/HomeConnect-Local-Auto/releases) and report problems in its [issue tracker](https://github.com/PascalHaury/HomeConnect-Local-Auto/issues).

## Install and set up

1. In HACS / Marketplace, add [PascalHaury/HomeConnect-Local-Auto](https://github.com/PascalHaury/HomeConnect-Local-Auto) as a custom repository in the **Integration** category. Download an owner-approved development pre-release targeting `dev` and restart Home Assistant. The installation directory is `custom_components/homeconnect_local_auto/`. For manual installation, copy that directory into your Home Assistant configuration's `custom_components/` directory. Keep the original integration installed. See this project's [installation and rollback guide](docs/migration.md).
2. Pair your appliances with your Home Connect account and obtain an openHAB-format profile ZIP using the [profile import guide](docs/profile-import.md). The ZIP contains local communication keys. Store it privately.
3. In **Settings → Devices & services**, add **HomeConnect-Local-Auto** and upload the private ZIP. Choose an appliance and enter its hostname or IP address if asked. Repeat for further appliances.
4. After setup, monitoring and control use only the local appliance connection. To change the address, open the entry options menu and select **Reconfigure**.

[![Open HomeConnect-Local-Auto in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?repository=HomeConnect-Local-Auto&owner=PascalHaury)

After installation and restart, start setup:

[![Set up HomeConnect-Local-Auto.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=homeconnect_local_auto)

## Existing installations

The independent domain is `homeconnect_local_auto`; profiles are stored in `.storage/homeconnect_local_auto/`. Home Connect Local (`homeconnect_ws`) can remain installed with its entries, profiles and registry records intact. No entries are automatically imported, reassigned or deleted. New setup creates separate devices and entities; select these explicitly in dashboards and automations.

On a non-production instance, disable the original appliance entry **before uploading its ZIP here**, since onboarding tests the connection. Keep only one integration's entry enabled for each physical appliance until simultaneous WebSocket sessions have been verified for that model. To switch back, disable this integration's entry before re-enabling the original. Discovery remains automatic in both domains and may show two setup suggestions. See [migration and rollback](docs/migration.md) and [isolation decisions](docs/independent-domain.md).

## Report issues

Open a report in this project's [issue tracker](https://github.com/PascalHaury/HomeConnect-Local-Auto/issues). Give the Home Assistant and integration versions, appliance type, failure symptoms and reproduction steps. Review any logs or diagnostics for credentials, identifiers and network details before sharing. Keep profile ZIPs, communication keys and account details private.

See the [roadmap](ROADMAP.md), [changelog](CHANGELOG.md) and [physical validation plan](docs/hardware-validation.md).

## Attribution

HomeConnect-Local-Auto is an independent continuation of Home Connect Local by chris-mc1. The original MIT copyright is preserved in [LICENSE](LICENSE). Historical sources are recorded in the [repository and reference audit](docs/audit.md).
