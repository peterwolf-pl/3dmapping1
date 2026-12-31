"""Common resizable stage and independently scrolling inspector."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QWidget,QSplitter,QScrollArea,QVBoxLayout,QLabel,QFrame,QLayout

class Stage(QWidget):
    resized=Signal()
    def __init__(self):
        super().__init__()
        self.setMinimumSize(260,180)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.resized.emit()
    def fit(self,size):
        w,h=size
        k=min(self.width()/w,self.height()/h)
        return max(2,round(w*k)),max(2,round(h*k))
    def display(self,label,pix):
        label.setFixedSize(pix.size())
        label.move((self.width()-pix.width())//2,(self.height()-pix.height())//2)
        label.setPixmap(pix)

class Panels(QSplitter):
    def __init__(self,preview=None):
        super().__init__(Qt.Horizontal)
        self.setChildrenCollapsible(False)
        self.setHandleWidth(7)
        self.setStyleSheet("QSplitter::handle {background:#44556a;} QSplitter::handle:hover {background:#00bda0;}")
        self.stage=preview if preview is not None else Stage()
        self.addWidget(self.stage)
        self.scroll=QScrollArea()
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setMinimumWidth(335)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        content=QWidget()
        self.controls=QVBoxLayout(content)
        self.controls.setSizeConstraint(QLayout.SetMinAndMaxSize)
        self.controls.setSpacing(7)
        self.scroll.setWidget(content)
        self.addWidget(self.scroll)
        self.setStretchFactor(0,1)
        self.setStretchFactor(1,0)
        self.setSizes([900,390])
    def heading(self,text):
        title=QLabel(text)
        title.setStyleSheet("color:#55dfc2; font-weight:bold; padding:6px 0;")
        self.controls.addWidget(title)
    def hint(self,text):
        label=QLabel(text)
        label.setWordWrap(True)
        self.controls.addWidget(label)

def setup_dialog(dialog):
    dialog.resize(1280,800)
    dialog.setWindowFlag(Qt.WindowMaximizeButtonHint,True)
    outer=QVBoxLayout(dialog)
    dialog.panels=Panels()
    outer.addWidget(dialog.panels,1)
    return outer,dialog.panels.controls
