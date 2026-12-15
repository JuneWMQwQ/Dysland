# Dysland · Windows 桌面灵动岛

一个用纯 Python + Win32 (ctypes) + GDI+ 实现的 Windows 顶部灵动岛小组件，自带一套可编程的插件语言 **Dysland**。

- 无第三方依赖，只需系统自带的 Python
- 圆点 → 长条 → 信息面板 → 设置面板的全套动画
- 实时 CPU / 内存 / 网速监控
- Dysland 插件：按时间条件弹出消息长条（`step1`）或自绘 HTML 卡片（`step2`），支持 `loop` 循环常驻、每秒刷新的系统变量与时间
- 支持开机自启、动画速度调节、互联网插件与自定义插件

## 运行

环境：Windows 10 / 11，Python 3（带 `pyw` 或 `pythonw` 即可，无需 pip 安装任何包）。

```
双击 启动灵动岛.bat
```

或手动运行：

```
pythonw dynamic_island.py
```

启动后屏幕顶部中央出现一个黑色圆点。

## 交互

| 操作 | 效果 |
| --- | --- |
| 点击顶部圆点 | 先横向拉成长条，再向下拉成信息面板（CPU / 内存 / 网速 + 设置按钮） |
| 信息面板内点「设置」 | 收回成球，自由落体到屏幕中央，悬浮晃动后展开设置面板 |
| 设置面板左上角红点 | 内容淡出，缩回成球，漂浮回顶部原位 |
| 信息面板其他位置 | 收回成圆点 |
| 点击插件长条 | 先调整到标准长条宽度，再下拉成信息面板；面板收回时若插件时长未用完，会先缩回长条、恢复原宽度继续显示 |
| `Ctrl + Alt + I` | 显示 / 隐藏 |
| `Ctrl + Alt + Q` | 退出 |

## 设置面板

- **开机自启**：写入注册表 `Software\Microsoft\Windows\CurrentVersion\Run`
- **显示网速**：控制信息面板底部的网速行
- **动画速度**：0.7× / 1.0× / 1.4×
- **互联网插件**：填写一个直接返回 Dysland 源码的 URL
- **自定义插件**：在内置编辑器中编写 Dysland 源码
- 插件列表最多显示 5 个，点右侧 ✕ 删除

配置保存在程序目录的 `config.json`，首次修改设置时自动创建。

## Dysland 插件语言

### 最小示例

```
launguage [dysland]
name:整点报时
when [time.second == "10"]
{
    step1
    {
        part1 = "整点报时"
        part2 = time.hour + ":" + time.minute + ":" + time.second
        time = 5
    }
}
```

每分钟的第 10 秒，岛上弹出 5 秒长的双栏长条：`part1` 居左，`part2` 居右。

### 文件结构

```
# 注释
launguage [dysland]        # 可选；launguage / language 都能识别，目前只支持 dysland
name:插件名称               # 必填
when [条件] { step1 {...} }  # 条件从假变真时执行一次（也可以是 step2）
loop when [条件] { step1 {...} }  # 条件成立期间循环执行（也可以是 step2）
step1 { ... }              # 顶层直接写，加载后立即执行一次
step2 { ... }              # 顶层直接写 HTML 卡片，加载后立即执行一次
```

### step1 字段

`step1` 的每个字段独占一行，`字段 = 表达式`，值取到行尾。

| 字段 | 说明 |
| --- | --- |
| `part1` | 长条左侧文字（必填） |
| `part2` | 长条右侧文字（必填） |
| `time` | 长条停留秒数，可省略（默认 3），实际限制在 0.5 ~ 60 秒；`loop` 中被忽略 |

长条宽度约为 `max(左右文本宽度) * 2 + 圆点直径`，最宽不超过「屏幕宽 - 40px」。

### step2 字段

`step2` 在长条位置绘制一张 `long × high` 的圆角卡片，内部用 HTML + CSS 排版，**强制白字黑底**：

```
step2
{
    long = 260
    high = 100
    time = 3
    code
    {
        <style>
        .row { display: flex; gap: 8px; padding: 10px 12px; }
        .card { flex: 1; border: 1px solid #fff; border-radius: 8px; padding: 6px 10px; }
        .label { font-size: 12px; text-align: center; }
        .big { font-size: 26px; font-weight: bold; text-align: center; }
        </style>
        <div class="row">
          <div class="card"><div class="label">CPU</div><div class="big">{cpu}%</div></div>
          <div class="card"><div class="label">内存</div><div class="big">{memory}%</div></div>
        </div>
    }
}
```

| 字段 | 说明 |
| --- | --- |
| `long` | 卡片宽度（逻辑像素，必填，受 DPI 缩放与屏幕上限约束） |
| `high` | 卡片高度（逻辑像素，必填） |
| `code` | `code { ... }` 内写原始 HTML，按花括号配对识别 |
| `time` | 停留秒数，可省略（默认 3），范围 0.5 ~ 60；`loop` 中被忽略 |

- HTML 渲染器是内置的纯 GDI+ 轻量实现，不是浏览器/WebView，只支持有限的标签与 CSS 子集
- 所有文字强制白色、背景强制黑色，`color` / `background` 等颜色属性会被忽略
- 边框、圆角、`flex` 布局、字号字重、表格、列表、`<hr>` 等可用
- **完整编写标准（支持标签、CSS 清单、示例、检查清单）见 [STD.MD](STD.MD)**

### 系统变量

字符串与 `step2` 的 HTML 代码中可使用占位符，每次求值时替换为数字：

| 占位符 | 说明 |
| --- | --- |
| `{cpu}` | CPU 占用百分比整数（0~100），不带 `%` |
| `{memory}` | 内存占用百分比整数（0~100），不带 `%` |
| `{net_up}` / `{net_down}` | 上传 / 下载网速，字节/秒整数 |
| `{time_hour}` / `{time_minute}` / `{time_second}` | 当前时 / 分 / 秒，两位数字字符串 |
| `{stopwatch_status}` 等 | 秒表占位符，用法同前 |

未知占位符原样保留。

### 表达式

- 字符串：`"整点"`，支持 `\n` `\t` `\"` `\\` 转义
- 数字：`10`、`3.5`，布尔：`true` / `false`
- 时间变量：`time.hour`、`time.minute`、`time.second`，均为两位数字符串（如 9 点 5 分 3 秒时 `time.hour == "09"`）
- 运算符优先级：`||` → `&&` → `== !=` → `< <= > >=` → `+ -` → `* / %` → `! - ( )`

求值规则：

- 除数为 0 时返回 0，不抛异常
- `+` 只要有一边是字符串就做拼接，如 `time.hour + ":" + time.minute` → `"09:05"`
- `==` / `!=` 在两边都是字符串时按字符串比较，否则尝试转数字比较，所以 `time.second == "10"` 和 `time.second == 10` 都成立
- 比较运算符优先按数字比较，`time.second > 30` 可用
- `!` 按真值取反：空字符串为假，非空字符串为真

### 触发语义

- **`when` 上升沿**：只有条件由假变真才执行一次；条件需要至少「假」过一次才能再次触发，因此写永远为真的条件只会触发一次。
- **`loop` 电平**：条件成立期间长条常驻，条件变假才收起。循环体的文本每秒重新求值，`time.xxx` 实时更新，适合做时钟、倒计时之类的常驻显示。
- 条件每秒检测一次（跟随系统秒数变化），精度为 1 秒。
- 触发结果进入队列（最多 10 条），只有灵动岛收回成圆点后才开始播放，避免打断信息面板或设置面板；多条排队串行播放。
- 点击 `loop` 长条会展开信息面板，面板收回后若条件仍成立则继续显示。

### 示例

**实时时钟（`loop` 常驻）**

```
name:实时时钟
loop when [true]
{
    step1
    {
        part1 = "现在"
        part2 = time.hour + ":" + time.minute + ":" + time.second
    }
}
```

**常驻系统仪表盘（`loop` + `step2`）**

```
name:系统仪表盘
loop when [true]
{
    step2
    {
        long = 260
        high = 96
        code
        {
            <style>
            body { margin: 0; }
            .row { display: flex; gap: 8px; padding: 10px 12px; }
            .card { flex: 1; border: 1px solid #fff; border-radius: 8px; padding: 6px 10px; }
            .label { font-size: 12px; text-align: center; }
            .big { font-size: 26px; font-weight: bold; text-align: center; }
            </style>
            <div class="row">
              <div class="card"><div class="label">CPU</div><div class="big">{cpu}%</div></div>
              <div class="card"><div class="label">内存</div><div class="big">{memory}%</div></div>
            </div>
        }
    }
}
```

**整点提醒（只在 0 分 0 秒出现一次）**

```
name:整点
when [time.minute == "00" && time.second == "00"]
{
    step1
    {
        part1 = "整点报时"
        part2 = time.hour + ":00"
        time = 6
    }
}
```

**半点常驻（30 分整的整分钟内显示）**

```
name:半点
loop when [time.minute == "30"]
{
    step1
    {
        part1 = "半点"
        part2 = time.hour + ":" + time.minute + ":" + time.second
    }
}
```

### 限制

- 时间精度为 1 秒，不支持亚秒级刷新
- `step1` 只有左右两段纯文本，没有样式项
- `step2` 使用内置轻量 HTML/CSS 渲染器，不是完整浏览器：不支持图片、JS、颜色/背景、动画、`position`、`grid`、滚动等，具体支持范围见 [STD.MD](STD.MD)
- 没有变量定义、循环嵌套、函数和条件分支
- 系统数据仅提供 `{cpu}` `{memory}` `{net_up}` `{net_down}` 等占位符，没有更多传感器或自定义数据源

## 项目结构

```
dynamic_island.py     主程序（窗口、动画、渲染、Dysland 解析器、step2 HTML 渲染器）
启动灵动岛.bat        用 pythonw 无控制台启动
STD.MD                step2 内嵌 HTML/CSS 编写标准
config.json           本地配置（插件列表、设置项）
```

## 实现说明

- 窗口使用 `WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_NOACTIVATE`，通过 `UpdateLayeredWindow` 做逐像素透明叠加
- 全部内容由 GDI+ 绘制，圆角路径、文字测量与对齐均为手写 ctypes 绑定
- `step2` 的 HTML 由 `html.parser` 构建 DOM + 自写 CSS 级联与流式/Flex 布局，最终转为 GDI+ 文本/边框/线条绘制指令，不依赖 WebView
- CPU 来自 `GetSystemTimes`，内存来自 `GlobalMemoryStatusEx`，网速来自 `GetIpStatistics`，采样间隔 1 秒，显示值带平滑跟随
- Dysland 由手写的词法分析、表达式解析器（仿 C++ 子集）和程序解析器组成，运行时每秒求值一次
