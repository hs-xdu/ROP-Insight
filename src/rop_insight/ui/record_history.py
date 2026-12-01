"""Historical records in a separate read-only view; active analysis stays untouched."""
from pathlib import Path
from threading import Event
import json
from PyQt6.QtCore import Qt,QTimer
from PyQt6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLineEdit,QPushButton,QLabel,QTableWidget,QTableWidgetItem,QAbstractItemView,QFileDialog,QPlainTextEdit,QTabWidget,QWidget,QSplitter,QScrollArea,QSizePolicy,QLayout)
from rop_insight.services.export_controller import ExportController
from rop_insight.ui.image_view import ImageView
from rop_insight.ui.result_panel import ResultPanel
from rop_insight.ui.saved_report import SavedReportWindow
from rop_insight.services.record_history import history_job,STATES,EYES,REPORT_FORMATS,CASE_PAGE_SIZE


class HistoryWindow(QDialog):
    def __init__(self,root=None,parent=None):
        super().__init__(parent)
        self.root=str(root) if root else None;self._closing=False;self.cancel=Event();self.active_key=None;self.report_dialog=None;self.active_kind=None
        self.case_id = None
        self.offset = 0
        self.refresh_pending = False
        self.setWindowTitle('历史分析记录 · 只读');self.resize(1100,760)
        self.worker=ExportController(self,job=history_job);self.worker.finished.connect(self._finished)
        layout=QVBoxLayout(self);layout.addWidget(QLabel('历史分析记录 · 只读', objectName='heading'));bar=QHBoxLayout();layout.addLayout(bar)
        self.choose=QPushButton('选择资料库');self.choose.clicked.connect(self.choose_root);bar.addWidget(self.choose)
        self.refresh_button=QPushButton('刷新');self.refresh_button.clicked.connect(self.refresh);bar.addWidget(self.refresh_button)
        self.search=QLineEdit();self.search.setPlaceholderText('输入病例编号，清空显示全部');bar.addWidget(self.search)
        self.case_heading = QLabel()
        self.case_heading.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.case_heading)
        self.previous = QPushButton('上一页')
        self.next = QPushButton('下一页')
        self.previous.clicked.connect(lambda: self.change_page(-CASE_PAGE_SIZE))
        self.next.clicked.connect(lambda: self.change_page(CASE_PAGE_SIZE))
        bar.addWidget(self.previous)
        bar.addWidget(self.next)
        self.status=QLabel('请选择保存记录时使用的资料库文件夹');self.status.setWordWrap(True);self.status.setTextFormat(Qt.TextFormat.PlainText);layout.addWidget(self.status)
        self.table=QTableWidget(0,8);self.table.setHorizontalHeaderLabels(['病例编号','左右眼','检查日期','分析时间','A6预测','状态','报告','文件提示'])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        layout.addWidget(self.table)
        actions=QHBoxLayout();layout.addLayout(actions)
        self.open_button=QPushButton('查看分析结果');self.open_button.clicked.connect(lambda:self.open_selected('analysis'));actions.addWidget(self.open_button)
        self.report_button=QPushButton('查看已有报告');self.report_button.clicked.connect(lambda:self.open_selected('report'));actions.addWidget(self.report_button)
        self.pdf_button=QPushButton('另存原报告…');self.pdf_button.clicked.connect(self.choose_report_export);actions.addWidget(self.pdf_button)
        self.tabs=QTabWidget();layout.addWidget(self.tabs,2)
        page=QWidget();body=QHBoxLayout(page)
        self.panel=ResultPanel();self.panel.layout().setSizeConstraints(QLayout.SizeConstraint.SetNoConstraint,QLayout.SizeConstraint.SetMinimumSize);scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(self.panel);scroll.setMinimumWidth(210)
        preview=QWidget();column=QVBoxLayout(preview);controls=QHBoxLayout();column.addLayout(controls)
        for label,factor in (('缩小',1/1.2),('放大',1.2),('适应窗口',None)):
            button=QPushButton(label);button.clicked.connect(lambda checked=False,f=factor:self.view.fit_image() if f is None else self.view.zoom(f));controls.addWidget(button)
        self.view=ImageView();column.addWidget(self.view,1);split=QSplitter();split.setChildrenCollapsible(False);split.addWidget(preview);split.addWidget(scroll);split.setSizes([700,300]);body.addWidget(split)
        self.tabs.addTab(page,'历史图像与结果')
        self.details=QPlainTextEdit();self.details.setReadOnly(True);self.tabs.addTab(self.details,'模型版本与原始记录')
        self.panel.layers_changed.connect(self._layers)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.back=QPushButton('返回当前分析');self.back.clicked.connect(self.close);layout.addWidget(self.back)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(250);self.timer.timeout.connect(self.refresh)
        self.search.textChanged.connect(self._search_changed)
        self._buttons()
        if self.root:self.refresh()

    def choose_root(self):
        root=QFileDialog.getExistingDirectory(self,'选择已有精简版资料库')
        if root:self.use_library(root)

    def use_library(self, root, case_id=None):
        self.root = str(root) if root else None
        self.case_id = case_id
        self.offset = 0
        self.refresh_pending = False
        self.case_heading.clear()
        self.search.clear()
        self.timer.stop()
        self.table.setRowCount(0)
        self._clear_detail()
        if self.isVisible():
            self.refresh()

    def query_key(self):
        return self.root, self.case_id, self.offset, self.search.text()

    def change_page(self, amount):
        if self.case_id and not self.worker.busy:
            self.offset = max(0, self.offset + amount)
            self.refresh()

    def refresh_saved_case(self, root, case_id):
        if self.isVisible() and self.root == root and (self.case_id is None or self.case_id == case_id):
            if self.worker.busy:
                self.refresh_pending = True
            else:
                self.refresh()

    def _search_changed(self):
        self.table.setRowCount(0);self._clear_detail();self.timer.start()

    def refresh(self):
        if not self.root or self._closing:return False
        if self.worker.busy:return False
        self.timer.stop()
        self.cancel=Event();self.active_key=self.query_key();self.active_kind='list'
        self.choose.setEnabled(False);self.refresh_button.setEnabled(False)
        self.table.setRowCount(0);self._clear_detail();self.status.setText('正在后台读取历史记录…')
        started=self.worker.start(dict(kind='list',root=self.root,code=self.search.text(),case_id=self.case_id,offset=self.offset),self.cancel)
        self._buttons();return started

    def _finished(self,result,error):
        self.choose.setEnabled(True);self.refresh_button.setEnabled(True)
        self._buttons()
        if self._closing:self.close();return
        if self.active_key != self.query_key() or self.refresh_pending:
            self.refresh_pending = False
            self.refresh()
            return
        if error or not result['ok']:self.status.setText(error or result['message']);return
        if result['kind']!='list':
            row=self.selected()
            if row is None or (result['root'],result['record_id'])!=(self.root,row['record_id']):
                self.status.setText('选择已变化，请打开当前选中记录');return
            try:
                if result['kind']=='analysis':self._show_analysis(result['result'])
                elif result['kind']=='report':
                    if result['result'] is None:self.status.setText('未生成报告')
                    else:
                        if self.report_dialog is not None:self.report_dialog.close();self.report_dialog.deleteLater()
                        self.report_dialog=SavedReportWindow(result['result'],self);self.report_dialog.show()
                        self.status.setText('已打开原报告，未重新生成内容')
                else:self.status.setText('原报告文件已另存：'+result['result'])
            except ValueError as exc:self.status.setText(str(exc))
            return
        rows=result['result']['rows']
        self.status.setText(('无匹配记录' if self.search.text() else '暂无保存记录') if not rows else f'找到 {len(rows)} 条记录 · {self.root}')
        case = result['result'].get('case')
        if case:
            self.case_heading.setText(f"病例档案：{case['case_code']} · {EYES[case['eye']]} · {case['exam_date'] or '日期未填写'}")
            self.status.setText(f'第 {self.offset // CASE_PAGE_SIZE + 1} 页 · {len(rows)} 条分析记录' if rows else '本病例暂无已保存的分析记录')
        self.next.setEnabled(bool(case and result['result']['more']))
        if not case and result['result']['more']:self.status.setText(self.status.text()+'；最多显示1000条，请按病例编号缩小范围')
        for row in rows:
            index=self.table.rowCount();self.table.insertRow(index)
            values=(row['case_code'],EYES.get(row['eye'],'未指定'),row['exam_date'] or '未填写',row['analysis_time'],row['prediction'],STATES.get(row['status'],'未知'),'已归档' if row['report_path'] else '未归档',row['issue'])
            for column,value in enumerate(values):
                item=QTableWidgetItem(str(value));item.setData(Qt.ItemDataRole.UserRole,row);self.table.setItem(index,column,item)
        self.table.resizeColumnsToContents()

    def _buttons(self):
        row=self.selected();ready=row is not None and not self.worker.busy
        self.search.setVisible(self.case_id is None)
        self.case_heading.setVisible(self.case_id is not None)
        self.previous.setVisible(self.case_id is not None)
        self.next.setVisible(self.case_id is not None)
        self.previous.setEnabled(bool(self.offset) and not self.worker.busy)
        if self.worker.busy:
            self.next.setEnabled(False)
        self.open_button.setEnabled(ready)
        self.report_button.setEnabled(bool(ready and row['report_path']))
        self.pdf_button.setEnabled(bool(ready and row['report_path']))

    def _clear_detail(self):
        self.view.clear_image();self.panel.reset();self.details.clear()
        if self.report_dialog is not None:self.report_dialog.close()
        self._buttons()

    def _selection_changed(self):
        self._clear_detail()
        row=self.selected()
        if row:
            self.details.setPlainText('记录ID：'+row['record_id']+'\n'+('未生成报告' if not row['report_path'] else '已保存报告')+'\n'+(row['issue'] or '打开记录将校验关联文件'))

    def open_selected(self,kind,destination=None,artifact=None):
        row=self.selected()
        if row is None or self.worker.busy or self._closing:return False
        self.cancel=Event();self.active_key=self.query_key();self.active_kind=kind
        if kind=='analysis':self._clear_detail()
        elif kind=='report' and self.report_dialog is not None:self.report_dialog.close()
        self.status.setText('正在后台校验并读取原保存文件…')
        self.choose.setEnabled(False);self.refresh_button.setEnabled(False)
        started=self.worker.start(dict(kind=kind,root=self.root,code=self.search.text(),record_id=row['record_id'],destination=destination,artifact=artifact),self.cancel)
        self._buttons();return started

    def choose_report_export(self):
        key = self.query_key()
        row = self.selected()
        if row is None:
            return
        target, selected = QFileDialog.getSaveFileName(self, '另存归档报告原文件',
                                                       'report-' + row['record_id'][:8] + '.pdf',
                                                       ';;'.join(REPORT_FORMATS),
                                                       options=QFileDialog.Option.DontConfirmOverwrite)
        artifact = REPORT_FORMATS.get(selected)
        current = self.selected()
        if target and artifact and key == self.query_key() and current and current['record_id'] == row['record_id']:
            destination = Path(target).with_suffix(Path(artifact).suffix)
            self.open_selected('export_report', str(destination), artifact)

    def _show_analysis(self,saved):
        self.view.set_image(saved['image']);available=set()
        for result in saved['run'].modules.values():
            if result.state=='success' and result.output:
                for mask in result.output.masks:self.view.set_mask(mask);available.add(mask.structure)
        self.panel.set_available(available);self.panel.show_run(saved['run'])
        self.details.setPlainText('病例：'+saved['case']['case_code']+'\n原保存记录（只读）：\n'+json.dumps(saved['data'],ensure_ascii=False,indent=2))
        self.tabs.setCurrentIndex(0);self.status.setText('已恢复原图、图层及保存结果；未运行模型。'+('未生成报告' if not saved['row']['report_path'] else '可查看已有报告'))

    def _layers(self):
        self.view.display_mode=self.panel.mode.currentData();self.view.overlay_opacity=self.panel.opacity.value()/100
        self.view.overlay_enabled={name:check.isChecked() for name,check in self.panel.checks.items()};self.view.update_layers()

    def selected(self):
        item=self.table.item(self.table.currentRow(),0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def closeEvent(self,event):
        self.timer.stop()
        if self.worker.busy:self._closing=True;self.cancel.set();event.ignore()
        else:
            if self.report_dialog is not None:self.report_dialog.close()
            event.accept()
