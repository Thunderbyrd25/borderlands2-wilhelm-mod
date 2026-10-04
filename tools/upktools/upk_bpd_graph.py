"""
Print the behaviour graph of a (AI)BehaviorProviderDefinition: events, nodes
and the output links between them.

    python upk_bpd_graph.py <package.upk> <provider path> [--from <behavior leaf name>] [--depth N]

Decoding (BL2 GearboxFramework, measured 2026-09-13): BehaviorSequences[]
.EventData2[i] / .BehaviorData2[i] carry OutputLinks.ArrayIndexAndLength =
(index << 16) | length into ConsolidatedOutputLinkData, an array of structs
{LinkIdAndLinkedBehavior (int), ActivateDelay (float)} where the behaviour
index is the low 24 bits and the link id (output pin) the high byte.
ConsolidatedLinkedVariables is the only raw int array (variable indices).
"""
import contextlib
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg  # noqa: E402


def _elements(part):
    """Split a dumped struct array body into its [k] { ... } element texts."""
    return re.split(r"\n\s*\[\d+\] \{", part)[1:]


def _outlinks(elem):
    m = re.search(r"OutputLinks : struct SubarrayData \{\n\s*ArrayIndexAndLength = (\d+)", elem)
    return int(m.group(1)) if m else 0


def sequences(pkg, idx):
    """[(name, [(event, packed)], [(behavior path, packed)], [(link id, behaviour index, delay)])] per sequence."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        pkg.dump(idx)
    txt = buf.getvalue()
    seqs = []
    for chunk in txt.split("BehaviorSequenceName = ")[1:]:
        name = chunk.split("\n", 1)[0]
        ev_part = chunk.split("EventData2 : array[")[1].split("BehaviorData2 : array[")[0] if "EventData2 : array[" in chunk else ""
        events = []
        for elem in _elements(ev_part):
            m = re.search(r"EventName = '([^']*)'", elem)
            if m:
                events.append((m.group(1), _outlinks(elem)))
        bd_part = chunk.split("BehaviorData2 : array[")[1].split("VariableData : array[")[0] if "BehaviorData2 : array[" in chunk else ""
        nodes = []
        for elem in _elements(bd_part):
            m = re.search(r"Behavior -> (\S+)", elem)
            if m:
                nodes.append((m.group(1), _outlinks(elem)))
        links = []
        if "ConsolidatedOutputLinkData : array[" in chunk:
            ol_part = chunk.split("ConsolidatedOutputLinkData : array[")[1].split("ConsolidatedVariableLinkData")[0]
            for elem in _elements(ol_part):
                m = re.search(r"LinkIdAndLinkedBehavior = (-?\d+)", elem)
                d = re.search(r"ActivateDelay = ([-\d.e+]+)", elem)
                if m:
                    v = int(m.group(1)) & 0xFFFFFFFF
                    links.append(((v >> 24) & 0xFF, v & 0xFFFFFF, float(d.group(1)) if d else 0.0))
        seqs.append((name, events, nodes, links))
    return seqs


def main(path, provider, start=None, depth=3):
    pkg = Pkg(path)
    idx = pkg.find(provider)
    for name, events, nodes, links in sequences(pkg, idx):
        print(f"== sequence {name}: {len(events)} events, {len(nodes)} nodes, {len(links)} links")

        def targets(packed):
            i, n = packed >> 16, packed & 0xFFFF
            return links[i:i + n]

        def leaf(p):
            return p.split(".")[-1]

        def show(packed, indent, seen):
            for pin, bi, delay in targets(packed):
                if bi >= len(nodes):
                    print(f"{indent}pin {pin} -> <bad index {bi}>")
                    continue
                tgt = nodes[bi][0]
                d = f" (+{delay:.2f}s)" if delay else ""
                print(f"{indent}pin {pin} -> [{bi}] {leaf(tgt)}{d}")
                if bi not in seen and len(indent) // 4 < depth:
                    show(nodes[bi][1], indent + "    ", seen | {bi})

        if start is None:
            for ev, packed in events:
                if not targets(packed):
                    continue
                print(f"  event {ev}:")
                show(packed, "      ", set())
        else:
            for bi, (b, packed) in enumerate(nodes):
                if leaf(b) == start:
                    print(f"  from [{bi}] {start}:")
                    show(packed, "      ", {bi})


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    start = sys.argv[sys.argv.index("--from") + 1] if "--from" in sys.argv else None
    depth = int(sys.argv[sys.argv.index("--depth") + 1]) if "--depth" in sys.argv else 3
    main(args[0], args[1], start, depth)
