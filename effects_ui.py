"""Qt editors and cached source-space text rasterization."""
from panels import setup_dialog
from guides import grid_lines,paint_guides
import math
from uuid import uuid4
from copy import deepcopy
from PySide6.QtWidgets import QDoubleSpinBox, QScrollArea, QWidget
from PySide6.QtCore import QPointF, QTimer, QElapsedTimer
from PySide6.QtGui import QTransform, QPen, QPolygonF
from clip_effects import unit_quad, valid_pins
from pathlib import Path
import cv2 as cv
import numpy as np
from PySide6.QtCore import Qt,QRectF
from PySide6.QtGui import QColor,QImage,QPixmap,QPainter,QFont
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QCheckBox,QComboBox,
    QPushButton,QSpinBox,QListWidget,QListWidgetItem,QLabel,QColorDialog,QDialogButtonBox,
    QMessageBox,QFontComboBox,QPlainTextEdit)
from clip_effects import normalize_light,normalize_text,default_text,build_light,protected_mask

MODES=[("solid","Jednolity kolor"),("halo","Poświata od krawędzi"),("outer","Gradient od zewnątrz"),
       ("vertical","Gradient pionowy"),("horizontal","Gradient poziomy"),("diagonal","Gradient pod kątem"),
       ("radial","Gradient radialny"),("vignette","Odwrócony gradient radialny")]
PRESETS=[
    ("Własne",None),
    ("Ciepłe światło",dict(mode="solid",color="#ffdbad",color2="#000000",intensity=35)),
    ("Złota poświata",dict(mode="halo",color="#ffc16b",color2="#000000",intensity=60,reach=30)),
    ("Zimny błękit",dict(mode="halo",color="#7caaff",color2="#000000",intensity=45,reach=40)),
    ("Teatralny fiolet",dict(mode="vertical",color="#723dba",color2="#080313",intensity=50)),
    ("Światło od dołu",dict(mode="vertical",color="#000000",color2="#ffe5bc",intensity=70)),
    ("Biel techniczna",dict(mode="solid",color="#ffffff",color2="#000000",intensity=30)),
]

def pixmap(frame):
    rgb=cv.cvtColor(frame,cv.COLOR_BGR2RGB); h,w=rgb.shape[:2]
    return QPixmap.fromImage(QImage(rgb.data,w,h,rgb.strides[0],QImage.Format.Format_RGB888).copy())

def scaled_size(size,max_w=600,max_h=290):
    w,h=size; factor=min(max_w/w,max_h/h,1.)
    return max(2,round(w*factor)),max(2,round(h*factor))

def color_button(button,color):
    button.setText(color)
    c=QColor(color)
    button.setStyleSheet(f"background:{color};color:{'#000000' if c.lightness()>135 else '#ffffff'};padding:6px;")

def color_pick(parent,button,update):
    c=QColorDialog.getColor(QColor(button.text()),parent)
    if c.isValid(): color_button(button,c.name()); update()

def spin(lo,hi,value,suffix=""):
    w=QSpinBox(); w.setRange(lo,hi); w.setValue(value); w.setSuffix(suffix)
    return w

def dialog_buttons(dialog,layout):
    buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept); buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)

class LightDialog(QDialog):
    def __init__(self,playlist,styles,row,size,corners,parent=None):
        super().__init__(parent)
        self.setWindowTitle("Oświetlenie peryferii")
        outer,root=setup_dialog(self)
        self.original_size=size
        self.original_corners=corners
        e=normalize_light(styles[row]["light"])
        self.preview=QLabel(self.panels.stage)
        self.panels.heading("Oświetlenie peryferii")
        self.panels.hint("Podgląd pokazuje kształt maski i światło poza nią.")
        form=QFormLayout(); root.addLayout(form)
        self.enabled=QCheckBox("Włącz oświetlenie"); self.enabled.setChecked(e["enabled"]); form.addRow(self.enabled)
        self.preset=QComboBox()
        for name,_ in PRESETS: self.preset.addItem(name)
        form.addRow("Preset",self.preset)
        self.mode=QComboBox()
        for code,label in MODES: self.mode.addItem(label,code)
        self.mode.setCurrentIndex(self.mode.findData(e["mode"])); form.addRow("Gradient",self.mode)
        self.colors={}
        for key,label in (("color","Kolor A"),("color2","Kolor B")):
            b=QPushButton(); self.colors[key]=b; color_button(b,e[key])
            b.clicked.connect(lambda checked=False,b=b:color_pick(self,b,self.update_preview))
            form.addRow(label,b)
        self.controls={}
        for k,label,lo,hi,suffix in (("intensity","Natężenie",0,100,"%"),("reach","Zasięg halo / radialny",1,100,"%"),
                                     ("softness","Wygładzenie gradientu",0,100,"%"),("angle","Kąt gradientu",0,360,"°"),
                                     ("guard","Margines ochronny",0,100," px")):
            b=spin(lo,hi,e[k],suffix); self.controls[k]=b; form.addRow(label,b)
            b.valueChanged.connect(self.update_preview)
        self.panels.heading("Zastosuj do plików")
        self.targets=QListWidget(); self.targets.setFixedHeight(180)
        for i,path in enumerate(playlist):
            item=QListWidgetItem(f"{i+1:02d}  {Path(path).name}")
            item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if i==row else Qt.CheckState.Unchecked)
            self.targets.addItem(item)
        root.addWidget(self.targets)
        buttons=QHBoxLayout(); root.addLayout(buttons)
        for title,check in (("Zaznacz wszystkie",True),("Odznacz wszystkie",False)):
            b=QPushButton(title); b.clicked.connect(lambda checked=False,c=check:self.check_all(c)); buttons.addWidget(b)
        dialog_buttons(self,outer)
        self.panels.stage.resized.connect(self.update_preview)
        self.enabled.toggled.connect(self.update_preview); self.mode.currentIndexChanged.connect(self.update_preview)
        self.preset.currentIndexChanged.connect(self.use_preset)
        self.update_preview()
    def check_all(self,checked):
        for i in range(self.targets.count()):
            self.targets.item(i).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
    def effect(self):
        return normalize_light(dict(enabled=self.enabled.isChecked(),mode=self.mode.currentData(),
            **{k:b.text() for k,b in self.colors.items()},**{k:b.value() for k,b in self.controls.items()}))
    def use_preset(self,i):
        values=PRESETS[i][1]
        if values is None: return
        self.enabled.setChecked(True)
        self.mode.setCurrentIndex(self.mode.findData(values["mode"]))
        for k,b in self.colors.items():
            if k in values: color_button(b,values[k])
        for k,b in self.controls.items():
            if k in values: b.setValue(values[k])
        self.update_preview()
    def update_preview(self,*args):
        self.size_px=self.panels.stage.fit(self.original_size)
        w,h=self.size_px
        self.corners=(np.asarray(self.original_corners)*np.divide(self.size_px,self.original_size)
                      if self.original_corners is not None else np.float32([[w*.32,h*.12],[w*.68,h*.12],[w*.68,h*.88],[w*.32,h*.88]]))
        e=self.effect()
        e["guard"]=round(e["guard"]*self.size_px[0]/self.original_size[0])
        im=build_light(self.size_px,self.corners,e)
        cv.fillConvexPoly(im,np.rint(self.corners).astype(np.int32),(44,48,54))
        cv.polylines(im,[np.rint(self.corners).astype(np.int32)],True,(190,190,190),1)
        self.panels.stage.display(self.preview,pixmap(im))
    def result_settings(self):
        return self.effect(),[i for i in range(self.targets.count()) if self.targets.item(i).checkState()==Qt.CheckState.Checked]
    def accept(self):
        if not self.result_settings()[1]:
            QMessageBox.warning(self,"Oświetlenie","Zaznacz co najmniej jedną pozycję."); return
        super().accept()

def box(t,w,h):
    return QRectF(t["x"]*w/100,t["y"]*h/100,t["width"]*w/100,t["height"]*h/100)

def rotation(rect,angle):
    center=rect.center()
    return QTransform().translate(center.x(),center.y()).rotate(angle).translate(-center.x(),-center.y())

def corners(r):
    return [r.topLeft(),r.topRight(),r.bottomRight(),r.bottomLeft()]

def stretch(r,t):
    c=r.center()
    return (QTransform().translate(c.x(),c.y()).scale(t["stretch_x"]/100,t["stretch_y"]/100)
            .translate(-c.x(),-c.y()) * rotation(r,t["rotation"]))

def text_transform(r,t):
    base=stretch(r,t)
    if t["pins"]==unit_quad(): return base
    dest=QPolygonF([QPointF(r.x()+u*r.width(),r.y()+v*r.height()) for u,v in t["pins"]])
    warp=QTransform()
    if not QTransform.quadToQuad(QPolygonF(corners(r)),dest,warp): return base
    return warp * base

def make_text_overlay(size,texts,space="mapped"):
    """Render text once into a transparent source-space canvas, then cache its occupied ROI."""
    w,h=size
    texts=[t for t in texts if t.get("space","mapped")==space]
    if not texts: return None
    image=QImage(w,h,QImage.Format.Format_RGBA8888); image.fill(Qt.GlobalColor.transparent)
    p=QPainter(image)
    try:
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing,True)
        p.setRenderHint(QPainter.RenderHint.Antialiasing,True)
        for raw in texts:
            t=normalize_text(raw)
            if not t["text"]: continue
            rect=box(t,w,h)
            p.save()
            p.setTransform(text_transform(rect,t))
            p.setClipRect(rect)
            if t["background"]:
                c=QColor(t["bg_color"]); c.setAlphaF(t["bg_opacity"]/100); p.fillRect(rect,c)
            font=QFont(t["font"]); font.setPixelSize(max(1,round(t["size"]*h/1080)))
            font.setBold(t["bold"]); font.setItalic(t["italic"]); p.setFont(font)
            c=QColor(t["color"]); c.setAlphaF(t["opacity"]/100); p.setPen(c)
            align={"left":Qt.AlignmentFlag.AlignLeft,"center":Qt.AlignmentFlag.AlignHCenter,
                   "right":Qt.AlignmentFlag.AlignRight}[t["align"]]
            flags=(align|Qt.AlignmentFlag.AlignTop).value|Qt.TextFlag.TextWordWrap.value
            p.drawText(rect,flags,t["text"]); p.restore()
    finally: p.end()
    arr=np.frombuffer(image.constBits(),dtype=np.uint8,count=image.sizeInBytes()).reshape(h,image.bytesPerLine())[:,:w*4].reshape(h,w,4)
    points=cv.findNonZero(arr[:,:,3].copy())
    if points is None: return None
    x,y,rw,rh=cv.boundingRect(points)
    crop=arr[y:y+rh,x:x+rw]
    alpha=crop[:,:,3:4].astype(np.float32)/255
    foreground=crop[:,:,[2,1,0]].astype(np.float32)*alpha
    return (x,y,rw,rh,1-alpha,foreground)

def apply_text_overlay(frame,cache):
    if cache is None: return frame
    x,y,w,h,inv,fg=cache
    out=frame.copy(); roi=out[y:y+h,x:x+w]
    roi[:]=np.rint(roi.astype(np.float32)*inv+fg).clip(0,255).astype(np.uint8)
    return out

def animated(t):
    return bool(t.get("span")) or any(t.get(k,"none")!="none" for k in ("enter","exit"))

def cache_layers(size,texts,space="mapped"):
    # Keep one composited raster for static clips, preserve layer order for motion.
    layers=[normalize_text(t) for t in texts if t.get("space","mapped")==space]
    if not any(map(animated,layers)):
        return make_text_overlay(size,layers,space)
    return [(t,make_text_overlay(size,[t],space)) for t in layers]

def motion(t,elapsed,duration):
    if duration and "span" in t:
        l,r=t["span"]
        if elapsed<l*duration or elapsed>r*duration: return 0.,0.,0.
        elapsed-=l*duration
        duration*=r-l
    start=t["enter_ms"]/1000 if t["enter"]!="none" else 0
    end=t["exit_ms"]/1000 if t["exit"]!="none" else 0
    if duration is not None and start+end>duration:
        factor=max(0,duration)/(start+end)
        start*=factor
        end*=factor
    if start and elapsed<start:
        mode=t["enter"]
        progress=max(0,elapsed/start)
    elif end and duration is not None and elapsed>duration-end:
        mode=t["exit"]
        progress=max(0,(duration-elapsed)/end)
    else:
        return 1.,0.,0.
    a=progress*progress*(3-2*progress)
    if mode=="hop":
        return a,0.,(1-progress)**2*math.cos(progress*math.pi*3)
    dx,dy={"left":(-1,0),"right":(1,0),"up":(0,-1),"down":(0,1)}.get(mode,(0,0))
    return a,dx*(1-a),dy*(1-a)

def draw_layers(frame,cache,elapsed,duration):
    if not isinstance(cache,list): return apply_text_overlay(frame,cache)
    out=frame.copy()
    height,width=frame.shape[:2]
    for layer,raster in cache:
        if raster is None: continue
        a,dx,dy=motion(layer,elapsed,duration)
        if a<=0: continue
        x,y,w,h,inv,fg=raster
        x+=round(dx*width*.15)
        y+=round(dy*height*.15)
        l,r=max(0,x),min(width,x+w)
        top,bottom=max(0,y),min(height,y+h)
        if l>=r or top>=bottom: continue
        sl=np.s_[top-y:bottom-y,l-x:r-x]
        roi=out[top:bottom,l:r]
        roi[:]=np.rint(roi*(1-a*(1-inv[sl]))+a*fg[sl]).clip(0,255).astype(np.uint8)
    return out

class Placement(QLabel):
    def __init__(self,editor):
        super().__init__()
        self.editor=editor
        self.drag=None
        self.setMouseTracking(True)

    def source_size(self):
        if self.editor.mapped_preview():
            h,w=self.editor.preview_frame.shape[:2]
            return w,h
        return self.width(),self.height()

    def geometry_for_layer(self):
        e=self.editor
        if not 0<=e.index<len(e.layers): return None
        t=e.layers[e.index]
        r=box(t,*self.source_size())
        transform=text_transform(r,t)*e.view_transform
        handle=QPointF(r.center().x(),r.top()+9)
        return r,transform,transform.map(handle)

    def paintEvent(self,event):
        super().paintEvent(event)
        e=self.editor
        if e.grid.isChecked() and e.full_view() and e.target is not None:
            key=(self.width(),self.height(),tuple(e.target.flat),e.cols.value(),e.rows.value())
            if key!=getattr(self,"grid_key",None):
                self.lines=[line for _,_,line in grid_lines(self.width(),self.height(),e.target,e.cols.value(),e.rows.value())]
                self.grid_key=key
            p=QPainter(self)
            paint_guides(p,self.width(),self.height(),e.target,self.lines,e.alpha.value())
            p.end()
        g=self.geometry_for_layer()
        if not g: return
        r,tr,handle=g
        p=QPainter(self)
        p.setPen(QPen(QColor("#00ffc0"),1.5))
        p.drawPolygon(QPolygonF([tr.map(c) for c in corners(r)]))
        p.setBrush(QColor("#123839"))
        p.drawEllipse(handle,6,6)
        pins=self.editor.pin_mode.isChecked()
        if pins: p.setBrush(QColor("#ffb641"))
        for c in corners(r) if pins else [r.bottomRight()]:
            corner=tr.map(c)
            p.drawRect(QRectF(corner.x()-5,corner.y()-5,10,10))
        p.end()

    def mousePressEvent(self,event):
        g=self.geometry_for_layer()
        if not g: return
        r,tr,handle=g
        point=event.position()
        if self.editor.pin_mode.isChecked() and event.button()==Qt.MouseButton.LeftButton:
            dist=[(point-tr.map(c)).manhattanLength() for c in corners(r)]
            if min(dist)<14:
                self.drag=(point,r,dict(self.editor.layers[self.editor.index]),False,False,dist.index(min(dist)))
                return
        turning=(point-handle).manhattanLength()<12 or event.button()==Qt.MouseButton.RightButton
        resizing=not self.editor.pin_mode.isChecked() and not turning and (point-tr.map(r.bottomRight())).manhattanLength()<12
        if not resizing and not turning and not r.contains(tr.inverted()[0].map(point)): return
        self.drag=(point,r,dict(self.editor.layers[self.editor.index]),turning,resizing,None)

    def mouseMoveEvent(self,event):
        if not self.drag: return
        start,r,t,turning,resizing,pin=self.drag
        point=event.position()
        e=self.editor
        w,h=self.source_size()
        inverse=e.view_transform.inverted()[0]
        point,start=inverse.map(point),inverse.map(start)
        if pin is not None:
            inv=stretch(r,t).inverted()[0]
            delta=inv.map(point)-inv.map(start)
            pins=[list(pair) for pair in t["pins"]]
            pins[pin][0]+=delta.x()/r.width()
            pins[pin][1]+=delta.y()/r.height()
            if valid_pins(pins):
                e.layers[e.index]["pins"]=pins
                e.update_preview()
            return
        if resizing:
            local=QTransform().rotate(-t["rotation"]).map(point-start)
            e.loading=True
            for key,delta,total in (("width",local.x(),w),("height",local.y(),h)):
                e.spins[key].setValue(round(t[key]+100*delta/total))
            dw=(e.spins["width"].value()-t["width"])*w/100
            dh=(e.spins["height"].value()-t["height"])*h/100
            shift=QTransform().rotate(t["rotation"]).map(QPointF(dw,dh))-QPointF(dw,dh)
            e.spins["x"].setValue(t["x"]+50*shift.x()/w)
            e.spins["y"].setValue(t["y"]+50*shift.y()/h)
            e.loading=False
            e.changed()
        elif turning:
            def angle(pt):
                d=pt-r.center()
                return math.degrees(math.atan2(d.y(),d.x()))
            e.spins["rotation"].setValue(round((t["rotation"]+angle(point)-angle(start)+180)%360-180))
        else:
            e.loading=True
            e.spins["x"].setValue(t["x"]+100*(point-start).x()/w)
            e.spins["y"].setValue(t["y"]+100*(point-start).y()/h)
            e.loading=False
            e.changed()

    def mouseReleaseEvent(self,event):
        self.drag=None

class TextDialog(QDialog):
    def __init__(self,texts,frame,parent=None,output=(1920,1080),corners=None,light=None,playlist=None,styles=None,row=0,standalone=False):
        super().__init__(parent)
        self.setWindowTitle("Warstwy tekstowe wybranego filmu / zdjęcia")
        self.resize(820,740)
        self.layers=[normalize_text(t) for t in texts]; self.index=-1; self.loading=False
        self.row=row
        self.assignments={}
        self.original_links=set()
        for t in self.layers:
            link=t["link"] or uuid4().hex
            t["link"]=link
            self.original_links.add(link)
            self.assignments[link]={row}|{j for j,style in enumerate(styles or [])
                if any(other.get("link")==link for other in style["texts"])}
        if frame is None: frame=np.full((720,1280,3),38,np.uint8)
        h,w=frame.shape[:2]
        outer,root=setup_dialog(self)
        self.inputs=(frame,output,corners,light)
        self.resize_buffers()
        side=QVBoxLayout()
        side.addWidget(QLabel("Wyświetl ten blok na plikach"))
        self.files=QListWidget()
        self.files.setFixedHeight(160)
        side.addWidget(self.files,1)
        for i,path in enumerate(playlist or ["Bieżący materiał"]):
            item=QListWidgetItem(f"{i+1:02d}  {Path(path).name}")
            item.setToolTip(path)
            item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
            self.files.addItem(item)
        self.files.itemChanged.connect(self.assign)
        self.target_buttons=[]
        for title,all_rows in [("Wszystkie pliki",True),("Tylko bieżący plik",False)]:
            b=QPushButton(title)
            b.clicked.connect(lambda _,all_rows=all_rows:self.set_targets(all_rows))
            self.target_buttons.append(b)
            side.addWidget(b)
        note=QLabel("Zmiany wspólnego bloku dotyczą wszystkich zaznaczonych plików.")
        note.setWordWrap(True)
        side.addWidget(note)
        if standalone:
            self.setWindowTitle("Niezależny napis na osi czasu")
            for idx in range(side.count()):
                side.itemAt(idx).widget().hide()
        self.anim={}
        for key,title in [("enter","Wejście"),("exit","Wyjście")]:
            side.addWidget(QLabel(title))
            combo=QComboBox()
            for code,label in [("none","Brak"),("fade","Fade In" if key=="enter" else "Fade Out"),
                    ("hop","Hop In" if key=="enter" else "Hop Out"),("left","Lewa strona"),
                    ("right","Prawa strona"),("up","Góra"),("down","Dół")]:
                combo.addItem(label,code)
            duration=spin(50,60000,600," ms")
            duration.setSingleStep(50)
            combo.currentIndexChanged.connect(self.changed)
            duration.valueChanged.connect(self.changed)
            side.addWidget(combo)
            side.addWidget(duration)
            self.anim[key]=(combo,duration)
        self.demo=QTimer(self)
        self.demo.setInterval(33)
        self.clock=QElapsedTimer()
        self.demo.timeout.connect(self.demo_tick)
        self.demo_button=QPushButton("Podgląd wejścia i wyjścia")
        self.demo_button.clicked.connect(self.start_demo)
        side.addWidget(self.demo_button)
        self.finished.connect(lambda _: self.demo.stop())
        self.preview=Placement(self)
        self.preview.setParent(self.panels.stage)
        self.view_transform=QTransform()
        self.panels.heading("Siatka perspektywy")
        self.full=QCheckBox("Pokaż cały ekran projektora")
        self.full.setChecked(corners is not None)
        self.full.setEnabled(corners is not None)
        root.addWidget(self.full)
        self.grid=QCheckBox("Siatka pomocnicza")
        self.grid.setChecked(True)
        self.grid.setEnabled(corners is not None)
        root.addWidget(self.grid)
        self.cols=spin(2,48,8)
        self.rows=spin(2,48,12)
        self.alpha=spin(5,100,55,"%")
        controls=QHBoxLayout()
        root.addLayout(controls)
        for label,field in (("X",self.cols),("Y",self.rows),("Krycie",self.alpha)):
            controls.addWidget(QLabel(label))
            controls.addWidget(field)
            field.valueChanged.connect(lambda _:self.preview.update())
        self.panels.hint("Błękitna siatka wewnątrz, pomarańczowa na zewnątrz. Biały obrys wskazuje granicę mappingu.")
        self.panels.heading("Położenie i perspektywa")
        tools=QHBoxLayout()
        root.addLayout(tools)
        self.pin_mode=QCheckBox("Perspektywa • 4 narożniki")
        self.pin_mode.toggled.connect(lambda _: self.preview.update())
        tools.addWidget(self.pin_mode)
        reset=QPushButton("Wyzeruj deformację")
        reset.clicked.connect(self.reset_warp)
        tools.addWidget(reset)
        self.panels.hint("Przeciągnij narożniki lub wnętrze ramki. Prawy przycisk obraca blok.")
        if corners is None: self.panels.hint("Brak kalibracji. Podgląd projektora ma czarne tło.")
        self.list=QListWidget(); self.list.setFixedHeight(95); root.addWidget(self.list)
        bar=QHBoxLayout(); root.addLayout(bar)
        for label,fn in [("Dodaj blok",self.add_layer),("Usuń blok",self.remove_layer),("↑",lambda:self.move(-1)),("↓",lambda:self.move(1))]:
            b=QPushButton(label); b.clicked.connect(lambda checked=False,f=fn:f()); bar.addWidget(b)
        if standalone:
            self.list.hide()
            for idx in range(bar.count()): bar.itemAt(idx).widget().hide()
        self.panels.heading("Tekst i wygląd")
        self.editor=QFormLayout()
        self.editor.setRowWrapPolicy(QFormLayout.WrapLongRows)
        root.addLayout(self.editor)
        self.space=QComboBox()
        self.space.addItem("Na materiale (mapping)","mapped")
        self.space.addItem("Cały ekran projektora","projector")
        if standalone: self.space.removeItem(0)
        self.editor.addRow("Obszar",self.space)
        self.space.currentIndexChanged.connect(self.changed)
        self.text=QPlainTextEdit(); self.text.setMaximumHeight(80); self.editor.addRow("Tekst",self.text)
        self.font=QFontComboBox(); self.editor.addRow("Font",self.font)
        self.colors={}
        for k,label in (("color","Kolor tekstu"),("bg_color","Kolor tła")):
            b=QPushButton(); self.colors[k]=b; color_button(b,default_text()[k])
            b.clicked.connect(lambda checked=False,b=b:color_pick(self,b,self.changed))
            self.editor.addRow(label,b)
        self.spins={}
        for k,label,lo,hi,suffix in (("stretch_x","Rozciągnij poziomo",5,500,"%"),
            ("stretch_y","Rozciągnij pionowo",5,500,"%"),("size","Rozmiar fontu",8,400," px"),("opacity","Krycie tekstu",0,100,"%"),
            ("rotation","Obrót",-360,360,"°"),("x","Pozycja X",-100,100,"%"),("y","Pozycja Y",-100,100,"%"),("width","Szerokość bloku",1,100,"%"),
            ("height","Wysokość bloku",1,100,"%"),("bg_opacity","Krycie tła",0,100,"%")):
            if k in ("x","y"):
                b=QDoubleSpinBox()
                b.setRange(lo,hi)
                b.setSingleStep(.1)
                b.setSuffix(suffix)
            else: b=spin(lo,hi,default_text()[k],suffix)
            self.spins[k]=b; self.editor.addRow(label,b)
            b.valueChanged.connect(self.changed)
        self.align=QComboBox()
        for code,label in (("left","Lewo"),("center","Środek"),("right","Prawo")): self.align.addItem(label,code)
        self.editor.addRow("Wyrównanie",self.align)
        self.checks={}
        line=QHBoxLayout()
        for k,label in (("bold","Pogrubienie"),("italic","Kursywa"),("background","Tło bloku")):
            b=QCheckBox(label); self.checks[k]=b; line.addWidget(b); b.toggled.connect(self.changed)
        self.editor.addRow(line)
        self.text.textChanged.connect(self.changed); self.font.currentFontChanged.connect(self.changed)
        self.align.currentIndexChanged.connect(self.changed); self.list.currentRowChanged.connect(self.select)
        root.addLayout(side)
        dialog_buttons(self,outer)
        self.full.toggled.connect(lambda _:self.update_preview())
        self.grid.toggled.connect(lambda _:self.preview.update())
        self.panels.stage.resized.connect(self.resize_buffers)
        self.refresh(0)

    def resize_buffers(self):
        frame,output,corners,light=self.inputs
        h,w=frame.shape[:2]
        self.preview_frame=cv.resize(frame,self.panels.stage.fit((w,h)))
        self.raster=self.panels.stage.fit(output)
        self.target=self.light=None
        if corners is not None:
            self.target=np.float32(corners)*np.float32(np.divide(self.raster,output))
            if light and light.get("enabled"):
                settings=dict(light,guard=round(light["guard"]*self.raster[0]/output[0]))
                self.light=build_light(self.raster,self.target,settings)
        if hasattr(self,"preview"): self.update_preview()

    def refresh(self,row):
        self.loading=True; self.list.clear()
        for i,t in enumerate(self.layers):
            label=t["text"].replace("\n"," ")[:45] or "(pusty tekst)"
            self.list.addItem(f"{i+1:02d}  {label}")
        self.loading=False
        self.select(min(row,len(self.layers)-1))
        if self.layers: self.list.setCurrentRow(self.index)
    def select(self,i):
        if self.loading: return
        self.index=i; valid=0<=i<len(self.layers); self.loading=True
        for b in [self.space,self.text,self.font,self.align,*self.colors.values(),*self.spins.values(),*self.checks.values()]: b.setEnabled(valid)
        for b in [self.files,*self.target_buttons]: b.setEnabled(valid)
        targets=self.assignments[self.layers[i]["link"]] if valid else set()
        for j in range(self.files.count()):
            self.files.item(j).setCheckState(Qt.CheckState.Checked if j in targets else Qt.CheckState.Unchecked)
        for key,(combo,duration) in self.anim.items():
            combo.setEnabled(valid)
            duration.setEnabled(valid)
            if valid:
                combo.setCurrentIndex(combo.findData(self.layers[i][key]))
                duration.setValue(self.layers[i][key+"_ms"])
        if valid:
            t=self.layers[i]; self.text.setPlainText(t["text"]); self.font.setCurrentFont(QFont(t["font"]))
            self.space.setCurrentIndex(self.space.findData(t["space"]))
            self.align.setCurrentIndex(self.align.findData(t["align"]))
            for k,b in self.colors.items(): color_button(b,t[k])
            for k,b in self.spins.items(): b.setValue(t[k])
            for k,b in self.checks.items(): b.setChecked(t[k])
        self.loading=False; self.update_preview()
    def changed(self,*args):
        if self.loading or not 0<=self.index<len(self.layers): return
        t=normalize_text(dict(pins=self.layers[self.index]["pins"],space=self.space.currentData(),text=self.text.toPlainText(),font=self.font.currentFont().family(),align=self.align.currentData(),
            **{k:b.text() for k,b in self.colors.items()},**{k:b.value() for k,b in self.spins.items()},
            **{k:b.isChecked() for k,b in self.checks.items()}))
        if "span" in self.layers[self.index]: t["span"]=self.layers[self.index]["span"]
        t["link"]=self.layers[self.index]["link"]
        for key,(combo,duration) in self.anim.items():
            t[key]=combo.currentData()
            t[key+"_ms"]=duration.value()
        self.layers[self.index]=t
        self.list.item(self.index).setText(f"{self.index+1:02d}  "+(t["text"].replace("\n"," ")[:45] or "(pusty tekst)"))
        self.update_preview()
    def reset_warp(self):
        if self.index<0: return
        self.layers[self.index].update(pins=unit_quad(),stretch_x=100,stretch_y=100)
        self.select(self.index)

    def add_layer(self):
        link=uuid4().hex
        self.assignments[link]={self.row}
        self.layers.append(dict(default_text(),link=link)); self.refresh(len(self.layers)-1)
    def remove_layer(self):
        if 0<=self.index<len(self.layers):
            link=self.layers[self.index]["link"]
            if len(self.assignments[link])>1 and QMessageBox.question(self,"Usuń blok",
                    "Usunąć wspólny blok ze wszystkich przypisanych plików?")!=QMessageBox.StandardButton.Yes:
                return
            i=self.index; self.layers.pop(i); self.refresh(i)
    def move(self,delta):
        i=self.index; j=i+delta
        if 0<=i<len(self.layers) and 0<=j<len(self.layers):
            self.layers[i],self.layers[j]=self.layers[j],self.layers[i]; self.refresh(j)
    def start_demo(self):
        if self.index<0: return
        t=self.layers[self.index]
        self.demo_duration=.7+sum(t[k+"_ms"]/1000 for k in ("enter","exit") if t[k]!="none")
        self.clock.start()
        self.demo.start()
        self.demo_tick()

    def demo_tick(self):
        seconds=self.clock.elapsed()/1000
        self.update_preview(seconds if seconds<self.demo_duration else None)

    def guide_settings(self):
        return dict(enabled=self.grid.isChecked(),full=self.full.isChecked() or self.target is None,
                    cols=self.cols.value(),rows=self.rows.value(),alpha=self.alpha.value())

    def restore_guides(self,settings):
        if not isinstance(settings,dict): return
        self.grid.setChecked(settings.get("enabled",True) is True)
        if self.target is not None: self.full.setChecked(settings.get("full",True) is True)
        for key,field in (("cols",self.cols),("rows",self.rows),("alpha",self.alpha)):
            v=settings.get(key)
            if type(v) is int and field.minimum()<=v<=field.maximum(): field.setValue(v)

    def full_view(self):
        return self.full.isChecked() or (self.index>=0 and self.layers[self.index]["space"]=="projector")

    def mapped_preview(self):
        return self.full_view() and self.target is not None and self.index>=0 and self.layers[self.index]["space"]=="mapped"

    def update_preview(self,seconds=None):
        if seconds is None: self.demo.stop()
        def composite(frame,space):
            h,w=frame.shape[:2]
            if seconds is None:
                return apply_text_overlay(frame,make_text_overlay((w,h),self.layers,space))
            return draw_layers(frame,cache_layers((w,h),self.layers,space),seconds,self.demo_duration)
        h,w=self.preview_frame.shape[:2]
        image=composite(self.preview_frame,"mapped")
        self.view_transform=QTransform()
        self.full.setEnabled(self.target is not None and (self.index<0 or self.layers[self.index]["space"]=="mapped"))
        self.grid.setEnabled(self.target is not None and self.full_view())
        if self.full_view():
            ow,oh=self.raster
            if self.target is None:
                image=np.zeros((oh,ow,3),np.uint8)
            else:
                src=np.float32([[0,0],[w-1,0],[w-1,h-1],[0,h-1]])
                matrix=cv.getPerspectiveTransform(src,self.target)
                if self.mapped_preview():
                    self.view_transform=QTransform(*matrix.T.flatten().tolist())
                image=cv.warpPerspective(image,matrix,self.raster)
                if self.light is not None: image=cv.add(image,self.light)
            image=composite(image,"projector")
        self.panels.stage.display(self.preview,pixmap(image))
    def assign(self,item):
        if self.loading or self.index<0: return
        selected=self.assignments[self.layers[self.index]["link"]]
        j=self.files.row(item)
        if item.checkState()==Qt.CheckState.Checked: selected.add(j)
        else: selected.discard(j)

    def set_targets(self,all_rows):
        for j in range(self.files.count()):
            self.files.item(j).setCheckState(Qt.CheckState.Checked if all_rows or j==self.row else Qt.CheckState.Unchecked)

    def accept(self):
        for i,t in enumerate(self.layers):
            if not self.assignments[t["link"]]:
                self.list.setCurrentRow(i)
                QMessageBox.warning(self,"Pliki","Wybierz przynajmniej jeden plik albo usuń blok.")
                return
        super().accept()

    def apply_to(self,styles):
        for i,style in enumerate(styles):
            chosen={t["link"]:deepcopy(t) for t in self.layers if i in self.assignments[t["link"]]}
            if i==self.row:
                style["texts"]=list(chosen.values())
                continue
            result=[]
            for old in style["texts"]:
                link=old.get("link")
                if link in chosen:
                    item=chosen.pop(link)
                    item.pop("span",None)
                    if "span" in old: item["span"]=old["span"]
                    result.append(item)
                elif link not in self.original_links: result.append(old)
            style["texts"]=result+list(chosen.values())

    def result_settings(self): return [dict(t) for t in self.layers]

