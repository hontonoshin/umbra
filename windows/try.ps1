# Install Umbra, open a paper, compile it and take pictures of the screen.
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
function Shot($name) {
  $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
  $i = New-Object System.Drawing.Bitmap $b.Width, $b.Height
  [System.Drawing.Graphics]::FromImage($i).CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
  $i.Save("$PWD\pictures\$name.png")
}
mkdir pictures -Force | Out-Null
$setup = (Get-ChildItem dist\Umbra-*-setup.exe).FullName
Start-Process $setup '/VERYSILENT /SUPPRESSMSGBOXES /DIR=C:\Umbra' -Wait
Copy-Item templates\article C:\paper -Recurse
$env:G_MESSAGES_DEBUG = ''
$p = Start-Process C:\Umbra\bin\Umbra.exe -PassThru -RedirectStandardError pictures\errors.txt
Start-Sleep 12; Shot 1-start; "running: $(-not $p.HasExited)"
if (-not $p.HasExited) { Stop-Process $p }
$p = Start-Process C:\Umbra\bin\Umbra.exe C:\paper\main.tex -PassThru -RedirectStandardError pictures\errors2.txt
Start-Sleep 10; Shot 2-paper
$shell = New-Object -ComObject WScript.Shell
$shell.AppActivate($p.Id); Start-Sleep 1
[System.Windows.Forms.SendKeys]::SendWait('^s'); Start-Sleep 30; Shot 3-compiled
[System.Windows.Forms.SendKeys]::SendWait('{DOWN 15}^j'); Start-Sleep 3; Shot 4-line
[System.Windows.Forms.SendKeys]::SendWait('{F8}'); Start-Sleep 2; Shot 5-letters
"running: $(-not $p.HasExited), PDF: $(Test-Path C:\paper\main.pdf)"
if (-not $p.HasExited) { Stop-Process $p }
if (-not (Test-Path C:\paper\main.pdf)) { Get-Content pictures\errors*.txt | Select-Object -First 40; exit 1 }

# Update: an older copy gets this installer from a server on this computer
$name = Split-Path $setup -Leaf
$hash = (Get-FileHash $setup).Hash.ToLower()
$version = (Get-Content VERSION).Trim()
$web = "releases\download\v$version"
mkdir "site\$web" | Out-Null
Copy-Item $setup "site\$web"
$answer = @{ tag_name = "v$version"; assets = @(@{ name = $name; size = (Get-Item $setup).Length; digest = "sha256:$hash"
  browser_download_url = "http://127.0.0.1:8123/releases/download/v$version/$name" }) } | ConvertTo-Json -Depth 5
[IO.File]::WriteAllText("$PWD\site\latest", $answer)
$server = Start-Process python '-m http.server 8123 --bind 127.0.0.1 --directory site' -PassThru -WindowStyle Hidden
$code = [IO.File]::ReadAllText('C:\Umbra\app\update.py')
$code = $code.Replace('https://github.com/hontonoshin/umbra', 'http://127.0.0.1:8123').Replace('https://api.github.com/repos/hontonoshin/umbra/releases/latest', 'http://127.0.0.1:8123/latest')
[IO.File]::WriteAllText('C:\Umbra\app\update.py', $code)
Set-Content C:\Umbra\app\VERSION 0.0.1
Add-Type @"
using System; using System.Runtime.InteropServices;
public struct Rect { public int Left, Top, Right, Bottom; }
public static class Mouse {
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr window, out Rect r);
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint f, uint x, uint y, uint d, UIntPtr e);
  public static void Click(int x, int y) { SetCursorPos(x, y); System.Threading.Thread.Sleep(300);
    mouse_event(2, 0, 0, 0, UIntPtr.Zero); System.Threading.Thread.Sleep(150); mouse_event(4, 0, 0, 0, UIntPtr.Zero); }
}
"@
$p = Start-Process C:\Umbra\bin\Umbra.exe -PassThru -RedirectStandardError pictures\errors3.txt
Start-Sleep 8; $p.Refresh()
$r = New-Object Rect; [Mouse]::GetWindowRect($p.MainWindowHandle, [ref]$r) | Out-Null
"window: $($r.Left) $($r.Top) $($r.Right) $($r.Bottom)"
$shell.AppActivate($p.Id) | Out-Null; [Mouse]::Click($r.Left + 60, $r.Top + 200); Start-Sleep 1
[Mouse]::Click($r.Right - 169, $r.Top + 26); Start-Sleep 4; Shot 6-update
[System.Windows.Forms.SendKeys]::SendWait('{TAB}{ENTER}'); Start-Sleep 6; Shot 7-installing
Start-Sleep 30; Shot 8-updated
$now = (Get-Content C:\Umbra\app\VERSION).Trim()
"version after the update: $now, old one closed: $($p.HasExited), new one open: $([bool](Get-Process Umbra -ErrorAction SilentlyContinue))"
Stop-Process $server
Get-Content pictures\errors*.txt | Select-Object -First 40
if ($now -ne $version -or -not (Get-Process Umbra -ErrorAction SilentlyContinue)) { exit 1 }
