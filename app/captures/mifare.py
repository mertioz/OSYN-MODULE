"""MIFARE Classic memory geometry and NXP access conditions, no device I/O.

MF1S50YYX_V1, section 8.7, tables 7 and 8. A readable Key B cannot authenticate.
"""
import re

SECTORS = {20: 5, 64: 16, 128: 32, 256: 40}
# C1,C2,C3 -> read, write, increment, decrement/transfer/restore.
DATA_ACCESS = {
    "000": ("ab", "ab", "ab", "ab"), "010": ("ab", "", "", ""),
    "100": ("ab", "b", "", ""), "110": ("ab", "b", "b", "ab"),
    "001": ("ab", "", "", "ab"), "011": ("b", "b", "", ""),
    "101": ("b", "", "", ""), "111": ("", "", "", ""),
}


def block_sector(block):
    if type(block) is not int or not 0 <= block < 256:
        raise ValueError("bloc MIFARE invalide")
    return block // 4 if block < 128 else 32 + (block - 128) // 16


def access_bits(trailer):
    if not isinstance(trailer, str) or not re.fullmatch(r"[0-9A-Fa-f]{32}", trailer):
        raise ValueError("trailer de 16 octets requis")
    data = bytes.fromhex(trailer)
    c1, c2, c3 = data[7] >> 4, data[8] & 15, data[8] >> 4
    valid = ((data[6] & 15) ^ c1 == 15 and (data[6] >> 4) ^ c2 == 15
             and (data[7] & 15) ^ c3 == 15)
    codes = [f"{c1 >> n & 1}{c2 >> n & 1}{c3 >> n & 1}" for n in range(4)]
    return {"valid": valid, "groups": codes,
            "key_b_readable": valid and codes[3] in {"000", "010", "001"},
            "data": [dict(zip(("read", "write", "increment", "decrement"), DATA_ACCESS[code])) for code in codes[:3]],
            "trailer_code": codes[3]}


def write_slots(block, trailer):
    rights = access_bits(trailer)
    local = block % 4 if block < 128 else (block - 128) % 16
    if not rights["valid"] or block == 0 or local == (3 if block < 128 else 15):
        return ""
    group = local if block < 128 else local // 5
    slots = rights["data"][group]["write"]
    return slots.replace("b", "") if rights["key_b_readable"] else slots
