from .controller import PicoController
from .hardware import PicoHardware
from .protocol import (
    ProtocolFailure,
    decode_request,
    encode_message,
    error_response,
    success_response,
)
from .constants import MAX_MESSAGE_BYTES


class BoundedLineReader:
    def __init__(self, stream, max_bytes=MAX_MESSAGE_BYTES):
        self.stream = stream
        self.max_bytes = max_bytes

    def read_line(self):
        chunks = []
        size = 0
        too_large = False
        while True:
            value = self.stream.read(1)
            if value in ("", b""):
                if not chunks and not too_large:
                    return None
                break
            if isinstance(value, bytes):
                raw = value
                text = value.decode("utf-8", "replace")
            else:
                text = value
                raw = value.encode("utf-8")
            if text == "\n":
                break
            size += len(raw)
            if size > self.max_bytes:
                too_large = True
                chunks = []
            elif not too_large:
                chunks.append(text)
        if too_large:
            raise ProtocolFailure("MESSAGE_TOO_LARGE", "message trop volumineux")
        return "".join(chunks)


class ControllerServer:
    def __init__(self, controller):
        self.controller = controller
        self._invalid_sequence = 0

    def process_line(self, line):
        request = None
        try:
            request = decode_request(line)
            payload, post_action = self.controller.dispatch(request)
            message = success_response(request, payload)
        except ProtocolFailure as error:
            self._invalid_sequence += 1
            request_id = (
                error.request_id
                if error.request_id
                else request.get("id")
                if isinstance(request, dict) and request.get("id")
                else "invalid-%d" % self._invalid_sequence
            )
            if error.command:
                command = error.command
            elif isinstance(request, dict) and request.get("command"):
                command = request["command"]
            else:
                command = "protocol.error"
            message = error_response(request_id, command, error.code, error.message, error.details)
            post_action = None
        except Exception:
            self._invalid_sequence += 1
            request_id = (
                request.get("id")
                if isinstance(request, dict) and request.get("id")
                else "invalid-%d" % self._invalid_sequence
            )
            command = (
                request.get("command")
                if isinstance(request, dict) and request.get("command")
                else "protocol.error"
            )
            message = error_response(
                request_id,
                command,
                "INTERNAL_ERROR",
                "erreur interne contrôleur",
            )
            post_action = None
        return encode_message(message), post_action

    def serve_forever(self, input_stream=None, output_stream=None):
        if input_stream is None or output_stream is None:
            import sys

            input_stream = input_stream or sys.stdin
            output_stream = output_stream or sys.stdout
        reader = BoundedLineReader(input_stream)
        # MicroPython USB input can be idle indefinitely. Polling leaves IRQ
        # decoding outside the time-critical path, including without a host.
        import sys
        if getattr(sys.implementation, "name", "") == "micropython":
            return self._serve_polling(input_stream, output_stream)
        while True:
            try:
                line = reader.read_line()
            except ProtocolFailure as error:
                message = error_response(
                    "invalid-line",
                    "protocol.error",
                    error.code,
                    error.message,
                )
                encoded = encode_message(message)
                _write_response(output_stream, encoded)
                continue
            if line is None:
                return
            encoded, post_action = self.process_line(line)
            _write_response(output_stream, encoded)
            if post_action is not None:
                try:
                    import time

                    time.sleep_ms(100)
                except AttributeError:
                    import time

                    time.sleep(0.1)
                post_action()

    def _serve_polling(self, input_stream, output_stream):
        import select
        poller = select.poll()
        poller.register(input_stream, select.POLLIN)
        buffer = bytearray()
        oversized = False
        while True:
            self.controller.hardware.service()
            if not poller.poll(10):
                continue
            for _ in range(256):
                if not poller.poll(0):
                    break
                char = input_stream.read(1)
                if not char:
                    break
                if char == "\n":
                    if oversized:
                        encoded = encode_message(error_response("invalid-line", "protocol.error", "MESSAGE_TOO_LARGE", "message trop volumineux"))
                        post_action = None
                    else:
                        encoded, post_action = self.process_line(buffer.decode("utf-8"))
                    buffer = bytearray()
                    oversized = False
                    _write_response(output_stream, encoded)
                    if post_action is not None:
                        import time
                        time.sleep_ms(100)  # Preserve the reboot ACK before USB resets.
                        post_action()
                elif not oversized:
                    buffer.extend(char.encode("utf-8"))
                    if len(buffer) > MAX_MESSAGE_BYTES:
                        buffer = bytearray()
                        oversized = True


def build_default_server():
    return ControllerServer(PicoController(PicoHardware.create()))


def _write_response(output_stream, encoded):
    output_stream.write(encoded.decode("utf-8"))
    flush = getattr(output_stream, "flush", None)
    if flush is not None:
        flush()
