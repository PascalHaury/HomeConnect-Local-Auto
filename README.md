# HomeConnect-Local-Auto

HomeConnect-Local-Auto connects Home Connect appliances from Bosch, Siemens and other supported brands directly to Home Assistant over the local network. It is an independent continuation of [Home Connect Local](https://github.com/chris-mc1/homeconnect_local_hass) by chris-mc1. The original MIT copyright is preserved in [LICENSE](LICENSE).

## Install and set up

1. In HACS, add `https://github.com/PascalHaury/HomeConnect-Local-Auto` as a custom repository in the **Integration** category. Download an owner-approved release and restart Home Assistant. See the [HACS custom repository documentation](https://hacs.xyz/docs/faq/custom_repositories/).
2. Pair your appliances with your Home Connect account. Use the [Home Connect Profile Downloader](https://github.com/bruestel/homeconnect-profile-downloader) to export profiles in openHAB ZIP format. The ZIP contains local communication keys. Store it privately.
3. In **Settings → Devices & services**, add **HomeConnect-Local-Auto** and upload the private ZIP. Choose an appliance and enter its hostname or IP address if asked. Repeat for further appliances.
4. After setup, monitoring and control use only the local appliance connection.

## Existing installations

The integration retains the `homeconnect_ws` domain and directory. Install one repository's implementation at a time. Repository replacement and existing-entry compatibility are separate. A tested HACS replacement procedure is still pending. Keep a full Home Assistant backup and preserve your existing entries while evaluating the development build on a separate test instance.

## Report issues

Open a report in this project's [issue tracker](https://github.com/PascalHaury/HomeConnect-Local-Auto/issues). Give the Home Assistant and integration versions, appliance type, failure symptoms and reproduction steps. Review any logs or diagnostics for credentials, identifiers and network details before sharing. Keep profile ZIPs, communication keys and account details private.

See [ROADMAP.md](ROADMAP.md) for verified progress and pending tests and [CHANGELOG.md](CHANGELOG.md) for changes and versioning.
