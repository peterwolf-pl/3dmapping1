"""Qt editors and cached source-space text rasterization."""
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
        self.resize(800,710)
        self.original_size=size
        self.size_px=scaled_size(size)
        w,h=self.size_px
        self.corners=(np.asarray(corners,np.float32)*[w/size[0],h/size[1]] if corners is not None
                      else np.float32([[w*.32,h*.12],[w*.68,h*.12],[w*.68,h*.88],[w*.32,h*.88]]))
        e=normalize_light(styles[row]["light"])
        root=QVBoxLayout(self)
        root.addWidget(QLabel("Światło tylko poza maską filmu. Podgląd pokazuje geometrię, nie odbicie od fizycznej powierzchni."))
        self.preview=QLabel(); self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter); root.addWidget(self.preview)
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
        root.addWidget(QLabel("Zastosuj ustawienie do zaznaczonych pozycji (możesz wybrać kilka):"))
        self.targets=QListWidget(); self.targets.setMaximumHeight(125)
        for i,path in enumerate(playlist):
            item=QListWidgetItem(f"{i+1:02d}  {Path(path).name}")
            item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if i==row else Qt.CheckState.Unchecked)
            self.targets.addItem(item)
        root.addWidget(self.targets)
        buttons=QHBoxLayout(); root.addLayout(buttons)
        for title,check in (("Zaznacz wszystkie",True),("Odznacz wszystkie",False)):
            b=QPushButton(title); b.clicked.connect(lambda checked=False,c=check:self.check_all(c)); buttons.addWidget(b)
        dialog_buttons(self,root)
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
        e=self.effect()
        e["guard"]=round(e["guard"]*self.size_px[0]/self.original_size[0])
        im=build_light(self.size_px,self.corners,e)
        cv.fillConvexPoly(im,np.rint(self.corners).astype(np.int32),(44,48,54))
        cv.polylines(im,[np.rint(self.corners).astype(np.int32)],True,(190,190,190),1)
        self.preview.setPixmap(pixmap(im))
    def result_settings(self):
        return self.effect(),[i for i in range(self.targets.count()) if self.targets.item(i).checkState()==Qt.CheckState.Checked]
    def accept(self):
        if not self.result_settings()[1]:
            QMessageBox.warning(self,"Oświetlenie","Zaznacz co najmniej jedną pozycję."); return
        super().accept()

def make_text_overlay(size,texts):
    """Render text once into a transparent source-space canvas, then cache its occupied ROI."""
    w,h=size
    if not texts: return None
    image=QImage(w,h,QImage.Format.Format_RGBA8888); image.fill(Qt.GlobalColor.transparent)
    p=QPainter(image)
    try:
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing,True)
        p.setRenderHint(QPainter.RenderHint.Antialiasing,True)
        for raw in texts:
            t=normalize_text(raw)
            if not t["text"]: continue
            x,y=t["x"]*w/100,t["y"]*h/100
            rect=QRectF(x,y,min(t["width"]*w/100,w-x),min(t["height"]*h/100,h-y))
            p.save(); p.setClipRect(rect)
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

class TextDialog(QDialog):
    def __init__(self,texts,frame,parent=None):
        super().__init__(parent)
        self.setWindowTitle("Warstwy tekstowe wybranego filmu / zdjęcia")
        self.resize(820,740)
        self.layers=[normalize_text(t) for t in texts]; self.index=-1; self.loading=False
        if frame is None: frame=np.full((720,1280,3),38,np.uint8)
        h,w=frame.shape[:2]; self.preview_frame=cv.resize(frame,scaled_size((w,h),650,300),interpolation=cv.INTER_AREA)
        root=QVBoxLayout(self)
        self.preview=QLabel(); self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter); root.addWidget(self.preview)
        root.addWidget(QLabel("Pozycje i wymiary w % kadru. Rozmiar fontu w pikselach względem wysokości 1080 px."))
        self.list=QListWidget(); self.list.setMaximumHeight(90); root.addWidget(self.list)
        bar=QHBoxLayout(); root.addLayout(bar)
        for label,fn in [("Dodaj blok",self.add_layer),("Usuń blok",self.remove_layer),("↑",lambda:self.move(-1)),("↓",lambda:self.move(1))]:
            b=QPushButton(label); b.clicked.connect(lambda checked=False,f=fn:f()); bar.addWidget(b)
        self.editor=QFormLayout(); root.addLayout(self.editor)
        self.text=QPlainTextEdit(); self.text.setMaximumHeight(80); self.editor.addRow("Tekst",self.text)
        self.font=QFontComboBox(); self.editor.addRow("Font",self.font)
        self.colors={}
        for k,label in (("color","Kolor tekstu"),("bg_color","Kolor tła")):
            b=QPushButton(); self.colors[k]=b; color_button(b,default_text()[k])
            b.clicked.connect(lambda checked=False,b=b:color_pick(self,b,self.changed))
            self.editor.addRow(label,b)
        self.spins={}
        for k,label,lo,hi,suffix in (("size","Rozmiar fontu",8,400," px"),("opacity","Krycie tekstu",0,100,"%"),
            ("x","Pozycja X",0,99,"%"),("y","Pozycja Y",0,99,"%"),("width","Szerokość bloku",1,100,"%"),
            ("height","Wysokość bloku",1,100,"%"),("bg_opacity","Krycie tła",0,100,"%")):
            b=spin(lo,hi,default_text()[k],suffix); self.spins[k]=b; self.editor.addRow(label,b)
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
        dialog_buttons(self,root)
        self.refresh(0)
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
        for b in [self.text,self.font,self.align,*self.colors.values(),*self.spins.values(),*self.checks.values()]: b.setEnabled(valid)
        if valid:
            t=self.layers[i]; self.text.setPlainText(t["text"]); self.font.setCurrentFont(QFont(t["font"]))
            self.align.setCurrentIndex(self.align.findData(t["align"]))
            for k,b in self.colors.items(): color_button(b,t[k])
            for k,b in self.spins.items(): b.setValue(t[k])
            for k,b in self.checks.items(): b.setChecked(t[k])
        self.loading=False; self.update_preview()
    def changed(self,*args):
        if self.loading or not 0<=self.index<len(self.layers): return
        t=normalize_text(dict(text=self.text.toPlainText(),font=self.font.currentFont().family(),align=self.align.currentData(),
            **{k:b.text() for k,b in self.colors.items()},**{k:b.value() for k,b in self.spins.items()},
            **{k:b.isChecked() for k,b in self.checks.items()}))
        self.layers[self.index]=t
        self.list.item(self.index).setText(f"{self.index+1:02d}  "+(t["text"].replace("\n"," ")[:45] or "(pusty tekst)"))
        self.update_preview()
    def add_layer(self):
        self.layers.append(default_text()); self.refresh(len(self.layers)-1)
    def remove_layer(self):
        if 0<=self.index<len(self.layers):
            i=self.index; self.layers.pop(i); self.refresh(i)
    def move(self,delta):
        i=self.index; j=i+delta
        if 0<=i<len(self.layers) and 0<=j<len(self.layers):
            self.layers[i],self.layers[j]=self.layers[j],self.layers[i]; self.refresh(j)
    def update_preview(self):
        h,w=self.preview_frame.shape[:2]
        self.preview.setPixmap(pixmap(apply_text_overlay(self.preview_frame,make_text_overlay((w,h),self.layers))))
    def result_settings(self): return [dict(t) for t in self.layers]
