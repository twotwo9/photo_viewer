import sys

IS_EXE = bool(getattr(sys, "frozen", False))

_VLC = "VLC 프로그램(exe와 같은 64/32비트)을 설치하세요. videolan.org"

_HINTS = {
    "raw_skipped": (
        "RAW {n}개는 pip install rawpy 후 표시됩니다",
        "RAW {n}개는 이 버전에 RAW 기능이 포함되지 않아 표시되지 않습니다",
    ),
    "video_skipped": (
        "동영상 {n}개는 VLC와 python-vlc 설치 후 표시됩니다",
        "동영상 {n}개는 VLC를 설치하면 표시됩니다 (설정 창 → RAW·동영상 탭 참고)",
    ),
    "video_thumb": (
        "동영상 썸네일은 pip install opencv-python 후 표시됩니다",
        "이 버전에는 동영상 썸네일 기능이 포함되지 않았습니다",
    ),
    "set_raw": (
        "RAW 지원 안 됨: pip install rawpy 필요",
        "RAW 지원 안 됨: 이 버전에는 RAW 기능이 포함되지 않았습니다",
    ),
    "set_vlc": (
        "동영상 재생 안 됨: VLC 설치 + pip install python-vlc",
        "동영상 재생 안 됨: " + _VLC,
    ),
    "play_vlc": (
        "동영상 재생에는 VLC와 python-vlc가 필요합니다",
        "동영상 재생에는 VLC 설치가 필요합니다. " + _VLC,
    ),
    "trash_file": (
        "(휴지통을 쓰려면 pip install send2trash)",
        "(이 버전에는 휴지통 기능이 포함되지 않았습니다)",
    ),
    "trash_folder": (
        "(pip install send2trash)",
        "(이 버전에는 휴지통 기능이 포함되지 않았습니다)",
    ),
}


def hint(key, **kw):
    dev, exe = _HINTS[key]
    return (exe if IS_EXE else dev).format(**kw)
