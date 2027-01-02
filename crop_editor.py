import math
import tkinter as tk
from tkinter import ttk
from zoom_editor import ZoomEditor


def ratio_box(anchor, point, ratio, size):
    ax, ay = anchor
    w, h = size
    x, y = max(0., min(w, point[0])), max(0., min(h, point[1]))
    dx, dy = x-ax, y-ay
    sx, sy = (1 if dx >= 0 else -1), (1 if dy >= 0 else -1)
    width, height = abs(dx), abs(dy)
    if ratio:
        width = max(width, height*ratio)
        height = width/ratio
        allowed_w = w-ax if sx > 0 else ax
        allowed_h = h-ay if sy > 0 else ay
        factor = min(1., allowed_w/max(width, 1e-8), allowed_h/max(height, 1e-8))
        width *= factor; height *= factor
    bx = max(0., min(float(w), ax+sx*width))
    by = max(0., min(float(h), ay+sy*height))
    return (min(ax,bx), min(ay,by), max(ax,bx), max(ay,by))


class CropEditor(ZoomEditor):
    def __init__(self, *args, **kwargs):
        self.crop_drag = None
        self.crop_ratio_var = None
        super().__init__(*args, **kwargs)

    def build_crop_controls(self, body):
        group = self.section(body, '자르기 설정')
        self.crop_ratio_var = tk.StringVar(master=self.win, value='원본 비율')
        self.custom_w = tk.StringVar(master=self.win, value='3')
        self.custom_h = tk.StringVar(master=self.win, value='2')
        self.pixel_w = tk.StringVar(master=self.win, value='')
        self.pixel_h = tk.StringVar(master=self.win, value='')
        ttk.Label(group, text='자르기 비율').pack(anchor='w', pady=(2, 3))
        combo = ttk.Combobox(group, state='readonly', textvariable=self.crop_ratio_var,
                             values=['자유 비율', '원본 비율', '3:2', '16:9', '1:1', '4:3', '사용자 비율'])
        combo.pack(fill='x', pady=(0, 8))
        combo.bind('<<ComboboxSelected>>', self.preset_changed)
        ttk.Label(group, text='사용자 비율').pack(anchor='w', pady=(2, 3))
        row = ttk.Frame(group)
        row.pack(fill='x', pady=(0, 4))
        row.grid_columnconfigure(0, weight=1, uniform='crop_custom_ratio')
        row.grid_columnconfigure(2, weight=1, uniform='crop_custom_ratio')
        ttk.Entry(row, textvariable=self.custom_w, width=6, justify='right').grid(row=0, column=0, sticky='ew')
        ttk.Label(row, text=':').grid(row=0, column=1, padx=8)
        ttk.Entry(row, textvariable=self.custom_h, width=6, justify='right').grid(row=0, column=2, sticky='ew')
        ttk.Button(group, text='사용자 비율 적용', width=0, style='PaletteCompact.TButton',
                   command=self.custom_ratio).pack(fill='x', pady=2)
        ttk.Button(group, text='가로·세로 비율 전환', width=0, style='PaletteCompact.TButton',
                   command=self.swap_ratio).pack(fill='x', pady=(2, 8))
        ttk.Separator(group).pack(fill='x', pady=(0, 6))
        ttk.Label(group, text='선택 크기 (원본 픽셀, 리사이즈 아님)').pack(anchor='w', pady=(2, 3))
        row = ttk.Frame(group)
        row.pack(fill='x', pady=(0, 4))
        row.grid_columnconfigure(0, weight=1, uniform='crop_pixels')
        row.grid_columnconfigure(2, weight=1, uniform='crop_pixels')
        ttk.Entry(row, textvariable=self.pixel_w, width=6, justify='right').grid(row=0, column=0, sticky='ew')
        ttk.Label(row, text=' × ').grid(row=0, column=1, padx=5)
        ttk.Entry(row, textvariable=self.pixel_h, width=6, justify='right').grid(row=0, column=2, sticky='ew')
        ttk.Button(group, text='입력 크기로 선택', width=0, style='PaletteCompact.TButton',
                   command=self.pixel_selection).pack(fill='x', pady=2)
        ttk.Button(group, text='자르기 취소', width=0, style='PaletteCompact.TButton',
                   command=self.cancel_crop).pack(fill='x', pady=2)
        ttk.Label(group, text='테두리·모서리: 크기 조절\n안쪽 드래그: 영역 이동\nEnter: 자르기 / Esc: 선택 취소',
                  wraplength=220).pack(anchor='w', pady=3)
        return group

    def crop_ratio(self):
        name = self.crop_ratio_var.get()
        if name == '자유 비율': return None
        if name == '원본 비율': return self.orig.width/self.orig.height
        if name == '사용자 비율':
            try:
                a,b = float(self.custom_w.get()), float(self.custom_h.get())
                if math.isfinite(a) and math.isfinite(b) and a > 0 and b > 0: return a/b
            except (ValueError, OverflowError): pass
            return None
        a,b = name.split(':')
        return float(a)/float(b)

    def preset_changed(self, _event=None):
        self.tool.set('crop')
        self.crop_drag = None
        w,h = self.im.size
        ratio = self.crop_ratio()
        width, height = w*.9, h*.9
        if ratio:
            width = min(width, height*ratio)
            height = width/ratio
        self.sel = ((w-width)/2, (h-height)/2, (w+width)/2, (h+height)/2)
        self.redraw()

    def custom_ratio(self):
        try:
            a,b = float(self.custom_w.get()), float(self.custom_h.get())
            if not (math.isfinite(a) and math.isfinite(b) and a>0 and b>0): raise ValueError()
        except (ValueError, OverflowError):
            self.status_note('가로·세로 비율에 0보다 큰 숫자를 입력하세요.')
            return
        self.crop_ratio_var.set('사용자 비율')
        self.preset_changed()

    def swap_ratio(self):
        ratio = self.crop_ratio()
        if ratio is None: return
        self.custom_w.set('1'); self.custom_h.set(str(ratio))
        self.crop_ratio_var.set('사용자 비율'); self.preset_changed()

    def pixel_selection(self):
        try:
            w,h = int(self.pixel_w.get()), int(self.pixel_h.get())
            if w < 2 or h < 2 or w > self.im.width or h > self.im.height: raise ValueError()
        except ValueError:
            self.status_note('이미지 범위 안의 가로·세로 픽셀 크기(2 이상)를 입력하세요.'); return
        cx,cy = self.im.width/2, self.im.height/2
        if self.sel: cx,cy = (self.sel[0]+self.sel[2])/2, (self.sel[1]+self.sel[3])/2
        x = max(0, min(self.im.width-w, round(cx-w/2)))
        y = max(0, min(self.im.height-h, round(cy-h/2)))
        self.crop_ratio_var.set('자유 비율')
        self.tool.set('crop'); self.sel=(x,y,x+w,y+h); self.redraw()

    def on_tool(self):
        super().on_tool()
        self.crop_drag = None
        if self.tool.get() == 'crop': self.preset_changed()

    def draw_sel(self):
        self.cv.delete('sel')
        if not self.sel: return
        x0,y0,x1,y1 = self.sel
        a,b = self.to_view((x0,y0)), self.to_view((x1,y1))
        l,t,r,d = a[0],a[1],b[0],b[1]
        cw,ch = self.cv.winfo_width(),self.cv.winfo_height()
        for rect in [(0,0,cw,t),(0,d,cw,ch),(0,t,l,d),(r,t,cw,d)]:
            if rect[2]>rect[0] and rect[3]>rect[1]:
                self.cv.create_rectangle(*rect, fill='black', stipple='gray50', width=0, tags='sel')
        self.cv.create_rectangle(l,t,r,d,outline='white',width=2,tags='sel')
        for q in (1/3,2/3):
            self.cv.create_line(l+(r-l)*q,t,l+(r-l)*q,d,fill='white',dash=(3,3),tags='sel')
            self.cv.create_line(l,t+(d-t)*q,r,t+(d-t)*q,fill='white',dash=(3,3),tags='sel')
        for x,y in self.handle_positions().values():
            vx,vy=self.to_view((x,y))
            self.cv.create_rectangle(vx-4,vy-4,vx+4,vy+4,fill='white',outline='black',tags='sel')
        self.pixel_w.set(str(max(0, round(x1)-round(x0))))
        self.pixel_h.set(str(max(0, round(y1)-round(y0))))

    def handle_positions(self):
        l,t,r,b=self.sel; cx,cy=(l+r)/2,(t+b)/2
        return {'nw':(l,t),'n':(cx,t),'ne':(r,t),'e':(r,cy),
                'se':(r,b),'s':(cx,b),'sw':(l,b),'w':(l,cy)}

    def on_press(self,event):
        if self.tool.get() != 'crop': return super().on_press(event)
        self.cv.focus_set(); self.start=None
        point=self.to_img(event)
        if self.sel:
            handles=self.handle_positions()
            for name,p in handles.items():
                vx,vy=self.to_view(p)
                if abs(event.x-vx)<=8 and abs(event.y-vy)<=8:
                    self.crop_drag=('resize',name,point,self.sel); return 'break'
            l,t,r,b=self.sel
            if l<=point[0]<=r and t<=point[1]<=b:
                self.crop_drag=('move',None,point,self.sel); return 'break'
        self.crop_drag=('new',None,point,None)
        self.sel=None; self.cv.delete('sel')
        return 'break'

    def on_motion(self,event):
        if self.scrub is not None: return super().on_motion(event)
        if not self.crop_drag: return super().on_motion(event)
        mode,handle,start,old=self.crop_drag
        point=self.to_img(event); w,h=self.im.size; ratio=self.crop_ratio()
        if mode=='move':
            l,t,r,b=old; dx=point[0]-start[0]; dy=point[1]-start[1]
            dx=max(-l,min(w-r,dx)); dy=max(-t,min(h-b,dy))
            self.sel=(l+dx,t+dy,r+dx,b+dy)
        elif mode=='new': self.sel=ratio_box(start,point,ratio,(w,h))
        else:
            l,t,r,b=old
            if len(handle)==2:
                opposite={'nw':(r,b),'ne':(l,b),'se':(l,t),'sw':(r,t)}[handle]
                self.sel=ratio_box(opposite,point,ratio,(w,h))
            else:
                if handle in ('w','e'):
                    anchor=r if handle=='w' else l
                    width=min(abs(point[0]-anchor), anchor if handle=='w' else w-anchor)
                    if ratio:
                        width=min(width,2*min((t+b)/2,h-(t+b)/2)*ratio)
                        height=width/ratio; cy=(t+b)/2
                        x=anchor-width if handle=='w' else anchor
                        self.sel=(max(0,x),cy-height/2,min(w,x+width),cy+height/2)
                    else: self.sel=(min(anchor,point[0]),t,max(anchor,point[0]),b)
                else:
                    anchor=b if handle=='n' else t
                    height=min(abs(point[1]-anchor), anchor if handle=='n' else h-anchor)
                    if ratio:
                        height=min(height,2*min((l+r)/2,w-(l+r)/2)/ratio)
                        width=height*ratio; cx=(l+r)/2
                        y=anchor-height if handle=='n' else anchor
                        self.sel=(cx-width/2,max(0,y),cx+width/2,min(h,y+height))
                    else: self.sel=(l,min(anchor,point[1]),r,max(anchor,point[1]))
        self.draw_sel(); self.update_buttons()
        return 'break'

    def scrub_start(self, event):
        self.crop_drag = None
        return super().scrub_start(event)

    def release(self, event):
        if self.scrub is not None:
            return super().release(event)
        return self.on_release(event)

    def on_release(self,event):
        if self.crop_drag:
            self.on_motion(event); self.crop_drag=None
            if self.sel and (self.sel[2]-self.sel[0]<2 or self.sel[3]-self.sel[1]<2): self.sel=None
            self.redraw(); return 'break'
        return super().on_release(event)

    def cancel_crop(self):
        self.crop_drag=None; self.sel=None; self.redraw()

    def on_escape(self,event=None):
        if self.tool.get()=='crop':
            self.cancel_crop(); return 'break'
        return super().on_escape(event)
