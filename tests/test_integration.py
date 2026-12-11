"""Exercise real flow/coordinator code with minimal HA interface stubs."""

import json
import unittest
from unittest.mock import AsyncMock, Mock, patch

from support import COMPONENT, Entry, Hass, UpdateFailed, integration_modules
from test_client import (
    DEVICE,
    REFRESH,
    headers,
    http_responses,
    refresh_response,
    token_state,
)


class FlowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.context = integration_modules()
        self.integration, self.flows, self.coordinator = self.context.__enter__()
        self.addCleanup(self.context.__exit__, None, None, None)
        self.hass = Hass()
        self.entry = Entry(token_state())

    def options_flow(self):
        flow = self.flows.GlovoOptionsFlow()
        flow.hass = self.hass
        flow.config_entry = self.entry
        return flow

    def reauth_flow(self):
        flow = self.flows.GlovoConfigFlow()
        flow.hass = self.hass
        flow._get_reauth_entry = lambda: self.entry
        return flow

    async def test_initial_setup_round_trip_stores_device_and_rotated_tokens(self):
        flow = self.flows.GlovoConfigFlow()
        flow.hass = self.hass
        with http_responses(refresh_response()) as urlopen:
            result = await flow.async_step_user(
                {
                    "refresh_token": json.dumps(REFRESH),
                    "device_urn": DEVICE,
                    "scan_interval": 30,
                }
            )
        self.assertEqual(result["type"], "create_entry")
        state = json.loads(result["data"]["token"])
        self.assertEqual(state["device_urn"], DEVICE)
        self.assertEqual(state["refresh_token"], REFRESH + "-rotated")
        self.assertEqual(result["options"], {"scan_interval": 30})
        self.assertEqual(headers(urlopen.call_args.args[0])["glovo-device-urn"], DEVICE)

    async def test_legacy_setup_still_works_without_device_field(self):
        flow = self.flows.GlovoConfigFlow()
        flow.hass = self.hass
        with http_responses(refresh_response()):
            result = await flow.async_step_user(
                {"refresh_token": REFRESH, "scan_interval": 15}
            )
        self.assertNotIn("device_urn", json.loads(result["data"]["token"]))

    async def test_reauth_prefills_existing_device_and_preserves_when_omitted(self):
        flow = self.reauth_flow()
        form = await flow.async_step_reauth_confirm()
        field = next(
            field for field in form["data_schema"] if field.key == "device_urn"
        )
        self.assertEqual(field.default, DEVICE)
        with http_responses(refresh_response()) as urlopen:
            result = await flow.async_step_reauth_confirm({"refresh_token": REFRESH})
        self.assertEqual(result["reason"], "reauth_successful")
        self.assertEqual(json.loads(self.entry.data["token"])["device_urn"], DEVICE)
        self.assertEqual(headers(urlopen.call_args.args[0])["glovo-device-urn"], DEVICE)

    async def test_reauth_can_replace_device(self):
        with http_responses(refresh_response()) as urlopen:
            await self.reauth_flow().async_step_reauth_confirm(
                {
                    "refresh_token": REFRESH,
                    "device_urn": DEVICE + "-replacement",
                }
            )
        self.assertEqual(
            headers(urlopen.call_args.args[0])["glovo-device-urn"],
            DEVICE + "-replacement",
        )
        self.assertEqual(
            json.loads(self.entry.data["token"])["device_urn"], DEVICE + "-replacement"
        )

    async def test_options_new_refresh_token_keeps_device_when_omitted(self):
        with http_responses(refresh_response()) as urlopen:
            result = await self.options_flow().async_step_init(
                {"refresh_token": REFRESH, "scan_interval": 20}
            )
        self.assertEqual(result["data"], {"scan_interval": 20})
        self.assertEqual(json.loads(self.entry.data["token"])["device_urn"], DEVICE)
        self.assertEqual(headers(urlopen.call_args.args[0])["glovo-device-urn"], DEVICE)

    async def test_options_device_only_change_validates_with_stored_refresh_token(self):
        with http_responses(refresh_response()) as urlopen:
            result = await self.options_flow().async_step_init(
                {
                    "device_urn": DEVICE + "-replacement",
                    "scan_interval": 20,
                }
            )
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(
            json.loads(urlopen.call_args.args[0].data)["refreshToken"], REFRESH
        )
        self.assertEqual(
            json.loads(self.entry.data["token"])["device_urn"], DEVICE + "-replacement"
        )

    async def test_options_can_clear_device_for_legacy_session(self):
        with http_responses(refresh_response()) as urlopen:
            await self.options_flow().async_step_init(
                {"device_urn": "", "scan_interval": 15}
            )
        self.assertNotIn("glovo-device-urn", headers(urlopen.call_args.args[0]))
        self.assertNotIn("device_urn", json.loads(self.entry.data["token"]))

    async def test_options_interval_only_does_not_refresh_or_change_token(self):
        before = self.entry.data["token"]
        with patch.object(self.flows.glovo, "build_token_json") as build:
            result = await self.options_flow().async_step_init({"scan_interval": 60})
        build.assert_not_called()
        self.assertEqual(self.hass.updates, [])
        self.assertEqual(before, self.entry.data["token"])
        self.assertEqual(result["data"], {"scan_interval": 60})

    async def test_auth_failure_preserves_existing_state(self):
        before = self.entry.data["token"]
        with patch.object(
            self.flows.glovo,
            "build_token_json",
            side_effect=self.flows.glovo.GlovoApiError(
                401, {"token": "synthetic-private"}
            ),
        ):
            result = await self.options_flow().async_step_init(
                {"refresh_token": REFRESH, "scan_interval": 15}
            )
        self.assertEqual(result["errors"], {"base": "invalid_auth"})
        self.assertEqual(self.entry.data["token"], before)

    async def test_validation_maps_malformed_input_and_connection_errors(self):
        for error, expected in (
            (ValueError("synthetic-private"), "invalid_auth"),
            (OSError("synthetic-private"), "cannot_connect"),
            (self.flows.glovo.GlovoApiError(500, {}), "cannot_connect"),
        ):
            with (
                self.subTest(error=type(error).__name__),
                patch.object(self.flows.glovo, "build_token_json", side_effect=error),
            ):
                result, code = await self.flows._validate_refresh_token(
                    self.hass, REFRESH, DEVICE
                )
            self.assertIsNone(result)
            self.assertEqual(code, expected)


class CoordinatorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.context = integration_modules()
        self.integration, self.flows, self.module = self.context.__enter__()
        self.addCleanup(self.context.__exit__, None, None, None)

    async def test_rotated_token_is_persisted_before_orders_request_can_fail(self):
        hass = Hass()
        entry = Entry(token_state(expired=True))
        coordinator = self.module.GlovoDataUpdateCoordinator(hass, entry)
        client = self.module.glovo

        def fail_orders(request, **kwargs):
            state = json.loads(entry.data["token"])
            self.assertEqual(state["refresh_token"], REFRESH + "-rotated")
            self.assertEqual(state["device_urn"], DEVICE)
            self.assertEqual(headers(request)["glovo-device-urn"], DEVICE)
            raise client.GlovoApiError(500, {"private": "synthetic-private"})

        with http_responses(refresh_response()) as urlopen:
            refresh = urlopen.side_effect
            urlopen.side_effect = lambda request, **kwargs: (
                next(refresh)
                if request.method == "POST"
                else fail_orders(request, **kwargs)
            )
            with self.assertRaises(UpdateFailed) as raised:
                await coordinator._async_update_data()
        self.assertEqual(str(raised.exception), "Glovo API error: HTTP 500")
        self.assertEqual(len(hass.updates), 1)

    async def test_successful_poll_and_reload_keep_device_context(self):
        hass = Hass()
        entry = Entry(token_state(expired=True))
        coordinator = self.module.GlovoDataUpdateCoordinator(hass, entry)
        with http_responses(refresh_response(), {"rows": []}, {"rows": []}) as urlopen:
            result = await coordinator._async_update_data()
            reloaded = self.module.GlovoDataUpdateCoordinator(hass, entry)
            again = await reloaded._async_update_data()
        self.assertEqual(result["order_count"], 0)
        self.assertEqual(again["order_count"], 0)
        self.assertEqual(urlopen.call_count, 3)
        for call in urlopen.call_args_list:
            self.assertEqual(headers(call.args[0])["glovo-device-urn"], DEVICE)

    async def test_token_persistence_does_not_reload_but_option_changes_do(self):
        hass = Hass()
        entry = Entry(token_state())
        coordinator = Mock(async_config_entry_first_refresh=AsyncMock())
        with patch.object(
            self.integration, "GlovoDataUpdateCoordinator", return_value=coordinator
        ):
            await self.integration.async_setup_entry(hass, entry)
        listener = entry.add_update_listener.call_args.args[0]
        entry.data = {"token": token_state(expired=True)}
        await listener(hass, entry)
        hass.config_entries.async_reload.assert_not_awaited()
        entry.options = {"scan_interval": 30}
        await listener(hass, entry)
        hass.config_entries.async_reload.assert_awaited_once_with(entry.entry_id)


class MetadataTests(unittest.TestCase):
    def test_device_field_exists_in_every_form_translation(self):
        for path in [
            COMPONENT / "strings.json",
            *sorted((COMPONENT / "translations").glob("*.json")),
        ]:
            with self.subTest(locale=path.name):
                strings = json.loads(path.read_text())
                self.assertIn("device_urn", strings["config"]["step"]["user"]["data"])
                self.assertIn(
                    "device_urn", strings["config"]["step"]["reauth_confirm"]["data"]
                )
                self.assertIn("device_urn", strings["options"]["step"]["init"]["data"])


if __name__ == "__main__":
    unittest.main()
