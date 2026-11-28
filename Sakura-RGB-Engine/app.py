import sys
import platform
import time
import json
import os
import threading
import queue
import shutil
import subprocess
from pathlib import Path
from engine import Engine
from compatibility import CompatibilityBackend
import beta_update
import keyboard_probe
import mouse_lab
import rtt_probe

def main():
    if '--scan' in sys.argv:
        engine=Engine()
        engine.scan()
        print(engine.report())
        return
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtGui import QColor, QIcon, QPixmap
    from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout,
        QLabel, QPushButton, QTableWidget, QTableWidgetItem, QHeaderView,
        QAbstractItemView, QColorDialog, QFileDialog, QMessageBox, QComboBox, QInputDialog, QDialog, QSpinBox, QGridLayout, QCheckBox, QLineEdit)

    assets=Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parent))/'assets'
    class Window(QWidget):
        def __init__(self):
            super().__init__()
            self.engine=Engine()
            self.results=queue.Queue()
            self.busy=False
            self.compatibility=False
            self.sdk=CompatibilityBackend()
            self.keepalive_stop=threading.Event()
            self.keepalive_errors=queue.Queue()
            self.zones={}
            self.saved_lighting={}
            self.settings_path=Path(os.environ.get('XDG_CONFIG_HOME',str(Path.home()/'.config')))/'sakura-rgb'/'hardware-settings.json'
            self.restore_pending=True
            self.worker=None
            self.maintenance=threading.Thread(target=self.keepalive,daemon=True)
            self.maintenance.start()
            self.color=QColor('#f478d7')
            self.setWindowTitle('Sakura RGB Engine 0.8.2 — Windows discovery beta' if platform.system()=='Windows' else 'Sakura RGB Engine 0.8.2')
            self.resize(1000,600)
            self.setMinimumSize(660,420)
            self.setStyleSheet("""
                QWidget { background: #1b1225; color: #f5d9ef; font-size: 14px; }
                QPushButton { background: #47304e; padding: 10px; border-radius: 6px; }
                QPushButton:hover { background: #684469; }
                QPushButton:disabled { color: #88798e; background: #30253a; }
                QTableWidget { background: #24192f; gridline-color: #392842; selection-background-color: #85507e; }
                QHeaderView::section { background: #392842; color: #f5d9ef; padding: 7px; border: 0; }
            """)
            layout=QVBoxLayout(self)
            layout.setContentsMargins(22,18,22,18)
            title=QLabel('桜  /  SAKURA RGB ENGINE')
            title.setStyleSheet('font-size: 24px; font-weight: bold; color: #f478d7;')
            brand=QHBoxLayout()
            self.logo=QLabel()
            self.logo.setFixedSize(76,76)
            brand.addWidget(self.logo)
            brand.addWidget(title,1)
            self.style_choice=QComboBox()
            self.style_choice.addItems(['Original logo','Alternate logo','Transparent logo'])
            self.style_choice.currentIndexChanged.connect(self.update_brand)
            brand.addWidget(self.style_choice)
            layout.addLayout(brand)
            self.update_brand(0)
            subtitle=QLabel('Native hardware discovery and lighting')
            layout.addWidget(subtitle)
            self.table=QTableWidget(0,4)
            self.table.setHorizontalHeaderLabels(['Device','Connection','Hardware ID','Driver status'])
            self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            self.table.verticalHeader().hide()
            layout.addWidget(self.table)
            row=QHBoxLayout()
            self.scan_button=QPushButton('Scan hardware')
            self.apply_button=QPushButton('Set colour')
            self.export_button=QPushButton('Save support report')
            self.apply_button.setEnabled(False)
            self.export_button.setEnabled(False)
            row.addWidget(self.scan_button)
            self.compat_button=QPushButton('Compatibility mode')
            self.compat_button.clicked.connect(lambda:self.offer_fallback('manual'))
            row.addWidget(self.compat_button)
            row.addWidget(self.apply_button)
            self.dpi_button=QPushButton('Read mouse DPI')
            self.dpi_button.setEnabled(False)
            self.dpi_button.clicked.connect(self.read_dpi)
            row.addWidget(self.dpi_button)
            self.dpi_edit=QPushButton('DPI profiles')
            self.dpi_edit.setEnabled(False)
            self.dpi_edit.clicked.connect(self.edit_dpi)
            row.addWidget(self.dpi_edit)
            self.zone_choice=QComboBox()
            self.zone_choice.addItems(['All zones']+[f'Zone {i}' for i in range(1,11)])
            self.zone_choice.setEnabled(False)
            row.addWidget(self.zone_choice)
            self.zone_test=QPushButton('Test 10 zones')
            self.zone_test.setEnabled(False)
            self.zone_test.clicked.connect(self.test_zones)
            row.addWidget(self.zone_test)
            row.addStretch()
            self.settings_button=QPushButton('Save hardware settings')
            self.settings_button.setEnabled(False)
            self.settings_button.clicked.connect(self.save_hardware)
            row.addWidget(self.settings_button)
            row.addWidget(self.export_button)
            layout.addLayout(row)
            self.status=QLabel('Ready')
            self.status.setTextFormat(Qt.TextFormat.PlainText)
            self.status.setWordWrap(True)
            layout.addWidget(self.status)
            self.scan_button.clicked.connect(self.refresh)
            self.apply_button.clicked.connect(self.choose)
            self.export_button.clicked.connect(self.save)
            self.table.itemSelectionChanged.connect(self.selection)
            self.timer=QTimer(self)
            self.timer.timeout.connect(self.poll)
            self.timer.start(100)
            self.refresh()
            self.update_results=queue.Queue()
            self.update_running=False
            if platform.system()=='Windows':
                self.probe_results=queue.Queue()
                self.probe_button=QPushButton('Identify keyboard / mouse (diagnostics)')
                layout.addWidget(self.probe_button)
                self.probe_button.clicked.connect(self.start_keyboard_probe)
                self.probe_timer=QTimer(self)
                self.probe_timer.timeout.connect(self.poll_keyboard_probe)
                self.probe_timer.start(250)
                self.smart_button=QPushButton('Smart Scan — protocol matching')
                layout.addWidget(self.smart_button)
                self.smart_button.clicked.connect(self.smart_scan)
                self.mouse_lab_button=QPushButton('Experimental mouse lab')
                layout.addWidget(self.mouse_lab_button)
                self.mouse_lab_button.clicked.connect(self.open_mouse_lab)
                self.update_button=QPushButton('Check for beta updates')
                layout.addWidget(self.update_button)
                self.update_button.clicked.connect(lambda:self.check_beta(True))
                self.update_timer=QTimer(self)
                self.update_timer.timeout.connect(self.poll_beta)
                self.update_timer.start(250)
                QTimer.singleShot(1500,lambda:self.check_beta(False))

        def open_mouse_lab(self):
            if self.busy or self.compatibility or not self.probe_button.isEnabled() or not self.smart_button.isEnabled():
                QMessageBox.information(self,'Mouse lab','Finish other scans and use native discovery mode first.')
                return
            dialog=QDialog(self)
            dialog.setWindowTitle('Sakura — Experimental M1-131 mouse lab')
            panel=QVBoxLayout(dialog)
            info=QLabel('Read-only feature report comparison for PixArt 093A:2533 revision 1.00. Close other RGB software first. Capture baseline, press DPI + or - once, then capture comparison. No lighting writes or MSI access.')
            info.setWordWrap(True)
            panel.addWidget(info)
            baseline=QPushButton('1. Capture baseline')
            after=QPushButton('2. Capture after DPI / colour change')
            export=QPushButton('3. Export comparison')
            transport=QPushButton('RTT3168 USB transport test (read-only)')
            strict=QPushButton('Strict RGB-only scan')
            close=QPushButton('Close')
            status=QLabel('Ready')
            status.setWordWrap(True)
            for widget in (baseline,after,transport,strict,export,status,close):panel.addWidget(widget)
            after.setEnabled(False)
            export.setEnabled(False)
            results=queue.Queue()
            state={'before':None,'comparison':None,'busy':False}
            timer=QTimer(dialog)
            def capture(which):
                if state['busy']:return
                state['busy']=True
                baseline.setEnabled(False)
                after.setEnabled(False)
                transport.setEnabled(False)
                strict.setEnabled(False)
                export.setEnabled(False)
                status.setText('Testing USB transport…' if which=='transport' else 'Reading advertised feature reports…')
                def work():
                    try:results.put((which,rtt_probe.probe() if which=='transport' else mouse_lab.snapshot(),None))
                    except Exception as exc:results.put((which,None,str(exc)))
                threading.Thread(target=work,daemon=True).start()
            def poll():
                try:which,data,error=results.get_nowait()
                except queue.Empty:return
                state['busy']=False
                baseline.setEnabled(True)
                transport.setEnabled(True)
                strict.setEnabled(True)
                if error:status.setText('Read failed: '+error)
                elif which=='transport':
                    state['comparison']=data
                    status.setText(f"USB transport: {len(data['reads'])} successful register reads. Export results; no initialisation or lighting writes sent.")
                elif which=='before':
                    state['before']=data
                    state['comparison']=None
                    status.setText(f"Baseline: {len(data['reports'])} successful feature reads. Press DPI + or - once, then capture comparison.")
                else:
                    state['comparison']=mouse_lab.compare(state['before'],data)
                    status.setText(f"Comparison: {len(data['reports'])} successful feature reads. Export the report for analysis.")
                after.setEnabled(state['before'] is not None)
                export.setEnabled(state['comparison'] is not None)
            def save():
                path,_=QFileDialog.getSaveFileName(dialog,'Save mouse lab comparison','Sakura-Mouse-Lab.json','JSON report (*.json)')
                if path:
                    try:Path(path).write_text(json.dumps(state['comparison'],indent=2),encoding='utf-8')
                    except OSError as exc:QMessageBox.warning(dialog,'Mouse lab',str(exc))
            strict.clicked.connect(self.strict_rgb_scan)
            transport.clicked.connect(lambda:capture('transport'))
            baseline.clicked.connect(lambda:capture('before'))
            after.clicked.connect(lambda:capture('after'))
            export.clicked.connect(save)
            close.clicked.connect(dialog.reject)
            timer.timeout.connect(poll)
            timer.start(200)
            dialog.resize(560,320)
            dialog.exec()
            timer.stop()

        def strict_rgb_scan(self):
            # No approved RGB-only sequence exists for this exact mouse yet.
            # Do not use generic protocols, USB probes, or user-supplied packets here.
            # An empty allowlist is a hard stop, not a reason to fall back.
            from datetime import datetime, timezone
            import tempfile
            if self.busy or self.compatibility or not self.probe_button.isEnabled() or not self.smart_button.isEnabled():
                QMessageBox.warning(self,'Strict RGB scan','Other operations are active. No commands sent.')
                return
            dialog=QDialog(self)
            dialog.setWindowTitle('Strict RGB scan — M1-131')
            panel=QVBoxLayout(dialog)
            notice=QLabel('Windows only | 093A:2533 rev 0100 | minimum 500 ms between commands | zero error tolerance | no input control, MSI access or persistent writes. Candidates are loaded from the packaged database; unverified candidates remain locked.')
            notice.setWordWrap(True)
            panel.addWidget(notice)
            table=QTableWidget(0,3)
            table.setHorizontalHeaderLabels(['Attempt','Test / issue','Result'])
            table.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            panel.addWidget(table)
            status=QLabel('Ready — no commands will be sent without a reviewed allowlist.')
            status.setWordWrap(True)
            panel.addWidget(status)
            start=QPushButton('Start strict scan')
            stop=QPushButton('Stop / close')
            export=QPushButton('Export JSON')
            export.setEnabled(False)
            for widget in (start,stop,export):panel.addWidget(widget)
            report={'schema':1,'device':'093A:2533','revision':256,'minimum_interval_ms':500,
                    'approved_candidates':0,'packaged_candidates':0,'candidates':[],'commands_sent':0,'attempts':[],'issues':[],
                    'status':'ready','verified_profiles':[]}
            log_path=None
            def persist():
                nonlocal log_path
                if log_path is None:
                    folder=Path(os.environ.get('LOCALAPPDATA') or str(Path.home()))/'Sakura-RGB'/'strict-scan'
                    folder.mkdir(parents=True,exist_ok=True)
                    fd,name=tempfile.mkstemp(prefix='scan-',suffix='.json',dir=folder)
                    os.close(fd)
                    log_path=Path(name)
                tmp=log_path.with_suffix('.tmp')
                with tmp.open('w',encoding='utf-8') as f:
                    json.dump(report,f,indent=2)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp,log_path)
            def record(test,result,issue=None):
                row={'attempt':len(report['attempts'])+1,'timestamp':datetime.now(timezone.utc).isoformat(),
                     'test':test,'result':result,'command':None,'response':None,'issue':issue}
                report['attempts'].append(row)
                if issue:report['issues'].append(issue)
                i=table.rowCount()
                table.insertRow(i)
                for col,value in enumerate((str(row['attempt']),test+(' — '+issue if issue else ''),result)):
                    table.setItem(i,col,QTableWidgetItem(value))
                if issue:report['status']='halted'
                persist()
            def run():
                start.setEnabled(False)
                try:
                    persist()
                    record('Create durable JSON log','PASS')
                    if platform.system()!='Windows':
                        record('Platform check','HALTED','Windows only')
                    else:
                        record('Platform check','PASS')
                        database=json.loads((Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parent))/'protocol_database.json').read_text(encoding='utf-8'))
                        matches=[e for e in database['protocols'] if e.get('id')=='pixart-cyberpower' and e.get('vid_pid')=='093A:2533' and e.get('revision')==256 and e.get('platform')=='Windows' and e.get('interface')==1 and e.get('usage_page')==65280 and e.get('usage')==1 and e.get('feature_length')==325]
                        if len(matches)!=1:raise ValueError('Exact candidate database entry missing or ambiguous')
                        candidate=matches[0]['rgb_candidates']
                        if candidate.get('source')!='https://github.com/AzaOne/rtt3168ctl/blob/main/SPEC.md' or candidate.get('bank')!=1 or candidate.get('register')!=10 or candidate.get('mask')!=240 or candidate.get('preserve_mask')!=15:raise ValueError('Unexpected candidate definition')
                        modes=candidate['modes']
                        if {m['value'] for m in modes}!={0,32,64,96,128,160,224} or len(modes)!=7:raise ValueError('Unexpected candidate set')
                        blockers=candidate.get('blockers',[])
                        report['packaged_candidates']=len(modes)
                        report['candidates']=[{'name':m['name'],'value':m['value'],'register':10,'bank':1,'source':candidate['source'],'transport':candidate['transport'],'execution_allowed':False,'status':'BLOCKED','blockers':blockers+['No reviewed exact-device volatile RGB executor implemented']} for m in modes]
                        record('Load and validate packaged RGB candidate database','PASS')
                        # Candidate review is offline metadata only, not a hardware attempt.
                        for c in report['candidates']:
                            record('Candidate review: '+c['name']+' (0x%02X)' % c['value'],'BLOCKED')
                        record('Reviewed RGB-only command allowlist','HALTED','; '.join(blockers+['No reviewed exact-device volatile RGB executor implemented. No hardware commands sent.']))
                    status.setText('HALTED — '+report['issues'][-1]+' Log: '+str(log_path))
                except Exception as exc:
                    report['status']='halted'
                    issue='Logging / preflight failure: '+str(exc)
                    report['issues'].append(issue)
                    report['attempts'].append({'attempt':len(report['attempts'])+1,'timestamp':datetime.now(timezone.utc).isoformat(),'test':'Preflight / logging','result':'HALTED','command':None,'response':None,'issue':issue})
                    i=table.rowCount()
                    table.insertRow(i)
                    for col,value in enumerate((str(len(report['attempts'])),issue,'HALTED')):
                        table.setItem(i,col,QTableWidgetItem(value))
                    status.setText('HALTED — '+issue+' — no commands sent.')
                    QMessageBox.critical(dialog,'Strict scan halted',issue)
                export.setEnabled(True)
            def save():
                path,_=QFileDialog.getSaveFileName(dialog,'Export strict scan','Sakura-Strict-RGB-Scan.json','JSON report (*.json)')
                if path:
                    try:Path(path).write_text(json.dumps(report,indent=2),encoding='utf-8')
                    except OSError as exc:QMessageBox.critical(dialog,'Export failed',str(exc))
            start.clicked.connect(run)
            stop.clicked.connect(dialog.reject)
            export.clicked.connect(save)
            dialog.resize(760,440)
            dialog.exec()

        def smart_scan(self):
            if self.busy or self.compatibility:
                QMessageBox.information(self,'Smart Scan','Finish scanning and use native discovery mode first.')
                return
            if not self.probe_button.isEnabled():return
            self.smart_button.setEnabled(False)
            self.smart_results=queue.Queue()
            self.smart_timer=QTimer(self)
            self.smart_timer.timeout.connect(self.poll_smart_scan)
            self.smart_timer.start(250)
            self.status.setText('Matching hardware signatures — read-only…')
            def work():
                try:
                    report=keyboard_probe.collect()
                    matches=[]
                    database=json.loads((Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parent))/'protocol_database.json').read_text(encoding='utf-8'))
                    excluded={'1462'} | set(database.get('excluded_vendors',[]))
                    signatures={}
                    for entry in database['protocols']:
                        if entry.get('platform')!='Windows':continue
                        key=tuple(entry.get(k) for k in ('vid_pid','manufacturer','revision','interface','usage_page','usage','feature_length'))
                        if None not in key:signatures[key]=entry['name']
                    for row in report.get('collections',[]):
                        identifier=str(row.get('identifier','')).upper()
                        if identifier.split(':')[0] in excluded:continue
                        key=(identifier,row.get('manufacturer_string'),row.get('release_number'),
                             row.get('interface_number'),row.get('usage_page'),row.get('usage'),
                             row.get('capabilities',{}).get('FeatureReportByteLength'))
                        if key in signatures:matches.append(signatures[key])
                    self.smart_results.put((sorted(set(matches)),None))
                except Exception as exc:self.smart_results.put(([],str(exc)))
            threading.Thread(target=work,daemon=True).start()

        def poll_smart_scan(self):
            try:matches,error=self.smart_results.get_nowait()
            except queue.Empty:return
            self.smart_timer.stop()
            self.smart_button.setEnabled(True)
            if error:
                self.status.setText('Smart Scan failed.')
                QMessageBox.warning(self,'Smart Scan',error)
                return
            message='Matched hardware signatures: '+(', '.join(matches) if matches else 'none')
            message+='\n\nNo validated lighting commands are registered yet. No commands were sent. MSI is excluded from active probing.'
            self.status.setText('Smart Scan complete — read-only protocol matching.')
            QMessageBox.information(self,'Smart Scan',message)

        def start_keyboard_probe(self):
            if self.busy or self.compatibility:
                QMessageBox.information(self,'Keyboard diagnostics','Finish scanning and use native discovery mode first.')
                return
            path,_=QFileDialog.getSaveFileName(self,'Save keyboard and mouse diagnostics','Sakura-Keyboard-Diagnostics.json','JSON report (*.json)')
            if not path:return
            self.probe_button.setEnabled(False)
            self.status.setText('Collecting read-only keyboard and mouse metadata…')
            def work():
                try:
                    data=keyboard_probe.collect()
                    Path(path).write_text(json.dumps(data,indent=2),encoding='utf-8')
                    self.probe_results.put((True,path))
                except Exception as exc:self.probe_results.put((False,str(exc)))
            threading.Thread(target=work,daemon=True).start()

        def poll_keyboard_probe(self):
            try:ok,message=self.probe_results.get_nowait()
            except queue.Empty:return
            self.probe_button.setEnabled(True)
            self.status.setText('Keyboard diagnostics saved. Review before sharing.' if ok else 'Keyboard diagnostics failed.')
            if ok:QMessageBox.information(self,'Keyboard diagnostics','Report saved to '+message)
            else:QMessageBox.warning(self,'Keyboard diagnostics',message)

        def check_beta(self,manual):
            if self.update_running:return
            self.update_running=True
            self.update_button.setEnabled(False)
            def work():
                try:self.update_results.put((manual,beta_update.check(),None))
                except Exception as exc:self.update_results.put((manual,None,str(exc)))
            threading.Thread(target=work,daemon=True).start()

        def poll_beta(self):
            try:manual,result,error=self.update_results.get_nowait()
            except queue.Empty:return
            self.update_running=False
            self.update_button.setEnabled(True)
            if error:
                if manual:QMessageBox.information(self,'Beta updates',error)
                return
            if result is None:
                if manual:QMessageBox.information(self,'Beta updates','You are on the latest available engine beta.')
                return
            number,url=result
            if QMessageBox.question(self,'Engine beta update',f'Windows engine beta {number} is available. Open the official release to download it?')==QMessageBox.StandardButton.Yes:
                from PySide6.QtCore import QUrl
                from PySide6.QtGui import QDesktopServices
                QDesktopServices.openUrl(QUrl(url))

        def keepalive(self):
            failures=0
            while not self.keepalive_stop.wait(.25):
                if self.busy or self.compatibility:continue
                try:
                    self.engine.maintain()
                    failures=0
                except (OSError,ValueError) as exc:
                    failures+=1
                    if failures>=3:
                        self.keepalive_errors.put(str(exc))
                        return

        def closeEvent(self,event):
            self.keepalive_stop.set()
            if self.worker and self.worker.is_alive():
                self.worker.join()
            self.maintenance.join()
            self.engine.close()
            try:self.sdk.close()
            except Exception:pass
            event.accept()

        def update_brand(self,index):
            filename=('sakura.png','sakura-alt.png','sakura-transparent.png')[index]
            pix=QPixmap(str(assets/filename))
            if not pix.isNull():
                self.logo.setPixmap(pix.scaled(76,76,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
                self.setWindowIcon(QIcon(pix))
            else:
                self.logo.clear()
                self.setWindowIcon(QIcon())
        def refresh(self):
            if self.compatibility:
                self.sdk_connect()
                return
            if self.busy:return
            self.busy=True
            self.compat_button.setEnabled(False)
            self.scan_button.setEnabled(False)
            self.apply_button.setEnabled(False)
            self.dpi_button.setEnabled(False)
            self.dpi_edit.setEnabled(False)
            self.export_button.setEnabled(False)
            self.settings_button.setEnabled(False)
            self.table.clearSelection()
            self.status.setText('Discovering and initialising native lighting drivers…')
            self.zone_choice.setEnabled(False)
            self.zone_test.setEnabled(False)
            def work():
                try:
                    result=self.engine.initialise()
                    if result['status']=='ready' and self.restore_pending:
                        self.restore_pending=False
                        self.restore_hardware()
                    self.results.put(result)
                except Exception as e:self.results.put({'status':'failed','attempts':0,'error':type(e).__name__})
            self.worker=threading.Thread(target=work,daemon=True)
            self.worker.start()

        def poll(self):
            try:error=self.keepalive_errors.get_nowait()
            except queue.Empty:error=None
            if error and not self.compatibility:
                self.status.setText('Keyboard maintenance failed: '+error)
                self.offer_fallback('failed')
            try:result=self.results.get_nowait()
            except queue.Empty:return
            self.table.setRowCount(0)
            for i,d in enumerate(self.engine.devices):
                self.table.insertRow(i)
                for j,value in enumerate((d.name,d.kind,d.identifier,d.status)):
                    self.table.setItem(i,j,QTableWidgetItem(str(value)))
            self.busy=False
            self.scan_button.setEnabled(True)
            self.compat_button.setEnabled(True)
            self.export_button.setEnabled(True)
            self.settings_button.setEnabled(not self.compatibility and any(self.engine.writable(d) for d in self.engine.devices))
            self.selection()
            ram_count=sum(d.kind=='RAM RGB' for d in self.engine.devices)
            ram_ready=sum(d.kind=='RAM RGB' and self.engine.writable(d) for d in self.engine.devices)
            message=f"{len(self.engine.devices)} interfaces / modules found. Native status: {result['status']}."
            if ram_count:
                message+=f" RAM: {ram_ready}/{ram_count} controllers ready."
            visible=[note for note in self.engine.notes if not (note.startswith('RAM bus ') and (': probing ' in note or ' address ' in note))]
            if visible:message+=' '+' '.join(visible)
            if any(note.startswith('RAM bus ') for note in self.engine.notes):
                message+=' Full bus diagnostics are available in the support report.'
            self.status.setText(message)
            if platform.system()=='Windows' and result['status']!='ready':
                self.status.setText(message+' Windows discovery beta: native lighting is not supported for these devices yet. Save a support report. OpenRGB compatibility is optional.')
            elif result['status']!='ready':
                self.offer_fallback(result['status'])

        def offer_fallback(self, reason):
            if self.busy or self.compatibility:return
            box=QMessageBox(self)
            box.setWindowTitle('Hardware compatibility')
            box.setText('Use OpenRGB compatibility mode?' if reason=='manual' else 'Native lighting unavailable or failed.')
            box.setInformativeText('Native control will stop before connecting to a local OpenRGB SDK server. Start the server only after native control has stopped. Close other RGB controllers first.')
            switch=box.addButton('Switch to OpenRGB SDK',QMessageBox.ButtonRole.AcceptRole)
            retry=box.addButton('Retry native engine',QMessageBox.ButtonRole.ActionRole)
            box.addButton('Not now',QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton()==retry:
                QTimer.singleShot(0,self.refresh)
            elif box.clickedButton()==switch:
                self.compatibility=True
                self.settings_button.setEnabled(False)
                self.dpi_button.setEnabled(False)
                self.dpi_edit.setEnabled(False)
                self.keepalive_stop.set()
                self.maintenance.join()
                self.engine.close()
                self.table.clearSelection()
                self.scan_button.setEnabled(False)
                self.compat_button.setEnabled(False)
                self.apply_button.setEnabled(False)
                self.zone_choice.setEnabled(False)
                self.zone_test.setEnabled(False)
                self.table.setRowCount(0)
                self.status.setText('Native stopped. Connecting to local OpenRGB SDK…')
                self.sdk_connect()

        def sdk_connect(self):
            try:
                devices=self.sdk.connect()
                self.zones={}
            except Exception as exc:
                self.status.setText('Native control stopped. SDK connection failed: '+str(exc))
                QMessageBox.information(self,'OpenRGB SDK','Start OpenRGB and enable its local SDK server on port 6742, then use Reconnect SDK. To return to native mode, close OpenRGB and restart Sakura.')
            else:
                self.table.setRowCount(0)
                for i,d in enumerate(devices):
                    self.table.insertRow(i)
                    for j,value in enumerate((d.name,'OpenRGB SDK',d.identifier,f'{d.led_count} LEDs — direct' if d.direct else 'Direct mode unavailable')):
                        self.table.setItem(i,j,QTableWidgetItem(str(value)))
                self.status.setText(f'Compatibility mode: {len(devices)} devices. Native writes stopped.')
            self.scan_button.setText('Reconnect SDK')
            self.scan_button.setEnabled(True)
            self.selection()

        def sdk_selected(self):
            row=self.table.currentRow()
            if not self.table.selectedItems() or not 0<=row<len(self.sdk.devices):return None
            return self.sdk.devices[row]

        def selected(self):
            row=self.table.currentRow()
            if self.busy or not self.table.selectedItems() or not 0<=row<len(self.engine.devices):
                return None
            return self.engine.devices[row]

        def selection(self):
            d=self.selected() if not self.compatibility else None
            self.dpi_button.setEnabled(d is not None and self.engine.harpoon_path(d) is not None)
            self.dpi_edit.setEnabled(self.dpi_button.isEnabled())
            if self.compatibility:
                d=self.sdk_selected()
                enabled=d is not None and d.direct and d.led_count>0
                self.apply_button.setEnabled(enabled)
                self.zone_choice.clear()
                self.zone_choice.addItems(['All LEDs']+[f'LED {i}' for i in range(1,(d.led_count if enabled else 0)+1)])
                self.zone_choice.setEnabled(enabled)
                self.zone_test.setText('Test LEDs')
                self.zone_test.setEnabled(enabled)
                return
            d=self.selected()
            enabled=not self.compatibility and d is not None and self.engine.writable(d)
            self.apply_button.setEnabled(enabled)
            self.apply_button.setText('Set brightness' if enabled and self.engine.g413_path(d) is not None else 'Set colour')
            ram=enabled and d.kind=='RAM RGB'
            multi=enabled and (ram or self.engine.keyboard_path(d) is not None)
            self.zone_choice.setItemText(0,'All LEDs' if ram else 'All zones')
            for i in range(1,11):self.zone_choice.setItemText(i,f'LED {i}' if ram else f'Zone {i}')
            self.zone_choice.setCurrentIndex(0)
            self.zone_choice.setEnabled(multi)
            self.zone_test.setEnabled(multi)
            self.zone_test.setText('Test 10 LEDs' if ram else 'Test 10 zones')

        def read_dpi(self):
            d=self.selected()
            if self.compatibility or d is None or self.engine.harpoon_path(d) is None:return
            try:
                current,stages=self.engine.harpoon_dpi_read(d)
                lines=[f'Onboard selected stage: {current}']
                lines.extend(f"Stage {v['stage']}: {v['x']} x {v['y']} DPI" + ('' if v['enabled'] else ' (disabled)') for v in stages)
                QMessageBox.information(self,'Harpoon DPI — onboard settings','\n'.join(lines))
            except (OSError,ValueError) as exc:
                self.engine.notes.append('Harpoon DPI probe failed: '+str(exc))
                QMessageBox.warning(self,'DPI probe',str(exc))

        def edit_dpi(self):
            d=self.selected()
            if self.compatibility or d is None or self.engine.harpoon_path(d) is None:return
            path=Path(os.environ.get('XDG_CONFIG_HOME',str(Path.home()/'.config')))/'sakura-rgb'/'harpoon-dpi.json'
            try:
                profiles=json.loads(path.read_text()) if path.exists() else {}
                if not isinstance(profiles,dict):raise ValueError('Invalid profile file')
                values=self.engine.harpoon_dpi_runtime(d)
            except (OSError,ValueError,TypeError) as exc:
                QMessageBox.warning(self,'DPI editor',str(exc))
                return
            dialog=QDialog(self)
            dialog.setWindowTitle('Sakura — Harpoon DPI Studio')
            dialog.resize(680,470)
            layout=QVBoxLayout(dialog)
            title=QLabel('HARPOON / DPI')
            title.setStyleSheet('font-size:24px;font-weight:bold;color:#f478d7;')
            layout.addWidget(title)
            active=QLabel('Active stage: reading…')
            layout.addWidget(active)
            grid=QGridLayout()
            for i,label in enumerate(('Stage','Horizontal DPI','Vertical DPI','Link axes','')):
                grid.addWidget(QLabel(label),0,i)
            axes=[]
            stage_labels=[]
            baseline=list(values)
            status=QLabel('Changes are volatile until saved as a local preset.')
            status.setWordWrap(True)
            def read_stage():
                try:
                    stage=self.engine.harpoon_dpi_query(d,2,1,timeout=.12,quiet=True)[4]
                    active.setText(f'Active stage: {stage}')
                    for i,label in enumerate(stage_labels):
                        label.setStyleSheet('color:#f478d7;font-weight:bold;' if i==stage else '')
                except (OSError,ValueError,StopIteration):
                    active.setText('Active stage: unavailable')
            def apply_one(i):
                sx,sy,link=axes[i]
                try:
                    pair=(sx.value(),sy.value())
                    self.engine.harpoon_dpi_write(d,i,*pair)
                    baseline[i]=pair
                    status.setText(f'Stage {i}: {pair[0]} × {pair[1]} DPI — verified.')
                    return True
                except (OSError,ValueError) as exc:
                    status.setText(f'Stage {i}: {exc}')
                    return False
            for i,(x,y) in enumerate(values):
                label=QLabel(f'Stage {i}')
                stage_labels.append(label)
                sx,sy=QSpinBox(),QSpinBox()
                for spin,v in ((sx,x),(sy,y)):
                    spin.setRange(100,6000)
                    spin.setSingleStep(100)
                    spin.setValue(v)
                link=QCheckBox()
                link.setChecked(x==y)
                sy.setEnabled(not link.isChecked())
                sx.valueChanged.connect(lambda v,sy=sy,link=link:sy.setValue(v) if link.isChecked() else None)
                def linked(on,sx=sx,sy=sy):
                    sy.setEnabled(not on)
                    if on:sy.setValue(sx.value())
                link.toggled.connect(linked)
                axes.append((sx,sy,link))
                apply=QPushButton('Apply')
                apply.clicked.connect(lambda checked=False,i=i:apply_one(i))
                for j,w in enumerate((label,sx,sy,link,apply)):grid.addWidget(w,i+1,j)
            layout.addLayout(grid)
            def apply_all():
                count=0
                for i,(sx,sy,_) in enumerate(axes):
                    if (sx.value(),sy.value())!=baseline[i]:
                        if not apply_one(i):
                            status.setText(f'{count} changed stages verified before failure. '+status.text())
                            return
                        count+=1
                status.setText(f'{count} changed stages applied and verified.')
            def fill(vals):
                if not isinstance(vals,list) or len(vals)!=6 or any(not isinstance(v,(list,tuple)) or len(v)!=2 or any(type(n) is not int or not 100<=n<=6000 for n in v) for v in vals):raise ValueError('Invalid DPI profile')
                for (sx,sy,link),(x,y) in zip(axes,vals):
                    link.setChecked(False)
                    sx.setValue(x)
                    sy.setValue(y)
                    link.setChecked(x==y)
            def refresh_values():
                try:
                    vals=self.engine.harpoon_dpi_runtime(d)
                    fill(vals)
                    baseline[:]=vals
                    status.setText('Hardware values refreshed.')
                except (OSError,ValueError) as exc:status.setText(str(exc))
            controls=QHBoxLayout()
            for label,callback in [('Apply changed stages',apply_all),('Read hardware',refresh_values)]:
                button=QPushButton(label)
                button.clicked.connect(callback)
                controls.addWidget(button)
            layout.addLayout(controls)
            presetrow=QHBoxLayout()
            presets=QComboBox()
            presets.addItems(sorted(profiles))
            name=QLineEdit()
            name.setPlaceholderText('New profile name')
            def load():
                try:
                    fill(profiles[presets.currentText()])
                    status.setText('Preset loaded into editor. Apply to change hardware.')
                except (KeyError,ValueError) as exc:status.setText(str(exc))
            def save():
                key=name.text().strip()
                if not key:
                    status.setText('Enter a profile name.')
                    return
                if key in profiles and QMessageBox.question(dialog,'Replace profile',f'Replace {key}?')!=QMessageBox.StandardButton.Yes:return
                try:
                    updated=dict(profiles)
                    updated[key]=[[sx.value(),sy.value()] for sx,sy,_ in axes]
                    path.parent.mkdir(parents=True,exist_ok=True)
                    tmp=path.with_suffix('.tmp')
                    tmp.write_text(json.dumps(updated,indent=2))
                    tmp.replace(path)
                    profiles.update(updated)
                    presets.clear()
                    presets.addItems(sorted(profiles))
                    presets.setCurrentText(key)
                    status.setText('Editor values saved as a local profile.')
                except OSError as exc:status.setText(str(exc))
            for w in (presets,):
                presetrow.addWidget(w)
            load_button=QPushButton('Load')
            load_button.clicked.connect(load)
            presetrow.addWidget(load_button)
            presetrow.addWidget(name)
            save_button=QPushButton('Save profile')
            save_button.clicked.connect(save)
            presetrow.addWidget(save_button)
            layout.addLayout(presetrow)
            layout.addWidget(status)
            close=QPushButton('Close')
            close.clicked.connect(dialog.accept)
            layout.addWidget(close)
            timer=QTimer(dialog)
            timer.timeout.connect(read_stage)
            timer.start(1000)
            read_stage()
            dialog.exec()
            timer.stop()

        def hardware_key(self,d):
            if not self.engine.writable(d):return None
            if d.kind=='RAM RGB':return 'ram:'+d.identifier
            if d.kind=='Linux LED':return 'led:'+d.identifier
            if d.identifier not in ('046D:C33A','1B1C:1BFE','1B1C:1B3C') or d.interface!=1:return None
            try:
                node=(Path('/sys/class/hidraw')/Path(d.path).name/'device').resolve(strict=True)
                fields=dict(line.split('=',1) for line in (node/'uevent').read_text().splitlines() if '=' in line)
                serial=fields.get('HID_UNIQ','').strip()
                if not serial:
                    usb=next(p for p in node.parents if (p/'idVendor').is_file() and (p/'idProduct').is_file())
                    serial=(usb/'serial').read_text().strip() if (usb/'serial').is_file() else ''
                return 'usb:'+d.identifier+':'+serial if serial else None
            except (OSError,ValueError,StopIteration):return None

        def remember_light(self,d,kind,value):
            key=self.hardware_key(d)
            if key:self.saved_lighting[key]={'kind':kind,'value':value}

        def save_hardware(self):
            if self.busy or self.compatibility:return
            if not self.saved_lighting:
                QMessageBox.information(self,'Hardware settings','Set lighting on your devices before saving.')
                return
            self.busy=True
            try:
                snapshot={'version':1,'lighting':dict(self.saved_lighting),'dpi':{}}
                for d in self.engine.devices:
                    if self.engine.harpoon_path(d) is None:continue
                    key=self.hardware_key(d)
                    if key:
                        vals=self.engine.harpoon_dpi_runtime(d)
                        snapshot['dpi'][key]=vals
                self.settings_path.parent.mkdir(parents=True,exist_ok=True)
                tmp=self.settings_path.with_suffix('.tmp')
                tmp.write_text(json.dumps(snapshot,indent=2),encoding='utf-8')
                tmp.replace(self.settings_path)
                self.status.setText(f'Saved {len(snapshot["lighting"])} lighting devices and {len(snapshot["dpi"])} DPI configurations. Restart to test.')
            except (OSError,ValueError,TypeError) as exc:
                QMessageBox.warning(self,'Hardware settings',str(exc))
            finally:self.busy=False

        def restore_hardware(self):
            if not self.settings_path.exists():return
            try:
                data=json.loads(self.settings_path.read_text(encoding='utf-8'))
                if not isinstance(data,dict) or data.get('version')!=1 or not isinstance(data.get('lighting'),dict) or not isinstance(data.get('dpi'),dict):
                    raise ValueError('Invalid hardware snapshot')
            except (OSError,ValueError,TypeError) as exc:
                self.engine.notes.append('Saved hardware settings unavailable: '+str(exc))
                return
            devices={}
            for d in self.engine.devices:
                key=self.hardware_key(d)
                if key:devices.setdefault(key,[]).append(d)
            restored=0
            for key,entry in data['dpi'].items():
                matches=devices.get(key,[])
                if len(matches)!=1:continue
                d=matches[0]
                try:
                    if self.engine.harpoon_path(d) is None or not isinstance(entry,list) or len(entry)!=6 or any(not isinstance(pair,list) or len(pair)!=2 or any(type(v) is not int or not 100<=v<=6000 for v in pair) for pair in entry):
                        raise ValueError('Invalid DPI snapshot')
                    current=self.engine.harpoon_dpi_runtime(d)
                    for i,pair in enumerate(entry):
                        if tuple(pair)!=tuple(current[i]):self.engine.harpoon_dpi_write(d,i,*pair)
                    self.engine.notes.append('Saved Harpoon DPI values restored.')
                except (OSError,ValueError,TypeError) as exc:self.engine.notes.append('DPI restoration failed: '+str(exc))
            for key,entry in data['lighting'].items():
                matches=devices.get(key,[])
                if len(matches)!=1:
                    self.engine.notes.append('Saved lighting device unavailable or ambiguous.')
                    continue
                d=matches[0]
                try:
                    kind,value=entry['kind'],entry['value']
                    if kind=='zones' and (d.kind=='RAM RGB' or self.engine.keyboard_path(d) is not None):
                        self.apply_zones(d,value)
                    elif kind=='brightness' and self.engine.g413_path(d) is not None:
                        self.engine.g413_brightness(d,value)
                        self.remember_light(d,kind,value)
                    elif kind=='rgb' and (self.engine.harpoon_path(d) is not None or d.kind=='Linux LED'):
                        self.engine.set_color_retry(d,tuple(value))
                        self.remember_light(d,kind,value)
                        if self.engine.harpoon_path(d) is not None:
                            with self.engine.lock:
                                identity=self.engine.mouse_identity(d)
                                if identity in self.engine.mouse_frames:
                                    self.engine.mouse_restore.add(identity)
                                    self.engine.mouse_restore_attempts.pop(identity,None)
                                    self.engine.resume_at=time.monotonic()+1.0
                                    self.engine.notes.append('Saved Harpoon RGB: scheduled delayed restoration')
                    else:raise ValueError('Snapshot driver mismatch')
                    restored+=1
                    self.engine.notes.append(f'Saved lighting report sent: {d.name} ({d.identifier}) — {kind}')
                except (OSError,ValueError,TypeError,KeyError) as exc:self.engine.notes.append('Lighting restoration failed: '+str(exc))
            self.engine.notes.append(f'Saved hardware lighting restored: {restored}/{len(data["lighting"])} devices.')

        def zone_key(self,d):
            return (d.kind,d.identifier,d.path)

        def apply_zones(self,d,zones):
            if d.kind=='RAM RGB':
                self.engine.ram_zones(d,zones)
            else:
                self.engine.keyboard_zones(d,zones)
            self.zones[self.zone_key(d)]=list(zones)
            self.remember_light(d,'zones',list(zones))

        def test_zones(self):
            if self.compatibility:
                d=self.sdk_selected()
                if d is None or not d.direct:return
                palette=[(255,0,0),(0,255,0),(0,0,255),(255,255,0),(255,0,255),(0,255,255)]
                colors=[palette[i%len(palette)] for i in range(d.led_count)]
                try:
                    self.sdk.set_colors(d,colors)
                    self.zones[('SDK',d.identifier)]=colors
                    self.status.setText('SDK LED test applied.')
                except Exception as exc:QMessageBox.warning(self,'SDK lighting',str(exc))
                return
            d=self.selected()
            if self.compatibility or d is None or not self.engine.writable(d) or (d.kind!='RAM RGB' and self.engine.keyboard_path(d) is None):return
            zones=[(255,0,0),(0,255,0),(0,0,255),(255,255,0),(255,0,255),(0,255,255),(255,80,0),(80,0,255),(255,255,255),(0,0,0)]
            try:
                self.apply_zones(d,zones)
                self.status.setText('Ten-light test: red, green, blue, yellow, magenta, cyan, orange, violet, white, off. Check physical order.')
            except (OSError,ValueError) as exc:QMessageBox.warning(self,'Zone test',str(exc))

        def choose(self):
            if self.compatibility:
                d=self.sdk_selected()
                if d is None or not d.direct:return
                color=QColorDialog.getColor(self.color,self,'Choose lighting colour')
                if not color.isValid():return
                rgb=(color.red(),color.green(),color.blue())
                colors=list(self.zones.get(('SDK',d.identifier),[(0,0,0)]*d.led_count))
                if len(colors)!=d.led_count:colors=[(0,0,0)]*d.led_count
                index=self.zone_choice.currentIndex()
                if index>0:colors[index-1]=rgb
                else:colors=[rgb]*d.led_count
                try:
                    self.sdk.set_colors(d,colors)
                    self.zones[('SDK',d.identifier)]=colors
                    self.status.setText('SDK colour applied.')
                except Exception as exc:QMessageBox.warning(self,'SDK lighting',str(exc))
                return
            d=self.selected()
            if self.compatibility or d is None or not self.engine.writable(d):return
            if self.engine.g413_path(d) is not None:
                level,ok=QInputDialog.getInt(self,'G413 red backlight','Brightness (%)',100,0,100,1)
                if ok:
                    try:
                        self.engine.g413_brightness(d,round(level*255/100))
                        self.remember_light(d,'brightness',round(level*255/100))
                        self.status.setText(f'G413 brightness set to {level}%.')
                    except (OSError,ValueError) as exc:QMessageBox.warning(self,'G413 lighting',str(exc))
                return
            color=QColorDialog.getColor(self.color,self,'Choose lighting colour')
            if not color.isValid():return
            try:
                rgb=(color.red(),color.green(),color.blue())
                if d.kind=='RAM RGB' or self.engine.keyboard_path(d) is not None:
                    zones=list(self.zones.get(self.zone_key(d),[(0,0,0)]*10))
                    index=self.zone_choice.currentIndex()
                    if index:zones[index-1]=rgb
                    else:zones=[rgb]*10
                    self.apply_zones(d,zones)
                else:
                    self.engine.set_color_retry(d,rgb)
                    self.remember_light(d,'rgb',rgb)
                self.color=color
                self.status.setText('Colour applied.')
            except OSError as e:
                self.status.setText('Native colour write failed: '+str(e))
                self.offer_fallback('failed')
            except ValueError as e:QMessageBox.warning(self,'Lighting',str(e))

        def save(self):
            if self.busy:return
            path,_=QFileDialog.getSaveFileName(self,'Save support report','Sakura-RGB-report.json','JSON report (*.json)')
            if path:
                try:
                    Path(path).write_text(self.engine.report(),encoding='utf-8')
                    self.status.setText('Report saved. Review it before sharing.')
                except OSError as e:QMessageBox.warning(self,'Report',str(e))

    app=QApplication(sys.argv)
    if (assets/'sakura.png').is_file():
        app.setWindowIcon(QIcon(str(assets/'sakura.png')))
    window=Window()
    window.show()
    sys.exit(app.exec())

if __name__=='__main__':
    main()
