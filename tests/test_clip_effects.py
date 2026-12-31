import unittest
import cv2 as cv
import numpy as np
from clip_effects import default_style,normalize_styles,build_light,MODES,protected_mask

class ClipEffectTests(unittest.TestCase):
    def test_defaults_and_migration(self):
        a,b=normalize_styles(None,2)
        a["light"]["enabled"]=True
        self.assertFalse(b["light"]["enabled"])
        self.assertEqual(b["texts"],[])
    def test_each_gradient_protects_media(self):
        q=np.float32([[40,30],[160,22],[170,100],[32,110]])
        mask=protected_mask((200,140),q,guard=2)
        for mode in MODES:
            with self.subTest(mode=mode):
                im=build_light((200,140),q,dict(enabled=True,mode=mode,color="#ffffff",color2="#ff9900",intensity=70))
                self.assertFalse(im[mask>0].any())
                self.assertTrue(im[mask==0].any())
    def test_disabled_light(self):
        q=np.float32([[10,10],[30,10],[30,30],[10,30]])
        self.assertFalse(build_light((50,50),q,default_style()["light"]).any())
    def test_style_roundtrip(self):
        raw=[dict(light=dict(enabled=True,intensity=150),texts=[dict(text="Zażółć gęślą",font="Arial",size=48)])]
        s=normalize_styles(raw,2)
        self.assertEqual(s[0]["light"]["intensity"],100)
        self.assertEqual(s[0]["texts"][0]["text"],"Zażółć gęślą")
        self.assertEqual(normalize_styles(s,2),s)
    def test_warp_support_not_illuminated(self):
        q=np.float32([[20.5,10.5],[80.5,12.5],[77.5,80.5],[21.5,90.5]])
        src=np.float32([[0,0],[39,0],[39,29],[0,29]])
        H=cv.getPerspectiveTransform(src,q)
        support=cv.warpPerspective(np.full((30,40),255,np.uint8),H,(100,100))
        light=build_light((100,100),q,dict(enabled=True,mode="solid",color="#ffffff"),H,(40,30))
        self.assertFalse(light[support>0].any())
