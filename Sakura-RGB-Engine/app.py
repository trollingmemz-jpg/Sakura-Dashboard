import sys
import json
import os
import threading
import queue
import shutil
import subprocess
from pathlib import Path
from engine import Engine
from compatibility import CompatibilityBackend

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
        QAbstractItemView, QColorDialog, QFileDialog, QMessageBox, QComboBox, QInputDialog)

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
            self.worker=None
            self.maintenance=threading.Thread(target=self.keepalive,daemon=True)
            self.maintenance.start()
            self.color=QColor('#f478d7')
            self.setWindowTitle('Sakura RGB Engine 0.8.2')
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
            self.table.clearSelection()
            self.status.setText('Discovering and initialising native lighting drivers…')
            self.zone_choice.setEnabled(False)
            self.zone_test.setEnabled(False)
            def work():
                try:self.results.put(self.engine.initialise())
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
            if result['status']!='ready':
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
                action,ok=QInputDialog.getItem(self,'Harpoon DPI profiles','Action',['Edit one stage','Save current DPI profile','Apply saved DPI profile'],0,False)
                if not ok:return
                if action=='Edit one stage':
                    values=self.engine.harpoon_dpi_runtime(d)
                    stage,ok=QInputDialog.getItem(self,'Edit DPI','Stage',[f'{i}: {x} x {y}' for i,(x,y) in enumerate(values)],0,False)
                    if not ok:return
                    i=int(stage.split(':')[0])
                    x,ok=QInputDialog.getInt(self,'Edit DPI','X DPI',values[i][0],100,6000,100)
                    if not ok:return
                    y,ok=QInputDialog.getInt(self,'Edit DPI','Y DPI',x,100,6000,100)
                    if not ok:return
                    self.engine.harpoon_dpi_write(d,i,x,y)
                    self.status.setText(f'Stage {i}: {x} x {y} DPI — readback verified.')
                elif action=='Save current DPI profile':
                    name,ok=QInputDialog.getText(self,'Save DPI profile','Profile name')
                    if not ok or not name.strip():return
                    name=name.strip()
                    if name in profiles and QMessageBox.question(self,'Replace profile',f'Replace {name}?')!=QMessageBox.StandardButton.Yes:return
                    profiles[name]=self.engine.harpoon_dpi_runtime(d)
                    path.parent.mkdir(parents=True,exist_ok=True)
                    tmp=path.with_suffix('.tmp')
                    tmp.write_text(json.dumps(profiles,indent=2))
                    tmp.replace(path)
                    self.status.setText('DPI profile saved locally.')
                else:
                    if not profiles:
                        QMessageBox.information(self,'DPI profiles','No saved profiles.')
                        return
                    name,ok=QInputDialog.getItem(self,'Apply DPI profile','Profile',sorted(profiles),0,False)
                    if not ok:return
                    values=profiles[name]
                    if not isinstance(values,list) or len(values)!=6 or any(not isinstance(v,list) or len(v)!=2 or any(type(n) is not int or not 100<=n<=6000 for n in v) for v in values):raise ValueError('Invalid DPI profile')
                    if QMessageBox.question(self,'Apply profile',f'Apply all six volatile DPI stages from {name}?')!=QMessageBox.StandardButton.Yes:return
                    completed=0
                    try:
                        for i,(x,y) in enumerate(values):
                            self.engine.harpoon_dpi_write(d,i,x,y)
                            completed+=1
                    except (OSError,ValueError) as exc:
                        raise OSError(f'{completed}/6 stages verified; remaining stages not attempted: {exc}') from exc
                    self.status.setText(f'DPI profile {name} applied — six stages verified.')
            except (OSError,ValueError,TypeError) as exc:
                self.engine.notes.append('DPI profile operation failed: '+str(exc))
                QMessageBox.warning(self,'DPI profiles',str(exc))

        def zone_key(self,d):
            return (d.kind,d.identifier,d.path)

        def apply_zones(self,d,zones):
            if d.kind=='RAM RGB':
                self.engine.ram_zones(d,zones)
            else:
                self.engine.keyboard_zones(d,zones)
            self.zones[self.zone_key(d)]=list(zones)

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
                else:self.engine.set_color_retry(d,rgb)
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
