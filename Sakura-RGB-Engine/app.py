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
