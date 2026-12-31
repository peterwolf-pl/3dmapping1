"""Editor-only perspective guides for a single calibrated plane."""
import math
import cv2 as cv
import numpy as np
from PySide6.QtCore import QPointF,QLineF,QRectF,Qt
from PySide6.QtGui import QPainterPath,QPolygonF,QPen,QColor,QPainter

def grid_lines(width,height,target,cols,rows):
    """Intersect projective coordinate lines with the viewport on the target side of the horizon."""
    src=np.float32([[0,0],[1,0],[1,1],[0,1]])
    H=cv.getPerspectiveTransform(src,np.float32(target))
    if not np.isfinite(H).all() or abs(np.linalg.det(H))<1e-10: return []
    inv=np.linalg.inv(H)
    screen=np.array([[0,0,1],[width,0,1],[width,height,1],[0,height,1]])@inv.T
    result=[]
    for axis,n in enumerate((cols,rows)):
        if min(screen[:,2])>1e-7:
            bounds=n*screen[:,axis]/screen[:,2]
            lo=max(-256,math.floor(min(bounds)))
            hi=min(n+256,math.ceil(max(bounds)))
        else:
            lo,hi=-256,n+256
        for k in range(lo,hi+1):
            # Inverse image of u=k/n or v=k/n in homogeneous coordinates.
            a,b,c=inv[axis]-(k/n)*inv[2]
            length=math.hypot(a,b)
            if length<1e-12: continue
            a,b,c=a/length,b/length,c/length
            x,y=-a*c,-b*c
            dx,dy=-b,a
            l,r=-math.inf,math.inf
            for offset,slope in ((x,dx),(width-x,-dx),(y,dy),(height-y,-dy),
                    (inv[2]@[x,y,1]-1e-7,inv[2]@[dx,dy,0])):
                if abs(slope)<1e-12:
                    if offset < -1e-6: r=-math.inf
                elif slope>0: l=max(l,-offset/slope)
                else: r=min(r,-offset/slope)
            if l<r:
                result.append((axis,k,QLineF(x+l*dx,y+l*dy,x+r*dx,y+r*dy)))
    return result

def paint_guides(p,w,h,target,lines,opacity):
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setOpacity(opacity/100)
    poly=QPolygonF([QPointF(float(x),float(y)) for x,y in target])
    inside=QPainterPath()
    inside.addPolygon(poly)
    inside.closeSubpath()
    outside=QPainterPath()
    outside.addRect(QRectF(0,0,w,h))
    outside.addPath(inside)
    outside.setFillRule(Qt.OddEvenFill)
    for path,color in ((outside,"#ffba61"),(inside,"#49daff")):
        p.setClipPath(path)
        p.setPen(QPen(QColor(color),1))
        p.drawLines(lines)
    p.setClipping(False)
    p.setPen(QPen(QColor("#ffffff"),1.8))
    p.drawPolygon(poly)
    p.restore()
