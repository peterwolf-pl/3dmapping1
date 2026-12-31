"""Geometry engine. Coordinates are full-resolution image pixels (x, y)."""
import cv2 as cv
import numpy as np

def quad(points):
    q = np.asarray(points, np.float32).reshape(4, 2)
    if not np.isfinite(q).all() or not cv.isContourConvex(q) or cv.contourArea(q, oriented=True) < 100:
        raise ValueError("Select four corners clockwise: top-left, top-right, bottom-right, bottom-left.")
    return q

def rectangle(w, h):
    return np.float32([[0,0],[w-1,0],[w-1,h-1],[0,h-1]])

def dictionary():
    return cv.aruco.getPredefinedDictionary(cv.aruco.DICT_5X5_100)

def pattern(w, h, cols=8, rows=5):
    if min(w,h)<200 or cols*rows>100 or min(cols,rows)<2:
        raise ValueError("Invalid projector resolution or grid.")
    canvas=np.full((h,w),255,np.uint8)
    dx,dy=w/cols,h/rows
    side=int(min(dx,dy)*.64)
    known={}
    for y in range(rows):
        for x in range(cols):
            i=y*cols+x
            l,t=round((x+.5)*dx-side/2),round((y+.5)*dy-side/2)
            canvas[t:t+side,l:l+side]=cv.aruco.generateImageMarker(dictionary(),i,side)
            known[i]=rectangle(side,side)+[l,t]
    return cv.cvtColor(canvas,cv.COLOR_GRAY2BGR),known

def detect(photo):
    p=cv.aruco.DetectorParameters()
    p.cornerRefinementMethod=cv.aruco.CORNER_REFINE_SUBPIX
    detector=cv.aruco.ArucoDetector(dictionary(),p)
    gray=cv.cvtColor(photo,cv.COLOR_BGR2GRAY)
    corners,ids,_=detector.detectMarkers(gray)
    return {} if ids is None else {int(i):c.reshape(4,2) for i,c in zip(ids.ravel(),corners)}

def project(points,H):
    out=cv.perspectiveTransform(np.asarray(points,np.float32).reshape(-1,1,2),H).reshape(-1,2)
    if not np.isfinite(out).all():
        raise ValueError("Invalid perspective transformation.")
    return out

def estimate(photo,known,region,threshold=3.0):
    region=quad(region)
    found=detect(photo)
    ids=[i for i,c in found.items() if i in known and all(cv.pointPolygonTest(region,tuple(map(float,p)),False)>=0 for p in c)]
    if len(ids)<3:
        raise ValueError(f"Only {len(ids)} complete markers on target; need at least 3. Increase grid density or projector coverage.")
    src=np.concatenate([found[i] for i in ids]).astype(np.float32)
    dst=np.concatenate([known[i] for i in ids]).astype(np.float32)
    H,mask=cv.findHomography(src,dst,cv.RANSAC,threshold)
    if H is None or mask is None or not np.isfinite(H).all() or abs(np.linalg.det(H))<1e-12:
        raise ValueError("Could not compute a stable homography.")
    m=mask.ravel().astype(bool)
    good=sum(m.reshape(-1,4).sum(axis=1)>=3)
    if good<3 or m.mean()<.65:
        raise ValueError("Inconsistent marker geometry; select one flat surface only.")
    hull=cv.convexHull(src[m])
    coverage=cv.contourArea(hull)/cv.contourArea(region)
    if coverage<.10:
        raise ValueError("Markers cover too little of the selected surface.")
    errors=np.linalg.norm(project(src[m],H)-dst[m],axis=1)
    return H,dict(markers=len(ids),inlier_markers=int(good),inliers=int(m.sum()),rms=float(np.sqrt(np.mean(errors**2))),coverage=float(coverage))

def rectified_size(q):
    a,b,c,d=quad(q)
    w=round(max(np.linalg.norm(b-a),np.linalg.norm(c-d)))
    h=round(max(np.linalg.norm(d-a),np.linalg.norm(c-b)))
    scale=min(1.,4096/max(w,h))
    return max(2,round(w*scale)),max(2,round(h*scale))

def rectify(image,corners,size):
    H=cv.getPerspectiveTransform(quad(corners),rectangle(*size))
    return cv.warpPerspective(image,H,size)

def output_matrix(camera_to_projector,corners,media_size):
    # Media is rectangular, mapped to the physical target quadrilateral.
    H=camera_to_projector @ cv.getPerspectiveTransform(rectangle(*media_size),quad(corners))
    if not np.isfinite(H).all() or abs(np.linalg.det(H))<1e-12:
        raise ValueError("Invalid output transform.")
    return H

def warp(frame,H,size):
    return cv.warpPerspective(frame,H,size,flags=cv.INTER_LINEAR,borderMode=cv.BORDER_CONSTANT,borderValue=(0,0,0))

def overlay(photo,known):
    im=photo.copy()
    for i,c in detect(photo).items():
        if i not in known: continue
        cv.polylines(im,[np.round(c).astype(np.int32)],True,(0,255,90),max(2,im.shape[1]//600))
        p=tuple(np.round(c.mean(axis=0)).astype(int))
        cv.putText(im,str(i),p,cv.FONT_HERSHEY_SIMPLEX,max(.5,im.shape[1]/1500),(0,255,90),2)
    return im
