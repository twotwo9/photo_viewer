import os
import re
import sys
import json
import fnmatch

from theme import EXT, RAW_EXT, VIDEO_EXT
from settings_store import INDEX_FILE

SKIP_ANY = {
    "appdata", "node_modules", "$recycle.bin", "system volume information",
    "application data", "local settings", "windowsapps", "$windows.~bt", "$windows.~ws",
}
SKIP_TOP = {
    "windows", "program files", "program files (x86)", "programdata", "recovery",
    "proc", "sys", "dev", "run", "snap", "usr", "lib", "lib64", "bin", "sbin", "etc",
    "var", "boot", "opt",
}
MAX_DEPTH = 40


def search_exts(has_raw, has_video):
    return tuple(EXT) + (tuple(RAW_EXT) if has_raw else ()) + (tuple(VIDEO_EXT) if has_video else ())


def search_roots():
    home = os.path.expanduser("~")
    roots = []
    if sys.platform.startswith("win"):
        try:
            import ctypes
            k32 = ctypes.windll.kernel32
            for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
                d = c + ":\\"
                if k32.GetDriveTypeW(d) == 3 and os.path.exists(d):
                    roots.append(d)
        except Exception:
            pass
    roots.append(home)
    norm = [os.path.normcase(os.path.abspath(r)).rstrip("\\/") + os.sep for r in roots]
    keep = []
    for i, r in enumerate(roots):
        inner = any(j != i and norm[i].startswith(norm[j]) and (norm[i] != norm[j] or j < i)
                    for j in range(len(roots)))
        if not inner:
            keep.append(r)
    return keep


def scan_roots(roots, exts, out, stop=None, progress=None):
    """roots 아래의 사진·동영상 파일을 out 리스트에 (소문자 이름, 경로)로 추가"""
    counter = 0
    for root in roots:
        stack = [(root, 0, True)]
        while stack:
            path, depth, top = stack.pop()
            if stop is not None and stop.is_set():
                return
            try:
                it = os.scandir(path)
            except OSError:
                continue
            with it:
                for ent in it:
                    try:
                        name = ent.name
                        low = name.lower()
                        if ent.is_dir(follow_symlinks=False):
                            if (low.startswith(".") or low in SKIP_ANY or (top and low in SKIP_TOP)
                                    or depth >= MAX_DEPTH):
                                continue
                            stack.append((ent.path, depth + 1, False))
                        elif low.endswith(exts):
                            out.append((low, ent.path))
                            counter += 1
                            if progress and counter % 3000 == 0:
                                progress(counter)
                    except OSError:
                        continue


def save_index(items):
    try:
        tmp = INDEX_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"v": 1, "paths": [p for _, p in items]}, f, ensure_ascii=False)
        os.replace(tmp, INDEX_FILE)
    except Exception:
        pass


def load_index(exts):
    try:
        with open(INDEX_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        out = []
        for p in data.get("paths", []):
            if isinstance(p, str):
                n = os.path.basename(p).lower()
                if n.endswith(exts):
                    out.append((n, p))
        return out
    except Exception:
        return []


def _sepnorm(s):
    return s.replace("/", os.sep).replace("\\", os.sep)


def compile_query(q):
    """띄어쓰기=AND, "구문", !제외, ext:jpg;png, *?와일드카드, 경로(\\ 또는 /) 포함 단어는 전체 경로에서 검색"""
    terms = []
    exts = None
    for quoted, bare in re.findall(r'"([^"]*)"|(\S+)', q):
        tok = quoted or bare
        if not tok:
            continue
        isq = bool(quoted)
        neg = False
        if not isq and tok.startswith("!") and len(tok) > 1:
            neg = True
            tok = tok[1:]
        low = tok.lower()
        if not isq and low.startswith("ext:"):
            lst = [e.strip().lstrip(".") for e in re.split(r"[;,|]", low[4:]) if e.strip()]
            if lst:
                exts = tuple("." + e for e in lst)
            continue
        kind = "path" if ("\\" in low or "/" in low) else "name"
        if kind == "path":
            low = _sepnorm(low)
        if not isq and ("*" in low or "?" in low):
            terms.append((neg, kind, re.compile(fnmatch.translate(low), re.I)))
        else:
            terms.append((neg, kind, low))
    return terms, exts


def run_query(items, cq, stop=None, collect_max=60000):
    terms, exts = cq
    if not terms and not exts:
        return None
    pos_n = [t[2] for t in terms if not t[0] and t[1] == "name" and isinstance(t[2], str)]
    other = [t for t in terms if not (not t[0] and t[1] == "name" and isinstance(t[2], str))]
    out = []
    n = len(items)
    for k in range(n):
        if k % 4096 == 0 and stop is not None and stop.is_set():
            return None
        lname, path = items[k]
        if exts and not lname.endswith(exts):
            continue
        ok = True
        for s in pos_n:
            if s not in lname:
                ok = False
                break
        if not ok:
            continue
        if other:
            lpath = None
            for neg, kind, pat in other:
                if kind == "path":
                    if lpath is None:
                        lpath = os.path.normcase(path).lower()
                    target = lpath
                else:
                    target = lname
                hit = bool(pat.match(target)) if not isinstance(pat, str) else (pat in target)
                if hit == neg:
                    ok = False
                    break
            if not ok:
                continue
        out.append((lname, path))
        if len(out) >= collect_max:
            break
    out.sort()
    return len(out), [p for _, p in out]
