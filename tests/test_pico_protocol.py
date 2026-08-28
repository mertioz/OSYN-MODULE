import json
import unittest

from app.errors import (
    ProtocolSizeError,
    ProtocolValidationError,
    ProtocolVersionError,
)
from app.protocols.pico_v1 import (
    MAX_MESSAGE_BYTES,
    MessageType,
    PicoMessage,
    RequestIdGenerator,
    correlate_response,
    create_event,
    create_request,
    create_response,
    decode_message,
    encode_message,
)


class PicoProtocolTests(unittest.TestCase):
    def generator(self, identifier="request-001"):
        return RequestIdGenerator(factory=lambda: identifier)

    def test_deterministic_request_id_generation(self):
        request = create_request("ping", id_generator=self.generator("fixed-id"))

        self.assertEqual(request.id, "fixed-id")

    def test_encode_decode_request(self):
        request = create_request(
            "ping",
            payload={"sequence": 1},
            id_generator=self.generator(),
        )

        encoded = encode_message(request)
        decoded = decode_message(encoded)

        self.assertTrue(encoded.endswith(b"\n"))
        self.assertEqual(decoded, request)
        self.assertIs(decoded.type, MessageType.REQUEST)

    def test_encode_decode_success_response(self):
        request = create_request("info", id_generator=self.generator())
        response = create_response(request, ok=True, payload={"model": "future"})

        decoded = decode_message(encode_message(response))

        self.assertTrue(decoded.ok)
        self.assertEqual(decoded.id, request.id)

    def test_encode_decode_error_response(self):
        request = create_request("info", id_generator=self.generator())
        response = create_response(
            request,
            ok=False,
            error={"code": "NOT_IMPLEMENTED", "message": "future"},
        )

        decoded = decode_message(encode_message(response))

        self.assertFalse(decoded.ok)
        self.assertEqual(decoded.error["code"], "NOT_IMPLEMENTED")

    def test_encode_decode_event(self):
        event = create_event(
            "future.event",
            payload={"value": 7},
            id_generator=self.generator("event-1"),
        )

        self.assertIs(decode_message(encode_message(event)).type, MessageType.EVENT)

    def test_invalid_json_is_rejected(self):
        with self.assertRaisesRegex(ProtocolValidationError, "JSON invalide"):
            decode_message(b"{invalid}\n")

    def test_missing_field_is_rejected(self):
        values = create_request("ping", id_generator=self.generator()).to_dict()
        del values["command"]

        with self.assertRaisesRegex(ProtocolValidationError, "manquant"):
            decode_message(json.dumps(values))

    def test_unknown_field_is_rejected(self):
        values = create_request("ping", id_generator=self.generator()).to_dict()
        values["extra"] = True

        with self.assertRaisesRegex(ProtocolValidationError, "inconnu"):
            decode_message(json.dumps(values))

    def test_wrong_message_type_is_rejected(self):
        values = create_request("ping", id_generator=self.generator()).to_dict()
        values["type"] = "command"

        with self.assertRaisesRegex(ProtocolValidationError, "Type de message"):
            decode_message(json.dumps(values))

    def test_wrong_protocol_version_is_rejected(self):
        values = create_request("ping", id_generator=self.generator()).to_dict()
        values["version"] = 2

        with self.assertRaises(ProtocolVersionError):
            decode_message(json.dumps(values))

    def test_protocol_version_must_be_an_integer(self):
        values = create_request("ping", id_generator=self.generator()).to_dict()
        values["version"] = 1.0

        with self.assertRaises(ProtocolVersionError):
            decode_message(json.dumps(values))

    def test_message_larger_than_limit_is_rejected_on_encode(self):
        message = create_request(
            "future",
            payload={"data": "x" * MAX_MESSAGE_BYTES},
            id_generator=self.generator(),
        )

        with self.assertRaises(ProtocolSizeError):
            encode_message(message)

    def test_message_larger_than_limit_is_rejected_on_decode(self):
        with self.assertRaises(ProtocolSizeError):
            decode_message(b"x" * (MAX_MESSAGE_BYTES + 1))

    def test_non_serializable_payload_is_rejected(self):
        with self.assertRaisesRegex(ProtocolValidationError, "serialisable"):
            create_request(
                "future",
                payload={"value": object()},
                id_generator=self.generator(),
            )

    def test_non_object_payload_is_not_silently_replaced(self):
        with self.assertRaisesRegex(ProtocolValidationError, "objet JSON"):
            create_request(
                "future",
                payload=[],
                id_generator=self.generator(),
            )

    def test_response_requires_boolean_ok(self):
        with self.assertRaises(ProtocolValidationError):
            PicoMessage(
                protocol="osyn-pico",
                version=1,
                id="response-1",
                type="response",
                command="ping",
                ok=None,
            )

    def test_error_response_requires_error_object(self):
        request = create_request("ping", id_generator=self.generator())

        with self.assertRaises(ProtocolValidationError):
            create_response(request, ok=False)

    def test_correlation_checks_id_and_command(self):
        request = create_request("ping", id_generator=self.generator())
        response = create_response(request, ok=True)
        other = PicoMessage(
            protocol="osyn-pico",
            version=1,
            id="other-id",
            type="response",
            command="ping",
            ok=True,
        )

        self.assertTrue(correlate_response(request, response))
        self.assertFalse(correlate_response(request, other))

    def test_multiple_json_lines_are_rejected(self):
        request = create_request("ping", id_generator=self.generator())
        encoded = encode_message(request)

        with self.assertRaisesRegex(ProtocolValidationError, "une seule ligne"):
            decode_message(encoded + encoded)

    def test_invalid_utf8_is_rejected(self):
        with self.assertRaisesRegex(ProtocolValidationError, "UTF-8"):
            decode_message(b"\xff\n")


if __name__ == "__main__":
    unittest.main()
