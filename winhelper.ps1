# Game Hub's two Windows jobs that the Python standard library cannot do: the file picker, and
# turning a picture (or a program's icon) into covers of the exact size Fenn shows.
# Reads one JSON request on stdin, writes one JSON answer on stdout. Keep this file ASCII.
$ErrorActionPreference = 'Stop'
$utf8 = New-Object System.Text.UTF8Encoding($false)
$reader = New-Object System.IO.StreamReader([Console]::OpenStandardInput(), $utf8)
$request = $reader.ReadToEnd() | ConvertFrom-Json

function Send-Answer($answer) {
    $bytes = $utf8.GetBytes(($answer | ConvertTo-Json -Compress -Depth 4))
    $out = [Console]::OpenStandardOutput()
    $out.Write($bytes, 0, $bytes.Length)
    $out.Flush()
}

Add-Type -AssemblyName System.Windows.Forms, System.Drawing

if ($request.action -eq 'pick') {
    [System.Windows.Forms.Application]::EnableVisualStyles()
    $owner = New-Object System.Windows.Forms.Form
    $owner.TopMost = $true
    $owner.ShowInTaskbar = $false
    $owner.Opacity = 0
    $owner.StartPosition = 'CenterScreen'
    $owner.Show()
    $owner.Activate()
    $dialog = New-Object System.Windows.Forms.OpenFileDialog
    $dialog.Title = $request.title
    $dialog.Filter = $request.filter
    $dialog.DereferenceLinks = $false
    $path = ''
    if ($dialog.ShowDialog($owner) -eq 'OK') { $path = $dialog.FileName }
    $owner.Close()
    Send-Answer @{ path = $path }
    exit
}

if ($request.action -eq 'inspect') {
    $path = [string]$request.path
    $target = $path
    $arguments = ''
    $name = [System.IO.Path]::GetFileNameWithoutExtension($path)
    if ($path -like '*.lnk') {
        $link = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
        $target = $link.TargetPath
        $arguments = $link.Arguments
    } elseif ($path -like '*.exe') {
        $product = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($path).ProductName
        if ($product -and $product.Trim() -and $product -notmatch 'BootstrapPackagedGame|Unreal|Unity|Operating System') { $name = $product.Trim() }
    }
    Send-Answer @{ name = $name; target = $target; arguments = $arguments }
    exit
}

Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class GameHubIcons {
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern int PrivateExtractIcons(string file, int index, int cx, int cy, IntPtr[] icons, int[] ids, int count, int flags);
    [DllImport("user32.dll")]
    public static extern bool DestroyIcon(IntPtr icon);
}
'@

function Get-Picture([string]$path) {
    if ($path -match '\.(exe|ico|dll)$') {
        $handles = New-Object IntPtr[] 1
        $ids = New-Object int[] 1
        $found = [GameHubIcons]::PrivateExtractIcons($path, 0, 256, 256, $handles, $ids, 1, 0)
        if ($found -lt 1 -or $handles[0] -eq [IntPtr]::Zero) { throw "no icon in $path" }
        $icon = [System.Drawing.Icon]::FromHandle($handles[0])
        $bitmap = $icon.ToBitmap()
        [void][GameHubIcons]::DestroyIcon($handles[0])
        return $bitmap
    }
    $loaded = [System.Drawing.Image]::FromFile($path)
    $copy = New-Object System.Drawing.Bitmap($loaded)
    $loaded.Dispose()
    return $copy
}

# The average colour of a picture, darkened: the card an icon sits on.
function Get-Backdrop($picture) {
    $small = New-Object System.Drawing.Bitmap($picture, 16, 16)
    $r = 0; $g = 0; $b = 0; $n = 0
    for ($x = 0; $x -lt 16; $x++) {
        for ($y = 0; $y -lt 16; $y++) {
            $px = $small.GetPixel($x, $y)
            if ($px.A -gt 128) { $r += $px.R; $g += $px.G; $b += $px.B; $n++ }
        }
    }
    $small.Dispose()
    if ($n -eq 0) { return [System.Drawing.Color]::FromArgb(255, 34, 36, 44) }
    return [System.Drawing.Color]::FromArgb(255, [int]($r / $n * 0.45) + 12, [int]($g / $n * 0.45) + 12, [int]($b / $n * 0.45) + 12)
}

$done = @()
foreach ($job in $request.jobs) {
    try {
        $picture = Get-Picture $job.src
        $w = [int]$job.w
        $h = [int]$job.h
        $canvas = New-Object System.Drawing.Bitmap($w, $h)
        $draw = [System.Drawing.Graphics]::FromImage($canvas)
        $draw.InterpolationMode = 'HighQualityBicubic'
        $draw.PixelOffsetMode = 'HighQuality'
        $ratio = $picture.Width / $picture.Height
        if ($job.raw) {
            # a logo: only resized, its transparency kept
            $draw.DrawImage($picture, 0, 0, $w, $h)
        } elseif ($ratio -gt 0.85 -and $ratio -lt 1.18) {
            # square: an icon, shown whole in the middle of a card of its own colour
            $draw.Clear((Get-Backdrop $picture))
            $side = [Math]::Min($w, $h) * 0.66
            $draw.DrawImage($picture, [single](($w - $side) / 2), [single](($h - $side) / 2 - $h * 0.06), [single]$side, [single]$side)
        } else {
            # a cover: fill the box, cutting what sticks out
            $scale = [Math]::Max($w / $picture.Width, $h / $picture.Height)
            $dw = $picture.Width * $scale
            $dh = $picture.Height * $scale
            $draw.DrawImage($picture, [single](($w - $dw) / 2), [single](($h - $dh) / 2), [single]$dw, [single]$dh)
        }
        $draw.Dispose()
        $canvas.Save($job.out, [System.Drawing.Imaging.ImageFormat]::Png)
        $canvas.Dispose()
        $picture.Dispose()
        $done += [string]$job.out
    } catch {
        [Console]::Error.WriteLine("picture failed: " + $_.Exception.Message)
    }
}
Send-Answer @{ done = @($done) }
