"""
Wwise .pck (AKPK) and .bnk (BKHD/HIRC) inspection for the BL2 / TPS DLC audio.

pck layout (Wwise 2011-2013, as used by BL2 and TPS):
    'AKPK' u32 hdrSize u32 version u32 langMapSize u32 bankTableSize
    u32 soundTableSize u32 externalsSize
    language map: u32 count, count x (u32 stringOffset, u32 languageId), utf-16 names
    bank table:   u32 count, count x (u32 id, u32 blockSize, u32 fileSize, u32 startBlock, u32 languageId)
    sound table:  same entry layout (streamed .wem files)
    externals:    u32 count ...
bnk layout: chunks of (fourcc, u32 size, payload): BKHD (u32 version, u32 bankId, ...),
    DIDX/DATA (embedded media), HIRC (u32 count, objects: u8 type, u32 size, u32 id, ...),
    STID, STMG, ENVS...

Usage:  python wwise_pck.py list <file.pck>
        python wwise_pck.py extract <file.pck> <bankId> <out.bnk>
        python wwise_pck.py bnk <file.bnk>            (sections, version, HIRC summary, event ids)
"""
import os
import struct
import sys

HIRC_TYPES = {1: "Settings", 2: "Sound", 3: "Action", 4: "Event", 5: "RandomSequence", 6: "Switch", 7: "ActorMixer",
              8: "Bus", 9: "LayerContainer", 10: "MusicSegment", 11: "MusicTrack", 12: "MusicSwitch", 13: "MusicRandSeq",
              14: "Attenuation", 15: "DialogueEvent", 16: "MotionBus", 17: "MotionFX", 18: "Effect", 19: "Unknown19",
              20: "AuxBus", 21: "LFO", 22: "Envelope"}


def read_pck(path):
    b = open(path, "rb").read()
    magic, hdr, ver, langsz, bnksz, sndsz, extsz = struct.unpack_from("<4sIIIIII", b, 0)
    assert magic == b"AKPK", "not an AKPK file"
    p = 28
    nl = struct.unpack_from("<I", b, p)[0]
    langs = {}
    for i in range(nl):
        off, lid = struct.unpack_from("<II", b, p + 4 + 8 * i)
        raw = b[p + off:p + off + 80]
        langs[lid] = raw.decode("utf-16-le", "ignore").split("\x00", 1)[0]
    p += langsz

    def table(p, size):
        n = struct.unpack_from("<I", b, p)[0]
        q = p + 4
        out = []
        for _ in range(n):
            fid, blk, fsize, start, lang = struct.unpack_from("<IIIII", b, q)
            q += 20
            out.append({"id": fid, "size": fsize, "offset": start * blk, "lang": langs.get(lang, lang)})
        return out

    banks = table(p, bnksz)
    p += bnksz
    sounds = table(p, sndsz)
    return {"data": b, "version": ver, "langs": langs, "banks": banks, "sounds": sounds}


def parse_bnk(data):
    p = 0
    out = {"sections": [], "events": [], "hirc": {}, "version": None, "bank_id": None, "buses": set(), "sounds": []}
    while p + 8 <= len(data):
        tag = data[p:p + 4].decode("latin1")
        size = struct.unpack_from("<I", data, p + 4)[0]
        payload = data[p + 8:p + 8 + size]
        out["sections"].append((tag, size))
        if tag == "BKHD":
            out["version"], out["bank_id"] = struct.unpack_from("<II", payload, 0)
        elif tag == "HIRC":
            n = struct.unpack_from("<I", payload, 0)[0]
            q = 4
            for _ in range(n):
                t = payload[q]
                osize = struct.unpack_from("<I", payload, q + 1)[0]
                oid = struct.unpack_from("<I", payload, q + 5)[0]
                body = payload[q + 5:q + 5 + osize]
                out["hirc"][HIRC_TYPES.get(t, f"type{t}")] = out["hirc"].get(HIRC_TYPES.get(t, f"type{t}"), 0) + 1
                if t == 4:
                    out["events"].append(oid)
                elif t == 8 or t == 20:
                    out["buses"].add(oid)
                elif t == 2:
                    # sound: u32 pluginId? (version dependent); keep the raw first ints for inspection
                    out["sounds"].append(struct.unpack_from("<IIII", body, 4))
                q += 5 + osize
        p += 8 + size
    return out


def main():
    cmd = sys.argv[1]
    if cmd == "list":
        pck = read_pck(sys.argv[2])
        print(f"{os.path.basename(sys.argv[2])}: version {pck['version']} langs {pck['langs']} banks {len(pck['banks'])} streamed {len(pck['sounds'])}")
        for bnk in pck["banks"]:
            info = parse_bnk(pck["data"][bnk["offset"]:bnk["offset"] + bnk["size"]])
            print(f"   bank {bnk['id']:>10} {bnk['size']:>8} B [{bnk['lang']}] wwise-version {info['version']} sections {[s for s, _ in info['sections']]} hirc {info['hirc']}")
    elif cmd == "extract":
        pck = read_pck(sys.argv[2])
        want = int(sys.argv[3])
        for bnk in pck["banks"]:
            if bnk["id"] == want:
                open(sys.argv[4], "wb").write(pck["data"][bnk["offset"]:bnk["offset"] + bnk["size"]])
                print("wrote", sys.argv[4], bnk["size"], "bytes")
                return
        print("bank not found")
    elif cmd == "bnk":
        info = parse_bnk(open(sys.argv[2], "rb").read())
        print(f"{sys.argv[2]}: wwise-version {info['version']} bank id {info['bank_id']} sections {info['sections']}")
        print(f"   hirc {info['hirc']}")
        print(f"   {len(info['events'])} events: {info['events'][:60]}")
        print(f"   buses defined: {sorted(info['buses'])[:20]}")


if __name__ == "__main__":
    main()
