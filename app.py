"""3D Mapping Studio - local desktop controller and projector output."""
import sys, json, time, traceback, base64
from pathlib import Path
import cv2 as cv
import numpy as np
from PySide6.QtCore import Qt, QRectF, QTimer, Signal, QByteArray
from PySide6.QtGui import QImage, QPainter, QColor, QPen, QPolygonF
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import (QApplication,QWidget,QMainWindow,QLabel,QPushButton,QComboBox,
    QSpinBox,QHBoxLayout,QVBoxLayout,QGridLayout,QFileDialog,QMessageBox,QTabWidget,QCheckBox,QListWidget)
from panels import Panels
from framing import CropDialog,cropped,normalize_crop
from show_effects import ShowEffects,normalize_titles
from timeline import Timeline,bounds,source_frame
from playlist import project_playlist
from PySide6.QtCore import QSignalBlocker
from clip_effects import default_style, normalize_styles, build_light
from effects_ui import LightDialog, TextDialog, cache_layers, draw_layers, animated
from session import SessionStore, session_path, profile_key, KeepAwake
from mapping import pattern,quad,rectangle,estimate,rectified_size,rectify,output_matrix,warp,overlay,project,detect

def is_photo(path):
    return Path(path).suffix.lower() in (".png",".jpg",".jpeg",".bmp",".webp",".tif",".tiff")

def read_image(path):
    im=cv.imread(str(path),cv.IMREAD_COLOR)
    if im is None: raise ValueError("Cannot read image. Convert HEIC to JPG or PNG first.")
    return im

def qimage(frame):
    rgb=cv.cvtColor(frame,cv.COLOR_BGR2RGB)
    h,w=rgb.shape[:2]
    return QImage(rgb.data,w,h,rgb.strides[0],QImage.Format.Format_RGB888).copy()

class View(QWidget):
    changed=Signal()
    def __init__(self,editable=False,stretch=False):
        super().__init__()
        self.img=None; self.points=[]; self.editable=editable; self.stretch=stretch
        self.setMinimumSize(250,180)
    def set_frame(self,frame):
        self.img=None if frame is None else qimage(frame)
        self.update()
    def bounds(self):
        if self.img is None: return QRectF(self.rect())
        if self.stretch: return QRectF(self.rect())
        s=min(self.width()/self.img.width(),self.height()/self.img.height())
        w,h=self.img.width()*s,self.img.height()*s
        return QRectF((self.width()-w)/2,(self.height()-h)/2,w,h)
    def paintEvent(self,event):
        p=QPainter(self); p.fillRect(self.rect(),QColor("#101317"))
        if self.img is None:
            p.setPen(QColor("#81909d")); p.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,"Brak obrazu")
            return
        r=self.bounds()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,not self.stretch)
        p.drawImage(r,self.img)
        if not self.points: return
        ps=[QPointF(r.left()+x*r.width()/self.img.width(),r.top()+y*r.height()/self.img.height()) for x,y in self.points]
        p.setPen(QPen(QColor("#00e3b2"),2))
        if len(ps)>1: p.drawPolyline(QPolygonF(ps+([ps[0]] if len(ps)==4 else [])))
        for i,pt in enumerate(ps):
            p.drawEllipse(pt,5,5); p.drawText(pt+QPointF(9,-9),str(i+1))
    def mousePressEvent(self,event):
        if not self.editable or self.img is None: return
        r=self.bounds(); pt=event.position()
        if event.button()==Qt.MouseButton.RightButton:
            if self.points: self.points.pop()
        elif event.button()==Qt.MouseButton.LeftButton and r.contains(pt):
            if len(self.points)==4: self.points=[]
            self.points.append([min(self.img.width()-1,(pt.x()-r.left())*self.img.width()/r.width()),
                                min(self.img.height()-1,(pt.y()-r.top())*self.img.height()/r.height())])
        else: return
        self.update(); self.changed.emit()
    def clear(self):
        self.points=[]; self.update(); self.changed.emit()

class Projector(View):
    escape_requested=Signal()
    def __init__(self):
        super().__init__(stretch=True)
        self.setWindowTitle("3D Mapping | Projector")
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setCursor(Qt.CursorShape.BlankCursor)
    def keyPressEvent(self,e):
        if e.key()==Qt.Key.Key_Escape: self.escape_requested.emit()
    def paintEvent(self,event):
        p=QPainter(self); p.fillRect(self.rect(),Qt.GlobalColor.black)
        if self.img is not None: p.drawImage(QRectF(self.rect()),self.img)

def screen_key(screen):
    g=screen.geometry()
    return [screen.name(),screen.manufacturer(),screen.model(),screen.serialNumber(),
            g.x(),g.y(),g.width(),g.height(),round(screen.devicePixelRatio(),4)]

def screen_label(screen):
    g=screen.geometry()
    dpr=screen.devicePixelRatio()
    return f"{screen.name() or 'Ekran'} | {round(g.width()*dpr)} x {round(g.height()*dpr)} | ({g.x()}, {g.y()})"

class Studio(QMainWindow):
    def __init__(self,assigned_screen=None):
        super().__init__()
        self.setWindowTitle("3D Mapping Studio | 0.6")
        self.assigned_screen=assigned_screen
        self.assigned_key=screen_key(assigned_screen) if assigned_screen is not None else None
        self.connected=True
        self.before_pattern=None
        self.resize(1250,800)
        self.ref=self.cal=self.rectified=self.H=self.matrix=self.cal_quad=None
        self.ref_path=self.cal_path=self.media_path=None
        self.cap=None; self.frame=None; self.mode="black"; self.loaded_screen=None
        self.fps=30.; self.video_start=0.; self.frame_index=-1
        self.playlist=[]; self.clip_index=-1
        self.guide_settings={}
        self.clip_styles=[]; self.effect_key=None; self.light_cache=None; self.text_cache=None
        self.still_elapsed=0.; self.finished=False
        self.size=(1920,1080); self.known={}
        self.out=Projector()
        self.timer=QTimer(self); self.timer.timeout.connect(self.tick)
        self.out.escape_requested.connect(self.close_output)
        self.ref_view=View(True); self.cal_view=View(True)
        self.preview=View(); self.asset=View()
        self.ref_view.changed.connect(self.points_changed)
        self.cal_view.changed.connect(self.points_changed)
        self.screen=QComboBox()
        for i,s in enumerate(QApplication.screens()):
            g=s.geometry(); self.screen.addItem(f"{i+1}: {s.name()} | {g.width()} x {g.height()}",s.name())
        if assigned_screen is not None:
            self.screen.setCurrentIndex(QApplication.screens().index(assigned_screen))
            self.screen.setEnabled(False)
        elif self.screen.count()>1: self.screen.setCurrentIndex(1)
        self.w=QSpinBox(); self.w.setRange(640,7680); self.w.setValue(1920)
        self.h=QSpinBox(); self.h.setRange(480,4320); self.h.setValue(1080)
        if assigned_screen is not None:
            g=assigned_screen.geometry(); dpr=assigned_screen.devicePixelRatio()
            self.w.setValue(round(g.width()*dpr)); self.h.setValue(round(g.height()*dpr))
        self.size=self.resolution()
        self.cols=QSpinBox(); self.cols.setRange(3,12); self.cols.setValue(8)
        self.rows=QSpinBox(); self.rows.setRange(3,8); self.rows.setValue(5)
        for control in (self.w,self.h,self.cols,self.rows): control.valueChanged.connect(self.invalidate_pattern)
        self.screen.currentIndexChanged.connect(self.change_screen)
        self.same=QCheckBox("Ten sam aparat, kadr i rozdzielczość")
        self.same.setChecked(True); self.same.toggled.connect(self.invalidate)
        self.loop=QCheckBox("Zapętl całą playlistę"); self.loop.setChecked(True)
        self.still_seconds=QSpinBox(); self.still_seconds.setRange(1,3600); self.still_seconds.setValue(5)
        self.queue=QListWidget(); self.queue.setMinimumHeight(85); self.queue.setMaximumHeight(145)
        self.queue.itemChanged.connect(self.toggle_clip)
        self.queue.itemDoubleClicked.connect(lambda item: self.safe(self.play_selected))
        self.status=QLabel("1. Wybierz ekran i rozdzielczość projektora."); self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#00e3b2;padding:8px")
        self.tabs=QTabWidget()
        self.tabs.addTab(self.ref_view,"1 / Referencja")
        self.tabs.addTab(self.cal_view,"2 / Kalibracja")
        self.tabs.addTab(self.asset,"3 / Materiał")
        self.tabs.addTab(self.preview,"4 / Wyjście projektora")
        panel=QWidget()
        self.setCentralWidget(panel)
        outer=QVBoxLayout(panel)
        outer.setContentsMargins(0,0,0,0)
        self.panels=Panels(self.tabs)
        outer.addWidget(self.panels,1)
        root=self.panels.controls
        def actions(*pairs):
            grid=QGridLayout()
            root.addLayout(grid)
            for i,(label,fn) in enumerate(pairs):
                grid.addWidget(self.button(label,fn),i//2,i%2)
        self.view_mode=QComboBox()
        self.view_mode.addItems(["Playlista","Timeline"])
        root.addWidget(self.view_mode)
        self.show_fx=ShowEffects(self)
        self.timeline=Timeline(self,is_photo)
        outer.addWidget(self.timeline)
        self.timeline.hide()
        self.view_mode.currentIndexChanged.connect(self.switch_view)
        actions(("Dodaj pliki",self.load_media),("Kadruj",self.edit_crop))
        self.queue.setFixedHeight(185)
        root.addWidget(self.queue)
        root.addWidget(self.loop)
        actions(("Odtwórz",self.play),("Pauza",self.pause),
                ("Od zaznaczenia",self.play_selected),("Od początku",self.restart),
                ("Poprzedni",lambda:self.step(-1)),("Następny",lambda:self.step(1)),
                ("↑ Przenieś",lambda:self.move_selected(-1)),("↓ Przenieś",lambda:self.move_selected(1)),
                ("Usuń pozycję",self.remove_selected),("Wyczyść listę",self.clear_playlist))
        self.panels.heading("Efekty i czas zdjęć")
        actions(("Oświetlenie",self.edit_light),("Warstwy tekstowe",self.edit_text))
        bar=QHBoxLayout()
        root.addLayout(bar)
        bar.addWidget(QLabel("Domyślnie (s)"))
        bar.addWidget(self.still_seconds)
        bar=QHBoxLayout()
        root.addLayout(bar)
        bar.addWidget(QLabel("Zdjęcie lub stopklatka"))
        self.photo_time=QSpinBox()
        self.photo_time.setRange(0,3600)
        self.photo_time.setSpecialValueText("Domyślny")
        self.photo_time.setSuffix(" s")
        self.photo_time.setKeyboardTracking(False)
        bar.addWidget(self.photo_time)
        self.photo_reset=self.button("Użyj domyślnego",lambda:self.photo_time.setValue(0))
        bar.addWidget(self.photo_reset)
        self.photo_time.valueChanged.connect(self.change_photo_time)
        self.queue.currentRowChanged.connect(self.sync_photo_time)
        self.still_seconds.valueChanged.connect(lambda _: self.refresh_queue())
        self.sync_photo_time()
        self.panels.heading("Projektor")
        root.addWidget(self.screen)
        grid=QGridLayout()
        root.addLayout(grid)
        for i,(name,field) in enumerate([("Szerokość",self.w),("Wysokość",self.h),("Kolumny",self.cols),("Rzędy",self.rows)]):
            grid.addWidget(QLabel(name),i//2*2,i%2)
            grid.addWidget(field,i//2*2+1,i%2)
        actions(("Otwórz projektor",self.open_output),("Zamknij projektor",self.close_output),
                ("Identyfikuj",self.identify),("Blackout",self.black))
        self.panels.heading("Kalibracja")
        root.addWidget(self.same)
        self.panels.hint("Zaznacz narożniki od lewego górnego zgodnie z ruchem wskazówek zegara. Prawy klik cofa.")
        actions(("Wczytaj referencję",self.load_ref),("Pokaż markery",self.show_pattern),
                ("Zdjęcie kalibracji",self.load_cal),("Reset punktów",self.reset_points),
                ("Użyj całego kadru",self.full_frame),("Oblicz kalibrację",self.calibrate),
                ("Test obrysu",self.test_outline),("Pokaż zdjęcie",self.show_ref))
        root.addWidget(self.button("Eksport PNG referencji",self.export_ref))
        self.panels.heading("Projekt")
        actions(("Zapisz JSON",self.save_project),("Otwórz JSON",self.load_project))
        root.addStretch()
        outer.addWidget(self.status)
        self.setStyleSheet("QWidget{background:#191e25;color:#e8eef5;font-size:13px;} QPushButton{background:#2b3541;border:1px solid #43505e;padding:8px;border-radius:4px;} QPushButton:hover{background:#3c5264;} QComboBox,QSpinBox{background:#252e38;padding:5px;} QTabBar::tab{padding:10px;background:#252e38;} QTabBar::tab:selected{background:#3b4e5e;}")

    def button(self,title,fn):
        b=QPushButton(title); b.clicked.connect(lambda: self.safe(fn)); return b
    def safe(self,fn):
        try: fn()
        except (ValueError,OSError,cv.error,KeyError,TypeError,RuntimeError) as e:
            traceback.print_exc()
            self.black()
            self.status.setText(str(e)); QMessageBox.warning(self,"3D Mapping",str(e))
    def say(self,s): self.status.setText(s)
    def invalidate(self,*args):
        self.H=self.matrix=self.cal_quad=self.rectified=None
        self.clear_effect_cache()
        self.asset.set_frame(None)
        self.black()
        self.say("Zmieniono geometrię. Oblicz kalibrację ponownie.")
    def invalidate_pattern(self,*args):
        self.known={}
        self.invalidate()
    def change_screen(self,*args):
        self.out.hide(); self.loaded_screen=None; self.invalidate_pattern()
    def resolution(self): return self.w.value(),self.h.value()
    def target_screen(self):
        screens=QApplication.screens()
        if self.assigned_screen is not None:
            if not self.connected or self.assigned_screen not in screens:
                raise ValueError("Ekran odłączony. Dodaj go ponownie z listy ekranów.")
            return self.assigned_screen
        i=self.screen.currentIndex()
        if not 0<=i<len(screens): raise ValueError("Wybrany ekran nie jest dostępny.")
        return screens[i]
    def open_output(self):
        s=self.target_screen(); self.out.hide(); self.out.winId()
        self.out.windowHandle().setScreen(s); self.out.setGeometry(s.geometry())
        self.out.showFullScreen()
        self.loaded_screen=s.name()
    def close_output(self): self.black(); self.out.hide()
    def identify(self):
        self.target_screen()
        self.timer.stop(); self.mode="identify"
        w,h=self.resolution()
        frame=np.zeros((h,w,3),np.uint8)
        text=self.target_screen().name().encode("ascii","replace").decode()
        if not text: text="DISPLAY"
        cv.putText(frame,text,(max(20,w//12),h//2),cv.FONT_HERSHEY_SIMPLEX,max(1,w/850),(255,255,255),max(2,w//500))
        cv.rectangle(frame,(8,8),(w-9,h-9),(0,200,255),5)
        if not self.out.isVisible(): self.open_output()
        self.display(frame)
    def disconnect_output(self):
        self.connected=False
        self.close_output()
        self.release()
        self.setEnabled(False)
        self.say("Ekran odłączony. Usuń kartę i dodaj ekran ponownie.")
    def geometry_changed(self,*args):
        if not self.connected: return
        self.close_output()
        self.cal=None; self.cal_path=None
        self.cal_view.set_frame(None); self.cal_view.points=[]
        g=self.assigned_screen.geometry(); dpr=self.assigned_screen.devicePixelRatio()
        self.w.setValue(round(g.width()*dpr)); self.h.setValue(round(g.height()*dpr))
        self.assigned_key=screen_key(self.assigned_screen)
        self.invalidate_pattern()
        self.say("Zmieniono geometrię ekranu. Wykonaj nowe zdjęcie kalibracyjne.")
    def display(self,frame):
        self.preview.set_frame(frame); self.out.set_frame(frame)
    def black(self):
        self.timer.stop(); self.mode="black"
        self.display(np.zeros((self.h.value(),self.w.value(),3),np.uint8))
    def show_pattern(self):
        self.target_screen()
        if self.before_pattern is not None: self.before_pattern(self)
        self.timer.stop(); self.mode="pattern"
        self.size=self.resolution()
        frame,self.known=pattern(*self.size,self.cols.value(),self.rows.value())
        if not self.out.isVisible(): self.open_output()
        self.display(frame); self.tabs.setCurrentWidget(self.preview)
        self.say("Zrób zdjęcie markerów. Nie zmieniaj położenia projektora ani ustawień geometrii.")
    def choose(self,caption,types):
        return QFileDialog.getOpenFileName(self,caption,"",types)[0]
    def load_ref(self):
        path=self.choose("Zdjęcie referencyjne","Images (*.jpg *.jpeg *.png *.bmp *.tif *.tiff *.webp)")
        if not path: return
        self.ref=read_image(path); self.ref_path=path
        self.ref_view.set_frame(self.ref); self.ref_view.points=[]; self.ref_view.update()
        self.invalidate(); self.tabs.setCurrentWidget(self.ref_view)
        self.say("Zaznacz cztery narożniki obiektu na zdjęciu referencyjnym.")
    def load_cal(self):
        path=self.choose("Zdjęcie kalibracyjne","Images (*.jpg *.jpeg *.png *.bmp *.tif *.tiff *.webp)")
        if not path: return
        self.cal=read_image(path); self.cal_path=path
        _,self.known=pattern(*self.resolution(),self.cols.value(),self.rows.value())
        self.cal_view.set_frame(overlay(self.cal,self.known)); self.cal_view.points=[]; self.cal_view.update()
        self.invalidate(); self.tabs.setCurrentWidget(self.cal_view)
        count=len(detect(self.cal).keys() & self.known.keys())
        self.say(f"Wykryto {count} markerów w całym kadrze. Zaznacz obrys drzwi na referencji (4 punkty). Jeśli aparat się przesunął, odznacz stały kadr i zaznacz też 4 odpowiadające narożniki kalibracji.")
    def points_changed(self):
        self.invalidate()
        nr,nc=len(self.ref_view.points),len(self.cal_view.points)
        self.say(f"Narożniki: referencja {nr}/4 | kalibracja {nc}/4. Kolejność: LG, PG, PD, LD.")
    def full_frame(self):
        v=self.tabs.currentWidget()
        if v not in (self.ref_view,self.cal_view) or v.img is None:
            raise ValueError("Otwórz zakładkę ze zdjęciem referencyjnym lub kalibracyjnym.")
        if QMessageBox.question(self,"Cały kadr","Użyć całego zdjęcia jako powierzchni? Tylko jeśli zdjęcie jest dokładnie przycięte do obiektu.")!=QMessageBox.StandardButton.Yes:
            return
        v.points=rectangle(v.img.width(),v.img.height()).tolist()
        v.update(); v.changed.emit()
    def reset_points(self):
        v=self.tabs.currentWidget()
        if isinstance(v,View) and v.editable: v.clear()
    def calibrate(self):
        self.invalidate()
        if self.ref is None or self.cal is None: raise ValueError("Wczytaj oba zdjęcia.")
        if len(self.ref_view.points)!=4:
            self.tabs.setCurrentWidget(self.ref_view)
            raise ValueError(f"Zdjęcie referencyjne: {len(self.ref_view.points)}/4 narożników. Kliknij kolejno lewy górny, prawy górny, prawy dolny i lewy dolny narożnik drzwi.")
        self.tabs.setCurrentWidget(self.ref_view)
        rq=quad(self.ref_view.points)
        if len(self.cal_view.points)==4:
            self.tabs.setCurrentWidget(self.cal_view)
            cq=quad(self.cal_view.points)
        elif len(self.cal_view.points)==0 and self.same.isChecked() and self.ref.shape[:2]==self.cal.shape[:2]:
            cq=rq.copy()
        else:
            self.tabs.setCurrentWidget(self.cal_view)
            raise ValueError(f"Zdjęcie kalibracyjne: {len(self.cal_view.points)}/4 narożników. Zaznacz te same cztery punkty co na referencji.")
        self.size=self.resolution()
        _,self.known=pattern(*self.size,self.cols.value(),self.rows.value())
        self.tabs.setCurrentWidget(self.cal_view)
        H,stats=estimate(self.cal,self.known,cq)
        mapped=project(cq,H)
        if not cv.isContourConvex(mapped.astype(np.float32)) or np.any(mapped < -2) or np.any(mapped[:,0]>self.size[0]+1) or np.any(mapped[:,1]>self.size[1]+1):
            raise ValueError("Obiekt wychodzi poza obszar projekcji lub geometria jest niestabilna. Skoryguj ustawienie projektora.")
        # Invalidate first; publish only a successfully computed solution.
        sz=rectified_size(rq); rect=rectify(self.ref,rq,sz)
        self.H,self.cal_quad,self.rectified=H,cq,rect
        self.asset.set_frame(rect)
        self.say(f"Kalibracja: {stats['inlier_markers']}/{stats['markers']} markerów | RMS {stats['rms']:.2f} px projektora | pokrycie {stats['coverage']:.0%}. Sprawdź obrys na obiekcie.")
        self.tabs.setCurrentWidget(self.asset)
    def require(self):
        if self.H is None: raise ValueError("Najpierw wykonaj kalibrację.")
    def switch_view(self,index):
        self.queue.setVisible(index==0)
        self.timeline.setVisible(index==1)
        self.timeline.rebuild()

    def elapsed_clip(self):
        if self.cap is None or self.clip_index<0: return self.still_elapsed
        style=self.clip_styles[self.clip_index]
        first=source_frame(style,self.frame_count())
        return abs(self.frame_index-first)/(self.fps*style.get("speed",1))

    def frame_count(self):
        count=self.cap.get(cv.CAP_PROP_FRAME_COUNT)
        return int(count) if np.isfinite(count) and count>0 else 0

    def read_reverse(self,index,first):
        # Decode a bounded chunk forward, then consume frames backwards.
        if index not in self.reverse_cache:
            self.reverse_cache.clear()
            length=min(48,max(1,(64*1024*1024)//self.frame.nbytes))
            start=max(first,index-length+1)
            if not self.cap.set(cv.CAP_PROP_POS_FRAMES,start):
                raise ValueError("Nie można przewinąć filmu.")
            for k in range(start,index+1):
                ok,frame=self.cap.read()
                if not ok: raise ValueError("Nie można odczytać klatki filmu.")
                self.reverse_cache[k]=frame
        self.frame=self.reverse_cache.pop(index)
        self.frame_index=index

    def read_at(self,index):
        if index==self.frame_index: return
        if not self.cap.set(cv.CAP_PROP_POS_FRAMES,index):
            raise ValueError("Nie można przewinąć filmu.")
        ok,frame=self.cap.read()
        if not ok: raise ValueError("Nie można odczytać wybranej klatki.")
        self.frame=frame
        self.frame_index=index

    def render(self,frame,preview_only=False):
        self.require()
        if frame is None: raise ValueError("Brak klatki.")
        if not preview_only:
            self.target_screen()
            if not self.out.isVisible(): self.open_output()
        if self.mode=="media" and 0<=self.clip_index<len(self.clip_styles):
            frame=self.framed(frame,self.clip_index)
        h,w=frame.shape[:2]
        self.matrix=output_matrix(self.H,self.cal_quad,(w,h))
        light=overlay_cache=None
        elapsed=0.
        duration=None
        if self.mode=="media" and 0<=self.clip_index<len(self.clip_styles):
            style=self.clip_styles[self.clip_index]
            corners=project(self.cal_quad,self.H)
            key=(self.size,(w,h),tuple(corners.ravel()),json.dumps(style,sort_keys=True))
            if key!=self.effect_key:
                self.text_cache=cache_layers((w,h),style["texts"])
                self.projector_cache=cache_layers(self.size,style["texts"],"projector")
                self.light_cache=build_light(self.size,corners,style["light"],self.matrix,(w,h)) if style["light"]["enabled"] else None
                self.effect_key=key
            if self.cap is None:
                elapsed=self.still_elapsed
                duration=self.photo_duration(self.clip_index)
            else:
                elapsed=self.elapsed_clip()
                a,b=bounds(style,self.frame_count())
                if b>a+1: duration=(b-a-1)/(self.fps*style.get("speed",1))
            frame=draw_layers(frame,self.text_cache,elapsed,duration)
            overlay_cache=self.projector_cache
            light=self.light_cache
        result=warp(frame,self.matrix,self.size)
        if light is not None: result=cv.add(result,light)
        result=draw_layers(result,overlay_cache,elapsed,duration)
        if self.mode=="media" and 0<=self.clip_index<len(self.clip_styles):
            result=self.show_fx.composite(result,elapsed,duration)
        if preview_only: self.preview.set_frame(result)
        else: self.display(result)
        self.timeline.mark()
    def clear_effect_cache(self):
        self.projector_cache=self.effect_key=self.light_cache=self.text_cache=None
    def effects_changed(self,row):
        self.clear_effect_cache(); self.refresh_queue(row)
        if self.mode=="media" and self.frame is not None and self.out.isVisible(): self.render(self.frame)
    def edit_light(self):
        row=self.queue.currentRow()
        if not 0<=row<len(self.playlist): raise ValueError("Zaznacz pozycję playlisty.")
        corners=project(self.cal_quad,self.H) if self.H is not None else None
        d=LightDialog(self.playlist,self.clip_styles,row,self.size,corners,self)
        if d.exec()!=d.DialogCode.Accepted: return
        effect,indices=d.result_settings()
        for i in indices: self.clip_styles[i]["light"]=dict(effect)
        self.effects_changed(row)
        self.say(f"Oświetlenie zapisane dla {len(indices)} pozycji playlisty.")
    def edit_text(self):
        row=self.queue.currentRow()
        if not 0<=row<len(self.playlist): raise ValueError("Zaznacz pozycję playlisty.")
        frame=self.framed(self.raw_preview(row),row)
        corners=project(self.cal_quad,self.H) if self.H is not None else None
        d=TextDialog(self.clip_styles[row]["texts"],frame,self,self.size,corners,self.clip_styles[row]["light"],self.playlist,self.clip_styles,row)
        d.restore_guides(self.guide_settings)
        if d.exec()!=d.DialogCode.Accepted: return
        self.guide_settings=d.guide_settings()
        d.apply_to(self.clip_styles)
        self.effects_changed(row)
        self.say("Zapisano teksty, animacje i przypisania do plików.")
    def test_outline(self):
        self.require(); self.timer.stop(); self.mode="outline"
        h,w=self.rectified.shape[:2]; img=np.zeros((h,w,3),np.uint8)
        t=max(2,min(w,h)//180)
        cv.rectangle(img,(t,t),(w-t-1,h-t-1),(255,255,255),t)
        cv.line(img,(0,h//2),(w-1,h//2),(0,200,255),t)
        cv.line(img,(w//2,0),(w//2,h-1),(0,200,255),t)
        self.render(img); self.tabs.setCurrentWidget(self.preview)
    def show_ref(self):
        self.require(); self.timer.stop(); self.mode="reference"; self.render(self.rectified)
        self.tabs.setCurrentWidget(self.preview)
    def export_ref(self):
        self.require()
        path=QFileDialog.getSaveFileName(self,"Szablon animacji","reference.png","PNG (*.png)")[0]
        if path and not cv.imwrite(path,self.rectified): raise ValueError("Nie można zapisać obrazu.")
    def release(self):
        self.reverse_cache={}
        self.timer.stop()
        if self.cap is not None: self.cap.release()
        self.cap=None
    def included_rows(self):
        return [i for i,style in enumerate(self.clip_styles) if style.get("included",True)]

    def first_included(self):
        rows=self.included_rows()
        if not rows: raise ValueError("Zaznacz przynajmniej jeden film lub zdjęcie na playliście.")
        return rows[0]

    def neighbor(self,delta,wrap):
        rows=self.included_rows()
        if not rows: return None
        if self.clip_index<0: return rows[0]
        if delta<0: rows.reverse()
        return next((i for i in rows if (i-self.clip_index)*delta>0),rows[0] if wrap else None)

    def toggle_clip(self,item):
        row=self.queue.row(item)
        if not 0<=row<len(self.clip_styles): return
        enabled=item.checkState()==Qt.CheckState.Checked
        self.clip_styles[row]["included"]=enabled
        if not enabled and row==self.clip_index:
            playing=self.mode=="media" and self.timer.isActive()
            target=self.neighbor(1,self.loop.isChecked())
            if self.mode=="media": self.black()
            self.release()
            self.clip_index=-1
            self.media_path=self.frame=None
            self.asset.set_frame(None)
            self.refresh_queue(row)
            if playing and target is not None:
                self.safe(lambda: self.start_item(target))
                return
        self.timeline.sync()
        self.say(f"Włączone pozycje: {len(self.included_rows())}/{len(self.playlist)}")

    def start_item(self,index):
        self.select_clip(index)
        self.play()

    def is_still(self,row):
        return is_photo(self.playlist[row]) or self.clip_styles[row].get("freeze") is not None

    def photo_duration(self,row):
        return self.clip_styles[row].get("photo_seconds") or self.still_seconds.value()

    def sync_photo_time(self,*args):
        row=self.queue.currentRow()
        active=0<=row<len(self.playlist) and self.is_still(row)
        with QSignalBlocker(self.photo_time):
            self.photo_time.setEnabled(active)
            self.photo_time.setValue((self.clip_styles[row].get("photo_seconds") or 0) if active else 0)
            self.photo_reset.setEnabled(active and self.photo_time.value()>0)

    def change_photo_time(self,value):
        row=self.queue.currentRow()
        if 0<=row<len(self.playlist) and self.is_still(row):
            self.clip_styles[row]["photo_seconds"]=value or None
            self.refresh_queue(row)

    def refresh_queue(self,selected=None):
        with QSignalBlocker(self.queue):
            self.populate_queue(selected)
        self.sync_photo_time()
        self.timeline.rebuild()

    def populate_queue(self,selected):
        row=self.queue.currentRow() if selected is None else selected
        while self.queue.count()>len(self.playlist): self.queue.takeItem(self.queue.count()-1)
        for i,path in enumerate(self.playlist):
            marker="▶ " if i==self.clip_index else "   "
            style=self.clip_styles[i] if i<len(self.clip_styles) else default_style()
            flags=(" [LIGHT]" if style["light"]["enabled"] else "")+(" [TEXT]" if style["texts"] else "")
            if self.is_still(i): flags=f"  [{self.photo_duration(i)} s]"+flags
            if style.get("crop"): flags=" [KADR]"+flags
            if style.get("freeze") is not None: flags=f" [STOP #{style['freeze']+1}]"+flags
            elif style.get("reverse"): flags=" [WSTECZ]"+flags
            if i>=self.queue.count(): self.queue.addItem("")
            item=self.queue.item(i)
            item.setText(f"{marker}{i+1:02d}  {Path(path).name}{flags}")
            item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if style.get("included",True) else Qt.CheckState.Unchecked)
            self.queue.item(i).setToolTip(path)
        if self.playlist: self.queue.setCurrentRow(max(0,min(row,len(self.playlist)-1)))

    def set_media(self,path):
        # Open the replacement before releasing the previous decoder.
        cap=None; fps=30.
        if is_photo(path):
            frame=read_image(path)
        else:
            cap=cv.VideoCapture(str(path))
            ok,frame=cap.read()
            if not ok or frame is None:
                cap.release(); raise ValueError(f"Nie można odczytać: {Path(path).name}. Użyj MP4 H.264.")
            rate=cap.get(cv.CAP_PROP_FPS)
            fps=rate if np.isfinite(rate) and 1<=rate<=240 else 30.
        self.release()
        self.cap=cap; self.frame=frame; self.fps=fps; self.frame_index=0
        self.still_elapsed=0.; self.finished=False
        self.media_path=path; self.asset.set_frame(frame)

    def select_clip(self,index):
        if not 0<=index<len(self.playlist): raise ValueError("Brak animacji na playliście.")
        self.set_media(self.playlist[index]); self.clip_index=index
        if self.cap is not None:
            style=self.clip_styles[index]
            self.read_at(source_frame(style,self.frame_count()))
            if style.get("freeze") is not None: self.release()
        self.asset.set_frame(self.framed(self.frame,index))
        self.refresh_queue(index)

    def target_ratio(self):
        if self.rectified is not None:
            h,w=self.rectified.shape[:2]
            return w/h
        if len(self.ref_view.points)==4:
            try:
                w,h=rectified_size(self.ref_view.points)
                return w/h
            except ValueError: pass
        return None

    def framed(self,frame,row):
        if not 0<=row<len(self.clip_styles): return frame
        return cropped(frame,self.clip_styles[row],self.target_ratio())

    def raw_preview(self,row):
        if row==self.clip_index and self.frame is not None: return self.frame
        return self.open_sample(self.playlist[row],self.clip_styles[row])

    def open_sample(self,path,style):
        if is_photo(path): return read_image(path)
        cap=cv.VideoCapture(path)
        try:
            count=cap.get(cv.CAP_PROP_FRAME_COUNT)
            n=source_frame(style,int(count) if np.isfinite(count) else 0)
            if n: cap.set(cv.CAP_PROP_POS_FRAMES,n)
            ok,frame=cap.read()
            if not ok: raise ValueError(f"Nie można wczytać filmu: {Path(path).name}")
            return frame
        finally: cap.release()

    def edit_crop(self):
        row=self.queue.currentRow()
        if not 0<=row<len(self.playlist):
            return self.say("Wybierz film lub zdjęcie do kadrowania.")
        frame=self.raw_preview(row)
        style=self.clip_styles[row]
        dialog=CropDialog(frame,self.playlist[row],self.target_ratio(),style.get("crop"),self)
        if dialog.exec()!=dialog.DialogCode.Accepted: return
        style["crop"]=dialog.settings()
        self.asset.set_frame(self.framed(frame,row))
        self.effects_changed(row)
        if row==self.clip_index and self.mode=="media" and self.H is not None and not self.out.isVisible():
            self.render(self.frame,preview_only=True)
        self.say("Kadr zapisany dla wybranej pozycji.")

    def load_media(self):
        paths,_=QFileDialog.getOpenFileNames(self,"Dodaj animacje lub zdjęcia","",
            "Media (*.jpg *.jpeg *.png *.bmp *.webp *.tif *.tiff *.mp4 *.mov *.avi *.mkv *.webm *.gif)")
        if not paths: return
        accepted=[]
        styles=[]
        batch=None
        errors=[]
        for i,path in enumerate(paths):
            style=default_style()
            try: sample=self.open_sample(path,style)
            except (ValueError,cv.error,OSError) as exc:
                errors.append(str(exc))
                continue
            if batch is None:
                dialog=CropDialog(sample,path,self.target_ratio(),None,self,
                                  f"{i+1}/{len(paths)}",i+1<len(paths))
                if dialog.exec()!=dialog.DialogCode.Accepted: continue
                style["crop"]=dialog.settings()
                if dialog.batch.isChecked():
                    batch=normalize_crop({"ratio":style["crop"]["ratio"]})
            else:
                style["crop"]=dict(batch)
            accepted.append(path)
            styles.append(style)
        if errors: QMessageBox.warning(self,"Pominięte pliki","\n".join(errors))
        if not accepted: return
        was_empty=not self.playlist
        start=len(self.playlist)
        self.playlist.extend(accepted)
        self.clip_styles.extend(styles)
        self.refresh_queue(start)
        if was_empty:
            self.black(); self.select_clip(0); self.tabs.setCurrentWidget(self.asset)
        self.say(f"Playlista: {len(self.playlist)} plików. Kolejność można zmieniać strzałkami.")

    def move_selected(self,delta):
        i=self.queue.currentRow(); j=i+delta
        if not (0<=i<len(self.playlist) and 0<=j<len(self.playlist)): return
        self.playlist[i],self.playlist[j]=self.playlist[j],self.playlist[i]
        self.clip_styles[i],self.clip_styles[j]=self.clip_styles[j],self.clip_styles[i]
        self.clear_effect_cache()
        if self.clip_index==i: self.clip_index=j
        elif self.clip_index==j: self.clip_index=i
        self.refresh_queue(j)

    def remove_selected(self):
        i=self.queue.currentRow()
        if not 0<=i<len(self.playlist): return
        if i==self.clip_index:
            self.black(); self.release(); self.media_path=None; self.frame=None; self.clip_index=-1
            self.asset.set_frame(None)
        elif i<self.clip_index: self.clip_index-=1
        self.playlist.pop(i)
        self.clip_styles.pop(i); self.clear_effect_cache()
        self.refresh_queue(i)
        self.say(f"Playlista: {len(self.playlist)} plików.")

    def clear_playlist(self):
        self.black(); self.release()
        self.playlist=[]; self.clip_styles=[]; self.clear_effect_cache()
        self.clip_index=-1; self.frame=None; self.media_path=None
        self.asset.set_frame(None); self.refresh_queue()

    def play_selected(self):
        self.require()
        row=self.queue.currentRow()
        if row not in self.included_rows():
            self.say("Zaznacz ptaszek przy tej pozycji, aby ją odtworzyć.")
            return
        self.start_item(row)

    def step(self,delta):
        self.require()
        if not self.playlist: raise ValueError("Dodaj animacje do playlisty.")
        index=self.neighbor(delta,True)
        if index is None: return self.say("Wszystkie pozycje są wyłączone.")
        self.select_clip(index); self.play()

    def prepare_restart(self):
        self.require(); self.target_screen()
        if not self.playlist: raise ValueError("Wczytaj materiał do odtwarzania.")
        self.select_clip(self.first_included())
        if not self.out.isVisible(): self.open_output()

    def restart(self):
        self.prepare_restart(); self.play()

    def play(self,epoch=None):
        self.require()
        if self.timer.isActive() and self.mode=="media": return
        if not self.playlist: raise ValueError("Dodaj animacje do playlisty.")
        if self.frame is None or self.clip_index<0 or self.finished:
            self.select_clip(self.first_included())
        self.mode="media"; self.render(self.frame); self.tabs.setCurrentWidget(self.preview)
        now=time.monotonic() if epoch is None else epoch
        self.video_start=now-self.elapsed_clip()
        self.timer.start(max(4,round(500/(self.fps*self.clip_styles[self.clip_index].get("speed",1)))) if self.cap is not None else 50)
        self.say(f"Odtwarzanie {self.clip_index+1}/{len(self.playlist)}: {Path(self.media_path).name}")

    def pause(self):
        if self.timer.isActive() and self.mode=="media" and self.cap is None:
            self.still_elapsed=max(0.,time.monotonic()-self.video_start)
        self.timer.stop()

    def advance_clip(self):
        index=self.neighbor(1,self.loop.isChecked())
        if index is None:
            self.timer.stop(); self.finished=True
            self.say("Koniec playlisty. Ostatnia klatka pozostaje na ekranie."); return
        self.select_clip(index)
        self.play()

    def tick(self):
        if self.mode!="media" or self.H is None: self.timer.stop(); return
        try:
            if self.cap is None:
                self.still_elapsed=max(0.,time.monotonic()-self.video_start)
                self.timeline.mark()
                total=self.photo_duration(self.clip_index)
                if self.show_fx.dynamic() or any(animated(t) for t in self.clip_styles[self.clip_index]["texts"]):
                    self.render(self.frame)
                if self.still_elapsed>=total: self.advance_clip()
                return
            style=self.clip_styles[self.clip_index]
            first,end=bounds(style,self.frame_count())
            offset=max(0,int((time.monotonic()-self.video_start)*self.fps*style.get("speed",1)))
            if style.get("reverse"):
                desired=end-1-offset
                if desired<first: self.advance_clip()
                elif desired<self.frame_index:
                    self.read_reverse(desired,first)
                    self.render(self.frame)
                return
            desired=first+offset
            if desired<=self.frame_index: return
            if end and desired>=end:
                self.advance_clip()
                return
            if desired-self.frame_index>8:
                if self.cap.set(cv.CAP_PROP_POS_FRAMES,desired): self.frame_index=desired-1
                else: desired=self.frame_index+8
            frame=None
            while self.frame_index<desired:
                ok,frame=self.cap.read()
                if not ok:
                    self.advance_clip(); return
                self.frame_index+=1
            if frame is not None:
                self.frame=frame; self.render(frame)
        except (ValueError,OSError,cv.error,RuntimeError,TypeError) as e:
            traceback.print_exc()
            self.black(); self.say(f"Playlista zatrzymana: {e}")

    def snapshot(self):
        return dict(version=1,titles=normalize_titles(self.show_fx.titles),guides=self.guide_settings,timeline=self.view_mode.currentIndex(),zoom=self.timeline.zoom.value(),panel_sizes=self.panels.sizes(),screen_key=self.assigned_key or screen_key(self.target_screen()),
            screen=self.screen.currentText(),resolution=list(self.resolution()),
            grid=[self.cols.value(),self.rows.value()],same_camera=self.same.isChecked(),
            ref=self.ref_path,cal=self.cal_path,ref_points=self.ref_view.points,
            cal_points=self.cal_view.points,solution_quad=None if self.cal_quad is None else self.cal_quad.tolist(),
            homography=None if self.H is None else self.H.tolist(),
            rectified_size=None if self.rectified is None else [self.rectified.shape[1],self.rectified.shape[0]],
            playlist=list(self.playlist),clip_styles=normalize_styles(self.clip_styles,len(self.playlist)),media=self.media_path,clip_index=self.clip_index,
            selected_row=self.queue.currentRow(),loop=self.loop.isChecked(),
            still_seconds=self.still_seconds.value(),tab=self.tabs.currentIndex())

    def restore_snapshot(self,d):
        # Restore preferences even when media is missing. Never illuminate the screen on launch.
        if d.get("screen_key")!=self.assigned_key:
            raise ValueError("Niezgodny ekran. Nie można automatycznie przywrócić kalibracji.")
        sizes=d.get("panel_sizes")
        if isinstance(sizes,list) and len(sizes)==2 and all(type(n) is int and 0<n<100000 for n in sizes):
            self.panels.setSizes(sizes)
        self.clear_playlist()
        self.w.setValue(d["resolution"][0]); self.h.setValue(d["resolution"][1])
        self.cols.setValue(d["grid"][0]); self.rows.setValue(d["grid"][1])
        self.same.setChecked(d.get("same_camera",True))
        self.loop.setChecked(d.get("loop",True))
        self.still_seconds.setValue(d.get("still_seconds",5))
        self.size=self.resolution()
        self.ref_path=d.get("ref"); self.cal_path=d.get("cal")
        self.ref=self.cal=None
        warnings=[]
        for path,attr,view in [(self.ref_path,"ref",self.ref_view),(self.cal_path,"cal",self.cal_view)]:
            view.set_frame(None)
            if path:
                try:
                    im=read_image(path); setattr(self,attr,im); view.set_frame(im)
                except (ValueError,cv.error): warnings.append(f"Brak zdjęcia: {path}")
        self.ref_view.points=d.get("ref_points",[]); self.ref_view.update()
        self.cal_view.points=d.get("cal_points",[]); self.cal_view.update()
        self.H=self.matrix=self.cal_quad=self.rectified=None
        if d.get("homography") is not None:
            try:
                H=np.asarray(d["homography"],np.float64)
                cq=quad(d["solution_quad"])
                if H.shape!=(3,3) or not np.isfinite(H).all() or abs(np.linalg.det(H))<1e-12:
                    raise ValueError("Nieprawidłowa macierz kalibracji.")
                mapped=project(cq,H)
                if not cv.isContourConvex(mapped.astype(np.float32)) or np.any(mapped < -2) or np.any(mapped[:,0]>self.size[0]+1) or np.any(mapped[:,1]>self.size[1]+1):
                    raise ValueError("Kalibracja poza obszarem wyjścia.")
                rq=quad(self.ref_view.points)
                sz=tuple(d.get("rectified_size") or rectified_size(rq))
                if len(sz)!=2 or not all(isinstance(n,int) and 2<=n<=4096 for n in sz):
                    raise ValueError("Nieprawidłowy rozmiar referencji.")
                rect=rectify(self.ref,rq,sz) if self.ref is not None else np.zeros((sz[1],sz[0],3),np.uint8)
                self.H,self.cal_quad,self.rectified=H,cq,rect
                self.asset.set_frame(rect if self.ref is not None else None)
            except (ValueError,TypeError,KeyError,cv.error) as e:
                warnings.append(f"Nie przywrócono kalibracji: {e}")
        self.show_fx.titles=normalize_titles(d.get("titles"))
        self.show_fx.clear()
        self.guide_settings=d.get("guides",{})
        self.view_mode.setCurrentIndex(1 if d.get("timeline")==1 else 0)
        self.timeline.zoom.setValue(int(d.get("zoom",42)))
        self.playlist=project_playlist(d)
        self.clip_styles=normalize_styles(d.get('clip_styles'),len(self.playlist))
        self.clear_effect_cache(); self.refresh_queue(0)
        if self.included_rows():
            i=d.get("clip_index",0)
            i=i if isinstance(i,int) and i in self.included_rows() else self.first_included()
            try: self.select_clip(i)
            except (ValueError,OSError,cv.error) as e: warnings.append(str(e))
            self.refresh_queue(d.get("selected_row",i))
        self.tabs.setCurrentIndex(max(0,min(self.tabs.count()-1,int(d.get("tab",0)))))
        self.say("Przywrócono sesję. Sprawdź obrys przed projekcją." + (" | "+" | ".join(warnings) if warnings else ""))
        return warnings

    def save_project(self):
        self.require()
        path=QFileDialog.getSaveFileName(self,"Zapisz projekt","mapping.json","JSON (*.json)")[0]
        if not path: return
        data=dict(version=1,titles=normalize_titles(self.show_fx.titles),guides=self.guide_settings,timeline=self.view_mode.currentIndex(),zoom=self.timeline.zoom.value(),resolution=list(self.size),grid=[self.cols.value(),self.rows.value()],
            ref=self.ref_path,cal=self.cal_path,media=self.media_path,ref_points=self.ref_view.points,
            cal_points=self.cal_quad.tolist(),screen=self.screen.currentText(),
            screen_key=screen_key(self.target_screen()),loop=self.loop.isChecked(),
            playlist=self.playlist,clip_styles=self.clip_styles,still_seconds=self.still_seconds.value())
        Path(path).write_text(json.dumps(data,indent=2),encoding="utf-8")
    def load_project(self):
        path=self.choose("Otwórz projekt","JSON (*.json)")
        if not path: return
        d=json.loads(Path(path).read_text(encoding="utf-8"))
        if d["version"]!=1: raise ValueError("Nieobsługiwana wersja projektu.")
        if self.assigned_screen is not None:
            if d.get("screen_key") is not None and d["screen_key"]!=screen_key(self.target_screen()):
                raise ValueError("Projekt zapisano dla innego ekranu lub konfiguracji. Wykonaj nową kalibrację.")
            if d.get("screen_key") is None and d.get("screen")!=self.screen.currentText():
                raise ValueError("Starszy projekt: wybierz kartę odpowiadającą pierwotnemu ekranowi.")
        self.clear_playlist()
        self.invalidate()
        self.loop.setChecked(d.get("loop",True))
        self.still_seconds.setValue(d.get("still_seconds",5))
        self.w.setValue(d["resolution"][0]); self.h.setValue(d["resolution"][1])
        self.cols.setValue(d["grid"][0]); self.rows.setValue(d["grid"][1])
        i=self.screen.findText(d["screen"])
        if i>=0 and self.assigned_screen is None: self.screen.setCurrentIndex(i)
        self.ref_path,self.cal_path=d["ref"],d["cal"]
        self.ref,self.cal=read_image(self.ref_path),read_image(self.cal_path)
        self.ref_view.set_frame(self.ref); self.ref_view.points=d["ref_points"]; self.ref_view.update()
        _,self.known=pattern(*self.resolution(),self.cols.value(),self.rows.value())
        self.cal_view.set_frame(overlay(self.cal,self.known)); self.cal_view.points=d["cal_points"]; self.cal_view.update()
        self.calibrate()
        self.show_fx.titles=normalize_titles(d.get("titles"))
        self.show_fx.clear()
        self.guide_settings=d.get("guides",{})
        self.view_mode.setCurrentIndex(1 if d.get("timeline")==1 else 0)
        self.timeline.zoom.setValue(int(d.get("zoom",42)))
        self.playlist=project_playlist(d)
        self.clip_styles=normalize_styles(d.get('clip_styles'),len(self.playlist))
        self.clear_effect_cache(); self.refresh_queue(0)
        if self.included_rows(): self.select_clip(self.first_included())
        self.say("Projekt odtworzony. Sprawdź ustawienia ekranu i obrys przed projekcją.")
    def closeEvent(self,event):
        self.release(); self.out.close(); event.accept()

class MultiStudio(QMainWindow):
    """One independent Studio and one borderless output per physical display."""
    def __init__(self):
        super().__init__()
        self.setWindowTitle("3D Mapping Studio | Multi Output 0.6")
        self.resize(1350,900)
        self.outputs=[]
        self.picker_screens=[]
        self.store=SessionStore(session_path())
        self.saved_profiles={}
        self.last_saved=None
        self.save_blocked=False
        self.awake=KeepAwake()
        self.restoring=True
        self.session_warnings=[]
        self.failed_profiles=set()
        root=QWidget(); self.setCentralWidget(root); layout=QVBoxLayout(root)
        controls=QHBoxLayout(); layout.addLayout(controls)
        self.picker=QComboBox()
        self.picker.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        controls.addWidget(QLabel("Ekran / projektor")); controls.addWidget(self.picker,1)
        self.add_button=QPushButton("Dodaj wyjście")
        self.add_button.clicked.connect(self.add_selected); controls.addWidget(self.add_button)
        for label,fn in [("Usuń kartę",self.remove_current),("Start wszystkich",self.play_all),
                         ("Pauza wszystkich",self.pause_all),("Blackout ALL",self.black_all),
                         ("Zamknij wyjścia",self.close_all)]:
            b=QPushButton(label); b.clicked.connect(fn); controls.addWidget(b)
        self.keep_awake=QCheckBox("Blokuj uśpienie i wygaszacz")
        power=QHBoxLayout(); layout.addLayout(power)
        self.keep_awake.setChecked(True); power.addWidget(self.keep_awake)
        self.power_status=QLabel(""); self.power_status.setWordWrap(True); power.addWidget(self.power_status,1)
        self.keep_awake.toggled.connect(self.update_power)
        self.status=QLabel("Każda karta ma własną kalibrację, rozdzielczość i materiał.")
        self.status.setWordWrap(True); layout.addWidget(self.status)
        self.channels=QTabWidget(); layout.addWidget(self.channels,1)
        self.setStyleSheet("QMainWindow,QWidget{background:#191e25;color:#e8eef5;} QPushButton{padding:7px;background:#2b3541;border:1px solid #43505e;} QComboBox{padding:5px;background:#252e38;} QTabBar::tab{padding:9px;background:#29323d;} QTabBar::tab:selected{background:#40596b;}")
        app=QApplication.instance()
        app.screenAdded.connect(self.screen_added)
        app.screenRemoved.connect(self.screen_removed)
        app.aboutToQuit.connect(self.shutdown)
        try:
            state=self.store.load()
            self.saved_profiles={profile_key(p["screen_key"]):p for p in state.get("outputs",[])}
        except (ValueError,OSError,KeyError,TypeError) as e:
            state={}; self.save_blocked=True
            self.session_warnings.append(f"Nie można odczytać sesji; automatyczny zapis zablokowany: {e}")
        self.keep_awake.blockSignals(True)
        self.keep_awake.setChecked(bool(state.get("keep_awake",True)))
        self.keep_awake.blockSignals(False)
        for screen in QApplication.screens():
            key=profile_key(screen_key(screen))
            if key in self.saved_profiles or screen!=QApplication.primaryScreen():
                self.add_output(screen)
        selected=state.get("selected_screen")
        for i,o in enumerate(self.outputs):
            if o.assigned_key==selected: self.channels.setCurrentIndex(i); break
        if state.get("window_geometry"):
            try: self.restoreGeometry(QByteArray(base64.b64decode(state["window_geometry"])))
            except (ValueError,TypeError): pass
        self.refresh()
        self.restoring=False
        self.update_power()
        self.autosave=QTimer(self); self.autosave.timeout.connect(self.persist_session); self.autosave.start(2000)
        self.power_timer=QTimer(self); self.power_timer.timeout.connect(self.update_power); self.power_timer.start(10000)
        if self.session_warnings: self.status.setText(" | ".join(self.session_warnings))
        self.persist_session()

    def update_power(self,*args):
        if self.keep_awake.isChecked():
            self.power_status.setText(self.awake.ensure())
        else:
            self.awake.stop()
            self.power_status.setText("Ochrona przed uśpieniem wyłączona.")

    def persist_session(self):
        if self.restoring or self.save_blocked: return
        try:
            for o in self.outputs:
                if o.connected:
                    snap=o.snapshot(); key=profile_key(snap["screen_key"])
                    if key not in self.failed_profiles: self.saved_profiles[key]=snap
            current=self.channels.currentWidget()
            state=dict(version=1,outputs=list(self.saved_profiles.values()),
                       keep_awake=self.keep_awake.isChecked(),
                       selected_screen=current.assigned_key if isinstance(current,Studio) else None,
                       window_geometry=base64.b64encode(bytes(self.saveGeometry())).decode("ascii"))
            encoded=json.dumps(state,ensure_ascii=False,sort_keys=True)
            if encoded!=self.last_saved:
                self.store.save(state)
                self.last_saved=encoded
        except (ValueError,OSError,TypeError,RuntimeError) as e:
            self.status.setText(f"Błąd automatycznego zapisu sesji: {e}")

    def screen_added(self,screen):
        key=profile_key(screen_key(screen))
        if key in self.saved_profiles:
            self.add_output(screen)
        self.refresh()

    def shutdown(self):
        self.persist_session()
        if hasattr(self,"autosave"): self.autosave.stop()
        if hasattr(self,"power_timer"): self.power_timer.stop()
        self.awake.stop()
        self.restoring=True

    def refresh(self,*args):
        self.picker.clear()
        used=[o.assigned_screen for o in self.outputs if o.connected]
        self.picker_screens=[s for s in QApplication.screens() if s not in used]
        for s in self.picker_screens:
            suffix=" [główny / ostrożnie]" if s==QApplication.primaryScreen() else ""
            self.picker.addItem(screen_label(s)+suffix)
        self.add_button.setEnabled(bool(self.picker_screens))

    def add_selected(self):
        i=self.picker.currentIndex()
        if not 0<=i<len(self.picker_screens): return
        screen=self.picker_screens[i]
        if screen not in QApplication.screens(): self.refresh(); return
        if screen==QApplication.primaryScreen():
            answer=QMessageBox.question(self,"Główny ekran","To ekran główny. Pełnoekranowa projekcja może zasłonić sterowanie. Esc zamyka wyjście. Dodać?")
            if answer!=QMessageBox.StandardButton.Yes: return
        self.add_output(screen); self.refresh()

    def add_output(self,screen):
        if any(o.connected and o.assigned_screen==screen for o in self.outputs): return
        studio=Studio(assigned_screen=screen)
        studio.setWindowFlags(Qt.WindowType.Widget)
        studio.before_pattern=self.isolate_pattern
        self.outputs.append(studio)
        index=self.channels.addTab(studio,screen_label(screen))
        self.channels.setCurrentIndex(index)
        screen.geometryChanged.connect(studio.geometry_changed)
        screen.logicalDotsPerInchChanged.connect(studio.geometry_changed)
        key=profile_key(studio.assigned_key)
        if key in self.saved_profiles:
            try:
                warnings=studio.restore_snapshot(self.saved_profiles[key])
                if warnings: self.session_warnings.extend(warnings)
            except (ValueError,OSError,KeyError,TypeError,cv.error) as e:
                self.failed_profiles.add(key)
                self.session_warnings.append(f"Nie przywrócono {screen_label(screen)}: {e}; zachowano poprzedni zapis.")
                studio.say(self.session_warnings[-1])

    def remove_current(self):
        o=self.channels.currentWidget()
        if not isinstance(o,Studio): return
        if QMessageBox.question(self,"Usuń wyjście","Niezapisana kalibracja tej karty zostanie utracona. Usunąć?")!=QMessageBox.StandardButton.Yes: return
        self.failed_profiles.discard(profile_key(o.assigned_key))
        self.saved_profiles.pop(profile_key(o.assigned_key),None)
        o.close_output(); o.release()
        self.channels.removeTab(self.channels.indexOf(o)); self.outputs.remove(o)
        o.out.close(); o.out.deleteLater(); o.deleteLater()
        self.refresh()
        self.persist_session()

    def screen_removed(self,screen):
        for o in self.outputs:
            if o.connected and o.assigned_screen==screen:
                snap=o.snapshot()
                key=profile_key(snap["screen_key"])
                if key not in self.failed_profiles: self.saved_profiles[key]=snap
                o.disconnect_output()
                i=self.channels.indexOf(o)
                self.channels.setTabText(i,self.channels.tabText(i)+" [ODŁĄCZONY]")
        self.refresh()
        self.status.setText("Odłączone wyjścia wyłączono. Pozostałe kanały zachowują ustawienia.")
        self.persist_session()

    def isolate_pattern(self,active):
        # Never illuminate the calibration target with another active pattern.
        for o in self.outputs:
            if o is not active and o.connected: o.black()
        self.status.setText("Kalibracja jednego projektora: inne wyjścia zostały wygaszone.")

    def active(self):
        return [o for o in self.outputs if o.connected]

    def black_all(self):
        for o in self.active(): o.black()
        self.status.setText("BLACKOUT: wszystkie aktywne wyjścia wygaszone.")

    def close_all(self):
        for o in self.active(): o.close_output()
        self.status.setText("Wszystkie aktywne okna projekcji zamknięte.")

    def pause_all(self):
        for o in self.active(): o.pause()
        self.status.setText("Odtwarzanie wstrzymane na wszystkich wyjściach.")

    def play_all(self):
        ready=[o for o in self.active() if o.H is not None and o.included_rows()]
        if not ready:
            self.status.setText("Brak skalibrowanych wyjść z materiałem."); return
        try:
            self.black_all()
            for o in ready: o.prepare_restart()
            epoch=time.monotonic()
            for o in ready: o.play(epoch)
        except (ValueError,OSError,cv.error,RuntimeError,TypeError) as e:
            traceback.print_exc()
            self.black_all()
            self.status.setText(f"Nie uruchomiono pokazu: {e}"); return
        self.status.setText(f"Uruchomiono {len(ready)} wyjść ze wspólnym zegarem. Pominięto {len(self.active())-len(ready)} niegotowych.")

    def closeEvent(self,event):
        self.shutdown()
        for o in self.outputs:
            o.release(); o.out.close()
        event.accept()

if __name__=="__main__":
    app=QApplication(sys.argv)
    win=MultiStudio(); win.show()
    sys.exit(app.exec())

