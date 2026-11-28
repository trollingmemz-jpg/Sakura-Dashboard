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
            self.color=QColor('#f478d7')
            self.setWindowTitle('Sakura RGB Engine 0.3')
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
            self.status.setText('Scanning hardware without sending device commands…')
            def work():
                try:self.results.put(self.engine.initialise())
                except Exception as e:self.results.put({'status':'failed','attempts':0,'error':type(e).__name__})
            threading.Thread(target=work,daemon=True).start()

        def poll(self):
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
            self.status.setText(f"{len(self.engine.devices)} interfaces / modules found. Native status: {result['status']}. "+' '.join(self.engine.notes))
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
                try:
                    subprocess.Popen([executable],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                except OSError as exc:
                    QMessageBox.warning(self,'OpenRGB could not start',str(exc))
                    return
                self.compatibility=True
                self.scan_button.setEnabled(False)
                self.apply_button.setEnabled(False)
                self.status.setText('OpenRGB launched. Native writes disabled in this window. Close OpenRGB before restarting native control.')


        def selected(self):
            row=self.table.currentRow()
            if self.busy or not self.table.selectedItems() or not 0<=row<len(self.engine.devices):
                return None
            return self.engine.devices[row]

        def selection(self):
            d=self.selected()
            self.apply_button.setEnabled(not self.compatibility and d is not None and self.engine.writable(d))

        def choose(self):
            d=self.selected()
            if self.compatibility or d is None or not self.engine.writable(d):return
            color=QColorDialog.getColor(self.color,self,'Choose lighting colour')
            if not color.isValid():return
            try:
                self.engine.set_color_retry(d,(color.red(),color.green(),color.blue()))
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
