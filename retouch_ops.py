import math
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

try:
    import cv2
    HAS_RETOUCH = hasattr(cv2, 'seamlessClone')
except Exception:
    cv2 = None
    HAS_RETOUCH = False

MAX_RETOUCH_PIXELS = 4_000_000


def stroke_mask(size, points, diameter):
    if not points: raise ValueError('브러시 경로가 없습니다.')
    radius = max(1., float(diameter)/2)
    width, height = size
    left = max(0, math.floor(min(p[0] for p in points)-radius-1))
    top = max(0, math.floor(min(p[1] for p in points)-radius-1))
    right = min(width, math.ceil(max(p[0] for p in points)+radius+2))
    bottom = min(height, math.ceil(max(p[1] for p in points)+radius+2))
    validate_box((left, top, right, bottom))
    mask = Image.new('L', (right-left, bottom-top))
    draw = ImageDraw.Draw(mask)
    local = [(x-left,y-top) for x,y in points]
    if len(local)>1: draw.line(local, fill=255, width=max(1, round(diameter)), joint='curve')
    for x,y in local: draw.ellipse((x-radius,y-radius,x+radius,y+radius),fill=255)
    return (left,top,right,bottom), mask


def polygon_mask(size, points):
    if len(points)<3: raise ValueError('세 점 이상으로 영역을 둘러 선택해 주세요.')
    width,height=size
    left=max(0,math.floor(min(p[0] for p in points)))
    top=max(0,math.floor(min(p[1] for p in points)))
    right=min(width,math.ceil(max(p[0] for p in points))+1)
    bottom=min(height,math.ceil(max(p[1] for p in points))+1)
    validate_box((left,top,right,bottom))
    factor=4
    large=Image.new('L',((right-left)*factor,(bottom-top)*factor))
    ImageDraw.Draw(large).polygon([((x-left)*factor,(y-top)*factor) for x,y in points],fill=255)
    mask=large.resize((right-left,bottom-top),Image.Resampling.LANCZOS)
    if np.count_nonzero(np.asarray(mask)>=128)<8: raise ValueError('선택 영역이 너무 작습니다.')
    return (left,top,right,bottom),mask


def validate_box(box):
    left,top,right,bottom=box
    if right-left<2 or bottom-top<2: raise ValueError('복구 영역이 너무 작습니다.')
    if (right-left)*(bottom-top)>MAX_RETOUCH_PIXELS:
        raise ValueError('한 번에 복구할 영역은 400만 픽셀 이하로 나누어 사용해 주세요.')


def _reflect_region(image, box):
    left,top,right,bottom=box
    w,h=image.size
    l,t,r,b=max(0,left),max(0,top),min(w,right),min(h,bottom)
    if r<=l or b<=t: raise ValueError('이미지 밖의 영역은 샘플로 사용할 수 없습니다.')
    pixels=np.asarray(image.crop((l,t,r,b)).convert('RGB'))
    mode='reflect' if pixels.shape[0]>1 and pixels.shape[1]>1 else 'edge'
    padded=np.pad(pixels,((t-top,bottom-b),(l-left,right-r),(0,0)),mode=mode)
    return np.ascontiguousarray(padded[:,:,::-1])


def sample_region(image, box, offset):
    dx,dy=float(offset[0]),float(offset[1])
    ix,iy=math.floor(dx),math.floor(dy)
    fx,fy=dx-ix,dy-iy
    left,top,right,bottom=box
    if abs(fx)<1.e-9 and abs(fy)<1.e-9:
        return _reflect_region(image,(left+ix,top+iy,right+ix,bottom+iy))
    source=_reflect_region(image,(left+ix,top+iy,right+ix+1,bottom+iy+1))
    sampled=Image.fromarray(source).transform((right-left,bottom-top),Image.Transform.AFFINE,
              (1,0,fx,0,1,fy),resample=Image.Resampling.BILINEAR)
    return np.ascontiguousarray(np.asarray(sampled))


def blend_region(image, box, mask, offset, feather=2.):
    if not HAS_RETOUCH: raise RuntimeError('복구·패치 기능에는 opencv-python 설치가 필요합니다.')
    validate_box(box)
    if image.width<4 or image.height<4: raise ValueError('이미지가 너무 작습니다.')
    if mask.size!=(box[2]-box[0],box[3]-box[1]) or mask.mode!='L':
        raise ValueError('복구 마스크 형식이 맞지 않습니다.')
    bbox=mask.getbbox()
    if bbox is None: raise ValueError('복구할 영역을 선택해 주세요.')
    dx,dy=float(offset[0]),float(offset[1])
    if not math.isfinite(dx) or not math.isfinite(dy): raise ValueError('샘플 위치가 올바르지 않습니다.')
    if abs(dx)<1.e-6 and abs(dy)<1.e-6: raise ValueError('현재 영역과 다른 샘플 위치를 선택해 주세요.')
    l,t,r,b=bbox
    mask=mask.crop(bbox)
    left,top,right,bottom=box[0]+l,box[1]+t,box[0]+r,box[1]+b
    w,h=right-left,bottom-top
    if left+dx<0 or top+dy<0 or right+dx>image.width or bottom+dy>image.height:
        raise ValueError('샘플 영역이 이미지 밖으로 나갔습니다. 샘플을 다시 지정하거나 복구 범위를 줄여 주세요.')
    feather=max(0.,min(30.,float(feather)))
    pad=max(12,math.ceil(feather*3)+4)
    target_box=(left-pad,top-pad,right+pad,bottom+pad)
    target=_reflect_region(image,target_box)
    source=sample_region(image,target_box,(dx,dy))
    local_mask=np.zeros(target.shape[:2],dtype=np.uint8)
    local_mask[pad:pad+h,pad:pad+w]=np.where(np.asarray(mask)>=128,255,0).astype(np.uint8)
    bx,by,bw,bh=cv2.boundingRect(local_mask)
    center=(bx+bw//2,by+bh//2)
    mixed=cv2.seamlessClone(source,target,local_mask,center,cv2.NORMAL_CLONE)
    corrected=Image.fromarray(np.ascontiguousarray(mixed[pad:pad+h,pad:pad+w,::-1]))
    alpha=mask
    if feather>0: alpha=ImageChops.multiply(mask,mask.filter(ImageFilter.GaussianBlur(feather)))
    result=image.convert('RGB').copy()
    result.paste(corrected,(left,top),alpha)
    return result


def heal_stroke(image, points, diameter, offset, feather=2.):
    box,mask=stroke_mask(image.size,points,diameter)
    return blend_region(image,box,mask,offset,feather)


def patch_selection(image, points, offset, feather=2.):
    box,mask=polygon_mask(image.size,points)
    return blend_region(image,box,mask,offset,feather)


def inside_polygon(point, polygon):
    x,y=point
    inside=False
    if len(polygon)<3:return False
    x0,y0=polygon[-1]
    for x1,y1 in polygon:
        if (y1>y)!=(y0>y) and x<(x0-x1)*(y-y1)/(y0-y1)+x1:inside=not inside
        x0,y0=x1,y1
    return inside
