"""
Wilhelm's sound: DLC/Wilhelm/Compat/Audio, built from the player's TPS files.

    python tools/wilhelm_audio.py            -> work/audio/Compat (Audio packs, contver.bin, Config/WillowDlc.ini)

BL2 loads the banks `<seek-free package file>_SFX` and (from the language folder) `_Voice` whenever it loads that
package, from `DLC/<PackageDef.DLCName>/Compat/Audio/Audio_Banks_<DLCName>.pck` (memory: bl2_wwise_banks_by_package_
name, bl2_dlc_audio_mount_by_dlcname). Our file is GD_Wilhelm_SF and his package definition's DLCName is "Wilhelm",
so the banks are GD_Wilhelm_SF_SFX / _Voice in Audio_Banks_wilhelm.pck. Every AkEvent his objects use (136: his skill
and Power Fist sounds, footsteps, voice, Wolf and Saint's barks, the Probe / Loader drone sounds) is in TPS's own banks
for the package they come from, GD_Enforcer_Streaming_SF_SFX (main pack) and _Voice (each language's pack), so those
two banks are renamed for our file. TPS-only buses are re-parented to their nearest ancestor BL2's Init bank has (the
CV port's cv_audio.py; without it they play into nothing), TPS's own Init bank stays out. The streamed .wem files the
banks reference go into Audio_Streaming_wilhelm.pck (sfx) and each language's.

The folder is installed as a DLC bundle at runtime (Mods/Enforcer/audio.py, the Jack mod's dlcbundle.py route), with
contver.bin (our name + Tulip's version stamps) and Config/WillowDlc.ini (PackageId 28).
"""
import os
import shutil
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "Mods", "Enforcer"))
sys.path.insert(0, HERE)
from wwise_bank_tool import Bank, Pck, fnv1_32  # noqa: E402
import wilhelm_inventory as wi  # noqa: E402

TPS_AUDIO = os.path.join(wi.TPS_DEFAULT, "WillowGame", "CookedPCConsole", "Audio")
BL2_TULIP_AUDIO = os.path.join(wi.BL2_DEFAULT, "DLC", "Tulip", "Compat")
OUT = os.path.join(REPO, "work", "audio", "Compat")
DLC_NAME = "wilhelm"
PACKAGE_ID = 28
OUR_FILE = "GD_Wilhelm_SF"
TPS_FILE = "GD_Enforcer_Streaming_SF"
INIT = fnv1_32("Init")
LANGUAGES = ("English(US)", "French(France)", "German", "Italian", "Japanese", "Spanish(Spain)")

# His voice at a BL2 player character's level (players: his lines too quiet, 2026-10-12). Summing Volume along every
# voice sound's hierarchy plus its output bus chain (the Jack mod's measurement, jack_voice_level.py): Gaige, Maya and
# Zer0 sit at 0 dB, Axton -3, Salvador -4; Wilhelm -4 in BL2 as in TPS, all of it the Volume -4 on his voice root
# actor-mixer 0x2ca98bdd (TPS's player-VO mix; Jack's root had the same -4). His buses are Zer0's: spoken lines on
# 0x1bb66a97 (the callouts sub-bus BL2's Player Callouts setting mutes, as every base character's), grunts and GEN_
# reacts on its parent 0x2bf5aa34 (his skill quotes too, until CALLOUT_CONTAINERS below), both 0 dB in BL2's Init bank,
# so the buses stay and only the root volume goes to 0 (+4 dB on every line of his; Wolf and Saint have their own roots
# and keep TPS's mix).
VOICE_ROOT = 0x2CA98BDD
VOICE_ROOT_BUS = 0x2BF5AA34
VOICE_ROOT_VOLUME = (-4.0, 0.0)     # TPS's value (checked, so a different source is noticed) -> ours
CALLOUTS_BUS = 0x1BB66A97
# His skill quotes are not under the spoken-line mixer 0x3608041b but straight under the voice root with his grunts (as
# in TPS), so the Player Callouts setting muted every other line of his and not these (user, 2026-10-12; the Jack mod's
# JACK_CALLOUT_CONTAINERS, 2026-10-01). Found by mapping his events -> action targets -> the node that sets their bus:
# one switch container per event, each sent to the callouts sub-bus. The grunts (pain, pain crit/DOT, death, jump, land,
# melee, breathing, frozen, lost O2) stay on the parent bus, PL_Menu_Select keeps its own menu bus.
CALLOUT_CONTAINERS = {
    0x009ECE2D: "GEN_React_Askill_Generic", 0x2AB08889: "GEN_React_Askill_Double",
    0x16CB5733: "GEN_React_Askill_Gladiator", 0x1188AE25: "GEN_React_Askill_Lawbringer",
    0x1804C50D: "GEN_React_Askill_Prototype", 0x30CEB8AA: "GEN_React_VCannon_Activate",
    0x0323FE40: "GEN_React_TProtocols_Start", 0x3C583547: "GEN_React_TProtocols_End",
    0x082B4346: "GEN_React_Inspired", 0x1B1DD67D: "PL_Upgrade",
}


def load(path):
    with open(path, "rb") as fh:
        return Pck(fh.read())


def remap_table(bl2_init: Bank, tps_init: Bank) -> dict:
    """TPS-only bus -> its nearest ancestor (in TPS's bus tree) that BL2's Init bank has (cv_audio.remap_table)."""
    bl2_ids = {oid for _, oid, _ in bl2_init.objects}
    tree = {oid: struct.unpack_from("<I", body, 0)[0] for t, oid, body in tps_init.objects if t in (8, 19)}
    out = {}
    for bus in tree:
        if bus in bl2_ids:
            continue
        up = tree.get(bus)
        while up and up not in bl2_ids:
            up = tree.get(up)
        if up:
            out[bus] = up
    return out


def port_bank(blob: bytes, suffix: str, remap: dict, bl2_ids: set, tps_ids: set) -> Bank:
    bank = Bank(blob)
    counts = bank.remap_u32(remap)
    dangling = (bank.referenced_ids() & tps_ids) - bl2_ids
    bank.rename(OUR_FILE + suffix)
    problems = bank.validate()
    print(f"  {OUR_FILE + suffix}: {len(bank.objects)} objects, bus references re-parented {sum(counts.values())}, "
          f"dangling Init refs {sorted(dangling)[:5]}, problems {problems[:3]}")
    if problems or dangling:
        raise SystemExit("bank does not validate")
    return bank


def voice_level(bank: Bank) -> float:
    """VOICE_ROOT_VOLUME on his voice bank's root actor-mixer; returns the volume it had. Raises when the mixer, its
    bus or its volume is not TPS's (re-measure before changing anything)."""
    t, body = next(((t, b) for t, oid, b in bank.objects if oid == VOICE_ROOT), (None, None))
    if t != 7:
        raise SystemExit(f"voice bank: actor-mixer {VOICE_ROOT:#x} missing (type {t})")
    p = 1
    nfx = body[p]
    p += 1 + (1 + nfx * 7 if nfx else 0)
    bus = struct.unpack_from("<I", body, p)[0]
    p += 8 + 2
    n = body[p]
    ids = list(body[p + 1:p + 1 + n])
    if bus != VOICE_ROOT_BUS or 0 not in ids:
        raise SystemExit(f"voice bank: {VOICE_ROOT:#x} sends to {bus:#x} with props {ids}; expected bus "
                         f"{VOICE_ROOT_BUS:#x} and a Volume")
    old = struct.unpack_from("<f", body, p + 1 + n + 4 * ids.index(0))[0]
    if abs(old - VOICE_ROOT_VOLUME[0]) > 1e-3 and abs(old - VOICE_ROOT_VOLUME[1]) > 1e-3:
        raise SystemExit(f"voice bank: {VOICE_ROOT:#x} Volume is {old:.2f}, expected {VOICE_ROOT_VOLUME[0]}")
    if not bank.set_mixer_route(VOICE_ROOT, VOICE_ROOT_BUS, VOICE_ROOT_VOLUME[1]):
        raise SystemExit(f"voice bank: {VOICE_ROOT:#x} not set")
    return old


def callout_routes(bank: Bank) -> int:
    """CALLOUT_CONTAINERS -> CALLOUTS_BUS on his voice bank; returns how many. Raises when a container is missing, is not
    a direct child of the voice root, or already sends somewhere else (re-map the events before changing anything)."""
    nodes = {oid: (t, body) for t, oid, body in bank.objects}
    events = {fnv1_32("Play_VOBD_Cork_Enforcer_" + n) for n in CALLOUT_CONTAINERS.values()}
    missing = events - set(nodes)
    if missing:
        raise SystemExit(f"voice bank: events {sorted(hex(e) for e in missing)} missing")
    for oid, name in CALLOUT_CONTAINERS.items():
        t, body = nodes.get(oid, (None, None))
        if t not in (5, 6, 9):
            raise SystemExit(f"voice bank: {name} container {oid:#x} missing (type {t})")
        p = 1
        nfx = body[p]
        p += 1 + (1 + nfx * 7 if nfx else 0)
        bus, parent = struct.unpack_from("<II", body, p)
        if parent != VOICE_ROOT or bus not in (0, CALLOUTS_BUS):
            raise SystemExit(f"voice bank: {name} {oid:#x} has parent {parent:#x} bus {bus:#x}; expected the voice root, no bus")
        ev = nodes[fnv1_32("Play_VOBD_Cork_Enforcer_" + name)][1]
        targets = {struct.unpack_from("<I", nodes[a][1], 2)[0] for a in
                   (struct.unpack_from("<I", ev, 4 + 4 * k)[0] for k in range(struct.unpack_from("<I", ev, 0)[0])) if a in nodes}
        if oid not in targets:
            raise SystemExit(f"voice bank: event {name} does not play {oid:#x}")
        if not bank.set_mixer_route(oid, CALLOUTS_BUS):
            raise SystemExit(f"voice bank: {oid:#x} not set")
    return len(CALLOUT_CONTAINERS)


def stop_saint_jets(bank: Bank) -> int:
    """Play_Mon_Probe_Jet_End_Saint also stops the jet loops Jet_Digi_Start starts. In TPS his sounds end with his
    actor; ours (posted on a SkeletalMeshActorSpawnable, no AkComponent) outlived him (2026-10-07). The stops are
    Play_Mon_Probe_Death's own Stop_E_O actions (scope: the object the event is posted on), cloned under new ids and
    put ahead of the event. Returns how many were added."""
    objs = {oid: (t, body) for t, oid, body in bank.objects}
    end, death = fnv1_32("Play_Mon_Probe_Jet_End_Saint"), fnv1_32("Play_Mon_Probe_Death")
    if end not in objs or death not in objs:
        raise SystemExit("Saint's jet events are missing from the SFX bank")
    used = set(objs)

    def actions(eid):
        body = objs[eid][1]
        return [struct.unpack_from("<I", body, 4 + 4 * k)[0] for k in range(struct.unpack_from("<I", body, 0)[0])]

    stops = [aid for aid in actions(death) if struct.unpack_from("<H", objs[aid][1], 0)[0] == 0x0103]
    new_ids = []
    at = next(k for k, o in enumerate(bank.objects) if o[1] == end)
    for k, aid in enumerate(stops):
        nid = fnv1_32(f"Wilhelm_Stop_Saint_Jet_{k}")
        assert nid not in used
        bank.objects.insert(at, [3, nid, objs[aid][1]])
        at += 1
        new_ids.append(nid)
    ids = actions(end) + new_ids
    bank.objects[at][2] = struct.pack("<I", len(ids)) + b"".join(struct.pack("<I", i) for i in ids)
    return len(new_ids)


# --------------------------------------------------------------------------------------------- isolation from BL2
# Wwise keeps one object per HIRC id (and one in-memory media per source id): a bank that loads an id already loaded
# gets the resident copy (ref-counted), its own is ignored. His banks (TPS's, renamed) carry objects with BL2's ids but
# other content (TPS's revisions: sounds, actions, attenuations, actor-mixers, media), and they load before a map's
# banks (2026-10-13, Mercenary Day's dialogue lost whenever his banks were loaded): whichever loads first decides for
# both, object by object, so a tree could end up half BL2's, half TPS's. So his banks keep a BL2 id only for a
# byte-identical copy; every other object or media with a BL2 id gets a new id of its own (references rewritten), and
# objects no event of his reaches are dropped (with their media). Events keep their ids (posted by name): an event of
# his that BL2 has too (8 SFX ones TPS reused: Loader eye, axe impact, probe, explosions) then names his own actions,
# so whichever copy is resident plays a complete chain, BL2's or his.
BL2_OFFICIAL_DLC = ("Allium", "Anecana", "Anemone", "Aster", "CommDay2013", "Flax", "Gardenia01", "Gardenia04",
                    "Gardenia05", "Gladiolus", "Iris", "Lilac", "Lobelia", "LootChest2", "Mancana", "Nasturtium",
                    "Orchid", "PN2", "POCollectors", "POGamestop", "POPremierClub", "Peony", "Sage", "Tulip")


def bl2_objects() -> dict:
    """HIRC id -> {(type, body bytes)} over BL2's own banks (base game + official DLC, main and English(US) packs);
    "__media__": in-memory media source id -> {bytes}."""
    paths = [os.path.join(wi.BL2_DEFAULT, "WillowGame", "CookedPCConsole", "Audio_Banks.pck"),
             os.path.join(wi.BL2_DEFAULT, "WillowGame", "CookedPCConsole", "English(US)", "Audio_Banks.pck")]
    for dlc in BL2_OFFICIAL_DLC:
        for sub in ("Lic", "Compat"):
            for lang in ("", "English(US)"):
                pth = os.path.join(wi.BL2_DEFAULT, "DLC", dlc, sub, "Audio", lang, f"Audio_Banks_{dlc.lower()}.pck")
                if os.path.isfile(pth):
                    paths.append(pth)
    out, media = {}, {}
    for pth in paths:
        for bid, _, blob in load(pth).banks:
            if bid == INIT:
                continue
            b = Bank(blob)
            for t, oid, body in b.objects:
                out.setdefault(oid, set()).add((t, bytes(body)))
            for sid, (_, mb) in b.media.items():
                media.setdefault(sid, set()).add(bytes(mb))
    out["__media__"] = media
    return out


def _u32s(body: bytes) -> set:
    return {struct.unpack_from("<I", body, k)[0] for k in range(len(body) - 3)}


def isolate(bank: Bank, bl2: dict) -> dict:
    """Drop what no event of his reaches; give a new id to every non-event object and every in-memory media sharing a
    BL2 id with other content. Returns counts (and the shared events whose action list that changed)."""
    bl2_media = bl2["__media__"]
    events = [oid for t, oid, _ in bank.objects if t == 4]
    keep = bank.subtree(events)
    dropped = [o for o in bank.objects if o[1] not in keep]
    bank.objects = [o for o in bank.objects if o[1] in keep]
    need_media = {s[3] for s in bank.sounds() if s[2] == 0}
    media_dropped = [sid for sid in bank.media if sid not in need_media]
    for sid in media_dropped:
        del bank.media[sid]

    mine = {oid: (t, body) for t, oid, body in bank.objects}

    def differs(oid):
        return oid in bl2 and (mine[oid][0], mine[oid][1]) not in bl2[oid]
    if any(differs(oid) for oid in events):
        raise SystemExit(f"{bank.name}: events with BL2's id and other content: "
                         f"{[hex(o) for o in events if differs(o)]}")
    refs = {oid: _u32s(body) for oid, (t, body) in mine.items()}
    media_renum = {sid for sid, (_, mb) in bank.media.items() if sid in bl2_media and bytes(mb) not in bl2_media[sid]}
    renum = {oid for oid in mine if mine[oid][0] != 4 and differs(oid)}
    while True:       # a rewritten body is no longer BL2's: a BL2-identical object naming a renumbered id goes too
        touched = {oid for oid in mine if oid not in renum and mine[oid][0] != 4 and oid in bl2
                   and refs[oid] & (renum | media_renum)}
        if not touched:
            break
        renum |= touched
    events_changed = sorted(hex(oid) for oid in events if oid in bl2 and refs[oid] & renum)
    used = set(mine) | set(bl2) | set(bank.media) | set(bl2_media)
    mapping = {}
    for oid in sorted(renum | media_renum):
        k = 0
        while True:
            nid = fnv1_32(f"Wilhelm_{oid:08x}_{k}")
            if nid not in used:
                break
            k += 1
        used.add(nid)
        mapping[oid] = nid
    if mapping:
        bank.remap_u32(mapping)
        for obj in bank.objects:
            if obj[1] in mapping:
                obj[1] = mapping[obj[1]]
        bank.media = type(bank.media)((mapping.get(sid, sid), v) for sid, v in bank.media.items())
    bank.relayout_media()
    left = [hex(oid) for t, oid, body in bank.objects if t != 4 and oid in bl2 and (t, bytes(body)) not in bl2[oid]]
    left += [hex(sid) for sid, (_, mb) in bank.media.items() if sid in bl2_media and bytes(mb) not in bl2_media[sid]]
    if left:
        raise SystemExit(f"{bank.name}: still sharing BL2 ids with other content: {left[:8]}")
    return {"dropped": len(dropped), "media dropped": len(media_dropped), "renumbered objects": len(renum),
            "renumbered media": len(media_renum),
            "shared identical": sum(1 for t, oid, body in bank.objects if oid in bl2 and (t, bytes(body)) in bl2[oid]),
            "BL2 events now naming his own actions": events_changed}


def pack_banks(template: Pck, banks: list) -> Pck:
    """A pck with the template's language map holding only `banks` [(id, lang, bytes)] and no streamed files."""
    pk = Pck(template.to_bytes())
    pk.banks = [list(b) for b in banks]
    pk.sounds = []
    return pk


def pack_streams(template: Pck, need: set, sources: list) -> tuple:
    pk = Pck(template.to_bytes())
    pk.banks, pk.sounds = [], []
    have = {}
    for src in sources:
        for fid, lang, blob in src.sounds:
            have.setdefault(fid, (lang, blob))
    missing = sorted(need - set(have))
    for fid in sorted(need & set(have)):
        lang, blob = have[fid]
        pk.add_sound(fid, lang, blob)
    return pk, missing


def write(path: str, pk: Pck) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = pk.to_bytes()
    check = Pck(data)
    assert all(not Bank(blob).validate() for _, _, blob in check.banks)
    with open(path, "wb") as fh:
        fh.write(data)
    print(f"  {os.path.relpath(path, OUT):45s} {len(data) / 1e6:7.2f} MB  banks {len(check.banks)}  streamed {len(check.sounds)}")


def contver() -> bytes:
    """Our name as an FString + Tulip's EngineVersion and cooked GUID (the Jack mod's install_dlc.py)."""
    with open(os.path.join(BL2_TULIP_AUDIO, "contver.bin"), "rb") as fh:
        tulip = fh.read()
    n = struct.unpack_from("<i", tulip, 0)[0]
    stamps = tulip[4 + n:]
    name = DLC_NAME.encode("ascii") + b"\x00"
    return struct.pack("<i", len(name)) + name + stamps


def build() -> str:
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    main = load(os.path.join(TPS_AUDIO, "Audio_Banks.pck"))
    main_stream = load(os.path.join(TPS_AUDIO, "Audio_Streaming.pck"))
    tulip_pck = load(os.path.join(BL2_TULIP_AUDIO, "Audio", "Audio_Banks_tulip.pck"))
    bl2_init_blob = tulip_pck.bank(INIT)
    bl2_init = Bank(bl2_init_blob)
    tps_init = Bank(main.bank(INIT))
    remap = remap_table(bl2_init, tps_init)
    bl2_ids = {oid for _, oid, _ in bl2_init.objects}
    tps_ids = {oid for _, oid, _ in tps_init.objects}
    print(f"{len(remap)} TPS-only buses re-parented to BL2 ancestors")

    print("banks:")
    sfx_lang = next(e[1] for e in main.banks if e[0] == fnv1_32(TPS_FILE + "_SFX"))
    sfx = port_bank(main.bank(fnv1_32(TPS_FILE + "_SFX")), "_SFX", remap, bl2_ids, tps_ids)
    print(f"  Jet_End_Saint: {stop_saint_jets(sfx)} jet stops added")
    bl2 = bl2_objects()
    print(f"  {OUR_FILE}_SFX isolated from BL2's ids: {isolate(sfx, bl2)}")
    print("written:")
    # BL2's own Init bank rides along, as in Tulip's and the Jack mod's SFX packs (every BL2 DLC SFX pack carries one;
    # ours without it stayed silent though mapped, 2026-10-06)
    write(os.path.join(OUT, "Audio", f"Audio_Banks_{DLC_NAME}.pck"),
          pack_banks(main, [(INIT, sfx_lang, bl2_init_blob), (sfx.bank_id, sfx_lang, sfx.to_bytes())]))
    stream, missing = pack_streams(main_stream, sfx.streamed_file_ids(), [main_stream])
    if missing:
        raise SystemExit(f"SFX streams missing from TPS's pack: {missing[:5]}")
    write(os.path.join(OUT, "Audio", f"Audio_Streaming_{DLC_NAME}.pck"), stream)

    for lang in LANGUAGES:
        src = os.path.join(TPS_AUDIO, lang, "Audio_Banks.pck")
        if not os.path.isfile(src):
            print(f"  {lang}: no TPS voice pack, skipped")
            continue
        lp = load(src)
        entry = next((e for e in lp.banks if e[0] == fnv1_32(TPS_FILE + "_Voice")), None)
        if entry is None:
            print(f"  {lang}: TPS pack has no {TPS_FILE}_Voice, skipped")
            continue
        voice = port_bank(entry[2], "_Voice", remap, bl2_ids, tps_ids)
        old = voice_level(voice)
        print(f"  {lang}: voice root {VOICE_ROOT:#x} Volume {old:+.1f} -> {VOICE_ROOT_VOLUME[1]:+.1f} dB")
        print(f"  {lang}: {callout_routes(voice)} skill-quote containers -> callouts bus {CALLOUTS_BUS:#x}")
        print(f"  {lang}: isolated from BL2's ids: {isolate(voice, bl2)}")
        write(os.path.join(OUT, "Audio", lang, f"Audio_Banks_{DLC_NAME}.pck"),
              pack_banks(lp, [(voice.bank_id, entry[1], voice.to_bytes())]))
        lstream = load(os.path.join(TPS_AUDIO, lang, "Audio_Streaming.pck"))
        stream, missing = pack_streams(lstream, voice.streamed_file_ids(), [lstream, main_stream])
        if missing:
            raise SystemExit(f"{lang} voice streams missing: {missing[:5]}")
        write(os.path.join(OUT, "Audio", lang, f"Audio_Streaming_{DLC_NAME}.pck"), stream)

    with open(os.path.join(OUT, "contver.bin"), "wb") as fh:
        fh.write(contver())
    os.makedirs(os.path.join(OUT, "Config"), exist_ok=True)
    with open(os.path.join(OUT, "Config", "WillowDlc.ini"), "w", encoding="ascii", newline="\r\n") as fh:
        fh.write(f"[DlcInstalledContent]\n+PackageId={PACKAGE_ID}\n.LicSet=1\n")
    print(f"wrote {OUT}")
    return OUT


if __name__ == "__main__":
    build()
