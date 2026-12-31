"""Clip-specific effects, normalized JSON settings and projector-space lighting."""
from framing import normalize_crop
import math
import re
import cv2 as cv
import numpy as np

MODES=("solid","halo","outer","vertical","horizontal","diagonal","radial","vignette")
def default_light():
    return dict(enabled=False,mode="halo",color="#ffce91",color2="#000000",
                intensity=45,reach=35,softness=100,angle=45,guard=2)

def unit_quad():
    return [[0.,0.],[1.,0.],[1.,1.],[0.,1.]]

def valid_pins(value):
    try:
        q=np.asarray(value,dtype=float)
    except (ValueError,TypeError,OverflowError):
        return False
    if q.shape!=(4,2) or not np.isfinite(q).all() or np.max(np.abs(q))>100:
        return False
    edges=np.roll(q,-1,axis=0)-q
    nxt=np.roll(edges,-1,axis=0)
    return bool(np.all(edges[:,0]*nxt[:,1]-edges[:,1]*nxt[:,0]>1e-5))

MOTIONS=("none","fade","hop","left","right","up","down")

def default_text():
    return dict(link="",enter="none",exit="none",enter_ms=600,exit_ms=600,text="Twój tekst",font="Arial",size=48,color="#ffffff",opacity=100,
                pins=unit_quad(),stretch_x=100,stretch_y=100,space="mapped",rotation=0,x=10,y=75,width=80,height=20,align="center",bold=False,italic=False,
                background=False,bg_color="#000000",bg_opacity=50)

def default_style(): return dict(crop=None,freeze=None,reverse=False,first=0,end=0,speed=1.,photo_seconds=None,included=True,light=default_light(),texts=[])

def sanitize(raw,defaults,colors,numbers,booleans):
    d=dict(defaults)
    if not isinstance(raw,dict): return d
    for k in colors:
        v=raw.get(k)
        if isinstance(v,str) and re.fullmatch(r"#[0-9a-fA-F]{6}",v): d[k]=v.lower()
    for k,lo,hi in numbers:
        try: d[k]=max(lo,min(hi,int(raw.get(k,d[k]))))
        except (ValueError,TypeError,OverflowError): pass
    for k in booleans: d[k]=raw.get(k,d[k]) is True
    return d

def normalize_light(raw):
    d=sanitize(raw,default_light(),("color","color2"),
               (("intensity",0,100),("reach",1,100),("softness",0,100),("angle",0,360),("guard",0,100)),("enabled",))
    if isinstance(raw,dict) and raw.get("mode") in MODES: d["mode"]=raw["mode"]
    return d

def normalize_text(raw):
    d=sanitize(raw,default_text(),("color","bg_color"),
        (("enter_ms",50,60000),("exit_ms",50,60000),("stretch_x",5,500),("stretch_y",5,500),("size",8,400),("opacity",0,100),("rotation",-360,360),("width",1,100),
         ("height",1,100),("bg_opacity",0,100)),("bold","italic","background"))
    if isinstance(raw,dict):
        span=raw.get("span")
        if isinstance(span,list) and len(span)==2 and all(type(v) in (float,int) for v in span) and 0<=span[0]<span[1]<=1:
            d["span"]=list(span)
        if isinstance(raw.get("link"),str): d["link"]=raw["link"][:64]
        for key in ("enter","exit"):
            if raw.get(key) in MOTIONS: d[key]=raw[key]
        if valid_pins(raw.get("pins")): d["pins"]=np.asarray(raw["pins"],float).tolist()
        if raw.get("space")=="projector": d["space"]="projector"
        for k in ("x","y"):
            try:
                value=float(raw.get(k,d[k]))
                if math.isfinite(value): d[k]=round(max(-100,min(100,value)),2)
            except (TypeError,ValueError,OverflowError): pass
        for k,limit in (("text",10000),("font",200)):
            if isinstance(raw.get(k),str): d[k]=raw[k][:limit]
        if raw.get("align") in ("left","center","right"): d["align"]=raw["align"]
    return d

def normalize_styles(raw,count):
    raw=raw if isinstance(raw,list) else []
    result=[]
    for i in range(count):
        v=raw[i] if i<len(raw) and isinstance(raw[i],dict) else {}
        texts=v.get("texts")
        seconds=v.get("photo_seconds")
        if type(seconds) is not int or not 1<=seconds<=3600: seconds=None
        speed=v.get("speed",1.)
        if type(speed) not in (int,float) or not .1<=speed<=8: speed=1.
        trims={k:v[k] if type(v.get(k)) is int and 0<=v[k]<2**31 else 0 for k in ("first","end")}
        freeze=v.get("freeze")
        if type(freeze) is not int or not 0<=freeze<2**31: freeze=None
        reverse=freeze is None and v.get("reverse") is True
        transition=v.get("transition","cut")
        if transition not in ("cut","fade","black","in","out"): transition="cut"
        ms=v.get("fade_ms",800)
        if type(ms) is not int or not 50<=ms<=30000: ms=800
        result.append(dict(crop=normalize_crop(v.get("crop")),transition=transition,fade_ms=ms,**trims,freeze=freeze,reverse=reverse,speed=speed,photo_seconds=seconds,included=v.get("included",True) is not False,light=normalize_light(v.get("light")),
                           texts=[normalize_text(t) for t in texts if isinstance(t,dict)] if isinstance(texts,list) else []))
    return result

def bgr(color):
    return np.array([int(color[5:7],16),int(color[3:5],16),int(color[1:3],16)],np.float32)

def protected_mask(size,corners,matrix=None,source_size=None,guard=2):
    w,h=size
    mask=np.zeros((h,w),np.uint8)
    cv.fillConvexPoly(mask,np.rint(np.asarray(corners)).astype(np.int32),255)
    if matrix is not None and source_size is not None:
        sw,sh=source_size
        support=cv.warpPerspective(np.full((sh,sw),255,np.uint8),matrix,(w,h),
            flags=cv.INTER_LINEAR,borderMode=cv.BORDER_CONSTANT,borderValue=0)
        mask[support>0]=255
    g=max(1,int(guard))
    return cv.dilate(mask,cv.getStructuringElement(cv.MORPH_ELLIPSE,(2*g+1,2*g+1)))

def build_light(size,corners,effect,matrix=None,source_size=None):
    e=normalize_light(effect); w,h=map(int,size)
    if not e["enabled"] or not e["intensity"]: return np.zeros((h,w,3),np.uint8)
    mask=protected_mask((w,h),corners,matrix,source_size,e["guard"])
    mode=e["mode"]; reach=max(1.,math.hypot(w,h)*e["reach"]/100.)
    yy,xx=np.ogrid[0:h,0:w]
    if mode=="solid":
        t=np.zeros((h,w),np.float32)
    elif mode in ("halo","outer"):
        t=np.clip(cv.distanceTransform(255-mask,cv.DIST_L2,5)/reach,0,1)
        if mode=="outer": t=1-t
    elif mode=="vertical": t=np.broadcast_to(yy/max(1,h-1),(h,w))
    elif mode=="horizontal": t=np.broadcast_to(xx/max(1,w-1),(h,w))
    elif mode=="diagonal":
        a=math.radians(e["angle"])
        t=(xx/max(1,w-1)-.5)*math.cos(a)+(yy/max(1,h-1)-.5)*math.sin(a)
        t=np.clip(t/max(.001,abs(math.cos(a))+abs(math.sin(a)))+.5,0,1)
    else:
        center=np.asarray(corners,dtype=np.float32).mean(axis=0)
        t=np.clip(np.sqrt((xx-center[0])**2+(yy-center[1])**2)/reach,0,1)
        if mode=="vignette": t=1-t
    t=np.asarray(t,np.float32); smooth=e["softness"]/100.
    t=t*(1-smooth)+(t*t*(3-2*t))*smooth
    c1,c2=bgr(e["color"]),bgr(e["color2"])
    out=np.empty((h,w,3),np.uint8)
    for k in range(3):
        v=(c1[k]+(c2[k]-c1[k])*t)*(e["intensity"]/100.)
        out[:,:,k]=np.rint(v).clip(0,255).astype(np.uint8)
    out[mask>0]=0
    return out

