"""Single-image workflow and atomic state updates."""

from enum import Enum
from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSlot
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtWidgets import (
    QFileDialog, QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QPushButton,
    QVBoxLayout, QWidget, QScrollArea, QSplitter, QSizePolicy,
)

from rop_insight.services.image_loader import FUNDUS_IMAGE_FILTER, ImageLoader, ImageLoadError
from rop_insight.ui.image_view import ImageView
from rop_insight.services.analysis_controller import AnalysisController
from rop_insight.services.analysis_config import ConfigError
from rop_insight.ui.result_panel import ResultPanel
from rop_insight.inference.imported_ridge import load_ridge
from rop_insight.services.result_exporter import ExportSnapshot, ExportError
from rop_insight.services.export_controller import ExportController
from rop_insight.services.report_builder import build_report, report_preview_images, with_report_case
from rop_insight.services.report_exporter import export_report_file
from rop_insight.ui.report_dialog import ReportDialog
from rop_insight.ui.case_selector import CaseSelector
from rop_insight.ui.record_history import HistoryWindow
from rop_insight.services.local_records import record_job
from copy import deepcopy


class LoadState(Enum):
    EMPTY = "未加载"
    LOADING = "加载中"
    READY = "已加载"
    FAILED = "加载失败"


class MainWindow(QMainWindow):
    def __init__(self, loader=None, controller=None):
        super().__init__()
        self.loader = loader or ImageLoader()
        self.document = None
        self.state = LoadState.EMPTY
        self.analysis = controller if controller is not None else AnalysisController(parent=self)
        self.exporter = ExportController(self)
        self.report_exporter = ExportController(self,job=export_report_file)
        self.report_dialog = None
        self.library_root = None
        self.current_case = None
        self.case_dialog = None
        self.history_dialog = None
        self.run_cases = {}
        self.archived_report = None
        self.records_worker = ExportController(self,job=record_job)
        self.records_worker.changed.connect(self._update_analysis)
        self.records_worker.finished.connect(self._record_saved)
        self._closing = False
        self._display_run_id = None
        self._displayed_masks = {}
        self.setWindowTitle("ROP-Insight · 眼底图像工作台")
        self.resize(1180, 780)
        self.setMinimumSize(800, 560)
        root = QWidget()
        self.setCentralWidget(root)
        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        nav = QFrame()
        nav.setObjectName("navigation")
        rail = QVBoxLayout(nav)
        rail.setContentsMargins(10, 18, 10, 12)
        brand = QLabel("ROP-Insight")
        brand.setObjectName("brand")
        rail.addWidget(brand)
        active = QLabel("图像分析")
        active.setObjectName("activePage")
        rail.addWidget(active)
        shell.addWidget(nav)
        layout = QVBoxLayout()
        layout.setContentsMargins(12, 10, 12, 8)
        shell.addLayout(layout, 1)
        header = QHBoxLayout()
        header.addWidget(QLabel("眼底图像分析工作台", objectName="heading"))
        header.addStretch()
        header.addWidget(QLabel("研究原型 · 本地运行"))
        layout.addLayout(header)
        toolbar = QHBoxLayout()
        self.workspace = QSplitter(Qt.Orientation.Horizontal)
        self.workspace.setChildrenCollapsible(False)
        viewer = QWidget()
        viewer_column = QVBoxLayout(viewer)
        viewer_column.setContentsMargins(0, 0, 0, 0)
        self.workspace.addWidget(viewer)
        results = QWidget()
        side = QVBoxLayout(results)
        side.addWidget(QLabel("分析结果", objectName="heading"))
        self.import_button = QPushButton("导入图像")
        self.import_button.setObjectName("primary")
        self.import_button.clicked.connect(self.choose_image)
        toolbar.addWidget(self.import_button)
        self.clear_button = QPushButton("清除图像")
        self.clear_button.clicked.connect(self.clear_image)

        self.ridge_button = QPushButton("导入已有 Ridge Mask")
        self.ridge_button.clicked.connect(self.choose_ridge)
        toolbar.addWidget(self.ridge_button)
        self.analyze_button = QPushButton("开始分析")
        self.cancel_analysis_button = QPushButton("取消分析")
        self.export_button = QPushButton("导出分析结果")
        self.export_button.clicked.connect(self.choose_export)
        self.report_button = QPushButton("预览辅助分析报告")
        self.report_button.clicked.connect(self.preview_report)
        self.analysis_label = QLabel("分析模块未配置")
        self.analysis_label.setWordWrap(True)
        self.analysis_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.analysis_label.setTextFormat(Qt.TextFormat.PlainText)
        toolbar.addWidget(self.analyze_button)
        toolbar.addWidget(self.cancel_analysis_button)
        rail.addWidget(self.report_button)
        self.case_button = QPushButton("病例与资料库")
        self.case_button.clicked.connect(self.choose_case)
        rail.insertWidget(2, self.case_button)
        self.case_label = QLabel("临时分析 · 未选择病例")
        self.case_label.setTextFormat(Qt.TextFormat.PlainText)
        self.case_label.setWordWrap(True)
        self.case_label.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        layout.addWidget(self.case_label)
        layout.addLayout(toolbar)
        layout.addWidget(self.workspace, 1)
        self.save_record_button = QPushButton("保存分析记录")
        self.save_record_button.clicked.connect(self.save_record)
        self.history_button = QPushButton("历史分析记录")
        self.history_button.clicked.connect(self.open_history)
        rail.insertWidget(3, self.history_button)
        rail.addStretch()
        footer = QHBoxLayout()
        footer.addWidget(self.analysis_label, 1)
        footer.addWidget(self.export_button)
        footer.addWidget(self.save_record_button)
        layout.addLayout(footer)
        self.analyze_button.clicked.connect(self.start_analysis)
        self.cancel_analysis_button.clicked.connect(self.analysis.cancel)
        self.analysis.changed.connect(self._update_analysis)
        self.exporter.changed.connect(self._update_analysis)
        self.exporter.finished.connect(self._export_finished)
        self.report_exporter.changed.connect(self._update_analysis)
        self.report_exporter.finished.connect(self._report_export_finished)
        self.analysis.idle.connect(self._analysis_idle)
        self.result_panel = ResultPanel(viewer_column)
        side.insertWidget(1, self.result_panel)
        self.result_panel.layers_changed.connect(self._change_layers)
        self.analysis.result_changed.connect(self._show_results)
        side.addSpacing(12)
        self.name_label = QLabel("—")
        self.name_label.setWordWrap(True)
        self.name_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.name_label.setTextFormat(Qt.TextFormat.PlainText)
        self.resolution_label = QLabel("—")
        self.format_label = QLabel("—")
        for caption, label in (("文件名称", self.name_label),
                               ("图像分辨率", self.resolution_label),
                               ("文件格式", self.format_label)):
            side.addWidget(QLabel(caption))
            label.setObjectName("value")
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            side.addWidget(label)
        side.addStretch()
        hint = QLabel("滚轮缩放 · 按住鼠标左键拖动\n点击「适应窗口」查看完整图像")
        hint.setWordWrap(True)
        side.addWidget(hint)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(196)
        scroll.setWidget(results)
        self.workspace.addWidget(scroll)
        self.workspace.setStretchFactor(0, 2)
        self.workspace.setStretchFactor(1, 1)
        self.workspace.setSizes([660, 310])
        controls = QHBoxLayout()
        controls.addWidget(self.clear_button)
        controls.addStretch()
        self.zoom_label = QLabel("—")
        controls.addWidget(self.zoom_label)
        self.zoom_out_button = QPushButton("缩小 −")
        self.zoom_in_button = QPushButton("放大 +")
        self.fit_button = QPushButton("适应窗口")
        for button in (self.zoom_out_button, self.zoom_in_button, self.fit_button):
            controls.addWidget(button)
        viewer_column.addLayout(controls)
        self.view = ImageView()
        self.view.setObjectName("imageView")
        viewer_column.insertWidget(0, self.view, 1)
        self.error_label = QLabel()
        self.error_label.setObjectName("error")
        self.error_label.setTextFormat(Qt.TextFormat.PlainText)
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        viewer_column.addWidget(self.error_label)
        self.zoom_out_button.clicked.connect(lambda: self.view.zoom(1 / 1.2))
        self.zoom_in_button.clicked.connect(lambda: self.view.zoom(1.2))
        self.fit_button.clicked.connect(self.view.fit_image)
        self.view.zoom_changed.connect(
            lambda scale: self.zoom_label.setText(f"{scale:.0%}" if scale else "—"))
        action = QAction("导入图像", self)
        action.setShortcut(QKeySequence.StandardKey.Open)
        action.triggered.connect(self.choose_image)
        self.addAction(action)
        self._update_controls()
        self._update_analysis()
        self.statusBar().showMessage("未加载 · 请选择一张眼底图像")
        self.setStyleSheet("""
            QWidget { color: #172e50; font-family: 'Microsoft YaHei UI'; font-size: 13px; }
            QMainWindow, QDialog { background: #f3f6fa; }
            QFrame#navigation { background: #192f50; }
            QLabel#brand { color: white; font-weight: bold; font-size: 19px; padding: 8px 2px; }
            QLabel#activePage, QFrame#navigation QPushButton { padding: 9px; text-align: left; }
            QLabel#activePage { color: white; background: #325a90; border-radius: 5px; }
            QLabel#heading, QLabel#prediction { color: #193d71; font-size: 17px; font-weight: bold; }
            QPushButton, QComboBox, QLineEdit { background: white; border: 1px solid #bdcce0;
                border-radius: 5px; padding: 6px; }
            QPushButton:hover { background: #e6effb; }
            QPushButton#primary:enabled { background: #255fa9; color: white; }
            QPushButton:disabled { color: #69798c; background: #edf0f5; }
            QPushButton:focus { border: 2px solid #447acc; }
            QScrollArea, QTextBrowser, QTableWidget { background: white; border: 1px solid #cedae9; }
            QSplitter::handle { background: #cedae9; width: 5px; }
            QGraphicsView { background: #111c28; }
            QLabel#error { background: #fff1f2; color: #962442; padding: 6px; }
        """)

    def _update_controls(self):
        self.ridge_button.setEnabled(self.document is not None and not self._closing)
        for control in (self.clear_button, self.zoom_in_button,
                        self.zoom_out_button, self.fit_button):
            control.setEnabled(self.document is not None)
        self.import_button.setText("重新选择图像" if self.document else "导入图像")

    def choose_image(self):
        start = str(self.document.path.parent) if self.document else ""
        path, _ = QFileDialog.getOpenFileName(
            self, "选择眼底图像", start,
            FUNDUS_IMAGE_FILTER)
        if path:
            self.load_image(path)

    def load_image(self, path: str | Path) -> bool:
        self.state = LoadState.LOADING
        self.statusBar().showMessage("加载中 · 正在读取图像…")
        self.statusBar().repaint()
        self.error_label.hide()
        try:
            document = self.loader.load(path)
        except (ImageLoadError, OSError) as exc:
            self.state = LoadState.FAILED
            message = f"加载失败：{exc}"
            if self.document:
                message += " 当前仍显示上一张成功加载的图像。"
            self.error_label.setText(message)
            self.error_label.show()
            self.statusBar().showMessage(message)
            return False
        self.view.set_image(document.image)
        self.document = document
        self.analysis.set_document(document)
        self.name_label.setText(document.path.name)
        self.name_label.setToolTip(str(document.path))
        self.resolution_label.setText(document.resolution + " px")
        self.format_label.setText(document.format)
        self.state = LoadState.READY
        self._update_controls()
        self.statusBar().showMessage(f"已加载 · {document.path.name}")
        return True

    def clear_image(self):
        self.analysis.set_document(None)
        self.document = None
        self.view.clear_image()
        self.name_label.setText("—")
        self.name_label.setToolTip("")
        self.resolution_label.setText("—")
        self.format_label.setText("—")
        self.error_label.clear()
        self.error_label.hide()
        self.state = LoadState.EMPTY
        self._update_controls()
        self.statusBar().showMessage("未加载 · 请选择一张眼底图像")

    def start_analysis(self):
        if self._closing or self._records_busy():
            return
        try:
            if self.analysis.start():
                self.run_cases = {self.analysis.current_run.run_id:(self.library_root,deepcopy(self.current_case))}
                self._update_analysis()
        except ConfigError as exc:
            self.analysis_label.setText(f"分析配置错误：{exc}")

    def choose_export(self):
        parent = QFileDialog.getExistingDirectory(self, "选择成果保存位置（叠加图包含眼底影像）")
        if parent:
            self.export_results(parent)

    def preview_report(self):
        if self.analysis.busy or self.report_exporter.busy or self.records_worker.busy or self._closing:
            return None
        try:
            snapshot = ExportSnapshot.capture(self.analysis.context, self.analysis.current_run)
            binding = self.run_cases.get(snapshot.run.run_id)
            report = self._preview_for(snapshot.run)
            images = None
            if report is None:
                report = build_report(snapshot, case=binding[1] if binding else None)
                images = report_preview_images(snapshot, report)
        except (ExportError, ValueError) as exc:
            self.error_label.setText(f"报告生成失败：{exc}")
            self.error_label.show()
            return None
        self.error_label.hide()
        if self.report_dialog is None:
            self.report_dialog = ReportDialog(report, self.report_exporter, self.export_report, self, images=images)
            self.report_dialog.save_button.clicked.connect(self.save_report_to_archive)
        else:
            self.report_dialog.set_report(report, images=images)
        self._update_report_archive()
        self.report_dialog.show()
        self.report_dialog.raise_()
        return self.report_dialog

    def _preview_for(self, run):
        if self.report_dialog is None or run is None or self.analysis.context is None:
            return None
        report = self.report_dialog.report
        source = report.data['source']
        if source['run']['run_id'] == run.run_id and source['image']['image_id'] == self.analysis.context.image_id:
            return report
        return None

    def _update_report_archive(self):
        dialog = self.report_dialog
        if dialog is None:
            return
        run = self.analysis.current_run
        if self._preview_for(run) is None:
            dialog.save_button.setEnabled(False)
            return
        binding = self.run_cases.get(run.run_id)
        ready = not (self.analysis.busy or self.report_exporter.busy or self._records_busy() or self._closing)
        saved = self.archived_report
        if saved and saved[0] == run.run_id:
            if saved[1] == dialog.report.data['report_id']:
                dialog.archive_status.setText('已保存到病例档案')
            else:
                dialog.archive_status.setText('本次分析已有归档报告，可在病例档案查看原报告。')
            ready = False
        elif not binding:
            dialog.archive_status.setText('当前分析未建立可保存的病例关联。')
            ready = False
        elif binding[1] is None:
            dialog.archive_status.setText('临时分析，可选择病例后保存本次结果。')
        elif binding != (self.library_root, self.current_case):
            dialog.archive_status.setText('请切回本次分析所属病例后保存。')
            ready = False
        else:
            dialog.archive_status.setText('将报告和分析资料保存到当前病例档案。')
        dialog.save_button.setText('关联病例后保存' if binding and binding[1] is None else '保存到病例档案')
        dialog.save_button.setEnabled(ready)

    def save_report_to_archive(self):
        run = self.analysis.current_run
        report = self._preview_for(run)
        if report is None or not self.report_dialog.save_button.isEnabled():
            return False
        binding = self.run_cases[run.run_id]
        if binding[1] is not None:
            return self.save_record()
        original_selection = (self.library_root, deepcopy(self.current_case))
        selector = self._case_selector()
        selector.temporary.hide()
        selector.archive_button.hide()
        selector.setWindowTitle('选择本次分析所属病例')
        self.report_dialog.archive_status.setText('请选择病例，确认后保存。')

        def confirm(root, case):
            if not case or not self._can_bind_report(run, report, original_selection):
                return
            box = QMessageBox(self)
            box.setTextFormat(Qt.TextFormat.PlainText)
            box.setWindowTitle('确认病例关联')
            box.setText(f"将分析 {run.run_id} 保存到病例 {case['case_code']}？关联后不能改挂。")
            box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(QMessageBox.StandardButton.Cancel)
            if box.exec() != QMessageBox.StandardButton.Yes or not self._can_bind_report(run, report, original_selection):
                return
            case = deepcopy(case)
            attached = with_report_case(report, case)
            self.run_cases[run.run_id] = (root, case)
            if self.apply_case(root, case):
                self.report_dialog.set_report(attached)
                self._update_analysis()
                self.save_record()

        selector.selected.connect(confirm)
        selector.show()
        return True

    def _can_bind_report(self, run, report, selection):
        binding = self.run_cases.get(run.run_id)
        return (self.analysis.current_run is run and self._preview_for(run) is report
                and self.report_dialog.isVisible() and binding is not None and binding[1] is None
                and (self.library_root, self.current_case) == selection
                and not (self.analysis.busy or self.records_worker.busy or self.report_exporter.busy or self._closing))

    def export_report(self, report, request):
        if self.report_exporter.busy or self.records_worker.busy or self._closing:
            return False
        return self.report_exporter.start(report, request)

    def _report_export_finished(self, path, error):
        self.statusBar().showMessage(error if error else f"已导出到外部位置 · {path}")
        if self._closing and not self.analysis.busy and not self.exporter.busy and not self._records_busy():
            self.close()

    def export_results(self, parent):
        if self.exporter.busy or self.analysis.busy or self._closing:
            return False
        try:
            snapshot = ExportSnapshot.capture(self.analysis.context,self.analysis.current_run)
        except ExportError as exc:
            self.error_label.setText(str(exc))
            self.error_label.show()
            return False
        self.error_label.hide()
        self.statusBar().showMessage("正在导出分析快照…")
        return self.exporter.start(snapshot,parent)

    def _export_finished(self, path, error):
        if error:
            self.error_label.setText(error)
            self.error_label.show()
            self.statusBar().showMessage(error)
        else:
            self.statusBar().showMessage(f"已导出分析快照 · {path}")
        if self._closing and not self.analysis.busy and not self.report_exporter.busy and not self._records_busy():
            self.close()

    def choose_ridge(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入与当前原图对应的 Ridge Mask", "", "二值 PNG (*.png *.PNG)")
        if path:
            self.import_ridge(path)

    def import_ridge(self, path):
        if self.document is None:
            return False
        try:
            output = load_ridge(path, self.document.image.size())
            self.analysis.provide_input("ridge", output)
        except (ValueError, OSError) as exc:
            self.error_label.setText(f"Ridge Mask 导入失败：{exc}")
            self.error_label.show()
            return False
        self.error_label.hide()
        self.ridge_button.setText("重新导入 Ridge Mask")
        self.ridge_button.setToolTip("用户提供的 Ridge Mask：" + str(path))
        return True

    def _records_busy(self):
        return self.records_worker.busy or (self.case_dialog is not None and self.case_dialog.worker.busy) or (self.history_dialog is not None and self.history_dialog.worker.busy)

    def open_history(self):
        return self._open_history(self.library_root)

    def open_case_archive(self, root, case):
        return self._open_history(root, case['case_id'])

    def _open_history(self, root, case_id=None):
        if self._closing:
            return None
        if self.history_dialog is None:
            self.history_dialog = HistoryWindow(parent=self)
            self.history_dialog.worker.finished.connect(self._records_idle)
            self.history_dialog.worker.changed.connect(self._update_analysis)
        history = self.history_dialog
        history._closing = False
        if case_id or history.case_id or root and str(root) != history.root:
            history.use_library(root, case_id)
        if not history.worker.busy:
            history.refresh()
        self._update_analysis()
        history.show()
        history.raise_()
        return history

    def _case_selector(self):
        if self.case_dialog is not None:
            self.case_dialog.close()
            self.case_dialog.deleteLater()
        self.case_dialog = CaseSelector(self.library_root, self.current_case, self)
        self.case_dialog.worker.changed.connect(self._update_analysis)
        self.case_dialog.worker.finished.connect(self._records_idle)
        return self.case_dialog

    def choose_case(self):
        if self.analysis.busy or self._records_busy() or self._closing:
            return None
        selector = self._case_selector()
        selector.selected.connect(self.apply_case)
        selector.archive_requested.connect(self.open_case_archive)
        selector.show()
        return selector

    def apply_case(self,root,case):
        if self.analysis.busy or self.records_worker.busy or self._closing:return False
        new_root = str(root) if root else None
        history = self.history_dialog
        if new_root and new_root != self.library_root and history is not None and history.case_id is None:
            history.use_library(new_root)
        self.library_root = new_root
        self.current_case = deepcopy(case)
        self._update_analysis()
        return True

    def _record_saved(self, result, error):
        if error or not result['ok']:
            message = error or result['message']
            self.error_label.setText('保存记录失败：' + message)
            self.error_label.show()
            if self.report_dialog is not None:
                self.report_dialog.archive_status.setText('保存失败：' + message)
        else:
            row = result['record']
            if result['report_id']:
                self.archived_report = (row['record_id'], result['report_id'])
            self._update_report_archive()
            self.error_label.hide()
            message = '分析记录已保存（含报告）' if row['report_path'] else '分析记录已保存（未归档报告）'
            self.statusBar().showMessage(message + ' · ' + result['root'])
            if self.history_dialog is not None:
                self.history_dialog.refresh_saved_case(result['root'], row['case_id'])
        self._analysis_idle()

    def save_record(self):
        run = self.analysis.current_run
        if self._closing or self.analysis.busy or self.report_exporter.busy or self._records_busy() or run is None:
            return False
        binding = self.run_cases.get(run.run_id)
        if not binding or binding != (self.library_root, self.current_case) or self.current_case is None:
            self.error_label.setText('本次分析没有匹配的病例。临时分析可从报告预览关联病例。')
            self.error_label.show()
            return False
        try:
            snapshot = ExportSnapshot.capture(self.analysis.context, run)
        except ValueError as error:
            self.error_label.setText(str(error))
            self.error_label.show()
            return False
        report = self._preview_for(run)
        job = dict(kind='save', root=self.library_root, case=deepcopy(self.current_case),
                   snapshot=snapshot, report=report)
        self.statusBar().showMessage('正在后台保存原图、分析结果及已有报告…')
        started = self.records_worker.start(job, None)
        if started and report is not None:
            self.report_dialog.archive_status.setText('正在保存到病例档案…')
        return started

    def _update_analysis(self):
        run = self.analysis.current_run
        busy=self._records_busy()
        self._update_report_archive()
        self.history_button.setEnabled(not self._closing)
        self.case_button.setEnabled(not self.analysis.busy and not busy and not self._closing)
        self.case_label.setText(f"当前病例：{self.current_case['case_code']} · "+{'left':'左眼','right':'右眼','unspecified':'未指定'}[self.current_case['eye']] if self.current_case else "临时分析 · 未选择病例")
        if self.current_case:self.case_label.setText(self.case_label.text()+' · '+(self.current_case['exam_date'] or '日期未填写'))
        bound=self.run_cases.get(run.run_id) if run else None
        if bound and bound!=(self.library_root,self.current_case) and bound[1]:
            self.case_label.setText(self.case_label.text()+'\n当前结果属于：'+bound[1]['case_code']+'；请重新分析后保存。')
        self.save_record_button.setEnabled(bool(run and run.finished_at and self.current_case and bound==(self.library_root,self.current_case)) and not self.analysis.busy and not self.report_exporter.busy and not busy and not self._closing)
        self.report_button.setEnabled(bool(run and run.finished_at and run.status!='running')
            and not self.analysis.busy and not self.report_exporter.busy and not self._closing)
        self.export_button.setEnabled(bool(run and run.finished_at and run.status != 'running')
            and not self.analysis.busy and not self.exporter.busy and not self._closing)
        run_id = self.analysis.current_run.run_id if self.analysis.current_run else None
        if run_id != self._display_run_id or run_id is None:
            if self.report_dialog is not None:self.report_dialog.close()
            self._display_run_id = run_id
            self._displayed_masks.clear()
            self.view.clear_results()
            self.result_panel.reset()
            for output in self.analysis.input_outputs.values():
                for mask in output.masks:
                    self.view.set_mask(mask)
                    self._displayed_masks[mask.structure] = mask
            self.result_panel.set_available(set(self._displayed_masks))
            if not self.analysis.input_outputs:
                self.ridge_button.setText("导入已有 Ridge Mask")
                self.ridge_button.setToolTip("")
        self.analyze_button.setEnabled(
            self.analysis.context is not None and self.analysis.available
            and not self.analysis.busy and not self._records_busy() and not self._closing)
        for button, primary in ((self.import_button, self.document is None),
                                (self.analyze_button, self.analyze_button.isEnabled())):
            name = "primary" if primary else ""
            if button.objectName() != name:
                button.setObjectName(name)
                button.style().unpolish(button)
                button.style().polish(button)
        self.cancel_analysis_button.setEnabled(self.analysis.busy and not self.analysis.cancelling)
        if self._closing:
            text = "正在等待分析任务安全退出…"
        elif self.analysis.cancelling:
            text = "正在取消，等待当前模块退出…"
        elif self.analysis.busy:
            text = "分析中…"
        elif self.analysis.current_run:
            text = {"success": "分析完成", "partial_success": "分析部分完成",
                    "failed": "分析失败", "cancelled": "分析已取消"}.get(
                        self.analysis.current_run.status, "分析中…")
            if any(result.error and result.state == "failed"
                   for result in run.modules.values()):
                text += " · 失败原因见分析结果"
        elif not self.analysis.available:
            needs_input = any(m.enabled and getattr(self.analysis.registry.get(m.adapter_id), "requires_input", False)
                              and m.module_id not in self.analysis.input_outputs for m in self.analysis.config.modules)
            text = "请导入对应原图的 Ridge Mask" if needs_input else "分析模块未配置"
        else:
            text = "可以开始分析" if self.analysis.context else "请先导入图像"
        self.analysis_label.setText(text)

    def _show_results(self, run):
        if (self.analysis.context is None or self.analysis.current_run is None
                or (run.image_id, run.run_id) != (self.analysis.context.image_id, self.analysis.current_run.run_id)):
            return
        if self._display_run_id != run.run_id:
            self._display_run_id = run.run_id
            self._displayed_masks.clear()
            self.view.clear_results()
            self.result_panel.reset()
        for result in run.modules.values():
            if result.state == "success" and result.output:
                for mask in result.output.masks:
                    if self._displayed_masks.get(mask.structure) != mask:
                        self.view.set_mask(mask)
                        self._displayed_masks[mask.structure] = mask
        self.result_panel.set_available(set(self._displayed_masks))
        self.result_panel.show_run(run)

    def _change_layers(self):
        self.view.display_mode = self.result_panel.mode.currentData()
        self.view.overlay_opacity = self.result_panel.opacity.value() / 100
        self.view.overlay_enabled = {name: check.isChecked() for name, check in self.result_panel.checks.items()}
        self.view.update_layers()

    def closeEvent(self, event):
        if self.analysis.busy or self.exporter.busy or self.report_exporter.busy or self._records_busy():
            self._closing = True
            self.import_button.setEnabled(False)
            self.clear_button.setEnabled(False)
            self.ridge_button.setEnabled(False)
            self.export_button.setEnabled(False)
            self._update_analysis()
            self.analysis.cancel()
            if self.history_dialog is not None:self.history_dialog.close()
            event.ignore()
        else:
            if self.case_dialog is not None:self.case_dialog.close()
            if self.history_dialog is not None:self.history_dialog.close()
            event.accept()

    @pyqtSlot(object,str)
    def _records_idle(self,result,error):
        self._analysis_idle()

    def _analysis_idle(self):
        if self._closing and not self.analysis.busy and not self.exporter.busy and not self.report_exporter.busy and not self._records_busy():
            self.close()
