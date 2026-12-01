from copy import deepcopy
import hashlib
import json
import math
import re
from pathlib import Path
from threading import Event

import pytest
from PyQt6.QtGui import QImage
from rop_insight.inference.svm_backend import FEATURES
from rop_insight.models.analysis_result import (AnalysisOutput,ClassificationData,ModuleState,
    ImageContext,AnalysisRun,ModuleResult,MaskData)
from rop_insight.services.analysis_config import AnalysisConfig,ModuleConfig
from rop_insight.services.image_loader import ImageLoader
from rop_insight.models.report import ReportDocument
from rop_insight.services import feature_descriptions as signed_rules, report_builder
from rop_insight.services.report_builder import build_report,report_from_result,snapshot_result
from rop_insight.services.report_template import render_html,render_text,number
from rop_insight.services import report_exporter
from rop_insight.services.result_exporter import ExportSnapshot,export_bundle
from rop_insight.ui.main_window import MainWindow


@pytest.fixture
def report_source():
    feature_values={name:1.2345678901234567 for name in FEATURES}
    metrics={name:dict(value=value,unit='无量纲',grid=1024 if name in ('T3','B3','S_median') else 512,status='available',reason=None)
             for name,value in feature_values.items() if name!='T1'}
    def module(adapter,values=None):
        return dict(state='success',enabled=True,adapter_id=adapter,model_version='test_v1',device='cpu',
            weights_sha256='a'*64,dependencies=[],source_hashes={},preprocessing={},postprocessing={},masks=[],values=values or {})
    modules=dict(ridge=module('imported_ridge',{'source':'user_imported_ridge'}),vessel=module('vascx_native'),
        staging=module('a6_shenzhen'),quantification=module('chapter5_quant',dict(metrics=metrics,feature_values=feature_values,
            score=dict(status='available',median=feature_values['S_median'],lower=1.,upper=2.,ci95_width=1.,valid_segments=12))),
        auxiliary=module('chapter5_svm',dict(auxiliary_classification=dict(status='available',prediction='Stage 2',
            probabilities=None,probability_calibrated=False))))
    modules['ridge']['masks']=['ridge_mask.png'];modules['vessel']['masks']=['vessel_mask.png']
    modules['staging']['deep_classification']=dict(classes=['Normal','Stage 1','Stage 2','Stage 3'],
        probabilities=[.1,.2,.3,.4],prediction='Stage 3')
    return dict(schema_version=1,image=dict(image_id='image-test',width=12,height=8,format='PNG',file_sha256='b'*64,rgb_pixel_sha256='c'*64),
        run=dict(run_id='run-test',status='success',started_at='2026-11-25T00:00:00+00:00',finished_at='2026-11-25T00:01:00+00:00',
            software_version='test',code_revision='d'*40,code_dirty=False),modules=modules)


def test_all_report_values_keep_precision_and_independent_sources(report_source):
    before=deepcopy(report_source)
    report=report_from_result(report_source)
    data=report.data
    assert [f['key'] for f in data['features']]==list(FEATURES)
    assert data['features'][3]['grid']==1024
    assert data['features'][3]['value']==report_source['modules']['quantification']['values']['feature_values']['T1']
    assert data['a6']['prediction']=='Stage 3'
    assert data['svm']['prediction']=='Stage 2' and data['svm']['probabilities'] is None
    assert data['structures'][0]['source']=='用户导入'
    assert data['score']['median']==1.2345678901234567
    assert report_source==before
    data['a6']['prediction']='changed'
    assert report.data['a6']['prediction']=='Stage 3'


@pytest.mark.parametrize('state',['failed','skipped','cancelled'])
def test_failed_module_never_publishes_stale_success(report_source,state):
    report_source['run']['status']='partial_success'
    for name in ('staging','quantification','auxiliary'):report_source['modules'][name]['state']=state
    data=report_from_result(report_source).data
    assert data['a6']['probabilities'] is None
    assert all(item['value'] is None for item in data['features'])
    assert data['score']['median'] is None and data['svm']['prediction'] is None
    text=render_text(report_from_result(report_source))
    assert '部分成功' in text and '常见范围' not in text


@pytest.mark.parametrize('value',[None,float('nan'),float('inf'),float('-inf'),True])
def test_missing_and_nonfinite_values_are_not_zero_or_normal(report_source,value):
    quant=report_source['modules']['quantification']['values']
    quant['feature_values']['T1']=value
    quant['metrics']['T3']['value']=value
    quant['score']['median']=value
    data=report_from_result(report_source).data
    assert data['features'][3]['value'] is None
    assert next(f for f in data['features'] if f['key']=='T3')['value'] is None
    assert data['score']['status']=='unavailable'
    assert all(term not in render_text(report_from_result(report_source)) for term in ('大致处于常见范围','plus样','综合印象'))


def test_html_escaping_paths_and_shared_preview_sections(report_source):
    report_source['modules']['staging']['model_version']='<b>中文&</b>'
    report_source['modules']['quantification']['values']['metrics']['T3'].update(value=None,status='unavailable',reason='<script>alert(1)</script>')
    report_source['modules']['vessel']['values']['artifacts_dir']=r'E:\private\patient'
    report=report_from_result(report_source)
    html=render_html(report);text=render_text(report)
    assert '<script>' not in html and '<img src=' not in html
    assert '&lt;script&gt;' in html and '&lt;b&gt;' not in html
    assert 'private' not in report.payload_json
    for term in ('ROP 智能分期','连续严重程度评分','SVM 辅助分类','结果说明','分析状态与来源'):
        assert term in html and term in text
    assert '血管结构量化结果' in render_text(report,False)


@pytest.mark.parametrize('change',[dict(schema_version=2),dict(run=dict(run_id='run',status='running',finished_at=None)),
    dict(modules={'pending':dict(state='pending')})])
def test_invalid_or_unfinished_analysis_rejected(report_source,change):
    report_source.update(change)
    with pytest.raises(ValueError):report_from_result(report_source)


def test_conflicting_sources_and_uncalibrated_probabilities_rejected(report_source):
    report_source['modules']['other_a6']=deepcopy(report_source['modules']['staging'])
    report_source['modules']['auxiliary']['values']['auxiliary_classification']['probabilities']=[.1,.2,.3,.4]
    data=report_from_result(report_source).data
    assert data['a6']['status']=='unavailable' and data['svm']['status']=='unavailable'


def test_pdf_content_roundtrip_and_atomic_manifest(report_source,tmp_path,qtbot):
    report=report_from_result(report_source)
    folder=report_exporter.export_report_bundle(report,tmp_path)
    pages,text=report_exporter.pdf_text(folder/'report.pdf')
    assert pages>=2
    normalized=''.join(text.split())
    for term in ('血管迂曲指标T1','95%后验区间','SVM辅助类别：Stage2','不作为临床分期或诊断依据',number(report.data['score']['median'])):
        assert ''.join(term.split()) in normalized
    assert (folder/'report_detail.txt').read_text(encoding='utf-8')==render_text(report)
    assert json.loads((folder/'report.json').read_text(encoding='utf-8'))==report.data
    manifest=json.loads((folder/'report_manifest.json').read_text(encoding='utf-8'))
    assert manifest['run_id']=='run-test' and manifest['input_file_sha256']=='b'*64
    for name,item in manifest['artifacts'].items():
        assert hashlib.sha256((folder/name).read_bytes()).hexdigest()==item['sha256']
    again=report_exporter.export_report_bundle(report,tmp_path)
    assert folder!=again and (folder/'report.pdf').is_file()


def test_long_chinese_unavailable_reasons_paginate_without_dropping_text(report_source,tmp_path,qtbot):
    quant=report_source['modules']['quantification']['values']
    reason='长文本核对：该指标缺失，应结合本次模块状态查看。'*12
    for metric in quant['metrics'].values():metric.update(value=None,status='unavailable',reason=reason)
    quant['feature_values']['T1']=None
    quant['score']=dict(status='unavailable',reason='有效血管段不足',median=None,lower=None,upper=None,ci95_width=None)
    report_source['modules']['auxiliary']['values']['auxiliary_classification']=dict(status='unavailable',reason='评分未通过质量规则')
    report=report_from_result(report_source)
    folder=report_exporter.export_report_bundle(report,tmp_path)
    pages,text=report_exporter.pdf_text(folder/'report.pdf')
    compact=''.join(text.split())
    assert pages>=3
    assert compact.count('长文本核对')==render_text(report).count('长文本核对')
    assert 'SVM结果不可用' in compact and '分析模块状态与来源' in compact
    from PyQt6.QtPdf import QPdfDocument
    pdf=QPdfDocument(None)
    try:
        pdf.load(str(folder/'report.pdf'))
        svm_pages=[''.join(pdf.getAllText(i).text().split()) for i in range(pdf.pageCount())
                   if 'SVM结构辅助分类' in ''.join(pdf.getAllText(i).text().split())]
        assert len(svm_pages)==1 and 'SVM结果不可用' in svm_pages[0]
    finally:pdf.close()


@pytest.mark.parametrize('failure',['pdf','json','publish','collision'])
def test_report_write_failure_publishes_nothing(report_source,tmp_path,monkeypatch,failure,qtbot):
    def fail(*args,**kwargs):raise OSError('disk full')
    if failure=='pdf':monkeypatch.setattr(report_exporter,'write_pdf',fail)
    elif failure=='json':monkeypatch.setattr(report_exporter,'_write_text',fail)
    elif failure=='publish':monkeypatch.setattr(report_exporter.os,'rename',fail)
    else:
        class Fixed:
            hex='fixed'
        monkeypatch.setattr(report_exporter,'uuid4',Fixed)
        (tmp_path/'rop-report-fixed').mkdir()
        (tmp_path/'rop-report-fixed/keep.txt').write_text('keep')
    before=set(tmp_path.iterdir())
    with pytest.raises(OSError):report_exporter.export_report_bundle(report_from_result(report_source),tmp_path)
    assert set(tmp_path.iterdir())==before


def _live_result(source,image_file):
    document=ImageLoader().load(image_file('synthetic_report.png',12,8))
    context=ImageContext.from_document(document)
    configs=[];modules={}
    for name,item in source['modules'].items():
        configs.append(ModuleConfig(module_id=name,enabled=True,adapter_id=item['adapter_id'],device='cpu',
            model_version=item['model_version'],weights_sha256=item['weights_sha256']))
        masks=tuple(MaskData(name,12,8,b'\0'*95+b'\1') for f in item['masks'])
        classification=ClassificationData(tuple(item['deep_classification']['probabilities'])) if 'deep_classification' in item else None
        modules[name]=ModuleResult(name,ModuleState.SUCCESS,output=AnalysisOutput(deepcopy(item['values']),masks,classification),model_version=item['model_version'])
    run=AnalysisRun('live-run',context.image_id,AnalysisConfig(tuple(configs)),modules,status='success',finished_at='done')
    return context,run


def test_live_snapshot_matches_p4_json_and_survives_clear(report_source,image_file,tmp_path,qtbot,monkeypatch):
    context,run=_live_result(report_source,image_file)
    snapshot=ExportSnapshot.capture(context,run)
    live=build_report(snapshot)
    folder=export_bundle(snapshot,tmp_path)
    saved=report_from_result(json.loads((folder/'result.json').read_text(encoding='utf-8')))
    assert live.data['source_snapshot_sha256']==saved.data['source_snapshot_sha256']
    assert live.data['features']==saved.data['features']
    window=MainWindow();qtbot.addWidget(window);window.show()
    assert not window.report_button.isEnabled()
    window.analysis.context=context;window.analysis.current_run=run;window._update_analysis()
    assert window.report_button.isEnabled()
    dialog=window.preview_report()
    assert dialog is not None and dialog.isVisible()
    assert 'Ridge 结构量化结果' in dialog.browsers[1].toPlainText()
    assert set(dialog.images) == {'original', 'ridge', 'vessel', 'overlay'}
    from PyQt6.QtCore import QUrl
    from PyQt6.QtGui import QTextDocument
    preview = dialog.images['original']
    assert dialog.images['overlay'] != preview
    for browser in dialog.browsers:
        assert browser.document().resource(QTextDocument.ResourceType.ImageResource,
                                           QUrl('rop-preview:/original')) == preview
    assert 'rop-preview:/' not in dialog.report.payload_json
    assert not dialog.browsers[1].openExternalLinks()
    before=dialog.report.payload_json
    window.clear_image()
    assert not dialog.isVisible() and not window.report_button.isEnabled()
    assert dialog.report.payload_json==before


def test_report_export_thread_failure_retry_and_close(report_source,image_file,tmp_path,qtbot):
    context,run=_live_result(report_source,image_file)
    window=MainWindow();qtbot.addWidget(window);window.show()
    window.analysis.context=context;window.analysis.current_run=run;window._update_analysis()
    dialog=window.preview_report()
    def fail(*args):raise OSError('failure')
    window.report_exporter.job=fail
    with qtbot.waitSignal(window.report_exporter.finished):assert dialog.export_to(tmp_path/'report.pdf')
    assert '导出失败' in dialog.status.text() and dialog.export_button.isEnabled()
    entered,release=Event(),Event()
    def slow(report,request):
        entered.set();release.wait(5)
        return report_exporter.export_report_file(report,request)
    window.report_exporter.job=slow
    assert dialog.export_to(tmp_path/'report.pdf')
    qtbot.waitUntil(entered.is_set)
    window.close();assert window.isVisible() and not window.report_button.isEnabled()
    release.set()
    qtbot.waitUntil(lambda:not window.report_exporter.busy and not window.isVisible(),timeout=10000)
    assert (tmp_path/'report.pdf').is_file()
    assert sorted(path.name for path in tmp_path.iterdir()) == ['report.pdf', 'synthetic_report.png']


def descriptions(report):
    return {item['key']: item for item in report.data['feature_descriptions']['items']}


@pytest.fixture
def signed_source(report_source):
    """Synthetic portable snapshot with frozen provenance, not a real inference."""
    data = report_source
    image = data['image']
    quant = data['modules']['quantification']
    v = data['modules']['vessel']
    r = data['modules']['ridge']
    quant.update(model_version='chapter5_native_frozen', source_hashes=signed_rules.QUANT_HASHES.copy(),
                 weights_sha256=signed_rules.SCORE_CONFIG)
    quant['values'].update(source_hashes=signed_rules.QUANT_HASHES.copy(),
        text_exclusion=signed_rules.NATIVE_EXCLUSION, posterior_config_sha256=signed_rules.SCORE_CONFIG,
        geometry_512=dict(source_w=image['width'], source_h=image['height'], x1=0, x2=12,
                          y1=0, y2=8, side=12, pad_x=0, pad_y=2, output_size=512))
    v.update(model_version='vessels_july24_native_reference_refresh', weights_sha256=signed_rules.VESSEL_WEIGHT)
    v['values'].update(weights_sha256=signed_rules.VESSEL_WEIGHT, backend_sha256=signed_rules.VESSEL_BACKEND,
        protocol=signed_rules.NATIVE_PROTOCOL, rgb_pixels_sha256=image['rgb_pixel_sha256'], native_mask_sha256='f'*64)
    r['values']['file_sha256']='e'*64
    quant['values']['metrics']['S_median']['unit']='原后验相对评分'
    quant['values']['score'].update(posterior_sha256=signed_rules.POSTERIOR, lower=2., upper=6., ci95_width=4.)
    for key, val in {'T1':1.04, 'fractal_dimension':1.35, 'sliding_window_max_density_gradient':.18,
                     'ridge_solidity':.45, 'S_median':4.}.items():
        set_signed_value(data,key,val)
    return data


def set_signed_value(source, key, value):
    q = source['modules']['quantification']['values']
    q['feature_values'][key] = value
    if key != 'T1':
        q['metrics'][key]['value'] = value
    if key == 'S_median':
        q['score']['median'] = value


def test_signed_descriptions_built_once_and_reused_in_previews(signed_source, monkeypatch, qtbot):
    from rop_insight.services.export_controller import ExportController
    from rop_insight.ui.report_dialog import ReportDialog
    original = report_builder.describe_signed_features
    calls = []
    def counted(*a, **kw):
        calls.append(1)
        return original(*a, **kw)
    monkeypatch.setattr(report_builder, 'describe_signed_features', counted)
    before = deepcopy(signed_source)
    report = report_from_result(signed_source)
    data = report.data
    items = descriptions(report)
    assert data['template_version'] == 'p5-signed-3'
    assert len(items) == 11 and sum(x['grade']=='中间' for x in items.values())==5
    assert all(x['thresholds_used'] is None and not x['grade'] and x['definition']
               for x in items.values() if x['key'] in set(FEATURES)-{
                   'T1','fractal_dimension','sliding_window_max_density_gradient','ridge_solidity','S_median'})
    assert signed_source == before
    exporter = ExportController()
    dialog = ReportDialog(report, exporter, lambda *_: False)
    qtbot.addWidget(dialog)
    for detailed, browser in zip((False, True),dialog.browsers):
        plain = render_text(report, detailed)
        assert plain.count(report_builder.CLINICAL_LIMITATION)==1
        assert '| 血管迂曲指数 T1 | 1.0400 | 无量纲 | 中间 |' in plain
        assert '研究参考统计位置：中间' in browser.toPlainText()
        assert plain.count('95% 后验区间：') == 1
        assert '下列相应' not in plain
        group = plain.split('【血管与 Ridge 结构综合分析】')[1].split('【SVM 辅助分类】')[0]
        assert report.data['morphology']['vessel'] in group
        assert report.data['morphology']['ridge'] in group
    short, full = (render_text(report, detailed) for detailed in (False, True))
    assert 'Stage 3：40.00%' in full and '40.00%' not in short
    assert '模型预测类别：Stage 3' in short
    assert items['T1']['definition'] in full and items['T1']['definition'] not in short
    assert set(calls)=={1} and len(calls)==1


@pytest.mark.parametrize('key,edge',[
    (k,edge) for k in ('T1','fractal_dimension','ridge_solidity',
                        'sliding_window_max_density_gradient','S_median') for edge in ('p25','p75')])
def test_signed_threshold_boundary_in_report(signed_source,key,edge):
    rule = next(r for r in signed_rules._load_signed_rules()['metrics'] if r['metric']==key)
    exact = float(rule['thresholds'][edge])
    neighbor = math.nextafter(exact, -math.inf if edge=='p25' else math.inf)
    assert number(neighbor)==number(exact)
    for value, expected in ((exact,'中间'),(neighbor,'较低' if edge=='p25' else '较高')):
        set_signed_value(signed_source,key,value)
        item = descriptions(report_from_result(signed_source))[key]
        assert item['grade']==expected and item['value']==value


@pytest.mark.parametrize('score_valid,interval_valid',[(True,True),(True,False),(False,False),(False,True)])
def test_report_score_and_interval_independent(signed_source,score_valid,interval_valid):
    q = signed_source['modules']['quantification']['values']
    q['score'].update(status='available' if score_valid else 'unavailable',
                      reason=None if score_valid else '原评分不可用',
                      interval_status='available' if interval_valid else 'unavailable',
                      interval_reason=None if interval_valid else '原区间未保存')
    if not interval_valid:
        q['score'].update(lower=None,upper=None,ci95_width=None)
    before = deepcopy(signed_source)
    report = report_from_result(signed_source)
    projection, item = report.data['score'], descriptions(report)['S_median']
    assert projection['median']==(4. if score_valid else None)
    assert item['grade']==('中间' if score_valid else None)
    for detailed in (False,True):
        text=render_text(report,detailed)
        if score_valid and interval_valid:
            assert '[2, 6]' in text
        elif score_valid:
            assert '原区间未保存' in text and '连续严重程度评分：4' in text
        else:
            assert '原评分不可用' in text
        if not (score_valid and interval_valid):
            assert '[2, 6]' not in text and projection['lower'] is None
    assert signed_source==before


def test_old_p4_missing_evidence_value_only_and_legacy_p5_renderable(report_source):
    report = report_from_result(report_source)
    items = descriptions(report)
    assert len(items)==11 and not any(i['grade'] for i in items.values())
    assert items['T1']['value']==1.2345678901234567
    assert 'quantification_protocol_unverified' == items['T1']['fallback_reason']
    legacy = report.data
    legacy['template_version']='p5-factual-2'
    legacy['feature_descriptions']=signed_rules.describe_features(legacy['features'])
    for key in ('interval_status','interval_reason'):
        legacy['score'].pop(key)
    old_doc = ReportDocument(json.dumps(legacy))
    assert '血管量化文字摘要' in render_text(old_doc,False)
    assert '重合指标分项说明' in render_html(old_doc)
    assert '95%后验区间：[1, 2]' in render_text(old_doc)


def test_signed_projected_description_does_not_change_source_hash(signed_source,monkeypatch):
    good = report_from_result(signed_source).data
    expected=hashlib.sha256(json.dumps(good['source'],ensure_ascii=False,sort_keys=True,
                                      separators=(',',':'),allow_nan=False).encode('utf-8')).hexdigest()
    def missing():
        raise FileNotFoundError('local resource')
    monkeypatch.setattr(signed_rules,'_load_signed_rules',missing)
    fallback=report_from_result(signed_source)
    assert expected==good['source_snapshot_sha256']==fallback.data['source_snapshot_sha256']
    assert fallback.data['source']==good['source']
    assert not fallback.data['feature_descriptions']['grading_applied']
    assert '[2, 6]' in render_text(fallback)
    before=deepcopy(signed_source)
    def bad(*a,**kw):
        raise ValueError('构建失败')
    monkeypatch.setattr(report_builder,'describe_signed_features',bad)
    with pytest.raises(ValueError,match='构建失败'):
        report_from_result(signed_source)
    assert signed_source==before


def test_conflicting_quantification_cannot_publish_descriptions(signed_source):
    signed_source['modules']['duplicate']=deepcopy(signed_source['modules']['quantification'])
    report=report_from_result(signed_source)
    assert all(i['grade'] is None and i['value'] is None for i in descriptions(report).values())
    assert 'A6 模型结果不可用' not in render_text(report)
    assert 'source_conflict' in report.payload_json and 'source_conflict' not in render_text(report)


@pytest.mark.parametrize('value',[None,float('nan'),float('inf'),float('-inf'),True])
def test_signed_description_does_not_describe_invalid_value(report_source,value):
    report_source['modules']['quantification']['values']['metrics']['fractal_dimension']['value']=value
    report=report_from_result(report_source)
    item=descriptions(report)['fractal_dimension']
    assert item['status']=='unavailable' and item['value'] is None and item['grade'] is None
    assert '| 血管分形维数 FD | 不可用 |' in render_text(report,False)


def test_signed_zero_empty_ridge_and_failure(report_source):
    q=report_source['modules']['quantification']
    metrics=q['values']['metrics']
    for key in ('B3','ridge_outer_vessel_density'):
        metrics[key]['value']=0.
    metrics['ridge_area_ratio_fov'].update(value=None,status='unavailable',reason='<script>Ridge 为空</script>')
    r=report_from_result(report_source)
    assert '未统计到符合条件的三度骨架节点' in render_text(r)
    assert '未统计到血管分割前景像素' in render_text(r)
    assert '<script>' not in render_html(r) and '&lt;script&gt;Ridge 为空&lt;/script&gt;' in render_html(r)
    assert descriptions(r)['ridge_area_ratio_fov']['value'] is None
    q.update(state='failed',error={'code':'quant_error','message':'原量化异常'})
    failed=report_from_result(report_source)
    assert all(t in render_text(failed) for t in ('计算失败','原量化异常'))
    assert all(i['value'] is None for i in descriptions(failed).values())


def test_signed_descriptions_flow_to_existing_export_without_changing_source_precision(report_source,tmp_path,qtbot):
    report=report_from_result(report_source)
    folder=report_exporter.export_report_bundle(report,tmp_path)
    _,text=report_exporter.pdf_text(folder/'report.pdf')
    compact=''.join(text.split())
    for term in ('量化指标描述','分形特征','分析模块状态与来源'):
        assert term in compact
    saved=json.loads((folder/'report.json').read_text(encoding='utf-8'))
    assert saved['feature_descriptions']==report.data['feature_descriptions']
    assert saved['features']==report.data['features']
    assert descriptions(report)['vessel_area_density_fov']['value']==1.2345678901234567


def test_oversized_reason_row_preserves_every_line_across_pages(report_source,tmp_path,qtbot):
    metric=report_source['modules']['quantification']['values']['metrics']['sliding_window_max_density_gradient']
    metric.update(value=None,status='unavailable',reason='超长原因校验。'*800)
    report=report_from_result(report_source)
    folder=report_exporter.export_report_bundle(report,tmp_path)
    pages,text=report_exporter.pdf_text(folder/'report.pdf')
    # A marker may wrap between pages, with the known footer/header inserted
    # between its characters in extracted text. Compare the body without them.
    text=re.sub(r'ROP-Insight\s*\|\s*研究辅助分析报告','',text)
    text=re.sub(r'第\s*\d+\s*/\s*\d+\s*页','',text)
    compact=''.join(text.split()).replace('指标数值/状态单位网格','')
    assert pages>3
    assert compact.count('超长原因校验')==render_text(report).count('超长原因校验')
    assert '分析模块状态与来源' in compact and report.data['source']['image']['file_sha256'] not in compact


@pytest.mark.parametrize('interval_available', [True, False])
def test_signed_bundle_reuses_frozen_decisions_in_every_format(signed_source, tmp_path, qtbot,
                                                            monkeypatch, interval_available):
    """Synthetic portable inputs exercise export with and without the original interval."""
    if not interval_available:
        score = signed_source['modules']['quantification']['values']['score']
        score.update(interval_status='unavailable', interval_reason='合成用例：原区间未保存',
                     lower=None, upper=None, ci95_width=None)
    report = report_from_result(signed_source)
    data = report.data
    items = descriptions(report)
    assert sum(item['grade'] is not None for item in items.values()) == 5

    def forbidden(*args, **kwargs):
        pytest.fail('export reran grade evaluation')

    monkeypatch.setattr(report_builder, 'describe_signed_features', forbidden)
    monkeypatch.setattr(signed_rules, 'classify_signed_value', forbidden)
    bundle = report_exporter.export_report_bundle(report, tmp_path)
    summary = (bundle/'report_summary.txt').read_text(encoding='utf8')
    detail = (bundle/'report_detail.txt').read_text(encoding='utf8')
    html = (bundle/'report.html').read_text(encoding='utf8')
    saved = json.loads((bundle/'report.json').read_text(encoding='utf8'))
    _, pdf = report_exporter.pdf_text(bundle/'report.pdf')
    compact = lambda text: ''.join(text.split())
    extracted = compact(pdf)
    assert saved == data
    for key, item in items.items():
        assert compact(item['text']) in extracted  # PDF retains the prior layout until stage two.
        if key != 'S_median':
            from rop_insight.services.report_template import measurement
            row = ' | '.join((item['title'], measurement(item), item['unit'], item['grade'] or '—'))
            assert row in summary and row in detail
            assert item['title'] in html
    for text in (summary, detail, html):
        assert text.count(report_builder.CLINICAL_LIMITATION) == 1
    assert extracted.count(compact(report_builder.CLINICAL_LIMITATION)) == 1
    assert ('[2, 6]' in detail) is interval_available
    if not interval_available:
        assert '原区间未保存' in detail and '原区间未保存' in extracted
    assert (data['score']['lower'] == 2) is interval_available
    assert saved['source_snapshot_sha256'] == data['source_snapshot_sha256']


@pytest.mark.parametrize('extension', ['pdf', 'txt', 'html', 'json'])
def test_external_export_writes_only_selected_format(signed_source, tmp_path, qtbot, extension):
    report = report_builder.with_report_case(report_from_result(signed_source), dict(
        case_id='id', case_code='TEST<&>', eye='right', exam_date='2026-11-26'))
    destination = tmp_path / ('result.' + extension)
    request = dict(destination=destination, detailed=False)
    assert report_exporter.export_report_file(report, request) == destination
    assert list(tmp_path.iterdir()) == [destination]
    if extension == 'json':
        stored = json.loads(destination.read_bytes())
        assert stored == report.data
        assert '深圳' in str(stored['feature_descriptions']['reference'])
    else:
        body = report_exporter.pdf_text(destination)[1] if extension == 'pdf' else destination.read_text(encoding='utf8')
        compact = ''.join(body.split())
        assert ('TEST&lt;&amp;&gt;' if extension == 'html' else 'TEST<&>') in compact
        assert '右眼' in compact and '2026-11-26' in compact
        assert '深圳' not in body and '西京' not in body and '本研究参考样本' in body
        assert (('综合分析' in body) == (extension != 'pdf'))
    original = destination.read_bytes()
    with pytest.raises(FileExistsError):
        report_exporter.export_report_file(report, request)
    assert destination.read_bytes() == original


def test_external_export_failure_leaves_no_artifacts(signed_source, tmp_path, qtbot, monkeypatch):
    report = report_from_result(signed_source)

    def fail(report, path):
        path.write_bytes(b'incomplete')
        raise OSError('simulated failure')

    monkeypatch.setattr(report_exporter, 'write_pdf', fail)
    with pytest.raises(OSError):
        report_exporter.export_report_file(report, dict(destination=tmp_path/'sample.pdf', detailed=True))
    assert list(tmp_path.iterdir()) == []


def test_structured_sections_skip_unavailable_observations_and_group_measurements(signed_source):
    from rop_insight.services.feature_descriptions import RIDGE_FEATURES, VESSEL_FEATURES

    q = signed_source['modules']['quantification']['values']
    q['metrics']['T3'].update(value=None, status='unavailable', reason='有效血管段不足')
    q['metrics']['ridge_area_ratio_fov'].update(value=None, status='unavailable', reason='空 Ridge')
    set_signed_value(signed_source, 'ridge_outer_vessel_density', 0.)
    set_signed_value(signed_source, 'B3', 0.)
    report = report_from_result(signed_source)
    short, detailed = [render_text(report, mode) for mode in (False, True)]
    items = descriptions(report)
    for text in (short, detailed):
        vessel = text.split('【血管结构量化结果】')[1].split('【Ridge 结构量化结果】')[0]
        ridge = text.split('【Ridge 结构量化结果】')[1].split('【连续严重程度评分】')[0]
        for block, keys in ((vessel, VESSEL_FEATURES), (ridge, RIDGE_FEATURES)):
            rows = [line for line in block.splitlines() if line.startswith('| ')][2:]
            assert len(rows) == len(keys)
            assert [row.split(' | ')[0][2:] for row in rows] == [items[key]['title'] for key in keys]
        assert '| 血管曲率相关迂曲指标 T3 | 不可用 |' in vessel
        assert '| Ridge 外环血管密度 | 0 |' in ridge
        assert '| Ridge 面积比例 | 不可用 |' in ridge
        composite = text.split('【血管与 Ridge 结构综合分析】')[1].split('【SVM 辅助分类】')[0]
        assert '未统计到血管分割前景像素' in composite and '未统计到符合条件的三度骨架节点' in composite
        assert '均处于研究参考中间区间' in composite
        assert all(term not in composite for term in ('T3', '面积相当于', 'Zone', 'Plus', '严重病变', '无血管区'))
    assert '有效血管段不足' in detailed and '有效血管段不足' not in short
