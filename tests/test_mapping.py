import unittest
import cv2 as cv
import numpy as np
from mapping import pattern,estimate,project,rectangle,quad,output_matrix,warp,rectify

class MappingTests(unittest.TestCase):
    def test_synthetic_projector_camera(self):
        w,h=1280,720
        img,known=pattern(w,h)
        camera_quad=np.float32([[90,60],[1210,130],[1140,770],[140,810]])
        true=cv.getPerspectiveTransform(rectangle(w,h),camera_quad)
        photo=cv.warpPerspective(img,true,(1400,900),borderValue=(40,40,40))
        H,stats=estimate(photo,known,camera_quad)
        self.assertGreaterEqual(stats["inlier_markers"],20)
        self.assertLess(stats["rms"],3)
        self.assertLess(np.max(np.linalg.norm(project(camera_quad,H)-rectangle(w,h),axis=1)),4)

    def test_identity_warp(self):
        q=rectangle(100,80)
        frame=np.full((80,100,3),123,np.uint8)
        H=output_matrix(np.eye(3),q,(100,80))
        np.testing.assert_array_equal(warp(frame,H,(100,80)),frame)
        np.testing.assert_array_equal(rectify(frame,q,(100,80)),frame)

    def test_missing_and_partial_corners(self):
        for points in ([],[[0,0]],[[0,0],[100,0],[100,100]],[[0,0]]*5):
            with self.subTest(points=points):
                with self.assertRaisesRegex(ValueError,"4 narożniki"):
                    quad(points)

    def test_low_contrast_calibration(self):
        img,known=pattern(1280,720)
        # Simulated illuminated surface with ambient light and gradual shading.
        shade=np.linspace(.25,.55,1280,dtype=np.float32)[None,:,None]
        photo=np.clip(img.astype(np.float32)*shade+65,0,255).astype(np.uint8)
        H,stats=estimate(photo,known,rectangle(1280,720))
        self.assertGreaterEqual(stats["inlier_markers"],20)
        self.assertLess(stats["rms"],3)

    def test_bad_quad(self):
        with self.assertRaises(ValueError): quad([[0,0],[100,100],[100,0],[0,100]])

    def test_no_markers(self):
        img,known=pattern(800,600)
        with self.assertRaises(ValueError): estimate(np.zeros_like(img),known,rectangle(800,600))

    def test_mask_outside(self):
        frame=np.full((100,100,3),255,np.uint8)
        q=np.float32([[20,30],[160,30],[160,180],[20,180]])
        out=warp(frame,output_matrix(np.eye(3),q,(100,100)),(200,200))
        self.assertEqual(int(out[0,0].sum()),0)
        self.assertEqual(int(out[100,100].sum()),765)

if __name__=="__main__": unittest.main()
