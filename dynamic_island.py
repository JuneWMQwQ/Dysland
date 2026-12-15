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
    step2 { long = 宽 high = 高 time = 秒 code { HTML } }
                                 # 弹出 宽 x 高 的卡片,用内置轻量 HTML/CSS 渲染
                                 # 强制白字黑底(颜色/背景属性会被忽略)
                                 # 支持 {cpu} {memory} {net_up} {net_down}
                                 # 与 {time_hour}/{time_minute}/{time_second} 等系统变量
                                 # HTML 编写标准见 STD.MD
    loop 中 time 字段被忽略,条件变为假时长条收起;loop 中的文本每秒重新求值,
    time.xxx 实时更新。点击 loop 长条同样展开信息面板,面板收回后若条件仍成立
    则继续显示(可从面板进入设置删除插件)。
    变量: time.hour / time.minute / time.second,均为两位数字符串
    一份源码可以写多个插件,插件之间用独占一行的 --- 分隔

配置保存在程序目录的 config.json。

快捷键:
    Ctrl+Alt+I  显示 / 隐藏
    Ctrl+Alt+Q  退出
"""

import base64
import ctypes
import datetime
import hashlib
import hmac
import json
import math
import os
import re
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.request
import winreg
import ctypes.wintypes as wt
from html.parser import HTMLParser

# ---------------- 外观参数(逻辑像素,按系统 DPI 缩放) ----------------
DOT_SIZE = 30            # 圆点直径
BAR_WIDTH = 160          # 信息面板展开第一段:长条宽度
BAR_HEIGHT = 36          # 长条高度
INFO_WIDTH = 300         # 信息面板宽
INFO_HEIGHT = 140        # 信息面板基础高(插件/网速会使面板加高)
INFO_RADIUS = 26         # 信息面板圆角
SET_RAIL_W = 92          # 设置面板左侧分类栏宽
SETTINGS_WIDTH = 412     # 设置面板宽(分类栏 + 内容区)
SETTINGS_RADIUS = 26     # 设置面板圆角
SEED_WIDTH = 320         # 种子输入面板宽
SEED_HEIGHT = 190        # 种子输入面板高
SEED_RADIUS = 26         # 种子输入面板圆角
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
SEED_OPEN_DUR = 0.45     # 圆点 -> 种子输入面板
SEED_CLOSE_DUR = 0.4     # 种子输入面板 -> 圆点
AI_PANEL_HEIGHT = 330    # AI 面板(日志+输入框)高度
AI_LOG_LINE = 16         # AI 日志行高(逻辑像素)

ANIM_SPEEDS = (0.7, 1.0, 1.4)   # 动画速度倍率选项

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "DynamicIsland"

DEFAULT_CONFIG = {
    "auto_start": False,
    "show_net_speed": True,
    "anim_scale": 1.0,
    "github_2fa": False,
    "github_2fa_seed": "",
    "ai_coder": False,
    "ai_api_key": "",
    "ai_workdir": "",
    "ai_model": "Qwen/Qwen2.5-7B-Instruct",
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
    "\n"
    "# step2 用法:卡片内写 HTML(强制白字黑底,可用 {cpu} {memory} 等变量,标准见 STD.MD)\n"
    "# loop when [true]\n"
    "# {\n"
    "#     step2\n"
    "#     {\n"
    "#         long = 180\n"
    "#         high = 70\n"
    "#         code\n"
    "#         {\n"
    "#             <div style=\"padding: 8px; font-size: 14px;\">CPU {cpu}% | 内存 {memory}%</div>\n"
    "#         }\n"
    "#     }\n"
    "# }\n"
)

STOPWATCH_PLUGIN = (
    "name:秒表\n"
    "loop when [\"{stopwatch_status}\" == \"OPEN\"]\n"
    "{\n"
    "    step1\n"
    "    {\n"
    "        part1 = \"秒表\"\n"
    "        part2 = \"{stopwatch_h}:{stopwatch_m}:{stopwatch_s}.{stopwatch_ms}\"\n"
    "    }\n"
    "}\n"
)

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
gdiplus = ctypes.WinDLL("gdiplus", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
iphlpapi = ctypes.WinDLL("iphlpapi", use_last_error=True)
crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

WM_DESTROY = 0x0002
WM_QUIT = 0x0012
WM_DISPLAYCHANGE = 0x007E
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_MOUSEMOVE = 0x0200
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
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.GetCursorPos.restype = wt.BOOL
user32.SetCapture.argtypes = [wt.HWND]
user32.SetCapture.restype = wt.HWND
user32.ReleaseCapture.argtypes = []
user32.ReleaseCapture.restype = wt.BOOL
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
gdiplus.GdipCreatePen1.argtypes = [
    ctypes.c_uint32, ctypes.c_float, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p),
]
gdiplus.GdipDrawPath.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
gdiplus.GdipDeletePen.argtypes = [ctypes.c_void_p]

kernel32.LocalFree.argtypes = [ctypes.c_void_p]
kernel32.LocalFree.restype = ctypes.c_void_p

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
seed_w_px = 320
seed_h_px = 190
seed_r_px = 26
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
bar_px_h = 36
bar_r_px = 18
bar_hold_t0 = 0.0
step_queue = []
bar_pending = None       # 被信息面板打断的插件长条
bar_pending_left = 0.0   # 打断时剩余的停留秒数(loop 为 None)

seed_buf = ""            # 种子输入面板里的内容
seed_err = ""            # 种子输入面板的错误提示
seed_dirty = False       # 输入变化后需要重绘
seed_blink = 0           # 光标闪烁相位
after_dot = None         # 缩回圆点后要打开的面板: "seed" / "settings"
set_cat = "basic"        # 设置面板当前分类
set_off_x = 0            # 设置面板相对屏幕中心的拖动偏移(设备像素)
set_off_y = 0
set_h_target = 280       # 设置面板目标高度(分类切换时平滑过渡)
drag = None              # 拖动中:(按下时的屏幕坐标, 起始偏移)
drag_moved = False       # 本次按下是否已经拖动
drag_dirty = False       # 拖动后需要重绘
info_h_target = INFO_HEIGHT  # 信息面板目标高度(设备像素,AI 面板切换时平滑过渡)

ai_input = ""            # AI 面板输入框内容
ai_answer = ""           # AI 提问的回答输入
ai_focus = False         # 输入框是否处于输入状态
ai_panel = False         # 当前信息面板是否显示 AI 面板(点 step1 打开)
ai_q_auto_open = False   # 面板是否因提问自动弹出(回答后缩回)
ai_dirty = False         # AI 后台线程有更新,需要重绘
ai_blink = 0             # 光标闪烁相位
input_popup = None       # AI 输入浮窗(原生 EDIT,支持中文输入法)
answer_input_pending = False  # 面板就绪后自动打开回答输入框
field_mode = "seed"      # 设置输入面板用途: seed / api_key / model
field_mask = False       # 输入内容是否以圆点显示
field_touched = False    # 本次输入面板是否被编辑过
ai_state = {
    "mode": "idle",      # idle / thinking / output / tool / question
    "activity": "空闲",
    "log": [],           # 面板日志行
    "output": "",        # 正在流式输出的内容
    "question": None,    # 待回答的问题
    "answer": None,
    "answer_event": None,
    "done": False,       # 任务刚完成,待弹出「AI已完成」长条
}
_ai_stop = threading.Event()
_ai_thread = None
_ai_history = []         # 已完成的对话轮次(仅 user/assistant 文本)
_AI_HISTORY_MAX_CHARS = 8000
_ai_tools_ok = True      # 当前接口是否接受 tools 参数(不支持则走文本协议)
_ai_layout_key = None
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
    if not os.path.exists(CONFIG_PATH):
        # 首次创建 config.json 时自动带上秒表插件
        if not any("{stopwatch_" in p.get("source", "") for p in cfg.get("plugins", [])):
            cfg.setdefault("plugins", []).append(
                {"type": "custom", "name": "秒表", "source": STOPWATCH_PLUGIN})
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


# ---------------- 时钟秒表监听 ----------------
#
# 由 clock_stopwatch_probe.ps1 读取 Windows「时钟」的秒表,这里用高精度时钟插值。
# 占位符(可用于 part1 / part2 / 条件):
#   {stopwatch_status}  OPEN = 正在计时 / CLOSE = 已关闭计时 / NOTOPEN = 没打开秒表或没开始计时
#   {stopwatch_h} {stopwatch_m} {stopwatch_s} {stopwatch_ms}
#                       仅 OPEN 时为实际读数(两位/两位/两位/三位),其余一律为 0

_PROBE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "clock_stopwatch_probe.ps1")
_MEDIA_PROBE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "media_probe.ps1")
_STOPWATCH_RE = re.compile(r"\{stopwatch_(status|h|m|s|ms)\}")


class _ProbeMonitor:
    """后台运行一个 PowerShell 探针脚本,逐行交给 _on_line;脚本退出后自动重启。"""

    _script = ""

    def __init__(self):
        self._lock = threading.Lock()
        self._proc = None
        self._stop = False
        self._thread = None

    def start(self):
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop = True
        proc = self._proc
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass

    def _run(self):
        while not self._stop:
            if not os.path.exists(self._script):
                time.sleep(2.0)
                continue
            try:
                proc = subprocess.Popen(
                    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                     "-File", self._script, str(os.getpid())],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    text=True, encoding="utf-8", errors="replace", bufsize=1,
                    creationflags=0x08000000)
            except Exception:
                time.sleep(2.0)
                continue
            self._proc = proc
            try:
                for line in proc.stdout:
                    if self._stop:
                        break
                    self._on_line(line.strip())
            except Exception:
                pass
            try:
                proc.terminate()
            except Exception:
                pass
            self._proc = None
            if not self._stop:
                time.sleep(2.0)

    def _on_line(self, line):
        raise NotImplementedError


class StopwatchMonitor(_ProbeMonitor):
    _script = _PROBE

    def __init__(self):
        super().__init__()
        self._state = "unknown"
        self._known = False
        self._anchor_pc = 0.0
        self._anchor_elapsed = 0.0

    def _on_line(self, line):
        if not line.startswith("state="):
            return
        kv = {}
        for part in line.split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                kv[k] = v
        state = kv.get("state", "unknown")
        with self._lock:
            if state == "unknown":
                self._known = False
                self._state = "unknown"
                return
            try:
                elapsed = float(kv.get("elapsed", "0"))
            except ValueError:
                return
            self._state = state
            self._known = True
            self._anchor_pc = time.perf_counter()
            self._anchor_elapsed = elapsed

    def fields(self):
        """返回 (status, h, m, s, ms);非 OPEN 时时间字段全为 0。"""
        with self._lock:
            known = self._known
            state = self._state
            if not known:
                elapsed = 0.0
            elif state == "running":
                elapsed = self._anchor_elapsed + (time.perf_counter() - self._anchor_pc)
            else:
                elapsed = self._anchor_elapsed
        total_ms = int(elapsed * 1000.0 + 0.5)
        if not known:
            status = "NOTOPEN"
        elif state == "running":
            status = "OPEN"
        else:
            status = "CLOSE" if total_ms > 0 else "NOTOPEN"
        if status != "OPEN":
            total_ms = 0
        return (status,
                "%02d" % (total_ms // 3600000),
                "%02d" % (total_ms // 60000 % 60),
                "%02d" % (total_ms // 1000 % 60),
                "%03d" % (total_ms % 1000))


stopwatch = StopwatchMonitor()


_SYSVAR_RE = re.compile(r"\{(cpu|memory|net_up|net_down|time_hour|time_minute|time_second)\}")


def _sys_var_values(now_dt):
    vals = {
        "cpu": str(int(round(clamp01(cpu_pct) * 100))),
        "memory": str(int(round(clamp01(mem_pct) * 100))),
        "net_up": str(int(round(net_up))),
        "net_down": str(int(round(net_down))),
    }
    if now_dt is not None:
        vals["time_hour"] = "%02d" % now_dt.hour
        vals["time_minute"] = "%02d" % now_dt.minute
        vals["time_second"] = "%02d" % now_dt.second
    return vals


def subst_placeholders(text, now_dt=None):
    if "{" not in text:
        return text
    if "{stopwatch_" in text:
        vals = dict(zip(("status", "h", "m", "s", "ms"), stopwatch.fields()))
        text = _STOPWATCH_RE.sub(lambda m: vals[m.group(1)], text)
    if "{" in text:
        vals = _sys_var_values(now_dt)
        text = _SYSVAR_RE.sub(lambda m: vals[m.group(1)] if m.group(1) in vals else m.group(0), text)
    return text


# ---------------- 媒体播放监听 ----------------
#
# 由 media_probe.ps1 读取 Windows 全局媒体会话(所有应用),播放时在岛上弹出内置长条:
#   左侧固定 "正在播放",右侧媒体标题(按像素限宽截断);暂停、停止或会话关闭时自动收起。


class MediaMonitor(_ProbeMonitor):
    _script = _MEDIA_PROBE

    def __init__(self):
        super().__init__()
        self._state = "idle"
        self._app = ""
        self._title = ""
        self._artist = ""

    def _on_line(self, line):
        try:
            data = json.loads(line)
        except ValueError:
            return
        if not isinstance(data, dict):
            return
        st = data.get("state", "idle")
        if st not in ("playing", "paused", "idle"):
            st = "idle"
        with self._lock:
            self._state = st
            self._app = str(data.get("app") or "")
            self._title = str(data.get("title") or "")
            self._artist = str(data.get("artist") or "")

    def state(self):
        with self._lock:
            return self._state

    def snapshot(self):
        with self._lock:
            return self._state, self._app, self._title, self._artist


media = MediaMonitor()

MEDIA_TITLE_MAX_PX = 120   # 标题最大宽度(逻辑像素),超过就截断加省略号
MEDIA_WHEN = {"cond": None, "steps": [], "prev": None,
              "loop": True, "live": False, "media": True}


def _media_bar_text():
    """内置媒体长条:左侧固定文字,右侧标题按像素限宽,避免长条过长。"""
    state, app, title, artist = media.snapshot()
    name = (title or artist or app or "未知媒体").strip()
    px = max(1, round(15 * dpi_f))
    limit = round(MEDIA_TITLE_MAX_PX * dpi_f)
    if measure_text_px(name, px) > limit:
        while len(name) > 1 and measure_text_px(name + "…", px) > limit:
            name = name[:-1]
        name += "…"
    return "正在播放", name


# ---------------- GitHub 2FA ----------------
#
# github_2fa_probe.ps1 探测浏览器是否停在 https://github.com/sessions/two-factor/app。
# 设置里打开「GitHub 2FA」并填入种子后,打开该页面时岛上以最高优先级弹出长条:
#   左侧 "Github 2FA Code",右侧 6 位 TOTP 验证码;页面关掉后自动收回。
# 种子用 Windows DPAPI 加密后存进 config.json,只有当前 Windows 账户能解密。

_GH_PROBE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "github_2fa_probe.ps1")


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


crypt32.CryptProtectData.argtypes = [
    ctypes.POINTER(_DataBlob), wt.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p,
    ctypes.c_void_p, wt.DWORD, ctypes.POINTER(_DataBlob),
]
crypt32.CryptProtectData.restype = wt.BOOL
crypt32.CryptUnprotectData.argtypes = [
    ctypes.POINTER(_DataBlob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
    ctypes.c_void_p, wt.DWORD, ctypes.POINTER(_DataBlob),
]
crypt32.CryptUnprotectData.restype = wt.BOOL


def _dpapi(data, protect):
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = _DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _DataBlob()
    if protect:
        ok = crypt32.CryptProtectData(ctypes.byref(blob_in), "DynamicIsland",
                                      None, None, None, 0, ctypes.byref(blob_out))
    else:
        ok = crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None,
                                        None, 0, ctypes.byref(blob_out))
    if not ok:
        return None
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def normalize_seed(text):
    """去掉空白和连字符,转大写并补齐 Base32 填充。"""
    s = re.sub(r"[\s\-]+", "", text or "").upper()
    if not s:
        return ""
    return s + "=" * (-len(s) % 8)


def valid_seed(text):
    s = normalize_seed(text)
    if not s:
        return False
    try:
        base64.b32decode(s, casefold=True)
        return True
    except Exception:
        return False


def totp_code(seed, now=None):
    key = base64.b32decode(normalize_seed(seed), casefold=True)
    counter = int((time.time() if now is None else now) // 30)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    off = digest[-1] & 0x0F
    return "%06d" % ((struct.unpack(">I", digest[off:off + 4])[0] & 0x7FFFFFFF) % 1000000)


_seed_cache = {"enc": None, "plain": ""}


def gh_seed():
    """取出解密后的种子;config 里的密文没变就用缓存。"""
    enc = cfg.get("github_2fa_seed") or ""
    if _seed_cache["enc"] == enc:
        return _seed_cache["plain"]
    plain = ""
    if enc:
        try:
            raw = _dpapi(base64.b64decode(enc), False)
            if raw:
                plain = raw.decode("utf-8", "replace")
        except Exception:
            plain = ""
    _seed_cache["enc"] = enc
    _seed_cache["plain"] = plain
    return plain


def set_gh_seed(plain):
    plain = normalize_seed(plain)
    enc = _dpapi(plain.encode("utf-8"), True) if plain else None
    cfg["github_2fa_seed"] = base64.b64encode(enc).decode("ascii") if enc else ""


class GitHub2FAMonitor(_ProbeMonitor):
    _script = _GH_PROBE

    def __init__(self):
        super().__init__()
        self._open = False

    def _on_line(self, line):
        if not line.startswith("state="):
            return
        with self._lock:
            self._open = line[6:].strip() == "open"

    def is_open(self):
        with self._lock:
            return self._open


github2fa = GitHub2FAMonitor()

GH2FA_WHEN = {"cond": None, "steps": [], "prev": None,
              "loop": True, "live": False, "gh2fa": True}


def _gh2fa_live():
    return bool(cfg.get("github_2fa")) and github2fa.is_open() and bool(gh_seed())


gh2fa_copied_until = 0.0   # 点击复制后右侧显示「已复制」的截止时间(perf_counter)


def _gh2fa_code():
    return totp_code(gh_seed())


def _gh2fa_bar_text():
    if time.perf_counter() < gh2fa_copied_until:
        return "Github 2FA Code", "已复制"
    return "Github 2FA Code", _gh2fa_code()


CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

user32.OpenClipboard.argtypes = [ctypes.c_void_p]
user32.OpenClipboard.restype = wt.BOOL
user32.EmptyClipboard.restype = wt.BOOL
user32.CloseClipboard.restype = wt.BOOL
user32.SetClipboardData.argtypes = [wt.UINT, ctypes.c_void_p]
user32.SetClipboardData.restype = ctypes.c_void_p
user32.GetClipboardData.argtypes = [wt.UINT]
user32.GetClipboardData.restype = ctypes.c_void_p
kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = ctypes.c_void_p
kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
kernel32.GlobalUnlock.restype = wt.BOOL
kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
kernel32.GlobalFree.restype = ctypes.c_void_p


def set_clipboard_text(text):
    """把文本放进系统剪贴板(Unicode)。"""
    if not user32.OpenClipboard(None):
        return False
    try:
        user32.EmptyClipboard()
        data = text.encode("utf-16-le") + b"\x00\x00"
        hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not hmem:
            return False
        ptr = kernel32.GlobalLock(hmem)
        if not ptr:
            kernel32.GlobalFree(hmem)
            return False
        ctypes.memmove(ptr, data, len(data))
        kernel32.GlobalUnlock(hmem)
        if not user32.SetClipboardData(CF_UNICODETEXT, hmem):
            kernel32.GlobalFree(hmem)
            return False
        return True
    finally:
        user32.CloseClipboard()


def get_clipboard_text():
    """读出系统剪贴板里的文本(没有文本时返回空串)。"""
    if not user32.OpenClipboard(None):
        return ""
    try:
        hmem = user32.GetClipboardData(CF_UNICODETEXT)
        if not hmem:
            return ""
        ptr = kernel32.GlobalLock(hmem)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(hmem)
    finally:
        user32.CloseClipboard()


# ---------------- AI Coder ----------------
#
# 硅基流动(OpenAI 兼容)编码 Agent:在面板输入指令,后台线程带工具循环请求,
# 工具全部限制在用户选择的工作目录内执行。

AI_BASE_URL = (os.environ.get("AI_BASE_URL")
               or "https://api.siliconflow.cn/v1/chat/completions")
AI_MAX_STEPS = 12
AI_SYSTEM = (
    "你是运行在 Windows 灵动岛里的编码助手,工作目录是 {wd}。"
    "需要查看或修改文件时必须调用工具,不要凭空猜测文件内容。"
    "修改文件前先用 read_file 读原文件;相对路径都相对于工作目录。"
    "工具参数严格使用 schema 里的字段名(path/content/command 等);"
    "工具报错时按错误信息修正参数重试,不要臆测权限问题。"
    "需要用户确认或补充信息时调用 ask_user。回复用中文,简洁。"
)

AI_TOOLS = [
    {"type": "function", "function": {
        "name": "read_file", "description": "读取文本文件内容(带行号)",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "相对工作目录的路径"},
            "start_line": {"type": "integer", "description": "起始行,从 1 开始"},
            "end_line": {"type": "integer", "description": "结束行(含)"},
        }, "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "list_dir", "description": "列出目录内容,目录名后带 /",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "相对路径,默认 ."},
        }, "required": []}}},
    {"type": "function", "function": {
        "name": "write_file", "description": "写入文件(覆盖),自动创建父目录",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"},
        }, "required": ["path", "content"]}}},
    {"type": "function", "function": {
        "name": "edit_file", "description": "把文件中的 old_string 替换为 new_string",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"},
            "old_string": {"type": "string"},
            "new_string": {"type": "string"},
            "replace_all": {"type": "boolean"},
        }, "required": ["path", "old_string", "new_string"]}}},
    {"type": "function", "function": {
        "name": "mkdir", "description": "创建目录(递归)",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"},
        }, "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "shell", "description": "在工作目录运行 cmd 命令,返回 stdout/stderr 与退出码",
        "parameters": {"type": "object", "properties": {
            "command": {"type": "string"},
            "timeout": {"type": "integer", "description": "超时秒数,默认 60,最大 120"},
        }, "required": ["command"]}}},
    {"type": "function", "function": {
        "name": "ask_user", "description": "向用户提问并等待回答(需要确认或补充信息时使用)",
        "parameters": {"type": "object", "properties": {
            "question": {"type": "string"},
        }, "required": ["question"]}}},
]

_AI_TOOL_NAMES = {t["function"]["name"] for t in AI_TOOLS}
_TC_TEXT_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)
_TC_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.S)
_AI_TEXT_TOOL_HINT = (
    "\n\n当前接口不支持 tools 参数。需要调用工具时,"
    "请只输出 <tool_call>{\"name\": \"工具名\", \"arguments\": {...}}</tool_call>,"
    "不要输出其他内容。参数: read_file{path,start_line,end_line} "
    "list_dir{path} write_file{path,content} "
    "edit_file{path,old_string,new_string,replace_all} "
    "mkdir{path} shell{command,timeout} ask_user{question}。")


_AI_ARG_KEY_NAMES = (
    "path", "content", "contents", "text", "data", "file_path", "filepath",
    "filename", "file_name", "file", "target", "old_string", "old_str",
    "old", "search", "new_string", "new_str", "new", "replace", "command",
    "cmd", "shell_command", "start_line", "start", "offset", "end_line",
    "end", "limit", "question", "query", "prompt", "timeout", "replace_all",
    "name", "arguments", "args", "parameters", "tool")
_LEN_KEY_RE = re.compile(r'"(' + "|".join(_AI_ARG_KEY_NAMES) + r')"\s*:\s*')


def _json_unescape(v):
    out = []
    i = 0
    mapping = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "/": "/",
               "b": "\b", "f": "\f"}
    while i < len(v):
        c = v[i]
        if c == "\\" and i + 1 < len(v):
            n = v[i + 1]
            if n in mapping:
                out.append(mapping[n])
                i += 2
                continue
            if n == "u" and i + 6 <= len(v):
                try:
                    out.append(chr(int(v[i + 2:i + 6], 16)))
                    i += 6
                    continue
                except ValueError:
                    pass
        out.append(c)
        i += 1
    return "".join(out)


def _lenient_object(s):
    """模型常输出内嵌引号未转义的 JSON(如 <html lang="en">),按已知参数名切段抢救。"""
    keys = list(_LEN_KEY_RE.finditer(s))
    if not keys:
        return {}
    out = {}
    for i, m in enumerate(keys):
        name = m.group(1)
        vstart = m.end()
        vend = keys[i + 1].start() if i + 1 < len(keys) else len(s)
        seg = s[vstart:vend].rstrip()
        seg = re.sub(r'[},\s]+$', "", seg).strip()
        if not seg:
            continue
        if seg.startswith('"'):
            body = seg[1:]
            if body.endswith('"'):
                body = body[:-1]
            out[name] = _json_unescape(body)
        elif seg.startswith("{"):
            out[name] = _parse_tool_args(seg) or seg
        else:
            try:
                out[name] = json.loads(seg, strict=False)
            except ValueError:
                out[name] = seg
    return out


def _tc_object(raw):
    try:
        obj = json.loads(raw)
    except ValueError:
        obj = _lenient_object(raw)
    if not isinstance(obj, dict):
        return None
    name = obj.get("name") or obj.get("tool") or ""
    args = obj.get("arguments") or obj.get("args") or obj.get("parameters") or {}
    if isinstance(args, str):
        if args.strip() in ("", "{}"):
            args = {}
        else:
            args = _parse_tool_args(args)
            if not args:
                return None
    if name in _AI_TOOL_NAMES and isinstance(args, dict):
        return {"id": "", "name": name,
                "arguments": json.dumps(args, ensure_ascii=False)}
    return None


def _parse_tool_args(raw):
    """宽容解析工具参数:模型常在字符串里放裸换行,或重复拼接多段 JSON。"""
    if isinstance(raw, dict):
        return raw
    s = raw or ""
    try:
        v = json.loads(s, strict=False)
        if isinstance(v, dict):
            return v
    except ValueError:
        pass
    start = s.find("{")
    if start >= 0:
        depth = 0
        instr = False
        esc = False
        for i in range(start, len(s)):
            ch = s[i]
            if instr:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    instr = False
            elif ch == '"':
                instr = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        v = json.loads(s[start:i + 1], strict=False)
                        if isinstance(v, dict):
                            return v
                    except ValueError:
                        pass
                    break
    obj = _lenient_object(s)
    if obj:
        return obj
    return {}


def _strip_tool_junk(text):
    """去掉结构化调用伴随的 `}`、`</tool_call>` 之类正文残渣。"""
    t = _TC_TEXT_RE.sub("", text or "")
    t = re.sub(r"</?tool_call>", "", t).strip()
    return "" if re.fullmatch(r"[}\],\s]*", t) else t


def _parse_text_tool_calls(text):
    """部分模型把工具调用当正文输出(XML/JSON 文本),抽取出来当真实调用。"""
    text = text or ""
    calls = []
    for m in _TC_TEXT_RE.finditer(text):
        c = _tc_object(m.group(1))
        if c:
            calls.append(c)
    if calls:
        text = _TC_TEXT_RE.sub("", text).strip()
    for m in _TC_FENCE_RE.finditer(text):
        c = _tc_object(m.group(1))
        if c:
            calls.append(c)
    if calls:
        text = _TC_FENCE_RE.sub(lambda m: "" if _tc_object(m.group(1)) else m.group(0),
                                text).strip()
    return text, calls


def ai_api_key():
    enc = cfg.get("ai_api_key") or ""
    if not enc:
        return ""
    try:
        raw = _dpapi(base64.b64decode(enc), False)
        return raw.decode("utf-8", "replace") if raw else ""
    except Exception:
        return ""


def set_ai_api_key(plain):
    plain = (plain or "").strip()
    enc = _dpapi(plain.encode("utf-8"), True) if plain else None
    cfg["ai_api_key"] = base64.b64encode(enc).decode("ascii") if enc else ""


def _ai_workdir():
    wd = (cfg.get("ai_workdir") or "").strip()
    return os.path.normpath(wd) if wd else ""


def _ai_touch():
    global ai_dirty
    ai_dirty = True


def _ai_set(mode, activity):
    ai_state["mode"] = mode
    ai_state["activity"] = activity
    _ai_touch()


def ai_log(text):
    log = ai_state["log"]
    log.append(text)
    if len(log) > 60:
        del log[:len(log) - 60]
    _ai_touch()


def _ai_resolve(path):
    wd = _ai_workdir()
    if not wd:
        raise ValueError("请先在设置里选择工作目录")
    p = path or "."
    q = os.path.normpath(p if os.path.isabs(p) else os.path.join(wd, p))
    ql, wl = os.path.normcase(q), os.path.normcase(wd)
    if ql != wl and not ql.startswith(wl + os.sep):
        raise ValueError("路径不在工作目录内: %s" % path)
    return q


_AI_ARG_ALIASES = {
    "path": ("path", "file_path", "filepath", "filename", "file_name", "file", "target"),
    "content": ("content", "contents", "text", "data", "file_content"),
    "old_string": ("old_string", "old_str", "old", "search"),
    "new_string": ("new_string", "new_str", "new", "replace"),
    "command": ("command", "cmd", "shell_command"),
    "start_line": ("start_line", "start", "offset"),
    "end_line": ("end_line", "end", "limit"),
    "question": ("question", "query", "prompt"),
}


def _ai_norm_args(a):
    """模型常把 path/content 等参数换成别的键名,这里统一归一化。"""
    if not isinstance(a, dict):
        return {}
    out = dict(a)
    for canon, keys in _AI_ARG_ALIASES.items():
        if out.get(canon) not in (None, ""):
            continue
        for k in keys:
            if isinstance(out.get(k), (str, int, float)) and str(out[k]).strip():
                out[canon] = out[k]
                break
    if isinstance(out.get("content"), (dict, list)):
        out["content"] = json.dumps(out["content"], ensure_ascii=False)
    return out


def _ai_run_tool(name, a):
    a = _ai_norm_args(a)
    if name == "read_file":
        if not (a.get("path") or "").strip():
            raise ValueError("read_file 缺少 path 参数")
        p = _ai_resolve(a.get("path", ""))
        if not os.path.isfile(p):
            raise ValueError("文件不存在: %s" % a.get("path"))
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        s = max(1, int(a.get("start_line") or 1))
        e = min(len(lines), int(a.get("end_line") or (s + 399)))
        out = "".join("%5d  %s" % (i, lines[i - 1]) for i in range(s, e + 1))
        return out[:20000] or "(空文件)"
    if name == "list_dir":
        p = _ai_resolve(a.get("path") or ".")
        items = []
        for n in sorted(os.listdir(p))[:200]:
            items.append(n + ("/" if os.path.isdir(os.path.join(p, n)) else ""))
        return "\n".join(items) or "(空目录)"
    if name == "write_file":
        if not (a.get("path") or "").strip():
            raise ValueError("write_file 缺少 path 参数")
        p = _ai_resolve(a.get("path", ""))
        if os.path.isdir(p):
            raise ValueError("path 是目录,请带上文件名: %s" % a.get("path"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(a.get("content") or "")
        return "已写入 %d 字节" % len((a.get("content") or "").encode("utf-8"))
    if name == "edit_file":
        if not (a.get("path") or "").strip():
            raise ValueError("edit_file 缺少 path 参数")
        p = _ai_resolve(a.get("path", ""))
        old = a.get("old_string") or ""
        new = a.get("new_string") or ""
        if not old:
            raise ValueError("old_string 不能为空")
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
        if old not in text:
            raise ValueError("文件里找不到 old_string")
        cnt = text.count(old)
        text = text.replace(old, new, -1 if a.get("replace_all") else 1)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        return "已替换 %d 处" % (cnt if a.get("replace_all") else 1)
    if name == "mkdir":
        if not (a.get("path") or "").strip():
            raise ValueError("mkdir 缺少 path 参数")
        p = _ai_resolve(a.get("path", ""))
        os.makedirs(p, exist_ok=True)
        return "已创建目录"
    if name == "shell":
        cmd = a.get("command") or ""
        if not cmd.strip():
            raise ValueError("command 不能为空")
        wd = _ai_workdir()
        t = min(120, max(1, int(a.get("timeout") or 60)))
        r = subprocess.run(cmd, shell=True, cwd=wd, capture_output=True, timeout=t,
                           creationflags=0x08000000)
        out = ((r.stdout or b"").decode("utf-8", "replace")
               + (r.stderr or b"").decode("utf-8", "replace"))
        return (("exit=%d\n" % r.returncode) + out)[:20000] or "(无输出)"
    if name == "ask_user":
        return _ai_ask(a.get("question") or "")
    raise ValueError("未知工具: %s" % name)


def _ai_ask(question):
    ev = threading.Event()
    ai_state["question"] = question or "(问题为空)"
    ai_state["answer"] = None
    ai_state["answer_event"] = ev
    _ai_set("question", "等待回答")
    while not _ai_stop.is_set():
        if ev.wait(0.2):
            ans = ai_state.get("answer") or ""
            ai_state["question"] = None
            ai_state["answer_event"] = None
            ai_state["output"] = ""
            _ai_set("thinking", "正在思考")
            return ans
    ai_state["question"] = None
    ai_state["answer_event"] = None
    raise RuntimeError("已停止")


def ai_submit_answer(text):
    ev = ai_state.get("answer_event")
    if ev is None or ai_state.get("question") is None:
        return False
    ai_state["answer"] = text
    ev.set()
    return True


def _tools_unsupported(body):
    low = (body or "").lower()
    return "tool" in low and any(w in low for w in
                                 ("support", "unsupported", "invalid", "不支持"))


def _ai_chat(messages):
    global _ai_tools_ok
    key = ai_api_key()
    msgs = list(messages)
    payload = {
        "model": cfg.get("ai_model") or "Qwen/Qwen2.5-7B-Instruct",
        "messages": msgs,
        "temperature": 0.3,
        "stream": True,
    }
    if _ai_tools_ok:
        payload["tools"] = AI_TOOLS
        payload["tool_choice"] = "auto"
    elif len(msgs) > 1:
        msgs[0] = {"role": "system",
                   "content": (msgs[0].get("content") or "") + _AI_TEXT_TOOL_HINT}
    req = urllib.request.Request(
        AI_BASE_URL, json.dumps(payload).encode("utf-8"),
        {"Authorization": "Bearer " + key,
         "Content-Type": "application/json",
         "Accept": "text/event-stream"})
    content = ""
    calls = {}
    try:
        raw_stream = urllib.request.urlopen(req, timeout=180)
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        if e.code == 400 and _ai_tools_ok and _tools_unsupported(body):
            _ai_tools_ok = False
            return _ai_chat(messages)
        raise RuntimeError("HTTP %d %s" % (e.code, body))
    with raw_stream as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                obj = json.loads(data)
            except ValueError:
                continue
            if obj.get("error"):
                raise RuntimeError(str(obj["error"]))
            for ch in obj.get("choices") or []:
                d = ch.get("delta") or {}
                if d.get("content"):
                    content += d["content"]
                    ai_state["mode"] = "output"
                    ai_state["activity"] = "正在输出"
                    ai_state["output"] = content
                    _ai_touch()
                for tc in d.get("tool_calls") or []:
                    ent = calls.setdefault(tc.get("index", 0),
                                           {"id": "", "name": "", "arguments": ""})
                    if tc.get("id"):
                        ent["id"] = tc["id"]
                    fn = tc.get("function") or {}
                    if fn.get("name") and not ent["name"]:
                        ent["name"] = fn["name"]
                    arg = fn.get("arguments")
                    if isinstance(arg, dict):
                        arg = json.dumps(arg, ensure_ascii=False)
                    if arg:
                        if not ent["arguments"]:
                            ent["arguments"] = arg
                        else:
                            merged = ent["arguments"] + arg
                            try:
                                json.loads(merged, strict=False)
                                ent["arguments"] = merged
                            except ValueError:
                                # 有的提供方每个分片都重发完整参数;
                                # 注意 ":"、"." 这类片段本身也是合法 JSON 标量,不能当完整参数
                                try:
                                    v = json.loads(arg, strict=False)
                                except ValueError:
                                    v = None
                                ent["arguments"] = arg if isinstance(v, dict) else merged
                    if ent["name"] and ai_state["mode"] != "tool":
                        _ai_set("tool", "正在调用 %s 工具" % ent["name"])
    return content, [calls[k] for k in sorted(calls)]


def _ai_remember(prompt, answer):
    """记录一轮完成的对话,供后续请求携带上下文。"""
    _ai_history.append({"role": "user", "content": prompt})
    _ai_history.append({"role": "assistant", "content": answer})
    total = sum(len(m["content"]) for m in _ai_history)
    while len(_ai_history) > 2 and total > _AI_HISTORY_MAX_CHARS:
        total -= len(_ai_history[0]["content"]) + len(_ai_history[1]["content"])
        del _ai_history[:2]


def _ai_worker(prompt):
    ai_log("你: " + prompt)
    wd = _ai_workdir() or os.getcwd()
    messages = [{"role": "system", "content": AI_SYSTEM.format(wd=wd)}]
    messages.extend(_ai_history)
    messages.append({"role": "user", "content": prompt})
    answer = ""
    try:
        for _ in range(AI_MAX_STEPS):
            if _ai_stop.is_set():
                break
            _ai_set("thinking", "正在思考")
            content, calls = _ai_chat(messages)
            if not calls:
                text, calls = _parse_text_tool_calls(content or "")
                if not calls:
                    text = _strip_tool_junk(content or "")
                    if text:
                        ai_log("AI: " + text)
                        answer = text
                    break
                content = text
            else:
                weak = any(not _parse_tool_args(c["arguments"] or "")
                           for c in calls)
                if weak and content and "<tool_call>" in content:
                    text2, tcalls2 = _parse_text_tool_calls(content)
                    if tcalls2:
                        calls = tcalls2
                        content = text2
                content = _strip_tool_junk(content)
            tc_list = [{"id": c["id"] or ("call_%d" % i), "type": "function",
                        "function": {"name": c["name"],
                                     "arguments": c["arguments"] or "{}"}}
                       for i, c in enumerate(calls)]
            if _ai_tools_ok:
                messages.append({"role": "assistant", "content": content or "",
                                 "tool_calls": tc_list})
            else:
                shown = (content or "").strip()
                if not shown:
                    shown = "".join(
                        "<tool_call>%s</tool_call>" % json.dumps(
                            {"name": t["function"]["name"],
                             "arguments": _parse_tool_args(
                                 t["function"]["arguments"])},
                            ensure_ascii=False)
                        for t in tc_list)
                messages.append({"role": "assistant", "content": shown})
            stopped = False
            for c in tc_list:
                if _ai_stop.is_set():
                    stopped = True
                    break
                name = c["function"]["name"]
                _ai_set("tool", "正在调用 %s 工具" % name)
                ai_log("→ %s" % name)
                args = _parse_tool_args(c["function"]["arguments"] or "{}")
                try:
                    result = _ai_run_tool(name, args)
                except Exception as e:
                    result = "错误: %s" % e
                    ai_log("✗ %s: %s" % (name, e))
                if _ai_tools_ok:
                    messages.append({"role": "tool", "tool_call_id": c["id"],
                                     "content": result})
                else:
                    messages.append({"role": "user",
                                     "content": "工具 %s 返回:\n%s" % (name, result)})
            if stopped:
                break
        else:
            ai_log("AI: 已达到最大步骤数,任务中断")
        if answer and not _ai_stop.is_set():
            _ai_remember(prompt, answer)
    except Exception as e:
        ai_log("错误: %s" % e)
    finally:
        ai_state["output"] = ""
        if not _ai_stop.is_set():
            _ai_set("idle", "空闲")
            ai_state["done"] = True
        _ai_touch()


def start_ai_job(prompt):
    global _ai_thread
    ai_state["done"] = False
    step_queue[:] = [it for it in step_queue if not it.get("ai_done")]
    if bar_cur is not None and bar_cur.get("ai_done") \
            and state in ("bar_open", "bar_show"):
        bar_cur["time"] = 0.0
    _ai_stop.clear()
    _ai_thread = threading.Thread(target=_ai_worker, args=(prompt,), daemon=True)
    _ai_thread.start()


def stop_ai_job():
    global ai_q_auto_open
    if input_popup is not None:
        close_text_input(commit=False)
    _ai_stop.set()
    ev = ai_state.get("answer_event")
    if ev is not None:
        ev.set()
    ai_state["question"] = None
    ai_state["answer_event"] = None
    ai_state["output"] = ""
    ai_state["mode"] = "idle"
    ai_state["activity"] = "空闲"
    ai_state["done"] = False
    ai_q_auto_open = False
    _ai_touch()


def _ai_panel_layout():
    return bool(cfg.get("ai_coder")) and (
        ai_panel or ai_state["mode"] != "idle" or bool(ai_state["question"]))


def choose_workdir():
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.askdirectory(title="选择 AI 工作目录")
        root.destroy()
    except Exception:
        return
    if path:
        cfg["ai_workdir"] = os.path.normpath(path)
        apply_config_change()


AI_BAR = {"cond": None, "steps": [], "prev": None, "loop": True,
          "live": False, "ai": True}


def _ai_bar_text():
    st = ai_state
    if st["question"]:
        return "AI 工作中...", "等待回答"
    if st["mode"] == "idle":
        return "AI 空闲中...", "空闲"
    return "AI 工作中...", st["activity"]


def _tick_ai_bar(now_dt):
    global bar_cur, bar_px_w, scene
    live = bool(cfg.get("ai_coder")) and (
        ai_state["mode"] != "idle" or bool(ai_state["question"]))
    AI_BAR["live"] = live
    if ai_state.get("done"):
        ai_state["done"] = False
        if cfg.get("ai_coder") and state != "info" and len(step_queue) < 10:
            step_queue.append({"part1": "AI已完成...", "part2": "完成！",
                               "time": 4.0, "ai_done": True})
            _ai_touch()
    ent = None
    if bar_cur is not None and bar_cur.get("loop") is AI_BAR \
            and (state in _BAR_STATES or bar_pending is bar_cur):
        ent = bar_cur
        ent["live"] = live
    if not live:
        step_queue[:] = [it for it in step_queue if it.get("loop") is not AI_BAR]
        return ent is not None and ent is bar_cur and state in _BAR_STATES
    p1, p2 = _ai_bar_text()
    if ent is None:
        for it in step_queue:
            if it.get("loop") is AI_BAR:
                ent = it
                break
    if ent is None:
        step_queue.append({"loop": AI_BAR, "part1": p1, "part2": p2,
                           "time": None, "live": True})
        return False
    if ent["part1"] != p1 or ent["part2"] != p2:
        ent["part1"], ent["part2"] = p1, p2
        if ent is bar_cur:
            _sync_cur_bar_geom(ent)
            if state == "bar_show":
                scene = ((scr_w - bar_px_w) // 2, margin_px, bar_px_w,
                         bar_px_h, bar_r_px, "bar", 1.0)
        return True
    return False


# ---------------- Dysland 语言 ----------------
#
#   # 注释
#   launguage [dysland]      指定语言(可选,目前只支持 dysland)
#   name:整点报时             名称(必填)
#   when [条件] { ... }       条件成立时执行(条件为 C++ 风格表达式)
#   step1 { part1 = ... part2 = ... time = 秒 }
#                            圆点 -> 长条,part1 居左 / part2 居右,显示 time 秒
#   step2 { long = 宽 high = 高 time = 秒 code { HTML } }
#                            圆点位置弹出 宽 x 高 卡片,内置 HTML/CSS 渲染,强制白字黑底
#                            代码中可使用 {cpu} {memory} {net_up} {net_down}
#                            {time_hour} {time_minute} {time_second} 系统变量(见 STD.MD)
# 变量: time.hour / time.minute / time.second,均为两位数字符串
# 长条宽度 = max(文本宽度(part1), 文本宽度(part2)) * 2 + 圆点直径
# 一份源码可以写多个插件,插件之间用独占一行的 --- 分隔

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
        return subst_placeholders(node[1], now_dt)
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
        st = {"kind": "step1"}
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

    def _raw_braces(self):
        self._skip()
        if self._eof() or self.s[self.i] != "{":
            raise ValueError("缺少 '{'")
        start = self.i + 1
        depth = 1
        j = start
        while j < self.n:
            c = self.s[j]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    raw = self.s[start:j]
                    self.i = j + 1
                    return raw
            j += 1
        raise ValueError("code 块未闭合")

    def _parse_step2(self):
        self._expect("{")
        st = {"kind": "step2"}
        code = None
        while True:
            self._skip()
            if self._eof():
                raise ValueError("step2 未闭合")
            if self.s[self.i] == "}":
                self.i += 1
                break
            key = self._word()
            if key == "code":
                code = self._raw_braces()
                continue
            self._skip()
            if self._eof() or self.s[self.i] != "=":
                raise ValueError("缺少 '='")
            self.i += 1
            line = self._rest_of_line().strip()
            if key not in ("long", "high", "time"):
                raise ValueError("step2 中未知字段: %s" % key)
            st[key] = _ExprParser(line).parse()
        if "long" not in st:
            raise ValueError("step2 缺少 long")
        if "high" not in st:
            raise ValueError("step2 缺少 high")
        if code is None:
            raise ValueError("step2 缺少 code { ... }")
        st["code"] = code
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
            if w == "step1":
                steps.append(self._parse_step())
            elif w == "step2":
                steps.append(self._parse_step2())
            else:
                raise ValueError("%s 中未知指令: %s" % (label, w))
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
                raise ValueError("loop 中缺少 step1 或 step2")
            whens.append({"cond": cond, "steps": steps, "prev": None,
                          "loop": True, "live": False})
        elif w == "step1":
            whens.append({"cond": ("bool", True), "steps": [p._parse_step()], "prev": False})
        elif w == "step2":
            whens.append({"cond": ("bool", True), "steps": [p._parse_step2()], "prev": False})
        else:
            raise ValueError("未知指令: %s" % w)
    if not name:
        raise ValueError("缺少 name:")
    if not whens:
        raise ValueError("缺少 step1 / step2 或 when 块")
    return {"name": name, "whens": whens}


def split_plugin_source(src):
    """一个源文件可以包含多个插件,插件之间用独占一行的 --- 分隔。"""
    segs = []
    cur = []
    for line in (src or "").splitlines():
        if line.strip() == "---":
            segs.append("\n".join(cur))
            cur = []
        else:
            cur.append(line)
    segs.append("\n".join(cur))
    return segs


def _seg_name(seg):
    m = re.search(r"^[ \t]*name[ \t]*:(.*)$", seg, re.M)
    return m.group(1).strip() if m else ""


def _validate_plugin_source(src):
    """校验整份源文件(含 --- 分隔的多个插件),返回第一个插件名。"""
    segs = [s for s in split_plugin_source(src) if s.strip()]
    if not segs:
        raise ValueError("插件内容为空")
    name = ""
    for seg in segs:
        spec = parse_dysland(seg)
        if not name:
            name = spec["name"]
    return name


def reload_plugins():
    global plugins_rt, bar_cur, step_queue, bar_pending
    plugins_rt = []
    bar_cur = None
    step_queue = []
    bar_pending = None
    for ci, p in enumerate(cfg["plugins"]):
        src = p.get("source", "")
        for k, seg in enumerate(split_plugin_source(src)):
            if not seg.strip():
                continue
            try:
                prog = parse_dysland(seg)
                prog["type"] = p.get("type", "custom")
                prog["url"] = p.get("url", "")
                prog["cfg_index"] = ci
                prog["seg_index"] = k
                for w in prog.get("whens", []):
                    w["uses_stopwatch"] = "{stopwatch_" in src
                plugins_rt.append(prog)
            except ValueError as e:
                plugins_rt.append({"name": _seg_name(seg) or p.get("name") or "无效插件",
                                   "whens": [], "type": p.get("type", "custom"),
                                   "error": str(e), "cfg_index": ci, "seg_index": k})


def delete_plugin_at(idx):
    """删除列表中第 idx 个插件;同一份源文件里的其他插件保留。"""
    if not (0 <= idx < len(plugins_rt)):
        return False
    ent = plugins_rt[idx]
    ci = ent.get("cfg_index")
    if ci is None or not (0 <= ci < len(cfg["plugins"])):
        return False
    segs = split_plugin_source(cfg["plugins"][ci].get("source", ""))
    k = ent.get("seg_index")
    if k is None or len(segs) <= 1:
        del cfg["plugins"][ci]
        return True
    del segs[k]
    rest = [s.strip("\n") for s in segs if s.strip()]
    if not rest:
        del cfg["plugins"][ci]
    else:
        cfg["plugins"][ci]["source"] = "\n---\n".join(rest)
    return True


def _loop_bar_text(w, now_dt):
    """循环体的文本内容;step2 卡片没有文本时返回空串。"""
    pl = _loop_bar_payload(w, now_dt)
    return pl.get("part1", ""), pl.get("part2", "")


def _bar_width_for(p1, p2):
    px = max(1, round(15 * dpi_f))
    tw = max(measure_text_px(p1, px), measure_text_px(p2, px))
    tw += round(28 * dpi_f)
    return int(min(scr_w - round(40 * dpi_f), max(dot_px * 2, tw * 2 + dot_px)))


# ---------------- step2 HTML 渲染(强制白字黑底) ----------------

_HTML_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
              "link", "meta", "param", "source", "track", "wbr"}
_HTML_BLOCK_TAGS = {
    "html", "body", "div", "p", "h1", "h2", "h3", "h4", "h5", "h6",
    "ul", "ol", "li", "section", "article", "header", "footer", "main",
    "nav", "aside", "blockquote", "pre", "hr", "table", "thead", "tbody",
    "tfoot", "tr", "td", "th", "form", "fieldset", "figure", "figcaption",
    "center", "dl", "dt", "dd",
}
_HTML_HIDDEN_TAGS = {"style", "script", "head", "title", "meta", "link",
                     "noscript", "template"}
_HTML_BORDER_ALPHA = 0x66


class _HtmlNode:
    __slots__ = ("tag", "attrs", "children", "parent", "text", "style")

    def __init__(self, tag, attrs=None, text=None, parent=None):
        self.tag = tag
        self.attrs = attrs or {}
        self.children = []
        self.parent = parent
        self.text = text
        self.style = None


class _DomBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _HtmlNode("#root")
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        tag = (tag or "").lower()
        ad = {}
        for k, v in attrs:
            if k:
                ad[k.lower()] = v if v is not None else ""
        node = _HtmlNode(tag, ad, parent=self.cur)
        self.cur.children.append(node)
        if tag == "li" and self.cur.tag in ("ul", "ol"):
            node.children.append(_HtmlNode("#text", text="\u2022 ", parent=node))
        if tag not in _HTML_VOID:
            self.cur = node

    def handle_startendtag(self, tag, attrs):
        tag = (tag or "").lower()
        ad = {}
        for k, v in attrs:
            if k:
                ad[k.lower()] = v if v is not None else ""
        self.cur.children.append(_HtmlNode(tag, ad, parent=self.cur))

    def handle_endtag(self, tag):
        tag = (tag or "").lower()
        if tag in _HTML_VOID:
            return
        node = self.cur
        while node is not None and node is not self.root:
            if node.tag == tag:
                self.cur = node.parent
                return
            node = node.parent

    def handle_data(self, data):
        if data:
            self.cur.children.append(_HtmlNode("#text", text=data, parent=self.cur))

    def handle_comment(self, data):
        pass


def _html_css_decls(text):
    out = {}
    for part in (text or "").split(";"):
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        k = k.strip().lower()
        v = v.strip()
        if not k:
            continue
        if v.lower().endswith("!important"):
            v = v[:-10].strip()
        out[k] = v
    return out


def _html_css_specificity(sel):
    ids = len(re.findall(r"#[A-Za-z0-9_-]+", sel))
    classes = len(re.findall(r"\.[A-Za-z0-9_-]+", sel)) + len(re.findall(r"\[[^\]]*\]", sel))
    tags = 0
    for part in re.split(r"[\s>+~]+", sel):
        p = re.sub(r"#[A-Za-z0-9_-]+|\.[A-Za-z0-9_-]+|\[[^\]]*\]", "", part).strip()
        if re.match(r"^[A-Za-z][A-Za-z0-9_-]*$", p) and p != "*":
            tags += 1
    return ids * 100 + classes * 10 + tags


def _html_css_rules(css_text):
    css_text = re.sub(r"/\*.*?\*/", "", css_text or "", flags=re.S)
    rules = []
    order = 0
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css_text):
        decls = _html_css_decls(m.group(2))
        if not decls:
            continue
        for sel in m.group(1).split(","):
            sel = sel.strip()
            if not sel:
                continue
            sel = re.sub(r"::?[A-Za-z0-9_-]+(\([^)]*\))?", "", sel).strip()
            if not sel:
                continue
            rules.append((sel, _html_css_specificity(sel), order, decls))
            order += 1
    return rules


def _html_sel_match(node, sel):
    tokens = re.findall(r">|[^\s>]+", sel)
    if not tokens:
        return False

    def simple(n, s):
        if s == "*":
            return True
        m = re.match(r"^([A-Za-z][A-Za-z0-9_-]*)", s)
        if m:
            if n.tag != m.group(1).lower():
                return False
            s = s[m.end():]
        for cls in re.findall(r"\.([A-Za-z0-9_-]+)", s):
            if cls not in (n.attrs.get("class") or "").split():
                return False
        for idv in re.findall(r"#([A-Za-z0-9_-]+)", s):
            if (n.attrs.get("id") or "").strip() != idv:
                return False
        return True

    if tokens[-1] == ">" or not simple(node, tokens[-1]):
        return False
    cur = node
    idx = len(tokens) - 2
    while idx >= 0:
        if tokens[idx] == ">":
            idx -= 1
            if idx < 0:
                return False
            par = cur.parent
            if par is None or par.tag == "#root" or not simple(par, tokens[idx]):
                return False
            cur = par
            idx -= 1
        else:
            anc = cur.parent
            found = False
            while anc is not None and anc.tag != "#root":
                if simple(anc, tokens[idx]):
                    cur = anc
                    found = True
                    break
                anc = anc.parent
            if not found:
                return False
            idx -= 1
    return True


def _html_px(v, fs, f, pct_ref=None):
    if v is None:
        return None
    v = str(v).strip().lower()
    m = re.match(r"^(-?\d*\.?\d+)\s*(px|pt|em|rem|%)?$", v)
    if not m:
        return None
    num = float(m.group(1))
    unit = m.group(2) or ""
    if unit == "px" or unit == "":
        return num * f
    if unit == "pt":
        return num * f * 96.0 / 72.0
    if unit == "em":
        return num * fs
    if unit == "rem":
        return num * 14.0 * f
    if unit == "%":
        return None if pct_ref is None else pct_ref * num / 100.0
    return None


def _html_dim_spec(v, fs, f):
    v = (v or "").strip().lower()
    if not v or v in ("auto", "none", "inherit", "initial", "unset"):
        return None
    m = re.match(r"^(-?\d*\.?\d+)\s*(px|pt|em|rem|%)?$", v)
    if not m:
        return None
    num = float(m.group(1))
    unit = m.group(2) or ""
    if unit == "%":
        return ("pct", max(0.0, num))
    if unit in ("px", ""):
        return ("px", max(0.0, num * f))
    if unit == "pt":
        return ("px", max(0.0, num * f * 96.0 / 72.0))
    if unit == "em":
        return ("px", max(0.0, num * fs))
    if unit == "rem":
        return ("px", max(0.0, num * 14.0 * f))
    return None


def _html_font_px(v, parent_fs, f):
    v = (v or "").strip().lower()
    kw = {"xx-small": 9.0, "x-small": 10.0, "small": 13.0, "medium": 16.0,
          "large": 18.0, "x-large": 24.0, "xx-large": 32.0}
    if v in kw:
        return max(5.0, round(kw[v] * f))
    px = _html_px(v, parent_fs, f, pct_ref=parent_fs)
    if px is None:
        return None
    return max(5.0, min(round(px), 400.0))


def _html_box_sides(v, fs, f, pct_ref=None):
    toks = (v or "").split()
    vals = []
    for t in toks[:4]:
        px = _html_px(t, fs, f, pct_ref=pct_ref)
        vals.append(max(0.0, px) if px is not None else 0.0)
    if not vals:
        return None
    if len(vals) == 1:
        return [vals[0]] * 4
    if len(vals) == 2:
        return [vals[0], vals[1], vals[0], vals[1]]
    if len(vals) == 3:
        return [vals[0], vals[1], vals[2], vals[1]]
    return vals


def _html_border_px(v, fs, f):
    v = (v or "").strip().lower()
    toks = v.split()
    if not toks or "none" in toks or "hidden" in toks:
        return 0.0
    kw = {"thin": 1.0, "medium": 2.0, "thick": 3.0}
    for tok in toks:
        if tok in kw:
            return kw[tok] * f
        px = _html_px(tok, fs, f)
        if px is not None:
            return max(0.0, px)
    if any(k in toks for k in ("solid", "dashed", "dotted", "double")):
        return max(1.0, round(1.0 * f))
    return 0.0


def _html_apply_decls(st, decls, parent_fs, f):
    for prop, val in decls.items():
        prop = (prop or "").strip().lower()
        v = (val or "").strip().lower()
        if not prop or not v or prop.startswith("--"):
            continue
        if prop in ("color", "background", "background-color", "background-image",
                    "box-shadow", "text-shadow", "-webkit-text-fill-color",
                    "opacity", "filter", "text-fill-color", "outline-color"):
            # 强制白字黑底: 忽略自定义颜色/背景/阴影
            continue
        if prop == "display":
            d = v.split()[0]
            if d == "none":
                st["display"] = "none"
            elif d in ("flex", "inline-flex"):
                st["display"] = "flex"
            elif d in ("inline", "inline-block", "inline-table"):
                st["display"] = "inline"
            else:
                st["display"] = "block"
        elif prop == "flex-direction":
            st["flex_dir"] = "column" if v.startswith("column") else "row"
        elif prop == "justify-content":
            j = v.split()[0]
            j = {"start": "flex-start", "left": "flex-start",
                 "end": "flex-end", "right": "flex-end"}.get(j, j)
            st["justify"] = j
        elif prop == "align-items":
            a = v.split()[0]
            a = {"start": "flex-start", "end": "flex-end"}.get(a, a)
            st["align_items"] = a
        elif prop in ("gap", "row-gap", "column-gap"):
            g = _html_px(v.split()[0], st["fs"], f)
            if g is not None:
                st["gap"] = max(0.0, g)
        elif prop == "flex":
            parts = v.split()
            if parts and parts[0] == "none":
                st["grow"] = 0.0
            elif parts and parts[0] != "auto":
                if re.match(r"^\d+(\.\d+)?$", parts[0]):
                    st["grow"] = max(0.0, float(parts[0]))
                else:
                    spec = _html_dim_spec(parts[0], st["fs"], f)
                    if spec is not None:
                        st["width"] = spec
                for tok in parts[1:]:
                    spec = _html_dim_spec(tok, st["fs"], f)
                    if spec is not None and st["width"] is None:
                        st["width"] = spec
        elif prop == "flex-grow":
            try:
                st["grow"] = max(0.0, float(v))
            except ValueError:
                pass
        elif prop == "font-size":
            px = _html_font_px(v, parent_fs, f)
            if px is not None:
                st["fs"] = px
        elif prop == "font-weight":
            if v in ("bold", "bolder"):
                st["bold"] = True
            elif v in ("normal", "lighter"):
                st["bold"] = False
            else:
                try:
                    st["bold"] = float(v) >= 600
                except ValueError:
                    pass
        elif prop == "font-style":
            st["italic"] = v.startswith("italic") or v.startswith("oblique")
        elif prop in ("text-decoration", "text-decoration-line"):
            if "none" in v:
                st["underline"] = False
                st["strike"] = False
            if "underline" in v:
                st["underline"] = True
            if "line-through" in v:
                st["strike"] = True
        elif prop == "text-align":
            a = v.split()[0]
            a = {"start": "left", "end": "right"}.get(a, a)
            if a in ("left", "center", "right", "justify"):
                st["align"] = a
        elif prop == "white-space":
            ws = v.split()[0]
            if ws in ("pre", "pre-wrap", "pre-line", "nowrap", "normal"):
                st["ws"] = "pre-wrap" if ws == "pre-line" else ws
        elif prop in ("padding", "margin"):
            sides = _html_box_sides(v, st["fs"], f)
            if sides is not None:
                st["pad" if prop == "padding" else "margin"] = sides
        elif prop in ("padding-top", "padding-right", "padding-bottom", "padding-left"):
            px = _html_px(v, st["fs"], f)
            if px is not None:
                idx = ("padding-top", "padding-right", "padding-bottom",
                       "padding-left").index(prop)
                st["pad"][idx] = max(0.0, px)
        elif prop in ("margin-top", "margin-right", "margin-bottom", "margin-left"):
            px = _html_px(v, st["fs"], f)
            if px is not None:
                idx = ("margin-top", "margin-right", "margin-bottom",
                       "margin-left").index(prop)
                st["margin"][idx] = max(0.0, px)
        elif prop == "border":
            w = _html_border_px(v, st["fs"], f)
            st["border"] = [w, w, w, w]
        elif prop in ("border-top", "border-right", "border-bottom", "border-left"):
            w = _html_border_px(v, st["fs"], f)
            idx = ("border-top", "border-right", "border-bottom",
                   "border-left").index(prop)
            st["border"][idx] = w
        elif prop == "border-width":
            sides = _html_box_sides(v, st["fs"], f)
            if sides is not None:
                st["border"] = sides
        elif prop == "border-radius":
            tok = v.split()[0]
            if tok.endswith("%"):
                st["radius"] = 9999.0
            else:
                px = _html_px(tok, st["fs"], f)
                if px is not None:
                    st["radius"] = max(0.0, px)
        elif prop == "line-height":
            if re.match(r"^\d+(\.\d+)?$", v):
                st["lh"] = ("mul", max(0.5, float(v)))
            else:
                px = _html_px(v, st["fs"], f, pct_ref=st["fs"])
                if px is not None:
                    st["lh"] = ("px", max(1.0, px))
        elif prop in ("width", "height"):
            spec = _html_dim_spec(v, st["fs"], f)
            if spec is not None:
                st[prop] = spec
            elif v in ("auto", "none"):
                st[prop] = None


def _html_base_style(f):
    return {
        "display": "block",
        "fs": round(14.0 * f),
        "bold": False, "italic": False, "underline": False, "strike": False,
        "align": "left", "ws": "normal",
        "pad": [0.0, 0.0, 0.0, 0.0], "margin": [0.0, 0.0, 0.0, 0.0],
        "border": [0.0, 0.0, 0.0, 0.0], "radius": 0.0,
        "width": None, "height": None, "lh": None, "grow": 0.0,
        "flex_dir": "row", "justify": "flex-start",
        "align_items": "stretch", "gap": 0.0,
    }


def _html_compute_style(node, parent, rules, f, base_style):
    tag = node.tag
    p = parent or base_style
    parent_fs = p.get("fs", 14.0 * f)
    st = {
        "display": "block" if tag in _HTML_BLOCK_TAGS else "inline",
        "fs": parent_fs,
        "bold": bool(p.get("bold", False)),
        "italic": bool(p.get("italic", False)),
        "underline": bool(p.get("underline", False)),
        "strike": bool(p.get("strike", False)),
        "align": p.get("align", "left"),
        "ws": p.get("ws", "normal"),
        "pad": [0.0, 0.0, 0.0, 0.0],
        "margin": [0.0, 0.0, 0.0, 0.0],
        "border": [0.0, 0.0, 0.0, 0.0],
        "radius": 0.0,
        "width": None,
        "height": None,
        "lh": p.get("lh"),
        "grow": 0.0,
        "flex_dir": "row",
        "justify": "flex-start",
        "align_items": "stretch",
        "gap": 0.0,
    }
    if tag in _HTML_HIDDEN_TAGS:
        st["display"] = "none"
    if tag in ("b", "strong", "dt"):
        st["bold"] = True
    if tag in ("i", "em", "cite", "var"):
        st["italic"] = True
    if tag in ("u", "ins"):
        st["underline"] = True
    if tag in ("s", "del", "strike"):
        st["strike"] = True
    if tag == "small":
        st["fs"] = max(5.0, round(parent_fs * 0.85))
    if tag == "big":
        st["fs"] = max(5.0, round(parent_fs * 1.2))
    if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
        st["bold"] = True
        st["fs"] = round({"h1": 24, "h2": 21, "h3": 18, "h4": 16,
                          "h5": 14, "h6": 13}[tag] * f)
        st["margin"] = [6.0 * f, 0.0, 6.0 * f, 0.0]
    elif tag == "p":
        st["margin"] = [4.0 * f, 0.0, 4.0 * f, 0.0]
    elif tag in ("ul", "ol"):
        st["pad"] = [0.0, 0.0, 0.0, 16.0 * f]
        st["margin"] = [2.0 * f, 0.0, 2.0 * f, 0.0]
    elif tag == "li":
        st["margin"] = [1.0 * f, 0.0, 1.0 * f, 0.0]
    elif tag == "blockquote":
        st["pad"] = [0.0, 0.0, 0.0, 10.0 * f]
        st["margin"] = [4.0 * f, 0.0, 4.0 * f, 0.0]
    elif tag == "pre":
        st["ws"] = "pre"
        st["margin"] = [4.0 * f, 0.0, 4.0 * f, 0.0]
    elif tag == "hr":
        st["margin"] = [4.0 * f, 0.0, 4.0 * f, 0.0]
    elif tag == "tr":
        st["display"] = "flex"
        st["flex_dir"] = "row"
    elif tag in ("td", "th"):
        st["display"] = "block"
        st["grow"] = 1.0
        st["pad"] = [2.0 * f, 4.0 * f, 2.0 * f, 4.0 * f]
        if tag == "th":
            st["bold"] = True
    elif tag in ("html", "body", "table", "thead", "tbody", "tfoot"):
        st["display"] = "block"
    if tag == "center":
        st["align"] = "center"
    matched = []
    for sel, spec, order, decls in rules:
        if _html_sel_match(node, sel):
            matched.append((spec, order, decls))
    matched.sort(key=lambda x: (x[0], x[1]))
    for _spec, _order, decls in matched:
        _html_apply_decls(st, decls, parent_fs, f)
    inline = node.attrs.get("style")
    if inline:
        _html_apply_decls(st, _html_css_decls(inline), parent_fs, f)
    st["fs"] = max(5.0, min(400.0, round(float(st["fs"]))))
    return st


def _html_compute_styles(node, parent_style, rules, f, base_style):
    for c in node.children:
        if c.tag == "#text":
            continue
        c.style = _html_compute_style(c, parent_style, rules, f, base_style)
        _html_compute_styles(c, c.style, rules, f, base_style)


class _HtmlCtx:
    __slots__ = ("card_w", "card_h", "f", "ops", "cache")

    def __init__(self, card_w, card_h):
        self.card_w = float(card_w)
        self.card_h = float(card_h)
        self.f = dpi_f
        self.ops = []
        self.cache = {}

    def mw(self, text, px, style=0):
        key = (text, int(px), style)
        v = self.cache.get(key)
        if v is None:
            v = measure_text_px(text, max(1, int(px)), style)
            self.cache[key] = v
        return v


def _html_font_bits(st):
    bits = 0
    if st.get("bold"):
        bits |= 1
    if st.get("italic"):
        bits |= 2
    if st.get("underline"):
        bits |= 4
    if st.get("strike"):
        bits |= 8
    return bits


def _html_norm_text(text, ws):
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    if ws in ("pre", "pre-wrap"):
        return text.replace("\t", "    ")
    return re.sub(r"\s+", " ", text)


def _html_collect_runs(nodes, parent_style):
    runs = []

    def walk(n, st):
        if n.tag == "#text":
            ws = st.get("ws", "normal")
            txt = _html_norm_text(n.text, ws)
            if txt:
                runs.append((txt, st, False))
            return
        if n.tag == "br":
            runs.append(("\n", st, True))
            return
        if n.tag in ("img", "hr", "meta", "link", "input"):
            return
        nst = n.style if n.style is not None else st
        if nst.get("display") == "none":
            return
        for c in n.children:
            walk(c, nst)

    for n in nodes:
        if n.tag == "#text":
            ws = parent_style.get("ws", "normal")
            txt = _html_norm_text(n.text, ws)
            if txt:
                runs.append((txt, parent_style, False))
        else:
            nst = n.style
            if nst is None or nst.get("display") == "none":
                continue
            walk(n, nst)
    return runs


def _html_tokenize(runs):
    tokens = []
    cjk = "\\u2E80-\\u9FFF\\uF900-\\uFAFF\\uFF00-\\uFFEF"
    word_re = re.compile("[%s]|[^\\s%s]+" % (cjk, cjk))
    for txt, st, is_br in runs:
        if is_br:
            tokens.append(("br", "", st))
            continue
        ws = st.get("ws", "normal")
        if ws in ("pre", "pre-wrap"):
            buf = ""
            for ch in txt:
                if ch == "\n":
                    if buf:
                        tokens.append(("word", buf, st))
                        buf = ""
                    tokens.append(("br", "", st))
                elif ch == " ":
                    if buf:
                        tokens.append(("word", buf, st))
                        buf = ""
                    tokens.append(("space", " ", st))
                else:
                    buf += ch
            if buf:
                tokens.append(("word", buf, st))
        else:
            for part in re.split(r"( )", txt):
                if not part:
                    continue
                if part == " ":
                    tokens.append(("space", " ", st))
                    continue
                for seg in word_re.findall(part):
                    tokens.append(("word", seg, st))
    return tokens


def _html_run_lh(st):
    lh = st.get("lh")
    if lh is None:
        return st["fs"] * 1.35
    if lh[0] == "mul":
        return st["fs"] * lh[1]
    return lh[1]


def _html_layout_inline(nodes, x, y, max_w, ctx, parent_style):
    runs = _html_collect_runs(nodes, parent_style)
    if not runs:
        return 0.0
    tokens = _html_tokenize(runs)
    if not tokens:
        return 0.0
    max_w = max(1.0, max_w)
    allow_wrap = parent_style.get("ws", "normal") not in ("nowrap", "pre")
    align = parent_style.get("align", "left")
    lines = []
    cur = {"runs": [], "w": 0.0, "h": 0.0}

    def push_run(txt, st, tw, lh):
        if cur["runs"] and cur["runs"][-1][1] is st:
            prev_txt, _pst, prev_w = cur["runs"][-1]
            cur["runs"][-1] = (prev_txt + txt, st, prev_w + tw)
        else:
            cur["runs"].append((txt, st, tw))
        cur["w"] += tw
        if lh > cur["h"]:
            cur["h"] = lh

    def flush():
        while cur["runs"] and cur["runs"][-1][0].strip() == "":
            cur["w"] -= cur["runs"][-1][2]
            cur["runs"].pop()
        cur["w"] = max(0.0, cur["w"])
        lines.append({"runs": cur["runs"], "w": cur["w"], "h": cur["h"]})
        cur["runs"] = []
        cur["w"] = 0.0
        cur["h"] = 0.0

    for kind, text, st in tokens:
        if kind == "br":
            if cur["h"] <= 0:
                cur["h"] = _html_run_lh(st)
            flush()
            continue
        lh = _html_run_lh(st)
        bits = _html_font_bits(st)
        if kind == "space":
            if not cur["runs"] and allow_wrap:
                continue
            tw = ctx.mw(" ", st["fs"], bits)
            if allow_wrap and cur["runs"] and cur["w"] + tw > max_w + 0.01:
                flush()
                continue
            push_run(" ", st, tw, lh)
            continue
        tw = ctx.mw(text, st["fs"], bits)
        if allow_wrap and cur["runs"] and cur["w"] + tw > max_w + 0.01:
            flush()
        if tw <= max_w or not allow_wrap:
            push_run(text, st, tw, lh)
            continue
        piece = ""
        pw = 0.0
        for ch in text:
            cw = ctx.mw(ch, st["fs"], bits)
            if piece and cur["w"] + pw + cw > max_w + 0.01:
                push_run(piece, st, pw, lh)
                piece = ""
                pw = 0.0
                flush()
            piece += ch
            pw += cw
        if piece:
            if allow_wrap and cur["runs"] and cur["w"] + pw > max_w + 0.01:
                flush()
            push_run(piece, st, pw, lh)
    if cur["runs"] or cur["h"] > 0:
        flush()
    if not lines:
        return 0.0
    line_y = y
    for ln in lines:
        lh = ln["h"] if ln["h"] > 0 else parent_style["fs"] * 1.35
        off = 0.0
        if align == "center":
            off = (max_w - ln["w"]) / 2.0
        elif align == "right":
            off = max_w - ln["w"]
        rx = x + max(0.0, off)
        for txt, st, tw in ln["runs"]:
            if not txt:
                continue
            bits = _html_font_bits(st)
            ctx.ops.append(("t", int(round(rx)), int(round(line_y)), int(round(lh)),
                            txt, int(st["fs"]), bits, int(math.ceil(tw)) + 6, 255))
            rx += tw
        line_y += lh
    return line_y - y


def _html_resolve_dim(spec, ref):
    if spec is None:
        return None
    if spec[0] == "px":
        return spec[1]
    if spec[0] == "pct":
        if ref is None:
            return None
        return ref * spec[1] / 100.0
    return None


def _html_shift_ops(ops, s0, s1, dx, dy):
    for i in range(s0, s1):
        op = ops[i]
        if op[0] == "t":
            ops[i] = ("t", op[1] + dx, op[2] + dy, op[3], op[4], op[5],
                      op[6], op[7], op[8])
        elif op[0] == "b":
            ops[i] = ("b", op[1] + dx, op[2] + dy, op[3], op[4], op[5],
                      op[6], op[7])
        elif op[0] == "l":
            ops[i] = ("l", op[1] + dx, op[2] + dy, op[3], op[4], op[5])


def _html_inline_unwrapped_width(nodes, parent_style, ctx):
    runs = _html_collect_runs(nodes, parent_style)
    tokens = _html_tokenize(runs)
    total = 0.0
    cur = 0.0
    for kind, text, st in tokens:
        if kind == "br":
            total = max(total, cur)
            cur = 0.0
            continue
        cur += ctx.mw(text, st["fs"], _html_font_bits(st))
    return max(total, cur)


def _html_intrinsic_width(node, ctx, limit):
    st = node.style
    if st is None or st.get("display") == "none":
        return 0.0
    if st.get("width") is not None:
        v = _html_resolve_dim(st["width"], limit)
        if v is not None:
            return min(max(0.0, v), limit)
    pad, bdr = st["pad"], st["border"]
    extra_x = pad[1] + pad[3] + bdr[1] + bdr[3]
    if node.tag == "#inline":
        max_w = 0.0
        group = []

        def flush_inline():
            nonlocal max_w, group
            if group:
                max_w = max(max_w, _html_inline_unwrapped_width(group, st, ctx))
                group = []

        for c in node.children:
            if c.tag == "#text":
                group.append(c)
                continue
            cst = c.style
            if cst is None or cst.get("display") == "none":
                continue
            if c.tag == "br":
                group.append(c)
                continue
            if cst["display"] in ("block", "flex"):
                flush_inline()
                max_w = max(max_w, _html_intrinsic_width(c, ctx, limit)
                            + cst["margin"][3] + cst["margin"][1])
            else:
                group.append(c)
        flush_inline()
        return min(limit, max_w + extra_x)
    if st["display"] == "flex":
        items = _html_flex_items(node, st)
        inner = 0.0
        if st.get("flex_dir") == "column":
            for it in items:
                ist = it.style
                inner = max(inner, _html_intrinsic_width(it, ctx, limit)
                            + ist["margin"][3] + ist["margin"][1])
        else:
            total = 0.0
            for i, it in enumerate(items):
                ist = it.style
                total += _html_intrinsic_width(it, ctx, limit) \
                    + ist["margin"][3] + ist["margin"][1]
                if i:
                    total += st.get("gap", 0.0)
            inner = total
        return min(limit, inner + extra_x)
    max_w = 0.0
    group = []

    def flush_inline():
        nonlocal max_w, group
        if group:
            max_w = max(max_w, _html_inline_unwrapped_width(group, st, ctx))
            group = []

    for c in node.children:
        if c.tag == "#text":
            group.append(c)
            continue
        cst = c.style
        if cst is None or cst.get("display") == "none":
            continue
        if c.tag == "br":
            group.append(c)
            continue
        if cst["display"] in ("block", "flex"):
            flush_inline()
            max_w = max(max_w, _html_intrinsic_width(c, ctx, limit)
                        + cst["margin"][3] + cst["margin"][1])
        else:
            group.append(c)
    flush_inline()
    return min(limit, max_w + extra_x)


def _html_flex_items(node, st):
    items = []
    group = []

    def mk_anon(nodes):
        anon = _HtmlNode("#inline")
        anon.children = list(nodes)
        ast = dict(st)
        ast.update({"display": "block", "width": None, "height": None,
                    "grow": 0.0, "pad": [0.0, 0.0, 0.0, 0.0],
                    "margin": [0.0, 0.0, 0.0, 0.0],
                    "border": [0.0, 0.0, 0.0, 0.0], "radius": 0.0})
        anon.style = ast
        return anon

    def flush_group():
        nonlocal group
        if group:
            if any((g.tag != "#text" or (g.text or "").strip()) for g in group):
                items.append(mk_anon(group))
            group = []

    for c in node.children:
        if c.tag == "#text":
            group.append(c)
            continue
        cst = c.style
        if cst is None or cst.get("display") == "none":
            continue
        if c.tag in ("br",):
            group.append(c)
            continue
        if c.tag == "hr":
            flush_group()
            continue
        if cst["display"] in ("block", "flex"):
            flush_group()
            items.append(c)
        else:
            group.append(c)
    flush_group()
    return items


def _html_layout_children(node, st, x, y, cw, ctx, definite_h=None):
    kids = node.children
    if st.get("display") == "flex":
        return _html_layout_flex(node, st, kids, x, y, cw, ctx, definite_h)
    cursor = y
    group = []

    def flush_group():
        nonlocal cursor, group
        if group:
            h = _html_layout_inline(group, x, cursor, cw, ctx, st)
            cursor += h
            group = []

    for c in kids:
        if c.tag == "#text":
            group.append(c)
            continue
        cst = c.style
        if cst is None or cst.get("display") == "none":
            continue
        if c.tag == "br":
            group.append(c)
            continue
        if c.tag == "hr":
            flush_group()
            ml, mr = cst["margin"][3], cst["margin"][1]
            mt, mb = cst["margin"][0], cst["margin"][2]
            cursor += mt
            lw = max(1.0, cst["border"][0] if cst["border"][0] > 0 else 1.0 * ctx.f)
            ctx.ops.append(("l", int(round(x + ml)), int(round(cursor)),
                            max(1, int(round(max(0.0, cw - ml - mr)))),
                            int(round(lw)), 0x55))
            cursor += lw + mb
            continue
        if cst["display"] in ("block", "flex"):
            flush_group()
            _ow, oh = _html_layout_element(c, x, cursor, cw, ctx, st)
            cursor += oh
        else:
            group.append(c)
    flush_group()
    return cursor - y


def _html_layout_element(node, x, y, avail_w, ctx, parent_style,
                         forced_w=None, forced_h=None):
    st = node.style
    if st is None or st.get("display") == "none":
        return 0.0, 0.0
    ml, mr = st["margin"][3], st["margin"][1]
    mt, mb = st["margin"][0], st["margin"][2]
    inner_avail = max(0.0, avail_w - ml - mr)
    if forced_w is not None:
        bw = max(0.0, forced_w)
    elif st.get("width") is not None:
        v = _html_resolve_dim(st["width"], avail_w)
        bw = min(max(0.0, v), inner_avail) if v is not None else inner_avail
    else:
        bw = inner_avail
    pad = st["pad"]
    bdr = st["border"]
    bx = x + ml
    by = y + mt
    content_x = bx + bdr[3] + pad[3]
    content_y = by + bdr[0] + pad[0]
    content_w = max(0.0, bw - bdr[1] - bdr[3] - pad[1] - pad[3])
    fixed_bh = None
    if forced_h is not None:
        fixed_bh = max(0.0, forced_h)
    elif st.get("height") is not None:
        v = _html_resolve_dim(st["height"], ctx.card_h)
        if v is not None:
            fixed_bh = max(0.0, v)
    content_h_def = None
    if fixed_bh is not None:
        content_h_def = max(0.0, fixed_bh - bdr[0] - bdr[2] - pad[0] - pad[2])
    if node.tag == "hr":
        lw = max(1.0, bdr[0] if bdr[0] > 0 else 1.0 * ctx.f)
        ctx.ops.append(("l", int(round(content_x)), int(round(content_y)),
                        max(1, int(round(content_w))), int(round(lw)), 0x55))
        content_used_h = lw
    elif node.tag == "br":
        content_used_h = st["fs"] * 1.35
    else:
        content_used_h = _html_layout_children(node, st, content_x, content_y,
                                               content_w, ctx, content_h_def)
    content_h = content_h_def if content_h_def is not None else content_used_h
    bh = bdr[0] + bdr[2] + pad[0] + pad[2] + content_h
    bmax = max(bdr) if bdr else 0.0
    if bmax > 0 and bw > 0 and bh > 0:
        rr = min(st["radius"], bw / 2.0, bh / 2.0)
        ctx.ops.append(("b", int(round(bx)), int(round(by)), int(round(bw)),
                        int(round(bh)), int(round(rr)), int(round(bmax)),
                        _HTML_BORDER_ALPHA))
    return bw + ml + mr, mt + bh + mb


def _html_layout_flex(node, st, kids, x, y, cw, ctx, definite_h=None):
    items = _html_flex_items(node, st)
    if not items:
        return 0.0
    direction = st.get("flex_dir", "row")
    gap = st.get("gap", 0.0)
    align_items = st.get("align_items", "stretch")
    justify = st.get("justify", "flex-start")
    n = len(items)
    if direction == "row":
        base = []
        grows = []
        for it in items:
            ist = it.style
            ml, mr = ist["margin"][3], ist["margin"][1]
            spec = ist.get("width")
            if spec is not None:
                v = _html_resolve_dim(spec, cw)
                w = max(0.0, min(v, max(0.0, cw - ml - mr))) if v is not None else max(0.0, cw - ml - mr)
            elif ist.get("grow", 0.0) > 0:
                w = 0.0
            else:
                w = min(cw, max(0.0, _html_intrinsic_width(it, ctx, cw)))
                w = max(0.0, min(w, cw - ml - mr))
            base.append(w)
            grows.append(max(0.0, ist.get("grow", 0.0)))
        total_gap = gap * (n - 1)
        margins = sum(it.style["margin"][3] + it.style["margin"][1] for it in items)
        used = sum(base) + margins + total_gap
        free = cw - used
        if free > 0:
            gsum = sum(grows)
            if gsum > 0:
                for i in range(n):
                    if grows[i] > 0:
                        base[i] += free * grows[i] / gsum
                free = 0.0
        elif free < 0:
            auto_idx = [i for i in range(n)
                        if items[i].style.get("width") is None and grows[i] <= 0]
            auto_w = sum(base[i] for i in auto_idx)
            if auto_w > 0:
                ratio = max(0.0, (auto_w + free) / auto_w)
                for i in auto_idx:
                    base[i] *= ratio
            used = sum(base) + margins + total_gap
            free = max(0.0, cw - used)
        lead = 0.0
        extra_between = 0.0
        if free > 0:
            if justify in ("flex-end", "end", "right"):
                lead = free
            elif justify == "center":
                lead = free / 2.0
            elif justify == "space-between":
                extra_between = free / (n - 1) if n > 1 else 0.0
            elif justify == "space-around":
                extra_between = free / n
                lead = extra_between / 2.0
            elif justify == "space-evenly":
                extra_between = free / (n + 1)
                lead = extra_between
        cursor = x + lead
        parts = []
        max_h = 0.0
        for i, it in enumerate(items):
            ist = it.style
            ml, mr = ist["margin"][3], ist["margin"][1]
            mt, mb = ist["margin"][0], ist["margin"][2]
            forced_h = None
            if definite_h is not None and align_items == "stretch":
                forced_h = max(0.0, definite_h - mt - mb)
            s0 = len(ctx.ops)
            _ow, oh = _html_layout_element(it, cursor, y, base[i] + ml + mr, ctx,
                                           st, forced_w=base[i], forced_h=forced_h)
            parts.append((s0, len(ctx.ops), oh))
            if oh > max_h:
                max_h = oh
            cursor += base[i] + ml + mr + gap + extra_between
        total_h = definite_h if definite_h is not None else max_h
        if align_items != "stretch" or definite_h is None:
            for (s0, s1, oh) in parts:
                if align_items == "center":
                    dy = (total_h - oh) / 2.0
                elif align_items in ("flex-end", "end"):
                    dy = total_h - oh
                else:
                    dy = 0.0
                if abs(dy) >= 0.5:
                    _html_shift_ops(ctx.ops, s0, s1, 0, int(round(dy)))
        return total_h
    # column
    widths = []
    nat_heights = []
    grows = []
    for it in items:
        ist = it.style
        ml, mr = ist["margin"][3], ist["margin"][1]
        spec = ist.get("width")
        if spec is not None:
            v = _html_resolve_dim(spec, cw)
            bw_i = max(0.0, min(v, max(0.0, cw - ml - mr))) if v is not None else max(0.0, cw - ml - mr)
        elif align_items in ("center", "flex-end", "end", "right"):
            bw_i = min(max(0.0, cw - ml - mr), _html_intrinsic_width(it, ctx, cw))
        else:
            bw_i = max(0.0, cw - ml - mr)
        widths.append(bw_i)
        grows.append(max(0.0, ist.get("grow", 0.0)))
        saved = ctx.ops
        ctx.ops = []
        _ow, oh = _html_layout_element(it, 0, 0, bw_i + ml + mr, ctx, st,
                                       forced_w=bw_i, forced_h=None)
        ctx.ops = saved
        nat_heights.append(oh)
    total_gap = gap * (n - 1)
    nat_total = sum(nat_heights) + total_gap
    extra_h = [0.0] * n
    leftover = 0.0
    if definite_h is not None:
        free = definite_h - nat_total
        if free > 0:
            gsum = sum(grows)
            if gsum > 0:
                for i in range(n):
                    if grows[i] > 0:
                        extra_h[i] = free * grows[i] / gsum
                leftover = 0.0
            else:
                leftover = free
        used_h = definite_h
    else:
        used_h = nat_total
    lead = 0.0
    extra_between = 0.0
    if leftover > 0:
        if justify in ("flex-end", "end", "right"):
            lead = leftover
        elif justify == "center":
            lead = leftover / 2.0
        elif justify == "space-between":
            extra_between = leftover / (n - 1) if n > 1 else 0.0
        elif justify == "space-around":
            extra_between = leftover / n
            lead = extra_between / 2.0
        elif justify == "space-evenly":
            extra_between = leftover / (n + 1)
            lead = extra_between
    cursor = y + lead
    for i, it in enumerate(items):
        ist = it.style
        ml, mr = ist["margin"][3], ist["margin"][1]
        mt, mb = ist["margin"][0], ist["margin"][2]
        bw_i = widths[i]
        forced_h = None
        if extra_h[i] > 0:
            forced_h = max(0.0, nat_heights[i] - mt - mb + extra_h[i])
        outer_w = bw_i + ml + mr
        if align_items == "center":
            ix = x + max(0.0, (cw - outer_w) / 2.0)
        elif align_items in ("flex-end", "end", "right"):
            ix = x + max(0.0, cw - outer_w)
        else:
            ix = x
        _ow, oh = _html_layout_element(it, ix, cursor, outer_w, ctx, st,
                                       forced_w=bw_i, forced_h=forced_h)
        step_h = (nat_heights[i] + extra_h[i]) if forced_h is not None else oh
        cursor += step_h + gap + extra_between
    return used_h


def _html_render(code, card_w, card_h):
    if not code or not code.strip():
        return []
    b = _DomBuilder()
    try:
        b.feed(code)
        b.close()
    except Exception:
        pass
    root = b.root
    f = dpi_f
    css_parts = []

    def collect(n):
        if n.tag == "style":
            css_parts.append("".join(c.text or "" for c in n.children if c.tag == "#text"))
            return
        for c in n.children:
            collect(c)

    collect(root)
    rules = _html_css_rules("\n".join(css_parts))
    base = _html_base_style(f)
    for c in root.children:
        if c.tag != "#text":
            c.style = _html_compute_style(c, base, rules, f, base)
            _html_compute_styles(c, c.style, rules, f, base)
    html_node = None
    for c in root.children:
        if c.tag == "html":
            html_node = c
            break
    container = None
    if html_node is not None:
        for c in html_node.children:
            if c.tag == "body":
                container = c
                break
        if container is None:
            container = html_node
    else:
        for c in root.children:
            if c.tag == "body":
                container = c
                break
    ctx = _HtmlCtx(card_w, card_h)
    if container is None:
        _html_layout_children(root, base, 0.0, 0.0, float(card_w), ctx, float(card_h))
    else:
        cst = container.style
        ml, mr = cst["margin"][3], cst["margin"][1]
        mt, mb = cst["margin"][0], cst["margin"][2]
        forced_w = max(0.0, float(card_w) - ml - mr)
        forced_h = max(0.0, float(card_h) - mt - mb)
        _html_layout_element(container, 0.0, 0.0, float(card_w), ctx, base,
                             forced_w=forced_w, forced_h=forced_h)
    return ctx.ops


def _html_card_size(long_v, high_v):
    f = dpi_f
    max_w = max(dot_px * 2, scr_w - round(40 * f))
    max_h = max(bar_h_px, scr_h - margin_px - round(24 * f))
    try:
        lw = float(long_v)
    except (TypeError, ValueError):
        lw = 240.0
    try:
        lh = float(high_v)
    except (TypeError, ValueError):
        lh = 120.0
    if not math.isfinite(lw):
        lw = 240.0
    if not math.isfinite(lh):
        lh = 120.0
    w = int(max(dot_px * 2, min(round(lw * f), max_w)))
    h = int(max(dot_px, min(round(lh * f), max_h)))
    r = int(min(round(16 * f), h // 2, w // 2))
    return w, h, r


def _bar_dims(ent):
    if ent is not None and ent.get("kind") == "html":
        return _html_card_size(ent.get("long", 240), ent.get("high", 120))
    p1 = ent.get("part1", "") if ent is not None else ""
    p2 = ent.get("part2", "") if ent is not None else ""
    return _bar_width_for(p1, p2), bar_h_px, bar_h_px // 2


def _ensure_html_ops(ent):
    if ent.get("kind") != "html":
        return []
    w, h, _r = _html_card_size(ent.get("long", 240), ent.get("high", 120))
    key = (ent.get("code", ""), w, h, round(dpi_f * 1000))
    if ent.get("ops_key") == key and ent.get("ops") is not None:
        return ent["ops"]
    try:
        ops = _html_render(ent.get("code", ""), w, h)
    except Exception:
        ops = []
    ent["ops"] = ops
    ent["ops_key"] = key
    return ops


def _sync_cur_bar_geom(ent):
    global bar_px_w, bar_px_h, bar_r_px
    w, h, r = _bar_dims(ent)
    changed = (w, h, r) != (bar_px_w, bar_px_h, bar_r_px)
    bar_px_w, bar_px_h, bar_r_px = w, h, r
    return changed


def _eval_step_payload(st, now_dt):
    if st.get("kind") == "step2":
        long_v = _to_num(_eval_expr(st["long"], now_dt))
        high_v = _to_num(_eval_expr(st["high"], now_dt))
        return {"kind": "html", "long": long_v, "high": high_v,
                "code": subst_placeholders(st["code"], now_dt),
                "ops": None, "ops_key": None}
    return {"kind": "text",
            "part1": _fmt_val(_eval_expr(st["part1"], now_dt)),
            "part2": _fmt_val(_eval_expr(st["part2"], now_dt))}


def _loop_bar_payload(w, now_dt):
    if w.get("media"):
        p1, p2 = _media_bar_text()
        return {"kind": "text", "part1": p1, "part2": p2}
    if w.get("gh2fa"):
        p1, p2 = _gh2fa_bar_text()
        return {"kind": "text", "part1": p1, "part2": p2}
    if w.get("ai"):
        p1, p2 = _ai_bar_text()
        return {"kind": "text", "part1": p1, "part2": p2}
    return _eval_step_payload(w["steps"][-1], now_dt)


def _payload_apply(ent, payload):
    pkind = payload.get("kind", "text")
    changed = False
    if ent.get("kind", "text") != pkind:
        ent["kind"] = pkind
        changed = True
        for k in ("long", "high", "code", "ops", "ops_key", "part1", "part2"):
            ent.pop(k, None)
    if pkind == "html":
        for k in ("long", "high", "code"):
            if ent.get(k) != payload.get(k):
                ent[k] = payload.get(k)
                changed = True
        if changed:
            ent["ops"] = None
            ent["ops_key"] = None
        _ensure_html_ops(ent)
    else:
        for k in ("part1", "part2"):
            if ent.get(k) != payload.get(k):
                ent[k] = payload.get(k)
                changed = True
    return changed


def _tick_loop_when(w, now_dt):
    """处理一个 loop when(插件的或内置媒体);返回当前长条是否需要重绘。"""
    global bar_px_w, bar_px_h, bar_r_px, scene
    if w.get("media"):
        live = media.state() == "playing"
    else:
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
        return False
    try:
        payload = _loop_bar_payload(w, now_dt)
    except Exception:
        return False
    if ent is None:
        for it in step_queue:
            if it.get("loop") is w:
                ent = it
                break
    if ent is None:
        item = {"loop": w, "time": None, "live": True}
        item.update(payload)
        if item.get("kind") == "html":
            _ensure_html_ops(item)
        step_queue.append(item)
        return False
    if _payload_apply(ent, payload):
        if ent is bar_cur:
            geom_changed = _sync_cur_bar_geom(ent)
            if geom_changed and state == "bar_show":
                scene = ((scr_w - bar_px_w) // 2, margin_px, bar_px_w,
                         bar_px_h, bar_r_px, "bar", 1.0)
            return True
    return False


def _tick_gh2fa(now_dt):
    """GitHub 2FA 长条:优先级最高,插队到队首并打断正在显示的长条。"""
    global bar_cur, bar_px_w, scene, state, anim_t0
    live = _gh2fa_live()
    GH2FA_WHEN["live"] = live
    ent = None
    if bar_cur is not None and bar_cur.get("loop") is GH2FA_WHEN \
            and (state in _BAR_STATES or bar_pending is bar_cur):
        ent = bar_cur
        ent["live"] = live
    if not live:
        step_queue[:] = [it for it in step_queue if it.get("loop") is not GH2FA_WHEN]
        return ent is not None and ent is bar_cur and state in _BAR_STATES
    try:
        p1, p2 = _gh2fa_bar_text()
    except Exception:
        return False
    if ent is None:
        for it in step_queue:
            if it.get("loop") is GH2FA_WHEN:
                ent = it
                break
    if ent is None:
        ent = {"loop": GH2FA_WHEN, "part1": p1, "part2": p2, "time": None, "live": True}
        step_queue.insert(0, ent)
        if bar_cur is not None and bar_cur is not ent \
                and state in ("bar_open", "bar_show"):
            old = bar_cur
            bar_cur = None
            if not old.get("loop") and state == "bar_show":
                old["time"] = max(0.5, float(old["time"])
                                  - (time.perf_counter() - bar_hold_t0))
            step_queue.insert(1, old)
            state = "bar_close"
            anim_t0 = time.perf_counter()
        return True
    if ent["part1"] != p1 or ent["part2"] != p2:
        ent["part1"], ent["part2"] = p1, p2
        if ent is bar_cur:
            _sync_cur_bar_geom(ent)
            if state == "bar_show":
                scene = ((scr_w - bar_px_w) // 2, margin_px, bar_px_w,
                         bar_px_h, bar_r_px, "bar", 1.0)
        return True
    return False


def tick_plugins(now_dt):
    """每秒调用一次。when 为上升沿触发,loop 在条件成立期间持续刷新长条。"""
    changed = False
    for pl in plugins_rt:
        for w in pl.get("whens", []):
            if w.get("loop"):
                if _tick_loop_when(w, now_dt):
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
                    payload = _eval_step_payload(st, now_dt)
                    dur = float(_eval_expr(st["time"], now_dt))
                except Exception:
                    continue
                if len(step_queue) < 10:
                    item = {"time": min(60.0, max(0.5, dur))}
                    item.update(payload)
                    if item.get("kind") == "html":
                        item["src_step"] = st
                        _ensure_html_ops(item)
                    step_queue.append(item)
    if _tick_loop_when(MEDIA_WHEN, now_dt):
        changed = True
    return changed


def tick_live_bar(now_dt):
    """2FA/AI 状态条,以及含 {stopwatch_*} 或内置媒体的长条,约每 30ms 刷新一次。"""
    changed = _tick_gh2fa(now_dt)
    if _tick_ai_bar(now_dt):
        changed = True
    return _tick_live_bar(now_dt) or changed


def _tick_live_bar(now_dt):
    """含 {stopwatch_*} 或内置媒体的长条需要更快刷新,约每 30ms 重新求值一次。"""
    global bar_px_w, bar_px_h, bar_r_px, scene
    ent = bar_cur
    if ent is None or ent.get("loop") is None:
        return False
    w = ent["loop"]
    if w.get("media") and media.state() != "playing":
        if ent.get("live"):
            ent["live"] = False
            return True
        return False
    if not ent.get("live"):
        return False
    if not w.get("media") and not w.get("uses_stopwatch"):
        return False
    try:
        payload = _loop_bar_payload(w, now_dt)
    except Exception:
        return False
    if not _payload_apply(ent, payload):
        return False
    geom_changed = _sync_cur_bar_geom(ent)
    if geom_changed and state == "bar_show":
        scene = ((scr_w - bar_px_w) // 2, margin_px, bar_px_w,
                 bar_px_h, bar_r_px, "bar", 1.0)
    return True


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
    h = INFO_HEIGHT + (28 if cfg.get("show_net_speed") else 0)
    if cfg.get("ai_coder"):
        if _ai_panel_layout():
            h = AI_PANEL_HEIGHT
        else:
            h += 48
    return h


SET_CATS = (("basic", "基本设置"), ("2fa", "2FA"), ("plugins", "插件"), ("aicoder", "AI Coder"))


def compute_settings_height():
    if set_cat == "basic":
        return 240
    if set_cat == "2fa":
        return 240
    if set_cat == "aicoder":
        return 240
    return max(240, 132 + min(len(plugins_rt), 5) * 28 + 60)


def refresh_dims():
    global dpi_f, scr_w, scr_h
    global dot_px, bar_w_px, bar_h_px, info_w_px, info_h_px, info_r_px
    global set_w_px, set_h_px, set_r_px, margin_px, set_h_target, info_h_target
    global seed_w_px, seed_h_px, seed_r_px
    dpi_f = system_dpi() / 96.0
    scr_w = user32.GetSystemMetrics(SM_CXSCREEN)
    scr_h = user32.GetSystemMetrics(SM_CYSCREEN)
    dot_px = max(4, round(DOT_SIZE * dpi_f))
    bar_w_px = max(dot_px, round(BAR_WIDTH * dpi_f))
    bar_h_px = max(dot_px, round(BAR_HEIGHT * dpi_f))
    info_w_px = round(INFO_WIDTH * dpi_f)
    info_h_target = round(compute_info_height() * dpi_f)
    if state != "info":
        info_h_px = info_h_target
    info_r_px = round(INFO_RADIUS * dpi_f)
    set_w_px = round(SETTINGS_WIDTH * dpi_f)
    set_h_target = round(compute_settings_height() * dpi_f)
    if state != "settings":
        set_h_px = set_h_target
    set_r_px = round(SETTINGS_RADIUS * dpi_f)
    seed_w_px = round(SEED_WIDTH * dpi_f)
    seed_h_px = round(SEED_HEIGHT * dpi_f)
    seed_r_px = round(SEED_RADIUS * dpi_f)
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


def get_font(px, style=0):
    key = (px, style)
    fnt = _font_cache.get(key)
    if fnt is None:
        fnt = ctypes.c_void_p()
        gdiplus.GdipCreateFont(font_family, float(px), style, 2, ctypes.byref(fnt))
        _font_cache[key] = fnt
    return fnt


def measure_text_px(text, px, style=0):
    global _measure_g, _measure_dc
    text = text or " "
    if _measure_g is None:
        _measure_dc = user32.GetDC(None)
        g = ctypes.c_void_p()
        gdiplus.GdipCreateFromHDC(_measure_dc, ctypes.byref(g))
        _measure_g = g
    layout = RECTF(0.0, 0.0, 4096.0, 200.0)
    out = RECTF()
    rc = gdiplus.GdipMeasureString(_measure_g, text, -1, get_font(px, style),
                                   ctypes.byref(layout), fmt_left,
                                   ctypes.byref(out), None, None)
    return out.w if rc == 0 else len(text) * px * 0.62


def draw_text(g, text, x, y, w, h, px, argb, align=0, style=0):
    fmt = fmt_left if align == 0 else (fmt_center if align == 1 else fmt_right)
    brush = ctypes.c_void_p()
    gdiplus.GdipCreateSolidFill(argb, ctypes.byref(brush))
    rect = RECTF(float(x), float(y), float(w), float(h))
    gdiplus.GdipDrawString(g, text, -1, get_font(max(1, px), style), ctypes.byref(rect), fmt, brush)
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


def stroke_round_rect(g, x, y, w, h, r, argb, width=1.0):
    x, y, w, h = int(x), int(y), int(w), int(h)
    if w <= 0 or h <= 0:
        return
    pen = ctypes.c_void_p()
    gdiplus.GdipCreatePen1(argb, float(width), 2, ctypes.byref(pen))
    path = rounded_path(x, y, w, h, r)
    gdiplus.GdipDrawPath(g, pen, path)
    gdiplus.GdipDeletePath(path)
    gdiplus.GdipDeletePen(pen)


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
    return ((scr_w - set_w_px) // 2 + set_off_x, (scr_h - set_h_px) // 2 + set_off_y,
            set_w_px, set_h_px, set_r_px, "settings", 1.0)


def seed_scene():
    return ((scr_w - seed_w_px) // 2, (scr_h - seed_h_px) // 2, seed_w_px, seed_h_px,
            seed_r_px, "seed", 1.0)


def resync_scene():
    global scene
    if state == "dot":
        scene = dot_scene()
    elif state == "info":
        scene = info_scene()
    elif state == "settings":
        scene = settings_scene()
    elif state == "seed":
        scene = seed_scene()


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

    if cfg.get("ai_coder") and _ai_panel_layout():
        draw_ai_panel(g, ox, oy, ca)
        return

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

    if cfg.get("ai_coder"):
        _draw_ai_entry_row(g, ox, oy, ca, y)


def _ai_wrap(text, px, maxw, max_lines=None):
    lines, cur = [], ""
    for ch in text:
        if ch == "\n":
            lines.append(cur)
            cur = ""
            continue
        if cur and measure_text_px(cur + ch, px) > maxw:
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    if cur or not lines:
        lines.append(cur)
    if max_lines and len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and measure_text_px(last + "…", px) > maxw:
            last = last[:-1]
        lines[-1] = last + "…"
    return lines


def _draw_ai_textbox(g, ox, oy, ca, y, buf, placeholder, focused):
    f = dpi_f

    def R(v):
        return round(v * f)

    draw_glass_button(g, ox + R(12), oy + R(y), R(276), R(46), R(23), ca)
    if input_popup is not None:
        return
    px = max(1, R(13))
    tx = ox + R(26)
    tw = R(276) - R(28)
    if buf:
        draw_text(g, buf, tx, oy + R(y), tw, R(46), px, _c(0xF2 * ca, 0xFFFFFF), 0)
    else:
        draw_text(g, placeholder, tx, oy + R(y), tw, R(46), px, _c(0xA6 * ca, 0x9C9CA3), 0)
    if focused and ai_blink % 2 == 0:
        shown = ""
        for ch in buf:
            if measure_text_px(shown + ch, px) > tw - R(4):
                shown = shown[1:]
            shown += ch
        cx = tx + (measure_text_px(shown, px) if shown else 0)
        fill_rect(g, cx + R(1), oy + R(y + 13), max(1, R(1.5)), R(20), _c(0xE6 * ca, 0xFFFFFF))


def _draw_ai_dir_row(g, ox, oy, ca, y):
    f = dpi_f

    def R(v):
        return round(v * f)

    fill_round_rect(g, ox + R(12), oy + R(y), R(276), R(32), R(10), _c(0x24 * ca, 0xFFFFFF))
    draw_text(g, "工作目录", ox + R(22), oy + R(y), R(70), R(32), R(12),
              _c(0x8C * ca, 0x9A9AA0), 0)
    wd = cfg.get("ai_workdir") or ""
    name = os.path.basename(os.path.normpath(wd)) if wd else ""
    label = (name or wd or "选择目录") + "  ▸"
    draw_text(g, label, ox + R(92), oy + R(y), R(186), R(32), R(12),
              _c(0xD1 * ca, 0xD1D1D6) if wd else _c(0x99 * ca, 0xFF9F0A), 2)


def _draw_ai_entry_row(g, ox, oy, ca, y):
    f = dpi_f

    def R(v):
        return round(v * f)

    draw_glass_button(g, ox + R(12), oy + R(y + 2), R(276), R(38), R(19), ca)
    draw_text(g, "进入 AI Coder", ox + R(28), oy + R(y + 2), R(200), R(38), R(13),
              _c(0xE6 * ca, 0xF2F2F7), 0)
    draw_text(g, "›", ox + R(12), oy + R(y + 2), R(262), R(38), R(15),
              _c(0x8C * ca, 0x9A9AA0), 2)


def draw_ai_panel(g, ox, oy, ca):
    f = dpi_f

    def R(v):
        return round(v * f)

    st = ai_state
    q = st["question"]
    idle = st["mode"] == "idle" and not q
    dot_rgb = 0x32D74B if idle else 0xFF9F0A
    fill_round_rect(g, ox + R(16), oy + R(20), R(8), R(8), R(4), _c(0xFF * ca, dot_rgb))
    draw_text(g, "AI Coder", ox + R(30), oy + R(12), R(100), R(24), R(14),
              _c(0xF2 * ca, 0xFFFFFF), 0)
    status = "空闲" if idle else (st["activity"] or "")
    draw_text(g, status, ox + R(110), oy + R(12), R(90), R(24), R(12),
              _c(0x8C * ca, 0x9A9AA0), 2)
    bx, by = ox + R(204), oy + R(12)
    fill_round_rect(g, bx, by, R(72), R(24), R(12), _c(0x2A * ca, 0xFFFFFF))
    draw_text(g, "设置", bx, by, R(72), R(24), R(12), _c(0xE6 * ca, 0xFFFFFF), 1)

    px = max(1, R(12))
    lh = max(1, R(AI_LOG_LINE))
    bottom = 184 if q else (206 if idle else 240)
    lines = []
    for ent in st["log"][-30:]:
        lines.extend(_ai_wrap(ent, px, R(276)))
    if st["output"]:
        lines.extend(_ai_wrap("AI: " + st["output"], px, R(276)))
    cap = max(1, (bottom - R(40)) // lh)
    lines = lines[-cap:]
    ty = R(40) + (bottom - R(40) - len(lines) * lh)
    for ln in lines:
        draw_text(g, ln, ox + R(12), oy + ty, R(276), lh, px, _c(0xCC * ca, 0xE6E6EB), 0)
        ty += lh

    if q:
        draw_text(g, "AI 提问", ox + R(14), oy + R(192), R(100), R(18), R(11),
                  _c(0x99 * ca, 0xFF9F0A), 0)
        for i, ln in enumerate(_ai_wrap(q, px, R(272), 2)):
            draw_text(g, ln, ox + R(14), oy + R(210 + i * 16), R(272), R(16), px,
                      _c(0xF2 * ca, 0xF2F2F7), 0)
        _draw_ai_textbox(g, ox, oy, ca, 262, ai_answer, "输入回答,回车提交", ai_focus)
    else:
        if idle:
            _draw_ai_dir_row(g, ox, oy, ca, 214)
        _draw_ai_textbox(g, ox, oy, ca, 262, ai_input,
                         "输入指令,回车发送" if idle else "输入指令",
                         ai_focus)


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

    rail = R(SET_RAIL_W)
    cx = ox + rail

    fill_round_rect(g, ox + R(18), oy + R(18), R(16), R(16), R(8), _c(0xFF * ca, 0xFF453A))
    draw_text(g, "设置", cx, oy + R(14), R(320), R(24), R(16), _c(0xF2 * ca, 0xF2F2F7), 1)
    fill_rect(g, cx + R(20), oy + R(52), R(280), max(1, R(1)), _c(0x24 * ca, 0xFFFFFF))
    fill_rect(g, ox + rail, oy + R(56), max(1, R(1)), max(1, set_h_px - R(72)),
              _c(0x18 * ca, 0xFFFFFF))

    for i, (key, label) in enumerate(SET_CATS):
        by = 56 + i * 44
        sel = key == set_cat
        if sel:
            fill_round_rect(g, ox + R(10), oy + R(by), R(72), R(34), R(10), _c(0x2E * ca, 0xFFFFFF))
        draw_text(g, label, ox + R(10), oy + R(by), R(72), R(34), R(13),
                  _c((0xF2 if sel else 0x8C) * ca, 0xF2F2F7 if sel else 0x9A9AA0), 1)

    if set_cat == "basic":
        draw_text(g, "开机自启", cx + R(24), oy + R(64), R(150), R(24), R(14), _c(0xD1 * ca, 0xD1D1D6), 0)
        draw_toggle(g, cx + R(252), oy + R(64), R(44), R(24), bool(cfg.get("auto_start")), ca)

        draw_text(g, "显示网速", cx + R(24), oy + R(108), R(150), R(24), R(14), _c(0xD1 * ca, 0xD1D1D6), 0)
        draw_toggle(g, cx + R(252), oy + R(108), R(44), R(24), bool(cfg.get("show_net_speed")), ca)

        draw_text(g, "动画速度", cx + R(24), oy + R(152), R(150), R(24), R(14), _c(0xD1 * ca, 0xD1D1D6), 0)
        draw_text(g, "%.1f×  ▸" % anim_scale, cx + R(150), oy + R(152), R(106), R(24), R(14),
                  _c(0x99 * ca, 0xA1A1A6), 2)
        return

    if set_cat == "2fa":
        draw_text(g, "GitHub 2FA", cx + R(24), oy + R(64), R(150), R(24), R(14), _c(0xD1 * ca, 0xD1D1D6), 0)
        draw_toggle(g, cx + R(252), oy + R(64), R(44), R(24), bool(cfg.get("github_2fa")), ca)

        draw_text(g, "Github 2FA Seed", cx + R(24), oy + R(108), R(170), R(24), R(14),
                  _c(0xD1 * ca, 0xD1D1D6), 0)
        draw_text(g, "编辑", cx + R(150), oy + R(108), R(106), R(24), R(14),
                  _c(0x99 * ca, 0xA1A1A6), 2)
        return

    if set_cat == "aicoder":
        draw_text(g, "AI Coder", cx + R(24), oy + R(64), R(150), R(24), R(14), _c(0xD1 * ca, 0xD1D1D6), 0)
        draw_toggle(g, cx + R(252), oy + R(64), R(44), R(24), bool(cfg.get("ai_coder")), ca)

        draw_text(g, "API Key", cx + R(24), oy + R(108), R(120), R(24), R(14),
                  _c(0xD1 * ca, 0xD1D1D6), 0)
        draw_text(g, "已设置" if cfg.get("ai_api_key") else "未设置", cx + R(150), oy + R(108),
                  R(106), R(24), R(14), _c(0x99 * ca, 0xA1A1A6), 2)

        draw_text(g, "模型", cx + R(24), oy + R(152), R(120), R(24), R(14),
                  _c(0xD1 * ca, 0xD1D1D6), 0)
        model = cfg.get("ai_model") or ""
        while model and measure_text_px(model + "  ▸", R(12)) > R(240):
            model = model[1:]
        draw_text(g, (model + "  ▸") if model else "▸", cx + R(150), oy + R(152),
                  R(106), R(24), R(12), _c(0x99 * ca, 0xA1A1A6), 2)

        draw_text(g, "硅基流动 · OpenAI 兼容接口", cx, oy + R(192), R(296), R(18), R(11),
                  _c(0x59 * ca, 0xFFFFFF), 1)
        return

    draw_text(g, "插件", cx + R(24), oy + R(64), R(120), R(20), R(13), _c(0x8C * ca, 0x9A9AA0), 0)
    fill_round_rect(g, cx + R(24), oy + R(88), R(132), R(30), R(15), _c(0x2A * ca, 0xFFFFFF))
    draw_text(g, "互联网插件", cx + R(24), oy + R(88), R(132), R(30), R(13), _c(0xE6 * ca, 0xFFFFFF), 1)
    fill_round_rect(g, cx + R(164), oy + R(88), R(132), R(30), R(15), _c(0x2A * ca, 0xFFFFFF))
    draw_text(g, "自定义插件", cx + R(164), oy + R(88), R(132), R(30), R(13), _c(0xE6 * ca, 0xFFFFFF), 1)

    y = 132
    for p in plugins_rt[:5]:
        draw_text(g, "● " + p["name"], cx + R(24), oy + R(y), R(238), R(22), R(13),
                  _c(0xCC * ca, 0xE6E6EB), 0)
        draw_text(g, "✕", cx + R(284), oy + R(y), R(20), R(22), R(13), _c(0xB3 * ca, 0xFF6B6B), 1)
        y += 28
    if len(plugins_rt) > 5:
        draw_text(g, "…还有 %d 个插件" % (len(plugins_rt) - 5), cx + R(24), oy + R(y),
                  R(276), R(20), R(11), _c(0x59 * ca, 0xFFFFFF), 0)

    draw_text(g, "Dysland · when [time.second == \"10\"] { step1 {...} }",
              cx + R(16), oy + R(y + 24), R(288), R(16), R(11), _c(0x45 * ca, 0xFFFFFF), 1)


FIELD_CANCEL_BTN = (56, 134, 96, 38)   # 设置输入面板「取消」(逻辑像素)
FIELD_OK_BTN = (168, 134, 96, 38)      # 设置输入面板「确定」


def draw_glass_button(g, x, y, w, h, r, ca):
    """液态玻璃:深色半透明底 + 柔和顶部高光 + 细腻亮边。"""
    fill_round_rect(g, x, y, w, h, r, _c(0x1A * ca, 0xFFFFFF))
    inset = max(1, round(w * 0.03))
    hi_h = max(1, round(h * 0.34))
    fill_round_rect(g, x + inset, y + max(1, round(h * 0.12)),
                    max(1, w - 2 * inset), hi_h, max(1, round(hi_h * 0.5)),
                    _c(0x0F * ca, 0xFFFFFF))
    fill_round_rect(g, x + inset, y + h - max(2, round(h * 0.22)),
                    max(1, w - 2 * inset), max(1, round(h * 0.14)),
                    max(1, round(h * 0.07)), _c(0x0C * ca, 0x000000))
    stroke_round_rect(g, x, y, w, h, r, _c(0x3A * ca, 0xFFFFFF), 1.0)
    fill_round_rect(g, x + round(w * 0.12), y + max(1, round(h * 0.06)),
                    round(w * 0.76), 1, max(1, round(h * 0.03)),
                    _c(0x2E * ca, 0xFFFFFF))


def _field_title():
    if field_mode == "api_key":
        return "硅基流动 API Key"
    if field_mode == "model":
        return "模型 ID"
    return "请输入种子"


def _field_hint():
    if field_mode == "api_key":
        return "已保存 · 输入新 Key 可替换" if ai_api_key() else "粘贴硅基流动 API Key"
    if field_mode == "model":
        return "例如 Qwen/Qwen2.5-7B-Instruct"
    return ""


def draw_seed_content(g, ox, oy, ca):
    f = dpi_f

    def R(v):
        return round(v * f)

    draw_text(g, _field_title(), ox, oy + R(16), R(320), R(24), R(16),
              _c(0xF2 * ca, 0xF2F2F7), 1)

    bx, by, bw, bh = ox + R(24), oy + R(56), R(272), R(40)
    fill_round_rect(g, bx, by, bw, bh, R(12), _c(0x24 * ca, 0xFFFFFF))
    stroke_round_rect(g, bx, by, bw, bh, R(12), _c(0x3A * ca, 0xFFFFFF), 1.0)
    px = max(1, R(14))
    shown = ("•" * len(seed_buf)) if field_mask else seed_buf
    avail = bw - R(28)
    if shown and measure_text_px(shown, px) > avail:
        while shown and measure_text_px(shown, px) > avail:
            shown = shown[1:]
    if shown:
        draw_text(g, shown, bx + R(12), by, bw - R(24), bh, px, _c(0xF2 * ca, 0xF2F2F7), 0)
    else:
        ph = {"api_key": "粘贴 API Key", "model": "输入模型 ID"}.get(field_mode, "Base32 种子")
        draw_text(g, ph, bx + R(12), by, bw - R(24), bh, px, _c(0xA6 * ca, 0x9C9CA3), 0)
    if seed_blink % 2 == 0:
        cx = bx + R(12) + (measure_text_px(shown, px) if shown else 0)
        fill_rect(g, cx + R(1), by + R(10), max(1, R(1.5)), bh - R(20), _c(0xE6 * ca, 0xFFFFFF))

    if field_mode == "seed" and seed_err:
        draw_text(g, seed_err, ox, oy + R(104), R(320), R(18), R(11), _c(0xFF * ca, 0xFF6B6B), 1)
    elif _field_hint():
        draw_text(g, _field_hint(), ox, oy + R(104), R(320), R(18), R(11),
                  _c(0x99 * ca, 0x9A9AA0), 1)

    gx, gy, gw, gh = L(*FIELD_CANCEL_BTN)
    draw_glass_button(g, ox + gx, oy + gy, gw, gh, gh // 2, ca)
    draw_text(g, "取消", ox + gx, oy + gy, gw, gh, R(13), _c(0xC7 * ca, 0xC7C7CC), 1)
    gx, gy, gw, gh = L(*FIELD_OK_BTN)
    draw_glass_button(g, ox + gx, oy + gy, gw, gh, gh // 2, ca)
    draw_text(g, "确定", ox + gx, oy + gy, gw, gh, R(13), _c(0xFF * ca, 0xFFFFFF), 1)


def _draw_html_card(g, ox, oy, w, h, ca):
    ops = _ensure_html_ops(bar_cur)
    card_w, _card_h, _r = _html_card_size(bar_cur.get("long", 240), bar_cur.get("high", 120))
    dx = ox + round((w - card_w) / 2.0)
    dy = oy
    for op in ops:
        if op[0] == "t":
            _k, x, y, line_h, text, px, style, tw, alpha = op
            if not text:
                continue
            a = int(round(alpha * ca))
            if a <= 0:
                continue
            draw_text(g, text, dx + x, dy + y, tw + 2, line_h, px,
                      _c(a, 0xFFFFFF), 0, style)
        elif op[0] == "b":
            _k, x, y, bw, bh, br, lw, alpha = op
            a = int(round(alpha * ca))
            if a <= 0:
                continue
            stroke_round_rect(g, dx + x, dy + y, bw, bh, br, _c(a, 0xFFFFFF), lw)
        elif op[0] == "l":
            _k, x, y, lw_px, lh_px, alpha = op
            a = int(round(alpha * ca))
            if a <= 0:
                continue
            fill_rect(g, dx + x, dy + y, lw_px, lh_px, _c(a, 0xFFFFFF))


def draw_bar_content(g, ox, oy, w, h, ca):
    if not bar_cur:
        return
    if bar_cur.get("kind") == "html":
        _draw_html_card(g, ox, oy, w, h, ca)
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
    bg = SETTINGS_BG if kind in ("settings", "seed") else BLACK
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
        elif kind == "seed":
            draw_seed_content(g, PAD, PAD, ca)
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


def _ai_rows_top():
    return 132 + (28 if cfg.get("show_net_speed") else 0)


def _ai_input_rect():
    if _ai_panel_layout():
        return L(12, 262, 276, 46)
    return None


def _ai_dir_rect():
    return L(12, 214, 276, 32)


def _ai_entry_rect():
    return L(12, _ai_rows_top() + 2, 276, 38)


def _ai_settings_rect():
    return L(204, 12, 72, 24)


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


def ask_line(title, prompt, initial="", show=None):
    root, tk = _tk_root(title)
    result = {"v": None}
    tk.Label(root, text=prompt, fg="#C7C7CC", bg="#111114",
             font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=14, pady=(12, 6))
    entry = tk.Entry(root, width=52, bg="#1C1C1E", fg="#F2F2F7", bd=0,
                     insertbackground="#F2F2F7", font=("Consolas", 10), show=show or "")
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
                        "语法: launguage [dysland] / name / when [条件] { step1 或 step2 {...} } / "
                        "loop when [条件] { step1 或 step2 {...} } / 顶层 step2 { long high code {...} }(HTML 标准见 STD.MD)",
                        SAMPLE_PLUGIN)
    if src is None:
        return False
    try:
        name = _validate_plugin_source(src)
    except ValueError as e:
        show_error("Dysland 解析失败", str(e))
        return False
    cfg["plugins"].append({"type": "custom", "name": name, "source": src.strip()})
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
        name = _validate_plugin_source(src)
    except Exception as e:
        show_error("互联网插件加载失败", "%s\n\n%s" % (url, e))
        return False
    cfg["plugins"].append({"type": "internet", "name": name, "url": url,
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
    global state, anim_t0, bar_cur, bar_px_w, bar_px_h, bar_r_px
    while step_queue:
        item = step_queue.pop(0)
        if item.get("loop"):
            if not item.get("live", True):
                continue
            try:
                payload = _loop_bar_payload(item["loop"], datetime.datetime.now())
            except Exception:
                continue
            _payload_apply(item, payload)
        elif item.get("src_step") is not None:
            try:
                payload = _eval_step_payload(item["src_step"], datetime.datetime.now())
            except Exception:
                continue
            _payload_apply(item, payload)
        if item.get("kind") == "html":
            _ensure_html_ops(item)
        bar_cur = item
        _sync_cur_bar_geom(bar_cur)
        state = "bar_open"
        anim_t0 = now
        return True
    return False


def update_scene(now, dt):
    global state, scene, anim_t0, fall_y, fall_v, bar_hold_t0
    global hover_t0, hover_x0, hover_y0, grow_from, close_from
    global bar_cur, bar_px_w, bar_px_h, bar_r_px, bar_pending, bar_pending_left
    global seed_blink, after_dot
    global set_h_px, set_off_x, set_off_y
    global info_h_px, info_h_target

    if state == "dot":
        return False

    if state in ("bar_open", "bar_show", "bar_close"):
        bw = bar_px_w
        if state == "bar_open":
            p = min(1.0, (now - anim_t0) / T(BAR_OPEN_DUR))
            e = ease_out_cubic(p)
            w = dot_px + (bw - dot_px) * e
            h = dot_px + (bar_px_h - dot_px) * e
            r = dot_px / 2 + (bar_r_px - dot_px / 2) * e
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
            scene = ((scr_w - bw) // 2, margin_px, bw, bar_px_h, bar_r_px, "bar", 1.0)
            return False
        p = min(1.0, (now - anim_t0) / T(BAR_CLOSE_DUR))
        e = ease_in_out_cubic(p)
        w = bw + (dot_px - bw) * e
        h = bar_px_h + (dot_px - bar_px_h) * e
        r = bar_r_px + (dot_px / 2 - bar_r_px) * e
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
        h = bar_px_h + (bar_h_px - bar_px_h) * e
        r = bar_r_px + (bar_h_px // 2 - bar_r_px) * e
        ca = 1.0 - clamp01(p / 0.7)
        scene = ((scr_w - round(w)) // 2, margin_px, round(w), round(h),
                 round(min(r, w / 2, h / 2)), "bar", ca)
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
        # 标准长条 -> 插件长条的规定长度/高度,内容淡入,然后继续计时
        target_w, target_h, target_r = _bar_dims(bar_cur) if bar_cur \
            else (bar_w_px, bar_h_px, bar_h_px // 2)
        p = min(1.0, (now - anim_t0) / T(BAR_REFIT_DUR))
        e = ease_in_out_cubic(p)
        w = bar_w_px + (target_w - bar_w_px) * e
        h = bar_h_px + (target_h - bar_h_px) * e
        r = (bar_h_px // 2) + (target_r - bar_h_px // 2) * e
        ca = clamp01(p / 0.6)
        scene = ((scr_w - round(w)) // 2, margin_px, round(w), round(h),
                 round(min(r, w / 2, h / 2)), "bar", ca)
        if p >= 1.0:
            bar_px_w, bar_px_h, bar_r_px = target_w, target_h, target_r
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
        if info_h_px != info_h_target:
            d = info_h_target - info_h_px
            info_h_px = info_h_target if abs(d) <= 1 else round(info_h_px + d * min(1.0, dt * 16.0))
            scene = info_scene()
            return True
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
        fx = scr_w / 2 - set_w_px / 2 + set_off_x
        fy = scr_h / 2 - set_h_target / 2 + set_off_y
        bx, by, bw0, bh0, br0 = grow_from
        x = bx + (fx - bx) * e
        y = by + (fy - by) * e
        w = bw0 + (set_w_px - bw0) * e
        h = bh0 + (set_h_target - bh0) * e
        r = br0 + (set_r_px - br0) * e
        ca = clamp01((e - 0.3) / 0.7)
        scene = (round(x), round(y), round(w), round(h), round(min(r, w / 2, h / 2)), "settings", ca)
        if p >= 1.0:
            state = "settings"
            set_h_px = set_h_target
            scene = settings_scene()
        return True

    if state == "settings":
        if set_h_px != set_h_target:
            d = set_h_target - set_h_px
            set_h_px = set_h_target if abs(d) <= 1 else round(set_h_px + d * min(1.0, dt * 16.0))
            scene = settings_scene()
            return True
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
            close_from = (round(cx - dot_px / 2), round(cy - dot_px / 2), dot_px, dot_px, dot_px // 2)
            scene = close_from[:4] + (dot_px // 2, "dot", 1.0)
            anim_t0 = now
            home_x = (scr_w - dot_px) // 2
            home_y = (scr_h - dot_px) // 2
            off_center = close_from[0] != home_x or close_from[1] != home_y
            set_off_x = 0
            set_off_y = 0
            if off_center:
                # 面板被拖离中间:先缩成圆点飘回屏幕中间,再回顶部或展开种子面板
                state = "float_center"
            elif after_dot == "seed":
                after_dot = None
                state = "seed_open"
                install_key_hook()
            else:
                state = "float_back"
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

    if state == "float_center":
        p = min(1.0, (now - anim_t0) / T(FLOAT_BACK_DUR))
        e = ease_in_out_cubic(p)
        bx, by = close_from[0], close_from[1]
        tx = (scr_w - dot_px) // 2
        ty = (scr_h - dot_px) // 2
        x = bx + (tx - bx) * e
        y = by + (ty - by) * e
        env = math.sin(math.pi * p)
        x += 6.0 * dpi_f * env * math.sin(2 * math.pi * 1.6 * p + 0.5)
        y += 4.0 * dpi_f * env * math.sin(2 * math.pi * 1.2 * p)
        scene = (round(x), round(y), dot_px, dot_px, dot_px // 2, "dot", 1.0)
        if p >= 1.0:
            anim_t0 = now
            if after_dot == "seed":
                after_dot = None
                state = "seed_open"
                install_key_hook()
            else:
                close_from = (tx, ty, dot_px, dot_px, dot_px // 2)
                state = "float_back"
        return True

    if state == "seed_open":
        p = min(1.0, (now - anim_t0) / T(SEED_OPEN_DUR))
        e = ease_out_cubic(p)
        w = dot_px + (seed_w_px - dot_px) * e
        h = dot_px + (seed_h_px - dot_px) * e
        r = dot_px / 2 + (seed_r_px - dot_px / 2) * e
        ca = clamp01((e - 0.3) / 0.7)
        scene = ((scr_w - round(w)) // 2, (scr_h - round(h)) // 2, round(w), round(h),
                 round(min(r, w / 2, h / 2)), "seed", ca)
        if p >= 1.0:
            state = "seed"
            scene = seed_scene()
        return True

    if state == "seed":
        ph = int(now * 2.0)
        if ph != seed_blink:
            seed_blink = ph
            return True
        return False

    if state == "seed_close":
        p = min(1.0, (now - anim_t0) / T(SEED_CLOSE_DUR))
        e = ease_in_out_cubic(p)
        w = seed_w_px + (dot_px - seed_w_px) * e
        h = seed_h_px + (dot_px - seed_h_px) * e
        r = seed_r_px + (dot_px / 2 - seed_r_px) * e
        ca = 1.0 - clamp01(p / 0.55)
        scene = ((scr_w - round(w)) // 2, (scr_h - round(h)) // 2, round(w), round(h),
                 round(min(r, w / 2, h / 2)), "seed", ca)
        if p >= 1.0:
            state = "dot"
            scene = ((scr_w - dot_px) // 2, (scr_h - dot_px) // 2,
                     dot_px, dot_px, dot_px // 2, "dot", 1.0)
            if after_dot == "settings":
                after_dot = None
                grow_from = scene[:5]
                state = "grow"
                anim_t0 = now
        return True

    return False


def busy():
    return state not in ("dot", "info", "settings")


# ---------------- 点击处理 ----------------

def on_click(lparam):
    global state, anim_t0, close_from, bar_pending, bar_pending_left, gh2fa_copied_until
    global ai_panel, ai_focus, ai_dirty
    if state.startswith("bar"):
        # 插件长条播放中点击:记下剩余时长,转向标准长条再展开信息面板
        if state == "bar_show" and bar_cur is not None:
            if bar_cur.get("loop") is GH2FA_WHEN:
                # 2FA 长条点击 = 把当前验证码复制到剪贴板,右侧短暂显示「已复制」
                try:
                    copied = set_clipboard_text(_gh2fa_code())
                except Exception:
                    copied = False
                if copied:
                    gh2fa_copied_until = time.perf_counter() + 2.0
                return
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
        if input_popup is not None:
            close_text_input(commit=True)
        if cfg.get("ai_coder") and _ai_panel_layout():
            if hit(lx, ly, _ai_settings_rect()):
                bar_pending = None
                ai_panel = False
                ai_focus = False
                state = "shrink"
                anim_t0 = now
                return
            if hit(lx, ly, _ai_input_rect()):
                open_text_input("answer" if ai_state["question"] else "input")
                return
            if ai_state["mode"] == "idle" and not ai_state["question"] \
                    and hit(lx, ly, _ai_dir_rect()):
                choose_workdir()
                return
        elif cfg.get("ai_coder") and hit(lx, ly, _ai_entry_rect()):
            ai_panel = True
            ai_dirty = True
            return
        if not _ai_panel_layout() and hit(lx, ly, info_button_rect()):
            bar_pending = None
            ai_panel = False
            ai_focus = False
            state = "shrink"
        elif _bar_pending_ok():
            ai_panel = False
            ai_focus = False
            state = "info_to_bar"
        else:
            bar_pending = None
            ai_panel = False
            ai_focus = False
            state = "close"
        anim_t0 = now
    elif state == "settings":
        global set_cat
        if hit(lx, ly, close_rect()):
            close_from = scene[:5]
            state = "close_settings"
            anim_t0 = time.perf_counter()
            return
        for i, (key, _label) in enumerate(SET_CATS):
            if hit(lx, ly, L(10, 56 + i * 44, 72, 34)):
                if set_cat != key:
                    set_cat = key
                    refresh_dims()
                    resync_scene()
                    paint_scene()
                return
        co = SET_RAIL_W
        if set_cat == "basic":
            if hit(lx, ly, L(co + 10, 58, 300, 36)):
                cfg["auto_start"] = not bool(cfg.get("auto_start"))
                set_autostart(cfg["auto_start"])
                apply_config_change()
                return
            if hit(lx, ly, L(co + 10, 102, 300, 36)):
                cfg["show_net_speed"] = not bool(cfg.get("show_net_speed"))
                apply_config_change()
                return
            if hit(lx, ly, L(co + 10, 146, 300, 36)):
                global anim_scale
                idx = ANIM_SPEEDS.index(anim_scale) if anim_scale in ANIM_SPEEDS else 1
                anim_scale = ANIM_SPEEDS[(idx + 1) % len(ANIM_SPEEDS)]
                cfg["anim_scale"] = anim_scale
                apply_config_change()
                return
        elif set_cat == "2fa":
            if hit(lx, ly, L(co + 10, 58, 300, 36)):
                cfg["github_2fa"] = not bool(cfg.get("github_2fa"))
                apply_config_change()
                return
            if hit(lx, ly, L(co + 10, 102, 300, 36)):
                open_seed_panel()
                return
        elif set_cat == "aicoder":
            if hit(lx, ly, L(co + 10, 58, 300, 36)):
                cfg["ai_coder"] = not bool(cfg.get("ai_coder"))
                if not cfg["ai_coder"]:
                    stop_ai_job()
                    ai_panel = False
                    ai_focus = False
                apply_config_change()
                return
            if hit(lx, ly, L(co + 10, 102, 300, 36)):
                open_field_panel("api_key")
                return
            if hit(lx, ly, L(co + 10, 146, 300, 36)):
                open_field_panel("model")
                return
        elif set_cat == "plugins":
            if hit(lx, ly, L(co + 24, 88, 132, 30)):
                if add_internet_plugin():
                    apply_config_change()
                return
            if hit(lx, ly, L(co + 164, 88, 132, 30)):
                if add_custom_plugin():
                    apply_config_change()
                return
            for i in range(min(len(plugins_rt), 5)):
                if hit(lx, ly, L(co + 278, 132 + i * 28, 28, 26)):
                    if delete_plugin_at(i):
                        apply_config_change()
                    return
    elif state == "seed":
        if hit(lx, ly, L(*FIELD_OK_BTN)):
            finish_seed_panel(True)
        elif hit(lx, ly, L(*FIELD_CANCEL_BTN)):
            finish_seed_panel(False)


# ---------------- 种子输入面板 ----------------

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104
VK_BACK = 0x08
VK_RETURN = 0x0D
VK_ESCAPE = 0x1B
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_V = 0x56
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5
_PASS_KEYS = (VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN)


class _KbdLlHookStruct(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_void_p)]


_HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)

user32.SetWindowsHookExW.argtypes = [ctypes.c_int, _HOOKPROC, ctypes.c_void_p, wt.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.UnhookWindowsHookEx.restype = wt.BOOL
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.GetKeyboardState.argtypes = [ctypes.POINTER(ctypes.c_ubyte)]
user32.ToUnicode.argtypes = [
    wt.UINT, wt.UINT, ctypes.POINTER(ctypes.c_ubyte), wt.LPWSTR, ctypes.c_int, wt.UINT,
]
user32.ToUnicode.restype = ctypes.c_int

_key_hook_handle = None
_key_hook_proc = None
_key_ctrl = False
_key_alt = False


def open_field_panel(mode):
    """设置面板输入项:缩成圆点后展开输入面板,确定/取消后再回到设置。"""
    global state, anim_t0, close_from, seed_buf, seed_err, after_dot
    global field_mode, field_mask, field_touched, seed_dirty
    field_mode = mode
    field_touched = False
    seed_dirty = True
    if mode == "seed":
        seed_buf = gh_seed().rstrip("=")
        field_mask = False
    elif mode == "api_key":
        # 已保存的 Key 无法明文回显编辑,从空白开始;未编辑直接确定则保留原 Key
        seed_buf = ""
        field_mask = True
    else:
        seed_buf = cfg.get("ai_model") or ""
        field_mask = False
    seed_err = ""
    after_dot = "seed"
    close_from = scene[:5]
    state = "close_settings"
    anim_t0 = time.perf_counter()


def open_seed_panel():
    open_field_panel("seed")


def finish_seed_panel(ok):
    """确定(Esc 取消):缩回圆点,再展开设置面板。"""
    global state, anim_t0, seed_err, seed_dirty, after_dot
    if ok and field_mode == "seed":
        if not seed_buf.strip():
            seed_err = "种子不能为空"
            seed_dirty = True
            return
        if not valid_seed(seed_buf):
            seed_err = "种子格式不正确(应为 Base32)"
            seed_dirty = True
            return
        set_gh_seed(seed_buf)
        apply_config_change()
    elif ok and field_mode == "api_key":
        if seed_buf.strip() or field_touched:
            set_ai_api_key(seed_buf.strip())
            save_config()
            paint_scene()
    elif ok and field_mode == "model":
        v = seed_buf.strip()
        if v:
            cfg["ai_model"] = v
            save_config()
            paint_scene()
    uninstall_key_hook()
    after_dot = "settings"
    state = "seed_close"
    anim_t0 = time.perf_counter()


def _vk_to_char(vk, scan):
    kb = (ctypes.c_ubyte * 256)()
    user32.GetKeyboardState(kb)
    buf = ctypes.create_unicode_buffer(8)
    n = user32.ToUnicode(vk, scan, kb, buf, 8, 0)
    return buf.value if n > 0 else ""


def _seed_key(vk, scan):
    global seed_buf, seed_err, seed_dirty, field_touched
    if vk == VK_ESCAPE:
        finish_seed_panel(False)
    elif vk == VK_RETURN:
        finish_seed_panel(True)
    elif vk == VK_BACK:
        seed_buf = seed_buf[:-1]
        seed_err = ""
        seed_dirty = True
        field_touched = True
    else:
        ch = _vk_to_char(vk, scan)
        limit = 64 if field_mode == "seed" else (256 if field_mode == "api_key" else 100)
        if ch and ch.isprintable() and len(seed_buf) < limit:
            seed_buf += ch
            seed_err = ""
            seed_dirty = True
            field_touched = True


def _seed_paste():
    global seed_buf, seed_err, seed_dirty, field_touched
    text = "".join(ch for ch in get_clipboard_text() if ch.isprintable())
    if not text:
        return
    limit = 64 if field_mode == "seed" else (256 if field_mode == "api_key" else 100)
    seed_buf = (seed_buf + text)[:limit]
    seed_err = ""
    seed_dirty = True
    field_touched = True


def _close_info_panel():
    global state, anim_t0, bar_pending, ai_focus, ai_panel
    if input_popup is not None:
        close_text_input(commit=True)
    now = time.perf_counter()
    if _bar_pending_ok():
        state = "info_to_bar"
    else:
        bar_pending = None
        state = "close"
    anim_t0 = now
    ai_focus = False
    ai_panel = False


def _ai_submit():
    global ai_input, ai_answer, ai_q_auto_open, ai_focus, ai_panel
    st = ai_state
    if st["question"]:
        txt = ai_answer.strip()
        if not txt:
            return
        ai_answer = ""
        auto = ai_q_auto_open
        ai_q_auto_open = False
        if ai_submit_answer(txt):
            if auto:
                _close_info_panel()
            else:
                _ai_touch()
        return
    if st["mode"] != "idle":
        return
    txt = ai_input.strip()
    if not txt:
        return
    if not ai_api_key():
        ai_log("错误: 请先在设置 → AI Coder 里填写 API Key")
        return
    if not _ai_workdir():
        ai_log("错误: 请先选择工作目录")
        return
    ai_input = ""
    ai_panel = True
    ai_focus = False
    start_ai_job(txt)
    _ai_touch()


def _ai_key(vk, scan):
    global ai_input, ai_answer, ai_focus
    if vk == VK_ESCAPE:
        _close_info_panel()
        return
    if vk == VK_RETURN:
        _ai_submit()
        return
    if vk == VK_BACK:
        if ai_state["question"]:
            ai_answer = ai_answer[:-1]
        else:
            ai_input = ai_input[:-1]
        _ai_touch()
        return
    ch = _vk_to_char(vk, scan)
    if not ch or not ch.isprintable():
        return
    if ai_state["question"]:
        if len(ai_answer) < 500:
            ai_answer += ch
    elif len(ai_input) < 2000:
        ai_input += ch
    _ai_touch()


def _ai_paste():
    global ai_input, ai_answer
    text = "".join(ch for ch in get_clipboard_text() if ch.isprintable() or ch in "\n\t")
    if not text:
        return
    if ai_state["question"]:
        ai_answer = (ai_answer + text.replace("\n", " "))[:500]
    else:
        ai_input = (ai_input + text.replace("\n", " "))[:2000]
    _ai_touch()


def _key_hook(code, wparam, lparam):
    global _key_ctrl, _key_alt
    if code < 0:
        return user32.CallNextHookEx(None, code, wparam, lparam)
    if state in ("seed_open", "seed"):
        target = "seed"
    elif state == "info" and ai_focus and cfg.get("ai_coder"):
        target = "ai"
    else:
        return user32.CallNextHookEx(None, code, wparam, lparam)
    ks = ctypes.cast(lparam, ctypes.POINTER(_KbdLlHookStruct)).contents
    vk = ks.vkCode
    down = wparam in (WM_KEYDOWN, WM_SYSKEYDOWN)
    if vk in (VK_CONTROL, VK_LCONTROL, VK_RCONTROL):
        _key_ctrl = down
        return user32.CallNextHookEx(None, code, wparam, lparam)
    if vk in (VK_MENU, VK_LMENU, VK_RMENU):
        _key_alt = down
        return user32.CallNextHookEx(None, code, wparam, lparam)
    if vk == VK_V and _key_ctrl:
        if down:
            if target == "seed":
                _seed_paste()
            else:
                _ai_paste()
        return 1
    # 修饰键本身以及带 Ctrl/Alt 的组合键照常放行,这样还能切窗口、去浏览器复制文本
    if vk in _PASS_KEYS or _key_ctrl or _key_alt:
        return user32.CallNextHookEx(None, code, wparam, lparam)
    if down:
        if target == "seed":
            _seed_key(vk, ks.scanCode)
        else:
            _ai_key(vk, ks.scanCode)
    return 1


def install_key_hook():
    global _key_hook_handle, _key_hook_proc, _key_ctrl, _key_alt
    if _key_hook_handle is not None:
        return
    _key_ctrl = False
    _key_alt = False
    _key_hook_proc = _HOOKPROC(_key_hook)
    handle = user32.SetWindowsHookExW(WH_KEYBOARD_LL, _key_hook_proc, None, 0)
    if not handle:
        handle = user32.SetWindowsHookExW(WH_KEYBOARD_LL, _key_hook_proc,
                                          kernel32.GetModuleHandleW(None), 0)
    _key_hook_handle = handle or None


def uninstall_key_hook():
    global _key_hook_handle, _key_hook_proc
    if _key_hook_handle is not None:
        user32.UnhookWindowsHookEx(_key_hook_handle)
    _key_hook_handle = None
    _key_hook_proc = None


# ---------------- AI 原生输入浮窗(标准 EDIT,支持中文输入法) ----------------

INPUT_CLASS = "QoderIslandInput"
INPUT_EDIT_ID = 1
GWLP_WNDPROC = -4
WM_CHAR = 0x0102
WM_SETTEXT = 0x000C
WM_SETFONT = 0x0030
WM_ERASEBKGND = 0x0014
WM_KILLFOCUS = 0x0008
WM_SETFOCUS = 0x0007
WM_CTLCOLOREDIT = 0x0133
EM_SETSEL = 0x00B1
EM_SETLIMITTEXT = 0x00C5
SW_SHOW = 5
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
ES_LEFT = 0x0000
ES_AUTOHSCROLL = 0x0080

user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wt.HWND
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.SetForegroundWindow.restype = wt.BOOL
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
user32.AttachThreadInput.restype = wt.BOOL
user32.SetFocus.argtypes = [wt.HWND]
user32.SetFocus.restype = wt.HWND
user32.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.SendMessageW.restype = LRESULT
user32.SetWindowTextW.argtypes = [wt.HWND, wt.LPCWSTR]
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.CallWindowProcW.restype = LRESULT
kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = wt.DWORD
gdi32.CreateSolidBrush.argtypes = [wt.DWORD]
gdi32.CreateSolidBrush.restype = wt.HBRUSH
gdi32.CreateFontW.argtypes = [ctypes.c_int] * 5 + [wt.DWORD] * 8 + [wt.LPCWSTR]
gdi32.CreateFontW.restype = wt.HFONT
gdi32.SetTextColor.argtypes = [wt.HDC, wt.DWORD]
gdi32.SetTextColor.restype = wt.DWORD
gdi32.SetBkColor.argtypes = [wt.HDC, wt.DWORD]
gdi32.SetBkColor.restype = wt.DWORD
gdi32.CreateRoundRectRgn.argtypes = [ctypes.c_int] * 6
gdi32.CreateRoundRectRgn.restype = wt.HRGN
user32.SetWindowRgn.argtypes = [wt.HWND, wt.HRGN, wt.BOOL]
user32.SetWindowRgn.restype = ctypes.c_int
user32.GetFocus.argtypes = []
user32.GetFocus.restype = wt.HWND
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wt.UINT]
user32.SetWindowPos.restype = wt.BOOL

_INPUT_BG = 0x001A1818
_input_class_done = False
_input_class_brush = None


def _popup_text(info):
    n = user32.GetWindowTextLengthW(info["edit"])
    buf = ctypes.create_unicode_buffer(n + 2)
    user32.GetWindowTextW(info["edit"], buf, n + 1)
    return buf.value or ""


def close_text_input(commit=True):
    global input_popup, ai_focus, ai_input, ai_answer
    info = input_popup
    if info is None:
        return
    txt = _popup_text(info) if commit else ""
    input_popup = None
    ai_focus = False
    if commit:
        if info["target"] == "answer":
            ai_answer = txt[:500]
        else:
            ai_input = txt[:2000]
    user32.DestroyWindow(info["frame"])
    if info.get("font"):
        gdi32.DeleteObject(info["font"])
    if info.get("brush"):
        gdi32.DeleteObject(info["brush"])


def commit_text_input():
    global input_popup, ai_focus, ai_input, ai_answer
    info = input_popup
    if info is None:
        return
    txt = _popup_text(info)
    target = info["target"]
    input_popup = None
    ai_focus = False
    if target == "answer":
        ai_answer = txt[:500]
    else:
        ai_input = txt[:2000]
    user32.DestroyWindow(info["frame"])
    if info.get("font"):
        gdi32.DeleteObject(info["font"])
    if info.get("brush"):
        gdi32.DeleteObject(info["brush"])
    _ai_submit()


def _input_edit_proc(h, msg, wp, lp):
    info = input_popup
    if info is not None:
        if msg == WM_KEYDOWN:
            if wp == VK_RETURN:
                commit_text_input()
                return 0
            if wp == VK_ESCAPE:
                close_text_input(commit=True)
                return 0
        elif msg == WM_CHAR and wp in (0x0D, 0x1B):
            return 0
        elif msg == WM_KILLFOCUS:
            info["focus_lost_at"] = time.perf_counter()
        elif msg == WM_SETFOCUS:
            info["focus_lost_at"] = None
        if info.get("old_proc"):
            return user32.CallWindowProcW(info["old_proc"], h, msg, wp, lp)
    return user32.DefWindowProcW(h, msg, wp, lp)


_input_edit_proc_ref = WNDPROC(_input_edit_proc)


def _input_frame_proc(h, msg, wp, lp):
    if msg == WM_CTLCOLOREDIT and input_popup is not None:
        gdi32.SetTextColor(ctypes.c_void_p(wp), 0x00F7F2F2)
        gdi32.SetBkColor(ctypes.c_void_p(wp), _INPUT_BG)
        return input_popup.get("brush") or 0
    if msg == WM_ERASEBKGND:
        return 1
    return user32.DefWindowProcW(h, msg, wp, lp)


_input_frame_proc_ref = WNDPROC(_input_frame_proc)


def _ensure_input_class(hinst):
    global _input_class_done, _input_class_brush
    if _input_class_done:
        return
    _input_class_brush = gdi32.CreateSolidBrush(_INPUT_BG)
    wc = WNDCLASSW()
    wc.hInstance = hinst
    wc.lpfnWndProc = _input_frame_proc_ref
    wc.lpszClassName = INPUT_CLASS
    wc.hbrBackground = _input_class_brush
    user32.RegisterClassW(ctypes.byref(wc))
    _input_class_done = True


def open_text_input(target):
    global input_popup, ai_focus
    if input_popup is not None:
        close_text_input(commit=True)
    rect = _ai_input_rect()
    if rect is None or state != "info":
        return
    uninstall_key_hook()
    f = dpi_f
    rx, ry, rw, rh = rect
    inset = max(4, round(6 * f))
    fx = scene[0] + rx + inset
    fy = scene[1] + ry + inset
    fw = max(20, rw - 2 * inset)
    fh = max(16, rh - 2 * inset)
    hinst = kernel32.GetModuleHandleW(None)
    _ensure_input_class(hinst)
    frame = user32.CreateWindowExW(
        WS_EX_TOOLWINDOW | WS_EX_TOPMOST, INPUT_CLASS, "", WS_POPUP,
        fx, fy, fw, fh, hwnd, None, hinst, None)
    if not frame:
        return
    hrgn = gdi32.CreateRoundRectRgn(0, 0, fw + 1, fh + 1, fh, fh)
    if hrgn:
        user32.SetWindowRgn(frame, hrgn, True)
    padx = max(6, round(10 * f))
    edit = user32.CreateWindowExW(
        0, "EDIT", "", WS_CHILD | WS_VISIBLE | ES_LEFT | ES_AUTOHSCROLL,
        padx, 0, max(10, fw - 2 * padx), fh, frame, INPUT_EDIT_ID, hinst, None)
    if not edit:
        user32.DestroyWindow(frame)
        return
    info = {"frame": frame, "edit": edit, "target": target,
            "old_proc": None, "font": None, "focus_lost_at": None,
            "brush": gdi32.CreateSolidBrush(_INPUT_BG)}
    font = gdi32.CreateFontW(-round(15 * f), 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 0, 0,
                             "Microsoft YaHei UI")
    if font:
        info["font"] = font
        user32.SendMessageW(edit, WM_SETFONT, font, 1)
    text = ai_answer if target == "answer" else ai_input
    user32.SendMessageW(edit, EM_SETLIMITTEXT, 500 if target == "answer" else 2000, 0)
    if text:
        user32.SetWindowTextW(edit, text)
    setlong = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
    setlong.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_void_p]
    setlong.restype = ctypes.c_void_p
    info["old_proc"] = setlong(edit, GWLP_WNDPROC,
                               ctypes.cast(_input_edit_proc_ref, ctypes.c_void_p))
    input_popup = info
    ai_focus = True
    user32.ShowWindow(frame, SW_SHOW)
    user32.SetWindowPos(frame, wt.HWND(-1), 0, 0, 0, 0,
                        0x0002 | 0x0001 | 0x0010)  # SWP_NOMOVE|NOSIZE|NOACTIVATE
    fg = user32.GetForegroundWindow()
    tid_fg = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    tid_me = kernel32.GetCurrentThreadId()
    attached = False
    if tid_fg and tid_fg != tid_me:
        attached = bool(user32.AttachThreadInput(tid_me, tid_fg, True))
    user32.SetForegroundWindow(frame)
    user32.SetFocus(edit)
    if attached:
        user32.AttachThreadInput(tid_me, tid_fg, False)
    user32.SendMessageW(edit, EM_SETSEL, len(text), len(text))


def wnd_proc(h, msg, wparam, lparam):
    global visible, state, scene, drag, drag_moved, drag_dirty, set_off_x, set_off_y, ai_focus
    if msg == WM_LBUTTONDOWN:
        if state == "settings":
            pt = POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            drag = (pt.x, pt.y, set_off_x, set_off_y)
            drag_moved = False
            user32.SetCapture(h)
        return 0
    if msg == WM_MOUSEMOVE:
        if drag is not None and state == "settings":
            pt = POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            dx = pt.x - drag[0]
            dy = pt.y - drag[1]
            if drag_moved or abs(dx) > 4 or abs(dy) > 4:
                drag_moved = True
                nx = min(max((scr_w - set_w_px) // 2 + drag[2] + dx, 0), scr_w - set_w_px)
                ny = min(max((scr_h - set_h_px) // 2 + drag[3] + dy, 0), scr_h - set_h_px)
                set_off_x = nx - (scr_w - set_w_px) // 2
                set_off_y = ny - (scr_h - set_h_px) // 2
                scene = settings_scene()
                drag_dirty = True
        return 0
    if msg == WM_LBUTTONUP:
        if drag is not None:
            moved = drag_moved
            drag = None
            drag_moved = False
            user32.ReleaseCapture()
            if moved:
                return 0
        on_click(lparam)
        return 0
    if msg == WM_HOTKEY:
        if wparam == 1:
            visible = not visible
            if not visible and state in ("seed_open", "seed"):
                # 隐藏时不能让键盘钩子继续吞按键
                uninstall_key_hook()
                state = "dot"
                scene = dot_scene()
            elif not visible and ai_focus:
                if input_popup is not None:
                    close_text_input(commit=True)
                ai_focus = False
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
    global hwnd, scene, cpu_disp, mem_disp, cfg, anim_scale, seed_dirty, drag_dirty
    global state, anim_t0, bar_pending, bar_pending_left, ai_blink, ai_dirty
    global ai_panel, ai_q_auto_open, _ai_layout_key, ai_focus, answer_input_pending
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
    last_live = last_now
    last_sec = int(time.time())
    stopwatch.start()
    media.start()
    github2fa.start()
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
            if now - last_live >= 0.03:
                last_live = now
                if tick_live_bar(datetime.datetime.now()):
                    dirty = True
            if seed_dirty:
                seed_dirty = False
                dirty = True
            if drag_dirty:
                drag_dirty = False
                dirty = True
            layout_key = "%s|%d|%d|%d" % (
                ai_state["mode"], 1 if ai_state["question"] else 0,
                1 if ai_panel else 0, 1 if cfg.get("ai_coder") else 0)
            if layout_key != _ai_layout_key:
                _ai_layout_key = layout_key
                refresh_dims()
                dirty = True
            if ai_state["question"] and input_popup is not None \
                    and input_popup.get("target") != "answer":
                close_text_input(commit=True)
            if ai_state["question"] and not ai_q_auto_open \
                    and input_popup is None and not answer_input_pending:
                if state == "dot":
                    ai_q_auto_open = True
                    ai_panel = True
                    answer_input_pending = True
                    state = "open"
                    anim_t0 = now
                    dirty = True
                elif state == "bar_show" and bar_cur is not None \
                        and bar_cur.get("loop") is AI_BAR:
                    ai_q_auto_open = True
                    ai_panel = True
                    answer_input_pending = True
                    bar_pending = bar_cur
                    bar_pending_left = None
                    state = "bar_norm"
                    anim_t0 = now
                    dirty = True
                elif state == "info":
                    answer_input_pending = True
                    dirty = True
            if answer_input_pending and state == "info":
                answer_input_pending = False
                if input_popup is None:
                    open_text_input("answer")
            if input_popup is not None:
                lost = input_popup.get("focus_lost_at")
                if lost is not None and now - lost > 0.35 \
                        and user32.GetFocus() != input_popup["edit"]:
                    close_text_input(commit=True)
                    dirty = True
            if ai_focus and state == "info" and input_popup is None:
                ph = int(now * 2.0)
                if ph != ai_blink:
                    ai_blink = ph
                    dirty = True
            if _key_hook_handle is not None and state not in ("seed_open", "seed") \
                    and not ai_focus:
                uninstall_key_hook()
            if ai_dirty:
                ai_dirty = False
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
        stop_ai_job()
        stopwatch.stop()
        media.stop()
        github2fa.stop()
        uninstall_key_hook()
        user32.UnregisterHotKey(hwnd, 1)
        user32.UnregisterHotKey(hwnd, 2)
        user32.DestroyWindow(hwnd)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
