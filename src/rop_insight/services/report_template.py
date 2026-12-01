"""Shared sections for preview, plain text and PDF."""

from html import escape
from rop_insight.services.feature_descriptions import RIDGE_FEATURES, VESSEL_FEATURES
import re
from rop_insight.services.report_builder import CLINICAL_LIMITATION, STATES, MODULE_NAMES, TEMPLATE_VERSION


def number(value):
    return format(value,'.12g') if value is not None else '不可用'


def _readable(text):
    text = (text or '原因未记录').replace('[local path omitted]', '原因为本地日志所载')
    return re.sub(r'；错误码：[^；。]+', '', text)


def _current_sections(data, detailed):
    image = data['source']['image']
    run = data['source']['run']
    a6, score, svm = (data[key] for key in ('a6', 'score', 'svm'))
    items = data['feature_descriptions']['items']
    case = data.get('case')
    identity = []
    if case:
        eye = {'left': '左眼', 'right': '右眼', 'unspecified': '未指定'}[case['eye']]
        identity.append(f"病例编号：{case['case_code']}　眼别：{eye}　检查日期：{case['exam_date'] or '未填写'}")
    identity.extend((f"图像：{image['width']} × {image['height']} px",
                     f"分析时间（UTC）：{run['finished_at']}　状态：{STATES[run['status']]}"))
    if detailed:
        identity.append(f"报告编号：{data['report_id']}　分析编号：{run['run_id']}")
    staging = []
    if a6['status'] == 'available':
        staging.append('A6 模型预测：' + a6['prediction'])
        probabilities = list(zip(a6['classes'], a6['probabilities']))
        if not detailed:
            probabilities = [(label, p) for label, p in probabilities if label == a6['prediction']]
        staging.extend(f'{label}：{p:.2%}' for label, p in probabilities)
    else:
        staging.append('A6 模型结果不可用：' + _readable(a6['reason']))
    sections = [('病例与图像信息', identity), ('ROP 分期模型结果', staging)]
    if detailed:
        sections.append(('Ridge 与血管结构', [
            f"{'Ridge' if item['name'] == 'ridge' else '血管'}掩膜："
            + (item['source'] if item['status'] == 'available' else '不可用，' + _readable(item['reason']))
            for item in data['structures']]))
    focus = ('T1', 'fractal_dimension', 'sliding_window_max_density_gradient', 'ridge_solidity')
    sections.append(('量化指标描述（固定11项，评分见下节）' if detailed else '重点量化结果', [
        _readable(item['text']) for item in items
        if item['key'] != 'S_median' and (detailed or item['key'] in focus)]))
    score_lines = [_readable(next(item['text'] for item in items if item['key'] == 'S_median'))]
    if (data['feature_descriptions'].get('fallback_reason') == 'signed_rules_unavailable' and
            score['status'] == 'available'):
        score_lines.append(f"95%后验区间：[{number(score['lower'])}, {number(score['upper'])}]"
                           if score['interval_status'] == 'available'
                           else '95%后验区间不可用：' + _readable(score['interval_reason']))
    sections.append(('连续评分与后验区间', score_lines))
    sections.append(('SVM结构辅助分类', [
        'SVM 辅助类别：' + svm['prediction'] + '（未经概率校准）'
        if svm['status'] == 'available' else 'SVM结果不可用：' + _readable(svm['reason'])]))
    missing = sum(item['status'] != 'available' for item in items)
    if detailed:
        statuses = []
        for key, name in MODULE_NAMES.items():
            module = data['source']['modules'].get(key, {})
            status = STATES.get(module.get('state'), '未提供')
            detail = module.get('error', {}).get('message')
            statuses.append(f'{name}：{status}' + ('，' + _readable(detail) if detail else ''))
        sections.append(('分析模块状态与来源', statuses))
    else:
        overview = ('分期模型预测为 ' + a6['prediction'] if a6['status'] == 'available'
                    else '本次无可用的分期模型结果')
        overview += f'。十一项量化指标中{missing}项不可用。'
        overview += ('连续评分与辅助分类分别列示。' if score['status'] == 'available' and svm['status'] == 'available'
                     else '连续评分及辅助分类的可用状态见对应结果。')
        sections.append(('综合分析', [overview]))
    sections.append(('研究参考说明', [CLINICAL_LIMITATION]))
    return sections


IMAGE_SECTION = '眼底图像与结构分析'
VESSEL_SECTION = '血管结构量化结果'
RIDGE_SECTION = 'Ridge 结构量化结果'
COLUMNS = ('指标名称', '测量结果', '单位', '统计位置')
FIGURES = {'original': '原始眼底图像', 'ridge': 'Ridge 掩膜', 'vessel': 'Vessel 掩膜',
           'overlay': '结构叠加图'}
CLINICAL_VERSIONS = ('p5-signed-2', TEMPLATE_VERSION)


def measurement(item):
    if item['status'] != 'available':
        return '计算失败' if item['status'] == 'failed' else '不可用'
    value = item['value']
    if value == 0:
        return '0'
    if abs(value) < 0.0001 or item['key'] in ('T3', 'B3'):
        return format(value, '.3e')
    return format(value, '.4f')


def _quantification(items, keys, detailed):
    rows = [(item['title'], measurement(item), item['unit'] or '—', item['grade'] or '—')
            for item in (items[key] for key in keys)]
    if not detailed:
        return rows
    for key in keys:
        item = items[key]
        if item.get('definition'):
            rows.append(f"{item['title']}：{item['definition']}")
        if item['status'] != 'available':
            rows.append(f"{item['title']}{measurement(item)}：{_readable(item['reason'])}")
    return rows


def _structured_sections(data, detailed):
    source = data['source']
    image, run = source['image'], source['run']
    case = data.get('case') or {}
    eye = {'left': '左眼', 'right': '右眼', 'unspecified': '未指定'}.get(case.get('eye'), '未指定')
    identity = [
        f"病例编号：{case.get('case_code', '未关联')}　眼别：{eye}　检查日期：{case.get('exam_date') or '未填写'}",
        f"原始图像尺寸：{image['width']} × {image['height']} px　分析状态：{STATES[run['status']]}",
    ]
    structures = {item['name']: item for item in data['structures']}
    figures = []
    for key, label in (('ridge', 'Ridge 掩膜'), ('vessel', 'Vessel 分割')):
        item = structures[key]
        if item['status'] == 'available':
            vascx = key == 'vessel' and any(
                module.get('adapter_id') == 'vascx_native' and 'vessel_mask.png' in module.get('masks', ())
                for module in source['modules'].values())
            figures.append(f"{label}来源：{'VascX 模型' if vascx else item['source']}")
        else:
            figures.append(f"{label}：不可用，{_readable(item['reason'])}")
    a6 = data['a6']
    if a6['status'] == 'available':
        staging = ['A6 模型预测类别：' + a6['prediction']]
        if detailed:
            staging.extend(f'{label}：{p:.2%}' for label, p in zip(a6['classes'], a6['probabilities']))
    else:
        staging = ['A6 模型结果不可用：' + _readable(a6['reason'])]
    items = {item['key']: item for item in data['feature_descriptions']['items']}
    score = data['score']
    score_item = items['S_median']
    if score['status'] == 'available':
        scoring = [f"连续严重程度评分：{number(score['median'])}（后验中位数）"]
        scoring.append(f"95% 后验区间：[{number(score['lower'])}, {number(score['upper'])}]"
                       if score['interval_status'] == 'available'
                       else '95% 后验区间不可用：' + _readable(score['interval_reason']))
        if score_item['grade']:
            scoring.append('研究参考统计位置：' + score_item['grade'])
    else:
        scoring = [_readable(score_item['text'])]
    morphology = data['morphology']
    svm = data['svm']
    auxiliary = ['RBF-SVM 辅助分类结果：' + svm['prediction'], '未进行概率校准。'] if svm['status'] == 'available' else [
        'RBF-SVM 辅助分类不可用：' + _readable(svm['reason'])]
    sections = [
        ('病例与图像信息', identity), (IMAGE_SECTION, figures), ('ROP 智能分期', staging),
        (VESSEL_SECTION, _quantification(items, VESSEL_FEATURES, detailed)),
        (RIDGE_SECTION, _quantification(items, RIDGE_FEATURES, detailed)),
        ('连续严重程度评分', scoring),
        ('血管与 Ridge 结构综合分析', ['血管结构表现：' + morphology['vessel'],
                                      'Ridge 结构表现：' + morphology['ridge']]),
        ('SVM 辅助分类', auxiliary),
    ]
    if detailed:
        statuses = []
        for key, name in MODULE_NAMES.items():
            module = source['modules'].get(key, {})
            message = module.get('error', {}).get('message')
            statuses.append(f"{name}：{STATES.get(module.get('state'), '未提供')}"
                            + (f'，{_readable(message)}' if message else ''))
        statuses.append(f"报告编号：{data['report_id'][:8]}　分析编号：{run['run_id'][:8]}。完整模型版本和来源摘要见报告 JSON。")
        sections.append(('分析状态与来源', statuses))
    return sections + [('结果说明', [CLINICAL_LIMITATION])]


def _reading_sections(report, detailed):
    data = report.data
    if data['template_version'] == TEMPLATE_VERSION:
        return _structured_sections(data, detailed)
    return report_sections(report, detailed)


def _figure_gallery(images, detailed):
    if images is None:
        return ''
    keys = tuple(FIGURES) if detailed else ('original', 'overlay')
    cells = []
    for key in keys:
        label = escape(FIGURES[key])
        if key in images:
            width, height = images[key]
            picture = f'<img src="rop-preview:/{key}" width="{width}" height="{height}" />'
        else:
            picture = '未取得可用图像'
        cells.append(f'<td align="center">{picture}<br/>{label}</td>')
    rows = ['<tr>' + ''.join(cells[index:index+2]) + '</tr>' for index in range(0, len(cells), 2)]
    return '<table width="100%" cellspacing="5" cellpadding="3">' + ''.join(rows) + '</table>'


def report_sections(report, detailed=True):
    data=report.data
    if data['template_version'] in CLINICAL_VERSIONS:
        return _current_sections(data, detailed)
    source=data['source'];image=source['image'];run=source['run']
    a6=data['a6'];score=data['score'];svm=data['svm']
    sections=[('分析标识',[
        '报告ID：'+data['report_id'], '图像ID：'+str(image['image_id']), '运行ID：'+str(run['run_id']),
        f"图像：{image['width']} × {image['height']} px；格式：{image.get('format') or '未提供'}",
        '运行状态：'+STATES.get(run['status'],run['status']), '分析完成时间（UTC）：'+str(run['finished_at']),
        '报告生成时间（UTC）：'+data['generated_at']])]
    lines=['A6模型预测：'+a6['prediction']] if a6['status']=='available' else ['A6模型结果不可用：'+a6['reason']]
    if a6['status']=='available':
        lines.extend(f"{label}：{number(probability)}（{probability:.2%}）" for label,probability in zip(a6['classes'],a6['probabilities']))
    lines.append('类别及概率来自A6模型，不代表医生确认的临床分期。')
    sections.append(('A6分期模型结果',lines))
    sections.append(('Ridge / Vessel结构信息',[
        f"{item['name'].capitalize()}：{item['source']}；{item['width']} × {item['height']} px；解码原图坐标"
        if item['status']=='available' else f"{item['name'].capitalize()}：不可用；{item['reason']}"
        for item in data['structures']]))
    descriptions=data.get('feature_descriptions')
    signed = descriptions and descriptions.get('format') == 'signed-feature-text-v1'
    if signed and not detailed:
        focus = ('T1', 'fractal_dimension', 'sliding_window_max_density_gradient', 'ridge_solidity')
        sections.append(('重点量化指标', [item['text'] for item in descriptions['items'] if item['key'] in focus]))
    elif descriptions and not signed:
        observations=[]
        for item in descriptions['items']:
            grid=f"{item['grid']}网格" if item['grid'] else '网格未提供'
            observations.append(f"{item['summary_context']}，{item['title']}为{number(item['value'])}（{grid}）"
                if item['status']=='available' else f"{item['summary_context']}，{item['title']}不可用，本次不作对应形态描述")
        summary='本次分析中，'+'；'.join(observations)+'。'
        if any(item['status']!='available' for item in descriptions['items']):summary+='具体不可用原因见详细报告。'
        sections.append(('血管量化文字摘要',[summary,
            '本段记录指标数值和可用性，不按旧平台经验区间进行偏低、中等或偏高分档。']))
    if detailed:
        sections.append(('量化特征（固定11项）',[
            f"{item['title']}：{number(item['value'])}；单位：{item['unit']}；网格：{item['grid'] or '未提供'}"
            if item['status']=='available' else f"{item['title']}：不可用；{item['reason']}；单位：{item['unit']}；网格：{item['grid'] or '未提供'}"
            for item in data['features']]))
    else:
        available=sum(item['status']=='available' for item in data['features'])
        sections.append(('量化概况',[f'固定11项特征中有{available}项可用；逐项数值、单位和网格见详细报告。']))
    if detailed and signed:
        sections.append(('量化指标描述', [item['text'] for item in descriptions['items']
                                          if item['key'] != 'S_median']))
    elif detailed and descriptions:
        lines=[]
        for item in descriptions['items']:
            observation=(f"本次数值：{number(item['value'])}；单位：{item['unit']}；网格：{item['grid'] or '未提供'}。"
                if item['status']=='available' else '本次不可用；原因：'+item['reason']+'。')
            lines.append(item['title']+'：'+item['explanation']+'\n'+observation+'\n核对提示：'+item['review_hint'])
        sections.append(('重合指标分项说明',lines))
    if signed:
        # The signed item already carries the independently validated interval and grade.
        score_description = next(item for item in descriptions['items'] if item['key'] == 'S_median')
        lines = [score_description['text']]
        if score.get('interval_status') == 'available':
            # A missing rule resource preserves the numeric interval even if the
            # generic fallback description did not format it.
            if descriptions.get('fallback_reason') == 'signed_rules_unavailable':
                lines.append(f"95%后验区间：[{number(score['lower'])}, {number(score['upper'])}]")
            lines.append('区间宽度：'+number(score['ci95_width']))
        elif score['status'] == 'available' and descriptions.get('fallback_reason') == 'signed_rules_unavailable':
            lines.append('95%后验区间不可用：'+score['interval_reason'])
    else:
        lines=([f"连续严重程度评分：{number(score['median'])}",
                f"95%后验区间：[{number(score['lower'])}, {number(score['upper'])}]",
                '区间宽度：'+number(score['ci95_width'])]
               if score['status']=='available' else ['连续评分与后验区间不可用：'+score['reason']])
    lines.append('原后验相对尺度，不转换为临床分期。')
    sections.append(('连续评分与后验区间',lines))
    sections.append(('SVM结构辅助分类',[
        'SVM辅助类别：'+svm['prediction'] if svm['status']=='available' else 'SVM结果不可用：'+svm['reason'],
        '独立于A6展示；未经概率校准，不提供SVM百分比。']))
    sections.append(('结果限制说明',data['limitations']))
    if detailed:
        generator=data['generator']
        lines=['模板版本：'+data['template_version'],
            '报告生成代码提交：'+str(generator.get('code_revision') or '未记录'),
            '报告生成代码存在未提交改动：'+('是' if generator.get('code_dirty') is True else '否' if generator.get('code_dirty') is False else '未知'),
            f"报告生成环境：软件{generator['software_version']}；PyQt {generator['pyqt']}；Qt {generator['qt']}",
            '分析软件版本：'+str(run.get('software_version') or '未知'),
            '分析代码提交：'+str(run.get('code_revision') or '未记录'),
            '分析代码存在未提交改动：'+('是' if run.get('code_dirty') is True else '否' if run.get('code_dirty') is False else '未知'),
            '输入文件SHA-256：'+str(image.get('file_sha256') or '未记录'),
            'RGB像素SHA-256：'+str(image.get('rgb_pixel_sha256') or '未记录'),
            '报告来源快照SHA-256：'+data['source_snapshot_sha256']]
        if descriptions:lines.insert(1,'指标文字规则版本：'+(descriptions.get('rule_version') or '不可用'))
        for name,item in source['modules'].items():
            lines.extend([f"{MODULE_NAMES.get(name,name)}：{STATES.get(item.get('state'),item.get('state'))}；设备：{item.get('device') or '未记录'}",
                '模型版本：'+str(item.get('model_version') or '未记录'),
                '权重SHA-256：'+str(item.get('weights_sha256') or '不适用或未记录')])
            if item.get('error'):lines.append('模块错误码：'+str(item['error'].get('code') or '未知'))
        sections.append(('版本与来源追溯',lines))
    return sections


def render_text(report,detailed=True):
    lines=['ROP-Insight 结构化辅助分析报告']
    if report.data['template_version'] not in CLINICAL_VERSIONS:
        lines.append('研究模型输出 - 不是临床诊断')
    lines.append('')
    for title, items in _reading_sections(report, detailed):
        lines.append('【' + title + '】')
        if title in (VESSEL_SECTION, RIDGE_SECTION):
            lines.append('| ' + ' | '.join(COLUMNS) + ' |')
            lines.append('| --- | --- | --- | --- |')
        lines.extend('| ' + ' | '.join(item) + ' |' if isinstance(item, tuple) else item for item in items)
        if title == IMAGE_SECTION:
            lines.append('原图及可用图层见 Qt 预览。')
        lines.append('')
    return '\n'.join(lines)


def render_html(report,detailed=True, *, preview_images=None):
    parts=['<html><head><meta charset="utf-8"></head><body>',
        '<h1>ROP-Insight</h1><p class="subtitle">结构化辅助分析报告</p>']
    if report.data['template_version'] not in CLINICAL_VERSIONS:
        parts.append('<p class="notice">研究模型输出 - 不是临床诊断</p>')
    for title,items in _reading_sections(report,detailed):
        parts.append('<h2>'+escape(title)+'</h2>')
        if title == IMAGE_SECTION:
            parts.append(_figure_gallery(preview_images, detailed))
            parts.extend('<p>' + escape(item) + '</p>' for item in items)
        elif title in (VESSEL_SECTION, RIDGE_SECTION):
            parts.append('<table width="100%" cellspacing="0" cellpadding="6"><tr>'
                         + ''.join('<th>' + escape(column) + '</th>' for column in COLUMNS) + '</tr>')
            for row in (item for item in items if isinstance(item, tuple)):
                parts.append('<tr>' + ''.join('<td>' + escape(cell) + '</td>' for cell in row) + '</tr>')
            parts.append('</table>')
            parts.extend('<p>' + escape(item) + '</p>' for item in items if isinstance(item, str))
        elif title=='量化特征（固定11项）':
            parts.append('<table width="100%" cellspacing="0" cellpadding="6"><thead><tr>'
                '<th width="33%">指标</th><th width="24%">数值 / 状态</th><th width="29%">单位</th><th width="14%">网格</th></tr></thead>')
            for item in report.data['features']:
                value=number(item['value']) if item['status']=='available' else '不可用'
                parts.append('<tr>'+''.join('<td>'+escape(str(text))+'</td>' for text in
                    (item['title'],value,item['unit'],item['grid'] or '未提供'))+'</tr>')
                if item['status']!='available':parts.append('<tr><td colspan="4" class="muted">原因：'+escape(item['reason'])+'</td></tr>')
            parts.append('</table>')
        elif title in ('连续评分与后验区间','SVM结构辅助分类'):
            parts.append('<p>'+'<br/>'.join(escape(str(item)) for item in items)+'</p>')
        else:
            parts.extend('<p>'+escape(str(item)).replace('\n','<br/>')+'</p>' for item in items)
    parts.append('</body></html>')
    return ''.join(parts)


STYLESHEET = '''
body { color: #243544; font-family: 'Microsoft YaHei', 'Noto Sans CJK SC', sans-serif; }
h1 { color: #0f766e; font-size: 22pt; margin-bottom: 2pt; }
.subtitle { font-size: 15pt; color: #334155; margin-top: 2pt; }
.notice { color: #7c4a12; background-color: #fff8e5; padding: 8pt; }
h2 { color: #0f766e; font-size: 12pt; margin-top: 16pt; margin-bottom: 7pt; page-break-after: avoid; }
p { margin-top: 3pt; margin-bottom: 5pt; line-height: 125%; }
table { border-collapse: collapse; margin-top: 8pt; }
th { background-color: #e7f3f0; color: #134e4a; font-weight: bold; text-align: left; }
td { border-bottom: 1px solid #dbe5e9; }
.muted { color: #64748b; font-size: 8pt; }
'''
