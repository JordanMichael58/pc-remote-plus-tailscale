# Puts "PC-Remote Plus.lnk" on your Desktop (the real one, also when Windows names it in your language or OneDrive moved it),
# pointing at PC-Remote.bat with the PC Remote icon. Run it again after moving this folder:
#   powershell -NoProfile -ExecutionPolicy Bypass -File make-shortcut.ps1
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'PC-Remote Plus.lnk'
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
$s.TargetPath = Join-Path $root 'PC-Remote.bat'
$s.WorkingDirectory = $root
$s.IconLocation = (Join-Path $root 'pc-remote.ico') + ',0'
$s.Description = 'PC Remote Plus: control this PC from your phone, only through Tailscale'
$s.WindowStyle = 7  # the .bat's own window stays minimized; the server opens its own "PC Remote Plus" window
$s.Save()
Write-Output "Shortcut: $lnk"
