"""Read-only report snapshot with shared rendering and an atomic PDF export."""

from pathlib import Path

from PyQt6.QtGui import QFont, QTextDocument
from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QTextBrowser,QTabWidget,QPushButton,QLabel,QFileDialog
from rop_insight.services.report_template import render_html,STYLESHEET


EXPORT_FILTERS = {'PDF (*.pdf)': '.pdf', '文本 (*.txt)': '.txt',
                  'HTML (*.html)': '.html', 'JSON (*.json)': '.json'}


class ReportDialog(QDialog):
    def __init__(self,report,exporter,export_callback,parent=None, *, images=None):
        super().__init__(parent)
        self.exporter,self.export_callback=exporter,export_callback
        self._closing=False
        self.resize(900,760);self.setMinimumSize(620,480)
        layout=QVBoxLayout(self)
        layout.addWidget(QLabel("结构化辅助分析报告", objectName="heading"))
        self.identity=QLabel();self.identity.setTextFormat(Qt.TextFormat.PlainText)
        self.identity.setWordWrap(True);layout.addWidget(self.identity)
        self.tabs=QTabWidget();layout.addWidget(self.tabs,1)
        self.browsers=[]
        for title in ('简要报告','详细报告'):
            browser=QTextBrowser();browser.setOpenLinks(False);browser.setOpenExternalLinks(False)
            browser.document().setDocumentMargin(28)
            browser.document().setDefaultFont(QFont('Microsoft YaHei',10))
            browser.document().setDefaultStyleSheet(STYLESHEET)
            self.tabs.addTab(browser,title);self.browsers.append(browser)
        controls=QHBoxLayout();layout.addLayout(controls)
        self.status=QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True);controls.addWidget(self.status,1)
        self.save_button = QPushButton('保存到病例档案')
        controls.addWidget(self.save_button)
        self.archive_status = QLabel()
        self.archive_status.setTextFormat(Qt.TextFormat.PlainText)
        self.archive_status.setWordWrap(True)
        layout.addWidget(self.archive_status)
        self.export_button=QPushButton('导出文件…');self.export_button.clicked.connect(self.choose_export)
        controls.addWidget(self.export_button)
        self.close_button=QPushButton('关闭');self.close_button.clicked.connect(self.close);controls.addWidget(self.close_button)
        self.exporter.changed.connect(self.update_busy)
        self.exporter.finished.connect(self.export_finished)
        self.images = {}
        self.set_report(report, images=images)

    def set_report(self, report, *, images=None):
        data = report.data
        before = self.report.data['source'] if hasattr(self, 'report') else None
        if images is not None:
            self.images = images
        elif before != data['source']:
            self.images = {}
        self.report = report
        self._closing = False
        self.setWindowTitle('ROP-Insight 报告快照 · '+data['report_id'][:8])
        case = data.get('case')
        owner = '病例：' + case['case_code'] if case else '临时分析'
        self.identity.setText(owner + '  ·  分析编号：' + data['source']['run']['run_id'][:8])
        sizes = {key: (value.width(), value.height()) for key, value in self.images.items()}
        for browser,detailed in zip(self.browsers,(False,True)):
            document = browser.document()
            for key, image in self.images.items():
                document.addResource(QTextDocument.ResourceType.ImageResource,
                                     QUrl('rop-preview:/' + key), image)
            browser.setHtml(render_html(report, detailed, preview_images=sizes))
        self.status.setText('可单独导出 PDF、文本、HTML 或 JSON。')
        self.update_busy()

    def choose_export(self):
        report = self.report
        run_id = report.data['source']['run']['run_id']
        detailed = self.tabs.currentIndex() == 1
        path, selected = QFileDialog.getSaveFileName(
            self, '导出报告文件', f'ROP-{run_id[:8]}.pdf', ';;'.join(EXPORT_FILTERS),
            options=QFileDialog.Option.DontConfirmOverwrite)
        if path and selected in EXPORT_FILTERS and self.report is report and self.isVisible():
            self.export_to(Path(path).with_suffix(EXPORT_FILTERS[selected]), detailed)

    def export_to(self, destination, detailed=True):
        request = dict(destination=str(destination), detailed=detailed)
        started = self.export_callback(self.report, request)
        if started:
            self.status.setText('正在后台导出文件…')
        return started

    def update_busy(self):
        self.export_button.setEnabled(not self.exporter.busy and not self._closing)

    def export_finished(self,path,error):
        self.status.setText(error if error else '已导出到外部位置：'+str(path))
        if self._closing:self.close()

    def closeEvent(self,event):
        if self.exporter.busy:
            self._closing=True;self.update_busy();self.status.setText('正在等待文件导出安全结束…');event.ignore()
        else:super().closeEvent(event)
