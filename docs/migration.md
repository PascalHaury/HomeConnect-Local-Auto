# Independent installation and rollback

HomeConnect-Local-Auto uses domain `homeconnect_local_auto`, installation directory `custom_components/homeconnect_local_auto/` and profile directory `.storage/homeconnect_local_auto/`. The original Home Connect Local domain `homeconnect_ws`, its installation, config entries and profile files remain owned by the original integration. Do not uninstall it to test this project.

Add the repository through [Marketplace](https://my.home-assistant.io/redirect/marketplace_repository/?owner=PascalHaury&repository=HomeConnect-Local-Auto&category=integration) or [legacy HACS for older versions](https://my.home-assistant.io/redirect/hacs_repository/?owner=PascalHaury&repository=HomeConnect-Local-Auto&category=integration), install, restart Home Assistant when required, and add the integration. No client configuration is required. Public distribution of the locally prepared build awaits owner-confirmed provider approval.

## Set up alongside Home Connect Local

1. Use a non-production Home Assistant instance. Back up configuration, registries, private profile exports and recorder data.
2. Leave the original repository installed in HACS / Marketplace. Add `PascalHaury/HomeConnect-Local-Auto` as an Integration custom repository and select the owner-published development pre-release. Restart Home Assistant. Manual installs copy only `custom_components/homeconnect_local_auto/`.
3. Disable the original entry for the appliance you will test. Do this before ZIP import: onboarding opens a temporary validation connection. No code in this integration disables another entry.
4. Add **HomeConnect-Local-Auto** in Devices & services (or follow its discovery suggestion). Native login is the intended primary path, but public availability still requires [Client ID distribution approval](native-onboarding.md). Once installed, sign in on the automatically opened provider page (or use HA’s native Open website button), select your appliances and let profiles/keys and local matching run automatically. An existing private ZIP can optionally be imported through the explicitly labeled advanced fallback; repeat that fallback for additional appliances.
5. Confirm separate entries, devices and entities. Appliance-local entity unique IDs remain stable within this domain, but Home Assistant's registry platform is different. Entity IDs may receive numeric suffixes. Names, areas, automations and recorder history are not automatically transferred. Review references explicitly.
6. Exercise reload, disable/enable and local reconnection, with only one active entry per physical appliance. Keep the original entries and files for rollback.

## Earlier development builds

Development builds before this change used the original domain and directory. Those entries cannot be distinguished safely from original entries, so there is no automatic conversion or takeover. Install the independent integration and set it up from your private ZIP. Do not rename integration directories, edit registry/config-entry storage, or move original XML files. Restore the original integration's files through its installer if an earlier fork build had replaced them, while keeping its appliance entries disabled during the transition.

The code can still read inline schema 1 and XML schema 2 entries **within the new domain**, and rejects unknown future schemas. This is format compatibility, not cross-domain migration. Future import must be explicitly initiated and copy data while preserving the original. Config-entry schema versions remain separate from semantic release versions.

## Rollback and removal

Disable the new entry and confirm its connection has stopped before enabling the original entry. Removing a new-domain entry removes only its own referenced profile files beneath `.storage/homeconnect_local_auto/`. Removing this repository through its installer must target only `custom_components/homeconnect_local_auto/`; verify the displayed domain. Removing the original entry/repository must target only its domain. Installer UI behavior still requires manual validation with the actual HACS / Marketplace version.

Keep backups until local control has been checked. The integrations have separate entity records, so switching integrations does not promise continuous recorder history under one entity ID.
