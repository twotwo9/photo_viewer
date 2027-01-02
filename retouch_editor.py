import math
import queue
import threading
import tkinter as tk
from tkinter import ttk
from PIL import Image, ImageChops, ImageTk
from retouch_preview import PatchPreviewWorker

from crop_editor import CropEditor
from dialogs import messagebox
from retouch_ops import HAS_RETOUCH, heal_stroke, patch_selection, inside_polygon

RETOUCH_TOOLS = ('heal', 'patch')
FADE_MODES = ('일반', '어둡게', '밝게', '색상', '광도')


def fade_image(before, after, opacity, mode='일반'):
    before = before if before.mode == 'RGB' else before.convert('RGB')
    after = after if after.mode == 'RGB' else after.convert('RGB')
    if before.size != after.size:
        raise ValueError('희미하게 할 이미지 크기가 맞지 않습니다.')
    opacity = max(0., min(1., float(opacity)))
    box = ImageChops.difference(before, after).getbbox()
    if box is None or opacity <= 0:
        return before
    old, new = before.crop(box), after.crop(box)
    if mode == '어둡게':
        new = ImageChops.darker(old, new)
    elif mode == '밝게':
        new = ImageChops.lighter(old, new)
    elif mode in ('색상', '광도'):
        old_y, new_y = old.convert('YCbCr'), new.convert('YCbCr')
        if mode == '색상':
            channels = (old_y.getchannel(0), new_y.getchannel(1), new_y.getchannel(2))
        else:
            channels = (new_y.getchannel(0), old_y.getchannel(1), old_y.getchannel(2))
        new = Image.merge('YCbCr', channels).convert('RGB')
    if opacity < 1:
        new = Image.blend(old, new, opacity)
    result = before.copy()
    result.paste(new, box[:2])
    return result


class RetouchEditor(CropEditor):
    def __init__(self, *args, **kwargs):
        self.heal_source = None
        self.heal_offset = None
        self.heal_sampling = False
        self.fade_state = None
        self.fade_dialog = None
        self.fade_job = None
        self.retouch_points = []
        self.patch_polygon = []
        self.patch_drag = None
        self.patch_offset = (0, 0)
        self.patch_drag_base = (0, 0)
        self.patch_drag_factor = 1.
        self.retouch_busy = False
        self.retouch_applying = False
        self.retouch_job = None
        self.retouch_hover = None
        self.heal_cursor_item = None
        self.heal_source_items = []
        self.heal_marker_position = None
        self.patch_cursor_items = []
        self.patch_preview_worker = None
        self.patch_preview_job = None
        self.patch_preview_item = None
        self.patch_preview_photo = None
        self.patch_preview_request_key = None
        self.patch_preview_display_key = None
        self.retouch_pointer_job = None
        self.retouch_pointer_tag = 'RetouchPointer' + str(id(self))
        self.retouch_guarded_widgets = []
        self.retouch_guard_tag = 'RetouchGuard' + str(id(self))
        super().__init__(*args, **kwargs)
        self.patch_preview_worker = PatchPreviewWorker()
        for sequence in ('<KeyPress>', '<KeyRelease>', '<ButtonPress>', '<ButtonRelease>', '<MouseWheel>', '<Motion>'):
            self.win.bind_class(self.retouch_guard_tag, sequence, lambda event: 'break')
        self.cv.bind('<Alt-ButtonPress-1>', self.set_heal_source)
        self.cv.bindtags((self.retouch_pointer_tag,) + tuple(self.cv.bindtags()))
        self.win.bind_class(self.retouch_pointer_tag, '<Motion>', self.retouch_motion)
        self.win.bind_class(self.retouch_pointer_tag, '<Enter>', self.retouch_motion)
        self.win.bind_class(self.retouch_pointer_tag, '<Leave>', self.retouch_leave)
        for key in ('Alt_L', 'Alt_R'):
            for action in ('KeyPress', 'KeyRelease'):
                self.win.bind_class(self.key_tag, '<'+action+'-'+key+'>', self.heal_alt_key)
        for seq,delta in [('<bracketleft>',-1),('<bracketright>',1)]:
            self.win.bind_class(self.key_tag,seq,self.brush_size_key(delta))
        for key,dx,dy in [('Left',-1,0),('Right',1,0),('Up',0,-1),('Down',0,1)]:
            for prefix,step in [('',1.),('Shift-',10.),('Control-',.1)]:
                self.win.bind_class(self.key_tag,'<'+prefix+key+'>',self.patch_nudge_key(dx*step,dy*step))
        self.win.bind_class(self.key_tag,'<Return>',self.retouch_enter)
        for seq in ('<Control-Shift-F>','<Control-Shift-f>'):
            self.win.bind_class(self.key_tag,seq,self.open_fade)
        self.poll_retouch_pointer()

    def build_retouch_controls(self, body):
        self.heal_size = tk.StringVar(master=self.win, value='50')
        self.heal_feather = tk.StringVar(master=self.win, value='2')
        self.heal_aligned = tk.BooleanVar(master=self.win, value=True)
        self.heal_marker_follow = tk.BooleanVar(master=self.win, value=False)
        heal_card = ttk.Frame(body)
        heal_body = self.section(heal_card, '복구 브러시 설정')
        self.build_tool_size_row(heal_body, '브러시 지름 (원본 px)', self.heal_size, 2, 600)
        self.build_tool_size_row(heal_body, '경계 부드러움 (px)', self.heal_feather, 0, 30)
        ttk.Checkbutton(heal_body, text='복구 브러시 샘플 정렬 유지', variable=self.heal_aligned).pack(anchor='w')
        ttk.Checkbutton(heal_body, text='샘플 + 표시 따라가기', variable=self.heal_marker_follow,
                        command=self.heal_marker_mode_changed).pack(anchor='w')
        ttk.Button(heal_body, text='샘플·패치 선택 취소', command=self.cancel_retouch).pack(fill='x', pady=3)
        ttk.Button(heal_body, text='희미하게 하기 (Ctrl+Shift+F)', command=self.open_fade).pack(fill='x', pady=3)
        try:
            note_height = int(self.win.tk.call('font', 'metrics', 'TkDefaultFont', '-linespace')) * 6 + 8
        except Exception:
            note_height = 116
        heal_note_box = ttk.Frame(heal_body, height=note_height)
        heal_note_box.pack(fill='x', pady=3)
        heal_note_box.pack_propagate(False)
        heal_note = ttk.Label(heal_note_box, wraplength=220, anchor='nw',
            text='Alt+클릭: 샘플 지정 / Alt를 놓고 이동·칠하기\n브러시 크기: [ / ]\n마우스를 놓으면 적용 / Esc: 선택 취소')
        heal_note.pack(fill='both', expand=True)
        patch_card = ttk.Frame(body)
        patch_body = self.section(patch_card, '패치 설정')
        self.build_tool_size_row(patch_body, '경계 부드러움 (px)', self.heal_feather, 0, 30)
        ttk.Button(patch_body, text='패치 적용 (Enter)', command=self.apply_patch_preview).pack(fill='x', pady=3)
        ttk.Button(patch_body, text='샘플·패치 선택 취소', command=self.cancel_retouch).pack(fill='x', pady=3)
        ttk.Button(patch_body, text='희미하게 하기 (Ctrl+Shift+F)', command=self.open_fade).pack(fill='x', pady=3)
        patch_note_box = ttk.Frame(patch_body, height=note_height)
        patch_note_box.pack(fill='x', pady=3)
        patch_note_box.pack_propagate(False)
        patch_note = ttk.Label(patch_note_box, wraplength=220, anchor='nw',
            text='샘플 미리보기는 근사 표시 / 놓으면 복구 적용\n방향키: 1px / Ctrl: 0.1px / Shift: 10px\nEnter: 미세 조정 적용 / Esc: 선택 취소')
        patch_note.pack(fill='both', expand=True)
        self.retouch_notes = {'heal': heal_note, 'patch': patch_note}
        self.retouch_note = heal_note
        if not HAS_RETOUCH:
            for note in self.retouch_notes.values():
                note.config(text='이 빌드에는 OpenCV가 없어 복구·패치를 사용할 수 없습니다. opencv-python 설치 후 다시 빌드해 주세요.')
        return {'heal': heal_card, 'patch': patch_card}

    def brush_size_key(self,direction):
        def handler(event):
            if self.tool.get()!='heal' or self.typing(event):return
            if self.retouch_busy:return 'break'
            value=self.num(self.heal_size,50,2,600)
            step=1 if value<=20 else (5 if value<=100 else (10 if value<=300 else 25))
            value=max(2,min(600,value+direction*step))
            self.heal_size.set(str(value))
            self.draw_retouch()
            self.retouch_message(f'복구 브러시 지름: {value}px')
            return 'break'
        return handler

    def limit_patch_offset(self,offset):
        if not self.patch_polygon:return (0.,0.)
        left=math.floor(min(p[0] for p in self.patch_polygon))
        top=math.floor(min(p[1] for p in self.patch_polygon))
        right=math.ceil(max(p[0] for p in self.patch_polygon))+1
        bottom=math.ceil(max(p[1] for p in self.patch_polygon))+1
        return (max(-left,min(self.im.width-right,round(float(offset[0]),3))),
                max(-top,min(self.im.height-bottom,round(float(offset[1]),3))))

    def update_patch_drag(self,event):
        point=self.image_point(event)
        slow=self.patch_drag_factor
        self.patch_offset=self.limit_patch_offset((self.patch_drag_base[0]+(point[0]-self.patch_drag[0])*slow,
                                                  self.patch_drag_base[1]+(point[1]-self.patch_drag[1])*slow))

    def patch_position_note(self):
        dx,dy=self.patch_offset
        self.retouch_message(f'패치 샘플 이동: X {dx:.1f}px / Y {dy:.1f}px. Enter로 미세 조정을 적용하거나 끌고 놓으면 자동 적용됩니다.')

    def patch_nudge_key(self,dx,dy):
        def handler(event):
            if self.tool.get()!='patch' or self.typing(event):return
            if self.retouch_busy:return 'break'
            if not self.patch_polygon:
                self.retouch_message('먼저 수정할 영역을 둘러 선택해 주세요.')
                return 'break'
            self.patch_offset=self.limit_patch_offset((self.patch_offset[0]+dx,self.patch_offset[1]+dy))
            self.draw_retouch()
            self.patch_position_note()
            return 'break'
        return handler

    def retouch_enter(self,event):
        if self.typing(event):return
        if self.tool.get()=='patch':
            self.apply_patch_preview()
            return 'break'
        if event.widget is self.cv:
            self.apply_crop()
            return 'break'

    def apply_patch_preview(self):
        if self.tool.get()!='patch':
            self.retouch_message('패치 도구를 먼저 선택해 주세요.')
            return
        if not self.retouch_available():return
        if not self.patch_polygon:
            self.retouch_message('먼저 수정할 영역을 둘러 선택해 주세요.')
            return
        offset=tuple(self.patch_offset)
        if math.hypot(*offset)<.001:
            self.retouch_message('샘플 위치를 끌거나 방향키로 이동한 뒤 적용해 주세요.')
            return
        polygon=list(self.patch_polygon)
        feather=self.num(self.heal_feather,2,0,30)
        self.run_retouch(lambda image:patch_selection(image,polygon,offset,feather))

    def retouch_message(self, text):
        note = self.retouch_notes.get(self.tool.get(), self.retouch_note)
        note.config(text=text)
        self.o.status.config(text=text.replace('\n',' '))

    def clear_retouch(self, reset_source=True):
        self.clear_patch_preview()
        self.retouch_points=[]
        self.heal_sampling=False
        self.patch_polygon=[]
        self.patch_drag=None
        self.patch_offset=(0,0)
        self.patch_drag_base=(0,0)
        self.retouch_hover=None
        self.heal_cursor_item=None
        self.heal_source_items=[]
        self.heal_marker_position=None
        self.patch_cursor_items=[]
        if hasattr(self, 'cv') and self.tool.get() in RETOUCH_TOOLS:self.cv.config(cursor='arrow')
        if reset_source:self.heal_source=self.heal_offset=None
        if hasattr(self,'cv'):self.cv.delete('retouch')

    def cancel_retouch(self):
        if self.retouch_busy:
            self.retouch_message('복구 처리 중입니다. 완료 후 다시 시도해 주세요.')
            return
        self.clear_retouch()
        self.refresh_heal_pointer()
        self.retouch_message('샘플과 패치 선택을 취소했습니다.')

    def on_tool(self):
        self.clear_retouch()
        super().on_tool()
        if self.tool.get()=='heal':
            self.refresh_heal_pointer()
            self.retouch_message('Alt+클릭으로 샘플을 지정한 뒤 복구할 곳을 칠하세요.')
        elif self.tool.get()=='patch':
            self.refresh_retouch_pointer()
            self.retouch_message('영역을 둘러 선택하고 좋은 부분으로 끌어 놓으면 자동 적용됩니다.')

    def image_point(self,event):
        x,y=self.to_img(event)
        return (min(self.im.width-1,max(0.,x)),min(self.im.height-1,max(0.,y)))

    def point_is_inside(self,event):
        x=(event.x-self.off[0])/self.scale
        y=(event.y-self.off[1])/self.scale
        return 0<=x<self.im.width and 0<=y<self.im.height

    def retouch_available(self):
        if self.retouch_busy:
            self.retouch_message('복구 처리 중입니다. 잠시 기다려 주세요.')
            return False
        if getattr(self.o,'raw_edit_busy',False):
            self.retouch_message('이미지 처리 중에는 복구할 수 없습니다.')
            return False
        if not HAS_RETOUCH:
            messagebox.showinfo('복구 · 패치','opencv-python 설치 후 다시 빌드해 주세요.',parent=self.win)
            return False
        return True

    def heal_alt_key(self,event):
        if self.closed or getattr(self,'suspended',False) or self.tool.get()!='heal':return
        self.refresh_heal_pointer()
        return 'break'

    def set_heal_source(self,event):
        if self.tool.get()!='heal':return 'break'
        if not self.retouch_available() or not self.point_is_inside(event):return 'break'
        self.cv.focus_set()
        self.start=None
        self.heal_source=self.image_point(event)
        self.heal_marker_position=self.heal_source
        self.heal_sampling=True
        self.retouch_hover=self.to_img(event)
        self.heal_offset=None
        self.retouch_points=[]
        self.retouch_message('샘플을 지정했습니다. Alt를 놓고 마우스를 이동한 뒤 복구할 곳을 클릭하거나 칠하세요.')
        self.draw_retouch()
        return 'break'

    def on_press(self,event):
        if self.retouch_busy:return 'break'
        tool=self.tool.get()
        if tool not in RETOUCH_TOOLS:return super().on_press(event)
        self.cv.focus_set()
        self.start=None
        if not self.retouch_available() or not self.point_is_inside(event):return 'break'
        point=self.image_point(event)
        self.retouch_hover=self.to_img(event)
        if tool=='heal':
            self.heal_sampling=False
            if self.heal_source is None:
                self.retouch_message('먼저 Alt+클릭으로 샘플을 지정해 주세요.')
                return 'break'
            if not self.heal_aligned.get() or self.heal_offset is None:
                self.heal_offset=(self.heal_source[0]-point[0],self.heal_source[1]-point[1])
            self.retouch_points=[point]
        else:
            shifted=[(x+self.patch_offset[0],y+self.patch_offset[1]) for x,y in self.patch_polygon]
            if self.patch_polygon and (inside_polygon(point,self.patch_polygon) or inside_polygon(point,shifted)):
                self.patch_drag=point
                self.patch_drag_base=tuple(self.patch_offset)
                self.patch_drag_factor=.1 if event.state & 0x0004 else 1.
            else:
                self.patch_polygon=[]
                self.patch_offset=(0,0)
                self.retouch_points=[point]
                self.patch_drag=None
        self.draw_retouch()
        return 'break'

    def on_motion(self,event):
        if self.tool.get()=='heal':self.retouch_motion(event)
        if self.scrub is not None:return super().on_motion(event)
        if self.retouch_busy:return 'break'
        if self.tool.get()=='heal' and self.heal_sampling:return 'break'
        if self.tool.get() not in RETOUCH_TOOLS:return super().on_motion(event)
        point=self.image_point(event)
        if self.patch_drag is not None:
            self.update_patch_drag(event)
        elif self.retouch_points:
            last=self.retouch_points[-1]
            if math.hypot(point[0]-last[0],point[1]-last[1])*self.scale>=.25 and len(self.retouch_points)<20000:
                self.retouch_points.append(point)
        self.retouch_hover=self.to_img(event) if self.point_is_inside(event) else None
        self.draw_retouch()
        return 'break'

    def on_release(self,event):
        if self.tool.get()=='heal' and self.heal_sampling:
            self.heal_sampling=False
            self.retouch_points=[]
            self.cv.focus_set()
            self.retouch_hover=self.to_img(event) if self.point_is_inside(event) else None
            self.draw_retouch()
            return 'break'
        if self.tool.get() not in RETOUCH_TOOLS:return super().on_release(event)
        if self.retouch_busy:return 'break'
        self.retouch_hover=self.to_img(event) if self.point_is_inside(event) else None
        point=self.image_point(event)
        if self.tool.get()=='heal' and self.retouch_points:
            points=self.retouch_points+[point]
            self.retouch_points=[]
            diameter=self.num(self.heal_size,50,2,600)
            feather=self.num(self.heal_feather,2,0,30)
            offset=self.heal_offset
            self.run_retouch(lambda image:heal_stroke(image,points,diameter,offset,feather))
        elif self.patch_drag is not None:
            self.update_patch_drag(event)
            self.patch_drag=None
            self.draw_retouch()
            if math.hypot(*self.patch_offset)>=.001:
                self.apply_patch_preview()
        elif self.retouch_points:
            points=self.retouch_points+[point]
            self.retouch_points=[]
            area=abs(sum(points[i-1][0]*p[1]-p[0]*points[i-1][1] for i,p in enumerate(points)))/2
            if len(points)>=3 and area>=8:
                self.patch_polygon=points
                self.retouch_message('선택 안쪽을 좋은 부분으로 끌어 놓으면 자동 적용됩니다. 방향키 미세 조정은 Enter로 적용할 수 있습니다.')
            else:self.retouch_message('면적이 생기도록 영역을 둘러 선택해 주세요.')
            self.draw_retouch()
        return 'break'

    def retouch_motion(self,event):
        if self.tool.get() not in RETOUCH_TOOLS:return
        self.retouch_hover=self.to_img(event) if self.point_is_inside(event) else None
        if self.tool.get()=='heal':
            self.draw_heal_cursor()
            self.draw_heal_source()
        else:self.draw_patch_cursor()

    def retouch_leave(self,_event=None):
        self.retouch_hover=None
        if self.tool.get()=='heal':
            self.draw_heal_cursor()
            self.draw_heal_source()
        elif self.tool.get()=='patch':self.draw_patch_cursor()

    def refresh_heal_pointer(self):
        self.refresh_retouch_pointer()

    def refresh_retouch_pointer(self):
        if self.closed or self.tool.get() not in RETOUCH_TOOLS:return
        try:
            if getattr(self,'suspended',False) or not self.cv.winfo_ismapped():
                self.retouch_hover=None
            else:
                px,py=self.cv.winfo_pointerxy()
                x,y=px-self.cv.winfo_rootx(),py-self.cv.winfo_rooty()
                ix,iy=(x-self.off[0])/self.scale,(y-self.off[1])/self.scale
                inside=(0<=x<self.cv.winfo_width() and 0<=y<self.cv.winfo_height()
                        and 0<=ix<self.im.width and 0<=iy<self.im.height)
                self.retouch_hover=(ix,iy) if inside else None
            if self.tool.get()=='heal':
                self.draw_heal_cursor()
                self.draw_heal_source()
            else:self.draw_patch_cursor()
        except tk.TclError:
            pass

    def poll_retouch_pointer(self):
        self.retouch_pointer_job=None
        if self.closed:return
        self.refresh_retouch_pointer()
        self.poll_patch_preview()
        delay=20 if self.tool.get() in RETOUCH_TOOLS else 100
        self.retouch_pointer_job=self.win.after(delay,self.poll_retouch_pointer)

    def draw_heal_cursor(self):
        if not hasattr(self,'cv') or self.closed:return
        visible=(self.tool.get()=='heal' and self.retouch_hover is not None
                 and not getattr(self,'suspended',False))
        if not visible:
            if self.heal_cursor_item is not None:
                self.cv.delete(self.heal_cursor_item)
                self.heal_cursor_item=None
            if self.tool.get()=='heal' and self.cv.cget('cursor')!='arrow':
                self.cv.config(cursor='arrow')
            return
        x,y=self.to_view(self.retouch_hover)
        radius=max(1,self.num(self.heal_size,50,2,600)*self.scale/2)
        coords=(x-radius,y-radius,x+radius,y+radius)
        if self.heal_cursor_item is None:
            self.heal_cursor_item=self.cv.create_oval(*coords,outline='white',
                                                    tags=('retouch','retouch_cursor'))
        else:
            self.cv.coords(self.heal_cursor_item,*coords)
        self.cv.tag_raise(self.heal_cursor_item)
        if self.cv.cget('cursor')!='none':self.cv.config(cursor='none')

    def heal_marker_mode_changed(self):
        self.heal_marker_position=self.heal_source
        self.draw_retouch()
        if self.heal_marker_follow.get():
            self.retouch_message('샘플 +가 첫 복구 지점에서 정해진 간격으로 브러시를 따라갑니다.')
        else:
            self.retouch_message('샘플 +를 Alt+클릭으로 지정한 위치에 고정합니다.')

    def draw_heal_source(self):
        if self.closed or not hasattr(self,'cv'):return
        if self.tool.get()!='heal' or self.heal_source is None:
            for item in self.heal_source_items:self.cv.delete(item)
            self.heal_source_items=[]
            return
        source=self.heal_source
        if self.heal_marker_follow.get() and self.heal_offset is not None:
            if self.retouch_hover is not None:
                source=(self.retouch_hover[0]+self.heal_offset[0],
                        self.retouch_hover[1]+self.heal_offset[1])
            elif self.heal_marker_position is not None:
                source=self.heal_marker_position
        self.heal_marker_position=source
        x,y=self.to_view(source)
        lines=((x-7,y,x+7,y),(x,y-7,x,y+7))
        if not self.heal_source_items:
            self.heal_source_items=[self.cv.create_line(*coords,fill='#00ffff',width=1,
                tags=('retouch','retouch_source')) for coords in lines]
        else:
            for item,coords in zip(self.heal_source_items,lines):self.cv.coords(item,*coords)
        for item in self.heal_source_items:self.cv.tag_raise(item)

    def draw_patch_cursor(self):
        if self.closed or not hasattr(self,'cv'):return
        visible=(self.tool.get()=='patch' and self.retouch_hover is not None
                 and not getattr(self,'suspended',False))
        if not visible:
            for item in self.patch_cursor_items:self.cv.delete(item)
            self.patch_cursor_items=[]
            if self.tool.get()=='patch' and self.cv.cget('cursor')!='arrow':
                self.cv.config(cursor='arrow')
            return
        x,y=self.to_view(self.retouch_hover)
        lines=((x-6,y,x+6,y),(x,y-6,x,y+6))
        if not self.patch_cursor_items:
            self.patch_cursor_items=[self.cv.create_line(*coords,fill='white',width=1,
                tags=('retouch','patch_cursor')) for coords in lines]
            self.patch_cursor_items.extend(self.cv.create_line(*coords,fill='black',width=1,
                dash=(2,2),tags=('retouch','patch_cursor')) for coords in lines)
        else:
            for item,coords in zip(self.patch_cursor_items,lines+lines):self.cv.coords(item,*coords)
        for item in self.patch_cursor_items:self.cv.tag_raise(item)
        if self.cv.cget('cursor')!='none':self.cv.config(cursor='none')

    def contrast_line(self,coords,base,top,dash):
        self.cv.create_line(*coords,fill=base,width=1,tags='retouch')
        self.cv.create_line(*coords,fill=top,width=1,dash=dash,tags='retouch')

    def open_fade(self,event=None):
        if event is not None and self.typing(event):return
        if self.retouch_busy:
            self.retouch_message('복구 처리가 끝난 뒤 희미하게 할 수 있습니다.')
            return 'break'
        state=self.fade_state
        if state is None or self.im is not state['after']:
            self.retouch_message('희미하게 하기는 복구 브러시나 패치를 적용한 직후에만 사용할 수 있습니다.')
            return 'break'
        if self.fade_dialog is not None:
            try:
                self.fade_dialog.lift();self.fade_dialog.focus_set()
            except tk.TclError:pass
            return 'break'
        win=tk.Toplevel(self.win)
        self.fade_dialog=win
        win.title('희미하게 하기')
        win.transient(self.win)
        win.resizable(False,False)
        self.fade_opacity=tk.DoubleVar(master=win,value=100)
        self.fade_mode=tk.StringVar(master=win,value=FADE_MODES[0])
        body=ttk.Frame(win,padding=12);body.pack(fill='both',expand=True)
        row=ttk.Frame(body);row.pack(fill='x')
        ttk.Label(row,text='불투명도').pack(side='left')
        self.fade_label=ttk.Label(row,text='100%',width=6,anchor='e');self.fade_label.pack(side='right')
        ttk.Scale(body,from_=0,to=100,variable=self.fade_opacity,length=260,
                  command=lambda _value:self.fade_changed()).pack(fill='x',pady=(2,8))
        row=ttk.Frame(body);row.pack(fill='x',pady=(0,10))
        ttk.Label(row,text='모드').pack(side='left')
        combo=ttk.Combobox(row,textvariable=self.fade_mode,values=FADE_MODES,state='readonly',width=10)
        combo.pack(side='right')
        combo.bind('<<ComboboxSelected>>',lambda _event:self.fade_changed())
        row=ttk.Frame(body);row.pack(fill='x')
        ttk.Button(row,text='확인',command=self.accept_fade).pack(side='right')
        ttk.Button(row,text='취소',command=self.cancel_fade).pack(side='right',padx=(0,6))
        win.bind('<Return>',lambda _event:self.accept_fade())
        win.bind('<Escape>',lambda _event:self.cancel_fade())
        win.protocol('WM_DELETE_WINDOW',self.cancel_fade)
        try:
            win.update_idletasks()
            x=self.win.winfo_rootx()+max(20,(self.win.winfo_width()-win.winfo_reqwidth())//2)
            y=self.win.winfo_rooty()+60
            win.geometry(f'+{x}+{y}')
            win.grab_set()
        except tk.TclError:pass
        win.focus_set()
        return 'break'

    def fade_changed(self):
        if self.fade_dialog is None:return
        self.fade_label.config(text=f'{round(self.fade_opacity.get())}%')
        if self.fade_job is None:self.fade_job=self.win.after(16,self.render_fade)

    def render_fade(self):
        self.fade_job=None
        state=self.fade_state
        if self.fade_dialog is None or state is None or self.closed:return
        mode=self.fade_mode.get()
        opacity=max(0.,min(100.,self.fade_opacity.get()))/100.
        self.im=state['after'] if opacity>=.9999 and mode==FADE_MODES[0] else fade_image(state['before'],state['after'],opacity,mode)
        self.redraw()

    def close_fade_dialog(self):
        if self.fade_job is not None:
            self.win.after_cancel(self.fade_job)
            self.fade_job=None
        dialog,self.fade_dialog=self.fade_dialog,None
        if dialog is not None:
            try:
                dialog.grab_release();dialog.destroy()
            except tk.TclError:pass
        if not self.closed:
            try:self.cv.focus_set()
            except tk.TclError:pass

    def accept_fade(self):
        if self.fade_dialog is None:return
        opacity=round(self.fade_opacity.get());mode=self.fade_mode.get()
        if self.fade_job is not None:
            self.win.after_cancel(self.fade_job);self.fade_job=None
        self.render_fade()
        self.fade_state=None
        self.close_fade_dialog()
        self.retouch_message(f'희미하게 하기를 적용했습니다: {mode}, {opacity}%')

    def cancel_fade(self):
        state=self.fade_state
        if self.fade_dialog is None:return
        if state is not None and self.im is not state['after']:
            self.im=state['after'];self.redraw()
        self.close_fade_dialog()

    def patch_preview_ready(self):
        return (not self.closed and not getattr(self,'suspended',False) and self.tool.get()=='patch'
                and len(self.patch_polygon)>=3 and math.hypot(*self.patch_offset)>=.001)

    def patch_preview_signature(self):
        return (id(self.im),id(self.patch_polygon),max(50,self.cv.winfo_width()),
                max(50,self.cv.winfo_height()),self.scale,tuple(self.off),
                tuple(sorted(self.values().items())),self.num(self.heal_feather,2,0,30))

    def clear_patch_preview(self):
        if self.patch_preview_job is not None:
            self.win.after_cancel(self.patch_preview_job)
            self.patch_preview_job=None
        if self.patch_preview_item is not None:
            self.cv.delete(self.patch_preview_item)
            self.patch_preview_item=None
        self.patch_preview_photo=None
        self.patch_preview_request_key=None
        self.patch_preview_display_key=None
        if self.patch_preview_worker is not None:self.patch_preview_worker.invalidate()

    def queue_patch_preview(self):
        if self.patch_preview_worker is None:return
        if not self.patch_preview_ready():
            if (self.patch_preview_request_key is not None or self.patch_preview_job is not None
                    or self.patch_preview_photo is not None):self.clear_patch_preview()
            return
        signature=self.patch_preview_signature()
        if self.patch_preview_display_key is not None and self.patch_preview_display_key!=signature:
            self.cv.itemconfigure(self.patch_preview_item,state='hidden')
        key=(signature,tuple(self.patch_offset))
        if key==self.patch_preview_request_key:return
        if self.patch_preview_job is None:
            self.patch_preview_job=self.win.after(40,self.submit_patch_preview)

    def submit_patch_preview(self):
        self.patch_preview_job=None
        if not self.patch_preview_ready() or self.patch_preview_worker is None:return
        signature=self.patch_preview_signature()
        key=(signature,tuple(self.patch_offset))
        if key==self.patch_preview_request_key:return
        self.patch_preview_request_key=key
        request=dict(image=self.im,points=tuple(self.patch_polygon),offset=tuple(self.patch_offset),
                     viewport=signature[2:4],geometry=(self.scale,*self.off),
                     feather=signature[-1],values=dict(self.values()))
        self.patch_preview_worker.submit(key,request)

    def poll_patch_preview(self):
        worker=self.patch_preview_worker
        if worker is None:return
        if not self.patch_preview_ready():
            if (self.patch_preview_request_key is not None or self.patch_preview_job is not None
                    or self.patch_preview_photo is not None):self.clear_patch_preview()
            return
        while True:
            try:key,result,error=worker.results.get_nowait()
            except queue.Empty:break
            if key[0]!=self.patch_preview_signature():continue
            if error:
                self.retouch_message('패치 미리보기 오류: '+error)
                continue
            if result is None:
                if self.patch_preview_item is not None:self.cv.itemconfigure(self.patch_preview_item,state='hidden')
                continue
            overlay,origin=result
            photo=ImageTk.PhotoImage(overlay)
            if self.patch_preview_item is None:
                self.patch_preview_item=self.cv.create_image(*origin,anchor='nw',image=photo,tags='patch_preview')
            else:
                self.cv.itemconfigure(self.patch_preview_item,image=photo,state='normal')
                self.cv.coords(self.patch_preview_item,*origin)
            self.patch_preview_photo=photo
            self.patch_preview_display_key=key[0]
            if getattr(self,'_view_item',None) is not None:
                self.cv.tag_raise(self.patch_preview_item,self._view_item)
            self.cv.tag_raise('retouch')
        self.queue_patch_preview()

    def draw_retouch(self):
        if not hasattr(self,'cv') or self.closed:return
        self.cv.delete('retouch')
        self.heal_cursor_item=None
        self.heal_source_items=[]
        self.patch_cursor_items=[]
        if self.tool.get() not in RETOUCH_TOOLS and self.cv.cget('cursor')=='none':
            self.cv.config(cursor='xterm' if self.tool.get()=='text' else 'crosshair')
        if self.tool.get()!='patch':
            if (self.patch_preview_request_key is not None or self.patch_preview_job is not None
                    or self.patch_preview_photo is not None):self.clear_patch_preview()
        if self.tool.get() not in RETOUCH_TOOLS:return
        if self.tool.get()=='heal':
            self.draw_heal_cursor()
            self.draw_heal_source()
            if self.retouch_points:
                coords=[v for p in self.retouch_points for v in self.to_view(p)]
                if len(coords)>=4:self.cv.create_line(*coords,fill='#00ffff',width=1,tags='retouch')
        else:
            points=self.patch_polygon or self.retouch_points
            if len(points)>=2:
                coords=[v for p in points for v in self.to_view(p)]
                if self.patch_polygon:coords+=list(self.to_view(points[0]))
                self.contrast_line(coords,'white','black',(4,3) if self.patch_polygon else (4,4))
                if self.patch_drag is not None or math.hypot(*self.patch_offset)>=.001:
                    shifted=[(x+self.patch_offset[0],y+self.patch_offset[1]) for x,y in points]
                    shifted.append(shifted[0])
                    coords=[v for p in shifted for v in self.to_view(p)]
                    self.contrast_line(coords,'black','#00ffff',(4,3))
            self.draw_patch_cursor()
            self.queue_patch_preview()
        self.cv.tag_raise('retouch')

    def redraw(self):
        super().redraw()
        if hasattr(self,'heal_size') and not getattr(self,'suspended',False):self.draw_retouch()

    def poll_render(self):
        previous=getattr(self,'photo',None)
        super().poll_render()
        if not self.closed and not getattr(self,'suspended',False) and self.photo is not previous:
            self.draw_retouch()

    def lock_retouch_controls(self, locked):
        if locked:
            if self.retouch_guarded_widgets:
                return
            interactive = {'TButton', 'TCheckbutton', 'TRadiobutton', 'TCombobox', 'TSpinbox',
                           'TEntry', 'TScale', 'TScrollbar', 'Button', 'Checkbutton', 'Radiobutton',
                           'Entry', 'Spinbox', 'Text', 'Scale', 'Scrollbar'}
            def visit(widget):
                try:
                    if widget.winfo_class() in interactive:
                        tags = widget.bindtags()
                        self.retouch_guarded_widgets.append((widget, tags))
                        widget.bindtags((self.retouch_guard_tag,) + tuple(
                            tag for tag in tags if tag != self.retouch_guard_tag))
                    for child in widget.winfo_children():
                        visit(child)
                except tk.TclError:
                    pass
            visit(self.palette)
            visit(self.surface)
        else:
            for widget, tags in self.retouch_guarded_widgets:
                try:
                    widget.bindtags(tags)
                except tk.TclError:
                    pass
            self.retouch_guarded_widgets = []

    def run_retouch(self, operation):
        if not self.retouch_available():return
        original=self.im
        self.retouch_busy=self.o.raw_edit_busy=True
        self.lock_retouch_controls(True)
        self.retouch_message('복구 처리 중입니다. 완료 후 이미지에 적용합니다.')
        result=queue.Queue(maxsize=1)
        def work():
            try:result.put((operation(original),None))
            except Exception as error:result.put((None,str(error)))
        threading.Thread(target=work,daemon=True).start()
        def poll():
            self.retouch_job=None
            if self.closed:return
            try:image,error=result.get_nowait()
            except queue.Empty:
                self.retouch_job=self.win.after(40,poll)
                return
            self.retouch_busy=self.o.raw_edit_busy=False
            self.lock_retouch_controls(False)
            self.patch_drag=None
            if error:
                self.retouch_message('복구하지 못했습니다: '+error)
                messagebox.showerror('복구 · 패치',error,parent=self.win)
            elif self.im is original:
                self.patch_offset=(0,0)
                self.patch_polygon=[]
                self.retouch_applying=True
                try:self.apply(image)
                finally:self.retouch_applying=False
                self.fade_state=dict(before=original,after=image) if self.im is image else None
                self.retouch_message('복구를 적용했습니다. Ctrl+Z로 실행 취소, Ctrl+Shift+F로 희미하게 할 수 있습니다.')
            else:self.retouch_message('이미지가 변경되어 이전 복구 결과를 적용하지 않았습니다.')
            self.refresh_heal_pointer()
            self.draw_retouch()
        self.retouch_job=self.win.after(40,poll)

    def apply(self,image):
        if self.retouch_busy:return
        if not self.retouch_applying:
            self.fade_state=None
            self.clear_retouch()
        return super().apply(image)

    def replace_source(self,*args,**kwargs):
        self.fade_state=None
        self.clear_retouch()
        return super().replace_source(*args,**kwargs)

    def do_undo(self):
        if self.retouch_busy:return
        self.fade_state=None
        self.clear_retouch()
        return super().do_undo()

    def do_redo(self):
        if self.retouch_busy:return
        self.fade_state=None
        self.clear_retouch()
        return super().do_redo()

    def reset_all(self):
        if self.retouch_busy:return
        self.fade_state=None
        self.clear_retouch()
        return super().reset_all()

    def scrub_start(self,event):
        if self.retouch_busy:return 'break'
        self.retouch_points=[]
        self.patch_drag=None
        return super().scrub_start(event)

    def on_escape(self,event=None):
        if self.retouch_busy:
            self.retouch_message('복구 처리 중입니다. 완료 후 선택을 취소할 수 있습니다.')
            return 'break'
        if self.tool.get() in RETOUCH_TOOLS:
            self.cancel_retouch()
            return 'break'
        return super().on_escape(event)

    def save(self,ask):
        if self.retouch_busy:
            self.retouch_message('복구 처리가 끝난 뒤 저장해 주세요.')
            return False
        return super().save(ask)

    def copy_clip(self):
        if self.retouch_busy:return
        return super().copy_clip()

    def close(self):
        if self.retouch_busy:
            self.retouch_message('복구 처리가 끝난 뒤 편집을 종료해 주세요.')
            return
        return super().close()

    def destroy(self):
        self.close_fade_dialog()
        self.clear_patch_preview()
        if self.patch_preview_worker is not None:
            self.patch_preview_worker.close()
            self.patch_preview_worker=None
        if self.retouch_pointer_job is not None:
            self.win.after_cancel(self.retouch_pointer_job)
            self.retouch_pointer_job=None
        try:
            self.cv.bindtags(tuple(tag for tag in self.cv.bindtags() if tag!=self.retouch_pointer_tag))
            for sequence in self.win.bind_class(self.retouch_pointer_tag):
                self.win.unbind_class(self.retouch_pointer_tag,sequence)
        except tk.TclError:
            pass
        self.lock_retouch_controls(False)
        try:
            for sequence in self.win.bind_class(self.retouch_guard_tag):
                self.win.unbind_class(self.retouch_guard_tag, sequence)
        except tk.TclError:
            pass
        if self.retouch_job is not None:
            self.win.after_cancel(self.retouch_job)
            self.retouch_job=None
        if self.retouch_busy:
            self.o.raw_edit_busy=False
            self.retouch_busy=False
        return super().destroy()
