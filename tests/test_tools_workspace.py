import json
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from app.captures.models import Capture, ToolKind
from app.captures.analysis import analyze, compare, crc8
from app.captures.mifare import access_bits, write_slots
from app.captures.radio import decode_fixed
from app.captures.semantics import replay_compatibility
from app.tools.dictionaries import DictionaryStore, validate_entries, DEFAULT
from app.tools.lf_restore import em410x_blocks, T55Session, EM_CONFIG
from app.tools.mifare_restore import MifareSession
from app.tools.proxmark_lf import parse_lf, LegacyLFClient
from app.tools.restore import execute_plan, RestorePlan, Change, fingerprint
from app.tools.models import ToolError
from app.runtime.jobs import JobContext, JobCancelled
from firmware.pico_controller.osyn_controller.ibutton import IButton
from firmware.pico_controller.osyn_controller.protocol import ProtocolFailure
from tests.test_capture_firmware import Pin, Clock

TRAILER = "FFFFFFFFFFFFFF078069FFFFFFFFFFFF"


def rom(family=8):
    value=bytes([family,1,2,3,4,5,6])
    return (value+bytes([crc8(value)])).hex().upper()


def fixed_pulses(word="01F01F01F01F", unit=200):
    shapes={"0":(1,3,1,3),"1":(3,1,3,1),"F":(1,3,3,1)}
    frame=[n*unit for symbol in word for n in shapes[symbol]]+[unit,31*unit]
    return (frame*2)[:-1]


class ArtifactSemanticsTests(unittest.TestCase):
    def test_legacy_lf_version_one_files_keep_data_and_reopen_in_the_lf_category(self):
        original=Capture(ToolKind.LF,"EM410x",{"uid":"0102030405"},hardware={"band":"lf"},notes="fixture note")
        wire=original.to_dict();wire["kind"]="rfid"
        restored=Capture.from_dict(wire)
        self.assertEqual(restored.kind,ToolKind.LF)
        self.assertEqual(restored.identifier,original.identifier)
        self.assertEqual(restored.raw,original.raw)
        self.assertEqual(restored.notes,original.notes)

    def test_states_are_derived_from_data_and_old_version_one_roundtrips(self):
        source=Capture(ToolKind.RFID,"MIFARE Classic",{"blocks":[None]*20})
        self.assertEqual(source.state.value,"AUTHENTICATION_REQUIRED")
        partial=replace(source,raw={"blocks":["11"*16]+[None]*19})
        self.assertEqual(partial.state.value,"PARTIAL")
        full=replace(source,raw={"blocks":["11"*16]*20})
        self.assertEqual(full.state.value,"COMPLETE")
        self.assertEqual(Capture.decode(full.encode()),full)
        self.assertEqual(replace(full,raw={**full.raw,"keys_redacted":True}).state.value,"PARTIAL")
        claimed=replace(partial,analysis={"state":"COMPLETE"})
        self.assertEqual(claimed.state.value,"PARTIAL")
        self.assertEqual(Capture(ToolKind.IBUTTON,"1-Wire ROM",{"rom":rom(1)}).state.value,"IDENTIFIER_ONLY")

    def test_family_specific_memory_and_compare(self):
        self.assertIn("Lire la mémoire",analyze(Capture(ToolKind.IBUTTON,"ROM",{"rom":rom()})).analysis["write"])
        source=analyze(Capture(ToolKind.IBUTTON,"DS1992",{"rom":rom(),"pages":["AA"*32,None,None,None],"page_size":32}))
        self.assertEqual(source.state.value,"PARTIAL")
        self.assertEqual(source.analysis["readable_pages"],1)
        second=replace(source,raw={**source.raw,"pages":["BB"*32,None,None,None]})
        self.assertEqual(compare(source,second)["different_pages"],[0])
        with self.assertRaises(ValueError):
            replace(source,raw={**source.raw,"rom":rom(1)})

    def test_lf_identifiers_are_not_mifare_and_bad_hex_rejected(self):
        source=analyze(Capture(ToolKind.LF,"EM410x",{"uid":"0102030405"}))
        self.assertEqual(source.state.value,"IDENTIFIER_ONLY")
        self.assertNotIn("sectors",source.analysis)
        with self.assertRaises(ValueError):
            replace(source,raw={"uid":"; bad command"})
        with self.assertRaises(ValueError):
            compare(source,replace(source,protocol="HID Prox"))

    def test_radio_fixed_requires_repeated_raw_evidence_and_metadata_cannot_override(self):
        pulses=fixed_pulses()
        self.assertEqual(decode_fixed(pulses)["tristate"],"01F01F01F01F")
        source=analyze(Capture(ToolKind.SUBGHZ,"OOK raw",{"pulses_us":pulses,"frequency_hz":433920000,"modulation":"OOK","truncated":False}))
        self.assertTrue(replay_compatibility(source)["supported"])
        self.assertFalse(decode_fixed(pulses[:49]))
        self.assertFalse(replay_compatibility(replace(source,protocol="Keeloq rolling"))["supported"])
        self.assertFalse(replay_compatibility(replace(source,protocol="authenticated"))["supported"])
        unknown=replace(source,raw={**source.raw,"pulses_us":[200,600,200]},decoded={"classification":"FIXED_CODE"})
        self.assertFalse(replay_compatibility(unknown)["supported"])
        changed=list(pulses);changed[50:54]=[600,200,600,200]
        self.assertFalse(decode_fixed(changed))

    def test_access_bit_redundancy_and_manufacturer_protection(self):
        access=access_bits(TRAILER)
        self.assertTrue(access["valid"])
        self.assertTrue(access["key_b_readable"])
        self.assertEqual(write_slots(1,TRAILER),"a")
        for block in (0,3,127,143,255):
            self.assertEqual(write_slots(block,TRAILER),"")
        self.assertFalse(access_bits("00"*16)["valid"])
        self.assertEqual(write_slots(1,"00"*16),"")


class DictionaryTests(unittest.TestCase):
    def test_scoped_deduplicated_private_persistence(self):
        self.assertEqual(validate_entries("mifare-classic","abcdef012345 ABCDEF012345\n# comment"),("ABCDEF012345",))
        self.assertEqual(validate_entries("t55xx","01020304"),("01020304",))
        for protocol,text in (("infrared","FFFFFFFFFFFF"),("t55xx","FFFFFFFFFFFF"),("mifare-classic","FFFFFFFFFFFF;quit"),("mifare-classic","\n".join(f"{n:012X}" for n in range(33)))):
            with self.assertRaises(ToolError):validate_entries(protocol,text)
        with tempfile.TemporaryDirectory() as directory:
            store=DictionaryStore(Path(directory)/"keys.sqlite")
            value=store.save("Test","mifare-classic","AABBCCDDEEFF")
            self.assertNotIn("AABBCCDDEEFF",str(store.list()))
            self.assertNotIn("AABBCCDDEEFF",repr(value))
            self.assertEqual(DictionaryStore(store.path).load(value.identifier).entries,("AABBCCDDEEFF",))
            with self.assertRaises(ToolError):store.load(value.identifier,"t55xx")
            with self.assertRaises(ToolError):store.delete(DEFAULT.identifier)
            store.delete(value.identifier)
            self.assertEqual(len(store.list()),1)


class MemoryClient:
    def __init__(self):
        self.blocks=["11"*16]*20
        for block in (3,7,11,15,19):self.blocks[block]=TRAILER
        self.writes=[]
        self.uid="01020304"

    def detect(self,device,context):return {"uid":self.uid,"block_count":20}
    def read_block(self,device,context,block,slot,key):return self.blocks[block] if key=="FFFFFFFFFFFF" else None
    def write_data_block(self,device,context,block,slot,key,value,confirmed=False):
        assert confirmed
        self.blocks[block]=value
        self.writes.append(block)


class RestoreTests(unittest.TestCase):
    def test_plan_bytes_are_case_independent_and_addresses_are_typed(self):
        self.assertEqual(Change(1,"aabb","ccdd").after,"CCDD")
        with self.assertRaises(ValueError):Change(True,"00","11")
        with self.assertRaises(ValueError):Change(1,"00","g1")

    def setUp(self):
        self.client=MemoryClient()
        self.session=MifareSession(self.client,SimpleNamespace(identifier="fixture"))
        self.context=JobContext("fixture",threading.Event(),lambda *args:None)
        self.source=Capture(ToolKind.RFID,"MIFARE Classic",{"blocks":["22"*16]*20})
        self.plan=self.session.prepare(self.source,("FFFFFFFFFFFF",),self.context)

    def test_planning_does_not_write_or_expose_credentials_and_protected_blocks_are_omitted(self):
        self.assertEqual(self.client.writes,[])
        self.assertNotIn("FFFFFFFFFFFF",json.dumps(self.plan.summary()))
        self.assertEqual(len(self.plan.changes),14)
        self.assertFalse({0,3,7,11,15,19}&{c.address for c in self.plan.changes})
        with self.assertRaises(ToolError):execute_plan(self.plan,self.session,self.context)
        self.assertEqual(self.client.writes,[])

    def test_confirmed_writes_are_read_back_and_verified(self):
        result=execute_plan(self.plan,self.session,self.context,confirmed=True)
        self.assertEqual(result["state"],"VERIFIED")
        self.assertEqual(len(result["verified"]),14)
        self.assertEqual(self.client.blocks[0],"11"*16)
        self.assertEqual(self.client.blocks[3],TRAILER)

    def test_changed_target_changed_bytes_and_expired_plan_never_write(self):
        self.client.uid="FFFFFFFF"
        with self.assertRaises(ToolError):execute_plan(self.plan,self.session,self.context,confirmed=True)
        self.client.uid="01020304";self.client.blocks[1]="33"*16
        with self.assertRaises(ToolError):execute_plan(self.plan,self.session,self.context,confirmed=True)
        with self.assertRaises(ToolError):execute_plan(replace(self.plan,created=0),self.session,self.context,confirmed=True)
        self.assertEqual(self.client.writes,[])

    def test_cancel_after_write_finishes_its_verification_then_stops(self):
        original=self.session.write
        def write(change,context):
            original(change,context)
            self.context._cancellation.set()
        self.session.write=write
        reports=[]
        with self.assertRaises(JobCancelled):execute_plan(self.plan,self.session,self.context,confirmed=True,publish=reports.append)
        self.assertEqual(self.client.writes,[1])
        self.assertEqual(reports[-1]["verified"],[1])
        self.assertEqual(reports[-1]["state"],"PARTIAL")

    def test_verify_mismatch_is_failure_and_stops_further_writes(self):
        self.session.write=lambda change,context:self.client.writes.append(change.address)
        reports=[]
        with self.assertRaises(ToolError):execute_plan(self.plan,self.session,self.context,confirmed=True,publish=reports.append)
        self.assertEqual(reports[-1]["state"],"FAILED")
        self.assertEqual(self.client.writes,[1])

    def test_partial_source_and_incompatible_card(self):
        partial=replace(self.source,raw={"blocks":[None]+["22"*16]+[None]*18})
        plan=self.session.prepare(partial,("FFFFFFFFFFFF",),self.context)
        self.assertGreater(len(plan.skipped),0)
        self.assertEqual(execute_plan(plan,self.session,self.context,confirmed=True)["state"],"PARTIAL")
        with self.assertRaises(ToolError):self.session.prepare(replace(self.source,raw={"blocks":["22"*16]*64}),("FFFFFFFFFFFF",),self.context)

    def test_unchanged_zones_are_reverified_instead_of_trusting_an_old_plan(self):
        self.client.blocks[1]="22"*16
        plan=self.session.prepare(self.source,("FFFFFFFFFFFF",),self.context)
        self.assertEqual([c.address for c in plan.checks],[1])
        self.client.blocks[1]="33"*16
        with self.assertRaises(ToolError):execute_plan(plan,self.session,self.context,confirmed=True)
        self.assertEqual(self.client.writes,[])


class LFTests(unittest.TestCase):
    def test_t55_memory_restore_keeps_configuration_and_password_zone(self):
        session=T55Session(Mock(),SimpleNamespace(identifier="fixture"))
        target={"protocol":"T55x7","trace":"0102030405060708","configuration":"000880E0","device_id":"fixture"}
        session.inspect=Mock(return_value=target)
        session.read=Mock(return_value="00000000")
        source=Capture(ToolKind.LF,"T55x7",{"uid":"0102030405060708","memory_blocks":["000880E0"]+["11111111"]*7})
        plan=session.prepare(source,JobContext("x",threading.Event(),lambda *args:None))
        self.assertEqual(plan.kind,"lf-t55-data")
        self.assertEqual([c.address for c in plan.changes],list(range(1,7)))
        self.assertEqual(plan.skipped[0]["address"],7)
        self.assertEqual(plan.checks[0].address,0)
        with self.assertRaises(ToolError):session.write(Change(0,"000880E0",EM_CONFIG),Mock())
        with self.assertRaises(ToolError):session.write(Change(7,"00000000","11111111"),Mock())
        with self.assertRaises(ToolError):session.prepare(replace(source,raw={**source.raw,"memory_blocks":[EM_CONFIG]+["11111111"]*7}),Mock())

    def test_lf_status_names_the_correct_antenna_and_gates_missing_client(self):
        from tests.test_tools_backends import ProxmarkTests
        adapter, _capture, _commands=ProxmarkTests().classic_setup()
        adapter.lf.executable="fixture-client"
        self.assertIn("antenne LF",adapter.status(ToolKind.LF)["message"])
        adapter.lf.executable=None
        self.assertFalse(adapter.status(ToolKind.LF)["can_restore"])

    def test_real_client_output_shapes_require_decoder_confirmation(self):
        self.assertEqual(parse_lf("EM TAG ID : 0102030405\nValid EM410x ID Found!")["technology"],"EM410x")
        self.assertEqual(parse_lf("HID Prox TAG ID: 2001234567 (123)\nValid HID Prox ID Found!")["uid"],"2001234567")
        self.assertEqual(parse_lf("Indala UID=101010 (12345678)\nValid Indala ID Found!")["technology"],"Indala")
        for output in ("EM TAG ID : 0102030405","No Known Tags Found!","garbage"):
            with self.assertRaises(ToolError):parse_lf(output)

    def test_lf_client_allowlist_and_cleanup_on_timeout(self):
        from app.devices.filesystems import DeviceOperationError
        runner=Mock();runner.run.side_effect=DeviceOperationError("COMMAND_TIMEOUT","fixture")
        cleanup=Mock();client=LegacyLFClient("fixture-client",runner,cleanup)
        device=SimpleNamespace(endpoints={"serial":("fixture",)})
        context=JobContext("x",threading.Event(),lambda *args:None)
        with self.assertRaises(ToolError):client._run(device,["lf search; reboot"],context)
        runner.run.assert_not_called()
        with self.assertRaises(ToolError):client.detect(device,context)
        cleanup.assert_called_once_with(device)
        cleanup.side_effect=ToolError("OFF_FAILED","fixture")
        with self.assertRaises(ToolError) as caught:client.detect(device,context)
        self.assertEqual(caught.exception.code,"LF_TIMEOUT")
        self.assertEqual(caught.exception.details["cleanup_error"],"OFF_FAILED")

    def test_em410x_frame_parity_and_configuration(self):
        data="".join(em410x_blocks("0102030405"))
        bits=f"{int(data,16):064b}"
        self.assertEqual(bits[:9],"1"*9);self.assertEqual(bits[-1],"0")
        for row in range(10):self.assertEqual(sum(map(int,bits[9+row*5:14+row*5]))%2,0)
        for col in range(4):self.assertEqual((sum(int(bits[9+r*5+col]) for r in range(10))+int(bits[59+col]))%2,0)
        self.assertEqual(EM_CONFIG,"00148040")
        with self.assertRaises(ToolError):em410x_blocks("010203040506")

    def test_t55_plan_requires_repeated_target_proof_and_leaves_config_last(self):
        session=T55Session(Mock(),SimpleNamespace(identifier="fixture"))
        session.inspect=Mock(return_value={"protocol":"T55x7","trace":"0102030405060708","configuration":"000880E0","device_id":"fixture"})
        session.read=Mock(return_value="00000000")
        source=Capture(ToolKind.LF,"EM410x",{"uid":"0102030405"})
        plan=session.prepare(source,JobContext("x",threading.Event(),lambda *args:None))
        self.assertEqual([c.address for c in plan.changes],[1,2,0])
        self.assertEqual(plan.changes[-1].after,EM_CONFIG)
        session.client._run.assert_not_called()
        with self.assertRaises(ToolError):session.prepare(replace(source,protocol="HID Prox"),Mock())


class IButtonMemoryFirmwareTests(unittest.TestCase):
    def test_lowercase_import_does_not_schedule_rewriting_identical_pages(self):
        from app.tools.ibutton_memory import IButtonSession
        session=IButtonSession(Mock(),SimpleNamespace(identifier="fixture"))
        session.request=Mock(return_value={"status":"read","rom":rom()})
        session.read=Mock(return_value="AA"*32)
        source=Capture(ToolKind.IBUTTON,"DS1992",{"rom":rom(),"pages":["aa"*32]*4,"page_size":32})
        plan=session.prepare(source,JobContext("fixture",threading.Event(),lambda *args:None))
        self.assertEqual(plan.changes,())
        self.assertEqual(len(plan.checks),4)

    def driver(self, data):
        bus=Mock();bus.reset.return_value=True;bus.readbyte.side_effect=data
        return IButton(SimpleNamespace(Pin=Pin),lambda pin:bus,Clock()),bus

    def test_repeated_page_read_and_rom_binding(self):
        identifier=bytes.fromhex(rom());page=bytes(range(32))
        driver,bus=self.driver(identifier+page+page+identifier)
        self.assertEqual(driver.read_page(rom(),0)["data"],page.hex().upper())
        self.assertIn(0xF0,[c.args[0] for c in bus.writebyte.call_args_list])
        self.assertEqual(driver.pin.number,15)

    def test_rom_only_family_never_receives_memory_commands(self):
        driver,bus=self.driver([])
        with self.assertRaises(ProtocolFailure):driver.read_page(rom(1),0)
        bus.writebyte.assert_not_called()
        for page in (True,-1,4):
            with self.assertRaises(ProtocolFailure):driver.read_page(rom(),page)

    def test_verified_scratchpad_copy_then_memory_readback(self):
        identifier=bytes.fromhex(rom());data=bytes(range(32))
        driver,bus=self.driver(identifier+bytes([0,0,31])+data+identifier+data+data+identifier)
        self.assertTrue(driver.write_page(rom(),0,data.hex())["verified"])
        sent=[c.args[0] for c in bus.writebyte.call_args_list]
        self.assertIn([0x55,0,0,31],[sent[i:i+4] for i in range(len(sent)-3)])

    def test_bad_scratchpad_refuses_copy(self):
        identifier=bytes.fromhex(rom());data=bytes(range(32))
        driver,bus=self.driver(identifier+bytes([0,0,31])+bytes(32))
        with self.assertRaises(ProtocolFailure):driver.write_page(rom(),0,data.hex())
        sent=[c.args[0] for c in bus.writebyte.call_args_list]
        self.assertNotIn([0x55,0,0,31],[sent[i:i+4] for i in range(len(sent)-3)])


if __name__=="__main__":unittest.main()
