"""Simplified P6-B workflows in the actual workbench, without model inference."""
from threading import Event
import sqlite3
from uuid import uuid4
import pytest
from rop_insight.models.analysis_result import AnalysisOutput
from rop_insight.services.analysis_controller import AnalysisController
from rop_insight.services.analysis_config import parse_config
from rop_insight.services.local_records import LocalRecords
from rop_insight.ui.main_window import MainWindow


@pytest.fixture
def workbench(qtbot,tmp_path,image_file):
    class Adapter:
        supported_devices=('cpu',)
        def validate(self,image,config):pass
        def execute(self,image,upstream,config,cancel):return AnalysisOutput({})
    config=parse_config(dict(schema_version=1,modules=[dict(module_id='ridge',enabled=True,adapter_id='test',device='cpu')]),{'test':Adapter})
    analysis=AnalysisController(config,{'test':Adapter})
    window=MainWindow(controller=analysis);qtbot.addWidget(window);window.show()
    store=LocalRecords(tmp_path/'library');case=store.create_case('UI-001','left','2026-11-26')
    window.apply_case(store.root,case);window.load_image(image_file('fundus.png',32,24))
    yield window,store,case
    qtbot.waitUntil(lambda:not window.records_worker.busy and not analysis.busy,timeout=5000)
    window.close()


def analyze(qtbot,window):
    window.start_analysis();qtbot.waitUntil(lambda:not window.analysis.busy,timeout=5000)
    return window.analysis.current_run


def save(qtbot,window):
    assert window.save_record();qtbot.waitUntil(lambda:not window.records_worker.busy,timeout=5000)


def test_real_workbench_save_and_attach_report(qtbot,workbench):
    window,store,case=workbench
    run=analyze(qtbot,window)
    assert window.save_record_button.isEnabled()
    save(qtbot,window)
    row=store.verify_record(run.run_id);assert row['case_id']==case['case_id'] and row['report_path'] is None
    window.preview_report();save(qtbot,window)
    assert store.verify_record(run.run_id)['report_path']
    save(qtbot,window)
    with sqlite3.connect(store.root/'rop_insight.db') as db:assert db.execute('SELECT count(*) FROM analysis_records').fetchone()[0]==1


def test_switch_case_image_and_temporary_analysis_isolation(qtbot,workbench,image_file):
    window,store,case=workbench
    old=analyze(qtbot,window)
    other=store.create_case('UI-002','right')
    window.apply_case(store.root,other)
    assert not window.save_record_button.isEnabled() and not window.save_record()
    assert 'UI-001' in window.case_label.text()
    new=analyze(qtbot,window);save(qtbot,window)
    assert store.get_record(old.run_id) is None
    assert store.get_record(new.run_id)['case_id']==other['case_id']
    window.load_image(image_file('next.png',31,23))
    assert not window.save_record_button.isEnabled()
    dialog=window.choose_case()
    qtbot.waitUntil(lambda:not dialog.worker.busy,timeout=5000)
    dialog.use_temporary()
    assert window.current_case is None
    temporary=analyze(qtbot,window)
    assert temporary.status=='success' and not window.save_record_button.isEnabled()


def test_case_selector_actual_create_select_and_reopen(qtbot,tmp_path):
    window=MainWindow();qtbot.addWidget(window)
    dialog=window.choose_case();assert dialog.load_root(tmp_path/'library')
    qtbot.waitUntil(lambda:not dialog.worker.busy,timeout=5000)
    dialog.code.setText('CASE-DEMO');dialog.eye.setCurrentIndex(1);dialog.create_case()
    qtbot.waitUntil(lambda:not dialog.worker.busy,timeout=5000)
    assert dialog.existing.count()==1
    dialog.apply();assert window.current_case['case_code']=='CASE-DEMO'
    again=window.choose_case();qtbot.waitUntil(lambda:not again.worker.busy,timeout=5000)
    assert again.existing.count()==1
    again.code.setText('case-demo');again.create_case()
    qtbot.waitUntil(lambda:not again.worker.busy,timeout=5000)
    assert '已存在' in again.status.text() and again.existing.count()==1
    again.reject();window.close()


def test_save_failure_preserves_current_analysis(qtbot,workbench,monkeypatch):
    window,store,case=workbench;run=analyze(qtbot,window)
    import rop_insight.services.local_records as module
    monkeypatch.setattr(module,'export_bundle',lambda *args:(_ for _ in ()).throw(PermissionError('injected')))
    save(qtbot,window)
    assert window.analysis.current_run.run_id==run.run_id
    assert store.get_record(run.run_id) is None and '失败' in window.error_label.text()


def test_close_waits_for_record_save(qtbot,workbench,monkeypatch):
    window,store,case=workbench;run=analyze(qtbot,window)
    import rop_insight.services.local_records as module
    original=module.export_bundle;entered=Event();release=Event()
    def waiting(*args):entered.set();assert release.wait(3);return original(*args)
    monkeypatch.setattr(module,'export_bundle',waiting)
    window.save_record();qtbot.waitUntil(entered.is_set,timeout=3000)
    window.close();assert window._closing and window.isVisible()
    release.set();qtbot.waitUntil(lambda:not window.records_worker.busy,timeout=5000)
    assert not window.isVisible() and store.get_record(run.run_id)


def test_temporary_preview_can_bind_once_and_refresh_case_archive(qtbot, workbench, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox

    window, store, case = workbench
    other = store.create_case('UI-001-extra', 'right')
    window.apply_case(store.root, None)
    run = analyze(qtbot, window)
    report = window.preview_report()
    original = report.report.data
    assert report.save_button.text() == '关联病例后保存'
    assert 'case' not in original
    assert store.get_record(run.run_id) is None

    monkeypatch.setattr(QMessageBox, 'exec', lambda _: QMessageBox.StandardButton.Cancel)
    report.save_button.click()
    selector = window.case_dialog
    qtbot.waitUntil(lambda: not selector.worker.busy)
    selector.apply()
    assert store.get_record(run.run_id) is None
    assert window.run_cases[run.run_id][1] is None

    monkeypatch.setattr(QMessageBox, 'exec', lambda _: QMessageBox.StandardButton.Yes)
    report.save_button.click()
    selector = window.case_dialog
    qtbot.waitUntil(lambda: not selector.worker.busy)
    with qtbot.waitSignal(window.records_worker.finished, timeout=10000):
        selector.apply()
    archived = report.report.data
    assert archived['case']['case_code'] == case['case_code']
    assert archived['report_id'] != original['report_id']
    assert archived['source_snapshot_sha256'] == original['source_snapshot_sha256']
    assert archived['feature_descriptions'] == original['feature_descriptions']
    assert report.archive_status.text() == '已保存到病例档案'
    assert not report.save_button.isEnabled()
    assert window.preview_report().report.data == archived

    original_path = store.get_record(run.run_id)['report_path']
    save(qtbot, window)
    assert store.get_record(run.run_id)['report_path'] == original_path
    assert list((store.root / original_path).parent.parent.iterdir()) == [(store.root / original_path).parent]
    window.apply_case(store.root, other)
    assert not window.save_record() and not report.save_button.isEnabled()
    assert store.get_record(run.run_id)['case_id'] == case['case_id']
    report.close()

    selector = window.choose_case()
    qtbot.waitUntil(lambda: not selector.worker.busy)
    selector.existing.setCurrentIndex(0)
    selector.archive_button.click()
    history = window.history_dialog
    qtbot.waitUntil(lambda: not history.worker.busy)
    assert history.case_id == case['case_id'] and history.table.rowCount() == 1
    assert history.table.item(0, 6).text() == '已归档'
    assert window.current_case == other
    history.close()
    selector.close()
