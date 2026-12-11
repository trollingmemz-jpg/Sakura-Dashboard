"""Scratch-like Sakura RGB effect authoring UI."""
import json, math, time
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QMimeData, Signal
from PySide6.QtGui import QColor, QPainter, QBrush, QDrag
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QScrollArea,QWidget,QFrame,QSpinBox,QDoubleSpinBox,QColorDialog,QLineEdit,QCheckBox

ROOT=Path.home()/".config/sakura-lighting"
TARGET=ROOT/"effect-maker.json"
GROUPS={
 "trigger":[("When music starts","trigger_start"),("On bass hit","trigger_bass"),("Every beat","trigger_beat")],
 "motion":[("Pulse","pulse"),("Ripple","ripple"),("Wave","wave")],
 "colour":[("Set colour","colour"),("Random colour","random_colour"),("Album colour","album_colour")],
 "timing":[("Wait","wait"),("Fade","fade")],
 "control":[("Repeat","repeat"),("Brightness","brightness")],
}
COLOURS={"trigger":"#c66cff","motion":"#4ea8ff","colour":"#f478d7","timing":"#ffb84d","control":"#6fd6a8"}

def load():
 try:
  d=json.loads(TARGET.read_text())
  if isinstance(d,dict): return d
 except (OSError,ValueError): pass
 return {"name":"My Sakura Effect","enabled":True,"blocks":[{"type":"trigger_start"},{"type":"colour","value":"#f478d7"},{"type":"pulse","amount":80}]}

class Preview(QWidget):
 def __init__(self):
  super().__init__();self.blocks=[];self.t0=time.monotonic();self.bass=0;self.setMinimumSize(330,360)
  self.setStyleSheet("background:#100b14;border:1px solid #4b3154;border-radius:12px")
 def set_blocks(self,b):self.blocks=b;self.t0=time.monotonic();self.update()
 def tick(self):
  self.bass*=.9;self.update()
 def mousePressEvent(self,e):
  if e.button()==Qt.MouseButton.LeftButton:self.bass=1;self.update()
 def paintEvent(self,e):
  p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);r=self.rect().adjusted(18,18,-18,-18)
  p.fillRect(r,QColor("#100b14"));p.setPen(QColor("#dcb7e3"));p.drawText(r.left(),r.top()+18,"LIVE PREVIEW")
  c=QColor("#f478d7");bright=.68;pulse=0;ripple=False;speed=1
  for b in self.blocks:
   k=b.get("type")
   if k=="colour":
    x=QColor(b.get("value","#f478d7"));c=x if x.isValid() else c
   elif k=="random_colour":c=QColor.fromHsv(int(time.monotonic()*70)%360,210,245)
   elif k=="brightness":bright=max(.05,min(1,float(b.get("value",80))/100))
   elif k=="pulse":pulse=max(pulse,float(b.get("amount",80))/100)
   elif k=="ripple":ripple=True
   elif k=="wave":speed=float(b.get("speed",1))
  t=(time.monotonic()-self.t0)*speed;v=.5+.5*math.sin(t*math.tau);v=max(.12,1-pulse*.35+pulse*v,self.bass)
  cols,rows,gap=12,5,6;cw=(r.width()-gap*(cols-1))/cols;ch=(r.height()-86-gap*(rows-1))/rows
  for y in range(rows):
   for x in range(cols):
    wave=0
    if ripple:wave=max(0,1-abs(x/max(1,cols-1)-((t*.22)%1.2))*8)
    a=max(.04,min(1,(.28+.55*v+.30*wave)*bright));q=QColor(c);q.setAlphaF(a);p.setBrush(QBrush(q));p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(r.left()+x*(cw+gap),r.top()+54+y*(ch+gap),cw,ch,5,5)
  p.setPen(QColor("#8d6b95"));p.drawText(r.left(),r.bottom()-28,"Click preview = bass hit");p.drawText(r.left(),r.bottom()-10,f"{len(self.blocks)} blocks")

class Block(QFrame):
 changed=Signal(object)
 def __init__(self,spec,data=None):
  super().__init__();self.spec=spec;self.data=dict(data or {});self.setStyleSheet(f"QFrame{{background:{COLOURS[spec[0]]};border:1px solid rgba(255,255,255,55);border-radius:9px;margin:2px}} QLabel{{background:transparent;color:#180d1d;font-weight:700}} QPushButton{{background:rgba(0,0,0,25);border:0;border-radius:5px;padding:4px;color:#180d1d;font-weight:700}}")
  row=QHBoxLayout(self);row.setContentsMargins(9,6,7,6);row.addWidget(QLabel(spec[1]));self.edit(row);row.addStretch()
  for txt,act in (("↑","up"),("↓","down"),("×","remove")):
   b=QPushButton(txt);b.setFixedWidth(28);b.clicked.connect(lambda _,a=act:self.changed.emit((a,self)));row.addWidget(b)
 def edit(self,row):
  k=self.data.get("type",self.spec[1])
  if k=="colour":
   b=QPushButton();b.setFixedWidth(70);b.setStyleSheet(f"background:{self.data.get('value','#f478d7')};border-radius:5px")
   def pick():
    c=QColorDialog.getColor(QColor(self.data.get("value","#f478d7")),self,"Choose colour")
    if c.isValid():self.data["value"]=c.name();b.setStyleSheet(f"background:{c.name()};border-radius:5px");self.changed.emit(("edit",self))
   b.clicked.connect(pick);row.addWidget(b)
  elif k in ("pulse","brightness"):
   s=QSpinBox();s.setRange(1,100);s.setValue(int(self.data.get("amount" if k=="pulse" else "value",80)));s.setSuffix("%");s.valueChanged.connect(lambda v:self.data.__setitem__("amount" if k=="pulse" else "value",v));row.addWidget(s)
  elif k in ("wait","fade"):
   s=QDoubleSpinBox();s.setRange(.05,10);s.setSingleStep(.05);s.setDecimals(2);s.setValue(float(self.data.get("seconds",.5)));s.setSuffix(" s");s.valueChanged.connect(lambda v:self.data.__setitem__("seconds",v));row.addWidget(s)
  elif k=="repeat":
   s=QSpinBox();s.setRange(1,32);s.setValue(int(self.data.get("times",2)));s.valueChanged.connect(lambda v:self.data.__setitem__("times",v));row.addWidget(s)
  elif k=="wave":
   s=QDoubleSpinBox();s.setRange(.2,4);s.setSingleStep(.1);s.setValue(float(self.data.get("speed",1)));s.setSuffix("×");s.valueChanged.connect(lambda v:self.data.__setitem__("speed",v));row.addWidget(s)
 def mousePressEvent(self,e):
  if e.button()==Qt.MouseButton.LeftButton:self.start=e.position().toPoint()
  super().mousePressEvent(e)
 def mouseMoveEvent(self,e):
  if e.buttons()&Qt.MouseButton.LeftButton and (e.position().toPoint()-self.start).manhattanLength()>8:
   m=QMimeData();m.setText("sakura-effect-block");d=QDrag(self);d.setMimeData(m);d.exec(Qt.DropAction.MoveAction)

class Workspace(QWidget):
 changed=Signal()
 def __init__(self):
  super().__init__();self.setAcceptDrops(True);self.blocks=[];self.layout=QVBoxLayout(self);self.layout.setAlignment(Qt.AlignmentFlag.AlignTop);self.layout.setContentsMargins(10,10,10,10);self.layout.setSpacing(4)
 def add(self,spec,data=None,index=None):
  b=Block(spec,data);b.changed.connect(self.action);self.blocks.insert(len(self.blocks) if index is None else index,b);self.rebuild();self.changed.emit()
 def action(self,a):
  b=a[1]
  if a[0]=="edit":self.changed.emit();return
  i=self.blocks.index(b)
  if a[0]=="remove":self.blocks.pop(i)
  elif a[0]=="up" and i:self.blocks[i-1],self.blocks[i]=self.blocks[i],self.blocks[i-1]
  elif a[0]=="down" and i<len(self.blocks)-1:self.blocks[i+1],self.blocks[i]=self.blocks[i],self.blocks[i+1]
  self.rebuild();self.changed.emit()
 def rebuild(self):
  while self.layout.count():
   x=self.layout.takeAt(0)
   if x.widget():x.widget().setParent(None)
  for b in self.blocks:self.layout.addWidget(b)
  self.layout.addStretch()
 def dragEnterEvent(self,e):
  if e.mimeData().text()=="sakura-effect-block":e.acceptProposedAction()
 def dropEvent(self,e):
  src=e.source()
  if src not in self.blocks:return
  y=e.position().toPoint().y();target=len(self.blocks)
  for i,b in enumerate(self.blocks):
   if y<b.geometry().center().y():target=i;break
  old=self.blocks.index(src);self.blocks.pop(old)
  if target>old:target-=1
  self.blocks.insert(max(0,target),src);self.rebuild();self.changed.emit();e.acceptProposedAction()
 def data(self):return [dict(b.data,type=b.data.get("type",b.spec[1])) for b in self.blocks]
 def load(self,items):
  self.blocks=[]
  while self.layout.count():
   x=self.layout.takeAt(0)
   if x.widget():x.widget().deleteLater()
  for item in items:
   if not isinstance(item,dict):continue
   found=None
   for g,items2 in GROUPS.items():
    for label,k in items2:
     if k==item.get("type"):found=(g,label,k)
   if found:self.add(found,item)
  self.changed.emit()

def open_effect_maker(parent=None):
 ROOT.mkdir(parents=True,exist_ok=True);saved=load();dlg=QDialog(parent);dlg.setWindowTitle("Sakura • Effect Maker");dlg.resize(1280,780)
 dlg.setStyleSheet("QDialog,QWidget{background:#17101d;color:#f5d9ef} QLabel{background:transparent} QPushButton{background:#302039;color:#f5d9ef;border:1px solid #5d4264;border-radius:7px;padding:7px 10px} QPushButton:hover{background:#493050} QScrollArea{border:0} QLineEdit{background:#26192d;color:#f5d9ef;border:1px solid #5d4264;border-radius:6px;padding:7px}")
 outer=QVBoxLayout(dlg);head=QHBoxLayout();title=QLabel("EFFECT MAKER");title.setStyleSheet("font-size:24px;font-weight:800;color:#f478d7");head.addWidget(title);head.addStretch();name=QLineEdit(saved.get("name","My Sakura Effect"));name.setMaximumWidth(280);head.addWidget(name);outer.addLayout(head)
 hint=QLabel("Build an effect like Scratch: click blocks to add them, drag them to reorder, then watch the live preview.");hint.setStyleSheet("color:#a98caf");outer.addWidget(hint)
 main=QHBoxLayout();outer.addLayout(main,1)
 pf=QFrame();pf.setStyleSheet("QFrame{background:#201329;border:1px solid #49304f;border-radius:12px}");pl=QVBoxLayout(pf);pl.addWidget(QLabel("BLOCKS"))
 ps=QScrollArea();ps.setWidgetResizable(True);ps.setWidget(pf);ps.setMinimumWidth(235);main.addWidget(ps)
 wf=QFrame();wf.setStyleSheet("QFrame{background:#0f0a13;border:1px solid #49304f;border-radius:12px}");wl=QVBoxLayout(wf);wt=QLabel("WORKSPACE");wt.setStyleSheet("font-size:16px;font-weight:800;color:#dcb7e3");wl.addWidget(wt);ws=Workspace();wss=QScrollArea();wss.setWidgetResizable(True);wss.setWidget(ws);wl.addWidget(wss);main.addWidget(wf,2)
 rf=QFrame();rf.setStyleSheet("QFrame{background:#201329;border:1px solid #49304f;border-radius:12px}");rl=QVBoxLayout(rf);rl.addWidget(QLabel("PREVIEW"));preview=Preview();rl.addWidget(preview,1);tr=QHBoxLayout();bass=QPushButton("Trigger bass hit");clear=QPushButton("Clear");tr.addWidget(bass);tr.addWidget(clear);rl.addLayout(tr);main.addWidget(rf,2)
 for group in ("trigger","motion","colour","timing","control"):
  h=QLabel(group.upper());h.setStyleSheet(f"color:{COLOURS[group]};font-weight:800;margin-top:6px");pl.addWidget(h)
  for label,kind in GROUPS[group]:
   b=QPushButton(label);b.setStyleSheet(f"QPushButton{{background:{COLOURS[group]};color:#180d1d;border:0;border-radius:7px;text-align:left;padding:8px;font-weight:700}} QPushButton:hover{{background:#fff}}");b.clicked.connect(lambda _,s=(group,label,kind):ws.add(s,{"type":s[2]}));pl.addWidget(b)
 pl.addStretch()
 ws.changed.connect(lambda:preview.set_blocks(ws.data()));bass.clicked.connect(lambda:setattr(preview,"bass",1));clear.clicked.connect(lambda:ws.load([]));ws.load(saved.get("blocks",[]))
 timer=QTimer(dlg);timer.timeout.connect(preview.tick);timer.start(33)
 foot=QHBoxLayout();status=QLabel("Ready");status.setStyleSheet("color:#98799f");foot.addWidget(status);foot.addStretch();enabled=QCheckBox("Enabled");enabled.setChecked(saved.get("enabled",True));foot.addWidget(enabled);reset=QPushButton("Reset");cancel=QPushButton("Cancel");save=QPushButton("Save effect");foot.addWidget(reset);foot.addWidget(cancel);foot.addWidget(save);outer.addLayout(foot)
 def reset_editor():
  ws.load([{"type":"trigger_start"},{"type":"colour","value":"#f478d7"},{"type":"pulse","amount":80}]);name.setText("My Sakura Effect");enabled.setChecked(True);status.setText("Reset to starter effect")
 def save_effect():
  data={"name":name.text().strip() or "My Sakura Effect","enabled":enabled.isChecked(),"blocks":ws.data(),"updated":int(time.time())}
  try:
   tmp=TARGET.with_suffix(".tmp");tmp.write_text(json.dumps(data,indent=2)+"\n");tmp.replace(TARGET);status.setText(f"Saved {len(data['blocks'])} blocks → {TARGET.name}")
  except OSError as exc:status.setText(f"Could not save: {exc}")
 reset.clicked.connect(reset_editor);save.clicked.connect(save_effect);cancel.clicked.connect(dlg.reject);dlg.exec()
