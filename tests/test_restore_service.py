import json
import struct
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from app.captures.models import Capture, ToolKind
from app.captures.formats import export_mifare
from app.captures.store import CaptureStore
from app.configuration import RuntimeSettings
from app.runtime.service import RuntimeService
from app.runtime.storage import MemoryStore
from app.runtime.jobs import JobContext
from app.tools.dictionaries import DictionaryStore
from app.tools.service import ToolsService
from app.tools.restore import RestorePlan, Change, fingerprint
from app.tools.models import ToolError
from app.tools.proxmark_legacy import LegacyProxmarkClient
from app.transports.fake import MemoryTransport


class RestoreServiceTests(unittest.TestCase):
    def test_replay_confirmation_cannot_send_a_different_current_capture(self):
        from tests.test_captures import synthetic_captures
        source=synthetic_captures()[2]
        self.service._publish(source)
        digest=fingerprint(source)
        self.service._publish(replace(source,notes="changed after preview"))
        with self.assertRaises(ToolError):self.service.transmit("infrared",confirmed=True,expected_capture_id=source.identifier,expected_digest=digest)
        self.pico.transmit.assert_not_called()
        current=self.service.current("infrared")
        self.wait(self.service.transmit("infrared",confirmed=True,expected_capture_id=current.identifier,expected_digest=fingerprint(current)))
        self.pico.transmit.assert_called_once()

    def setUp(self):
        self.directory=tempfile.TemporaryDirectory();self.addCleanup(self.directory.cleanup)
        self.runtime=RuntimeService(RuntimeSettings(),store=MemoryStore());self.addCleanup(self.runtime.close)
        self.pico,self.proxmark=Mock(),Mock()
        self.pico.status.return_value={};self.proxmark.status.return_value={}
        self.service=ToolsService(self.runtime,self.pico,self.proxmark,
            store=CaptureStore(Path(self.directory.name)/"captures.sqlite"),
            dictionaries=DictionaryStore(Path(self.directory.name)/"dictionaries.sqlite"))
        self.capture=Capture(ToolKind.RFID,"MIFARE Classic",{"blocks":["11"*16]*20},title="private source")
        self.service._publish(self.capture)
        self.plan=RestorePlan(self.capture.identifier,fingerprint(self.capture),self.capture.title,"mifare-data",
            {"uid":"private target","block_count":20},(Change(1,"00"*16,"11"*16,("a","AABBCCDDEEFF")),),("UID",))
        self.proxmark.prepare_restore.return_value=self.plan

    def wait(self,job):
        value=self.runtime.jobs_manager.wait(job.id,timeout=5)
        self.assertEqual(value.state.value,"SUCCEEDED",value.error)
        return value

    def test_open_analyze_compare_and_plan_never_write(self):
        self.wait(self.service.save("rfid","private source"))
        self.wait(self.service.open(self.capture.identifier))
        self.wait(self.service.analyze("rfid"))
        self.wait(self.service.compare(self.capture.identifier,self.capture.identifier))
        self.wait(self.service.prepare_restore("rfid"))
        self.proxmark.execute_restore.assert_not_called()
        self.pico.execute_restore.assert_not_called()

    def test_confirmation_is_bound_to_one_plan_and_consumed_once(self):
        self.wait(self.service.prepare_restore("rfid"))
        with self.assertRaises(ToolError):self.service.execute_restore(self.plan.identifier)
        with self.assertRaises(ToolError):self.service.execute_restore("other",confirmed=True)
        result=self.wait(self.service.execute_restore(self.plan.identifier,confirmed=True))
        with self.assertRaises(ToolError):self.service.execute_restore(self.plan.identifier,confirmed=True)
        self.proxmark.execute_restore.assert_called_once()
        text=json.dumps(result.to_dict())
        for secret in ("private source","private target","AABBCCDDEEFF","11"*16):self.assertNotIn(secret,text)

    def test_source_mutation_invalidates_reviewed_plan(self):
        self.wait(self.service.prepare_restore("rfid"))
        self.service._publish(replace(self.capture,raw={"blocks":["22"*16]*20}))
        with self.assertRaises(ToolError):self.service.execute_restore(self.plan.identifier,confirmed=True)
        self.proxmark.execute_restore.assert_not_called()

    def test_dictionary_job_metadata_contains_no_keys(self):
        result=self.wait(self.service.dictionary_add("private dictionary",text="AABBCCDDEEFF AABBCCDDEEFF"))
        self.assertNotIn("AABBCCDDEEFF",json.dumps(result.to_dict()))
        snapshot=self.service.snapshot()
        self.assertNotIn("AABBCCDDEEFF",json.dumps(snapshot["dictionaries"]))
        selected=self.service.dictionaries.load(snapshot["dictionary_selected"])
        self.assertEqual(selected.entries,("AABBCCDDEEFF",))


class LegacyWriteTests(unittest.TestCase):
    def test_explicit_data_write_uses_documented_offsets_and_protects_trailers(self):
        response=struct.pack("<QQQQ",0xff,1,0,0)+bytes(512)
        transport=MemoryTransport(response)
        client=LegacyProxmarkClient(lambda device:transport)
        context=JobContext("x",threading.Event(),lambda *args:None)
        device=SimpleNamespace(endpoints={"serial":("fixture",)})
        for block in (0,3,127,143,255,-1,True):
            with self.assertRaises(ToolError):client.write_data_block(device,context,block,"a","AABBCCDDEEFF","11"*16,confirmed=True)
        with self.assertRaises(ToolError):client.write_data_block(device,context,1,"a","AABBCCDDEEFF","11"*16)
        self.assertEqual(transport.written_data,b"")
        client.write_data_block(device,context,1,"a","AABBCCDDEEFF","11"*16,confirmed=True)
        packet=transport.written_data
        self.assertEqual(struct.unpack("<QQQQ",packet[:32]),(0x622,1,0,0))
        self.assertEqual(packet[32:38],bytes.fromhex("AABBCCDDEEFF"))
        self.assertEqual(packet[38:42],bytes(4))
        self.assertEqual(packet[42:58],bytes.fromhex("11"*16))
        self.assertFalse(transport.is_open)

    def test_export_reconstructs_only_fully_known_trailer_keys(self):
        capture=Capture(ToolKind.RFID,"MIFARE Classic",{"blocks":["00"*16]*20,"keys_redacted":True},
                        decoded={"credentials":{str(s):{"a":"AABBCCDDEEFF","b":"112233445566"} for s in range(5)}})
        data=export_mifare(capture,".bin")
        self.assertEqual(data[3*16:3*16+6],bytes.fromhex("AABBCCDDEEFF"))
        self.assertEqual(data[3*16+10:4*16],bytes.fromhex("112233445566"))
        with self.assertRaises(ValueError):export_mifare(replace(capture,decoded={}),".bin")


if __name__=="__main__":unittest.main()
