# Manual profile ZIP import

This guide belongs to [PascalHaury/HomeConnect-Local-Auto](https://github.com/PascalHaury/HomeConnect-Local-Auto). Install this integration from that repository; see [installation and rollback](migration.md).

Pair the appliance with your Home Connect account, then obtain a profile ZIP in openHAB format. If you already have a compatible private export, you can reuse that ZIP without moving or modifying the original integration's stored files.

The [Home Connect Profile Downloader](https://github.com/bruestel/homeconnect-profile-downloader) is an external utility maintained in a separate repository. Its link is provided specifically for obtaining the profile export, not for installing or getting support for HomeConnect-Local-Auto. Follow that utility's export instructions and choose openHAB ZIP format. Automated profile retrieval is not implemented in this integration.

Before uploading the ZIP, disable the original integration's entry for the same physical appliance. In Home Assistant, add **HomeConnect-Local-Auto**, upload the ZIP, select the appliance and provide its local hostname or address if requested. Repeat for further appliances. Onboarding opens a temporary validation connection, so keep only one integration's entry enabled per appliance.

Keep the ZIP private: it contains local communication keys. Do not attach it to issues or commit it to Git. Report integration problems in [this project's issue tracker](https://github.com/PascalHaury/HomeConnect-Local-Auto/issues).
