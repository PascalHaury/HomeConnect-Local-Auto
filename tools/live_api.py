# /// script
# requires-python = ">=3.14"
# dependencies = ["homeconnect-websocket==1.5.5"]
# ///
"""Run on Windows: uv run tools/live_api.py. No HA/HAOS or WSL needed."""

import ast
import asyncio
import importlib
import logging
import os
from pathlib import Path
import sys
import time
from types import ModuleType

import aiohttp


def integration_modules():
    # Load the actual HACS modules without executing the HA runtime __init__.
    # Read its existing public Client ID constant; do not copy any API implementation.
    folder = Path(__file__).resolve().parents[1] / "custom_components/homeconnect_local_auto"
    package = ModuleType("_hcla_live")
    package.__path__ = [str(folder)]
    sys.modules[package.__name__] = package
    constants = ModuleType("_hcla_live.const")
    tree = ast.parse((folder / "const.py").read_text(encoding="utf-8"))
    constants.PROJECT_CLIENT_ID = ast.literal_eval(next(
        node.value for node in tree.body
        if isinstance(node, ast.AnnAssign)
        and getattr(node.target, "id", None) == "PROJECT_CLIENT_ID"
    ))
    sys.modules[constants.__name__] = constants
    return [importlib.import_module(f"_hcla_live.{name}") for name in ("auth", "cloud", "profiles")]


async def main():
    auth, cloud, profiles = integration_modules()
    trace = aiohttp.TraceConfig()

    async def request_start(_session, context, _params):
        context.started = time.perf_counter()

    async def request_end(_session, context, params):
        path = params.url.path
        label = (
            "Device authorization" if path.endswith("/device_authorization") else
            "Token polling" if path.endswith("/oauth/token") else
            "Appliance enumeration" if path.endswith("/homeappliances") else
            "Encryption keys" if path.endswith("/encryption-information") else "IDDF download"
        )
        print(f"{label}: HTTP {params.response.status}, "
              f"{time.perf_counter() - context.started:.2f}s", flush=True)

    trace.on_request_start.append(request_start)
    trace.on_request_end.append(request_end)
    async with aiohttp.ClientSession(trace_configs=[trace]) as session:
        authorization = auth.DeviceAuthorization(session)
        client = None
        try:
            display = await authorization.start()
            os.startfile(display.pop("verification_uri_complete"))
            print("Browser opened. Sign in and approve access; polling is automatic.", flush=True)
            token = await authorization.poll()
            print("Authorization: OK (token withheld)", flush=True)
            client = cloud.ProfileClient(session, "EU", token)
            token = ""
            async with asyncio.timeout(120):
                appliances = await client.appliances()
                print(f"Enumeration: OK, {len(appliances)} appliances (identities withheld)", flush=True)
                if not appliances:
                    print("Keys and IDDF not tested: no appliances returned.", flush=True)
                    return
                for index, metadata in enumerate(appliances, 1):
                    keys, archive, profile = {}, b"", None
                    try:
                        keys, archive = await client.profile(metadata["haId"])
                        started = time.perf_counter()
                        profile = await asyncio.to_thread(profiles.native_profile, metadata, keys, archive)
                        print(f"Appliance {index} profile validation: OK, "
                              f"{time.perf_counter() - started:.2f}s", flush=True)
                    finally:
                        keys.clear()
                        archive = b""
                        if profile:
                            profile["info"].clear()
                            profile.clear()
            print("API check: OK. No tokens, keys or profiles saved; no local appliance sessions opened.")
        finally:
            authorization.clear()
            if client:
                client.clear()


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Cancelled. Transient credentials discarded.")
        sys.exit(130)
    except Exception as error:
        # CloudError carries authored categories/statuses, never raw provider bodies.
        safe = {"invalid_auth", "auth_expired", "auth_cancelled", "invalid_response",
                "invalid_profile", "permission_denied", "client_rejected", "cloud_timeout",
                "provider_unavailable", "rate_limited", "unsupported_appliance", "duplicate_appliance"}
        reason = getattr(error, "reason", None)
        reason = reason if isinstance(reason, str) and reason in safe else "unexpected_failure"
        print(f"API check: FAIL, {reason}, HTTP {getattr(error, 'status', None) or 'n/a'}. "
              "Response bodies and credentials withheld.")
        sys.exit(1)
