# Advanced fallback: existing profile ZIP import

This guide belongs to [PascalHaury/HomeConnect-Local-Auto](https://github.com/PascalHaury/HomeConnect-Local-Auto). Install this integration from that repository; see [installation and rollback](migration.md).

Native account login and automatic retrieval are the intended primary workflow. The implementation is integrated but currently requires project-level provider authorization that has not been issued; see [native onboarding status](native-onboarding.md). End users must not register developer applications. This advanced fallback is for users who already possess valid private openHAB-format exports; it is not a mandatory native setup step. Reuse an existing ZIP without moving or modifying the original integration's stored files.

If you independently choose to obtain a fallback export, the [Home Connect Profile Downloader](https://github.com/bruestel/homeconnect-profile-downloader) is an external utility maintained in a separate repository. Its link is specifically an external-tool reference, not this integration's installation or support destination. Its openHAB export format is compatible with the advanced import path. Native onboarding does not require installing this utility or generating an intermediate export ZIP.

Before uploading the ZIP, disable the original integration's entry for the same physical appliance. In Home Assistant, add **HomeConnect-Local-Auto**, choose **Advanced: import an existing profile ZIP**, upload the ZIP, select the appliance and provide its local hostname or address if requested. Repeat for further appliances. Onboarding opens a temporary validation connection, so keep only one integration's entry enabled per appliance.

Keep the ZIP private: it contains local communication keys. Do not attach it to issues or commit it to Git. Report integration problems in [this project's issue tracker](https://github.com/PascalHaury/HomeConnect-Local-Auto/issues).
