# A picture of the whole map as the mod draws it with photographs, hidden areas left out (for the README).
# usage: pwsh tools/overview_photos.ps1 -Rooms <version>/rooms -Out full_map.png [-Scale 0.52]
param($Rooms, $Out, [double]$Scale = 0.52)
$ErrorActionPreference = 'Stop'; Add-Type -AssemblyName System.Drawing
$num = '(-?[\d.]+)'; $list = @()
foreach ($line in Get-Content "$Rooms/rooms.lua") { if ($line -notmatch '^\s*(map_\w+) = \{(.*)') { continue }
  $name = $Matches[1]; $body = $Matches[2]; $rest = [regex]::Match($body, "rest = \{ y = $num, z = $num")
  $flat = $body -replace '"[^"]*"', ''; while ($flat -match '\{[^{}]*\}') { $flat = $flat -replace '(\w+ = )?\{[^{}]*\}', '' }
  $r = @{ name = $name }; foreach ($m in [regex]::Matches($flat, "(\w+) = $num")) { $r[$m.Groups[1].Value] = [double]$m.Groups[2].Value }
  if ($rest.Success) { $r.rx = $r.x + ([double]$rest.Groups[1].Value - $r.ly0) / 30; $r.ry = $r.y + ($r.lz1 - [double]$rest.Groups[2].Value) / 30 }
  $list += , $r }
$pad = 40; $x0 = ($list | % { $_.x } | measure -Minimum).Minimum - $pad; $y0 = ($list | % { $_.y } | measure -Minimum).Minimum - $pad
$cw = [int]((($list | % { $_.x + $_.mw } | measure -Maximum).Maximum + $pad - $x0) * $Scale); $ch = [int]((($list | % { $_.y + $_.mh } | measure -Maximum).Maximum + $pad - $y0) * $Scale)
$b = [Drawing.Bitmap]::new($cw, $ch, 'Format24bppRgb'); $g = [Drawing.Graphics]::FromImage($b); $g.Clear([Drawing.Color]::FromArgb(24, 26, 30)); $g.InterpolationMode = 'HighQualityBicubic'; $g.SmoothingMode = 'AntiAlias'
foreach ($r in $list) { $f = "$Rooms/$($r.name)__m0.png"; if (-not (Test-Path $f)) { $f = "$Rooms/$($r.name).png" }
  $p = [Drawing.Bitmap]::new((Resolve-Path $f).Path); if ($r.ContainsKey('rx')) { $u = [int](($r.rx-$r.x)/$r.mw*$p.Width); $v = [int](($r.ry-$r.y)/$r.mh*$p.Height); $on = $false; foreach ($d in 0..20) { if ($v-$d -ge 0 -and $v-$d -lt $p.Height -and $p.GetPixel($u, $v-$d).A -gt 60) { $on = $true } }; if (-not $on) { $r.Remove('rx'); "respite in a hidden area left out: $($r.name)" } } $g.DrawImage($p, [single](($r.x-$x0)*$Scale), [single](($r.y-$y0)*$Scale), [single]($r.mw*$Scale), [single]($r.mh*$Scale)); $p.Dispose() }
$pen = [Drawing.Pen]::new([Drawing.Color]::FromArgb(215, 215, 215), [single]1.6); $pen.LineJoin = 'Round'; $dot = [Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(230, 230, 230)); $n = 0
foreach ($m in [regex]::Matches((Get-Content "$Rooms/links.lua" -Raw), '\["(link-[^"]+)"\] = \{(.*)\}')) { $t = $m.Groups[2].Value; if ($t -match '\bz[ab] = ') { $n++; continue }
  $pt = [regex]::Match($t, 'pts = \{([^}]*)\}'); if ($pt.Success) { $v = @($pt.Groups[1].Value -split ',' | ? { $_.Trim() } | % { [double]$_ }) } else {
    $q = @{}; foreach ($k in [regex]::Matches($t, "\b(x|y|len|angle) = $num")) { $q[$k.Groups[1].Value] = [double]$k.Groups[2].Value }
    $a = $q.angle * [Math]::PI / 180; $dx = [Math]::Cos($a)*$q.len/2; $dy = [Math]::Sin($a)*$q.len/2; $v = ($q.x-$dx), ($q.y-$dy), ($q.x+$dx), ($q.y+$dy) }
  $pp = for ($i = 0; $i -lt $v.Count; $i += 2) { [Drawing.PointF]::new(($v[$i]-$x0)*$Scale, ($v[$i+1]-$y0)*$Scale) }
  $g.DrawLines($pen, [Drawing.PointF[]]$pp); foreach ($e in $pp[0], $pp[-1]) { $g.FillEllipse($dot, [single]($e.X-2.4), [single]($e.Y-2.4), [single]4.8, [single]4.8) } }
$green = [Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(0x75, 0xBE, 0x24)); $rim = [Drawing.Pen]::new([Drawing.Color]::FromArgb(8, 10, 14), [single]2)
foreach ($r in $list) { if (-not $r.ContainsKey('rx')) { continue }; $cx = ($r.rx-$x0)*$Scale; $cy = ($r.ry-$y0)*$Scale; $h = 7.5
  $f = [Drawing.Drawing2D.GraphicsPath]::new([Drawing.Drawing2D.FillMode]::Alternate); $f.AddPolygon([Drawing.PointF[]]@([Drawing.PointF]::new($cx,$cy-$h),[Drawing.PointF]::new($cx+$h,$cy),[Drawing.PointF]::new($cx,$cy+$h),[Drawing.PointF]::new($cx-$h,$cy))); $f.AddEllipse([single]($cx-2.8),[single]($cy-2.8),[single]5.6,[single]5.6); $g.DrawPath($rim,$f); $g.FillPath($green,$f) }
$b.Save($Out); "$cw x $ch, $($list.Count) rooms, $n links into hidden areas left out"
