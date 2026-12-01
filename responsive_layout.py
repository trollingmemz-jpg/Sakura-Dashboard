"""Adaptive dashboard layout in actual widget coordinates, with matching hit regions."""
from PySide6.QtCore import Qt,QRectF,QPointF
from PySide6.QtGui import QPainter,QColor,QFont,QLinearGradient,QPen
import time
from live_lyrics import paint_lyrics
def draw_fitted_text(p, rect, value, size, color='#f5d9ef', align=Qt.AlignLeft, weight=400, marquee=None):
 # Map the slot into widget coordinates; never stretch glyphs with the layout.
 target=p.worldTransform().mapRect(rect)
 if target.width()<1 or target.height()<1:return
 scale=min(target.width()/max(1,rect.width()),target.height()/max(1,rect.height()))
 preferred=max(10,round(size*scale))
 p.save();p.resetTransform();p.setClipRect(target,Qt.ClipOperation.IntersectClip)
 f=QFont('Sans Serif');f.setWeight(QFont.Weight(weight));s=str(value)
 pixels=preferred
 while pixels>1:
  f.setPixelSize(pixels);p.setFont(f);metrics=p.fontMetrics()
  if metrics.height()<=target.height():break
  pixels-=1
 if marquee is None:
  floor=max(10,round(pixels*.72))
  while pixels>floor and metrics.horizontalAdvance(s)>target.width():
   pixels-=1;f.setPixelSize(pixels);p.setFont(f);metrics=p.fontMetrics()
  s=metrics.elidedText(s,Qt.ElideRight,max(1,int(target.width())))
 p.setPen(QColor(color))
 width=metrics.horizontalAdvance(s)
 if marquee is not None and width>target.width():
  distance=width-target.width()
  travel=distance/38.;phase=marquee%(travel*2+3.)
  offset=0. if phase<1.5 else min(distance,(phase-1.5)*38.) if phase<1.5+travel else distance if phase<3.+travel else max(0.,distance-(phase-3.-travel)*38.)
  p.drawText(QRectF(target.x()-offset,target.y(),width+4,target.height()),Qt.AlignVCenter|Qt.AlignLeft,s)
 else:p.drawText(target,Qt.AlignVCenter|align,s)
 p.restore()

def track_elapsed(o,title):
 now=time.monotonic()
 if getattr(o,'_marquee_title',None)!=title:
  o._marquee_title=title;o._marquee_start=now
 return now-o._marquee_start

def draw_square_art(p, rect, art):
 target=p.worldTransform().mapRect(rect)
 side=min(target.width(),target.height())
 if side<1:return
 square=QRectF(target.center().x()-side/2,target.center().y()-side/2,side,side)
 p.save();p.resetTransform()
 p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,True)
 if art.isNull():p.fillRect(square,QColor('#39253e'))
 else:
  ratio=min(side/art.width(),side/art.height());aw=art.width()*ratio;ah=art.height()*ratio
  p.drawImage(QRectF(square.center().x()-aw/2,square.center().y()-ah/2,aw,ah),art)
 p.restore()

def paint_responsive(o):
 p=QPainter(o);p.setRenderHint(QPainter.Antialiasing)
 w,h=o.width(),o.height();portrait=w<h;pad=max(12,min(w,h)*.045)
 accent=o.accent;g=QLinearGradient(0,0,w,h);g.setColorAt(0,QColor('#100b20'));g.setColorAt(1,accent.darker(430));p.fillRect(o.rect(),g)
 o.hit_regions={}
 def text(x,y,ww,hh,s,size,color='#f5d9ef',align=Qt.AlignLeft):
  draw_fitted_text(p,QRectF(x,y,ww,hh),s,size,color,align)
 def button(x,y,ww,hh,label,action):
  r=QRectF(x,y,ww,hh);text(x+4,y,ww-8,hh,label,min(18,hh*.55),accent,Qt.AlignHCenter);o.hit_regions[action]=r
 def stats(x,y,ww,hh):
  import re
  gpu=str(o.stats[3]);match=re.match(r'\s*(\d+(?:\.\d+)?)\s*/\s*(.*)',gpu)
  gpu_pct=float(match.group(1)) if match else float(gpu.rstrip('%')) if gpu.rstrip('%').replace('.','',1).isdigit() else None
  gpu_temp=match.group(2) if match else '—'
  entries=[('CPU',o.stats[0],str(o.stats[2])),('GPU',gpu_pct,gpu_temp),('MEMORY',o.stats[1],'')]
  row=min(hh/3, max(42,min(100,h*.105)))
  for i,(label,val,detail) in enumerate(entries):
   yy=y+i*row
   label_size=max(10,min(19,row*.23));value_size=max(12,min(29,row*.35))
   text(x,yy,ww*.43,row*.43,label,label_size,'#c393cc')
   reading=(f'{val:.0f}%' if val is not None else '—')+('  •  '+detail if detail and detail!='—' else '')
   text(x+ww*.43,yy,ww*.57,row*.43,reading,value_size,align=Qt.AlignRight)
   bar=QRectF(x,yy+row*.60,ww,max(1.5,min(3,row*.045)))
   p.setPen(Qt.NoPen);p.setBrush(QColor('#352b40'));p.drawRoundedRect(bar,3,3)
   if val is not None:
    p.setBrush(accent);p.drawRoundedRect(QRectF(bar.x(),bar.y(),bar.width()*max(0,min(100,val))/100,bar.height()),3,3)
 title,artist=o.now_playing()
 text(pad,pad,w*.5-pad,40,'桜 / SAKURA',min(25,w*.055),accent)
 with o.editor.section(p,'clock',QRectF(w*.5,pad,w*.5-pad,40)):
  text(w*.5,pad,w*.5-pad,40,time.strftime('%H:%M'),min(38,w*.075),align=Qt.AlignRight)
 date_width=w*.5-pad
 with o.editor.section(p,'date',QRectF(w*.5,pad+39,date_width,25)):
  date=time.strftime('%A  •  %d %B' if date_width>=230 else '%a  •  %d %b')
  text(w*.5,pad+39,date_width,25,date,16,'#a982b5',Qt.AlignRight)
 top=pad+72;bottom=h-pad-48;space=max(100,bottom-top)
 unit=max(.65,min(1.45,h/720))
 lyrics=getattr(o,'lyrics_window',None)
 notice=getattr(o,'notifications',None)
 active=bool(notice and (notice.visible() or o.editor.active))
 reserve=active and not o.editor.has_custom('notifications')
 cap_h=min(100,max(32,space*.19))
 cap_gap=min(12,space*.025)
 cap_y=bottom-30-cap_h
 cap_rect=None
 if portrait:
  aw=min(w-2*pad,space*.37,420);ax=(w-aw)/2;ay=top
  tx=pad;ty=ay+aw+8;tw=w-2*pad
  sy=ty+max(110,170*unit);sh=max(45,(bottom-sy)*.58);sx=pad;sw=tw
  vy=sy+sh+4;vh=max(0,bottom-vy-38);vx=pad;vw=tw
 else:
  aw=min(space*.52,w*.23);ax=pad;ay=top
  tx=ax+aw+pad;ty=top;tw=max(50,w*.61-tx)
  sx=w*.64;sy=top;sw=w-pad-sx;sh=space*.70
  vx=pad;vy=top+max(aw,170*unit)+16;vw=w*.59-pad;vh=max(0,bottom-vy-38)
 with o.editor.section(p,'artwork',QRectF(ax,ay,aw,aw)) as artwork_map:
  draw_square_art(p,QRectF(ax,ay,aw,aw),o.art)
 with o.editor.section(p,'track',QRectF(tx,ty,tw,96*unit)) as track_map:
  draw_fitted_text(p,QRectF(tx,ty,tw,57*unit),title,44*unit,weight=600,marquee=track_elapsed(o,title))
  draw_fitted_text(p,QRectF(tx,ty+59*unit,tw,34*unit),artist,27*unit,'#c393cc')
 with o.editor.section(p,'playback',QRectF(tx,ty+98*unit,tw,68*unit)) as playback_map:
  bw=min(48*unit,max(1,(tw-12)/3))
  for i,(label,action) in enumerate([('‹','previous'),('Ⅱ' if o.playing() else '▶','toggle'),('›','next')]):button(tx+i*(bw+6),ty+98*unit,bw,36*unit,label,action)
  device_rect=QRectF(tx,ty+137*unit,tw,29*unit)
  draw_fitted_text(p,device_rect,o.spotify_device_label(),18*unit,accent)
  o.hit_regions['connections']=device_rect
 for action in ('previous','toggle','next','connections'):
  if action in o.hit_regions:o.hit_regions[action]=playback_map.mapRect(o.hit_regions[action])
 if active:
  if portrait or lyrics:
   if reserve and portrait and sy+sh>cap_y-cap_gap:sh=max(1,cap_y-cap_gap-sy);vy=sy+sh+4
   if reserve:vh=max(0,min(vh,cap_y-cap_gap-vy))
   cap_rect=QRectF(vx,cap_y,vw,cap_h)
  else:
   if reserve:sh=max(1,min(sh,cap_y-cap_gap-sy))
   cap_rect=QRectF(sx,cap_y,sw,cap_h)
 if lyrics:
  if portrait:
   with o.editor.section(p,'lyrics',QRectF(sx,sy,sw,sh*.56)):
    paint_lyrics(p,lyrics,QRectF(sx,sy,sw,sh*.56),accent)
   with o.editor.section(p,'resources',QRectF(sx,sy+sh*.56,sw,sh*.44)):
    stats(sx,sy+sh*.56,sw,sh*.44)
  else:
   lyric_h=space*.52
   with o.editor.section(p,'lyrics',QRectF(sx,sy,sw,lyric_h)):
    paint_lyrics(p,lyrics,QRectF(sx,sy,sw,lyric_h),accent)
   rh=max(45,min(space*.36,bottom-sy-lyric_h-pad*.4-30))
   with o.editor.section(p,'resources',QRectF(sx,sy+lyric_h+pad*.4,sw,rh)):
    stats(sx,sy+lyric_h+pad*.4,sw,rh)
 else:
  with o.editor.section(p,'resources',QRectF(sx,sy,sw,sh)):
   stats(sx,sy,sw,sh)
 with o.editor.section(p,'visualiser',QRectF(vx,vy,vw,vh)) as visualiser_map:
  if vh>8:
   for i,b in enumerate(o.bars):
    bh=max(2,min(1,b)*vh);p.setPen(Qt.NoPen);c=QColor(accent);c.setAlpha(185);p.setBrush(c);p.drawRoundedRect(QRectF(vx+i*vw/80,vy+vh-bh,max(1,vw/80*.38),bh),2,2)
 game=o.sync_status.get('detected_game','Desktop');voice=o.discord.state.get('channel','')
 text(pad,bottom-30,w-2*pad,24,('Game: '+game if game!='Desktop' else '')+('  •  Voice: '+voice if voice else ''),12,'#a982b5')
 from bloom import paint_settings_petal
 o.hit_regions['settings']=o.settings_hit=paint_settings_petal(p,w-pad-18,h-pad-18,18,accent)
 if notice:
  notice.paint(p,cap_rect if cap_rect is not None else QRectF(),accent,o.editor)
 o.editor.overlay(p,accent)
 p.end()
