from PySide6.QtCore import Qt,QEventLoop,QEvent,QRect,QPoint,QTimer
from PySide6.QtGui import QColor,QPalette,QPainter,QPen
from PySide6.QtWidgets import QWidget,QVBoxLayout,QLabel,QPushButton,QHBoxLayout,QScrollArea,QLayout,QApplication

def reopen_blossom(host):
 """Return to the dashboard menu only after the outermost window is dismissed."""
 while host is not None and not callable(getattr(host,'bloom_menu',None)):
  host=host.parentWidget()
 if host is None or getattr(host,'_bloom_return_pending',False):return
 def ready():
  try:
   modal=QApplication.activeModalWidget()
   return (host.isVisible() and not getattr(host,'_closing_sakura',False)
           and not getattr(host,'panel_active',False)
           and not any(panel.isVisible() for panel in host.findChildren(InlinePanel))
           and (modal is None or not modal.isVisible()))
  except RuntimeError:return False
 if not ready():return
 host._bloom_return_pending=True
 def show_menu():
  try:
   host._bloom_return_pending=False
   if ready():host.bloom_menu()
  except RuntimeError:pass
 QTimer.singleShot(0,show_menu)

class PanelSurface(QWidget):
 def paintEvent(self,event):
  painter=QPainter(self);painter.fillRect(self.rect(),QColor('#201329'));painter.end()

class PanelTitleBar(QWidget):
 def __init__(self,panel):
  super().__init__(panel);self.panel=panel;self.drag=None
  self.setObjectName('sakuraPanelHeader');self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground,True);self.setCursor(Qt.CursorShape.SizeAllCursor)
  row=QHBoxLayout(self);row.setContentsMargins(12,7,8,7);row.setSpacing(10)
  label=QLabel(panel.title);label.setWordWrap(True);label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,True);label.setStyleSheet('font-size:17px;font-weight:600;color:#f478d7');row.addWidget(label,1)
  close=QPushButton('Close');close.setCursor(Qt.CursorShape.ArrowCursor);close.clicked.connect(panel.reject);row.addWidget(close)
 def mousePressEvent(self,event):
  if event.button()==Qt.MouseButton.LeftButton:
   self.drag=(event.globalPosition().toPoint(),self.panel.geometry());self.panel.raise_();event.accept()
 def mouseMoveEvent(self,event):
  if self.drag and event.buttons()&Qt.MouseButton.LeftButton:
   start,rect=self.drag;delta=event.globalPosition().toPoint()-start;self.panel.place(rect.translated(delta),remember=True);event.accept()
 def mouseReleaseEvent(self,event):
  self.drag=None;event.accept()

class PanelResizeGrip(QWidget):
 def __init__(self,panel):
  super().__init__(panel);self.panel=panel;self.drag=None
  self.setFixedSize(24,24);self.setCursor(Qt.CursorShape.SizeFDiagCursor);self.setToolTip('Drag to resize this panel')
 def paintEvent(self,event):
  p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);p.setPen(QPen(QColor('#b883b8'),1.5))
  for offset in (5,10,15):p.drawLine(self.width()-offset, self.height()-3,self.width()-3,self.height()-offset)
 def mousePressEvent(self,event):
  if event.button()==Qt.MouseButton.LeftButton:
   self.drag=(event.globalPosition().toPoint(),self.panel.geometry());event.accept()
 def mouseMoveEvent(self,event):
  if self.drag and event.buttons()&Qt.MouseButton.LeftButton:
   start,rect=self.drag;delta=event.globalPosition().toPoint()-start
   self.panel.resize_from_corner(rect,delta);event.accept()
 def mouseReleaseEvent(self,event):
  self.drag=None;event.accept()

class InlinePanel(QWidget):
 def __init__(self,parent):
  super().__init__(parent);self.host=parent;self.result_code=0;self.loop=None;self.title='Settings'
  self._custom_geometry=False;self._requested_width=0;self._has_chrome=False
  self.setObjectName('sakuraInlinePanel');self.setAutoFillBackground(True)
  self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground,True)
  self.setStyleSheet('QWidget#sakuraInlinePanel{background:#201329;border:1px solid #805071;border-radius:12px} QWidget#sakuraPanelHeader{background:#2c1c34;border-radius:8px} QLabel,QCheckBox{color:#f5d9ef} QPushButton,QComboBox,QLineEdit,QSpinBox,QTableWidget{background:#39253e;color:#f5d9ef;padding:8px;border:1px solid #59405d;border-radius:7px} QPushButton:hover{background:#533554} QPushButton:disabled{color:#927b90} QScrollArea{background:#201329;border:none}')
  palette=self.palette()
  for role,color in [(QPalette.ColorRole.Window,'#201329'),(QPalette.ColorRole.Base,'#201329'),(QPalette.ColorRole.AlternateBase,'#39253e'),(QPalette.ColorRole.WindowText,'#f5d9ef'),(QPalette.ColorRole.Text,'#f5d9ef'),(QPalette.ColorRole.Button,'#39253e'),(QPalette.ColorRole.ButtonText,'#f5d9ef')]:palette.setColor(role,QColor(color))
  self.setPalette(palette)
  self.hide()
 def paintEvent(self,event):
  painter=QPainter(self);painter.fillRect(self.rect(),QColor('#201329'));painter.setPen(QColor('#805071'));painter.drawRoundedRect(self.rect().adjusted(0,0,-1,-1),10,10);painter.end()
 def setMinimumWidth(self,width):self._requested_width=max(0,int(width))
 def setWindowTitle(self,title):self.title=title
 def accept(self):self.done(1)
 def reject(self):self.done(0)
 def done(self,result):
  self.result_code=result;self.hide()
  if self.loop:self.loop.quit()
 def eventFilter(self,obj,event):
  if obj is self.host and event.type()==QEvent.Type.Resize:self.fit()
  if obj is self.host and event.type()==QEvent.Type.Close:self.reject()
  return False
 def limits(self):
  return max(1,self.host.width()),max(1,self.host.height())
 def place(self,rect,remember=False):
  available_w,available_h=self.limits()
  minw=min(280,available_w);minh=min(180,available_h)
  w=max(minw,min(available_w,rect.width()));h=max(minh,min(available_h,rect.height()))
  x=max(0,min(available_w-w,rect.x()));y=max(0,min(available_h-h,rect.y()))
  self.setGeometry(x,y,w,h)
  if remember:
   self._custom_geometry=True
   if not hasattr(self.host,'_sakura_panel_geometry'):self.host._sakura_panel_geometry={}
   self.host._sakura_panel_geometry[self.title]=QRect(self.geometry())
 def resize_from_corner(self,rect,delta):
  available_w,available_h=self.limits()
  maxw=max(1,available_w-rect.x());maxh=max(1,available_h-rect.y())
  w=max(min(280,maxw),min(maxw,rect.width()+delta.x()))
  h=max(min(180,maxh),min(maxh,rect.height()+delta.y()))
  self.place(QRect(rect.x(),rect.y(),w,h),remember=True)
 def fit(self):
  if self._custom_geometry:self.place(self.geometry());return
  saved=getattr(self.host,'_sakura_panel_geometry',{}).get(self.title) if self._has_chrome else None
  if saved is not None:
   self._custom_geometry=True;self.place(saved);return
  w,h=self.limits()
  width=min(max(1,w-24),max(480,self._requested_width,int(w*.72)))
  height=min(max(1,h-24),max(320,int(h*.88)))
  self.place(QRect((w-width)//2,(h-height)//2,width,height))
 def exec(self):
  old=self.layout()
  if old:
   self._has_chrome=True
   body=PanelSurface();body.setObjectName('sakuraPanelBody');body.setPalette(self.palette());body.setAutoFillBackground(True);body.setAttribute(Qt.WidgetAttribute.WA_StyledBackground,True);body.setStyleSheet('QWidget#sakuraPanelBody{background:#201329}');body.setLayout(old)
   outer=QVBoxLayout(self);outer.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint);outer.setContentsMargins(8,8,8,5);outer.setSpacing(8)
   outer.addWidget(PanelTitleBar(self))
   scroll=QScrollArea();scroll.setViewport(PanelSurface());scroll.setWidgetResizable(True);scroll.setFrameShape(QScrollArea.Shape.NoFrame);scroll.setWidget(body);scroll.setPalette(self.palette());scroll.viewport().setPalette(self.palette());scroll.viewport().setAutoFillBackground(True);scroll.setStyleSheet('QScrollArea{background:#201329;border:none}');outer.addWidget(scroll,1)
   footer=QHBoxLayout();footer.setContentsMargins(8,0,0,0);hint=QLabel('Drag title to move • Drag corner to resize');hint.setStyleSheet('color:#b89ab5;font-size:11px');hint.setWordWrap(True);footer.addWidget(hint,1);footer.addWidget(PanelResizeGrip(self));outer.addLayout(footer)
  self.host.installEventFilter(self);self.fit();self.show();self.raise_();self.setFocus()
  self.loop=QEventLoop();self.loop.exec();self.loop=None;self.host.removeEventFilter(self);self.hide()
  result=self.result_code
  if self._has_chrome and result==0:reopen_blossom(self.host)
  self.deleteLater();return result
