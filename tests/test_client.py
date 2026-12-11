"""Offline HTTP and token-state regression tests with synthetic credentials."""

import base64
from contextlib import contextmanager, redirect_stderr
import io
import json
import time
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import urllib.error

from support import load_client

client = load_client()
DEVICE = "urn:glovo:device:synthetic-browser-a"
REFRESH = "dh:synthetic-opaque:header.payload.signature"


def access_token(expiry=None):
    expiry = expiry if expiry is not None else int(time.time()) + 3600
    payload = (
        base64.urlsafe_b64encode(json.dumps({"exp": expiry}).encode())
        .decode()
        .rstrip("=")
    )
    return f"dh:header.{payload}.synthetic-signature"


def refresh_response():
    return {
        "accessToken": access_token(),
        "refreshToken": REFRESH + "-rotated",
        "expiresIn": 3600,
    }


def token_state(device=DEVICE, expired=False):
    state = {
        "access_token": access_token(),
        "refresh_token": REFRESH,
        "expires_at": 0 if expired else int(time.time()) + 3600,
    }
    if device:
        state["device_urn"] = device
    return client.dump_token_json(state)


@contextmanager
def http_responses(*payloads):
    responses = []
    for payload in payloads:
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.read.return_value = json.dumps(payload).encode()
        responses.append(response)
    with patch.object(
        client.urllib.request, "urlopen", side_effect=responses
    ) as urlopen:
        yield urlopen


def headers(request):
    return {key.lower(): value for key, value in request.header_items()}


class ClientTests(unittest.TestCase):
    def test_build_sends_whole_token_and_both_device_headers_without_authorization(
        self,
    ):
        payload = refresh_response()
        with http_responses(payload) as urlopen:
            result = client.build_token_json(
                " \n" + json.dumps(REFRESH) + "\t", " " + DEVICE + " "
            )
        request = urlopen.call_args.args[0]
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.full_url, client.API_URL + "/oauth/refresh")
        self.assertEqual(json.loads(request.data), {"refreshToken": REFRESH})
        self.assertEqual(headers(request)["glovo-app-type"], "customer")
        self.assertEqual(headers(request)["glovo-device-urn"], DEVICE)
        self.assertNotIn("authorization", headers(request))
        state = client.parse_token_json(result)
        self.assertEqual(state["device_urn"], DEVICE)
        self.assertEqual(state["refresh_token"], payload["refreshToken"])

    def test_all_order_endpoints_send_raw_authorization_and_device_context(self):
        state = token_state()
        for operation, args in (
            (client.get_orders_list, ()),
            (client.get_order, (123,)),
            (client.get_order_flow, (123,)),
            (client.get_order_tracking, (123,)),
        ):
            with (
                self.subTest(operation=operation.__name__),
                http_responses({}) as urlopen,
            ):
                _, returned = operation(state, *args)
                request = urlopen.call_args.args[0]
                self.assertEqual(request.method, "GET")
                self.assertEqual(
                    headers(request)["authorization"],
                    client.parse_token_json(state)["access_token"],
                )
                self.assertEqual(headers(request)["glovo-app-type"], "customer")
                self.assertEqual(headers(request)["glovo-device-urn"], DEVICE)
                self.assertEqual(returned, state)

    def test_legacy_refresh_and_order_requests_omit_both_extra_headers(self):
        with http_responses(refresh_response(), {}) as urlopen:
            state = client.build_token_json(REFRESH)
            client.get_orders_list(state, limit=1)
        self.assertNotIn("device_urn", client.parse_token_json(state))
        for call in urlopen.call_args_list:
            self.assertNotIn("glovo-app-type", headers(call.args[0]))
            self.assertNotIn("glovo-device-urn", headers(call.args[0]))
        self.assertTrue(urlopen.call_args.args[0].full_url.endswith("offset=0&limit=1"))

    def test_rotation_preserves_device_and_unknown_state_across_serialized_reload(self):
        state = client.parse_token_json(token_state(expired=True))
        state["future_context"] = {"key": "synthetic"}
        with http_responses(refresh_response(), {}) as urlopen:
            access, updated = client.ensure_access_token(client.dump_token_json(state))
            reloaded = client.dump_token_json(client.parse_token_json(updated))
            _, after_get = client.get_orders_list(reloaded)
        result = client.parse_token_json(after_get)
        self.assertEqual(result["device_urn"], DEVICE)
        self.assertEqual(result["future_context"], state["future_context"])
        self.assertEqual(result["refresh_token"], REFRESH + "-rotated")
        self.assertEqual(result["access_token"], access)
        self.assertGreater(result["expires_at"], int(time.time()))
        self.assertEqual(urlopen.call_count, 2)
        self.assertEqual(headers(urlopen.call_args.args[0])["glovo-device-urn"], DEVICE)

    def test_force_refresh_keeps_device_context(self):
        with http_responses(refresh_response()) as urlopen:
            _, updated = client.ensure_access_token(token_state(), force=True)
        self.assertEqual(client.parse_token_json(updated)["device_urn"], DEVICE)
        self.assertEqual(headers(urlopen.call_args.args[0])["glovo-device-urn"], DEVICE)

    def test_request_headers_do_not_leak_between_sessions(self):
        with http_responses({}, {}, {}) as urlopen:
            for device in (DEVICE, DEVICE + "-other", None):
                client.get_orders_list(token_state(device))
        actual = [
            headers(call.args[0]).get("glovo-device-urn")
            for call in urlopen.call_args_list
        ]
        self.assertEqual(actual, [DEVICE, DEVICE + "-other", None])

    def test_normalization_keeps_all_colon_delimited_parts(self):
        for value in (
            REFRESH,
            " \n" + REFRESH + "\t",
            json.dumps(REFRESH),
            json.dumps(" " + REFRESH + " "),
        ):
            with self.subTest(value=value):
                self.assertEqual(client.normalize_refresh_token(value), REFRESH)

    def test_malformed_tokens_fail_before_network_with_safe_errors(self):
        with patch.object(client.urllib.request, "urlopen") as urlopen:
            for token in (
                "",
                "  ",
                '"unclosed',
                "has embedded whitespace",
                '"quoted"garbage',
                "'single-quotes'",
            ):
                with self.subTest(token=token), self.assertRaises(ValueError) as raised:
                    client.build_token_json(token, DEVICE)
                self.assertEqual(str(raised.exception), "Invalid refresh token format")
        urlopen.assert_not_called()

    def test_device_header_rejects_embedded_control_characters(self):
        with patch.object(client.urllib.request, "urlopen") as urlopen:
            with self.assertRaises(ValueError):
                client.build_token_json(REFRESH, DEVICE + "\r\nInjected: value")
        urlopen.assert_not_called()

    def test_http_error_text_does_not_expose_response_body(self):
        secret = "synthetic-private-response"
        error = urllib.error.HTTPError(
            client.API_URL,
            401,
            "Unauthorized",
            {},
            io.BytesIO(json.dumps({"token": secret}).encode()),
        )
        with patch.object(client.urllib.request, "urlopen", side_effect=error):
            with self.assertRaises(client.GlovoApiError) as raised:
                client.build_token_json(REFRESH, DEVICE)
        self.assertEqual(raised.exception.status, 401)
        self.assertNotIn(secret, str(raised.exception))

    def test_unexpected_refresh_response_is_not_embedded_in_error(self):
        for payload in (
            {"accessToken": "synthetic-private-token"},
            ["synthetic-private-token"],
        ):
            with self.subTest(payload=payload), http_responses(payload):
                with self.assertRaisesRegex(
                    RuntimeError, "^Unexpected Glovo refresh response$"
                ):
                    client.build_token_json(REFRESH, DEVICE)

    def test_cli_errors_do_not_print_api_bodies_or_exception_secrets(self):
        for error in (
            client.GlovoApiError(401, {"token": "synthetic-private"}),
            ValueError("synthetic-private"),
        ):
            output = io.StringIO()
            with (
                self.subTest(error=type(error).__name__),
                TemporaryDirectory() as directory,
                patch.object(client, "get_orders_list", side_effect=error),
                redirect_stderr(output),
            ):
                status = client.main(
                    ["--token-file", directory + "/missing.json", "orders-list"]
                )
            self.assertEqual(status, 1)
            self.assertNotIn("synthetic-private", output.getvalue())


if __name__ == "__main__":
    unittest.main()
