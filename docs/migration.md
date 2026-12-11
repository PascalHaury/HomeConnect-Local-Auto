# Migration and rollback

HomeConnect-Local-Auto retains `homeconnect_ws` for both the integration domain and the installation directory. The code reads upstream schema 1 (inline profile) and schema 2 (separate XML files) without rewriting either entry. Existing entry IDs, local credentials, XML references, device identifiers, and entity unique IDs remain in place. Home Assistant uses these identifiers to find the registry records. History depends on retaining the existing entity IDs and recorder data.

The supported source layouts are the inline profile used by upstream 1.0.4 and the separate XML profile used by upstream 1.0.5 and 1.0.6. Both were compared against the respective tagged source and the fork base `baa64d14`. Synthetic tests cover loading and reloading both schemas, preserving a disabled entity and its device ID and custom device name, and rejecting a future schema. Release-specific HACS replacement, recorder continuity and backup restoration still require a non-production Home Assistant instance.

## Classic HACS

Use a non-production copy before attempting replacement on a running installation.

1. Make a full Home Assistant backup that includes configuration, registry, appliances' stored XML, and recorder data if history matters. Keep a copy of the exact old integration version and your private profile exports.
2. Disable the affected Home Connect Local config entries. Keep the entries and their devices in Home Assistant.
3. In classic HACS, uninstall the old integration's repository using the HACS repository UI. Proceed only if HACS can remove its integration files and tracking while retaining the Home Assistant entries. If the interface requires deleting entries, stop and retain the backup. Use one repository for the `homeconnect_ws` directory.
4. Add the new repository to HACS and install an approved release. Restart Home Assistant, then re-enable the existing config entries.
5. Check that the existing device and entity records, custom names, areas, automation actions and associated history are present. Verify a local connection and ordinary appliance control.

On the Home Assistant Marketplace, the reported duplicate-directory protection can block replacement while an existing entry uses the directory. A preservation procedure for that UI is pending. Do not select **Delete and uninstall** for entries you intend to preserve. See [Marketplace issue #193521](https://github.com/home-assistant/core/issues/193521).

## Rollback

Disable the entries, reverse the repository installation using the same single-owner discipline, restore the pinned previous version, restart, and re-enable the existing entries. If the repository manager, config entries or profiles changed unexpectedly, restore the full backup on the test instance. Keep the old files and backup until appliance control and history have been checked.
