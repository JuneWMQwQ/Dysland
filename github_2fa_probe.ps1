# 探测浏览器是否打开了 GitHub 两步验证页面,状态变化时输出一行(UTF-8),供 Dynamic Island 读取。
#
# 输出:
#   state=open    某个浏览器窗口的地址栏 URL 以 https://github.com/sessions/two-factor/app 开头
#   state=closed  没有找到这样的窗口
#
# 扫描所有 Chromium 内核(Chrome_WidgetWin*)与 Firefox(MozillaWindowClass*)窗口的地址栏,
# 因此不限定具体浏览器。
#
# 运行: powershell -NoProfile -ExecutionPolicy Bypass -File github_2fa_probe.ps1 [父进程PID]
# 传入父进程 PID 时,父进程消失(被强杀等)后本脚本自动退出,避免留下孤儿进程。

param([int]$ParentPid = 0)

Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$root = [System.Windows.Automation.AutomationElement]::RootElement
$Tree = [System.Windows.Automation.TreeScope]
$Cond = [System.Windows.Automation.Condition]
$CT = [System.Windows.Automation.AutomationElement]::ControlTypeProperty
$EditCond = New-Object System.Windows.Automation.PropertyCondition($CT, [System.Windows.Automation.ControlType]::Edit)
$ValuePattern = [System.Windows.Automation.ValuePattern]::Pattern
$Target = 'https://github.com/sessions/two-factor/app'

$last = ''
$loop = 0

while ($true) {
  $loop++
  if ($ParentPid -gt 0 -and $loop % 4 -eq 0) {
    if (-not (Get-Process -Id $ParentPid -ErrorAction SilentlyContinue)) { exit 0 }
  }

  $found = $false
  foreach ($w in $root.FindAll($Tree::Children, $Cond::TrueCondition)) {
    try {
      $cls = $w.Current.ClassName
      if ($cls -notlike 'Chrome_WidgetWin*' -and $cls -notlike 'MozillaWindowClass*') { continue }
      foreach ($e in $w.FindAll($Tree::Descendants, $EditCond)) {
        $pat = $null
        try {
          if (-not $e.TryGetCurrentPattern($ValuePattern, [ref]$pat)) { continue }
          $val = $pat.Current.Value
        } catch { continue }
        if ($val -and $val.StartsWith($Target, [System.StringComparison]::OrdinalIgnoreCase)) {
          $found = $true
          break
        }
      }
    } catch {}
    if ($found) { break }
  }

  $line = if ($found) { 'state=open' } else { 'state=closed' }
  if ($line -ne $last) { $last = $line; Write-Output $line }

  Start-Sleep -Milliseconds 800
}
