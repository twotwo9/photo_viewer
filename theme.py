from PIL import Image

EXT = (".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".tif", ".tiff")
RAW_EXT = (
    ".cr2", ".cr3", ".crw", ".nef", ".nrw", ".arw", ".srf", ".sr2", ".raf",
    ".orf", ".rw2", ".raw", ".rwl", ".dng", ".pef", ".srw", ".3fr", ".fff",
    ".iiq", ".erf", ".kdc", ".dcr", ".mef", ".mos", ".mrw", ".x3f",
)
VIDEO_EXT = (
    ".mp4", ".mov", ".avi", ".mkv", ".wmv", ".m4v", ".webm", ".mpg", ".mpeg",
    ".3gp", ".mts", ".m2ts", ".ts", ".flv", ".vob", ".ogv",
)
DUMMY = "__dummy__"

THUMB_MIN, THUMB_MAX, THUMB_DEFAULT = 60, 300, 230
ZOOM_MIN = 0.1
PAN_MARGIN = 0.5
MAX_SCALE = 16.0
KEY_ZOOM_STEP = 1.15
DRAG_ZOOM_SPEED = 0.006

RESAMPLE = Image.Resampling.BILINEAR if hasattr(Image, "Resampling") else Image.BILINEAR

SEL_BUTTON_LABELS = {
    "check_all": "전체 선택",
    "uncheck": "선택 해제",
    "move": "이동",
    "copy": "복사",
    "delete": "삭제",
    "rot_left": "\u27f2 왼쪽 회전",
    "rot_right": "\u27f3 오른쪽 회전",
    "rotsave": "회전 저장",
    "capture": "캡처·편집",
    "fullscreen": "전체화면",
}
SEL_BUTTON_TEXT = dict(SEL_BUTTON_LABELS, rot_left="\u27f2", rot_right="\u27f3")
SEL_ORDER = list(SEL_BUTTON_LABELS)
STATUS_ITEMS = {
    "name": "파일 이름",
    "res": "해상도 (가로x세로)",
    "size": "파일 크기",
    "date": "촬영일 (사진에 기록된 경우)",
    "time": "촬영 시간 (사진에 기록된 경우)",
    "zoom": "확대 비율",
    "rot": "회전 각도 (회전한 경우)",
}

THEMES = {
    "light": {
        "bg": "#f0f0f0", "fg": "#000000", "field": "#ffffff",
        "select_bg": "#3399ff", "select_fg": "#ffffff",
        "preview": "#e6e6e6", "trough": "#e0e0e0", "button": "#e1e1e1",
        "border": "#b5b5b5", "accent": "#0b5cad", "line": "#9a9a9a", "cell_line": "#c4c4c4",
    },
    "dark": {
        "bg": "#1e1e1e", "fg": "#e0e0e0", "field": "#252526",
        "select_bg": "#094771", "select_fg": "#ffffff",
        "preview": "#000000", "trough": "#2b2b2b", "button": "#333333",
        "border": "#3c3c3c", "accent": "#6cb6ff", "line": "#5a5a5a", "cell_line": "#55555a",
    },
}
