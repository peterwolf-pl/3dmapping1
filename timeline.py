"""Ripple sequence editor. Film trims use source frames, text spans use clip fractions."""
from show_effects import TRANSITIONS
from PySide6.QtWidgets import QCheckBox,QComboBox
from copy import deepcopy
from uuid import uuid4
from pathlib import Path
import math
import cv2 as cv
from PySide6.QtCore import Qt,QRect,QSignalBlocker
from PySide6.QtGui import QPainter,QColor,QImage,QPixmap
from PySide6.QtWidgets import (QWidget,QScrollArea,QHBoxLayout,QVBoxLayout,QLabel,
                               QDoubleSpinBox,QPushButton,QSlider)

def bounds(style,count):
    first=max(0,int(style.get("first",0)))
    if count>0: first=min(first,count-1)
    end=int(style.get("end",0)) or count
    if count>0: end=min(end,count)
    return first,max(first+1,end) if end else 0

def source_frame(style,count,offset=0):
    if style.get("freeze") is not None: return style["freeze"]
    a,b=bounds(style,count)
    if style.get("reverse"):
        if not b: raise ValueError("Brak długości filmu do odtwarzania wstecz.")
        return max(a,b-1-offset)
    return min(b-1,a+offset) if b else a+offset

def cut_video(style,count,index):
    a,b=bounds(style,count)
    back=style.get("reverse")
    cut=index+1 if back else index
    if not a<cut<b: raise ValueError("Ustaw głowicę wewnątrz filmu.")
    left,right=split_styles(style,((b-cut) if back else (cut-a))/(b-a))
    if back: left["first"],right["end"]=cut,cut
    else: left["end"],right["first"]=cut,cut
    return left,right

def split_styles(style,fraction):
    parts=[]
    for lo,hi in ((0,fraction),(fraction,1)):
        part=deepcopy(style)
        part["texts"]=[]
        for t in style["texts"]:
            a,b=t.get("span",[0,1])
            if min(b,hi)<=max(a,lo): continue
            item=deepcopy(t)
            item["span"]=[(max(a,lo)-lo)/(hi-lo),(min(b,hi)-lo)/(hi-lo)]
            part["texts"].append(item)
        parts.append(part)
    return parts

class Track(QWidget):
    def __init__(self,editor):
        super().__init__()
        self.ed=editor
        self.drag=None
        self.scrubbing=False
        self.setMouseTracking(True)
        self.setToolTip("Linijka: podgląd • środek klipu: kolejność • brzegi: przycięcie • pasek tekstu: czas napisu")

    def paintEvent(self,event):
        e=self.ed
        p=QPainter(self)
        p.fillRect(self.rect(),QColor("#10161e"))
        step=next(k for k in (1,2,5,10,30,60,120) if k*e.zoom.value()>=56)
        for sec in range(max(0,int(event.rect().left()/e.zoom.value()/step)*step),int(event.rect().right()/e.zoom.value())+1,step):
            x=round(sec*e.zoom.value())
            p.setPen(QColor("#344150"))
            p.drawLine(x,0,x,self.height())
            p.setPen(QColor("#b8c5d5"))
            p.drawText(x+3,16,f"{sec//60:02}:{sec%60:02}")
        for i,(start,dur) in enumerate(e.clips):
            r=e.rect(i)
            if not r.intersects(QRect(event.rect().x(),24,event.rect().width(),54)): continue
            s=e.o.clip_styles[i]
            p.save()
            p.setClipRect(r)
            p.fillRect(r,QColor("#225b72" if s.get("included",True) else "#41434a"))
            path=e.o.playlist[i]
            thumb=e.thumbs.get((path,s.get("freeze")),e.info[path][2])
            if thumb: p.drawPixmap(4+r.x(),28,thumb)
            p.fillRect(r.left()+6,28,17,17,QColor("#14212a"))
            p.setPen(QColor("#62ffba" if s.get("included",True) else "#ffffff"))
            p.drawRect(r.left()+6,28,16,16)
            if s.get("included",True):
                p.drawLine(r.left()+9,36,r.left()+13,40)
                p.drawLine(r.left()+13,40,r.left()+19,32)
            p.setPen(QColor("white"))
            prefix="STOP • " if s.get("freeze") is not None else "◀ " if s.get("reverse") else ""
            p.drawText(r.x()+53,45,prefix+Path(path).name)
            p.drawText(r.x()+53,65,f'{dur:.2f} s   {s.get("speed",1):g}×')
            p.setPen(QColor("#63ffd3" if i==e.o.queue.currentRow() else "#809bb0"))
            p.drawRect(r.adjusted(0,0,-1,-1))
            if s.get("transition","cut")!="cut":
                p.fillRect(r.right()-9,24,9,52,QColor("#e79b46"))
            p.restore()
            if r.width()>22:
                p.fillRect(r.left()+2,40,3,18,QColor("#99cdd9"))
                p.fillRect(r.right()-4,40,3,18,QColor("#99cdd9"))
            for j,t in enumerate(s["texts"]):
                box=e.rect(i,j)
                p.fillRect(box,QColor("#714e91"))
                if box.width()>18:
                    p.fillRect(box.left()+1,box.top()+4,2,18,QColor("#dbb8fa"))
                    p.fillRect(box.right()-3,box.top()+4,2,18,QColor("#dbb8fa"))
                p.setPen(QColor("white"))
                p.drawText(box.adjusted(5,0,-4,0),Qt.AlignVCenter|Qt.TextSingleLine,"T   "+t["text"])
        for j,title in enumerate(e.o.show_fx.titles):
            box=e.title_rect(j)
            p.fillRect(box,QColor("#197762"))
            p.setPen(QColor("#ffffff" if j==e.title_index else "#68cfbd"))
            p.drawRect(box.adjusted(0,0,-1,-1))
            p.drawText(box.adjusted(5,0,-4,0),Qt.AlignVCenter|Qt.TextSingleLine,"T+  "+title["layer"]["text"])
        if self.drag:
            p.setPen(QColor("#ffe08a"))
            p.drawLine(self.cursor_x,0,self.cursor_x,self.height())
        x=round(e.position*e.zoom.value())
        p.setPen(QColor("#ff8067"))
        p.drawLine(x,0,x,self.height())
        p.end()

    def mousePressEvent(self,event):
        e=self.ed
        x,y=event.position().toTuple()
        for idx in range(len(e.o.show_fx.titles)):
            box=e.title_rect(idx)
            if box.contains(int(x),int(y)):
                e.title_index=idx
                m=min(9,box.width()/3)
                edge=-1 if x-box.left()<m else 1 if box.right()-x<m else 0
                self.drag=(-1,idx,edge,x)
                self.cursor_x=int(x)
                self.update()
                return
        i=e.at(x/e.zoom.value())
        if i is None: return
        if 28<=y<=45 and 6<=x-e.rect(i).left()<=23:
            item=e.o.queue.item(i)
            item.setCheckState(Qt.Unchecked if item.checkState()==Qt.Checked else Qt.Checked)
            return
        e.o.pause()
        e.o.queue.setCurrentRow(i)
        if y<24:
            self.scrubbing=True
            e.o.safe(lambda:e.seek(i,x/e.zoom.value()-e.clips[i][0]))
            return
        j=-1 if y<80 else int((y-80)//30)
        if j>=len(e.o.clip_styles[i]["texts"]): return
        r=e.rect(i,j)
        if not r.contains(int(x),int(y)): return
        margin=min(9,r.width()/3)
        edge=-1 if x-r.left()<margin else 1 if r.right()-x<margin else 0
        self.cursor_x=int(x)
        self.drag=(i,j,edge,x)
        self.update()

    def mouseMoveEvent(self,event):
        e=self.ed
        x,y=event.position().toTuple()
        i=e.at(x/e.zoom.value())
        if self.scrubbing:
            if i is not None:
                e.o.safe(lambda:e.seek(i,x/e.zoom.value()-e.clips[i][0],True))
            return
        cursor=Qt.ArrowCursor
        if y<24: cursor=Qt.CrossCursor
        elif i is not None:
            j=-1 if y<80 else int((y-80)//30)
            if j<len(e.o.clip_styles[i]["texts"]):
                r=e.rect(i,j)
                if r.contains(int(x),int(y)):
                    cursor=Qt.SizeHorCursor if min(x-r.left(),r.right()-x)<min(9,r.width()/3) else Qt.OpenHandCursor
        self.setCursor(cursor)
        if self.drag:
            self.cursor_x=int(event.position().x())
            self.update()

    def mouseDoubleClickEvent(self,event):
        for j in range(len(self.ed.o.show_fx.titles)):
            if self.ed.title_rect(j).contains(event.pos()):
                self.drag=None
                self.ed.o.safe(lambda:self.ed.edit_title(j))
                return

    def mouseReleaseEvent(self,event):
        self.scrubbing=False
        if not self.drag: return
        i,j,edge,x=self.drag
        self.drag=None
        self.update()
        delta=(event.position().x()-x)/self.ed.zoom.value()
        if abs(delta)>.001:
            self.ed.o.safe(lambda:self.ed.edit(i,j,edge,delta,event.position().x()/self.ed.zoom.value()))

class Timeline(QWidget):
    def __init__(self,o,is_photo):
        super().__init__()
        self.o=o
        self.is_photo=is_photo
        self.info={}
        self.thumbs={}
        self.clips=[]
        self.position=0.
        layout=QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        bar=QHBoxLayout()
        layout.addLayout(bar)
        self.clock=QLabel("0.00 s")
        bar.addWidget(self.clock)
        for name,fn in [("▶",o.play),("Ⅱ",o.pause),("Podziel",self.split),("Reset cięcia",self.reset),("Tekst",o.edit_text)]:
            bar.addWidget(o.button(name,fn))
        edits=QHBoxLayout()
        layout.addLayout(edits)
        self.freeze_button=o.button("Stopklatka",self.freeze)
        self.reverse_button=o.button("Wstecz",self.reverse)
        self.reverse_button.setCheckable(True)
        edits.addWidget(self.freeze_button)
        edits.addWidget(o.button("Duplikuj",self.duplicate))
        edits.addWidget(self.reverse_button)
        edits.addStretch()
        self.title_index=-1
        self.title_y=110
        self.enabled=QCheckBox("Włączony")
        self.enabled.clicked.connect(self.toggle)
        edits.addWidget(self.enabled)
        self.transition=QComboBox()
        for code,name in TRANSITIONS.items(): self.transition.addItem(name,code)
        self.fade=QDoubleSpinBox()
        self.fade.setRange(.05,30)
        self.fade.setSingleStep(.1)
        self.fade.setSuffix(" s")
        self.transition.currentIndexChanged.connect(self.change_transition)
        self.fade.valueChanged.connect(self.change_transition)
        edits.addWidget(self.transition)
        edits.addWidget(self.fade)
        edits.addWidget(o.button("+ Napis",self.edit_title))
        edits.addWidget(o.button("Usuń napis",self.remove_title))
        self.speed=QDoubleSpinBox()
        self.speed.setRange(.1,8)
        self.speed.setSuffix(" ×")
        self.speed.setSingleStep(.1)
        self.speed.setKeyboardTracking(False)
        self.speed.valueChanged.connect(lambda v:o.safe(lambda:self.change_speed(v)))
        bar.addWidget(QLabel("Tempo"))
        bar.addWidget(self.speed)
        self.zoom=QSlider(Qt.Horizontal)
        self.zoom.setRange(2,240)
        self.zoom.setValue(42)
        self.zoom.valueChanged.connect(self.rebuild)
        bar.addWidget(QLabel("Zoom"))
        bar.addWidget(self.zoom,1)
        self.scroll=QScrollArea()
        self.scroll.setFixedHeight(170)
        self.track=Track(self)
        self.scroll.setWidget(self.track)
        layout.addWidget(self.scroll)
        o.queue.currentRowChanged.connect(self.sync)

    def probe(self,path):
        if path not in self.info:
            count,fps,pix=0,30.,None
            if self.is_photo(path):
                img=cv.imread(path,cv.IMREAD_REDUCED_COLOR_4)
            else:
                cap=cv.VideoCapture(path)
                try:
                    n=cap.get(cv.CAP_PROP_FRAME_COUNT)
                    rate=cap.get(cv.CAP_PROP_FPS)
                    if math.isfinite(n) and n>0: count=int(n)
                    if 1<=rate<=240: fps=rate
                    _,img=cap.read()
                finally: cap.release()
            if img is not None:
                data=cv.resize(img,(44,44))
                pix=QPixmap.fromImage(QImage(data.data,44,44,132,QImage.Format_BGR888).copy())
            self.info[path]=(count,fps,pix)
        return self.info[path]

    def sync(self,*args):
        i=self.o.queue.currentRow()
        with QSignalBlocker(self.speed):
            valid=0<=i<len(self.o.playlist)
            style=self.o.clip_styles[i] if valid else {}
            for widget in (self.enabled,self.transition,self.fade): widget.setEnabled(valid)
            self.enabled.setChecked(valid and style.get("included",True))
            with QSignalBlocker(self.transition),QSignalBlocker(self.fade):
                self.transition.setCurrentIndex(self.transition.findData(style.get("transition","cut")))
                self.fade.setValue(style.get("fade_ms",800)/1000)
            movie=valid and not self.o.is_still(i)
            self.speed.setEnabled(movie)
            self.reverse_button.setEnabled(movie)
            self.reverse_button.setChecked(bool(movie and self.o.clip_styles[i].get("reverse")))
            self.freeze_button.setEnabled(movie)
            self.speed.setValue(self.o.clip_styles[i].get("speed",1) if valid else 1)
        self.track.update()

    def rebuild(self,*args):
        if self.isHidden(): return
        self.clips=[]
        start=0.
        height=142
        for i,path in enumerate(self.o.playlist):
            s=self.o.clip_styles[i]
            count,fps,_=self.probe(path)
            a,b=bounds(s,count)
            frozen=s.get("freeze")
            if frozen is not None and (path,frozen) not in self.thumbs:
                cap=cv.VideoCapture(path)
                try:
                    cap.set(cv.CAP_PROP_POS_FRAMES,frozen)
                    ok,img=cap.read()
                    if ok:
                        data=cv.resize(img,(44,44))
                        self.thumbs[path,frozen]=QPixmap.fromImage(QImage(data.data,44,44,132,QImage.Format_BGR888).copy())
                finally: cap.release()
            dur=self.o.photo_duration(i) if self.o.is_still(i) else ((b-a)/fps/s.get("speed",1) if b else 1.)
            self.clips.append((start,dur))
            start+=dur
            height=max(height,80+30*len(s["texts"]))
        self.title_y=max(80,height-62,max((80+30*len(s["texts"]) for s in self.o.clip_styles),default=80))
        height=max(height,self.title_y+30*len(self.o.show_fx.titles))
        start=max([start]+[v["start"]+v["length"] for v in self.o.show_fx.titles])
        self.track.resize(min(16777215,max(self.scroll.viewport().width(),math.ceil(start*self.zoom.value())+25)),height)
        self.sync()
        self.mark()

    def mark(self):
        if self.isHidden(): return
        i=self.o.clip_index
        if 0<=i<len(self.clips):
            start,dur=self.clips[i]
            self.position=start+min(dur,self.o.elapsed_clip())
        else: self.position=0.
        self.clock.setText(f"{self.position:.2f} s")
        if self.o.timer.isActive():
            self.scroll.ensureVisible(round(self.position*self.zoom.value()),30,40,0)
        self.track.update()

    def rect(self,i,j=-1):
        a,d=self.clips[i]
        l,r=(0,1) if j<0 else self.o.clip_styles[i]["texts"][j].get("span",[0,1])
        return QRect(round((a+d*l)*self.zoom.value()),24 if j<0 else 80+j*30,
                     max(1,round(d*(r-l)*self.zoom.value())-2),52 if j<0 else 26)

    def at(self,t):
        return next((i for i,(a,d) in enumerate(self.clips) if a<=t<a+d),None)

    def seek(self,i,seconds,reuse=False):
        o=self.o
        if i not in o.included_rows(): return o.say("Pozycja wyłączona.")
        if not reuse or o.clip_index!=i: o.select_clip(i)
        o.finished=False
        o.still_elapsed=seconds
        if o.cap is not None:
            style=o.clip_styles[i]
            offset=int(seconds*o.fps*style.get("speed",1))
            o.read_at(source_frame(style,o.frame_count(),offset))
        self.mark()
        if o.H is not None:
            o.mode="media"
            o.render(o.frame,preview_only=True)
            o.tabs.setCurrentWidget(o.preview)
        else:
            from effects_ui import cache_layers,draw_layers
            frame=o.framed(o.frame,i)
            h,w=frame.shape[:2]
            layers=cache_layers((w,h),o.clip_styles[i]["texts"])
            o.asset.set_frame(draw_layers(frame,layers,seconds,self.clips[i][1]))
            o.tabs.setCurrentWidget(o.asset)

    def changed(self,i):
        self.o.clear_effect_cache()
        self.o.refresh_queue(i)
        self.seek(i,0)

    def change_speed(self,v):
        self.o.pause()
        i=self.o.queue.currentRow()
        if i>=0:
            self.o.clip_styles[i]["speed"]=v
            self.changed(i)

    def reset(self):
        self.o.pause()
        i=self.o.queue.currentRow()
        if i>=0:
            self.o.clip_styles[i].update(first=0,end=0,speed=1.)
            self.changed(i)

    def edit(self,i,j,edge,delta,drop):
        if i==-1:
            t=self.o.show_fx.titles[j]
            if edge<0:
                delta=max(-t["start"],min(t["length"]-.05,delta))
                t["start"]+=delta
                t["length"]-=delta
            elif edge>0: t["length"]=max(.05,t["length"]+delta)
            else: t["start"]=max(0,t["start"]+delta)
            self.update_titles()
            return
        o=self.o
        o.pause()
        s=o.clip_styles[i]
        dur=self.clips[i][1]
        if j>=0:
            t=s["texts"][j]
            l,r=t.get("span",[0,1])
            x=delta/dur
            if edge<0: l=max(0,min(r-.001,l+x))
            elif edge>0: r=min(1,max(l+.001,r+x))
            else:
                shift=max(-l,min(1-r,x))
                l+=shift
                r+=shift
            t["span"]=[l,r]
        elif not edge:
            dest=self.at(drop)
            if dest is None: dest=0 if drop<0 else len(self.clips)-1
            if i==dest: return
            current=o.clip_styles[o.clip_index] if o.clip_index>=0 else None
            for seq in (o.playlist,o.clip_styles): seq.insert(dest,seq.pop(i))
            o.clip_index=next((k for k,v in enumerate(o.clip_styles) if v is current),-1)
            o.refresh_queue(dest)
            return
        elif o.is_still(i):
            s["photo_seconds"]=max(1,min(3600,round(dur+edge*delta)))
        else:
            count,fps,_=self.info[o.playlist[i]]
            if not count: raise ValueError("Brak informacji o długości filmu.")
            a,b=bounds(s,count)
            n=round(delta*fps*s.get("speed",1))
            if s.get("reverse"): edge,n=-edge,-n
            if edge<0: s["first"]=max(0,min(b-1,a+n))
            else: s["end"]=min(count,max(a+1,b+n))
        self.changed(i)

    def split(self):
        o=self.o
        o.pause()
        i=o.clip_index
        if not 0<=i<len(self.clips): return
        dur=self.clips[i][1]
        pos=o.elapsed_clip()
        s=o.clip_styles[i]
        if o.is_still(i):
            n=round(pos)
            if not 0<n<dur: return o.say("Ustaw głowicę przynajmniej sekundę od obu końców zdjęcia.")
            left,right=split_styles(s,n/dur)
            left["photo_seconds"],right["photo_seconds"]=n,dur-n
        else:
            if o.elapsed_clip()<=0: return o.say("Ustaw głowicę wewnątrz filmu.")
            left,right=cut_video(s,self.info[o.playlist[i]][0],o.frame_index)
        o.playlist.insert(i+1,o.playlist[i])
        o.clip_styles[i:i+1]=[left,right]
        self.changed(i+1)

    def duplicate(self):
        o=self.o
        i=o.queue.currentRow()
        if i<0: return
        o.pause()
        copy=deepcopy(o.clip_styles[i])
        for t in copy["texts"]: t["link"]=uuid4().hex
        o.playlist.insert(i+1,o.playlist[i])
        o.clip_styles.insert(i+1,copy)
        if o.clip_index>i: o.clip_index+=1
        self.changed(i+1)

    def reverse(self):
        o=self.o
        i=o.queue.currentRow()
        if i<0 or o.is_still(i): return
        if not self.info[o.playlist[i]][0]:
            self.sync()
            return o.say("Brak informacji o długości filmu.")
        o.pause()
        style=o.clip_styles[i]
        style["reverse"]=not style.get("reverse")
        self.changed(i)

    def freeze(self):
        o=self.o
        o.pause()
        i=o.clip_index
        if i<0 or i!=o.queue.currentRow() or o.is_still(i):
            return o.say("Kliknij linijkę czasu nad klatką filmu.")
        style=o.clip_styles[i]
        n=o.frame_index
        count=o.frame_count()
        a,b=bounds(style,count)
        if not a<=n<b: raise ValueError("Nie można ustalić klatki źródłowej.")
        progress=(b-1-n if style.get("reverse") else n-a)/(b-a)
        frozen=deepcopy(style)
        frozen.update(freeze=n,reverse=False,first=0,end=0,speed=1.,photo_seconds=o.still_seconds.value())
        frozen["texts"]=[]
        for t in style["texts"]:
            lo,hi=t.get("span",[0,1])
            if lo<=progress<hi:
                frozen["texts"].append(dict(deepcopy(t),link=uuid4().hex,span=[0,1],enter="none",exit="none"))
        if n==source_frame(style,count):
            parts=[frozen,style]
            selected=i
        else:
            left,right=cut_video(style,count,n)
            parts=[left,frozen,right]
            selected=i+1
        o.playlist[i:i+1]=[o.playlist[i]]*len(parts)
        o.clip_styles[i:i+1]=parts
        self.changed(selected)
        o.say(f"Stopklatka {n+1}. Ustaw czas tak jak dla zdjęcia.")

    def duration(self,i):
        if self.o.is_still(i): return self.o.photo_duration(i)
        n,fps,_=self.probe(self.o.playlist[i])
        style=self.o.clip_styles[i]
        a,b=bounds(style,n)
        return (b-a)/fps/style.get("speed",1) if b else 1.

    def start_time(self,i):
        if not self.isHidden() and i<len(self.clips): return self.clips[i][0]
        return sum(self.duration(j) for j in range(i))

    def toggle(self,checked):
        row=self.o.queue.currentRow()
        if row>=0:
            self.o.queue.item(row).setCheckState(Qt.Checked if checked else Qt.Unchecked)
            self.sync()

    def change_transition(self,*args):
        row=self.o.queue.currentRow()
        if row<0: return
        self.o.clip_styles[row].update(transition=self.transition.currentData(),fade_ms=round(self.fade.value()*1000))
        self.o.show_fx.clear()
        self.track.update()
        if self.o.H is not None and self.o.mode=="media" and self.o.frame is not None and not self.o.timer.isActive():
            self.o.safe(lambda:self.o.render(self.o.frame,preview_only=True))

    def title_rect(self,j):
        title=self.o.show_fx.titles[j]
        return QRect(round(title["start"]*self.zoom.value()),self.title_y+30*j,
                     max(3,round(title["length"]*self.zoom.value())),26)

    def update_titles(self):
        o=self.o
        o.show_fx.clear()
        self.rebuild()
        if o.H is not None and o.mode=="media" and o.frame is not None and not o.timer.isActive():
            o.render(o.frame,preview_only=True)

    def edit_title(self,j=None):
        from effects_ui import TextDialog
        from mapping import project
        o=self.o
        start=self.position
        old=o.show_fx.titles[j] if j is not None else None
        layer=old["layer"] if old else dict(space="projector",enter="fade",exit="fade")
        corners=project(o.cal_quad,o.H) if o.H is not None else None
        d=TextDialog([layer],o.framed(o.frame,o.clip_index),o,o.size,corners,standalone=True)
        d.restore_guides(o.guide_settings)
        if d.exec()!=d.DialogCode.Accepted: return
        o.guide_settings=d.guide_settings()
        layer=d.result_settings()[0]
        if old is not None: old["layer"]=layer
        else:
            if o.timer.isActive(): start=self.position
            o.show_fx.titles.append(dict(start=start,length=5.,layer=layer))
            self.title_index=len(o.show_fx.titles)-1
        self.update_titles()
        if self.title_index>=0:
            self.scroll.ensureVisible(self.title_rect(self.title_index).left(),self.title_rect(self.title_index).center().y())

    def remove_title(self):
        if 0<=self.title_index<len(self.o.show_fx.titles):
            self.o.show_fx.titles.pop(self.title_index)
            self.title_index=-1
            self.update_titles()
