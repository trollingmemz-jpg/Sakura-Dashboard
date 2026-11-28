import sys
import threading
import queue
import shutil
import subprocess
from pathlib import Path
from engine import Engine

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
        QAbstractItemView, QColorDialog, QFileDialog, QMessageBox, QComboBox)

    assets=Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parent))/'assets'
    class Window(QWidget):
        def __init__(self):
            super().__init__()
            self.engine=Engine()
            self.results=queue.Queue()
            self.busy=False
            self.compatibility=False
            self.keepalive_stop=threading.Event()
            self.keepalive_errors=queue.Queue()
            self.zones={}
            self.worker=None
            self.maintenance=threading.Thread(target=self.keepalive,daemon=True)
            self.maintenance.start()
            self.color=QColor('#f478d7')
            self.setWindowTitle('Sakura RGB Engine 0.7.4')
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
            row.addWidget(self.apply_button)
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
            if self.busy or self.compatibility:return
            self.busy=True
            self.scan_button.setEnabled(False)
            self.apply_button.setEnabled(False)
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
            box=QMessageBox(self)
            box.setWindowTitle('Hardware compatibility')
            box.setText('No verified native lighting driver is available.' if reason=='unsupported' else 'Native lighting initialisation or colour control failed.')
            box.setInformativeText('Would you like to open OpenRGB compatibility mode? Native control will stop in this window.')
            switch=box.addButton('Switch to OpenRGB',QMessageBox.ButtonRole.AcceptRole)
            retry=box.addButton('Retry native engine',QMessageBox.ButtonRole.ActionRole)
            box.addButton('Not now',QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton()==retry:
                QTimer.singleShot(0,self.refresh)
            elif box.clickedButton()==switch:
                executable=shutil.which('openrgb') or shutil.which('OpenRGB.exe')
                if not executable:
                    QMessageBox.information(self,'OpenRGB unavailable','OpenRGB is not installed or is not on the application search path. Native control has not been switched.')
                    return
                self.compatibility=True
                self.engine.close()
                try:
                    subprocess.Popen([executable],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                except OSError as exc:
                    self.compatibility=False
                    QMessageBox.warning(self,'OpenRGB could not start',str(exc))
                    return
                self.compatibility=True
                self.scan_button.setEnabled(False)
                self.apply_button.setEnabled(False)
                self.zone_choice.setEnabled(False)
                self.zone_test.setEnabled(False)
                self.status.setText('OpenRGB launched. Native writes disabled in this window. Close OpenRGB before restarting native control.')


        def selected(self):
            row=self.table.currentRow()
            if self.busy or not self.table.selectedItems() or not 0<=row<len(self.engine.devices):
                return None
            return self.engine.devices[row]

        def selection(self):
            d=self.selected()
            enabled=not self.compatibility and d is not None and self.engine.writable(d)
            self.apply_button.setEnabled(enabled)
            ram=enabled and d.kind=='RAM RGB'
            multi=enabled and (ram or self.engine.keyboard_path(d) is not None)
            self.zone_choice.setItemText(0,'All LEDs' if ram else 'All zones')
            for i in range(1,11):self.zone_choice.setItemText(i,f'LED {i}' if ram else f'Zone {i}')
            self.zone_choice.setCurrentIndex(0)
            self.zone_choice.setEnabled(multi)
            self.zone_test.setEnabled(multi)
            self.zone_test.setText('Test 10 LEDs' if ram else 'Test 10 zones')

        def zone_key(self,d):
            return (d.kind,d.identifier,d.path)

        def apply_zones(self,d,zones):
            if d.kind=='RAM RGB':
                self.engine.ram_zones(d,zones)
            else:
                self.engine.keyboard_zones(d,zones)
            self.zones[self.zone_key(d)]=list(zones)

        def test_zones(self):
            d=self.selected()
            if self.compatibility or d is None or not self.engine.writable(d) or (d.kind!='RAM RGB' and self.engine.keyboard_path(d) is None):return
            zones=[(255,0,0),(0,255,0),(0,0,255),(255,255,0),(255,0,255),(0,255,255),(255,80,0),(80,0,255),(255,255,255),(0,0,0)]
            try:
                self.apply_zones(d,zones)
                self.status.setText('Ten-light test: red, green, blue, yellow, magenta, cyan, orange, violet, white, off. Check physical order.')
            except (OSError,ValueError) as exc:QMessageBox.warning(self,'Zone test',str(exc))

        def choose(self):
            d=self.selected()
            if self.compatibility or d is None or not self.engine.writable(d):return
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
