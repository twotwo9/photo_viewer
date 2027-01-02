import tkinter as tk
from tkinter import ttk
from PIL import Image, ImageTk
import image_edit as ie
from photo_editor import EditorWindow, TOOLS, COLORS


class InlineEditor(EditorWindow):
    """기존 위젯을 파괴하지 않고 같은 영역을 잠시 빌려 쓰는 편집 UI."""
    def __init__(self, owner, im, default_path, caption):
        self.o = owner
        self.im = ie.to_rgb(im)
        self.orig = self.im
        self.saved_im = None
        self.undo, self.redo = [], []
        self.default_path, self.caption = default_path, caption
        self.saved_path = None
        self.color = '#ff0000'
        self.sel = self.start = self.photo = self.redraw_job = None
        self.pts = []
        self.scale, self.off = 1.0, (0, 0)
        self.closed = False
        self.win = owner.root
        self.saved_title = owner.root.title()
        self.was_video = owner.video_mode
        self.old_focus = owner.root.focus_get()
        self.thumb_top = owner.canvas.yview()[0]
        self.blocked = []
        self.block_tag = 'CaptureBlocked' + str(id(self))
        self.key_tag = 'CaptureKeys' + str(id(self))
        for seq in ('<KeyPress>', '<KeyRelease>', '<ButtonPress>', '<ButtonRelease>', '<MouseWheel>', '<Motion>'):
            owner.root.bind_class(self.block_tag, seq, lambda e: 'break')
        def block(w):
            self.blocked.append((w, w.bindtags()))
            w.bindtags((self.block_tag,) + w.bindtags())
            for c in w.winfo_children():
                block(c)
        block(owner.root)
        self.palette = ttk.Frame(owner.pane_left)
        self.palette.place(x=0, y=0, relwidth=1, relheight=1)
        self.palette.lift()
        self.surface = ttk.Frame(owner.pw)
        self.surface.place(x=owner.pane_mid.winfo_x(), y=0,
                           relwidth=1, width=-owner.pane_mid.winfo_x(), relheight=1)
        self.surface.lift()
        self.layout_bindings = []
        for widget in (owner.pw, owner.pane_mid):
            bid = widget.bind('<Configure>', self.layout_editor, add='+')
            self.layout_bindings.append((widget, bid))
        self.tool = tk.StringVar(master=self.win, value='pen')
        self.width_var = tk.StringVar(master=self.win, value=str(max(2, round(max(im.size) / 250))))
        self.text_var = tk.StringVar(master=self.win, value=str(max(16, round(im.height / 22))))
        self.block_var = tk.StringVar(master=self.win, value=str(max(8, round(max(im.size) / 80))))
        scroll = tk.Canvas(self.palette, highlightthickness=0, bg=owner.preview.cget('background'))
        sb = ttk.Scrollbar(self.palette, orient='vertical', command=scroll.yview)
        scroll.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        scroll.pack(fill='both', expand=True)
        body = ttk.Frame(scroll, padding=8)
        item = scroll.create_window(0, 0, window=body, anchor='nw')
        body.bind('<Configure>', lambda e: scroll.configure(scrollregion=scroll.bbox('all')))
        scroll.bind('<Configure>', lambda e: scroll.itemconfigure(item, width=e.width))
        ttk.Label(body, text='캡처 편집 도구').pack(anchor='w', pady=(0, 6))
        ttk.Label(body, text='검색·탐색기와 썸네일은 그대로 보관 중입니다.\n편집 종료 후 원래 화면으로 돌아갑니다.', wraplength=230).pack(anchor='w', pady=(0, 8))
        self.build_adjustments(body)
        for key, label in TOOLS:
            ttk.Radiobutton(body, text=label, variable=self.tool, value=key,
                            command=self.on_tool).pack(fill='x', pady=1)
        self.text_input = tk.Text(body, height=3, width=12, wrap='word')
        ttk.Label(body, text='넣을 글자 (입력 후 이미지 클릭)').pack(anchor='w', pady=(6, 2))
        self.text_input.pack(fill='x')
        row = ttk.Frame(body)
        row.pack(fill='x', pady=6)
        for i, c in enumerate(COLORS):
            tk.Button(row, bg=c, width=2, command=lambda cc=c: self.set_color(cc)).grid(row=i//4, column=i%4, padx=2, pady=2)
        self.color_box = tk.Label(body, text='현재 색', bg=self.color, fg='white')
        self.color_box.pack(fill='x')
        ttk.Button(body, text='색 선택', command=self.pick_color).pack(fill='x')
        for text, var, low, high in [('굵기', self.width_var, 1, 200), ('글자 크기', self.text_var, 8, 600), ('모자이크 크기', self.block_var, 3, 300)]:
            r = ttk.Frame(body); r.pack(fill='x', pady=3)
            ttk.Label(r, text=text).pack(side='left')
            ttk.Spinbox(r, textvariable=var, from_=low, to=high, width=6).pack(side='right')
        self.btn_crop = ttk.Button(body, text='자르기 적용 (Enter)', command=self.apply_crop)
        self.btn_crop.pack(fill='x', pady=5)
        self.btn_undo = ttk.Button(body, text='실행 취소 (Ctrl+Z)', command=self.do_undo)
        self.btn_undo.pack(fill='x')
        self.btn_redo = ttk.Button(body, text='다시 실행 (Ctrl+Y)', command=self.do_redo)
        self.btn_redo.pack(fill='x')
        for label, fn in [('왼쪽 회전', lambda: self.apply(ie.rotate(self.im, False))), ('오른쪽 회전', lambda: self.apply(ie.rotate(self.im))), ('좌우 뒤집기', lambda: self.apply(ie.flip_h(self.im))), ('상하 뒤집기', lambda: self.apply(ie.flip_v(self.im))), ('밝게', lambda: self.apply(ie.adjust(self.im, 1.1))), ('어둡게', lambda: self.apply(ie.adjust(self.im, .9))), ('대비 +', lambda: self.apply(ie.adjust(self.im, 1, 1.15))), ('대비 -', lambda: self.apply(ie.adjust(self.im, 1, .87))), ('처음 캡처 상태로', self.reset_all)]:
            ttk.Button(body, text=label, command=fn).pack(fill='x', pady=1)
        footer = ttk.Frame(self.surface, padding=5)
        footer.pack(side='bottom', fill='x')
        actions = [('축소', lambda: self.zoom_at(1 / 1.2)),
                   ('확대', lambda: self.zoom_at(1.2)),
                   ('화면에 맞춤', self.fit_view),
                   ('저장', lambda: self.save(False)),
                   ('클립보드 복사', self.copy_clip),
                   ('다른 이름으로 저장', lambda: self.save(True)),
                   ('편집 종료', self.close)]
        for label, fn in actions:
            ttk.Button(footer, text=label, width=0, command=fn).pack(side='left', padx=2, pady=2)
        self.info = ttk.Label(self.surface, wraplength=400)
        self.info.pack(side='bottom', fill='x', padx=6)
        self.cv = tk.Canvas(self.surface, bg='#292929', highlightthickness=0, cursor='crosshair', takefocus=True)
        self.cv.pack(fill='both', expand=True)
        self.cv.bind('<Configure>', lambda e: self.schedule_redraw())
        self.cv.bind('<ButtonPress-1>', self.on_press)
        self.cv.bind('<B1-Motion>', self.on_motion)
        self.cv.bind('<ButtonRelease-1>', self.on_release)
        def shortcut(fn):
            def run(e):
                fn(); return 'break'
            return run
        for seq, fn in [('<Control-s>', lambda: self.save(False)), ('<Control-S>', lambda: self.save(True)), ('<Escape>', self.on_escape), ('<F9>', self.close)]:
            owner.root.bind_class(self.key_tag, seq, shortcut(fn))
        def ret(e):
            if e.widget is self.cv:
                self.apply_crop(); return 'break'
        owner.root.bind_class(self.key_tag, '<Return>', ret)
        for seq, fn in [('<Control-z>', self.do_undo), ('<Control-y>', self.do_redo), ('<Control-c>', self.copy_clip)]:
            self.cv.bind(seq, shortcut(fn))
        def isolate(w):
            tags = tuple(t for t in w.bindtags() if t != str(owner.root))
            w.bindtags((self.key_tag,) + tags)
            for c in w.winfo_children(): isolate(c)
        isolate(self.palette); isolate(self.surface)
        self.cv.focus_set()
        self.redraw()

    def zoom_at(self, ratio):
        pass

    def fit_view(self):
        self.redraw()

    def build_adjustments(self, body):
        pass

    def layout_editor(self, _event=None):
        if self.closed:
            return
        x = self.o.pane_mid.winfo_x()
        self.surface.place_configure(x=x, width=-x, relwidth=1, relheight=1)
        self.surface.lift()

    def alive(self):
        return not self.closed

    def set_title(self):
        self.win.title('knode viewer - 캡처 편집' + (' *' if self.dirty else ''))

    def on_press(self, e):
        self.cv.focus_set()
        if self.tool.get() == 'text':
            text = self.text_input.get('1.0', 'end-1c')
            if text:
                self.apply(ie.draw_text(self.im, self.to_img(e), text, self.rgb(), self.num(self.text_var, 24, 8, 600)))
            else:
                self.status_note('팔레트에 글자를 입력한 뒤 이미지를 클릭하세요.')
            return
        super().on_press(e)

    def destroy(self):
        if self.closed: return
        self.closed = True
        if self.redraw_job:
            self.win.after_cancel(self.redraw_job)
        for widget, bid in self.layout_bindings:
            if bid:
                widget.unbind('<Configure>', bid)
        self.palette.destroy(); self.surface.destroy()
        for w, tags in self.blocked:
            try: w.bindtags(tags)
            except tk.TclError: pass
        for tag in (self.block_tag, self.key_tag):
            for seq in self.win.bind_class(tag):
                self.win.unbind_class(tag, seq)
        if self in self.o.editors: self.o.editors.remove(self)
        self.win.title(self.saved_title)
        self.o.inline_editor = None
        self.win.after_idle(lambda: self.o.canvas.yview_moveto(self.thumb_top))
        if self.old_focus:
            try: self.old_focus.focus_set()
            except tk.TclError: pass
        self.o.status.config(text='편집을 종료했습니다. 기존 보기 위치를 유지합니다.')
