import struct
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from app.captures.models import Capture, ToolKind
from app.runtime.jobs import JobContext, JobCancelled
from app.tools.models import ToolError
from app.tools.proxmark_legacy import LegacyProxmarkClient, read_classic_legacy
from app.transports.fake import MemoryTransport


def packet(command=0xff, args=(0, 0, 0), payload=b""):
    return struct.pack("<QQQQ", command, *args) + payload.ljust(512, b"\0")


class LegacyTests(unittest.TestCase):
    def test_cleanup_drains_off_notification_before_sending_version(self):
        transport=Mock()
        queued=bytearray()
        first,second=b"Prox/RFID mark3 RFID instrument",b"os: fixture 2016-11-14"
        def write(data):
            command=struct.unpack("<Q",data[:8])[0]
            if command==0x500:
                queued.extend(packet(0))
            else:
                self.assertEqual(queued,b"")
                queued.extend(packet(0x100,(len(first),0,0),first)+packet(0x100,(len(second),0,0),second)+packet())
            return len(data)
        def read(size):
            result=bytes(queued[:size]);del queued[:size];return result
        transport.write.side_effect=write;transport.read.side_effect=read
        transport.settle_input.side_effect=lambda *args,**kwargs:queued.clear()
        LegacyProxmarkClient(lambda device:transport).field_off(self.device)
        self.assertEqual(transport.settle_input.call_count,2)
        transport.close.assert_called_once()

    def test_zero_notification_is_not_accepted_as_a_memory_response(self):
        client,transport=self.client(packet(0))
        with self.assertRaises(ToolError) as caught:client.read_block(self.device,self.context,1,"a","FFFFFFFFFFFF")
        self.assertEqual(caught.exception.code,"PROXMARK_PROTOCOL")

    def test_field_off_waits_for_version_on_the_same_connection_before_close(self):
        first,second=b"Prox/RFID mark3 RFID instrument",b"os: fixture 2016-11-14"
        client,transport=self.client(packet(0x100,(len(first),0,0),first)+packet(0x100,(len(second),0,0),second)+packet())
        client.field_off(self.device)
        self.assertEqual(struct.unpack("<Q",transport.written_data[:8])[0],0x500)
        self.assertEqual(struct.unpack("<Q",transport.written_data[544:552])[0],0x107)
        self.assertFalse(transport.is_open)

    def setUp(self):
        self.context = JobContext("test", threading.Event(), lambda *args: None)
        self.device = SimpleNamespace(endpoints={"serial": ("COM10",)})

    def client(self, data):
        transport = MemoryTransport(data)
        return LegacyProxmarkClient(lambda device: transport), transport

    def test_real_observed_2016_version_shape_is_recognized(self):
        first, second = b"Prox/RFID mark3 RFID instrument", b"os: /-suspect 2016-11-14 03:06:26"
        client, transport = self.client(packet(0x0100, (len(first), 0, 0), first) + packet(0x0100, (len(second), 0, 0), second) + packet())
        self.assertEqual(client.version(self.device, self.context), "legacy-2016")
        self.assertEqual(struct.unpack("<Q", transport.written_data[:8])[0], 0x0107)
        self.assertFalse(transport.is_open)

    def test_binary_hf_select_reports_uid_sak_and_card_size_without_keep_field(self):
        payload = bytes.fromhex("11223344") + bytes(6) + bytes((4, 4, 0, 8, 0))
        client, transport = self.client(packet(args=(2, 0, 0), payload=payload))
        result = client.detect(self.device, self.context)
        self.assertEqual(result["uid"], "11223344")
        self.assertEqual(result["block_count"], 64)
        self.assertEqual(struct.unpack("<QQQQ", transport.written_data[:32]), (0x0385, 1, 0, 0))

    def test_no_card_invalid_size_wrong_response_and_cancel_fail_cleanly(self):
        for data, expected in ((packet(), "NO_CARD"), (packet(args=(1, 0, 0)), "PROXMARK_PROTOCOL"),
                               (packet(command=0x9999), "PROXMARK_PROTOCOL")):
            client, transport = self.client(data)
            with self.assertRaises(ToolError) as error:
                client.detect(self.device, self.context)
            self.assertEqual(error.exception.code, expected)
            self.assertFalse(transport.is_open)
        self.context._cancellation.set()
        client, transport = self.client(packet())
        with self.assertRaises(JobCancelled):
            client.detect(self.device, self.context)
        self.assertEqual(transport.written_data, b"")

    def test_fixed_block_read_validates_all_inputs_and_sends_no_write_command(self):
        client, transport = self.client(packet(args=(1, 0, 0), payload=bytes(range(16))))
        self.assertEqual(client.read_block(self.device, self.context, 3, "b", "FFFFFFFFFFFF"), bytes(range(16)).hex().upper())
        self.assertEqual(struct.unpack("<QQQQ", transport.written_data[:32]), (0x0620, 3, 1, 0))
        for block, slot, key in ((True, "a", "FFFFFFFFFFFF"), (256, "a", "FFFFFFFFFFFF"),
                                 (1, "c", "FFFFFFFFFFFF"), (1, "a", "bad; command")):
            with self.assertRaises(ToolError):
                client.read_block(self.device, self.context, block, slot, key)

    def test_legacy_keys_and_partial_reads_share_the_same_capture_schema(self):
        capture = Capture(ToolKind.RFID, "MIFARE Classic", {"uid": "11223344", "blocks": [None] * 20},
                          decoded={"uid": "11223344", "block_count": 20}, hardware={"backend": "proxmark3-legacy"})
        client = Mock()
        client.detect.return_value = {"uid": "11223344", "block_count": 20}
        client.read_block.side_effect = lambda device, context, block, slot, key: "01" * 16 if key == "FFFFFFFFFFFF" else None
        result = read_classic_legacy(client, self.device, capture, self.context, ("000000000000", "FFFFFFFFFFFF"))
        self.assertEqual(result.analysis["readable_blocks"], 20)
        self.assertTrue(result.raw["keys_redacted"])
        self.assertNotIn("FFFFFFFFFFFF", str(result.raw))
        self.assertEqual(result.decoded["credentials"]["0"]["a"], "FFFFFFFFFFFF")
        self.assertTrue(all(row["a"] and row["b"] for row in result.decoded["keys"]))

    def test_version_noise_and_finite_packet_limit(self):
        client, transport = self.client(packet(0x0100, (3, 0, 0), b"bad") * 16)
        with self.assertRaises(ToolError) as error:
            client.version(self.device, self.context)
        self.assertEqual(error.exception.code, "PROXMARK_TIMEOUT")
        self.assertFalse(transport.is_open)

    def test_registry_disconnect_refuses_to_open_stale_endpoint(self):
        factory = Mock()
        client = LegacyProxmarkClient(factory, device_resolver=lambda device: None)
        with self.assertRaises(ToolError) as caught:
            client.detect(self.device, self.context)
        self.assertEqual(caught.exception.code, "DEVICE_DISCONNECTED")
        factory.assert_not_called()


if __name__ == "__main__":
    unittest.main()
