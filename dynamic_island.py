# -*- coding: utf-8 -*-
"""灵动岛·桌面版。

交互:
    点击顶部圆点        -> 先横向拉成长条,再向下拉成信息面板(CPU/内存/网速 + 设置按钮)
    信息面板内点"设置"  -> 收回成球,自由落体到屏幕中央,无人机式悬浮晃动,
                           再向四周展开成设置面板
    设置面板左上角红点  -> 内容淡出,缩回成球,漂浮回顶部原位
    信息面板其他位置    -> 收回成圆点
    插件长条显示时点击  -> 先拉长/缩短到标准长条宽度,再下拉成信息面板;
                           面板收回时若插件时长未用完,先缩回长条再恢复原宽度继续显示

Dysland 插件语言:
    # 注释
    launguage [dysland]          # 指定语言(可选,目前只支持 dysland)
    name:整点报时                 # 名称(必填)
    when [条件] { ... }           # 条件从假变真时执行一次(C++ 风格表达式)
    loop when [条件] { ... }      # 条件成立期间循环执行:长条常驻,文本每秒刷新
    step1 { part1 = ... part2 = ... time = 秒 }
                                 # 圆点 -> 长条,part1 居左 / part2 居右,显示 time 秒
                                 # 长条宽度 = max(part1, part2 文本宽度) * 2 + 圆点直径
    loop 中 time 字段被忽略,条件变为假时长条收起;loop 中的文本每秒重新求值,
    time.xxx 实时更新。点击 loop 长条同样展开信息面板,面板收回后若条件仍成立
    则继续显示(可从面板进入设置删除插件)。
    变量: time.hour / time.minute / time.second,均为两位数字符串

配置保存在程序目录的 config.json。

快捷键:
    Ctrl+Alt+I  显示 / 隐藏
    Ctrl+Alt+Q  退出
"""

import ctypes
import datetime
import json
import math
import os
import re
import time
import urllib.request
import winreg
import ctypes.wintypes as wt

# ---------------- 外观参数(逻辑像素,按系统 DPI 缩放) ----------------
DOT_SIZE = 30            # 圆点直径
BAR_WIDTH = 160          # 信息面板展开第一段:长条宽度
BAR_HEIGHT = 36          # 长条高度
INFO_WIDTH = 300         # 信息面板宽
INFO_HEIGHT = 140        # 信息面板基础高(插件/网速会使面板加高)
INFO_RADIUS = 26         # 信息面板圆角
SETTINGS_WIDTH = 320     # 设置面板宽
SETTINGS_RADIUS = 26     # 设置面板圆角
MARGIN_TOP = 6           # 圆点距屏幕顶部

OPEN_DUR = 0.5           # 圆点 -> 信息面板
CLOSE_DUR = 0.45         # 信息面板 -> 圆点
SHRINK_DUR = 0.22        # 信息面板 -> 球(准备下落)
FALL_G = 3200.0          # 自由落体加速度
HOVER_DUR = 2.6          # 悬浮晃动时长
GROW_DUR = 0.5           # 球 -> 设置面板
CLOSE_SET_DUR = 0.5      # 设置面板 -> 球
FLOAT_BACK_DUR = 0.9     # 球漂浮回顶部
SAMPLE_INTERVAL = 1.0    # CPU/内存采样间隔(秒),与任务管理器一致
SMOOTH_TAU = 0.22        # 显示值平滑跟随时间常数(秒)
BAR_OPEN_DUR = 0.4       # 圆点 -> 插件长条
BAR_CLOSE_DUR = 0.35     # 插件长条 -> 圆点
BAR_NORM_DUR = 0.22      # 插件长条 -> 标准长条宽度(点击进入面板)
BAR_PULL_DUR = 0.3       # 标准长条 <-> 信息面板
BAR_REFIT_DUR = 0.24     # 标准长条 -> 插件长条宽度(从面板返回)

ANIM_SPEEDS = (0.7, 1.0, 1.4)   # 动画速度倍率选项

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "DynamicIsland"

DEFAULT_CONFIG = {
    "auto_start": False,
    "show_net_speed": True,
    "anim_scale": 1.0,
    "plugins": [],
}

SAMPLE_PLUGIN = (
    "# Dysland 示例:每分钟的第 10 秒,岛上弹出 5 秒长条\n"
    "launguage [dysland]\n"
    "name:整点报时\n"
    "when [time.second == \"10\"]\n"
    "{\n"
    "    step1\n"
    "    {\n"
    "        part1 = \"整点报时\"\n"
    "        part2 = time.hour + \":\" + time.minute + \":\" + time.second\n"
    "        time = 5\n"
    "    }\n"
    "}\n"
    "\n"
    "# loop 用法:条件成立期间长条常驻,文本每秒刷新(loop 内 time 字段被忽略)\n"
    "# loop when [time.minute == \"30\"]\n"
    "# {\n"
    "#     step1\n"
    "#     {\n"
    "#         part1 = \"半点\"\n"
    "#         part2 = time.hour + \":\" + time.minute + \":\" + time.second\n"
    "#     }\n"
    "# }\n"
)

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
gdiplus = ctypes.WinDLL("gdiplus", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
iphlpapi = ctypes.WinDLL("iphlpapi", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

WM_DESTROY = 0x0002
WM_QUIT = 0x0012
WM_DISPLAYCHANGE = 0x007E
WM_LBUTTONUP = 0x0202
WM_HOTKEY = 0x0312
WM_DPICHANGED = 0x02E0
PM_REMOVE = 0x0001
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_NOACTIVATE = 0x08000000
ULW_ALPHA = 2
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
SM_CXSCREEN = 0
SM_CYSCREEN = 1
PAD = 1

BLACK = 0xFF000000
SETTINGS_BG = BLACK


class POINT(ctypes.Structure):
    _fields_ = [("x", wt.LONG), ("y", wt.LONG)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", wt.LONG), ("cy", wt.LONG)]


class RECTF(ctypes.Structure):
    _fields_ = [("x", ctypes.c_float), ("y", ctypes.c_float),
                ("w", ctypes.c_float), ("h", ctypes.c_float)]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD),
        ("biWidth", wt.LONG),
        ("biHeight", wt.LONG),
        ("biPlanes", wt.WORD),
        ("biBitCount", wt.WORD),
        ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD),
        ("biXPelsPerMeter", wt.LONG),
        ("biYPelsPerMeter", wt.LONG),
        ("biClrUsed", wt.DWORD),
        ("biClrImportant", wt.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class GdiplusStartupInput(ctypes.Structure):
    _fields_ = [
        ("GdiplusVersion", ctypes.c_uint32),
        ("DebugEventCallback", ctypes.c_void_p),
        ("SuppressBackgroundThread", ctypes.c_int),
        ("SuppressExternalCodecs", ctypes.c_int),
    ]


class FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wt.DWORD), ("dwHighDateTime", wt.DWORD)]


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wt.DWORD),
        ("dwMemoryLoad", wt.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class MIB_IPSTATS(ctypes.Structure):
    _fields_ = [
        ("dwForwarding", wt.DWORD),
        ("dwDefaultTTL", wt.DWORD),
        ("dwInReceives", wt.DWORD),
        ("dwInHdrErrors", wt.DWORD),
        ("dwInAddrErrors", wt.DWORD),
        ("dwForwDatagrams", wt.DWORD),
        ("dwInUnknownProtos", wt.DWORD),
        ("dwInDiscards", wt.DWORD),
        ("dwInDelivers", wt.DWORD),
        ("dwOutRequests", wt.DWORD),
        ("dwRoutingDiscards", wt.DWORD),
        ("dwOutDiscards", wt.DWORD),
        ("dwOutNoRoutes", wt.DWORD),
        ("dwReasmTimeout", wt.DWORD),
        ("dwReasmReqds", wt.DWORD),
        ("dwReasmOks", wt.DWORD),
        ("dwReasmFails", wt.DWORD),
        ("dwFragOks", wt.DWORD),
        ("dwFragFails", wt.DWORD),
        ("dwFragCreates", wt.DWORD),
        ("dwNumIf", wt.DWORD),
        ("dwNumAddr", wt.DWORD),
        ("dwNumRoutes", wt.DWORD),
        ("dwInOctets", wt.DWORD),
        ("dwOutOctets", wt.DWORD),
    ]


user32.GetDC.argtypes = [wt.HWND]
user32.GetDC.restype = wt.HDC
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.CreateWindowExW.argtypes = [
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wt.HWND, wt.HMENU, wt.HINSTANCE, ctypes.c_void_p,
]
user32.CreateWindowExW.restype = wt.HWND
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.PeekMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
user32.DispatchMessageW.restype = LRESULT
user32.DestroyWindow.argtypes = [wt.HWND]
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
user32.UpdateLayeredWindow.argtypes = [
    wt.HWND, wt.HDC, ctypes.POINTER(POINT), ctypes.POINTER(SIZE),
    wt.HDC, ctypes.POINTER(POINT), wt.DWORD, ctypes.POINTER(BLENDFUNCTION), wt.DWORD,
]
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateDIBSection.argtypes = [
    wt.HDC, ctypes.POINTER(BITMAPINFO), wt.UINT,
    ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD,
]
gdi32.CreateDIBSection.restype = wt.HBITMAP
gdi32.SelectObject.argtypes = [wt.HDC, ctypes.c_void_p]
gdi32.SelectObject.restype = ctypes.c_void_p
gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
gdi32.DeleteDC.argtypes = [wt.HDC]
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HMODULE
kernel32.GetSystemTimes.argtypes = [
    ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME),
]
kernel32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MEMORYSTATUSEX)]
iphlpapi.GetIpStatistics.argtypes = [ctypes.POINTER(MIB_IPSTATS)]

gdiplus.GdiplusStartup.argtypes = [
    ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(GdiplusStartupInput), ctypes.c_void_p,
]
gdiplus.GdipCreateFromHDC.argtypes = [wt.HDC, ctypes.POINTER(ctypes.c_void_p)]
gdiplus.GdipSetSmoothingMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
gdiplus.GdipSetTextRenderingHint.argtypes = [ctypes.c_void_p, ctypes.c_int]
gdiplus.GdipSetClipPath.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
gdiplus.GdipCreatePath.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)]
gdiplus.GdipAddPathArc.argtypes = [
    ctypes.c_void_p, ctypes.c_float, ctypes.c_float, ctypes.c_float,
    ctypes.c_float, ctypes.c_float, ctypes.c_float,
]
gdiplus.GdipClosePathFigure.argtypes = [ctypes.c_void_p]
gdiplus.GdipCreateSolidFill.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
gdiplus.GdipFillPath.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
gdiplus.GdipFillRectangle.argtypes = [
    ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
]
gdiplus.GdipDeletePath.argtypes = [ctypes.c_void_p]
gdiplus.GdipDeleteBrush.argtypes = [ctypes.c_void_p]
gdiplus.GdipDeleteGraphics.argtypes = [ctypes.c_void_p]
gdiplus.GdipCreateFontFamilyFromName.argtypes = [
    wt.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
]
gdiplus.GdipGetGenericFontFamilySansSerif.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
gdiplus.GdipCreateFont.argtypes = [
    ctypes.c_void_p, ctypes.c_float, ctypes.c_int, ctypes.c_int,
    ctypes.POINTER(ctypes.c_void_p),
]
gdiplus.GdipCreateStringFormat.argtypes = [
    ctypes.c_int, wt.WORD, ctypes.POINTER(ctypes.c_void_p),
]
gdiplus.GdipSetStringFormatAlign.argtypes = [ctypes.c_void_p, ctypes.c_int]
gdiplus.GdipSetStringFormatLineAlign.argtypes = [ctypes.c_void_p, ctypes.c_int]
gdiplus.GdipDrawString.argtypes = [
    ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int, ctypes.c_void_p,
    ctypes.POINTER(RECTF), ctypes.c_void_p, ctypes.c_void_p,
]
gdiplus.GdipMeasureString.argtypes = [
    ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int, ctypes.c_void_p,
    ctypes.POINTER(RECTF), ctypes.c_void_p, ctypes.POINTER(RECTF),
    ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
]

hwnd = None
visible = True
dpi_f = 1.0
scr_w = 0
scr_h = 0
dot_px = 30
bar_w_px = 160
bar_h_px = 36
info_w_px = 300
info_h_px = 140
info_r_px = 26
set_w_px = 320
set_h_px = 280
set_r_px = 26
margin_px = 6

state = "dot"
anim_t0 = 0.0
scene = (0, 0, 30, 30, 15, "dot", 1.0)
fall_y = 0.0
fall_v = 0.0
hover_t0 = 0.0
hover_x0 = 0.0
hover_y0 = 0.0
grow_from = (0, 0, 30, 30, 15)
close_from = (0, 0, 320, 280, 26)

cpu_pct = 0.0
mem_pct = 0.0
cpu_disp = 0.0
mem_disp = 0.0
_cpu_prev = None

net_up = 0.0
net_down = 0.0
_net_prev = None
_net_t = 0.0

bar_cur = None
bar_px_w = 0
bar_hold_t0 = 0.0
step_queue = []
bar_pending = None       # 被信息面板打断的插件长条
bar_pending_left = 0.0   # 打断时剩余的停留秒数(loop 为 None)
_BAR_STATES = ("bar_open", "bar_show", "bar_close",
               "bar_norm", "bar_pull", "info_to_bar", "bar_refit")

cfg = dict(DEFAULT_CONFIG)
plugins_rt = []
anim_scale = 1.0

font_family = ctypes.c_void_p()
fmt_left = fmt_center = fmt_right = ctypes.c_void_p()
_font_cache = {}
_measure_g = None
_measure_dc = None


def T(dur):
    return dur * anim_scale


# ---------------- 配置 ----------------

def load_config():
    conf = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            for k in DEFAULT_CONFIG:
                if k in data:
                    conf[k] = data[k]
    except (OSError, ValueError):
        pass
    conf["plugins"] = [p for p in conf.get("plugins", []) if isinstance(p, dict)]
    return conf


def save_config():
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def get_autostart():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP_NAME)
            return True
    except OSError:
        return False


def set_autostart(on):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                exe = os.path.abspath(os.sys.executable)
                quiet = os.path.join(os.path.dirname(exe), "pythonw.exe")
                if os.path.exists(quiet):
                    exe = quiet
                cmd = '"%s" "%s"' % (exe, os.path.join(APP_DIR, "dynamic_island.py"))
                winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(k, APP_NAME)
                except OSError:
                    pass
        return True
    except OSError:
        return False


# ---------------- Dysland 语言 ----------------
#
#   # 注释
#   launguage [dysland]      指定语言(可选,目前只支持 dysland)
#   name:整点报时             名称(必填)
#   when [条件] { ... }       条件成立时执行(条件为 C++ 风格表达式)
#   step1 { part1 = ... part2 = ... time = 秒 }
#                            圆点 -> 长条,part1 居左 / part2 居右,显示 time 秒
# 变量: time.hour / time.minute / time.second,均为两位数字符串
# 长条宽度 = max(文本宽度(part1), 文本宽度(part2)) * 2 + 圆点直径

_TOKEN_RE = re.compile(
    r"\s*(?:(\d+\.\d+|\d+)"
    r"|\"((?:[^\"\\\\]|\\\\.)*)\""
    r"|(==|!=|<=|>=|&&|\|\||[()+\-*/%<>!])"
    r"|([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*))"
)
_TIME_FIELDS = ("hour", "minute", "second")


def _unescape(s):
    return s.replace("\\n", "\n").replace("\\t", "\t").replace('\\"', '"').replace("\\\\", "\\")


def _tokenize_expr(src):
    toks = []
    i = 0
    n = len(src)
    while i < n:
        m = _TOKEN_RE.match(src, i)
        if not m:
            if src[i:].strip() == "":
                break
            raise ValueError("表达式无法解析: %s" % src)
        i = m.end()
        if m.group(1):
            toks.append(("num", float(m.group(1))))
        elif m.group(2) is not None:
            toks.append(("str", _unescape(m.group(2))))
        elif m.group(3):
            toks.append(("op", m.group(3)))
        else:
            toks.append(("id", m.group(4)))
    return toks


class _ExprParser:
    """Dysland 表达式(仿 C++ 子集):
    字符串 / 数字 / true / false / time.xxx,
    运算符 + - * / % == != < <= > >= && || ! ()"""

    def __init__(self, src):
        self.t = _tokenize_expr(src)
        self.i = 0

    def _peek_op(self, v):
        if self.i < len(self.t):
            tok = self.t[self.i]
            return tok[0] == "op" and tok[1] == v
        return False

    def _take(self):
        if self.i >= len(self.t):
            raise ValueError("表达式不完整")
        tok = self.t[self.i]
        self.i += 1
        return tok

    def parse(self):
        node = self._or()
        if self.i != len(self.t):
            raise ValueError("表达式有多余内容")
        return node

    def _or(self):
        node = self._and()
        while self._peek_op("||"):
            self._take()
            node = ("bin", "||", node, self._and())
        return node

    def _and(self):
        node = self._eq()
        while self._peek_op("&&"):
            self._take()
            node = ("bin", "&&", node, self._eq())
        return node

    def _eq(self):
        node = self._rel()
        while True:
            if self._peek_op("=="):
                self._take()
                node = ("bin", "==", node, self._rel())
            elif self._peek_op("!="):
                self._take()
                node = ("bin", "!=", node, self._rel())
            else:
                return node

    def _rel(self):
        node = self._add()
        while True:
            for op in ("<=", ">=", "<", ">"):
                if self._peek_op(op):
                    self._take()
                    node = ("bin", op, node, self._add())
                    break
            else:
                return node

    def _add(self):
        node = self._mul()
        while True:
            if self._peek_op("+"):
                self._take()
                node = ("bin", "+", node, self._mul())
            elif self._peek_op("-"):
                self._take()
                node = ("bin", "-", node, self._mul())
            else:
                return node

    def _mul(self):
        node = self._unary()
        while True:
            for op in ("*", "/", "%"):
                if self._peek_op(op):
                    self._take()
                    node = ("bin", op, node, self._unary())
                    break
            else:
                return node

    def _unary(self):
        if self._peek_op("!"):
            self._take()
            return ("un", "!", self._unary())
        if self._peek_op("-"):
            self._take()
            return ("un", "-", self._unary())
        return self._primary()

    def _primary(self):
        kind, val = self._take()
        if kind == "num":
            return ("num", val)
        if kind == "str":
            return ("str", val)
        if kind == "op" and val == "(":
            node = self._or()
            if not self._peek_op(")"):
                raise ValueError("缺少 ')'")
            self._take()
            return node
        if kind == "id":
            if val == "true":
                return ("bool", True)
            if val == "false":
                return ("bool", False)
            if val.startswith("time.") and val[5:] in _TIME_FIELDS:
                return ("time", val[5:])
            raise ValueError("未知变量: %s" % val)
        raise ValueError("表达式语法错误")


def _fmt_val(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _truthy(v):
    if isinstance(v, str):
        return len(v) > 0
    return bool(v)


def _to_num(v):
    if isinstance(v, str):
        return float(v)
    return float(v)


def _cmp_eq(a, b):
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    try:
        return _to_num(a) == _to_num(b)
    except ValueError:
        return _fmt_val(a) == _fmt_val(b)


def _eval_expr(node, now_dt):
    kind = node[0]
    if kind == "num":
        return node[1]
    if kind == "str":
        return node[1]
    if kind == "bool":
        return node[1]
    if kind == "time":
        return {"hour": "%02d" % now_dt.hour, "minute": "%02d" % now_dt.minute,
                "second": "%02d" % now_dt.second}[node[1]]
    if kind == "un":
        v = _eval_expr(node[2], now_dt)
        return (not _truthy(v)) if node[1] == "!" else -_to_num(v)
    op = node[1]
    a = _eval_expr(node[2], now_dt)
    b = _eval_expr(node[3], now_dt)
    if op == "||":
        return _truthy(a) or _truthy(b)
    if op == "&&":
        return _truthy(a) and _truthy(b)
    if op == "+":
        if isinstance(a, str) or isinstance(b, str):
            return _fmt_val(a) + _fmt_val(b)
        return a + b
    if op in ("-", "*", "/", "%"):
        fa, fb = _to_num(a), _to_num(b)
        if op == "-":
            return fa - fb
        if op == "*":
            return fa * fb
        if op == "/":
            return fa / fb if fb else 0.0
        return fa % fb if fb else 0.0
    if op == "==":
        return _cmp_eq(a, b)
    if op == "!=":
        return not _cmp_eq(a, b)
    try:
        fa, fb = _to_num(a), _to_num(b)
    except ValueError:
        fa, fb = _fmt_val(a), _fmt_val(b)
    if op == "<":
        return fa < fb
    if op == "<=":
        return fa <= fb
    if op == ">":
        return fa > fb
    return fa >= fb


class _ProgParser:
    def __init__(self, src):
        self.s = src
        self.i = 0
        self.n = len(src)

    def _eof(self):
        return self.i >= self.n

    def _skip(self):
        while not self._eof():
            c = self.s[self.i]
            if c in " \t\r\n":
                self.i += 1
            elif c == "#":
                while not self._eof() and self.s[self.i] != "\n":
                    self.i += 1
            else:
                break

    def _word(self):
        self._skip()
        m = re.match(r"[A-Za-z_][A-Za-z0-9_]*", self.s[self.i:])
        if not m:
            raise ValueError("此处应为指令,实际: %r" % self.s[self.i:self.i + 20])
        self.i += m.end()
        return m.group(0)

    def _rest_of_line(self):
        j = self.s.find("\n", self.i)
        if j < 0:
            j = self.n
        val = self.s[self.i:j]
        self.i = j
        return val

    def _expect(self, ch):
        self._skip()
        if self._eof() or self.s[self.i] != ch:
            raise ValueError("缺少 '%s'" % ch)
        self.i += 1

    def _raw_bracket(self, open_ch, close_ch):
        self._skip()
        if self._eof() or self.s[self.i] != open_ch:
            raise ValueError("缺少 '%s'" % open_ch)
        j = self.s.find(close_ch, self.i + 1)
        if j < 0:
            raise ValueError("缺少 '%s'" % close_ch)
        val = self.s[self.i + 1:j]
        self.i = j + 1
        return val

    def _expr_bracket(self):
        self._skip()
        if self._eof() or self.s[self.i] != "[":
            raise ValueError("缺少 '['")
        j = self.s.find("]", self.i + 1)
        if j < 0:
            raise ValueError("缺少 ']'")
        src = self.s[self.i + 1:j]
        self.i = j + 1
        return _ExprParser(src).parse()

    def _parse_step(self):
        self._expect("{")
        st = {}
        while True:
            self._skip()
            if self._eof():
                raise ValueError("step1 未闭合")
            if self.s[self.i] == "}":
                self.i += 1
                break
            key = self._word()
            self._skip()
            if self._eof() or self.s[self.i] != "=":
                raise ValueError("缺少 '='")
            self.i += 1
            line = self._rest_of_line().strip()
            if key not in ("part1", "part2", "time"):
                raise ValueError("step1 中未知字段: %s" % key)
            st[key] = _ExprParser(line).parse()
        if "part1" not in st:
            raise ValueError("step1 缺少 part1")
        if "part2" not in st:
            raise ValueError("step1 缺少 part2")
        if "time" not in st:
            st["time"] = ("num", 3.0)
        return st

    def _parse_steps(self, label):
        self._expect("{")
        steps = []
        while True:
            self._skip()
            if self._eof():
                raise ValueError("%s 未闭合" % label)
            if self.s[self.i] == "}":
                self.i += 1
                break
            w = self._word()
            if w != "step1":
                raise ValueError("%s 中未知指令: %s" % (label, w))
            steps.append(self._parse_step())
        return steps


def parse_dysland(src):
    p = _ProgParser(src)
    name = ""
    whens = []
    while True:
        p._skip()
        if p._eof():
            break
        w = p._word()
        if w in ("launguage", "language"):
            lang = p._raw_bracket("[", "]").strip().lower()
            if lang != "dysland":
                raise ValueError("不支持的语言: %s(目前只支持 dysland)" % lang)
        elif w == "name":
            p._skip()
            if p._eof() or p.s[p.i] != ":":
                raise ValueError("name 后应跟 ':'")
            p.i += 1
            name = p._rest_of_line().strip()
        elif w == "when":
            cond = p._expr_bracket()
            steps = p._parse_steps("when")
            if steps:
                whens.append({"cond": cond, "steps": steps, "prev": None})
        elif w == "loop":
            p._skip()
            m = re.match(r"[A-Za-z_][A-Za-z0-9_]*", p.s[p.i:])
            if not m or m.group(0) != "when":
                raise ValueError("loop 后应跟 when [条件]")
            p.i += m.end()
            cond = p._expr_bracket()
            steps = p._parse_steps("loop")
            if not steps:
                raise ValueError("loop 中缺少 step1")
            whens.append({"cond": cond, "steps": steps, "prev": None,
                          "loop": True, "live": False})
        elif w == "step1":
            whens.append({"cond": ("bool", True), "steps": [p._parse_step()], "prev": False})
        else:
            raise ValueError("未知指令: %s" % w)
    if not name:
        raise ValueError("缺少 name:")
    if not whens:
        raise ValueError("缺少 step1 或 when 块")
    return {"name": name, "whens": whens}


def reload_plugins():
    global plugins_rt, bar_cur, step_queue, bar_pending
    plugins_rt = []
    bar_cur = None
    step_queue = []
    bar_pending = None
    for p in cfg["plugins"]:
        try:
            prog = parse_dysland(p.get("source", ""))
            prog["type"] = p.get("type", "custom")
            prog["url"] = p.get("url", "")
            plugins_rt.append(prog)
        except ValueError as e:
            plugins_rt.append({"name": p.get("name") or "无效插件", "whens": [],
                               "type": p.get("type", "custom"), "error": str(e)})


def _loop_bar_text(w, now_dt):
    """循环体每个 step1 依次求值,最后一个的内容用于长条显示(通常只写一个)。"""
    st = w["steps"][-1]
    return (_fmt_val(_eval_expr(st["part1"], now_dt)),
            _fmt_val(_eval_expr(st["part2"], now_dt)))


def _bar_width_for(p1, p2):
    px = max(1, round(15 * dpi_f))
    tw = max(measure_text_px(p1, px), measure_text_px(p2, px))
    tw += round(28 * dpi_f)
    return int(min(scr_w - round(40 * dpi_f), max(dot_px * 2, tw * 2 + dot_px)))


def tick_plugins(now_dt):
    """每秒调用一次。when 为上升沿触发,loop 在条件成立期间持续刷新长条。"""
    global bar_px_w, scene
    changed = False
    for pl in plugins_rt:
        for w in pl.get("whens", []):
            if w.get("loop"):
                try:
                    live = _truthy(_eval_expr(w["cond"], now_dt))
                except Exception:
                    live = False
                w["live"] = live
                ent = None
                if bar_cur is not None and bar_cur.get("loop") is w \
                        and (state in _BAR_STATES or bar_pending is bar_cur):
                    ent = bar_cur
                    ent["live"] = live
                if not live:
                    step_queue[:] = [it for it in step_queue if it.get("loop") is not w]
                    continue
                try:
                    p1, p2 = _loop_bar_text(w, now_dt)
                except Exception:
                    continue
                if ent is None:
                    for it in step_queue:
                        if it.get("loop") is w:
                            ent = it
                            break
                if ent is None:
                    step_queue.append({"loop": w, "part1": p1, "part2": p2,
                                       "time": None, "live": True})
                elif ent["part1"] != p1 or ent["part2"] != p2:
                    ent["part1"] = p1
                    ent["part2"] = p2
                    if ent is bar_cur:
                        bar_px_w = _bar_width_for(p1, p2)
                        if state == "bar_show":
                            scene = ((scr_w - bar_px_w) // 2, margin_px, bar_px_w,
                                     bar_h_px, bar_h_px // 2, "bar", 1.0)
                        changed = True
                continue
            try:
                val = _truthy(_eval_expr(w["cond"], now_dt))
            except Exception:
                val = False
            prev = w["prev"]
            w["prev"] = val
            if prev is not False or not val:
                continue
            for st in w["steps"]:
                try:
                    p1 = _fmt_val(_eval_expr(st["part1"], now_dt))
                    p2 = _fmt_val(_eval_expr(st["part2"], now_dt))
                    dur = float(_eval_expr(st["time"], now_dt))
                except Exception:
                    continue
                if len(step_queue) < 10:
                    step_queue.append({"part1": p1, "part2": p2,
                                       "time": min(60.0, max(0.5, dur))})
    return changed


def fmt_speed(bps):
    if bps < 1024:
        return "%d B/s" % bps
    if bps < 1024 * 1024:
        return "%.1f KB/s" % (bps / 1024.0)
    return "%.1f MB/s" % (bps / 1048576.0)


# ---------------- 窗口/图形基础 ----------------

def enable_dpi_awareness():
    try:
        if not user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            raise OSError(ctypes.get_last_error())
    except (AttributeError, OSError):
        try:
            user32.SetProcessDPIAware()
        except AttributeError:
            pass


def system_dpi():
    try:
        return user32.GetDpiForSystem()
    except AttributeError:
        return 96


def compute_info_height():
    return INFO_HEIGHT + (28 if cfg.get("show_net_speed") else 0)


def compute_settings_height():
    shown = min(len(plugins_rt), 5)
    return 266 + shown * 28 + 44


def refresh_dims():
    global dpi_f, scr_w, scr_h
    global dot_px, bar_w_px, bar_h_px, info_w_px, info_h_px, info_r_px
    global set_w_px, set_h_px, set_r_px, margin_px
    dpi_f = system_dpi() / 96.0
    scr_w = user32.GetSystemMetrics(SM_CXSCREEN)
    scr_h = user32.GetSystemMetrics(SM_CYSCREEN)
    dot_px = max(4, round(DOT_SIZE * dpi_f))
    bar_w_px = max(dot_px, round(BAR_WIDTH * dpi_f))
    bar_h_px = max(dot_px, round(BAR_HEIGHT * dpi_f))
    info_w_px = round(INFO_WIDTH * dpi_f)
    info_h_px = round(compute_info_height() * dpi_f)
    info_r_px = round(INFO_RADIUS * dpi_f)
    set_w_px = round(SETTINGS_WIDTH * dpi_f)
    set_h_px = round(compute_settings_height() * dpi_f)
    set_r_px = round(SETTINGS_RADIUS * dpi_f)
    margin_px = round(MARGIN_TOP * dpi_f)


def init_gdiplus():
    global font_family, fmt_left, fmt_center, fmt_right
    gs_in = GdiplusStartupInput()
    gs_in.GdiplusVersion = 1
    token = ctypes.c_void_p()
    if gdiplus.GdiplusStartup(ctypes.byref(token), ctypes.byref(gs_in), None) != 0:
        raise OSError("GdiplusStartup 失败")
    for name in ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI"):
        fam = ctypes.c_void_p()
        if gdiplus.GdipCreateFontFamilyFromName(name, None, ctypes.byref(fam)) == 0:
            font_family = fam
            break
    else:
        gdiplus.GdipGetGenericFontFamilySansSerif(ctypes.byref(font_family))
    for align, holder in ((0, "fmt_left"), (1, "fmt_center"), (2, "fmt_right")):
        fmt = ctypes.c_void_p()
        gdiplus.GdipCreateStringFormat(0, 0, ctypes.byref(fmt))
        gdiplus.GdipSetStringFormatAlign(fmt, align)
        gdiplus.GdipSetStringFormatLineAlign(fmt, 1)
        if holder == "fmt_left":
            fmt_left = fmt
        elif holder == "fmt_center":
            fmt_center = fmt
        else:
            fmt_right = fmt


def get_font(px):
    fnt = _font_cache.get(px)
    if fnt is None:
        fnt = ctypes.c_void_p()
        gdiplus.GdipCreateFont(font_family, float(px), 0, 2, ctypes.byref(fnt))
        _font_cache[px] = fnt
    return fnt


def measure_text_px(text, px):
    global _measure_g, _measure_dc
    text = text or " "
    if _measure_g is None:
        _measure_dc = user32.GetDC(None)
        g = ctypes.c_void_p()
        gdiplus.GdipCreateFromHDC(_measure_dc, ctypes.byref(g))
        _measure_g = g
    layout = RECTF(0.0, 0.0, 4096.0, 200.0)
    out = RECTF()
    rc = gdiplus.GdipMeasureString(_measure_g, text, -1, get_font(px),
                                   ctypes.byref(layout), fmt_left,
                                   ctypes.byref(out), None, None)
    return out.w if rc == 0 else len(text) * px * 0.62


def draw_text(g, text, x, y, w, h, px, argb, align=0):
    fmt = fmt_left if align == 0 else (fmt_center if align == 1 else fmt_right)
    brush = ctypes.c_void_p()
    gdiplus.GdipCreateSolidFill(argb, ctypes.byref(brush))
    rect = RECTF(float(x), float(y), float(w), float(h))
    gdiplus.GdipDrawString(g, text, -1, get_font(max(1, px)), ctypes.byref(rect), fmt, brush)
    gdiplus.GdipDeleteBrush(brush)


def rounded_path(x, y, w, h, r):
    r = max(0, min(int(r), w // 2, h // 2))
    path = ctypes.c_void_p()
    gdiplus.GdipCreatePath(0, ctypes.byref(path))
    if r > 0:
        d2 = float(2 * r)
        x0, y0 = float(x), float(y)
        x1, y1 = float(x + w - 2 * r), float(y + h - 2 * r)
        gdiplus.GdipAddPathArc(path, x0, y0, d2, d2, 180.0, 90.0)
        gdiplus.GdipAddPathArc(path, x1, y0, d2, d2, 270.0, 90.0)
        gdiplus.GdipAddPathArc(path, x1, y1, d2, d2, 0.0, 90.0)
        gdiplus.GdipAddPathArc(path, x0, y1, d2, d2, 90.0, 90.0)
        gdiplus.GdipClosePathFigure(path)
    return path


def fill_round_rect(g, x, y, w, h, r, argb):
    x, y, w, h = int(x), int(y), int(w), int(h)
    if w <= 0 or h <= 0:
        return
    brush = ctypes.c_void_p()
    gdiplus.GdipCreateSolidFill(argb, ctypes.byref(brush))
    if min(int(r), w // 2, h // 2) > 0:
        path = rounded_path(x, y, w, h, r)
        gdiplus.GdipFillPath(g, brush, path)
        gdiplus.GdipDeletePath(path)
    else:
        gdiplus.GdipFillRectangle(g, brush, x, y, w, h)
    gdiplus.GdipDeleteBrush(brush)


def fill_rect(g, x, y, w, h, argb):
    brush = ctypes.c_void_p()
    gdiplus.GdipCreateSolidFill(argb, ctypes.byref(brush))
    gdiplus.GdipFillRectangle(g, brush, int(x), int(y), max(0, int(w)), max(0, int(h)))
    gdiplus.GdipDeleteBrush(brush)


# ---------------- 形状与场景 ----------------

def shape_at(t):
    if t <= 0.5:
        p = t * 2.0
        w = dot_px + (bar_w_px - dot_px) * p
        h = dot_px + (bar_h_px - dot_px) * p
        r = dot_px / 2 + (bar_h_px / 2 - dot_px / 2) * p
    else:
        p = (t - 0.5) * 2.0
        w = bar_w_px + (info_w_px - bar_w_px) * p
        h = bar_h_px + (info_h_px - bar_h_px) * p
        r = bar_h_px / 2 + (info_r_px - bar_h_px / 2) * p
    return round(w), round(h), round(min(r, w / 2, h / 2))


def dot_scene():
    return ((scr_w - dot_px) // 2, margin_px, dot_px, dot_px, dot_px // 2, "dot", 1.0)


def info_scene():
    return ((scr_w - info_w_px) // 2, margin_px, info_w_px, info_h_px, info_r_px, "info", 1.0)


def settings_scene():
    return ((scr_w - set_w_px) // 2, (scr_h - set_h_px) // 2,
            set_w_px, set_h_px, set_r_px, "settings", 1.0)


def resync_scene():
    global scene
    if state == "dot":
        scene = dot_scene()
    elif state == "info":
        scene = info_scene()
    elif state == "settings":
        scene = settings_scene()


def ease_in_out_cubic(p):
    return 4.0 * p * p * p if p < 0.5 else 1.0 - ((-2.0 * p + 2.0) ** 3) / 2.0


def ease_out_cubic(p):
    return 1.0 - (1.0 - p) ** 3


def ease_in_cubic(p):
    return p * p * p


def clamp01(v):
    return 0.0 if v < 0.0 else (1.0 if v > 1.0 else v)


# ---------------- 内容绘制 ----------------

def _c(a, rgb):
    return (int(a) << 24) | rgb


def draw_info_content(g, ox, oy, ca):
    f = dpi_f

    def R(v):
        return round(v * f)

    bx, by = ox + R(204), oy + R(57)
    fill_round_rect(g, bx, by, R(72), R(26), R(13), _c(0x2A * ca, 0xFFFFFF))
    draw_text(g, "设置", bx, by, R(72), R(26), R(13), _c(0xE6 * ca, 0xFFFFFF), 1)

    rows = (("CPU", cpu_pct, cpu_disp, 26, 50), ("内存", mem_pct, mem_disp, 82, 106))
    for label, tgt, disp, ty, bary in rows:
        draw_text(g, label, ox + R(24), oy + R(ty), R(56), R(20), R(14), _c(0xB3 * ca, 0xC7C7CC), 0)
        draw_text(g, "%d%%" % round(tgt * 100), ox + R(80), oy + R(ty), R(100), R(20), R(14), _c(0xF2 * ca, 0xFFFFFF), 2)
        fill_round_rect(g, ox + R(24), oy + R(bary), R(156), R(6), R(3), _c(0x26 * ca, 0xFFFFFF))
        fw = round(R(156) * clamp01(disp))
        if fw > 0:
            fill_round_rect(g, ox + R(24), oy + R(bary), max(fw, R(6)), R(6), R(3), _c(0xF0 * ca, 0x32D74B))

    y = 132
    if cfg.get("show_net_speed"):
        draw_text(g, "网速", ox + R(24), oy + R(y), R(56), R(20), R(14), _c(0xB3 * ca, 0xC7C7CC), 0)
        draw_text(g, "↑ %s   ↓ %s" % (fmt_speed(net_up), fmt_speed(net_down)),
                  ox + R(80), oy + R(y), R(196), R(20), R(13), _c(0xD9 * ca, 0xE6E6EB), 2)
        y += 28


def draw_toggle(g, x, y, w, h, on, ca):
    r = h // 2
    fill_round_rect(g, x, y, w, h, r, _c((0xF0 if on else 0xFF) * ca, 0x30D158 if on else 0x3A3A3C))
    knob = h - max(2, h // 6)
    kx = x + w - knob - (h - knob) // 2 if on else x + (h - knob) // 2
    fill_round_rect(g, kx, y + (h - knob) // 2, knob, knob, knob // 2, _c(0xFF * ca, 0xF5F5F7))


def draw_settings_content(g, ox, oy, ca):
    f = dpi_f

    def R(v):
        return round(v * f)

    fill_round_rect(g, ox + R(18), oy + R(18), R(16), R(16), R(8), _c(0xFF * ca, 0xFF453A))
    draw_text(g, "设置", ox, oy + R(14), R(320), R(24), R(16), _c(0xF2 * ca, 0xF2F2F7), 1)
    fill_rect(g, ox + R(20), oy + R(52), R(280), max(1, R(1)), _c(0x24 * ca, 0xFFFFFF))

    draw_text(g, "开机自启", ox + R(24), oy + R(64), R(150), R(24), R(14), _c(0xD1 * ca, 0xD1D1D6), 0)
    draw_toggle(g, ox + R(252), oy + R(64), R(44), R(24), bool(cfg.get("auto_start")), ca)

    draw_text(g, "显示网速", ox + R(24), oy + R(108), R(150), R(24), R(14), _c(0xD1 * ca, 0xD1D1D6), 0)
    draw_toggle(g, ox + R(252), oy + R(108), R(44), R(24), bool(cfg.get("show_net_speed")), ca)

    draw_text(g, "动画速度", ox + R(24), oy + R(152), R(150), R(24), R(14), _c(0xD1 * ca, 0xD1D1D6), 0)
    draw_text(g, "%.1f×  ▸" % anim_scale, ox + R(150), oy + R(152), R(106), R(24), R(14),
              _c(0x99 * ca, 0xA1A1A6), 2)

    fill_rect(g, ox + R(20), oy + R(192), R(280), max(1, R(1)), _c(0x24 * ca, 0xFFFFFF))

    draw_text(g, "插件", ox + R(24), oy + R(200), R(120), R(20), R(13), _c(0x8C * ca, 0x9A9AA0), 0)
    fill_round_rect(g, ox + R(24), oy + R(222), R(132), R(30), R(15), _c(0x2A * ca, 0xFFFFFF))
    draw_text(g, "互联网插件", ox + R(24), oy + R(222), R(132), R(30), R(13), _c(0xE6 * ca, 0xFFFFFF), 1)
    fill_round_rect(g, ox + R(164), oy + R(222), R(132), R(30), R(15), _c(0x2A * ca, 0xFFFFFF))
    draw_text(g, "自定义插件", ox + R(164), oy + R(222), R(132), R(30), R(13), _c(0xE6 * ca, 0xFFFFFF), 1)

    y = 266
    for p in plugins_rt[:5]:
        draw_text(g, "● " + p["name"], ox + R(24), oy + R(y), R(238), R(22), R(13),
                  _c(0xCC * ca, 0xE6E6EB), 0)
        draw_text(g, "✕", ox + R(284), oy + R(y), R(20), R(22), R(13), _c(0xB3 * ca, 0xFF6B6B), 1)
        y += 28
    if len(plugins_rt) > 5:
        draw_text(g, "…还有 %d 个插件" % (len(plugins_rt) - 5), ox + R(24), oy + R(y),
                  R(276), R(20), R(11), _c(0x59 * ca, 0xFFFFFF), 0)

    draw_text(g, "Dysland · when [time.second == \"10\"] { step1 {...} }",
              ox + R(16), oy + R(y + 24), R(288), R(16), R(11), _c(0x45 * ca, 0xFFFFFF), 1)


def draw_bar_content(g, ox, oy, w, h, ca):
    if not bar_cur:
        return
    f = dpi_f
    px = max(1, round(15 * f))
    side = max(1, round((w - dot_px) / 2))
    pad_l = round(14 * f)
    draw_text(g, bar_cur["part1"], ox + pad_l, oy, max(1, side - pad_l), h, px,
              _c(0xF2 * ca, 0xF2F2F7), 0)
    draw_text(g, bar_cur["part2"], ox + w - side, oy, max(1, side - pad_l), h, px,
              _c(0xF2 * ca, 0xF2F2F7), 2)


# ---------------- 帧绘制 ----------------

def paint_scene():
    x, y, w, h, r, kind, ca = scene
    bw, bh = w + 2 * PAD, h + 2 * PAD
    screen_dc = user32.GetDC(None)
    mem_dc = gdi32.CreateCompatibleDC(screen_dc)
    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = bw
    bmi.bmiHeader.biHeight = -bh
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bits = ctypes.c_void_p()
    hbmp = gdi32.CreateDIBSection(mem_dc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
    if not hbmp:
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(None, screen_dc)
        return
    old = gdi32.SelectObject(mem_dc, hbmp)

    g = ctypes.c_void_p()
    gdiplus.GdipCreateFromHDC(mem_dc, ctypes.byref(g))
    gdiplus.GdipSetSmoothingMode(g, 4)
    gdiplus.GdipSetTextRenderingHint(g, 3)

    path = rounded_path(PAD, PAD, w, h, r)
    bg = SETTINGS_BG if kind == "settings" else BLACK
    brush = ctypes.c_void_p()
    gdiplus.GdipCreateSolidFill(bg, ctypes.byref(brush))
    gdiplus.GdipFillPath(g, brush, path)
    gdiplus.GdipDeleteBrush(brush)
    gdiplus.GdipSetClipPath(g, path, 1)

    if ca > 0.01:
        if kind == "info":
            draw_info_content(g, PAD, PAD, ca)
        elif kind == "settings":
            draw_settings_content(g, PAD, PAD, ca)
        elif kind == "bar":
            draw_bar_content(g, PAD, PAD, w, h, ca)
    gdiplus.GdipDeletePath(path)
    gdiplus.GdipDeleteGraphics(g)

    size = SIZE(bw, bh)
    dst = POINT(x - PAD, y - PAD)
    src = POINT(0, 0)
    blend = BLENDFUNCTION(0, 0, 255, 1)
    user32.UpdateLayeredWindow(
        hwnd, screen_dc, ctypes.byref(dst), ctypes.byref(size),
        mem_dc, ctypes.byref(src), 0, ctypes.byref(blend), ULW_ALPHA,
    )

    gdi32.SelectObject(mem_dc, old)
    gdi32.DeleteObject(hbmp)
    gdi32.DeleteDC(mem_dc)
    user32.ReleaseDC(None, screen_dc)


# ---------------- 命中测试 ----------------

def hit(lx, ly, rect_dev):
    x, y, w, h = rect_dev
    return x <= lx <= x + w and y <= ly <= y + h


def L(x, y, w, h):
    f = dpi_f
    return (round(x * f), round(y * f), round(w * f), round(h * f))


def info_button_rect():
    return L(204, 57, 72, 26)


def close_rect():
    return L(16, 16, 20, 20)


# ---------------- 输入对话框(tkinter) ----------------

def _tk_root(title):
    import tkinter as tk
    root = tk.Tk()
    root.title(title)
    root.configure(bg="#111114")
    root.attributes("-topmost", True)
    root.resizable(False, False)
    return root, tk


def _tk_button(parent, text, command, fg="#F2F2F7", bg="#2C2C30"):
    import tkinter as tk
    b = tk.Button(parent, text=text, command=command, fg=fg, bg=bg, relief="flat",
                  activebackground="#3A3A40", activeforeground=fg, bd=0, padx=16, pady=5,
                  font=("Microsoft YaHei UI", 10), cursor="hand2")
    return b


def _tk_center(root):
    root.update_idletasks()
    w, h = root.winfo_reqwidth(), root.winfo_reqheight()
    root.geometry("+%d+%d" % ((root.winfo_screenwidth() - w) // 2,
                              (root.winfo_screenheight() - h) // 3))


def ask_multiline(title, prompt, initial):
    root, tk = _tk_root(title)
    result = {"v": None}
    tk.Label(root, text=prompt, fg="#C7C7CC", bg="#111114", justify="left",
             font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=14, pady=(12, 6))
    txt = tk.Text(root, width=58, height=10, bg="#1C1C1E", fg="#F2F2F7", bd=0,
                  insertbackground="#F2F2F7", font=("Consolas", 10), padx=8, pady=6)
    txt.insert("1.0", initial)
    txt.pack(padx=14)
    txt.focus_set()
    bar = tk.Frame(root, bg="#111114")
    bar.pack(fill="x", padx=14, pady=10)

    def ok():
        result["v"] = txt.get("1.0", "end")
        root.destroy()

    _tk_button(bar, "保存", ok, fg="#0B0B0D", bg="#32D74B").pack(side="right")
    _tk_button(bar, "取消", root.destroy).pack(side="right", padx=(0, 8))
    _tk_center(root)
    root.mainloop()
    return result["v"]


def ask_line(title, prompt, initial=""):
    root, tk = _tk_root(title)
    result = {"v": None}
    tk.Label(root, text=prompt, fg="#C7C7CC", bg="#111114",
             font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=14, pady=(12, 6))
    entry = tk.Entry(root, width=52, bg="#1C1C1E", fg="#F2F2F7", bd=0,
                     insertbackground="#F2F2F7", font=("Consolas", 10))
    entry.insert(0, initial)
    entry.pack(padx=14, ipady=5)
    entry.focus_set()
    bar = tk.Frame(root, bg="#111114")
    bar.pack(fill="x", padx=14, pady=10)

    def ok():
        result["v"] = entry.get()
        root.destroy()

    _tk_button(bar, "获取", ok, fg="#0B0B0D", bg="#32D74B").pack(side="right")
    _tk_button(bar, "取消", root.destroy).pack(side="right", padx=(0, 8))
    entry.bind("<Return>", lambda e: ok())
    _tk_center(root)
    root.mainloop()
    return result["v"]


def show_error(title, msg):
    try:
        import tkinter.messagebox as mb
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        mb.showerror(title, msg, parent=root)
        root.destroy()
    except Exception:
        pass


def add_custom_plugin():
    src = ask_multiline("自定义插件 (Dysland)",
                        "语法: launguage [dysland] / name / when [条件] { step1 {...} } / "
                        "loop when [条件] { step1 {...} }",
                        SAMPLE_PLUGIN)
    if src is None:
        return False
    try:
        spec = parse_dysland(src)
    except ValueError as e:
        show_error("Dysland 解析失败", str(e))
        return False
    cfg["plugins"].append({"type": "custom", "name": spec["name"], "source": src.strip()})
    return True


def add_internet_plugin():
    url = ask_line("互联网插件", "插件 URL(Dysland 源文件):", "https://")
    if not url or not url.strip():
        return False
    url = url.strip()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "DynamicIsland/1.0"})
        with urllib.request.urlopen(req, timeout=8) as r:
            src = r.read().decode("utf-8", "replace")
        spec = parse_dysland(src)
    except Exception as e:
        show_error("互联网插件加载失败", "%s\n\n%s" % (url, e))
        return False
    cfg["plugins"].append({"type": "internet", "name": spec["name"], "url": url,
                           "source": src.strip()})
    return True


def apply_config_change():
    save_config()
    reload_plugins()
    refresh_dims()
    resync_scene()
    paint_scene()


# ---------------- CPU / 内存 / 网速采样 ----------------

def _ft(v):
    return (v.dwHighDateTime << 32) | v.dwLowDateTime


def approach(cur, target, dt):
    k = 1.0 - math.exp(-dt / SMOOTH_TAU)
    n = cur + (target - cur) * k
    return target if abs(target - n) < 0.0005 else n


def sample_stats():
    global cpu_pct, mem_pct, _cpu_prev, net_up, net_down, _net_prev, _net_t
    idle, kern, user = FILETIME(), FILETIME(), FILETIME()
    kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user))
    cur = (_ft(idle), _ft(kern), _ft(user))
    if _cpu_prev is not None:
        di = cur[0] - _cpu_prev[0]
        dk = cur[1] - _cpu_prev[1]
        du = cur[2] - _cpu_prev[2]
        total = dk + du
        if total > 0:
            cpu_pct = clamp01((total - di) / total)
    _cpu_prev = cur

    ms = MEMORYSTATUSEX()
    ms.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
        mem_pct = ms.dwMemoryLoad / 100.0

    st = MIB_IPSTATS()
    if iphlpapi.GetIpStatistics(ctypes.byref(st)) == 0:
        now = time.perf_counter()
        cur_in = st.dwInOctets & 0xFFFFFFFF
        cur_out = st.dwOutOctets & 0xFFFFFFFF
        if _net_prev is not None:
            dt = max(now - _net_t, 0.2)
            net_down = ((cur_in - _net_prev[0]) & 0xFFFFFFFF) / dt
            net_up = ((cur_out - _net_prev[1]) & 0xFFFFFFFF) / dt
        _net_prev = (cur_in, cur_out)
        _net_t = now


# ---------------- 状态机 ----------------

def _bar_pending_ok():
    if bar_pending is None:
        return False
    if bar_pending.get("loop"):
        return bool(bar_pending.get("live"))
    return bar_pending_left is not None and bar_pending_left > 0.05


def start_bar(now):
    global state, anim_t0, bar_cur, bar_px_w
    while step_queue:
        item = step_queue.pop(0)
        if item.get("loop"):
            if not item.get("live", True):
                continue
            try:
                p1, p2 = _loop_bar_text(item["loop"], datetime.datetime.now())
            except Exception:
                continue
            item["part1"] = p1
            item["part2"] = p2
        bar_cur = item
        bar_px_w = _bar_width_for(bar_cur["part1"], bar_cur["part2"])
        state = "bar_open"
        anim_t0 = now
        return True
    return False


def update_scene(now, dt):
    global state, scene, anim_t0, fall_y, fall_v, bar_hold_t0
    global hover_t0, hover_x0, hover_y0, grow_from, close_from
    global bar_cur, bar_px_w, bar_pending, bar_pending_left

    if state == "dot":
        return False

    if state in ("bar_open", "bar_show", "bar_close"):
        bw = bar_px_w
        if state == "bar_open":
            p = min(1.0, (now - anim_t0) / T(BAR_OPEN_DUR))
            e = ease_out_cubic(p)
            w = dot_px + (bw - dot_px) * e
            h = dot_px + (bar_h_px - dot_px) * e
            r = dot_px / 2 + (bar_h_px / 2 - dot_px / 2) * e
            ca = clamp01((e - 0.45) / 0.55)
            scene = ((scr_w - round(w)) // 2, margin_px, round(w), round(h),
                     round(min(r, w / 2, h / 2)), "bar", ca)
            if p >= 1.0:
                state = "bar_show"
                bar_hold_t0 = now
            return True
        if state == "bar_show":
            if bar_cur is not None and bar_cur.get("loop"):
                if not bar_cur.get("live"):
                    state = "bar_close"
                    anim_t0 = now
                    return True
            elif now - bar_hold_t0 >= (bar_cur["time"] if bar_cur else 3.0):
                state = "bar_close"
                anim_t0 = now
                return True
            scene = ((scr_w - bw) // 2, margin_px, bw, bar_h_px, bar_h_px // 2, "bar", 1.0)
            return False
        p = min(1.0, (now - anim_t0) / T(BAR_CLOSE_DUR))
        e = ease_in_out_cubic(p)
        w = bw + (dot_px - bw) * e
        h = bar_h_px + (dot_px - bar_h_px) * e
        r = bar_h_px / 2 + (dot_px / 2 - bar_h_px / 2) * e
        ca = 1.0 - clamp01(e / 0.5)
        if p >= 1.0:
            state = "dot"
            scene = dot_scene()
        else:
            scene = ((scr_w - round(w)) // 2, margin_px, round(w), round(h),
                     round(min(r, w / 2, h / 2)), "bar", ca)
        return True

    if state == "bar_norm":
        # 插件长条 -> 标准长条宽度,文字淡出
        p = min(1.0, (now - anim_t0) / T(BAR_NORM_DUR))
        e = ease_in_out_cubic(p)
        w = bar_px_w + (bar_w_px - bar_px_w) * e
        ca = 1.0 - clamp01(p / 0.7)
        scene = ((scr_w - round(w)) // 2, margin_px, round(w), bar_h_px,
                 bar_h_px // 2, "bar", ca)
        if p >= 1.0:
            state = "bar_pull"
            anim_t0 = now
        return True

    if state == "bar_pull":
        # 标准长条 -> 向下拉成信息面板(复用普通打开的后半段)
        p = min(1.0, (now - anim_t0) / T(BAR_PULL_DUR))
        e = ease_in_out_cubic(p)
        t = 0.5 + 0.5 * e
        w, h, r = shape_at(t)
        ca = clamp01((t - 0.45) / 0.55)
        scene = ((scr_w - w) // 2, margin_px, w, h, r, "info", ca)
        if p >= 1.0:
            state = "info"
            scene = info_scene()
        return True

    if state == "info_to_bar":
        # 信息面板 -> 标准长条(停在这里,不继续缩成圆点)
        p = min(1.0, (now - anim_t0) / T(BAR_PULL_DUR))
        e = ease_in_out_cubic(p)
        t = 1.0 - 0.5 * e
        w, h, r = shape_at(t)
        ca = clamp01((t - 0.45) / 0.55)
        scene = ((scr_w - w) // 2, margin_px, w, h, r, "info", ca)
        if p >= 1.0:
            state = "bar_refit"
            anim_t0 = now
        return True

    if state == "bar_refit":
        # 标准长条 -> 插件长条的规定长度,文字淡入,然后继续计时
        target = _bar_width_for(bar_cur["part1"], bar_cur["part2"]) if bar_cur else bar_w_px
        p = min(1.0, (now - anim_t0) / T(BAR_REFIT_DUR))
        e = ease_in_out_cubic(p)
        w = bar_w_px + (target - bar_w_px) * e
        ca = clamp01(p / 0.6)
        scene = ((scr_w - round(w)) // 2, margin_px, round(w), bar_h_px,
                 bar_h_px // 2, "bar", ca)
        if p >= 1.0:
            bar_px_w = target
            if _bar_pending_ok():
                bar_cur = bar_pending
                bar_pending = None
                if not bar_cur.get("loop"):
                    bar_cur["time"] = bar_pending_left
                bar_hold_t0 = now
                state = "bar_show"
            else:
                bar_pending = None
                state = "bar_close"
                anim_t0 = now
        return True

    if state in ("open", "close"):
        dur = T(OPEN_DUR) if state == "open" else T(CLOSE_DUR)
        p = min(1.0, (now - anim_t0) / dur)
        e = ease_in_out_cubic(p)
        t = e if state == "open" else 1.0 - e
        w, h, r = shape_at(t)
        ca = clamp01((t - 0.45) / 0.55)
        scene = ((scr_w - w) // 2, margin_px, w, h, r, "info" if t > 0 else "dot", ca)
        if p >= 1.0:
            if state == "open":
                state = "info"
                scene = info_scene()
            else:
                state = "dot"
                scene = dot_scene()
        return True

    if state == "info":
        return False

    if state == "shrink":
        p = min(1.0, (now - anim_t0) / T(SHRINK_DUR))
        t = 1.0 - ease_in_out_cubic(p)
        w, h, r = shape_at(t)
        ca = clamp01((t - 0.45) / 0.55)
        scene = ((scr_w - w) // 2, margin_px, w, h, r, "info", ca)
        if p >= 1.0:
            state = "fall"
            fall_v = 0.0
            fall_y = float(margin_px)
        return True

    if state == "fall":
        fall_v += FALL_G * dpi_f * dt
        fall_y += fall_v * dt
        target_y = (scr_h - dot_px) // 2
        if fall_y >= target_y:
            fall_y = float(target_y)
            state = "hover"
            hover_t0 = now
            hover_x0 = float((scr_w - dot_px) // 2)
            hover_y0 = fall_y
        scene = ((scr_w - dot_px) // 2, round(fall_y), dot_px, dot_px, dot_px // 2, "dot", 1.0)
        return True

    if state == "hover":
        ht = now - hover_t0
        if ht >= HOVER_DUR:
            grow_from = scene[:5]
            state = "grow"
            anim_t0 = now
            return True
        wx = 7.0 * dpi_f * math.sin(2 * math.pi * 1.0 * ht)
        wy = 5.0 * dpi_f * math.sin(2 * math.pi * 0.75 * ht + 0.8)
        scene = (round(hover_x0 + wx), round(hover_y0 + wy), dot_px, dot_px, dot_px // 2, "dot", 1.0)
        return True

    if state == "grow":
        p = min(1.0, (now - anim_t0) / T(GROW_DUR))
        e = ease_out_cubic(p)
        fx = scr_w / 2 - set_w_px / 2
        fy = scr_h / 2 - set_h_px / 2
        bx, by, bw0, bh0, br0 = grow_from
        x = bx + (fx - bx) * e
        y = by + (fy - by) * e
        w = bw0 + (set_w_px - bw0) * e
        h = bh0 + (set_h_px - bh0) * e
        r = br0 + (set_r_px - br0) * e
        ca = clamp01((e - 0.3) / 0.7)
        scene = (round(x), round(y), round(w), round(h), round(min(r, w / 2, h / 2)), "settings", ca)
        if p >= 1.0:
            state = "settings"
            scene = settings_scene()
        return True

    if state == "settings":
        return False

    if state == "close_settings":
        p = min(1.0, (now - anim_t0) / T(CLOSE_SET_DUR))
        e = ease_in_cubic(p)
        sx, sy, sw0, sh0, sr0 = close_from
        cx = sx + sw0 / 2
        cy = sy + sh0 / 2
        w = sw0 + (dot_px - sw0) * e
        h = sh0 + (dot_px - sh0) * e
        r = sr0 + (dot_px / 2 - sr0) * e
        ca = 1.0 - clamp01(p / 0.55)
        scene = (round(cx - w / 2), round(cy - h / 2), round(w), round(h),
                 round(min(r, w / 2, h / 2)), "settings", ca)
        if p >= 1.0:
            state = "float_back"
            anim_t0 = now
            close_from = (round(cx - dot_px / 2), round(cy - dot_px / 2), dot_px, dot_px, dot_px // 2)
            scene = close_from[:4] + (dot_px // 2, "dot", 1.0)
        return True

    if state == "float_back":
        p = min(1.0, (now - anim_t0) / T(FLOAT_BACK_DUR))
        e = ease_in_out_cubic(p)
        bx, by = close_from[0], close_from[1]
        tx = (scr_w - dot_px) // 2
        ty = margin_px
        x = bx + (tx - bx) * e
        y = by + (ty - by) * e
        env = math.sin(math.pi * p)
        x += 6.0 * dpi_f * env * math.sin(2 * math.pi * 1.6 * p + 0.5)
        y += 4.0 * dpi_f * env * math.sin(2 * math.pi * 1.2 * p)
        scene = (round(x), round(y), dot_px, dot_px, dot_px // 2, "dot", 1.0)
        if p >= 1.0:
            state = "dot"
            scene = dot_scene()
        return True

    return False


def busy():
    return state not in ("dot", "info", "settings")


# ---------------- 点击处理 ----------------

def on_click(lparam):
    global state, anim_t0, close_from, bar_pending, bar_pending_left
    if state.startswith("bar"):
        # 插件长条播放中点击:记下剩余时长,转向标准长条再展开信息面板
        if state == "bar_show" and bar_cur is not None:
            now = time.perf_counter()
            bar_pending = bar_cur
            if bar_cur.get("loop"):
                bar_pending_left = None
            else:
                bar_pending_left = max(0.0, float(bar_cur["time"]) - (now - bar_hold_t0))
            state = "bar_norm"
            anim_t0 = now
        return
    lx = (lparam & 0xFFFF) - PAD
    ly = ((lparam >> 16) & 0xFFFF) - PAD
    if state == "dot":
        state = "open"
        anim_t0 = time.perf_counter()
    elif state == "info":
        now = time.perf_counter()
        if hit(lx, ly, info_button_rect()):
            bar_pending = None
            state = "shrink"
        elif _bar_pending_ok():
            state = "info_to_bar"
        else:
            bar_pending = None
            state = "close"
        anim_t0 = now
    elif state == "settings":
        if hit(lx, ly, close_rect()):
            close_from = scene[:5]
            state = "close_settings"
            anim_t0 = time.perf_counter()
            return
        if hit(lx, ly, L(10, 58, 300, 36)):
            cfg["auto_start"] = not bool(cfg.get("auto_start"))
            set_autostart(cfg["auto_start"])
            apply_config_change()
            return
        if hit(lx, ly, L(10, 102, 300, 36)):
            cfg["show_net_speed"] = not bool(cfg.get("show_net_speed"))
            apply_config_change()
            return
        if hit(lx, ly, L(10, 146, 300, 36)):
            global anim_scale
            idx = ANIM_SPEEDS.index(anim_scale) if anim_scale in ANIM_SPEEDS else 1
            anim_scale = ANIM_SPEEDS[(idx + 1) % len(ANIM_SPEEDS)]
            cfg["anim_scale"] = anim_scale
            apply_config_change()
            return
        if hit(lx, ly, L(24, 222, 132, 30)):
            if add_internet_plugin():
                apply_config_change()
            return
        if hit(lx, ly, L(164, 222, 132, 30)):
            if add_custom_plugin():
                apply_config_change()
            return
        for i in range(min(len(plugins_rt), 5)):
            if hit(lx, ly, L(278, 262 + i * 28, 28, 26)):
                del cfg["plugins"][i]
                apply_config_change()
                return


def wnd_proc(h, msg, wparam, lparam):
    global visible
    if msg == WM_LBUTTONUP:
        on_click(lparam)
        return 0
    if msg == WM_HOTKEY:
        if wparam == 1:
            visible = not visible
            user32.ShowWindow(h, SW_SHOWNOACTIVATE if visible else SW_HIDE)
        elif wparam == 2:
            user32.DestroyWindow(h)
        return 0
    if msg in (WM_DISPLAYCHANGE, WM_DPICHANGED):
        refresh_dims()
        resync_scene()
        return 0
    if msg == WM_DESTROY:
        user32.PostQuitMessage(0)
        return 0
    return user32.DefWindowProcW(h, msg, wparam, lparam)


wnd_proc_ref = WNDPROC(wnd_proc)


def main():
    global hwnd, scene, cpu_disp, mem_disp, cfg, anim_scale
    cfg = load_config()
    cfg["auto_start"] = get_autostart() if cfg.get("auto_start") else cfg.get("auto_start", False)
    anim_scale = cfg.get("anim_scale", 1.0)
    reload_plugins()

    enable_dpi_awareness()
    init_gdiplus()
    refresh_dims()
    scene = dot_scene()

    hinst = kernel32.GetModuleHandleW(None)
    wc = WNDCLASSW()
    wc.hInstance = hinst
    wc.lpfnWndProc = wnd_proc_ref
    wc.lpszClassName = "QoderDynamicIsland"
    if not user32.RegisterClassW(ctypes.byref(wc)):
        raise ctypes.WinError(ctypes.get_last_error())

    ex_style = WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
    hwnd = user32.CreateWindowExW(
        ex_style, "QoderDynamicIsland", "Dynamic Island", WS_POPUP,
        0, 0, dot_px + 2 * PAD, dot_px + 2 * PAD, None, None, hinst, None,
    )
    if not hwnd:
        raise ctypes.WinError(ctypes.get_last_error())

    sample_stats()
    paint_scene()
    user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
    user32.RegisterHotKey(hwnd, 1, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("I"))
    user32.RegisterHotKey(hwnd, 2, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("Q"))

    msg = wt.MSG()
    last_now = time.perf_counter()
    last_sample = last_now
    last_sec = int(time.time())
    try:
        while True:
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                if msg.message == WM_QUIT:
                    return
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            now = time.perf_counter()
            dt = min(now - last_now, 0.05)
            last_now = now
            dirty = update_scene(now, dt)
            sampled = False
            if now - last_sample >= SAMPLE_INTERVAL:
                last_sample = now
                sample_stats()
                sampled = True
            cur_sec = int(time.time())
            if cur_sec != last_sec:
                last_sec = cur_sec
                if tick_plugins(datetime.datetime.now()):
                    dirty = True
            if state == "dot" and step_queue:
                if start_bar(now):
                    dirty = True
            cpu_disp = approach(cpu_disp, cpu_pct, dt)
            mem_disp = approach(mem_disp, mem_pct, dt)
            if state == "info" and (sampled or cpu_disp != cpu_pct or mem_disp != mem_pct):
                dirty = True
            if dirty:
                paint_scene()
            time.sleep(0.004 if busy() else 0.01)
    finally:
        user32.UnregisterHotKey(hwnd, 1)
        user32.UnregisterHotKey(hwnd, 2)
        user32.DestroyWindow(hwnd)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
