"""Conservative PT2262-compatible tri-state recognition from repeated frames.

Princeton PT2262 data sheet, address/data waveform and sync waveform. Matching
timings infer a compatible format; they do not identify the physical encoder.
"""
from statistics import median


def decode_fixed(pulses):
    if len(pulses) < 99 or (len(pulses) + 1) % 50:
        return {}
    frames = (len(pulses)+1)//50
    short = median(sorted(pulses)[:len(pulses)//3])
    if not 100 <= short <= 900:
        return {}
    def near(value, multiple):
        return abs(value-short*multiple) <= short*multiple*0.25
    words = []
    for frame in range(frames):
        start=frame*50
        word=[]
        for symbol in range(12):
            values=pulses[start+symbol*4:start+symbol*4+4]
            token=next((name for name, shape in (("0",(1,3,1,3)),("1",(3,1,3,1)),("F",(1,3,3,1)))
                        if all(near(value,multiple) for value,multiple in zip(values,shape))),None)
            if token is None:
                return {}
            word.append(token)
        if not near(pulses[start+48],1) or (frame<frames-1 and not near(pulses[start+49],31)):
            return {}
        words.append("".join(word))
    if len(set(words)) != 1:
        return {}
    return {"protocol":"PT2262 compatible", "tristate":words[0], "repeats":frames,
            "classification":"FIXED_CODE", "confidence":"repeated_format_match", "pulse_unit_us":round(short)}
