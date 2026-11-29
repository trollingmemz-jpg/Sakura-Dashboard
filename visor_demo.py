"""Read-only beta demonstration. No keyboard listener or RGB writes."""
import json,time,sys
from pathlib import Path
from PySide6.QtWidgets import QApplication,QWidget,QVBoxLayout,QLabel,QProgressBar
from PySide6.QtCore import QTimer,Qt
from PySide6.QtGui import QPainter,QColor,QFont
ROOT=Path.home()/'.config/sakura-lighting'
def read(name):
    try:return json.loads((ROOT/name).read_text())
    except (OSError,ValueError):return {}
ROWS=[
    ('Esc F1 F2 F3 F4 F5 F6 F7 F8 F9 F10 F11 F12 Prt Scr Pause'.split(),[1]*16),
    ('` 1 2 3 4 5 6 7 8 9 0 - = Backspace Ins Home PgUp Num / * -'.split(),[1]*13+[2]+[1]*7),
    ('Tab Q W E R T Y U I O P [ ] Enter Del End PgDn 7 8 9 +'.split(),[1.5]+[1]*12+[1.5]+[1]*7),
    ('Caps A S D F G H J K L ; \' # Enter 4 5 6 +'.split(),[1.75]+[1]*12+[1.25]+[1]*4),
    ('Shift \\ Z X C V B N M , . / Shift ↑ 1 2 3 Enter'.split(),[1.25]+[1]*11+[2.75]+[1]*5),
    ('Ctrl Win Alt Space Alt Fn Menu Ctrl ← ↓ → 0 . Enter'.split(),[1.3,1.3,1.3,6.2,1.3,1,1,1.3,1,1,1,2,1,1])
]
KEYS={**dict(zip(range(2,12),'1234567890')),**dict(zip(range(16,26),'QWERTYUIOP')),**dict(zip(range(30,39),'ASDFGHJKL')),**dict(zip(range(44,51),'ZXCVBNM')),1:'Esc',14:'Backspace',15:'Tab',28:'Enter',29:'Ctrl',42:'Shift',54:'Shift',57:'Space',103:'↑',105:'←',106:'→',108:'↓'}
class Keyboard(QWidget):
    def __init__(self):
        super().__init__();self.zone=None;self.phase='idle';self.setMinimumHeight(230)
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);p.fillRect(self.rect(),QColor('#17171c'))
        w=(self.width()-24)/23;h=(self.height()-48)/6
        p.setFont(QFont('Sans Serif',max(7,int(w*.22))))
        for row,(names,widths) in enumerate(ROWS):
            x=12;y=12+row*h
            for name,units in zip(names,widths):
                z=min(9,int((x-12+units*w/2)/(self.width()-24)*10))
                c=('#83d9b1' if self.phase=='hit' else '#ef7777' if self.phase=='miss' else '#f2edf5') if z==self.zone else '#33333d'
                p.setBrush(QColor(c));p.setPen(Qt.PenStyle.NoPen);p.drawRoundedRect(int(x),int(y),int(units*w-3),int(h-3),4,4)
                p.setPen(QColor('#17171c' if z==self.zone else '#dddde5'));p.drawText(int(x),int(y),int(units*w-3),int(h-3),Qt.AlignmentFlag.AlignCenter,name);x+=units*w
        for i in range(10):
            p.setPen(QColor('#e8a7d1' if i==self.zone else '#888895'));p.drawText(int(12+i*(self.width()-24)/10),self.height()-22,int((self.width()-24)/10),20,Qt.AlignmentFlag.AlignCenter,str(i+1))
class Demo(QWidget):
    def __init__(self):
        super().__init__();self.setWindowTitle('Sakura | Visor Challenge — beta demo');self.resize(1100,400)
        self.setStyleSheet('QWidget{background:#17171c;color:#eeeef5;} QLabel{font-size:18px;}')
        l=QVBoxLayout(self);self.title=QLabel('VISOR CHALLENGE  /  K55 CORE');l.addWidget(self.title);self.board=Keyboard();l.addWidget(self.board);self.status=QLabel();l.addWidget(self.status);self.progress=QProgressBar();self.progress.setRange(0,10);l.addWidget(self.progress);self.note=QLabel();l.addWidget(self.note);self.timer=QTimer(self);self.timer.timeout.connect(self.refresh);self.timer.start(80);self.refresh()
    def refresh(self):
        req=read('visor-calibration-request.json');ack=read('visor-calibration-status.json');data=read('visualiser-status.json');g=data.get('challenge',{}) if time.time()-data.get('heartbeat',0)<3 else {}
        if req.get('expires',0)>time.time():
            z=req.get('zone',0);ready=ack.get('token')==req.get('token') and ack.get('zone')==z and not ack.get('error')
            self.board.zone=z if ready else None;self.board.phase='playing';self.progress.show();self.progress.setValue(z);self.status.setText(f'CALIBRATION  |  Zone {z+1}/10');self.note.setText(ack.get('error','Press keys in the lit zone' if ready else 'Waiting for lighting acknowledgement'))
        else:
            self.progress.hide();self.board.zone=g.get('demo_zone');self.board.phase=g.get('phase','idle');k=g.get('demo_key');self.status.setText(f"Score: {g.get('score',0)}    |    Last hit: {KEYS.get(k,str(k)) if k is not None else '—'}    |    Zone: {self.board.zone+1 if self.board.zone is not None else '—'}");self.note.setText(g.get('note','Waiting for Visor Challenge'))
        self.board.update()
if __name__=='__main__':
    app=QApplication(sys.argv);w=Demo();w.show();sys.exit(app.exec())
