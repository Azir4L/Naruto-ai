Get-CimInstance Win32_Process | Where-Object {
  $_.Name -in @('python.exe','py.exe','pythonw.exe','adb.exe','ffmpeg.exe','ffprobe.exe','node.exe','yt-dlp.exe')
} | Select-Object ProcessId, Name,
  @{n='MemMB'; e={[int]($_.WorkingSetSize/1MB)}},
  @{n='Cmd'; e={ if ($_.CommandLine) { $_.CommandLine.Substring(0, [Math]::Min(120, $_.CommandLine.Length)) } else { '' } }} |
  Sort-Object MemMB -Descending | Format-Table -AutoSize | Out-String -Width 220
