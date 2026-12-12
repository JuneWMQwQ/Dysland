# 读取 Windows 全局媒体会话(GSMTC),状态变化时输出一行 JSON(UTF-8),供 dynamic_island.py 读取。
#
# 输出(只在内容变化时发,每 500ms 轮询一次):
#   {"state":"playing","app":"msedge.exe","title":"...","artist":"..."}
#   {"state":"paused", ...}   当前媒体被暂停(保留显示)
#   {"state":"idle", ...}     没有正在播放的媒体 / 已停止 / 会话已关闭
#
# 选中的会话规则:
#   1. 有应用刚开始播放(上一轮不是 Playing) -> 切到它
#   2. 否则沿用当前应用,只要它还在播放
#   3. 否则退到任意一个正在播放的会话
#   4. 都不在播放时,若当前应用只是暂停 -> 保持并标记 paused
#   5. 其余情况(停止 / 会话关闭 / 从没播放过) -> idle
#
# 运行: powershell -NoProfile -ExecutionPolicy Bypass -File media_probe.ps1 [父进程PID]
# 传入父进程 PID 时,父进程消失(被强杀等)后本脚本自动退出,避免留下孤儿进程。

param([int]$ParentPid = 0)

Add-Type -AssemblyName System.Runtime.WindowsRuntime
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]

function Await($WinRtTask, $ResultType) {
  $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
      $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
      $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
  $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
  $netTask = $asTask.Invoke($null, @($WinRtTask))
  $netTask.Wait(-1) | Out-Null
  return $netTask.Result
}

try {
  $mgr = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
} catch {
  Write-Output '{"state":"idle","app":"","title":"","artist":""}'
  exit 1
}

$current = ''
$prev = @{}
$lastLine = ''
$loop = 0

while ($true) {
  $loop++
  if ($ParentPid -gt 0 -and $loop % 2 -eq 0) {
    if (-not (Get-Process -Id $ParentPid -ErrorAction SilentlyContinue)) { exit 0 }
  }
  $items = @()
  try { $sessions = $mgr.GetSessions() } catch { $sessions = @() }
  foreach ($s in $sessions) {
    try {
      $info = $s.GetPlaybackInfo()
      $props = Await ($s.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
      $items += [pscustomobject]@{
        app    = [string]$s.SourceAppUserModelId
        status = [string]$info.PlaybackStatus
        title  = [string]$props.Title
        artist = [string]$props.Artist
      }
    } catch {}
  }

  $playing = @($items | Where-Object { $_.status -eq 'Playing' -or $_.status -eq 'Changing' })
  $newPlaying = @($playing | Where-Object { -not $prev.ContainsKey($_.app) -or ($prev[$_.app] -ne 'Playing' -and $prev[$_.app] -ne 'Changing') })

  $pick = $null
  if ($newPlaying.Count -gt 0) {
    $pick = $newPlaying[0]
    $current = $pick.app
  } elseif ($playing.Count -gt 0) {
    $pick = $playing | Where-Object { $_.app -eq $current } | Select-Object -First 1
    if ($null -eq $pick) { $pick = $playing[0] }
    $current = $pick.app
  } elseif ($current -ne '') {
    $pick = $items | Where-Object { $_.app -eq $current -and $_.status -eq 'Paused' } | Select-Object -First 1
    if ($null -eq $pick) { $current = '' }
  }

  $prev = @{}
  foreach ($it in $items) { $prev[$it.app] = $it.status }

  if ($null -eq $pick) {
    $obj = [ordered]@{ state = 'idle'; app = ''; title = ''; artist = '' }
  } else {
    $st = if ($pick.status -eq 'Paused') { 'paused' } else { 'playing' }
    $obj = [ordered]@{ state = $st; app = $pick.app; title = $pick.title; artist = $pick.artist }
  }

  $line = ($obj | ConvertTo-Json -Compress)
  if ($line -ne $lastLine) {
    $lastLine = $line
    Write-Output $line
  }

  Start-Sleep -Milliseconds 500
}
