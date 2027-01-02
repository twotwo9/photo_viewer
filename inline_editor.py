import os
import tkinter as tk
from tkinter import ttk
from PIL import Image, ImageTk
import image_edit as ie
from photo_editor import EditorWindow, TOOLS, COLORS
from settings_store import save_settings
from theme import THEMES
from dialogs import messagebox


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
        self.suspended = False
        self.return_bar = None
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
        compact_style = ttk.Style(owner.root)
        compact_style.configure('PaletteCompact.TButton', padding=(3, 0), width=0)
        compact_style.configure('PaletteStep.TButton', padding=(1, 0), width=2)
        editor_theme = THEMES[owner.settings['theme']]
        compact_style.configure('EditorTool.TButton', padding=(3, 7), width=0, anchor='center',
                                background=editor_theme['button'], foreground=editor_theme['fg'])
        compact_style.configure('EditorToolSelected.TButton', padding=(3, 7), width=0, anchor='center',
                                background=editor_theme['select_bg'], foreground=editor_theme['select_fg'],
                                relief='sunken')
        compact_style.map('EditorToolSelected.TButton',
                          background=[('disabled', editor_theme['button']), ('active', editor_theme['select_bg'])],
                          foreground=[('disabled', editor_theme['fg']), ('active', editor_theme['select_fg'])])
        compact_style.configure('EditorToolHeading.TLabel', foreground=editor_theme['accent'], font='TkHeadingFont')
        self.palette_sections = []
        self.wheel_tag = 'PaletteWheel' + str(id(self))
        self.wheel_remainder = 0.
        self.tool = tk.StringVar(master=self.win, value='')
        self.width_var = tk.StringVar(master=self.win, value=str(max(2, round(max(im.size) / 250))))
        self.text_var = tk.StringVar(master=self.win, value=str(max(16, round(im.height / 22))))
        self.block_var = tk.StringVar(master=self.win, value=str(max(8, round(max(im.size) / 80))))
        scroll = tk.Canvas(self.palette, highlightthickness=0, bg=owner.preview.cget('background'))
        self.palette_scroll = scroll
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
        palette_body = body
        self.build_adjustments(self.section(palette_body, '사진 보정'))
        tools_body = self.section(palette_body, '편집 도구')
        tool_grid = ttk.Frame(tools_body)
        tool_grid.pack(fill='x', pady=(2, 6))
        for column in range(3):
            tool_grid.grid_columnconfigure(column, weight=1, uniform='editor_tools')
        self.tool_buttons = {}
        tool_items = [('', '사용안함'), ('patch', '패치'), ('heal', '복구 브러시')] + TOOLS[:1] + TOOLS[1:]
        self.tool_labels = dict(tool_items)
        for index, (key, label) in enumerate(tool_items):
            button = ttk.Button(tool_grid, text=label, width=0, style='EditorTool.TButton',
                                command=lambda k=key: self.select_tool_button(k))
            button.grid(row=index//3, column=index%3, sticky='nsew', padx=2, pady=2)
            self.tool_buttons[key] = button
        detail_slot = ttk.Frame(tools_body)
        detail_slot.pack(fill='x', pady=(2, 6))
        ttk.Separator(detail_slot).pack(fill='x', pady=(2, 8))
        self.tool_detail_heading = ttk.Label(detail_slot, style='EditorToolHeading.TLabel')
        self.tool_detail_heading.pack(fill='x', padx=2, pady=(0, 5))
        self.tool_options_host = ttk.Frame(detail_slot, padding=(6, 4), relief='solid', borderwidth=1)
        self.tool_options_host.pack(fill='x')
        self.tool_option_frames = {}
        self.color_boxes = []
        crop_card = ttk.Frame(self.tool_options_host)
        crop_body = self.build_crop_controls(crop_card)
        if crop_body is None: crop_body = crop_card
        self.btn_crop = ttk.Button(crop_body, text='자르기 적용 (Enter)', width=0,
                                   style='PaletteCompact.TButton', command=self.apply_crop)
        self.btn_crop.pack(fill='x', pady=(6, 2))
        self.tool_option_frames['crop'] = crop_card
        self.tool_option_frames.update(self.build_retouch_controls(self.tool_options_host) or {})
        text_card = ttk.Frame(self.tool_options_host)
        body = self.section(text_card, '글자 입력')
        self.text_input = tk.Text(body, height=3, width=12, wrap='word',
                                  background=compact_style.lookup('TButton', 'background'),
                                  foreground=compact_style.lookup('TButton', 'foreground'),
                                  insertbackground=compact_style.lookup('TButton', 'foreground'),
                                  selectbackground=compact_style.lookup('TButton', 'background', ('active',)),
                                  selectforeground=compact_style.lookup('TButton', 'foreground', ('active',)))
        ttk.Label(body, text='넣을 글자 (입력 후 이미지 클릭)').pack(anchor='w', pady=(6, 2))
        self.text_input.pack(fill='x')
        self.build_tool_size_row(body, '글자 크기', self.text_var, 8, 600)
        self.build_tool_colors(body)
        self.tool_option_frames['text'] = text_card
        draw_card = ttk.Frame(self.tool_options_host)
        body = self.section(draw_card, '색상 · 도구 크기')
        self.build_tool_colors(body)
        self.build_tool_size_row(body, '굵기', self.width_var, 1, 200)
        for key in ('pen', 'rect', 'oval', 'arrow'):
            self.tool_option_frames[key] = draw_card
        mosaic_card = ttk.Frame(self.tool_options_host)
        body = self.section(mosaic_card, '모자이크 설정')
        self.build_tool_size_row(body, '모자이크 크기', self.block_var, 3, 300)
        self.tool_option_frames['mosaic'] = mosaic_card
        self.tool_options_trace = self.tool.trace_add('write', lambda *_: self.sync_tool_options())
        self.sync_tool_options()
        body = self.section(tools_body, '편집 기록 · 이미지 조절')
        self.btn_undo = ttk.Button(body, text='실행 취소 (Ctrl+Z)', width=0, style='PaletteCompact.TButton', command=self.do_undo)
        self.btn_undo.pack(anchor='w', pady=1)
        self.btn_redo = ttk.Button(body, text='다시 실행 (Ctrl+Y)', width=0, style='PaletteCompact.TButton', command=self.do_redo)
        self.btn_redo.pack(anchor='w', pady=1)
        for label, fn in [('왼쪽 회전', lambda: self.apply(ie.rotate(self.im, False))), ('오른쪽 회전', lambda: self.apply(ie.rotate(self.im))), ('좌우 뒤집기', lambda: self.apply(ie.flip_h(self.im))), ('상하 뒤집기', lambda: self.apply(ie.flip_v(self.im))), ('밝게', lambda: self.apply(ie.adjust(self.im, 1.1))), ('어둡게', lambda: self.apply(ie.adjust(self.im, .9))), ('대비 +', lambda: self.apply(ie.adjust(self.im, 1, 1.15))), ('대비 -', lambda: self.apply(ie.adjust(self.im, 1, .87))), ('처음 캡처 상태로', self.reset_all)]:
            ttk.Button(body, text=label, width=0, style='PaletteCompact.TButton', command=fn).pack(anchor='w', pady=1)
        footer = ttk.Frame(self.surface, padding=5)
        footer.pack(side='bottom', fill='x')
        file_group = ttk.Frame(footer)
        file_group.pack(side='left')
        ttk.Button(file_group, text='불러오기', width=0, command=owner.choose_edit_file).pack(side='left', padx=2, pady=2)
        ttk.Separator(footer, orient='vertical').pack(side='left', fill='y', padx=8)
        zoom_group = ttk.Frame(footer, padding=(3, 0))
        zoom_group.pack(side='left', padx=(0, 8))
        for label, fn in [('축소', lambda: self.zoom_at(1 / 1.2)),
                          ('확대', lambda: self.zoom_at(1.2)), ('화면에 맞춤', self.fit_view)]:
            ttk.Button(zoom_group, text=label, width=0, command=fn).pack(side='left', padx=2, pady=2)
        ttk.Separator(footer, orient='vertical').pack(side='left', fill='y', padx=(0, 8))
        save_group = ttk.Frame(footer)
        save_group.pack(side='left')
        for label, fn in [('저장', lambda: self.save(False)), ('다른 이름으로 저장', lambda: self.save(True)),
                          ('클립보드 복사', self.copy_clip), ('저장 파일 확인', self.show_saved_file)]:
            ttk.Button(save_group, text=label, width=0, command=fn).pack(side='left', padx=2, pady=2)
        ttk.Button(footer, text='편집 종료', width=0, command=self.close).pack(side='right', padx=2, pady=2)
        self.info = ttk.Label(footer, wraplength=0, anchor='e')
        self.info.pack(side='right', padx=(12, 20), pady=2)
        self.cv = tk.Canvas(self.surface, bg='#292929', highlightthickness=0, cursor='arrow', takefocus=True)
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
        for sequence in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
            self.win.bind_class(self.wheel_tag, sequence, self.palette_wheel)
        def add_wheel(widget):
            widget.bindtags((self.wheel_tag,) + widget.bindtags())
            for child in widget.winfo_children(): add_wheel(child)
        add_wheel(self.palette)
        self.cv.focus_set()
        self.redraw()

    def show_saved_file(self):
        if getattr(self, 'raw_loading', False) or getattr(self.o, 'raw_edit_busy', False):
            messagebox.showinfo('저장 파일 확인', '이미지를 처리하는 중입니다. 완료 후 다시 시도해 주세요.', parent=self.win)
            return
        if not self.saved_path:
            messagebox.showinfo('저장 파일 확인', '먼저 저장 또는 다른 이름으로 저장을 해 주세요.', parent=self.win)
            return
        path = os.path.abspath(self.saved_path)
        if not os.path.isfile(path):
            messagebox.showerror('저장 파일 확인', '저장된 파일을 찾을 수 없습니다.\n' + path, parent=self.win)
            return
        owner = self.o
        folder = os.path.dirname(path)
        if not owner.reveal(folder):
            messagebox.showerror('저장 파일 확인', '저장 폴더를 프로그램의 폴더 트리에서 찾을 수 없습니다.\n' + folder,
                                 parent=self.win)
            return
        self.suspended = True
        self.palette.place_forget()
        self.surface.place_forget()
        for widget, tags in self.blocked:
            try: widget.bindtags(tags)
            except tk.TclError: pass
        self.win.title(self.saved_title)
        self.return_bar = ttk.Frame(owner.preview, padding=8, relief='raised', borderwidth=2)
        ttk.Label(self.return_bar, text='편집 작업 보관 중').pack(side='left', padx=(0, 8))
        ttk.Button(self.return_bar, text='편집으로 돌아가기', command=self.resume_editor).pack(side='left')
        self.return_bar.place(x=8, rely=1.0, y=-8, anchor='sw')
        self.return_bar.lift()
        def navigate():
            if self.closed or not self.suspended:
                return
            if not os.path.isfile(path):
                self.resume_editor()
                messagebox.showerror('저장 파일 확인', '저장된 파일을 찾을 수 없습니다.\n' + path, parent=owner.root)
                return
            try:
                owner.type_filter = 'all'
                owner.open_in_folder(path)
                owner.canvas.focus_set()
                if self.return_bar is not None: self.return_bar.lift()
            except Exception as error:
                self.resume_editor()
                messagebox.showerror('저장 파일 확인', str(error), parent=owner.root)
        owner.root.after_idle(navigate)

    def resume_editor(self):
        if self.closed or not self.suspended:
            return
        self.suspended = False
        if self.return_bar is not None:
            self.return_bar.destroy()
            self.return_bar = None
        self.blocked = []
        def block(widget):
            if widget in (self.palette, self.surface): return
            self.blocked.append((widget, widget.bindtags()))
            widget.bindtags((self.block_tag,) + widget.bindtags())
            for child in widget.winfo_children(): block(child)
        block(self.o.root)
        self.palette.place(x=0, y=0, relwidth=1, relheight=1)
        self.palette.lift()
        self.layout_editor()
        self.set_title()
        self.cv.focus_set()
        self.redraw()
        self.o.status.config(text='보관한 편집 작업으로 돌아왔습니다.')


    def replace_source(self, image, default_path, caption):
        self.clear_adjust()
        for name in ('zoom_job', 'pan_job'):
            job = getattr(self, name, None)
            if job is not None:
                self.win.after_cancel(job)
                setattr(self, name, None)
        self.pending_zoom = self.pending_pan = None
        self.scrub = self.pan_start = self.crop_drag = self.start = None
        self.im = ie.to_rgb(image)
        self.orig = self.saved_im = self.im
        self.undo.clear()
        self.redo.clear()
        self.sel = None
        self.default_path, self.caption = default_path, caption
        self.saved_path = None
        self.view_zoom, self.pan = 1., (0., 0.)
        self.last_size = self.double_restore = None
        self.last_preview_values = None
        self._region_key = self._region_image = None
        self.tool.set('')
        self.cv.delete('ov')
        self.cv.delete('sel')
        self.cv.config(cursor='arrow')
        self.pixel_w.set('')
        self.pixel_h.set('')
        self.crop_ratio_var.set('원본 비율')
        self.redraw()

    def select_tool_button(self, key):
        if getattr(self, 'retouch_busy', False) or getattr(self, 'raw_loading', False) or getattr(self.o, 'raw_edit_busy', False):
            return
        if self.tool.get() == key:
            self.sync_tool_options()
            return
        self.tool.set(key)
        self.on_tool()

    def sync_tool_options(self):
        selected_key = self.tool.get()
        for key, button in getattr(self, 'tool_buttons', {}).items():
            button.config(style='EditorToolSelected.TButton' if key == selected_key else 'EditorTool.TButton')
        frames = getattr(self, 'tool_option_frames', {})
        for frame in dict.fromkeys(frames.values()):
            frame.pack_forget()
        selected = frames.get(selected_key)
        if selected is not None:
            self.tool_options_host.pack(fill='x')
            selected.pack(fill='x')
            title = self.tool_labels.get(selected_key, selected_key)
            self.tool_detail_heading.config(text=title + ' · 세부 옵션')
        else:
            self.tool_options_host.pack_forget()
            self.tool_detail_heading.config(text='사용안함')

    def build_tool_size_row(self, body, text, variable, low, high):
        row = ttk.Frame(body, padding=(0, 4))
        row.pack(fill='x', pady=2)
        row.grid_columnconfigure(0, weight=1)
        ttk.Label(row, text=text).grid(row=0, column=0, sticky='w', padx=(0, 6))
        ttk.Spinbox(row, textvariable=variable, from_=low, to=high, width=7, justify='right').grid(
            row=0, column=1, sticky='e')

    def build_tool_colors(self, body):
        ttk.Label(body, text='색상').pack(anchor='w', pady=(8, 2))
        row = ttk.Frame(body)
        row.pack(fill='x', pady=(2, 6))
        for column in range(4):
            row.grid_columnconfigure(column, weight=1, uniform='editor_colors')
        for i, color in enumerate(COLORS):
            tk.Button(row, bg=color, activebackground=color, width=2, height=1,
                      command=lambda c=color: self.set_color(c)).grid(
                row=i//4, column=i%4, sticky='ew', padx=3, pady=3)
        color_box = tk.Label(body, text='현재 색', bg=self.color, fg='white', pady=4)
        color_box.pack(fill='x', pady=(0, 4))
        self.color_boxes.append(color_box)
        self.color_box = color_box
        ttk.Button(body, text='색 선택', command=self.pick_color).pack(fill='x', pady=(0, 4))

    def set_color(self, color):
        self.color = color
        for box in getattr(self, 'color_boxes', []):
            box.config(bg=color)

    def section(self, parent, title):
        options_host = getattr(self, 'tool_options_host', None)
        ancestor = parent
        while options_host is not None and ancestor is not None:
            if ancestor is options_host:
                content = ttk.Frame(parent, padding=(2, 4))
                content.pack(fill='x')
                return content
            ancestor = getattr(ancestor, 'master', None)
        box = ttk.Frame(parent)
        box.pack(fill='x', pady=3)
        states = self.o.settings.get('editor_sections_open', {})
        aliases = {'복구 브러시 설정': '복구 · 패치 설정', '패치 설정': '복구 · 패치 설정',
                   '모자이크 설정': '색상 · 도구 크기'}
        initial = states.get(title, states.get(aliases.get(title), True)) if isinstance(states, dict) else True
        opened = tk.BooleanVar(master=self.win, value=initial)
        header = ttk.Button(box, text=('▼ ' if opened.get() else '▶ ') + title, takefocus=False)
        header.pack(fill='x')
        content = ttk.Frame(box, padding=(4, 4))
        if opened.get(): content.pack(fill='x')
        def toggle():
            opened.set(not opened.get())
            if opened.get(): content.pack(fill='x')
            else: content.pack_forget()
            header.config(text=('▼ ' if opened.get() else '▶ ') + title)
            states = self.o.settings.setdefault('editor_sections_open', {})
            if not isinstance(states, dict):
                states = {}
                self.o.settings['editor_sections_open'] = states
            states[title] = bool(opened.get())
            save_settings(self.o.settings)
        header.config(command=toggle)
        self.palette_sections.append((opened, content))
        return content

    def palette_wheel(self, event):
        number = getattr(event, 'num', None)
        if number in (4, 5):
            steps = -3 if number == 4 else 3
        else:
            self.wheel_remainder += -getattr(event, 'delta', 0) / 120. * 3
            steps = int(self.wheel_remainder)
            self.wheel_remainder -= steps
        if steps:
            self.palette_scroll.yview_scroll(steps, 'units')
        return 'break'

    def zoom_at(self, ratio):
        pass

    def fit_view(self):
        self.redraw()

    def build_retouch_controls(self, body):
        pass

    def build_crop_controls(self, body):
        pass

    def build_adjustments(self, body):
        pass

    def layout_editor(self, _event=None):
        if self.closed or self.suspended:
            return
        x = self.o.pane_mid.winfo_x()
        self.surface.place_configure(x=x, width=-x, relwidth=1, relheight=1)
        self.surface.lift()

    def alive(self):
        return not self.closed

    def set_title(self):
        if self.suspended: return
        self.win.title('knode viewer - 캡처 편집' + (' *' if self.dirty else ''))

    def on_tool(self):
        self.start = None
        self.pts = []
        super().on_tool()
        if not self.tool.get():
            self.cv.config(cursor='arrow')

    def on_press(self, e):
        self.cv.focus_set()
        if not self.tool.get():
            self.start = None
            self.pts = []
            return 'break'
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
        if getattr(self, 'tool_options_trace', None):
            self.tool.trace_remove('write', self.tool_options_trace)
            self.tool_options_trace = None
        if self.return_bar is not None:
            self.return_bar.destroy()
            self.return_bar = None
        if self.redraw_job:
            self.win.after_cancel(self.redraw_job)
        for widget, bid in self.layout_bindings:
            if bid:
                widget.unbind('<Configure>', bid)
        self.palette.destroy(); self.surface.destroy()
        for w, tags in self.blocked:
            try: w.bindtags(tags)
            except tk.TclError: pass
        for tag in (self.block_tag, self.key_tag, self.wheel_tag):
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
