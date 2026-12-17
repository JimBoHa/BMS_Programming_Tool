"""Compare two private CV engineering images without granting a transfer capability."""

from .caf import CafArchive
from .moi_identity import MoiIdentity, sha
from .native_caf_export import export_caf
from .native_cv_compile import _graphs, compile_cv
from .native_inputs import raw_property, record_instance


def _index(image, release, catalog):
    caf, _ = export_caf(image, release, catalog, cv=True)
    diagrams = _graphs(CafArchive(caf))
    app = MoiIdentity(image)
    records = {}
    ordered = [app.data[:14]]
    previous = 14
    for row in app.records:
        identity = row["class_id"], record_instance(app, row)
        if identity in records:
            raise ValueError("Duplicate CV record identity.")
        records[identity] = row
        # Keep frame length, header, identity, entire property encodings and
        # closing tag. Only permute complete property slices within a record.
        start = row["offset"] + 12
        ordered.append(app.data[previous:start])
        fields = {}
        for pid, prop in row["properties"].items():
            end = prop["value_end_offset"]
            fields[pid] = app.data[start:end]
            start = end
        ordered.extend(fields[key] for key in sorted(fields))
        previous = row["end_offset"]
        ordered.append(app.data[start:previous])
    return app, records, b"".join(ordered), diagrams


def compare_cv(expected, release, catalog, *, observed=None, resaved_caf=None):
    """Report differences, keeping native readback separate from editor interoperability."""
    if (observed is None) == (resaved_caf is None):
        raise ValueError("Supply exactly one observed image or resaved CAF.")
    if resaved_caf is not None:
        observed, _ = compile_cv(resaved_caf, release, catalog)
    a, left, sorted_a, graph_a = _index(expected, release, catalog)
    b, right, sorted_b, graph_b = _index(observed, release, catalog)
    changes = []
    count = 0

    def record(change):
        nonlocal count
        count += 1
        if len(changes) < 100:
            changes.append(change)

    reordered = 0
    for cid, instance in sorted(left.keys() | right.keys()):
        key = cid, instance
        item = {"class_id": cid, "instance": instance}
        if key not in left or key not in right:
            record({**item, "record": "added" if key in right else "missing"})
            continue
        old, new = left[key]["properties"], right[key]["properties"]
        if old.keys() == new.keys() and list(old) != list(new):
            reordered += 1
        for pid in sorted(old.keys() | new.keys()):
            if raw_property(a, left[key], pid) != raw_property(b, right[key], pid):
                kind = "changed"
                if pid not in old:
                    kind = "added"
                elif pid not in new:
                    kind = "missing"
                record({**item, "property": pid, "change": kind})
    graph_equal = graph_a == graph_b
    order_equal = list(left) == list(right)
    sequences = {
        ref
        for ref in graph_a.keys() | graph_b.keys()
        if graph_a.get(ref, {}).get("execution_order")
        != graph_b.get(ref, {}).get("execution_order")
    }
    identical = expected == observed
    expanded = a.data == b.data
    match = sorted_a == sorted_b and not count and graph_equal and order_equal
    return {
        "profile": "cv-image-comparison/1",
        "comparison_source": "recompiled_caf" if resaved_caf is not None else "native_image",
        "expected_sha256": sha(expected),
        "compared_image_sha256": sha(observed),
        "resaved_caf_sha256": sha(resaved_caf) if resaved_caf is not None else None,
        "release_sha256": sha(release),
        "catalog_sha256": sha(catalog),
        "image_bytes_equal": identical,
        "expanded_bytes_equal": expanded,
        "expected_records": len(left),
        "expected_properties": sum(len(r["properties"]) for r in left.values()),
        "record_order_equal": order_equal,
        "property_order_changes": reordered,
        "graph_equal": graph_equal,
        "execution_order_differences": len(sequences),
        "difference_count": count,
        "differences": changes,
        "differences_truncated": count > len(changes),
        "match_except_compression_and_property_order": match,
        "saved_parameters_compared": False,
        "field_writes": False,
        "runtime_verified": False,
    }
