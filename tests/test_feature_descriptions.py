from copy import deepcopy
from decimal import Decimal
from pathlib import Path

import pytest

from rop_insight.services import feature_descriptions as fd


@pytest.fixture
def inputs():
    rule = fd._load_signed_rules()
    features = []
    values = {}
    metrics = {}
    geometry = dict(source_w=512, source_h=512, x1=0, x2=512, y1=0, y2=512,
                    pad_x=0, pad_y=0, side=512, output_size=512)
    for item in rule["metrics"]:
        k = item["metric"]
        x = float(item["thresholds"]["p25"]) if item["thresholds"] else 0.1
        unit = "原后验相对评分" if k == "S_median" else "无量纲"
        f = dict(key=k, title=item["name"], status="available", value=x,
                 unit=unit, grid=item["grid"])
        features.append(f)
        values[k] = x
        metrics[k] = f.copy()
    rgb = "a" * 64
    score = dict(status="available", median=values["S_median"], lower=None, upper=None,
                 valid_segments=5, posterior_sha256=fd.POSTERIOR)
    modules = dict(
        q=dict(adapter_id="chapter5_quant", state="success", model_version="chapter5_native_frozen",
               source_hashes=fd.QUANT_HASHES.copy(), weights_sha256=fd.SCORE_CONFIG,
               values=dict(source_hashes=fd.QUANT_HASHES.copy(), text_exclusion=fd.NATIVE_EXCLUSION,
                           geometry_512=geometry, metrics=metrics, score=score, feature_values=values,
                           posterior_config_sha256=fd.SCORE_CONFIG)),
        v=dict(adapter_id="vascx_native", state="success", model_version="vessels_july24_native_reference_refresh",
               weights_sha256=fd.VESSEL_WEIGHT, values=dict(weights_sha256=fd.VESSEL_WEIGHT,
                   backend_sha256=fd.VESSEL_BACKEND, protocol=fd.NATIVE_PROTOCOL,
                   native_mask_sha256="b"*64, rgb_pixels_sha256=rgb)),
        r=dict(adapter_id="imported_ridge", state="success", masks=["ridge_mask.png"],
               values=dict(source="user_imported_ridge", file_sha256="c"*64)),
    )
    source = dict(modules=modules, image=dict(width=512, height=512, rgb_pixel_sha256=rgb))
    return features, source, dict(status="available", median=score["median"], interval_status="unavailable",
                                  interval_reason="未保存区间")


def describe(inputs):
    features, source, score = inputs
    out = fd.describe_signed_features(features, source, score_projection=score)
    return {r["key"]:r for r in out["items"]}


def test_published_rules_exactly_match_signed_document():
    path = Path(__file__).resolve().parents[1] / "docs/P5_R2_RULES.json"
    expected = path.read_bytes().replace(b"\r\n", b"\n")
    actual = fd.files(fd.__package__).joinpath("p5_r2_rules.json").read_bytes().replace(b"\r\n", b"\n")
    assert expected == actual
    assert fd._parse_signed_rules(actual)["rule_version"] == fd.SIGNED_VERSION
    with pytest.raises(ValueError):
        fd._parse_signed_rules(actual.replace(b"1.0300192884287542", b"1.03"))
    with pytest.raises(ValueError):
        fd._parse_signed_rules(actual.replace(b"policy-v4", b"policy-v3"))


@pytest.mark.parametrize("key", ["T1","sliding_window_max_density_gradient","fractal_dimension","ridge_solidity","S_median"])
def test_full_precision_boundaries(key):
    limits = next(r["thresholds"] for r in fd._load_signed_rules()["metrics"] if r["metric"] == key)
    lo, hi = (Decimal(limits[q]) for q in ("p25","p75"))
    eps = Decimal("1e-20")
    cases = [(lo-eps,"较低"),(lo,"中间"),(lo+eps,"中间"),
             (hi-eps,"中间"),(hi,"中间"),(hi+eps,"较高")]
    assert format(lo-eps, ".12g") == format(lo, ".12g")
    for value, grade in cases:
        assert fd.classify_signed_value(value, limits) == grade


def test_all_metrics_only_signed_items_can_get_bands(inputs):
    before = deepcopy(inputs)
    items = describe(inputs)
    rules = fd._load_signed_rules()["metrics"]
    assert len(items) == len(rules) == 11
    assert sum(i["grade"] is not None for i in items.values()) == 5
    for r in rules:
        i = items[r["metric"]]
        assert (i["unit"], i["definition"]) == (r["unit"], r["definition"])
        assert i["thresholds_used"] == r["thresholds"]
        assert bool(i["reference_id"]) == bool(r["thresholds"])
        assert i["text"] and "下列相应" not in i["text"]
    assert inputs == before
    assert "未保存区间" in items["S_median"]["text"]
    assert "[" not in items["S_median"]["text"]
    assert "深圳—西京研究参考样本" in items["T1"]["text"]


@pytest.mark.parametrize("kind,key,reason",[
    ("digest","T1","quantification_protocol_unverified"),
    ("vessel","T1","native_vessel_protocol_unverified"),
    ("geometry","fractal_dimension","geometry_512_unverified"),
    ("metric","sliding_window_max_density_gradient","source_metric_unverified"),
    ("ridge","ridge_solidity","ridge_contour_unverified"),
    ("qc","S_median","score_qc_or_posterior_unverified"),
    ("posterior","S_median","score_qc_or_posterior_unverified"),
])
def test_unverified_evidence_falls_back(inputs,kind,key,reason):
    _, s, _ = inputs
    q, v, r = (s["modules"][k] for k in ("q","v","r"))
    if kind=="digest":
        q["values"]["source_hashes"].pop("fusion_stage34/prepare.py")
    elif kind=="vessel":
        v["values"]["rgb_pixels_sha256"]="f"*64
    elif kind=="geometry":
        q["values"]["geometry_512"]["pad_x"]=9
    elif kind=="metric":
        q["values"]["metrics"][key]["grid"]=1024
    elif kind=="ridge":
        r["values"].pop("file_sha256")
    elif kind=="qc":
        q["values"]["score"]["valid_segments"]=4
    else:
        q["values"]["score"]["posterior_sha256"]="d"*64
    i=describe(inputs)[key]
    assert i["grade"] is None and i["reference_id"] is None and i["fallback_reason"]==reason
    assert i["status"]=="available" and i["value"] is not None


def test_score_interval_is_independent(inputs):
    _, source, score = inputs
    qscore=source["modules"]["q"]["values"]["score"]
    qscore.update(lower=2.0, upper=5.0)
    score.update(lower=2.0, upper=5.0, interval_status="available")
    i=describe(inputs)["S_median"]
    assert i["grade"]=="中间" and "[2, 5]" in i["text"]
    score.update(status="unavailable", reason="评分质控未通过")
    i=describe(inputs)["S_median"]
    assert i["grade"] is None and i["value"] is None and "[" not in i["text"]
    assert "评分质控未通过" in i["text"]


def test_special_zero_unavailable_and_failure_are_distinct(inputs):
    ff, source, _ = inputs
    ff = {r["key"]:r for r in ff}
    for k in ("B3","ridge_outer_vessel_density","ridge_solidity"):
        ff[k]["value"]=0
    q = source["modules"]["q"]["values"]
    q["feature_values"]["ridge_solidity"]=0
    q["metrics"]["ridge_solidity"]["value"]=0
    ff["ridge_area_ratio_fov"].update(status="unavailable", reason="Ridge 为空")
    i=describe(inputs)
    assert "未统计到" in i["B3"]["text"] and i["B3"]["status"]=="available"
    assert "未统计到" in i["ridge_outer_vessel_density"]["text"]
    assert i["ridge_solidity"]["fallback_reason"]=="ridge_contour_unverified"
    assert i["ridge_area_ratio_fov"]["value"] is None
    assert "Ridge 为空" in i["ridge_area_ratio_fov"]["text"]
    ff["ridge_outer_vessel_density"]["value"]=0.125
    assert "0.125" in describe(inputs)["ridge_outer_vessel_density"]["text"]
    source["modules"]["q"]["state"]="failed"
    assert all(r["value"] is None and "计算失败" in r["text"] for r in describe(inputs).values())


def test_rule_load_failure_preserves_facts_without_banding(inputs,monkeypatch):
    def missing():
        raise FileNotFoundError("private path")
    monkeypatch.setattr(fd,"_load_signed_rules",missing)
    out=fd.describe_signed_features(inputs[0],inputs[1],score_projection=inputs[2])
    assert not out["grading_applied"] and len(out["items"])==11
    assert all(r["value"] is not None and r["grade"] is None and "private path" not in r["text"] for r in out["items"])

    inputs[1]["modules"]["q"]["state"] = "failed"
    out = fd.describe_signed_features(inputs[0], inputs[1], score_projection=inputs[2])
    assert all(r["value"] is None and r["status"] == "failed" for r in out["items"])
