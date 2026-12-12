# 探测 Windows「时钟」应用的秒表状态，状态变化时输出一行（UTF-8），供 Dynamic Island 等外部程序读取。
#
# 输出（每行一条，状态切换必发；运行中每 250ms 发一次 tick）：
#   state=running;elapsed=<秒>;estimated=<0|1>;source=<ui|other-page|hidden|closed>;text=<界面读数>
#   state=idle;elapsed=<秒>;estimated=<0|1>;source=...;text=...
#   state=unknown                     还没读到过任何权威状态
#
# source 说明：
#   ui         窗口可见且停在秒表页，读数来自界面（权威）
#   other-page 窗口可见但不在秒表页，界面无秒表元素 -> 沿用上次状态自行推算
#   hidden     窗口最小化/被挂起，UIA 树被卸载 -> 沿用上次状态自行推算
#   closed     时钟进程已退出
# estimated=1 表示 elapsed 是推算值（窗口不可见或不在秒表页时用户无法改变秒表状态，推算安全）
#
# 运行：powershell -NoProfile -ExecutionPolicy Bypass -File clock_stopwatch_probe.ps1 [父进程PID]
# 传入父进程 PID 时，父进程消失（被强杀等）后本脚本自动退出，避免留下孤儿进程。

param([int]$ParentPid = 0)

Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$root = [System.Windows.Automation.AutomationElement]::RootElement
$Tree = [System.Windows.Automation.TreeScope]
$Cond = [System.Windows.Automation.Condition]
$Aid = [System.Windows.Automation.AutomationElement]::AutomationIdProperty

function Find-ById($parent, $id) {
  $c = New-Object System.Windows.Automation.PropertyCondition($Aid, $id)
  return $parent.FindFirst($Tree::Descendants, $c)
}

function Find-ClockWindow {
  foreach ($w in $root.FindAll($Tree::Children, $Cond::TrueCondition)) {
    try {
      if ($w.Current.ClassName -notlike 'ApplicationFrameWindow*') { continue }
      if ($null -ne (Find-ById $w 'StopwatchButton')) { return $w }
    } catch {}
  }
  return $null
}

# 界面读数形如 "1 小时 39 秒 98 毫秒" / "2 秒 99 毫秒"，单位从右往左固定为 毫秒/秒/分钟/小时
function Parse-Elapsed($text) {
  $nums = [regex]::Matches($text, '\d+')
  $n = $nums.Count
  if ($n -eq 0) { return $null }
  $ms = [double]$nums[$n - 1].Value
  $s = 0; $m = 0; $h = 0
  if ($n -ge 2) { $s = [double]$nums[$n - 2].Value }
  if ($n -ge 3) { $m = [double]$nums[$n - 3].Value }
  if ($n -ge 4) { $h = [double]$nums[$n - 4].Value }
  return $h * 3600 + $m * 60 + $s + $ms / 1000
}

$state = ''
$known = $false
$anchorWall = [datetime]::MinValue
$anchorElapsed = 0.0
$prevText = $null
$chgRun = 0
$chgStable = 0
$lastTick = [datetime]::MinValue
$lastKey = ''
$lastEmitElapsed = -1.0
$clockAlive = $true
$loop = 0
$unknownSent = $false

while ($true) {
  $loop++
  if ($ParentPid -gt 0 -and $loop % 8 -eq 0) {
    if (-not (Get-Process -Id $ParentPid -ErrorAction SilentlyContinue)) { exit 0 }
  }
  $win = Find-ClockWindow
  $readOk = $false
  $t = $null
  $b = $null

  if ($null -ne $win) {
    $play = Find-ById $win 'StopwatchPlayPauseButton'
    $text = Find-ById $win 'StopwatchTimerText'
    if ($null -ne $play -and $null -ne $text) {
      try {
        $t = $text.Current.Name
        $b = $play.Current.Name
        $readOk = $true
      } catch { $readOk = $false }
    }
  }

  if ($readOk) {
    $fresh = $false
    if ($null -eq $prevText) { $fresh = $true; $chgRun = 0; $chgStable = 0 }
    elseif ($t -ne $prevText) { $chgRun++; $chgStable = 0 }
    else { $chgRun = 0; $chgStable++ }
    $prevText = $t
    if ($chgRun -ge 2) { $state = 'running' }
    elseif ($chgStable -ge 2) { $state = 'idle' }
    if ($state -eq '') { $state = 'idle' }
    $el = Parse-Elapsed $t
    if ($null -eq $el) { $el = $anchorElapsed }
    $known = $true
    $anchorWall = Get-Date
    $anchorElapsed = $el
    $source = 'ui'
    $estimated = 0
    $clockAlive = $true
    $unknownSent = $false
  } else {
    $prevText = $null
    $chgRun = 0
    $chgStable = 0
    if ($null -ne $win) {
      $source = 'other-page'
      $clockAlive = $true
    } else {
      if ($loop % 8 -eq 0) {
        $clockAlive = [bool](Get-Process -Name Time -ErrorAction SilentlyContinue)
      }
      $source = if ($clockAlive) { 'hidden' } else { 'closed' }
    }
    if (-not $known) {
      if (-not $unknownSent) { $unknownSent = $true; Write-Output 'state=unknown' }
      Start-Sleep -Milliseconds 200
      continue
    }
    $unknownSent = $false
    if ($state -eq 'running') {
      $el = $anchorElapsed + ((Get-Date) - $anchorWall).TotalSeconds
    } else {
      $el = $anchorElapsed
    }
    $estimated = 1
  }

  $line = "state={0};elapsed={1:F3};estimated={2};source={3}" -f $state, $el, $estimated, $source
  if ($source -eq 'ui') { $line += ";text={0}" -f $t }

  $key = "{0}|{1}|{2}" -f $state, $source, $estimated
  $now = Get-Date
  $need = $false
  if ($key -ne $lastKey) { $need = $true }
  elseif (($now - $lastTick).TotalMilliseconds -ge 250) {
    if ($state -eq 'running') { $need = $true }
    elseif ([math]::Abs($el - $lastEmitElapsed) -ge 0.05) { $need = $true }
  }
  if ($need) {
    $lastKey = $key
    $lastTick = $now
    $lastEmitElapsed = $el
    Write-Output $line
  }

  Start-Sleep -Milliseconds 120
}
