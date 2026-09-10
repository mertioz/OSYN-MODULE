"""Build a diagnostic-only variant of the installed 2016 Proxmark client.

No firmware/bootrom operation. The original installation is copied unchanged
to a separate build directory before two guarded C edits. OSYN refuses to
accept a clean generic HF absence without the resulting completion marker.
"""
import argparse
import ctypes.util
import shutil
import subprocess
from pathlib import Path

REVISION = "d1057e7a2105d5e2696df185482176f22a5bd669"
MARKER = "OSYN_HF_SEARCH_OK"


def instrument(main, hf):
    if MARKER in hf:
        return main, hf
    signature = "bool WaitForResponseTimeout(uint32_t cmd, UsbCommand* response, size_t ms_timeout) {"
    if main.count(signature) != 1 or hf.count("int CmdHFSearch(const char *Cmd){") != 1:
        raise ValueError("Historical client source does not match the validated revision")
    main = main.replace(signature, "bool osyn_hf_search_active = false;\nbool osyn_hf_search_timed_out = false;\n\n" + signature)
    start = main.index(signature)
    end = main.index("\nbool WaitForResponse", start + len(signature))
    body = main[start:end]
    body = body.replace(signature, signature + "\n    bool osyn_expected_response = response != NULL;")
    if "return false;" not in body:
        raise ValueError("Timeout boundary not found")
    body = body.replace("return false;", "if (osyn_hf_search_active && osyn_expected_response) osyn_hf_search_timed_out = true;\n\t\treturn false;")
    main = main[:start] + body + main[end:]
    hf = hf.replace("int CmdHFSearch(const char *Cmd){", "static int OsynHFSearchOriginal(const char *Cmd){")
    wrapper = '''
extern bool osyn_hf_search_active;
extern bool osyn_hf_search_timed_out;
int CmdHFSearch(const char *Cmd) {
    osyn_hf_search_timed_out = false;
    osyn_hf_search_active = true;
    int result = OsynHFSearchOriginal(Cmd);
    osyn_hf_search_active = false;
    PrintAndLog(osyn_hf_search_timed_out ? "OSYN_HF_SEARCH_TIMEOUT" : "OSYN_HF_SEARCH_OK");
    return result;
}

'''
    marker = "static command_t CommandTable[]"
    if hf.count(marker) != 1:
        raise ValueError("HF command table not found")
    hf = hf.replace(marker, wrapper + marker)
    return main, hf


def build(source, target):
    if source.resolve() == target.resolve() or source.resolve() in target.resolve().parents:
        raise ValueError("Use a separate build directory; never modify the original installation")
    revision = subprocess.run(["git", "-C", str(source), "rev-parse", "HEAD"], check=True, capture_output=True, text=True, timeout=10).stdout.strip()
    if revision != REVISION:
        raise ValueError("This adapter requires the installed d1057e7 historical source")
    if target.exists():
        if not (target / "client/cmdhf.c").is_file() or MARKER not in (target / "client/cmdhf.c").read_text():
            raise ValueError("Existing destination is not an OSYN diagnostic build")
    else:
        shutil.copytree(source, target)
    main, hf = target / "client/cmdmain.c", target / "client/cmdhf.c"
    a, b = instrument(main.read_text(), hf.read_text())
    main.write_text(a)
    hf.write_text(b)
    close_path = target / "client/cmdhf14b.c"
    text = close_path.read_text()
    begin = text.index("int rawClose(void){")
    end = text.index("int HF14BCmdRaw", begin)
    block = text[begin:end]
    # Firmware SendRawCommand14443B only ACKs datalen > 0 && recv > 0.
    # rawClose sends {0,0,0}: its old timeout is an intentional drain, not
    # a failed read. Passing NULL keeps identical I/O/wait behavior and marks
    # this one non-response wait as such to the diagnostic wrapper.
    block = block.replace("WaitForResponseTimeout(CMD_ACK,&resp,1000)", "WaitForResponseTimeout(CMD_ACK,NULL,1000)")
    close_path.write_text(text[:begin] + block + text[end:])
    libraries = [ctypes.util.find_library(name) for name in ("readline", "tinfo", "ncursesw")]
    if not all(libraries):
        raise ValueError("The installed client runtime libraries could not be located")
    # Link the same installed runtime SONAMEs; no root/dev-package installation.
    flags = " ".join("-l:" + name for name in libraries) + " -lpthread -lm ../liblua/liblua.a -ldl"
    subprocess.run(["make", "-C", str(target / "client"), "-j1", "proxmark3", "LDLIBS=" + flags], check=True, timeout=600)
    print("Diagnostic client built:", target / "client/proxmark3")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path.home() / ".local/share/osyn-proxmark3-legacy")
    parser.add_argument("--target", type=Path, default=Path.home() / ".local/share/osyn-proxmark3-observer")
    args = parser.parse_args()
    build(args.source, args.target)
