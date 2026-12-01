"""Sakura Lighting Studio — edit the physical LED layout and preview the real Visor renderer."""
import json,math,time,socket,secrets
from pathlib import Path
from PySide6.QtCore import Qt,QRectF,QPointF,QTimer,QSignalBlocker
from PySide6.QtGui import QColor,QPainter,QPen,QBrush,QFont
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QPushButton,QComboBox,QDoubleSpinBox,
    QSpinBox,QCheckBox,QGraphicsView,QGraphicsScene,QGraphicsRectItem,QGraphicsEllipseItem,QGraphicsItem,
    QGraphicsSimpleTextItem,QDialogButtonBox,QMessageBox,QScrollArea,QWidget)
from optional.lighting import canvas_positions,canvas_led_point,visor_duration

WIDTH,HEIGHT=900,600
DEFAULTS={'keyboard':[.10,.55,.62,.22,0],'mouse':[.79,.54,.10,.22,0],
          'ram1':[.68,.13,.045,.30,0],'ram2':[.76,.13,.045,.30,0]}
NAMES={'keyboard':'Keyboard','mouse':'Mouse','ram1':'DIMM 1','ram2':'DIMM 2'}
FALLBACK={'keyboard':10,'mouse':1,'ram1':10,'ram2':10}

def visor_highlight(base,progress,positions,direction=1):
    """A moving bright band, leaving the original colour on both sides."""
    t=max(0.,min(1.,progress))
    if t==0 or t==1:return [base]*len(positions)
    front=-.14+1.28*(1-math.cos(math.pi*t))/2
    result=[]
    for x in positions:
        if direction<0:x=1-x
        amount=max(0.,1-abs(x-front)/.12)
        amount=amount*amount*(3-2*amount)
        result.append(tuple(round(v+(255-v)*amount) for v in base))
    return result

def read(path,default):
    try:return json.loads(path.read_text())
    except (OSError,ValueError):return default

def layout_rect(item,key):
    try:
        rect=list(map(float,item.get('rect',DEFAULTS[key])))
        if len(rect)!=5 or not all(math.isfinite(v) for v in rect):raise ValueError()
        x,y,w,h,a=rect
        w=max(.025,min(.95,w));h=max(.025,min(.95,h))
        return [max(0,min(1-w,x)),max(0,min(1-h,y)),w,h,max(-180,min(180,a))]
    except (TypeError,ValueError,AttributeError):return list(DEFAULTS[key])

class CanvasView(QGraphicsView):
    def __init__(self,scene):
        super().__init__(scene);self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumSize(280,220)
        self.setStyleSheet('QGraphicsView{background:#17101d;border:1px solid #563b5b;border-radius:8px}')
    def resizeEvent(self,event):
        super().resizeEvent(event);self.fitInView(self.sceneRect(),Qt.AspectRatioMode.KeepAspectRatio)
    def drawBackground(self,p,rect):
        p.fillRect(rect,QColor('#17101d'));p.setPen(QPen(QColor('#2b2030'),1))
        for x in range(0,WIDTH+1,30):p.drawLine(x,0,x,HEIGHT)
        for y in range(0,HEIGHT+1,30):p.drawLine(0,y,WIDTH,y)
        p.setPen(QPen(QColor('#49324d'),1));p.drawRect(QRectF(1,1,WIDTH-2,HEIGHT-2))

class DeviceTile(QGraphicsRectItem):
    def __init__(self,key,rect,snap):
        super().__init__(rect);self.key=key;self.snap=snap
        self.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsMovable|QGraphicsItem.GraphicsItemFlag.ItemIsSelectable|QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip(NAMES[key]+' — drag to position')
    def itemChange(self,change,value):
        if change==QGraphicsItem.GraphicsItemChange.ItemPositionChange and self.scene() is not None:
            box=self.mapRectToParent(self.rect());origin=self.pos()
            left=box.left()-origin.x();top=box.top()-origin.y()
            right=box.right()-origin.x();bottom=box.bottom()-origin.y()
            x,y=value.x(),value.y()
            if self.snap.isChecked():x=round(x/10)*10;y=round(y/10)*10
            return QPointF(max(-left,min(WIDTH-right,x)),max(-top,min(HEIGHT-bottom,y)))
        return super().itemChange(change,value)
    def mousePressEvent(self,event):
        self.setCursor(Qt.CursorShape.ClosedHandCursor);super().mousePressEvent(event)
    def mouseReleaseEvent(self,event):
        self.setCursor(Qt.CursorShape.OpenHandCursor);super().mouseReleaseEvent(event)
    def paint(self,p,option,widget=None):
        r=self.rect();p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor('#2d2334'));p.setPen(QPen(QColor('#f478d7' if self.isSelected() else '#755578'),2 if self.isSelected() else 1))
        radius=min(r.width(),r.height())*(.42 if self.key=='mouse' else .09)
        p.drawRoundedRect(r,radius,radius)
        if self.key=='mouse':
            p.setPen(QPen(QColor('#715575'),1));p.drawLine(QPointF(r.center().x(),r.top()+4),QPointF(r.center().x(),r.top()+r.height()*.33))
        elif self.key.startswith('ram'):
            p.setPen(QPen(QColor('#876a4a'),1));p.drawLine(QPointF(r.left()+3,r.bottom()-4),QPointF(r.right()-3,r.bottom()-4))

def open_studio(parent,root=None):
    root=Path(root or Path.home()/'.config/sakura-lighting');target=root/'lighting-canvas.json'
    data=read(target,{});counts=read(root/'path-devices.json',{})
    if not isinstance(data,dict):data={}
    if not isinstance(counts,dict):counts={}
    saved=data.get('devices',{});saved=saved if isinstance(saved,dict) else {}
    editor=QDialog(parent);editor.setWindowTitle('Sakura • Lighting Studio');editor.resize(1120,740)
    editor.setStyleSheet('QDialog,QWidget{background:#201329;color:#f5d9ef} QLabel{background:transparent} QPushButton,QComboBox,QDoubleSpinBox,QSpinBox{background:#39253e;color:#f5d9ef;border:1px solid #624668;border-radius:7px;padding:7px} QPushButton:hover{background:#553554} QScrollArea{border:0} QCheckBox{spacing:7px}')
    outer=QVBoxLayout(editor);outer.setContentsMargins(18,18,18,14);outer.setSpacing(10)
    title=QLabel('LIGHTING STUDIO');title.setStyleSheet('font-size:24px;font-weight:700;color:#f478d7');outer.addWidget(title)
    hint=QLabel('Arrange your devices, then preview a Visor sweep across your setup. Changes are saved only when you select Save.');hint.setWordWrap(True);outer.addWidget(hint)
    row=QHBoxLayout();row.setSpacing(12);outer.addLayout(row,1)
    scene=QGraphicsScene(0,0,WIDTH,HEIGHT);canvas=CanvasView(scene);row.addWidget(canvas,3)
    side=QWidget();sidebar=QVBoxLayout(side);sidebar.setSpacing(8);scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(side);scroll.setMinimumWidth(250);row.addWidget(scroll,1)
    hdr=QLabel('DEVICE LAYOUT');hdr.setStyleSheet('font-weight:700;color:#c393cc');sidebar.addWidget(hdr)
    selector=QComboBox();sidebar.addWidget(selector)
    detected=QLabel();detected.setWordWrap(True);detected.setStyleSheet('color:#b89ab5');sidebar.addWidget(detected)
    form=QFormLayout();sidebar.addLayout(form)
    width=QDoubleSpinBox();height=QDoubleSpinBox();angle=QSpinBox()
    for spin in (width,height):spin.setRange(2.5,95);spin.setSingleStep(2.5);spin.setDecimals(1);spin.setSuffix('%')
    angle.setRange(-180,180);angle.setSuffix('°');angle.setSingleStep(15)
    for label,spin in [('Width',width),('Height',height),('Rotation',angle)]:form.addRow(label,spin)
    snap=QCheckBox('Snap devices to grid');snap.setChecked(True);sidebar.addWidget(snap)
    reset=QPushButton('Reset device layout');sidebar.addWidget(reset)
    zone_title=QLabel('LED POSITION');zone_title.setStyleSheet('font-weight:700;color:#c393cc');sidebar.addWidget(zone_title)
    zone=QComboBox();sidebar.addWidget(zone);zone_form=QFormLayout();sidebar.addLayout(zone_form)
    zx=QDoubleSpinBox();zy=QDoubleSpinBox()
    for spin in (zx,zy):spin.setDecimals(1);spin.setRange(0,100);spin.setSuffix('%');spin.setSingleStep(5)
    zone_form.addRow('Horizontal',zx);zone_form.addRow('Vertical',zy)
    reset_zones=QPushButton('Reset LED positions');sidebar.addWidget(reset_zones);sidebar.addStretch()
    tools=QHBoxLayout();outer.addLayout(tools)
    play=QCheckBox('Preview Visor');play.setChecked(True);tools.addWidget(play)
    tools.addWidget(QLabel('Direction'));direction=QComboBox();direction.addItems(['Alternate','Forward','Reverse']);tools.addWidget(direction)
    tools.addWidget(QLabel('Travel time'));duration=QDoubleSpinBox();duration.setRange(.25,3);duration.setSingleStep(.1);duration.setDecimals(2);duration.setSuffix(' s');duration.setValue(visor_duration(data));tools.addWidget(duration);tools.addStretch()
    live=QCheckBox('Live hardware preview');live.setChecked(True);outer.addWidget(live)
    footer=QLabel('Waiting for Sakura Lighting…');footer.setWordWrap(True);footer.setStyleSheet('color:#b89ab5');outer.addWidget(footer)
    preview_token=secrets.token_hex(16);preview_socket=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM);preview_socket.setblocking(False);preview_path=root/'studio-preview.sock';last_status=0.
    def transmit(frames=None):
        packet=dict(token=preview_token,time=time.monotonic(),active=frames is not None,frames=frames or {})
        try:preview_socket.sendto(json.dumps(packet,separators=(',',':')).encode(),str(preview_path));return True
        except OSError:return False
    live.toggled.connect(lambda enabled:transmit() if not enabled else None)
    devices={};dots={};points={};inventory={};labels={}
    for k,default in DEFAULTS.items():
        info=saved.get(k,{}) if isinstance(saved.get(k,{}),dict) else {}
        x,y,w,h,a=layout_rect(info,k)
        try:n=max(1,min(512,int(counts.get(k,FALLBACK[k]))))
        except (ValueError,TypeError):n=FALLBACK[k]
        inventory[k]=n
        points[k]={}
        raw=info.get('points',{})
        if isinstance(raw,dict):
            for i in range(n):
                try:
                    u,v=map(float,raw[str(i)])
                    if math.isfinite(u) and math.isfinite(v):points[k][str(i)]=[max(0,min(1,u)),max(0,min(1,v))]
                except (KeyError,TypeError,ValueError):pass
        item=DeviceTile(k,QRectF(0,0,w*WIDTH,h*HEIGHT),snap);scene.addItem(item);item.setTransformOriginPoint(w*WIDTH/2,h*HEIGHT/2);item.setRotation(a);item.setPos(x*WIDTH,y*HEIGHT);devices[k]=item
        selector.addItem(NAMES[k],k)
        label=QGraphicsSimpleTextItem(NAMES[k]);label.setBrush(QBrush(QColor('#c393cc')));label.setAcceptedMouseButtons(Qt.MouseButton.NoButton);scene.addItem(label);labels[k]=label
    def current_layout():
        return {'origin':data.get('origin',[.43,.65]),'visor_duration':duration.value(),
                'devices':{k:{'rect':[i.pos().x()/WIDTH,i.pos().y()/HEIGHT,i.rect().width()/WIDTH,i.rect().height()/HEIGHT,i.rotation()],'points':points[k]} for k,i in devices.items()}}
    def led_pos(k,i):
        return points[k].get(str(i),canvas_led_point(k,i,inventory[k]))
    def rebuild(k):
        item=devices[k]
        for dot in dots.get(k,[]):scene.removeItem(dot)
        dots[k]=[];w,h=item.rect().width(),item.rect().height();n=inventory[k]
        radius=max(2,min(9,w/(max(n,1) if k=='keyboard' and n<=10 else 8)*.30,h/max(1,n if k.startswith('ram') else 3)*.35))
        for i in range(n):
            u,v=led_pos(k,i);dot=QGraphicsEllipseItem(-radius,-radius,2*radius,2*radius,item);dot.setPos(u*w,v*h);dot.setPen(QPen(Qt.PenStyle.NoPen));dot.setBrush(QBrush(QColor('#f478d7')));dot.setAcceptedMouseButtons(Qt.MouseButton.NoButton);dot.setToolTip(f'{NAMES[k]} LED {i+1}');dots[k].append(dot)
    for k in devices:rebuild(k)
    def zone_selected():
        k=selector.currentData();i=zone.currentData()
        if k is None or i is None:return
        u,v=led_pos(k,i)
        with QSignalBlocker(zx),QSignalBlocker(zy):zx.setValue(u*100);zy.setValue(v*100)
    def select_device():
        k=selector.currentData()
        if k is None:return
        item=devices[k]
        with QSignalBlocker(scene):
            for other in devices.values():other.setSelected(other is item)
        with QSignalBlocker(width),QSignalBlocker(height),QSignalBlocker(angle):
            width.setValue(item.rect().width()/WIDTH*100);height.setValue(item.rect().height()/HEIGHT*100);angle.setValue(round(item.rotation()))
        with QSignalBlocker(zone):
            zone.clear()
            for i in range(inventory[k]):zone.addItem(f'LED {i+1}',i)
        detected.setText(f'{inventory[k]} LEDs • '+('detected' if k in counts else 'estimated preview'))
        zone_selected()
    def scene_selected():
        for k,item in devices.items():
            if item.isSelected():
                selector.setCurrentIndex(selector.findData(k));break
    def resize_device():
        k=selector.currentData()
        if k is None:return
        item=devices[k];w=width.value()/100*WIDTH;h=height.value()/100*HEIGHT
        item.setRect(0,0,w,h);item.setTransformOriginPoint(w/2,h/2);item.setRotation(angle.value());item.setPos(item.pos()+QPointF(.001,0));rebuild(k)
    def move_zone():
        k=selector.currentData();i=zone.currentData()
        if k is None or i is None:return
        u,v=zx.value()/100,zy.value()/100;points[k][str(i)]=[u,v];item=devices[k];dots[k][i].setPos(u*item.rect().width(),v*item.rect().height())
    def clear_zones():
        k=selector.currentData();points[k]={};rebuild(k);zone_selected()
    def reset_layout():
        if QMessageBox.question(editor,'Reset layout','Restore the default device positions and LED mapping?')!=QMessageBox.StandardButton.Yes:return
        for k,item in devices.items():
            x,y,w,h,a=DEFAULTS[k];points[k]={};item.setRect(0,0,w*WIDTH,h*HEIGHT);item.setTransformOriginPoint(w*WIDTH/2,h*HEIGHT/2);item.setRotation(a);item.setPos(x*WIDTH,y*HEIGHT);rebuild(k)
        select_device()
    selector.currentIndexChanged.connect(select_device);scene.selectionChanged.connect(scene_selected)
    zone.currentIndexChanged.connect(zone_selected)
    for spin in (width,height,angle):spin.valueChanged.connect(resize_device)
    zx.valueChanged.connect(move_zone);zy.valueChanged.connect(move_zone)
    reset.clicked.connect(reset_layout);reset_zones.clicked.connect(clear_zones);select_device()
    # Capture the user's current lighting colour before the preview takes over.
    profile=read(root/'mobile-status.json',{})
    if not isinstance(profile,dict) or not profile:profile=read(root/'profile.json',{})
    if not isinstance(profile,dict):profile={}
    chroma=bool(getattr(parent,'display_options',{}).get('hardware_visualiser',False))
    theme=parent.theme_target() if hasattr(parent,'theme_target') else QColor('#f478d7')
    originals={}
    for k in devices:
        d=profile.get(k,{});d=d if isinstance(d,dict) else {}
        c=theme if chroma and not d.get('mobile_override') else QColor(d.get('color',theme.name()))
        if not c.isValid():c=theme
        originals[k]=tuple(c.getRgb()[:3])
    waves=[];next_sweep=time.monotonic();leg=0
    def animate():
        nonlocal last_status,next_sweep,leg
        now=time.monotonic();travel=duration.value()
        waves[:]=[w for w in waves if now-w[0]<w[1]]
        if play.isChecked() and now>=next_sweep:
            reverse=direction.currentIndex()==2 or (direction.currentIndex()==0 and leg%2==1)
            waves.append((now,travel,-1 if reverse else 1));leg+=1;next_sweep=now+max(.18,travel*.7)
        elif not play.isChecked():waves.clear();next_sweep=now
        coords=canvas_positions(current_layout(),inventory)
        selected=selector.currentData();selected_led=zone.currentData();hardware_frames={}
        for k,item in devices.items():
            bounds=item.sceneBoundingRect();label=labels[k];label.setPos(bounds.center().x()-label.boundingRect().width()/2,max(0,bounds.top()-label.boundingRect().height()-4))
            original=originals[k]
            values=[original]*inventory[k]
            for started,travel,sweep_direction in waves:
                layer=visor_highlight(original,(now-started)/travel,coords.get(k,[.5]*inventory[k]),sweep_direction)
                values=[tuple(max(a,b) for a,b in zip(old,new)) for old,new in zip(values,layer)]
            hardware_frames[k]=values
            for i,(dot,rgb) in enumerate(zip(dots[k],values)):
                dot.setBrush(QBrush(QColor(*rgb)));dot.setPen(QPen(QColor('#ffffff'),1.5) if k==selected and i==selected_led else QPen(Qt.PenStyle.NoPen))
        sent=transmit(hardware_frames) if live.isChecked() else False
        if time.monotonic()-last_status>=.25:
            last_status=time.monotonic()
            if not live.isChecked():footer.setText('Screen preview only • normal hardware lighting restored')
            elif not sent:footer.setText('Hardware preview waiting • enable media-reactive hardware lighting or start Sakura Lighting')
            else:
                status=read(root/'studio-preview-status.json',{})
                active=status.get('devices',[]) if isinstance(status,dict) and status.get('token')==preview_token and type(status.get('heartbeat')) in (int,float) and 0<=time.time()-status['heartbeat']<1 else []
                if active:footer.setText('Live hardware: '+', '.join(NAMES[k] for k in active if k in NAMES)+' • normal lighting returns when Studio closes')
                else:footer.setText('Waiting for active, matching RGB devices • check enabled devices and LED counts')
    timer=QTimer(editor);timer.timeout.connect(animate);timer.start(33);animate()
    buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel);outer.addWidget(buttons)
    def commit():
        try:
            root.mkdir(parents=True,exist_ok=True);tmp=target.with_suffix('.tmp');tmp.write_text(json.dumps(current_layout(),indent=2));tmp.replace(target)
        except OSError as exc:QMessageBox.warning(editor,'Cannot save layout',str(exc));return
        editor.accept()
    buttons.accepted.connect(commit);buttons.rejected.connect(editor.reject)
    try:result=editor.exec()
    finally:
        timer.stop();transmit();preview_socket.close()
    if result==QDialog.DialogCode.Rejected:
        from inline_panel import reopen_blossom
        reopen_blossom(parent)
