"""Local application comparisons distinguish encoding, order and edited values."""

import gzip
import json
import sys
from xml.etree import ElementTree as ET

import pytest
from bms_tool.__main__ import main
from bms_tool.caf import CafArchive, Q
from bms_tool.native_cv_compare import compare_cv
from bms_tool.native_cv_compile import compile_cv

from .test_native_cv_compile import example


@pytest.mark.parametrize("version", [66, 67])
def test_cv_compression_and_reordered_whole_fields(version):
    _, caf, release, catalog = example(version)
    image, _ = compile_cv(caf, release, catalog)
    same = compare_cv(image, release, catalog, observed=image)
    assert same["image_bytes_equal"] and same["expected_records"] == 8
    assert same["comparison_source"] == "native_image"
    changed = gzip.compress(gzip.decompress(image), compresslevel=1, mtime=0)
    result = compare_cv(image, release, catalog, observed=changed)
    assert not result["image_bytes_equal"] and result["expanded_bytes_equal"]
    assert result["match_except_compression_and_property_order"]
    c = CafArchive(caf)
    c.root[0][:] = list(reversed(c.root[0]))
    edited = c._copy_xml(ET.tostring(c.root))
    report = compare_cv(image, release, catalog, resaved_caf=edited)
    assert report["comparison_source"] == "recompiled_caf"
    assert report["resaved_caf_sha256"]
    assert not report["expanded_bytes_equal"] and report["graph_equal"]
    assert report["property_order_changes"] == 1 and not report["differences"]
    assert report["match_except_compression_and_property_order"]
    assert not report["field_writes"] and not report["runtime_verified"]


@pytest.mark.parametrize("version", [66, 67])
def test_cv_execution_permutation_is_a_change(version):
    _, caf, release, catalog = example(version)
    image, _ = compile_cv(caf, release, catalog)
    c = CafArchive(caf)
    order = c.root[1].find(f"{Q}property[@id='3117']")[0][0]
    order[0], order[1] = order[1], order[0]
    comparison = compare_cv(image, release, catalog, resaved_caf=c._copy_xml(ET.tostring(c.root)))
    assert (
        not comparison["graph_equal"]
        and not comparison["match_except_compression_and_property_order"]
    )
    assert comparison["execution_order_differences"] == 1
    assert comparison["differences"] == [
        {"class_id": 575, "instance": 1, "property": 3117, "change": "changed"}
    ]


def test_cv_native_record_reordering_requires_review():
    raw, caf, release, catalog = example()
    image, _ = compile_cv(caf, release, catalog)
    report = compare_cv(image, release, catalog, observed=raw)
    assert not report["record_order_equal"] and report["graph_equal"]
    assert not report["match_except_compression_and_property_order"]
    with pytest.raises(ValueError):
        compare_cv(image, release, catalog, observed=raw[:-1])
    with pytest.raises(ValueError, match="exactly one"):
        compare_cv(image, release, catalog, observed=raw, resaved_caf=caf)


def test_compare_cli_distinguishes_default_and_value_preservation(tmp_path, monkeypatch, capsys):
    _, caf, release, catalog = example()
    image, _ = compile_cv(caf, release, catalog)
    args = ["studio", "compare-cv"]
    for name, content in (
        ("catalog", catalog),
        ("release", release),
        ("expected", image),
        ("resaved-caf", caf),
    ):
        path = tmp_path / name
        path.write_bytes(content)
        args.extend(["--" + name, str(path)])
    monkeypatch.setattr(sys, "argv", args)
    main()
    assert json.loads(capsys.readouterr().out)["match_except_compression_and_property_order"]
    c = CafArchive(caf)
    (tmp_path / "resaved-caf").write_bytes(
        c._copy_xml(c.xml.replace(b"<float>10.0</float>", b"<float>2.5</float>", 1))
    )
    with pytest.raises(SystemExit) as failure:
        main()
    assert failure.value.code == 1
    output = capsys.readouterr().out
    report = json.loads(output)
    assert report["difference_count"] == 1 and report["differences"][0]["property"] == 3113
    assert "Sample unit" not in output
    assert not report["match_except_compression_and_property_order"]
