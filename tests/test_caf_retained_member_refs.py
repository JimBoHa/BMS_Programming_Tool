"""Use exact, source-recorded engineering paths for renumbered diagram members."""

import pytest
from bms_tool.caf import CafArchive, Q
from bms_tool.caf_graph import CafGraph

from .test_caf_graph import REF, change, make_graph, pack

ORIGINAL = REF + ".2_10"
RETAINED = REF + ".2_310"


def drawing():
    return (
        CafArchive(make_graph())
        .xml.replace(ORIGINAL.encode() + b'"', RETAINED.encode() + b'"')
        .replace(
            b"<string>" + ORIGINAL.encode() + b"</string>",
            b"<string>" + RETAINED.encode() + b"</string>",
        )
    )


def test_render_and_edit_existing_wire_by_real_member_reference():
    data = drawing()
    g = CafGraph(pack(data))
    before = g.diagram(REF)
    assert not g.diagrams()["errors"]
    assert before["blocks"][0]["ref"] == RETAINED and before["blocks"][0]["instance"] == 10
    assert before["connections"][0]["source_ref"] == RETAINED
    copied, _ = g.rewire_sources([change()])
    after = CafGraph(copied).diagram(REF)
    assert (
        after["blocks"] == before["blocks"]
        and after["execution_order"] == before["execution_order"]
    )
    assert after["connections"][0]["source_ref"] == REF + ".2_11"
    assert g.archive.objects[RETAINED].get("objectid") == "10"
    assert (
        CafArchive(copied).objects[RETAINED].find(Q + "property[@id='32527']")[0][0].text
        == RETAINED
    )


@pytest.mark.parametrize(
    "condition",
    ["sibling", "wrong-owner", "wrong-kind", "stored-path", "object-id", "canonical-conflict"],
)
def test_reject_ambiguous_or_inconsistent_member_evidence(condition):
    data = drawing()
    if condition == "sibling":
        data = data.replace(
            b'<BACoid id="2">11</BACoid></data>', b'<BACoid id="2">10</BACoid></data>'
        )
    elif condition == "wrong-owner":
        data = data.replace(RETAINED.encode(), (REF + ".536_7.2_310").encode())
    elif condition == "wrong-kind":
        data = data.replace(RETAINED.encode(), (REF + ".3_310").encode())
    elif condition == "stored-path":
        data = data.replace(b"<string>" + RETAINED.encode(), b"<string>different")
    elif condition == "object-id":
        data = data.replace(b'objectid="10"', b'objectid="42"')
    else:
        data = data.replace((REF + ".2_11").encode(), ORIGINAL.encode())
    with pytest.raises(ValueError):
        CafGraph(pack(data)).diagram(REF)
