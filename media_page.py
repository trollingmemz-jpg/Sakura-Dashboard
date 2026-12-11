import random
import re
"""Three-segment media overlay with clipped, perspective-projected hinges."""
import math,json,urllib.parse,time,threading,urllib.request,webbrowser
from pathlib import Path
from PySide6.QtCore import Qt,QTimer,QVariantAnimation,QEasingCurve,QRectF,QPointF,Signal
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices,QPainter,QColor,QPolygonF,QTransform,QPixmap,QImage,QPen
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QCheckBox,QTabWidget,QLineEdit,QListWidget,QListWidgetItem,QApplication,QMessageBox
from media_library import clean_url
from browser_install import install_firefox

class MediaPage(QWidget):
 _ui_call=Signal(object)
 def __init__(self,owner):
  super().__init__(owner);self.owner=owner;self.bridge=owner.media_bridge;self.progress=0.;self.closing=False;self.ready=False;self.result=[];self.busy=False
  self.setAttribute(Qt.WA_TranslucentBackground,True);self.setStyleSheet('QWidget{color:#f5d9ef} QPushButton,QListWidget{background:#39253e;color:#f5d9ef;padding:7px;border-radius:5px} QLabel{background:transparent}')
  self.library=QWidget(self);self.discovery=QWidget(self)
  for panel in (self.library,self.discovery):panel.setAttribute(Qt.WA_StyledBackground,True);panel.setStyleSheet('background:#201329')
  a=QVBoxLayout(self.library);header=QHBoxLayout();header.addWidget(QLabel('桜  /  MEDIA LIBRARY'));header.addStretch()
  close=QPushButton('Fold away');close.clicked.connect(self.fold);header.addWidget(close);a.addLayout(header)
  self.private=QCheckBox('Enable tracking and reveal history');self.private.setChecked(self.bridge.enabled);a.addWidget(self.private)
  self.status=QLabel();self.status.setTextFormat(Qt.PlainText);a.addWidget(self.status)
  buttons=QHBoxLayout()
  for name,fn in [('Copy pairing code',lambda:QApplication.clipboard().setText(self.bridge.token)),('Resume selected',self.resume),('Remove selected',self.remove),('Clear history',self.clear)]:
   b=QPushButton(name);b.clicked.connect(fn);buttons.addWidget(b)
  a.addLayout(buttons)
  anilist_row=QHBoxLayout()
  self.anilist_cfg=Path.home()/'.config/sakura-game-sync/anilist.json'
  saved_user=''
  try: saved_user=json.loads(self.anilist_cfg.read_text()).get('username','')
  except Exception: pass
  self.anilist_user=QLineEdit(saved_user);self.anilist_user.setPlaceholderText('AniList username...');self.anilist_user.setStyleSheet('background:#39253e;color:#f5d9ef;padding:6px;border-radius:5px;border:1px solid #6b4573')
  self.anilist_btn=QPushButton('Sync AniList');self.anilist_btn.clicked.connect(self.sync_anilist)
  install=QPushButton('Install Firefox connector');install.clicked.connect(lambda:install_firefox(self))
  anilist_row.addWidget(self.anilist_user,1);anilist_row.addWidget(self.anilist_btn);anilist_row.addWidget(install)
  a.addLayout(anilist_row)
  self.tabs=QTabWidget();self.lists={}
  for kind,label in [('all','Recent'),('anime','Anime'),('manga','Manga')]:
   widget=QListWidget();widget.setWordWrap(True);widget.itemDoubleClicked.connect(lambda _:self.resume());self.tabs.addTab(widget,label);self.lists[kind]=widget
  a.addWidget(self.tabs)
  b=QVBoxLayout(self.discovery);b.addWidget(QLabel('DISCOVER'))
  self.hint=QLabel('Optional: send the most recent media title to AniList to find related titles.');self.hint.setWordWrap(True);b.addWidget(self.hint)
  recommend=QPushButton('Find recommendations');recommend.clicked.connect(self.recommend);b.addWidget(recommend)
  self.recs=QListWidget();self.recs.setWordWrap(True);self.recs.itemClicked.connect(self.open_recommendation)
  self.recs.itemDoubleClicked.connect(self.open_recommendation);b.addWidget(self.recs)
  self._ui_call.connect(lambda fn:fn())
  self.private.toggled.connect(self.privacy)
  self.animation=QVariantAnimation(self);self.animation.setDuration(400);self.animation.setEasingCurve(QEasingCurve.InOutSine);self.animation.valueChanged.connect(self.frame);self.animation.finished.connect(self.finished)
  self.timer=QTimer(self);self.timer.timeout.connect(self.refresh);self.timer.start(2000)
  self.refresh();self.fit()
  if self.bridge.enabled:QTimer.singleShot(350,self.recommend)
  self.snapshots=[panel.grab() for panel in (self.library,self.discovery)];self.library.hide();self.discovery.hide();self.show();self.raise_();self.animation.setStartValue(0.);self.animation.setEndValue(1.);self.animation.start()
 def fit(self):
  w,h=self.owner.width(),self.owner.height();self.setGeometry(0,0,w,h)
  hinge=max(50,int(h*.19));middle=int((h-hinge)*.57);self.hinge=hinge
  self.library.setGeometry(0,hinge,w,middle);self.discovery.setGeometry(0,hinge+middle,w,h-hinge-middle)
 def frame(self,v):self.progress=float(v);self.update()
 def finished(self):
  if self.closing:
   self.timer.stop();self.owner.media_page=None;self.hide();self.deleteLater()
   from inline_panel import reopen_blossom
   reopen_blossom(self.owner)
  else:self.ready=True;self.library.show();self.discovery.show();self.update()
 def fold(self):
  if self.closing:return
  self.closing=True;self.ready=False;self.snapshots=[panel.grab() for panel in (self.library,self.discovery)];self.library.hide();self.discovery.hide();self.animation.stop();self.animation.setStartValue(self.progress);self.animation.setEndValue(0.);self.animation.start()
 def paintEvent(self,e):
  if self.ready:return
  p=QPainter(self);p.setRenderHint(QPainter.Antialiasing);p.setClipRect(QRectF(0,self.hinge,self.width(),self.height()-self.hinge))
  w=self.width();z=0.;y=float(self.hinge);distance=max(500.,w*1.4)
  def project(x,yy,zz):
   f=distance/(distance+max(-distance*.7,zz));return QPointF(w/2+(x-w/2)*f,self.hinge+(yy-self.hinge)*f)
  for i,widget in enumerate((self.library,self.discovery)):
   length=widget.height();t=max(0.,min(1.,(self.progress-i*.10)/(1-i*.10)));angle=(-1 if i==0 else 1)*math.pi*(1-t)
   # Both panels remain clipped below the stationary dashboard hinge.
   yy=y+length*math.cos(angle);zz=z+length*math.sin(angle)
   quad=QPolygonF([project(0,y,z),project(w,y,z),project(w,yy,zz),project(0,yy,zz)])
   if math.cos(angle)>0 and length>0:
    pix=self.snapshots[i] if hasattr(self,'snapshots') else widget.grab();src=QPolygonF([QPointF(0,0),QPointF(pix.width(),0),QPointF(pix.width(),pix.height()),QPointF(0,pix.height())])
    transform=QTransform()
    if QTransform.quadToQuad(src,quad,transform):
     p.save();p.setTransform(transform);p.drawPixmap(0,0,pix);p.fillRect(QRectF(0,0,pix.width(),pix.height()),QColor(0,0,0,int(85*(1-t))));p.restore()
   else:p.setBrush(QColor('#201329'));p.setPen(QPen(QColor('#805071'),1));p.drawPolygon(quad)
   y,z=yy,zz
  p.end()
 def privacy(self,on):
  self.bridge.privacy(on)
  if not on:self.result=[];self.recs.clear()
  self.refresh()
  if on and not self.result:QTimer.singleShot(200,self.recommend)
 def refresh(self):
  active=self.bridge.current();self.status.setText((self.bridge.status+' • '+(active.get('source','Waiting for browser') if self.bridge.enabled else 'Privacy mode — tracking stopped')))
  for kind,widget in self.lists.items():
   old=widget.currentItem();key=old.data(Qt.UserRole) if old else None
   rows=self.bridge.library.recent(None if kind=='all' else kind) if self.bridge.enabled else []
   widget.clear()
   for row in rows:
    position=int(row['position']);detail=f'Progress {position}/{int(row["duration"])}' if row['source']=='AniList' and row['duration'] else f'Progress {position}' if row['source']=='AniList' else f'{position//60}:{position%60:02d}' if row['kind']=='anime' else f'Page {position}' if position else 'Page unknown'
    item=QListWidgetItem(f"{row['title']}  •  {row['part']}\n{row['source']}  •  {detail}");item.setData(Qt.UserRole,(row['url'],row['part']));widget.addItem(item)
    if key==item.data(Qt.UserRole):widget.setCurrentItem(item)
  if self.bridge.enabled and self.result:
   self.recs.clear()
   for title,url in self.result:
    item=QListWidgetItem(title);item.setData(Qt.UserRole,url);self.recs.addItem(item)
 def selected(self):
  item=self.tabs.currentWidget().currentItem();return item.data(Qt.UserRole) if item else None
 def resume(self):
  key=self.selected()
  if key and self.bridge.enabled and clean_url(key[0]):webbrowser.open(key[0])
 def remove(self):
  key=self.selected()
  if key:self.bridge.library.remove(*key);self.refresh()
 def clear(self):
  if QMessageBox.question(self,'Clear history','Delete all local media history?')==QMessageBox.Yes:self.bridge.privacy(False);self.private.setChecked(False);self.bridge.library.clear();self.refresh()
 def recommend(self):
  if not self.bridge.enabled or self.busy:return
  rows=self.bridge.library.recent()
  if not rows:self.hint.setText('Watch or read something first.');return
  self.busy=True;self.hint.setText('Analyzing your full library for recommendations...')
  titles={r['title'].casefold() for r in rows}
  unique_seeds=[];seen_s=set()
  for r in rows:
   k=r['title'].casefold()
   if k not in seen_s:
    seen_s.add(k);unique_seeds.append(r)
  pool=unique_seeds[:4]+random.sample(unique_seeds[4:],min(8,len(unique_seeds[4:]))) if len(unique_seeds)>4 else unique_seeds
  gql_url='https://'+'graphql.'+'anilist.'+'co'
  site_prefix='https://'+'anilist.'+'co/'
  def work():
   tally={};err=''
   query='query($title:String,$type:MediaType){Media(search:$title,type:$type){recommendations(sort:RATING_DESC,perPage:10){nodes{rating mediaRecommendation{title{romaji english} siteUrl isAdult}}}}}'
   hdrs={'Content-Type':'application/json','Accept':'application/json','User-Agent':'Mozilla/5.0 (X11; Linux x86_64) SakuraDashboard/1.0'}
   for seed in pool:
    try:
     req=urllib.request.Request(gql_url,data=json.dumps({'query':query,'variables':{'title':seed['title'],'type':seed['kind'].upper()}}).encode(),headers=hdrs)
     with urllib.request.urlopen(req,timeout=10) as response:data=json.load(response)
     nodes=(((data.get('data') or {}).get('Media') or {}).get('recommendations') or {}).get('nodes') or []
     for node in nodes:
      m=node.get('mediaRecommendation') or {};t=m.get('title') or {};title=t.get('english') or t.get('romaji')
      u=str(m.get('siteUrl',''))
      if title and title.casefold() not in titles and not m.get('isAdult') and u.startswith(site_prefix):
       entry=tally.setdefault(u,{'title':title,'url':u,'hits':0,'rating':0})
       entry['hits']+=1
       entry['rating']+=int(node.get('rating') or 0)
    except Exception as e:
     err=str(e)
   ranked=sorted(tally.values(),key=lambda x:(x['hits'],x['rating']),reverse=True)[:18]
   result=[(x['title'],x['url']) for x in ranked]
   def done():
    self.busy=False
    if self.bridge.enabled:self.result=result
    self.refresh()
    self.hint.setText(f'Matched across {len(pool)} titles in your library' if result else (f'AniList error: {err}' if err else 'No recommendations found yet.'))
   self._ui_call.emit(done)
  threading.Thread(target=work,daemon=True).start()
 def sync_anilist(self):
  user=self.anilist_user.text().strip()
  if not user or self.busy:
   if not user:self.status.setText('Enter your public AniList username first.')
   return
  try:
   self.anilist_cfg.parent.mkdir(parents=True,exist_ok=True)
   self.anilist_cfg.write_text(json.dumps({'username':user}))
  except Exception:pass
  if not self.bridge.enabled:
   self.private.setChecked(True)
  self.busy=True;self.anilist_btn.setEnabled(False);self.status.setText(f'Syncing AniList for {user}...')
  def work():
   imported=0;err=''
   try:
    query='query($u:String,$t:MediaType){MediaListCollection(userName:$u,type:$t){lists{entries{status progress updatedAt media{id siteUrl episodes chapters genres title{english romaji}}}}}}'
    for mtype in ('ANIME','MANGA'):
     req=urllib.request.Request('https://graphql.anilist.co',data=json.dumps({'query':query,'variables':{'u':user,'t':mtype}}).encode(),headers={'Content-Type':'application/json','Accept':'application/json','User-Agent':'Mozilla/5.0 (X11; Linux x86_64) SakuraDashboard/1.0'})
     with urllib.request.urlopen(req,timeout=15) as r:data=json.load(r)
     col=(data.get('data') or {}).get('MediaListCollection') or {}
     for lst in col.get('lists') or []:
      for entry in lst.get('entries') or []:
       m=entry.get('media') or {};t=m.get('title') or {}
       title=(t.get('english') or t.get('romaji') or '').strip()[:250]
       url=clean_url(m.get('siteUrl') or '')
       if not title or not url:continue
       prog=int(entry.get('progress') or 0)
       total=int((m.get('episodes') if mtype=='ANIME' else m.get('chapters')) or 0)
       st=str(entry.get('status') or '').replace('_',' ').title()
       unit='Ep' if mtype=='ANIME' else 'Ch'
       part=f'{st} ({unit} {prog}/{total})' if total else f'{st} ({unit} {prog})'
       self.bridge.library.record(dict(url=url,source='AniList',kind='anime' if mtype=='ANIME' else 'manga',title=title,part=part[:80],position=prog,duration=total,genres=','.join(str(g)[:40] for g in (m.get('genres') or [])[:12]),updated=float(entry.get('updatedAt') or time.time())))
       imported+=1
   except Exception as e:err=str(e)
   def done():
    self.busy=False;self.anilist_btn.setEnabled(True);self.refresh()
    self.status.setText(f'AniList sync failed: {err}' if err else f'Synced {imported} titles from AniList ({user})')
    if not err and imported:self.recommend()
   self._ui_call.emit(done)
  threading.Thread(target=work,daemon=True).start()
 def open_recommendation(self,item):
  url=str(item.data(Qt.UserRole) or '')
  raw_title=item.text().strip()
  title=urllib.parse.quote(raw_title)
  if self.bridge.enabled and url:
   if '/manga/' in url:
    target='https://'+'mangadex.'+'org/titles?q='+title
   else:
    target='https://'+'miruro.'+'cx/#sakura_find='+title
   self.hint.setText('Launching '+raw_title+' on Miruro...')
   if not QDesktopServices.openUrl(QUrl(target)):
    subprocess.Popen(['xdg-open', target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
