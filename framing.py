"""Non-destructive cover crop. Anchor coordinates describe available pan travel."""
from pathlib import Path
import cv2 as cv
from PySide6.QtCore import Qt,QRectF,QPointF
from PySide6.QtGui import QPainter,QPainterPath,QPen,QColor,QImage,QPixmap
from PySide6.QtWidgets import (QDialog,QWidget,QLabel,QSlider,QPushButton,QDialogButtonBox,
    QVBoxLayout,QFormLayout,QSpinBox,QCheckBox)
from panels import setup_dialog

def normalize_crop(raw):
    if not isinstance(raw,dict): return None
    def number(key,default,lo,hi):
        value=raw.get(key)
        if type(value) not in (int,float) or not lo<=value<=hi: return default
        return float(value)
    return dict(x=number("x",.5,0,1),y=number("y",.5,0,1),
                zoom=number("zoom",1,1,8),ratio=number("ratio",1,.001,1000))

def crop_box(size,crop,ratio=None):
    w,h=size
    aspect=ratio or crop["ratio"]
    zoom=crop["zoom"]
    cw=min(w,max(2,round(min(w,h*aspect)/zoom)))
    ch=min(h,max(2,round(min(h,w/aspect)/zoom)))
    return round((w-cw)*crop["x"]),round((h-ch)*crop["y"]),cw,ch

def cropped(frame,style,ratio=None):
    crop=style.get("crop")
    if frame is None or not crop: return frame
    x,y,w,h=crop_box(frame.shape[1::-1],crop,ratio)
    return frame[y:y+h,x:x+w]

def pix(frame):
    h,w=frame.shape[:2]
    return QPixmap.fromImage(QImage(frame.data,w,h,frame.strides[0],QImage.Format_BGR888).copy())

class CropCanvas(QWidget):
    def __init__(self,editor):
        super().__init__()
        self.editor=editor
        self.setMinimumSize(250,220)
        self.drag=None
        self.setCursor(Qt.OpenHandCursor)

    def geometry_data(self):
        w,h=self.editor.source
        scale=min(self.width()/w,self.height()/h)
        full=QRectF((self.width()-w*scale)/2,(self.height()-h*scale)/2,w*scale,h*scale)
        x,y,cw,ch=crop_box((w,h),self.editor.settings())
        return full,QRectF(full.x()+x*scale,full.y()+y*scale,cw*scale,ch*scale)

    def paintEvent(self,event):
        full,rect=self.geometry_data()
        p=QPainter(self)
        p.fillRect(self.rect(),QColor("#0c1016"))
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        img=self.editor.image
        p.drawPixmap(full,img,QRectF(img.rect()))
        mask=QPainterPath()
        mask.addRect(full)
        mask.addRect(rect)
        p.fillPath(mask,QColor(0,0,0,185))
        p.setPen(QPen(QColor(255,255,255,120),1))
        for t in (1/3,2/3):
            x=rect.x()+rect.width()*t
            y=rect.y()+rect.height()*t
            p.drawLine(round(x),round(rect.top()),round(x),round(rect.bottom()))
            p.drawLine(round(rect.left()),round(y),round(rect.right()),round(y))
        p.setPen(QPen(QColor("#42f5cc"),2))
        p.drawRect(rect.adjusted(1,1,-1,-1))
        p.end()

    def mousePressEvent(self,event):
        full,rect=self.geometry_data()
        if full.contains(event.position()):
            self.drag=event.position()-rect.center() if rect.contains(event.position()) else QPointF()
            self.setCursor(Qt.ClosedHandCursor)
            self.mouseMoveEvent(event)

    def mouseMoveEvent(self,event):
        if self.drag is None: return
        full,rect=self.geometry_data()
        center=event.position()-self.drag
        for slider,v,room in [(self.editor.x,center.x()-full.x()-rect.width()/2,full.width()-rect.width()),
                              (self.editor.y,center.y()-full.y()-rect.height()/2,full.height()-rect.height())]:
            if room>.001: slider.setValue(round(10000*v/room))

    def mouseReleaseEvent(self,event):
        self.drag=None
        self.setCursor(Qt.OpenHandCursor)

    def wheelEvent(self,event):
        z=self.editor.zoom
        z.setValue(z.value()+round(event.angleDelta().y()/12))
        event.accept()

class CropDialog(QDialog):
    def __init__(self,frame,path,target,existing,parent=None,position="",remaining=False):
        super().__init__(parent)
        self.setWindowTitle(f"Kadruj {position}  •  {Path(path).name}")
        self.source=frame.shape[1::-1]
        self.image=pix(frame)
        self.ratio=target or (existing or {}).get("ratio") or self.source[0]/self.source[1]
        outer,controls=setup_dialog(self)
        self.canvas=CropCanvas(self)
        stage=QVBoxLayout(self.panels.stage)
        stage.setContentsMargins(0,0,0,0)
        stage.addWidget(self.canvas)
        self.panels.heading("Kadr na drzwiach")
        self.panels.hint("Przeciągnij ramkę lub kliknij wybrane miejsce. Kółko myszy zmienia powiększenie.")
        self.result_image=QLabel()
        self.result_image.setFixedHeight(225)
        self.result_image.setAlignment(Qt.AlignCenter)
        controls.addWidget(self.result_image)
        self.info=QLabel()
        controls.addWidget(self.info)
        form=QFormLayout()
        controls.addLayout(form)
        if not target:
            self.panels.hint("Brak kalibracji. Podaj proporcje robocze. Po kalibracji aplikacja dopasuje kadr do szablonu drzwi.")
            self.tw,self.th=QSpinBox(),QSpinBox()
            for widget,value,label in [(self.tw,round(1000*self.ratio),"Szerokość"),(self.th,1000,"Wysokość")]:
                widget.setRange(1,1000000)
                widget.setValue(value)
                form.addRow(label,widget)
                widget.valueChanged.connect(self.change_ratio)
        self.x,self.y,self.zoom=[QSlider(Qt.Horizontal) for _ in range(3)]
        init=normalize_crop(existing or {})
        for slider,label,key,lo,hi,mul in [(self.zoom,"Powiększenie","zoom",100,800,100),
                                           (self.x,"Poziomo","x",0,10000,10000),(self.y,"Pionowo","y",0,10000,10000)]:
            slider.setRange(lo,hi)
            slider.setValue(round(init[key]*mul))
            form.addRow(label,slider)
            slider.valueChanged.connect(self.refresh)
        reset=QPushButton("Wyśrodkuj i dopasuj")
        reset.clicked.connect(self.reset)
        controls.addWidget(reset)
        self.batch=QCheckBox("Pozostałe pliki kadruj centralnie")
        self.batch.setVisible(remaining)
        controls.addWidget(self.batch)
        controls.addStretch()
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Zastosuj kadr")
        buttons.button(QDialogButtonBox.Cancel).setText("Anuluj")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        self.refresh()

    def change_ratio(self):
        self.ratio=self.tw.value()/self.th.value()
        self.refresh()

    def reset(self):
        self.zoom.setValue(100)
        self.x.setValue(5000)
        self.y.setValue(5000)

    def settings(self):
        return dict(x=self.x.value()/10000,y=self.y.value()/10000,zoom=self.zoom.value()/100,ratio=self.ratio)

    def refresh(self):
        box=crop_box(self.source,self.settings())
        x,y,w,h=box
        self.info.setText(f"{w} × {h} px   •   {self.zoom.value()}%")
        self.x.setEnabled(w<self.source[0])
        self.y.setEnabled(h<self.source[1])
        self.result_image.setPixmap(self.image.copy(*box).scaled(290,225,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        self.canvas.update()
