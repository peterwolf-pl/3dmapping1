"""Projector-space title track and non-overlapping clip transitions."""
import cv2 as cv
import numpy as np
from clip_effects import normalize_text
from effects_ui import cache_layers,draw_layers

TRANSITIONS={"cut":"Cięcie","fade":"Fade","black":"Fade przez czerń","in":"Fade In","out":"Fade Out"}

def normalize_titles(raw):
    result=[]
    if isinstance(raw,list):
        for item in raw:
            if not isinstance(item,dict): continue
            start=item.get("start",0)
            length=item.get("length",5)
            if not all(type(v) in (float,int) and 0<=v<=604800 for v in (start,length)): continue
            layer=normalize_text(item.get("layer"))
            layer.pop("span",None)
            layer["space"]="projector"
            result.append(dict(start=start,length=max(.05,length),layer=layer))
    return result

def blend(frame,elapsed,duration,style,previous,next_frame):
    mode=style.get("transition","cut")
    seconds=style.get("fade_ms",800)/1000
    intro=previous.get("fade_ms",800)/2000 if previous.get("transition")=="black" else 0
    if mode=="in": intro=max(intro,seconds)
    outro=seconds if mode in ("fade","out") else seconds/2 if mode=="black" else 0
    if duration and intro+outro>duration:
        factor=duration/(intro+outro)
        intro*=factor
        outro*=factor
    if intro and elapsed<intro:
        return cv.convertScaleAbs(frame,alpha=max(0,elapsed/intro))
    if duration and outro and elapsed>duration-outro:
        weight=min(1.,max(0.,(elapsed-duration+outro)/outro))
        if mode=="fade":
            target=next_frame()
            if target is not None: return cv.addWeighted(frame,1-weight,target,weight,0)
        return cv.convertScaleAbs(frame,alpha=1-weight)
    return frame

class ShowEffects:
    def __init__(self,studio):
        self.studio=studio
        self.titles=[]
        self.clear()

    def clear(self):
        self.cache={}
        self.next_key=None
        self.target=None

    def next_image(self):
        o=self.studio
        i=o.neighbor(1,o.loop.isChecked())
        if i is None: return None
        from timeline import source_frame
        from mapping import output_matrix,warp,project
        from clip_effects import build_light
        s=o.clip_styles[i]
        path=o.playlist[i]
        key=(path,repr(s),o.target_ratio(),o.size,o.H.tobytes(),o.cal_quad.tobytes())
        if key==self.next_key: return self.target
        if o.is_still(i) and s.get("freeze") is None:
            image=cv.imread(path)
        else:
            cap=cv.VideoCapture(path)
            try:
                index=source_frame(s,int(cap.get(cv.CAP_PROP_FRAME_COUNT)))
                if index: cap.set(cv.CAP_PROP_POS_FRAMES,index)
                _,image=cap.read()
            finally: cap.release()
        if image is None: return None
        image=o.framed(image,i)
        h,w=image.shape[:2]
        matrix=output_matrix(o.H,o.cal_quad,(w,h))
        duration=o.timeline.duration(i)
        image=draw_layers(image,cache_layers((w,h),s["texts"]),0,duration)
        image=warp(image,matrix,o.size)
        if s["light"]["enabled"]:
            image=cv.add(image,build_light(o.size,project(o.cal_quad,o.H),s["light"],matrix,(w,h)))
        self.target=draw_layers(image,cache_layers(o.size,s["texts"],"projector"),0,duration)
        self.next_key=key
        return self.target

    def previous(self):
        o=self.studio
        i=o.neighbor(-1,o.loop.isChecked())
        return o.clip_styles[i] if i is not None else {}

    def dynamic(self):
        o=self.studio
        return self.titles or o.clip_styles[o.clip_index].get("transition","cut")!="cut" or self.previous().get("transition")=="black"

    def composite(self,frame,elapsed,duration):
        o=self.studio
        frame=blend(frame,elapsed,duration,o.clip_styles[o.clip_index],self.previous(),self.next_image)
        if not self.titles: return frame
        now=o.timeline.start_time(o.clip_index)+elapsed
        active={}
        for i,item in enumerate(self.titles):
            t=now-item["start"]
            if not 0<=t<item["length"]: continue
            key=(i,o.size,repr(item["layer"]))
            if key not in self.cache:
                self.cache[key]=cache_layers(o.size,[item["layer"]],"projector")
            active[key]=self.cache[key]
            frame=draw_layers(frame,active[key],t,item["length"])
        self.cache=active
        return frame
