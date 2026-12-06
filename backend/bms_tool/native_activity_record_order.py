"""Place each new Activity and its descendants together in the native file."""

from collections import defaultdict

from .moi_identity import MoiIdentity
from .native_inputs import archive


def order_activity_records(original, candidate, root_ref):
    def key(app, row):
        start = row["offset"] + 6
        return app.data[start : start + 4]

    retained = [key(original, r) for r in original.records]
    retained_keys = set(retained)
    found = []
    children = defaultdict(list)
    added = {}
    insertion = None
    for row in candidate.records:
        oid = key(candidate, row)
        ref = candidate.reader.scalar(row, 32527)
        if oid in retained_keys:
            found.append(row)
            if ref == root_ref or (ref and ref.startswith(root_ref + ".")):
                insertion = len(found)
            continue
        if not ref or not ref.startswith(root_ref + ".") or ref in added:
            raise ValueError("A new native record has a missing, duplicate or foreign parent path.")
        added[ref] = row
        children[ref.rpartition(".")[0]].append(ref)

    if insertion is None or [key(candidate, r) for r in found] != retained:
        raise ValueError("The native root or the retained record order changed.")
    # Siblings retain their relative file order. Finish each complete subtree
    # before writing its next sibling, including the Activity's own port records.
    subtree = []
    pending = list(reversed(children[root_ref]))
    while pending:
        ref = pending.pop()
        subtree.append(added[ref])
        pending.extend(reversed(children.get(ref, ())))
    if len(subtree) != len(added):
        raise ValueError("A generated native record has no path to its owning Activity.")
    rows = found[:insertion] + subtree + found[insertion:]
    payload = archive(candidate, [candidate.data[r["offset"] : r["end_offset"]] for r in rows])
    reopened = MoiIdentity(payload)
    if reopened.reader.errors or [r["sha256"] for r in reopened.records] != [
        r["sha256"] for r in rows
    ]:
        raise ValueError("Native hierarchy serialization changed a record during readback.")
    return reopened
