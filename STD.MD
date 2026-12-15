# step2 · HTML 卡片编写标准

本文档规定 Dysland `step2` 中内嵌 HTML/CSS 的写法。`step2` 由灵动岛内置的轻量渲染器直接绘制到 GDI+ 画布上，**不是**浏览器/WebView，只支持本文列出的标签与 CSS 子集，写法请严格遵循以下标准。

---

## 1. 基本语法

```
step2
{
    long = 260
    high = 120
    time = 3
    code
    {
        <div>HTML 代码写在这里</div>
    }
}
```

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `long` | 是 | 卡片宽度（逻辑像素，会乘以系统 DPI 缩放）。会被钳制在 `圆点直径 × 2 ~ 屏幕宽 - 40` 之间 |
| `high` | 是 | 卡片高度（逻辑像素）。会被钳制在 `圆点直径 ~ 屏幕高 - 边距 - 24` 之间 |
| `time` | 否 | 停留秒数，默认 3，范围 0.5 ~ 60；`loop` 中忽略 |
| `code` | 是 | `code { ... }` 内为原始 HTML 文本，`{ ... }` 按花括号配对识别，可以包含任意 HTML/CSS |

- `long` / `high` 的值是表达式，可写数字或计算式（如 `long = 120 + 140`）。
- 卡片圆角固定为 `min(16, 高/2, 宽/2)`，背景为纯黑，文字为纯白。
- 卡片自动水平居中、贴屏幕顶部，出现在「圆点 → 长条」的位置。
- `step2` 可写在三处：
  - 顶层直接写：加载后立即执行一次；
  - `when [条件] { step2 { ... } }`：条件由假变真时执行一次；
  - `loop when [条件] { step2 { ... } }`：条件成立期间常驻，**内容每秒重新替换系统变量并重新渲染**。
- 多插件用独占一行的 `---` 分隔，规则与 `step1` 相同。
- 同一份 `code` 每 1 秒最多重新求值一次；`loop` 中内容不变时不会重绘。

---

## 2. 系统变量

`code` 整段文本在渲染前会做占位符替换，HTML 文本、属性值里都可以使用：

| 占位符 | 含义 | 示例值 |
| --- | --- | --- |
| `{cpu}` | CPU 占用百分比，纯数字整数（0~100） | `37` |
| `{memory}` | 内存占用百分比，纯数字整数（0~100） | `62` |
| `{net_up}` | 当前上传网速，字节/秒，整数 | `1234` |
| `{net_down}` | 当前下载网速，字节/秒，整数 | `56789` |
| `{time_hour}` | 当前小时，两位字符串 | `09` |
| `{time_minute}` | 当前分钟，两位字符串 | `05` |
| `{time_second}` | 当前秒，两位字符串 | `03` |
| `{stopwatch_status}` | 秒表状态（`OPEN` / `CLOSE` 等） | `OPEN` |
| `{stopwatch_h}` `{stopwatch_m}` `{stopwatch_s}` `{stopwatch_ms}` | 秒表时/分/秒/毫秒 | `00` / `01` / `23` / `45` |

注意：

- 百分比变量**不带 `%`**，需要时自己写 `{cpu}%`。
- `{net_up}` / `{net_down}` 的单位是字节/秒（B/s），均为整数；HTML 内不能做除法换算，建议直接显示 `B/s`（或改用 `step1` 表达式自行换算）。
- 未知占位符（如 `{foo}`）保持原样输出，不会报错。
- 变量每个整秒刷新一次，值可能带平滑过渡，属于正常现象。

---

## 3. 强制白字黑底（主题规则）

无论 HTML/CSS 里怎么写颜色，**最终只允许白色前景 + 黑色背景**：

- 所有文字强制白色（`#FFFFFF`），透明度只受卡片整体淡入淡出影响。
- 卡片背景强制纯黑，圆角外透明。
- 边框 / 分割线强制为白色半透明：边框透明度约 40%（alpha `0x66`），`<hr>` 与默认线条约 33%（alpha `0x55`）。
- 以下 CSS 属性会被**直接忽略**：
  `color`、`background`、`background-color`、`background-image`、`box-shadow`、`text-shadow`、`-webkit-text-fill-color`、`text-fill-color`、`opacity`、`filter`、`outline-color`。
- 不要依赖颜色表达状态（红/绿/黄都显示为白色）。要用层级区分信息时请用：
  - 字号大小（`font-size`）
  - 粗体 / 斜体（`font-weight`、`font-style`）
  - 边框 / 圆角 / 分割线（`border`、`border-radius`、`hr`）
  - 布局间距（`padding`、`margin`、`gap`、`flex`）
  - 文本符号（如 `★`、`●`、`✓`、`→`）

> 推荐所有卡片统一采用「深色仪表盘」风格：`display: flex` 排列数据块，数据块用 `border` + `border-radius` + `padding` 做卡片，小字标签 + 大字数值。

---

## 4. 支持的 HTML 标签

`<style>` 内的 CSS 会被提取生效；其余标签按下表处理，**不支持** `<img>`、`<video>`、`<canvas>`、`<svg>`、`<iframe>`、`<input>`、`<button>`、表单控件、JS（`<script>` 内容不执行）。

| 类别 | 标签 | 行为 |
| --- | --- | --- |
| 结构/块级 | `html` `body` `div` `p` `h1`~`h6` `section` `article` `header` `footer` `main` `nav` `aside` `blockquote` `pre` `hr` `center` `form` `fieldset` `figure` `figcaption` `dl` `dt` `dd` | 默认 `display: block`，自上而下排列 |
| 标题/段落 | `h1`~`h6`、`p` | 默认粗体（标题）与上下外边距；字号：h1 24 / h2 21 / h3 18 / h4 16 / h5 14 / h6 13 |
| 列表 | `ul` `ol` `li` | `ul`/`ol` 左侧缩进 16px；`li` 自动在行首加 `• ` 圆点（`ol` 也显示为圆点，不自动编号） |
| 行内 | `span` `a` `b` `strong` `i` `em` `u` `ins` `s` `del` `strike` `small` `big` `sub` `sup` `code` `kbd` `mark` 等 | 默认 `display: inline`；`b`/`strong` 粗体，`i`/`em` 斜体，`u`/`ins` 下划线，`s`/`del` 删除线，`small` 0.85 倍，`big` 1.2 倍 |
| 表格 | `table` `thead` `tbody` `tfoot` `tr` `td` `th` | 简化实现：`tr` 是横向 flex 行，`td`/`th` 自动等分所在行（`flex-grow: 1`），`th` 粗体，单元格默认 `padding: 2px 4px`；不支持 `colspan`/`rowspan`/列宽 |
| 换行/分割 | `br` `hr` | `br` 强制换行；`hr` 画一条白色半透明横线 |
| 预格式 | `pre` | 保留空格与换行（`white-space: pre`），`tab` 转 4 空格 |
| 样式/隐藏 | `style` `script` `head` `title` `meta` `link` `noscript` `template` | 不显示；只读取 `<style>` 里的 CSS。`<head>` 外的 `<style>` 同样生效 |
| 自闭合/空元素 | `meta` `link` `img` `input` `br` `hr` 等 | 不产生输出（`br`/`hr` 除外） |

- 未知标签按**行内**处理，保留其子内容。
- 属性只识别 `class`、`id`、`style`；其他属性（`onclick`、`src`、`href` 等）忽略。
- HTML 不要求严格闭合，但建议规范闭合；未闭合标签会按就近祖先自动收尾，不会报错。
- 文本中的 HTML 实体（`&amp;` `&lt;` `&gt;` `&nbsp;` `&#26085;` 等）会正常解码。
- `code { ... }` 外层按花括号配平扫描，因此 HTML/CSS 中的 `{` 与 `}` 必须成对出现（CSS 规则块正常写即可）；正文里需要单独出现 `}` 时请用实体 `&#125;` 代替。

---

## 5. 支持的 CSS

### 5.1 选择器与级联

支持：

- `*` 通配
- 标签：`div`、`span`、`p`、`td`
- 类：`.card`
- ID：`#app`
- 复合：`div.card.big`、`td.r`、`#app .row`
- 后代组合：`.a .b`（空格）
- 子代组合：`.a > .b`
- 并列选择器：`.a, .b { ... }`

不支持（会被忽略或错误匹配，请勿使用）：

- 属性选择器 `[type=...]`
- 兄弟选择器 `+`、`~`
- 动态伪类 `:hover`、`:first-child`、`:nth-child()` 等（伪类部分会被剥离，规则退化为匹配选择器前半段）
- 伪元素 `::before`、`::after`
- CSS 变量 `--x` / `var(--x)`、`calc()`、`inherit`/`initial` 单位

级联规则：

1. 按优先级排序：ID 每个 +100，类每个 +10，标签每个 +1（`*` 不计）。
2. 优先级相同时后写的规则覆盖先写的。
3. 行内 `style="..."` 最后应用，覆盖所有样式表规则（被强制忽略的颜色类属性除外）。
4. `!important` 会被去掉按普通声明处理。

### 5.2 支持的属性

| 属性 | 支持的值 | 说明 |
| --- | --- | --- |
| `display` | `block` `flex` `inline` `inline-block` `inline-flex` `inline-table` `none` | `inline-block` 按 `inline` 处理；`inline-flex` 按 `flex` |
| `flex-direction` | `row` `column` | 仅用于 `display: flex` |
| `justify-content` | `flex-start` `flex-end` `center` `space-between` `space-around` `space-evenly`（含别名 `start` `end` `left` `right`） | 主轴对齐；`column` 方向也可用 |
| `align-items` | `stretch` `flex-start` `flex-end` `center`（含 `start` `end`） | 交叉轴对齐；`row` 时 `stretch` 需父容器有确定高度才生效 |
| `gap` / `row-gap` / `column-gap` | 单个长度值（`px` `em` `rem` `pt`） | 不支持双值写法 `gap: 4px 8px` |
| `flex` | `none` / 单数字（如 `flex: 1`）/ 长度优先值（如 `flex: 0 0 80px`） | 数字即 `flex-grow`；长度会作为 `width` |
| `flex-grow` | 数字 | 无 `flex-shrink` / `flex-basis` / `flex-wrap`，不换行 |
| `font-size` | `px` `pt` `em` `rem` `%` 及关键字 `xx-small` ~ `xx-large` | 默认 14px；`em` 相对父字号，`rem` 相对 14px；最小 5px、最大 400px |
| `font-weight` | `bold` `bolder` `normal` `lighter` 或数字（≥600 视为粗体） | 只有粗/常规两档 |
| `font-style` | `italic` `oblique` `normal` | |
| `text-decoration` / `text-decoration-line` | `none` `underline` `line-through`（可组合） | |
| `text-align` | `left` `center` `right` `justify`（含 `start` `end`） | `justify` 按左对齐绘制 |
| `white-space` | `normal` `nowrap` `pre` `pre-wrap` `pre-line` | `pre-line` 等同 `pre-wrap` |
| `line-height` | 无单位数字（倍数）或长度值 | 默认约 1.35 倍字号 |
| `padding` / `margin` | 1~4 个长度值简写 | 支持 `padding-top/right/bottom/left`、`margin-*` 单独设置 |
| `border` | `1px solid #fff`、`1px` 等 | 只取宽度，样式和颜色被忽略；支持 `border-top/right/bottom/left` 单独设置与 `border-width` 简写；无边框写 `border: 0` |
| `border-radius` | 长度或 `%` | 会被钳制不超过宽高一半 |
| `width` / `height` | `px` `%` `em` `rem` `pt` 或 `auto` | **border-box**：宽度包含 padding 与 border；`width` 的 `%` 相对父内容宽度，`height` 的 `%` **相对整张卡片高度**；`width: 100%` 占满父容器 |
| `box-sizing` | 任意值 | 接受但始终按 `border-box` 计算 |
| `overflow`、`overflow-x/y` | 任意值 | 忽略；超出卡片区域的内容直接裁剪 |

**不支持的 CSS**（写了也不生效，不要依赖）：

`position`、`top/left/right/bottom`、`float`、`clear`、`z-index`、`opacity`、`visibility`、`overflow`、`max-width`、`min-width`、`max-height`、`min-height`、`grid` 系列、`transform`、`transition`、`animation`、`font-family`、`letter-spacing`、`word-spacing`、`text-overflow`、`vertical-align`、`object-fit`、`cursor`、`background*`、`color`、`box-shadow`、`text-shadow`、`filter`、`outline*`。

### 5.3 长度与布局说明

- 所有长度按系统 DPI 缩放；逻辑 px 即 CSS px 语义。
- 盒子模型固定为 `border-box`，`width` 包含 `padding` 与 `border`。
- 默认布局为文档流：块级自上而下，行内文本按宽度自动换行。
  - 中文逐字可断行，英文按单词断行，超长单词/数字按字符强制拆行。
  - 默认 `white-space: normal` 会折叠连续空白（含换行）。
  - `white-space: nowrap` 不换行，可能溢出被裁剪。
- Flex 布局只支持**单行**、不换行，也不支持 `order` / `align-self` / `align-content`。
  - `row`：子项宽度由 `width`、`flex-grow` 或内容固有宽度决定；空间不足时非固定宽度项按比例缩放。
  - `column`：子项高度由内容决定；容器有确定高度时，剩余高度按 `flex-grow` 分配，否则按 `justify-content` 作为剩余空白分配。
- 卡片内容超出 `long × high` 的部分会被直接裁剪，不会出现滚动条。请自行控制内容高度，避免文字被截断。
- 没有块级 `margin` 折叠：相邻块的上/下 margin 会累加。
- 不支持 `inline-block` 设置宽高（按行内处理）；需要并排定宽块请用 `display: flex`。

---

## 6. 推荐写法模板

### 6.1 CPU / 内存 双卡片（推荐）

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
            .card {
                flex: 1;
                border: 1px solid #fff;
                border-radius: 8px;
                padding: 6px 10px;
            }
            .label { font-size: 12px; text-align: center; }
            .big { font-size: 26px; font-weight: bold; text-align: center; }
            </style>
            <div class="row">
              <div class="card">
                <div class="label">CPU</div>
                <div class="big">{cpu}%</div>
              </div>
              <div class="card">
                <div class="label">内存</div>
                <div class="big">{memory}%</div>
              </div>
            </div>
        }
    }
}
```

### 6.2 时钟 + 日期 + 网速

```
name:时钟
loop when [true]
{
    step2
    {
        long = 220
        high = 92
        code
        {
            <style>
            body { margin: 0; padding: 8px 12px; }
            .time { font-size: 34px; font-weight: bold; text-align: center; }
            .sub { font-size: 12px; text-align: center; }
            .line { display: flex; justify-content: space-between; font-size: 11px; margin-top: 4px; }
            </style>
            <div class="time">{time_hour}:{time_minute}:{time_second}</div>
            <div class="sub">系统状态</div>
            <div class="line">
              <span>↑ {net_up} B/s</span>
              <span>↓ {net_down} B/s</span>
            </div>
        }
    }
}
```

### 6.3 列表 / 任务面板（表格布局）

```
name:服务状态
loop when [true]
{
    step2
    {
        long = 240
        high = 130
        code
        {
            <style>
            .title { font-size: 14px; font-weight: bold; padding: 8px 10px 4px; }
            table { width: 100%; }
            td { font-size: 12px; padding: 3px 10px; }
            td.r { text-align: right; }
            hr { border: 0; border-top: 1px solid #fff; margin: 4px 0; }
            </style>
            <div class="title">服务状态</div>
            <table>
              <tr><td>CPU</td><td class="r">{cpu}%</td></tr>
              <tr><td>内存</td><td class="r">{memory}%</td></tr>
              <tr><td>时段</td><td class="r">{time_hour}:{time_minute}</td></tr>
            </table>
            <hr>
            <div style="font-size: 11px; padding: 0 10px;">✓ 一切正常</div>
        }
    }
}
```

---

## 7. 检查清单（写完前逐项确认）

1. `step2 { }` 内 `long`、`high`、`code { ... }` 都齐全；`code` 的花括号成对闭合。
2. 没有使用 `color` / `background` / `opacity` / `box-shadow` 等会被忽略的属性。
3. 没有使用 `position`、`grid`、`float`、`animation`、`img`、`svg`、`script`。
4. 宽度使用 `flex: 1` 或 `width: 100%`，避免写死超过 `long` 的像素宽度。
5. 所有内容总高度不超过 `high`（建议预留 4~8px 余量），否则底部会被裁剪。
6. 百分比系统变量后自己补 `%`，如 `{cpu}%`。
7. 需要每秒刷新时写成 `loop when [条件]`；一次性提示用顶层或 `when`。
8. 在设置面板的插件编辑器里保存后，若解析失败会弹窗提示错误位置。
