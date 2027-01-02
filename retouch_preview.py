import math
import queue
import threading
from PIL import Image, ImageChops, ImageDraw, ImageFilter
from photo_adjust import adjust_photo

PREVIEW_EDGE = 512
PREVIEW_PIXELS = 262144


def render_patch_preview(image, points, offset, viewport, geometry, feather=2., values=None):
    if len(points)<3:return None
    cw,ch=viewport
    scale,x,y=geometry
    if scale<=0:return None
    left=max(0,math.floor(min(p[0] for p in points)*scale+x))
    top=max(0,math.floor(min(p[1] for p in points)*scale+y))
    right=min(cw,math.ceil(max(p[0] for p in points)*scale+x)+1)
    bottom=min(ch,math.ceil(max(p[1] for p in points)*scale+y)+1)
    width,height=right-left,bottom-top
    if width<=0 or height<=0:return None
    reduction=max(1.,width/PREVIEW_EDGE,height/PREVIEW_EDGE,
                  math.sqrt(width*height/PREVIEW_PIXELS))
    pw,ph=max(1,math.floor(width/reduction)),max(1,math.floor(height/reduction))
    step_x,step_y=width/pw,height/ph
    dx,dy=offset
    matrix=(step_x/scale,0,(left-x)/scale+dx,0,step_y/scale,(top-y)/scale+dy)
    source=image if image.mode=='RGB' else image.convert('RGB')
    sampled=source.transform((pw,ph),Image.Transform.AFFINE,matrix,
                             resample=Image.Resampling.BILINEAR)
    factor=2
    mask=Image.new('L',(pw*factor,ph*factor))
    polygon=[((px*scale+x-left)/step_x*factor,(py*scale+y-top)/step_y*factor) for px,py in points]
    ImageDraw.Draw(mask).polygon(polygon,fill=255)
    mask=mask.resize((pw,ph),Image.Resampling.LANCZOS)
    if feather>0:
        radius=float(feather)*scale/max(step_x,step_y)
        mask=ImageChops.multiply(mask,mask.filter(ImageFilter.GaussianBlur(radius)))
    if values and any(abs(value)>.0001 for value in values.values()):
        sampled=adjust_photo(sampled,values)
    overlay=sampled.convert('RGBA')
    overlay.putalpha(mask)
    if overlay.size!=(width,height):overlay=overlay.resize((width,height),Image.Resampling.BILINEAR)
    return overlay,(left,top)


class PatchPreviewWorker:
    def __init__(self):
        self.condition=threading.Condition()
        self.pending=None
        self.closed=False
        self.epoch=0
        self.results=queue.Queue(maxsize=1)
        self.thread=threading.Thread(target=self._run,daemon=True)
        self.thread.start()

    def submit(self,key,request):
        with self.condition:
            if self.closed:return
            self.pending=(self.epoch,key,request)
            self.condition.notify()

    def invalidate(self):
        with self.condition:
            self.epoch+=1
            self.pending=None
            self._clear_results()

    def _clear_results(self):
        try:
            while True:self.results.get_nowait()
        except queue.Empty:pass

    def _run(self):
        while True:
            with self.condition:
                while self.pending is None and not self.closed:self.condition.wait()
                if self.closed:return
                epoch,key,request=self.pending
                self.pending=None
            try:
                result=render_patch_preview(**request)
                error=None
            except Exception as exc:
                result,error=None,str(exc)
            with self.condition:
                if self.closed:return
                if epoch!=self.epoch:continue
                self._clear_results()
                self.results.put_nowait((key,result,error))

    def close(self):
        with self.condition:
            self.closed=True
            self.pending=None
            self._clear_results()
            self.condition.notify_all()
