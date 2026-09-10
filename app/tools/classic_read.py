"""One-card, resumable Classic reading shared by legacy and RRG transports."""
import copy
import hashlib
import time
from dataclasses import replace

from app.captures.analysis import analyze, sector_blocks
from app.captures.mifare import access_bits
from app.tools.presence import ReadPaused, TargetPresence


def read_classic(capture, context, keys, detect, read_block, *, on_partial=None,
                 monotonic=time.monotonic):
    count = capture.decoded["block_count"]
    sectors = {20: 5, 64: 16, 128: 32, 256: 40}[count]
    uid = capture.raw["uid"].upper()
    deadline = monotonic() + 120
    blocks = list(capture.raw["blocks"])
    credentials = copy.deepcopy(capture.decoded.get("credentials", {}))
    statuses = [{"sector": s, "a": None, "b": None} for s in range(sectors)]
    for row in capture.decoded.get("keys", []):
        if isinstance(row, dict) and type(row.get("sector")) is int and 0 <= row["sector"] < sectors:
            statuses[row["sector"]].update({slot: row.get(slot) for slot in ("a", "b")})
    # Bounded fingerprints of unsuccessful, presence-confirmed attempts. No
    # dictionary contents enter the runtime job, logs or progress messages.
    key_ids = {key: hashlib.blake2s(key.encode("ascii"), digest_size=8).hexdigest() for key in keys}
    saved = capture.decoded.get("read_attempts", {})
    attempts = {}
    for s in range(sectors):
        row = saved.get(str(s), {}) if isinstance(saved, dict) else {}
        attempts[str(s)] = {slot: list(dict.fromkeys(value for value in row.get(slot, [])
                                                    if isinstance(value, str) and value in key_ids.values()))
                           if isinstance(row, dict) and isinstance(row.get(slot), list) else [] for slot in ("a", "b")}
    bounded = False

    def checkpoint():
        return analyze(replace(capture,
            raw={"uid": uid, "blocks": list(blocks), "keys_redacted": True},
            decoded={**capture.decoded, "keys": copy.deepcopy(statuses), "bounded_stop": bounded,
                     "credentials": copy.deepcopy(credentials), "read_attempts": copy.deepcopy(attempts)}))

    def publish():
        if on_partial:
            on_partial(checkpoint())

    def identity():
        card = detect()
        return (card["uid"].upper(), card.get("block_count"))

    presence = TargetPresence(identity, (uid, count), context,
                              absent_codes=("NO_CARD", "PROXMARK_TIMEOUT"))

    def read(block, slot, key):
        def operation():
            context.check_cancelled()
            if monotonic() >= deadline:
                raise ReadPaused()
            return read_block(block, slot, key)
        return presence.perform(operation)

    def remember(block, value, sector):
        if block == sector_blocks(sector).stop - 1:
            if access_bits(value)["key_b_readable"]:
                credentials.setdefault(str(sector), {})["b"] = value[20:32]
            value = "0" * 12 + value[12:20] + "0" * 12
        blocks[block] = value

    try:
        presence.confirm()  # History, saved credentials and a USB reader prove nothing.
        for sector in range(sectors):
            context.check_cancelled()
            indices = sector_blocks(sector)
            if all(blocks[index] is not None for index in indices):
                continue
            known = dict(credentials.get(str(sector), {}))
            for slot in ("a", "b"):
                if slot in known:
                    continue  # The next missing-block read authenticates this key anew.
                for index, key in enumerate(keys):
                    if key_ids[key] in attempts[str(sector)][slot]:
                        continue
                    context.progress(sector, sectors, f"Secteur {sector + 1}/{sectors} · clé {slot.upper()} · essai {index + 1}/{len(keys)}")
                    value = read(indices.start, slot, key)
                    if value is not None:
                        known[slot] = key
                        credentials.setdefault(str(sector), {})[slot] = key
                        statuses[sector][slot] = True
                        remember(indices.start, value, sector)
                        publish()  # Persist each recovered key/block, not just whole sectors.
                        break
                    attempts[str(sector)][slot].append(key_ids[key])
                if slot not in known:
                    statuses[sector][slot] = False
            for block in indices:
                if blocks[block] is not None:
                    continue
                for slot, key in known.items():
                    context.progress(sector, sectors, f"Lecture secteur {sector + 1}/{sectors} · bloc {block}")
                    value = read(block, slot, key)
                    if value is not None:
                        remember(block, value, sector)
                        publish()
                        break
    except ReadPaused:
        bounded = True
    finally:
        # Also checkpoint failed attempts on cancellation, target change and
        # transport errors. Every previously confirmed block/key survives.
        publish()
    return checkpoint()
