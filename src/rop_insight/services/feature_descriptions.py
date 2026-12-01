"""Factual descriptions for the three shared metrics; no legacy thresholds."""

from decimal import Decimal
from functools import lru_cache
from hashlib import sha256
from importlib.resources import files
import json
import math
import re

DESCRIPTION_VERSION = 'common-three-factual-1'
DEFINITIONS = (
    ('vessel_area_density_fov',
     '整体血管覆盖方面',
     '描述有效视野内血管像素的覆盖比例，用于记录本次分割得到的整体血管覆盖程度。',
     '可对照血管Mask与有效视野，核对分割覆盖是否完整。'),
    ('fractal_dimension',
     '血管网络形态复杂程度方面',
     '描述血管分割图的分形复杂程度，用于记录本次血管网络的形态复杂性。',
     '可结合原图与血管Mask核对网络形态；该数值不单独给出临床分期。'),
    ('sliding_window_max_density_gradient',
     '局部血管疏密变化方面',
     '描述滑动窗口计算得到的局部血管密度变化，用于记录血管分布的疏密差异。',
     '可对照局部血管分布与分割连续性，核对疏密变化或分割断裂。'),
)


def describe_features(features):
    by_name={item['key']:item for item in features}
    descriptions=[]
    for key,summary_context,explanation,review_hint in DEFINITIONS:
        feature=by_name[key]
        value=feature.get('value')
        available=(feature.get('status')=='available' and type(value) in (int,float) and math.isfinite(value))
        descriptions.append(dict(key=key,title=feature['title'],status='available' if available else 'unavailable',
            value=value if available else None,unit=feature['unit'],grid=feature['grid'],
            reason=None if available else feature.get('reason') or '未获得有效指标',
            summary_context=summary_context,explanation=explanation,
            review_hint=review_hint if available else '获得有效计算结果后再生成本项形态描述。',
            grade=None,reference_interval=None))
    return dict(rule_version=DESCRIPTION_VERSION,grading_applied=False,items=descriptions)

# P5-R3 signed descriptions. The P5 builder still calls describe_features above.
SIGNED_VERSION = 'P5-R2-text-policy-v4'
SIGNED_DIGEST = '52cab5c976095c4cf7c9077ceef83d3e8d7361b20dc645b137a2e4ff242f3074'
SCORE_EDITOR_NOTE = '与下列相应的评分正文并列，是否附加不依赖区间状态。'
HEX_SHA = re.compile(r'[0-9a-f]{64}')
# Role-specific digests from the frozen chapter-five source chain. The last
# two keys are the portable IDs in the reviewed P4 evidence, not file paths.
QUANT_HASHES = {
    'fusion_stage34/prepare.py': 'd8a33379f59f51fd0630ae64939981a5177210b6c4b3f1edcd8882a3101f6457',
    'common/spatial.py': '9c161600bf0495ee778e34725880d4ec083ed340ee77f232a8aba6fb78266fe6',
    'phase1_preprocess/preprocess_512.py': '26378eed26386afbaac2220b0f55a61274103e859352ecef88c12fa22970d38f',
    'phase2_features/automorph_metrics.py': 'e3057053fe8534c89ca2383416ccc5ccf389635b29c6a4b0bc75c4d6448fe9da',
    'phase2_features/ridge_annot_metrics.py': '00218b151144b622c1840dd50a24030d8010f131a2c4a926fa0dbab3ebe330df',
    'phase2_features/ridge_metrics.py': '7680b14b37b87269d6b603d220a2a0bf3fdadf7dcfbea39f9e1c46fc1347435d',
    'source_e96598c42e5eab52': 'f4e5b06ee8a0253e8fe0b137c75df3a7d0a35864898d28cabd1fb6fd623ad568',
    'source_b6f0421cce4e70ac': '822bfb970a177b1d26e679c372f6a6038f35cf861389d48a6bb44c00dde62d6a',
}
VESSEL_WEIGHT = 'bdabae77502648acd1c176bff6d5e3c8295da60f18f2f84fe1bcd6181d2b2ca4'
VESSEL_BACKEND = 'f66ec3f681520e7858350374ba03921be11cbfa2e77ce3edf85b4bc263a011e0'
SCORE_CONFIG = '6d29d36d878eb485c76e29f300cd79fc5b9442ef845ce69bdfe1df1da4f38d9b'
POSTERIOR = '3a7ba76ff7f175c5b974911d471db986666c839518fcb0ec726735606324b995'
NATIVE_PROTOCOL = 'reference_refresh native preprocessing + nearest inverse mapping'
NATIVE_EXCLUSION = 'zero mask as original Shenzhen protocol'
DEEP_GRID_KEYS = {'T1', 'S_median'}


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _digest(value):
    return isinstance(value, str) and HEX_SHA.fullmatch(value) is not None


def _decimal(value):
    if type(value) not in (int, float, Decimal):
        return None
    number = Decimal(str(value))
    return number if number.is_finite() else None


def classify_signed_value(value, limits):
    """Use unrounded stored values and exact, already validated decimal limits."""
    x = _decimal(value)
    if x is None:
        return None
    lower, upper = Decimal(limits['p25']), Decimal(limits['p75'])
    return '较低' if x < lower else '较高' if x > upper else '中间'


def _parse_signed_rules(raw):
    normalized = raw.replace(b'\r\n', b'\n')
    if sha256(normalized).hexdigest() != SIGNED_DIGEST:
        raise ValueError('未知或不匹配的签核规则资源')
    # The digest pins the entire reviewed schema, modes, decimal strings and
    # templates. No other file/version is accepted by this release.
    return json.loads(normalized)


@lru_cache(maxsize=1)
def _load_signed_rules():
    return _parse_signed_rules(files(__package__).joinpath('p5_r2_rules.json').read_bytes())


def _unique_module(modules, adapter):
    found = [item for item in modules.values() if _mapping(item).get('adapter_id') == adapter]
    return found[0] if len(found) == 1 else {}


def _same_geometry(geometry, image):
    fields = ('source_w', 'source_h', 'x1', 'x2', 'y1', 'y2', 'pad_x', 'pad_y', 'side', 'output_size')
    if any(type(geometry.get(k)) is not int for k in fields):
        return False
    w, h, x1, x2, y1, y2, px, py, side, grid = (geometry[k] for k in fields)
    return (type(image.get('width')) is int and type(image.get('height')) is int
            and (w, h) == (image['width'], image['height']) and grid == 512
            and 0 <= x1 < x2 <= w and 0 <= y1 < y2 <= h
            and side == max(x2 - x1, y2 - y1)
            and px == (side - (x2 - x1)) // 2 and py == (side - (y2 - y1)) // 2)


def _band_evidence(source, quant, key, x):
    """Check portable same-run evidence, without opening referenced artifacts."""
    q = _mapping(quant.get('values'))
    if (quant.get('state') != 'success' or quant.get('model_version') != 'chapter5_native_frozen'
            or quant.get('source_hashes') != QUANT_HASHES or q.get('source_hashes') != QUANT_HASHES
            or q.get('text_exclusion') != NATIVE_EXCLUSION):
        return 'quantification_protocol_unverified'
    modules = _mapping(source.get('modules'))
    image = _mapping(source.get('image'))
    vessel = _unique_module(modules, 'vascx_native')
    v = _mapping(vessel.get('values'))
    if (vessel.get('state') != 'success' or vessel.get('model_version') != 'vessels_july24_native_reference_refresh'
            or vessel.get('weights_sha256') != VESSEL_WEIGHT or v.get('weights_sha256') != VESSEL_WEIGHT
            or v.get('backend_sha256') != VESSEL_BACKEND or v.get('protocol') != NATIVE_PROTOCOL
            or not _digest(v.get('native_mask_sha256')) or not _digest(image.get('rgb_pixel_sha256'))
            or v.get('rgb_pixels_sha256') != image['rgb_pixel_sha256']):
        return 'native_vessel_protocol_unverified'
    if key not in DEEP_GRID_KEYS and not _same_geometry(_mapping(q.get('geometry_512')), image):
        return 'geometry_512_unverified'
    metrics = _mapping(q.get('metrics'))
    feature_values = _mapping(q.get('feature_values'))
    if _decimal(feature_values.get(key)) != x:
        return 'source_value_mismatch'
    if key != 'T1':
        metric = _mapping(metrics.get(key))
        # Backend reports the 512-grid ratios under the unit "无量纲".
        expected = (1024, '原后验相对评分') if key == 'S_median' else (512, '无量纲')
        if ((metric.get('grid'), metric.get('unit')) != expected or metric.get('status') != 'available'
                or _decimal(metric.get('value')) != x):
            return 'source_metric_unverified'
    if key == 'ridge_solidity':
        ridge = _unique_module(modules, 'imported_ridge')
        rv = _mapping(ridge.get('values'))
        # The pinned source divides nonnegative contour area by hull area +
        # epsilon. A strictly positive result excludes degenerate zero-area contours.
        if (ridge.get('state') != 'success' or rv.get('source') != 'user_imported_ridge'
                or not _digest(rv.get('file_sha256')) or ridge.get('masks') != ['ridge_mask.png']
                or not 0 < x <= 1):
            return 'ridge_contour_unverified'
    if key == 'S_median':
        score = _mapping(q.get('score'))
        n = score.get('valid_segments')
        if (score.get('status') != 'available' or _decimal(score.get('median')) != x
                or type(n) is not int or n < 5 or score.get('posterior_sha256') != POSTERIOR
                or q.get('posterior_config_sha256') != SCORE_CONFIG or quant.get('weights_sha256') != SCORE_CONFIG):
            return 'score_qc_or_posterior_unverified'
    return None


def _safe_reason(reason):
    # Reuse the existing portable snapshot redaction. Renderers own HTML escaping.
    from rop_insight.services.result_exporter import portable
    return portable(reason) if isinstance(reason, str) and reason.strip() else '原因未记录'


def _score_text(templates, value, source_score, projected):
    """Render only already validated interval data supplied by the builder."""
    lo, hi = projected.get('lower'), projected.get('upper')
    valid = (projected.get('interval_status') == 'available' and _decimal(lo) is not None
             and _decimal(hi) is not None and _decimal(lo) <= _decimal(value) <= _decimal(hi)
             and _decimal(lo) == _decimal(source_score.get('lower'))
             and _decimal(hi) == _decimal(source_score.get('upper')))
    if valid:
        return templates['score_and_interval_valid'].format(value=format(value, '.12g'),
                                                           lower=format(lo, '.12g'), upper=format(hi, '.12g'))
    return templates['score_valid_interval_unavailable'].format(
        value=format(value, '.12g'), reason=_safe_reason(projected.get('interval_reason')))


def _score_matches(value, projection, source_score):
    number = _decimal(value)
    return (number is not None and projection.get('status') == 'available'
            and source_score.get('status') == 'available'
            and number == _decimal(projection.get('median')) == _decimal(source_score.get('median')))


def _original_reason(feature, is_score, projection, source_score):
    if is_score:
        return projection.get('reason') or source_score.get('reason') or feature.get('reason')
    return feature.get('reason')


def describe_signed_features(features, source, *, score_projection=None):
    """Stage A entry point. No existing report path opts into it yet.

    Accept the builder's portable source and validated feature projection.
    Score projection is explicit so interval absence never proves score validity.
    """
    quant = _unique_module(_mapping(source.get('modules')), 'chapter5_quant')
    score_projection = _mapping(score_projection)
    qscore = _mapping(_mapping(quant.get('values')).get('score'))
    try:
        rules = _load_signed_rules()
    except (ValueError, OSError):
        # Keep the validated numbers and causes. Do not substitute earlier thresholds.
        items = []
        for f in features:
            x = f.get('value')
            failed = f.get('status') == 'failed' or quant.get('state') == 'failed'
            valid = not failed and f.get('status') == 'available' and _decimal(x) is not None
            is_score = f['key'] == 'S_median'
            if is_score:
                valid = valid and _score_matches(x, score_projection, qscore)
            name = f.get('title') or f['key']
            reason = None if valid else _safe_reason(_original_reason(f, is_score, score_projection, qscore))
            text = (f"{name}为 {format(x, '.12g')}（{f.get('unit', '未提供')}）。"
                    if valid else f"{name}{'计算失败' if failed else '不可用'}：{reason}。")
            items.append(dict(key=f['key'], title=name, value=x if valid else None,
                              status='available' if valid else 'failed' if failed else 'unavailable',
                              unit=f.get('unit'), grid=f.get('grid'), reason=reason,
                              grade=None, reference_id=None, thresholds_used=None, text=text,
                              fallback_reason='signed_rules_unavailable'))
        return dict(rule_version=None, grading_applied=False, items=items,
                    fallback_reason='signed_rules_unavailable')

    by_key = {f['key']: f for f in features}
    items = []
    for rule in rules['metrics']:
        key, name, templates = rule['metric'], rule['name'], rule['templates']
        f = by_key.get(key, {})
        score = key == 'S_median'
        x = score_projection.get('median') if score else f.get('value')
        number = _decimal(x)
        failed = f.get('status') == 'failed' or quant.get('state') == 'failed'
        valid = not failed and f.get('status') == 'available' and number is not None
        if score:
            valid = valid and _score_matches(f.get('value'), score_projection, qscore)
        item = dict(key=key, title=name, unit=rule['unit'], grid=rule['grid'],
                    definition=rule['definition'], value=x if valid else None,
                    status='available' if valid else 'failed' if failed else 'unavailable',
                    reason=None, grade=None, reference_id=None, thresholds_used=None,
                    fallback_reason=None)
        if not valid:
            item['reason'] = _safe_reason(_original_reason(f, score, score_projection, qscore))
            item['text'] = templates['failed' if failed else 'unavailable'].format(metric=name, reason=item['reason'])
        else:
            text = (_score_text(templates, x, qscore, score_projection) if score else
                    templates.get('valid_zero' if number == 0 else 'value_only', templates['value_only'])
                    .format(value=format(x, '.12g')))
            limits = rule['thresholds']
            if limits:
                item['fallback_reason'] = _band_evidence(source, quant, key, number)
                if item['fallback_reason'] is None:
                    grade = classify_signed_value(x, limits)
                    body = templates['banded']
                    if score:
                        body = body.removesuffix(SCORE_EDITOR_NOTE)
                    sentence = body.format(value=format(x, '.12g'), level=grade,
                                           reference=rules['reference']['label'])
                    text = text + sentence if score else sentence
                    item.update(grade=grade, reference_id=rule['reference_id'], thresholds_used=dict(limits))
            item['text'] = text
        items.append(item)
    return dict(rule_version=rules['rule_version'], signoff_id=rules['signoff_id'],
                rule_digest=SIGNED_DIGEST, reference=rules['reference'], grading_applied=any(i['grade'] for i in items), items=items)


VESSEL_FEATURES = ('T1', 'sliding_window_max_density_gradient', 'fractal_dimension',
                   'T3', 'vessel_area_density_fov', 'B3')
RIDGE_FEATURES = ('ridge_solidity', 'ridge_area_ratio_fov', 'ridge_outer_vessel_density',
                  'ridge_max_radius_ratio')


def summarize_morphology(items):
    """Summarize validated observations without deriving additional classifications."""
    valid = {item['key']: item for item in items if item['status'] == 'available'}

    def position(key, name):
        grade = valid[key]['grade']
        return f'{name}处于研究参考{grade}区间' if grade else f'已测得{name}'

    by_grade = {}
    for key, label in (('T1', '血管路径迂曲指数'), ('fractal_dimension', '血管网络分形维数'),
                       ('sliding_window_max_density_gradient', '最大局部血管密度变化')):
        if key in valid:
            by_grade.setdefault(valid[key]['grade'], []).append(label)
    vessel = []
    for grade, labels in by_grade.items():
        subject = '、'.join(labels)
        if not grade:
            vessel.append('已测得' + subject)
        else:
            shared = '均' if len(labels) > 1 else ''
            vessel.append(f'{subject}{shared}处于研究参考{grade}区间')

    vessel_detail = []
    if 'T3' in valid:
        vessel_detail.append('血管段曲率由 T3 表征')
    if 'vessel_area_density_fov' in valid:
        density = valid['vessel_area_density_fov']['value'] * 100
        vessel_detail.append(f'血管分割前景占有效视野的 {density:.3g}%')
    if 'B3' in valid:
        vessel_detail.append('有效区域内未统计到符合条件的三度骨架节点'
                             if valid['B3']['value'] == 0 else '有效区域内统计到符合条件的三度骨架节点')

    ridge = []
    if 'ridge_solidity' in valid:
        ridge.append(position('ridge_solidity', '最大 Ridge 区域的实心度'))
    if 'ridge_area_ratio_fov' in valid:
        area = valid['ridge_area_ratio_fov']['value'] * 100
        ridge.append(f'经既定处理的 Ridge 区域面积相当于有效视野面积的 {area:.3g}%')
    ridge_detail = []
    if 'ridge_max_radius_ratio' in valid:
        ridge_detail.append('已测得 Ridge 最远点相对于视野中心的径向位置')
    if 'ridge_outer_vessel_density' in valid:
        ridge_detail.append('有效 Ridge 外环内未统计到血管分割前景像素'
                            if valid['ridge_outer_vessel_density']['value'] == 0
                            else '有效 Ridge 外环内统计到血管分割前景')

    return {
        name: '。'.join('，'.join(group) for group in groups if group) + '。'
        if any(groups) else '本次无可用指标可供概括。'
        for name, groups in (('vessel', (vessel, vessel_detail)), ('ridge', (ridge, ridge_detail)))
    }
