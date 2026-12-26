# Room pictures of the mod made of the photographs (pictures/rooms), for a map version of its own.
# Every picture of the base version (also the ones with hidden zones left out, <row>__m<mask>.png) gets a twin of
# the same size and the same shape: the photo inside, a coloured outline on the edge. Two sets, because the
# colour says whether the room is complete: rooms/ = not complete (teal), rooms/done/ = complete (orange).
# <picture>.pix is the same photo with at most 236 colours for fog.lua, which draws only the explored parts:
#   "DMP1", w, h (2 bytes each), number of colours (1), colours (R G B A), the 8 x 8 cells with something drawn
#   (one "0"/"1" per cell, row by row), then one byte per pixel: 0 nothing, 1 outline, 2 and 3 not explored
#   (fill, outline; used with fog = dim), 4.. photo
# usage: pwsh tools/photo_rooms.ps1 -Base v38-fog -Name v39-photos     (after tools/picture_layout.py v38-fog)
param($Base = 'v38-fog', $Name)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot/..").Path; $src = "$root/mod/versions/$Base/rooms"; $dst = "$root/mod/versions/$Name/rooms"
if (Test-Path "$root/mod/versions/$Name") { throw "$Name exists already" }
New-Item -ItemType Directory "$dst/done" | Out-Null
Get-ChildItem $src -File | Where-Object { $_.Extension -in '.lua', '.json' } | Copy-Item -Destination $dst
Add-Type -AssemblyName System.Drawing
Add-Type -ReferencedAssemblies System.Drawing.Common,System.Drawing.Primitives,System.Collections,System.Linq,System.Runtime,System.Private.Windows.GdiPlus,System.Private.Windows.Core -IgnoreWarnings -WarningAction SilentlyContinue -TypeDefinition @'
using System; using System.Drawing; using System.Drawing.Imaging; using System.Runtime.InteropServices;
public static class Photo {
  static byte[] Load(string f, out int w, out int h) { using (var b = new Bitmap(f)) { w = b.Width; h = b.Height;
      var d = b.LockBits(new Rectangle(0,0,w,h), ImageLockMode.ReadOnly, PixelFormat.Format32bppArgb);
      var a = new byte[w*4*h]; Marshal.Copy(d.Scan0, a, 0, a.Length); b.UnlockBits(d); return a; } }
  static void Save(byte[] a, int w, int h, string f) { using (var b = new Bitmap(w, h, PixelFormat.Format32bppArgb)) {
      var d = b.LockBits(new Rectangle(0,0,w,h), ImageLockMode.WriteOnly, PixelFormat.Format32bppArgb);
      Marshal.Copy(a, 0, d.Scan0, a.Length); b.UnlockBits(d); b.Save(f, ImageFormat.Png); } }
  static readonly float[] FLOOR = { 40, 33, 29 };                                   // B G R
  static readonly byte[][] LINE = { new byte[] { 220, 212, 170 }, new byte[] { 118, 203, 247 } };   // teal, orange (B G R)
  // the picture's colours: median cut over a 15 bit histogram
  static byte[] Palette(float[] o, byte[] G, int n, int max, out int count) {
    var c = new long[32768]; var s = new double[32768*3];
    for (int i = 0; i < n; i++) if (G[i*4+3] > 60) { int k = ((int)o[i*3]>>3)<<10 | ((int)o[i*3+1]>>3)<<5 | (int)o[i*3+2]>>3; c[k]++; for (int j = 0; j < 3; j++) s[k*3+j] += o[i*3+j]; }
    var boxes = new System.Collections.Generic.List<int[]>(); var first = new System.Collections.Generic.List<int>(); for (int k = 0; k < 32768; k++) if (c[k] > 0) first.Add(k); boxes.Add(first.ToArray());
    while (boxes.Count < max) { int best = -1, axis = 0; double bs = 0;
      for (int q = 0; q < boxes.Count; q++) { var b = boxes[q]; if (b.Length < 2) continue; 
        for (int j = 0; j < 3; j++) { double m = 0, v = 0, t = 0; foreach (int k in b) { double x = s[k*3+j]/c[k], wt = Math.Sqrt(c[k]); m += x*wt; v += x*x*wt; t += wt; } double e = (v - m*m/t) * (j == 1 ? 2 : 1); if (e > bs) { bs = e; best = q; axis = j; } } }
      if (best < 0) break; var a = boxes[best]; int ax = axis; Array.Sort(a, (p, q) => (s[p*3+ax]/c[p]).CompareTo(s[q*3+ax]/c[q]));
      double tot = 0, mm = 0; foreach (int k in a) { double wt = Math.Sqrt(c[k]); tot += wt; mm += wt*s[k*3+ax]/c[k]; } mm /= tot; int cut = 1; while (cut < a.Length-1 && s[a[cut]*3+ax]/c[a[cut]] < mm) cut++;
      var l = new int[cut]; var r = new int[a.Length-cut]; Array.Copy(a, 0, l, 0, cut); Array.Copy(a, cut, r, 0, r.Length); boxes[best] = l; boxes.Add(r); }
    count = boxes.Count; var pal = new byte[count*3];
    for (int q = 0; q < count; q++) { double t = 0; var m = new double[3]; foreach (int k in boxes[q]) { t += c[k]; for (int j = 0; j < 3; j++) m[j] += s[k*3+j]; } for (int j = 0; j < 3; j++) pal[q*3+j] = (byte)Math.Round(t > 0 ? m[j]/t : 0); }
    return pal; }
  // each pixel's colour number (+4), the error spread over the neighbours (Floyd-Steinberg)
  static byte[] Dither(float[] o, byte[] G, int w, int h, byte[] pal, int nc) {
    var e = (float[])o.Clone(); var z = new byte[w*h]; var near = new short[262144]; for (int i = 0; i < near.Length; i++) near[i] = -1;
    for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) { int i = y*w+x; if (G[i*4+3] <= 60) continue; var v = new int[3]; for (int j = 0; j < 3; j++) v[j] = (int)Math.Max(0, Math.Min(255, e[i*3+j]));
      int key = (v[0]>>2)<<12 | (v[1]>>2)<<6 | v[2]>>2; int b = near[key];
      if (b < 0) { int bd = int.MaxValue; for (int k = 0; k < nc; k++) { int d0 = v[0]-pal[k*3], d1 = v[1]-pal[k*3+1], d2 = v[2]-pal[k*3+2], d = d0*d0+2*d1*d1+d2*d2; if (d < bd) { bd = d; b = k; } } near[key] = (short)b; }
      z[i] = (byte)(b+4); for (int j = 0; j < 3; j++) { float q = (Math.Max(0, Math.Min(255, e[i*3+j])) - pal[b*3+j])*.85f/16;
        if (x+1 < w) e[(i+1)*3+j] += q*7; if (y+1 < h) { if (x > 0) e[(i+w-1)*3+j] += q*3; e[(i+w)*3+j] += q*5; if (x+1 < w) e[(i+w+1)*3+j] += q; } } }
    return z; }
  // place: for each piece 8 numbers in pixels of the room's picture: photo x, y, w, h; the piece's box x0, y0, x1, y1
  public static string Room(string photo, double[] place, string full, string[] files, string outDir) {
    int PW, PH, w, h; var P = Load(photo, out PW, out PH); var G = Load(full, out w, out h);
    var o = new float[w*h*3]; double sum = 0; long n = 0, miss = 0; const double R = .75;           // R: half the averaged square, pixels
    for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) { int i = y*w+x; if (G[i*4+3] <= 60) continue; bool hit = false;
      for (int q = 0; q < place.Length && !hit; q += 8) { double cx = x+.5, cy = y+.5;
        if (cx < place[q+4] || cy < place[q+5] || cx > place[q+6] || cy > place[q+7]) continue;
        double kx = PW/place[q+2], ky = PH/place[q+3];
        int u0 = Math.Max(0,(int)((cx-R-place[q])*kx)), u1 = Math.Min(PW,Math.Max(u0+1,(int)((cx+R-place[q])*kx))), v0 = Math.Max(0,(int)((cy-R-place[q+1])*ky)), v1 = Math.Min(PH,Math.Max(v0+1,(int)((cy+R-place[q+1])*ky)));
        if (u0 >= u1 || v0 >= v1) continue; long r=0,g=0,b=0; int c=(u1-u0)*(v1-v0); hit = true;
        for (int v=v0; v<v1; v++) { int j=(v*PW+u0)*4; for (int u=u0; u<u1; u++, j+=4) { b+=P[j]; g+=P[j+1]; r+=P[j+2]; } }
        o[i*3]=(float)b/c; o[i*3+1]=(float)g/c; o[i*3+2]=(float)r/c; sum += (o[i*3]*.114+o[i*3+1]*.587+o[i*3+2]*.299)/255; n++; }
      if (!hit) miss++; }
    double mean = n > 0 ? sum/n : .3, gam = mean < .26 ? Math.Max(.5, Math.Log(.26)/Math.Log(Math.Max(mean, .004))) : 1;
    var L = new float[1025]; for (int i = 0; i <= 1024; i++) L[i] = (float)(255*Math.Pow(i/1024.0, gam));
    for (int i = 0; i < w*h; i++) if (G[i*4+3] > 60) for (int k = 0; k < 3; k++) o[i*3+k] = Math.Max(FLOOR[k], L[(int)(o[i*3+k]/255*1024)]);
    int nc; var pal = Palette(o, G, w*h, 236, out nc); var dith = Dither(o, G, w, h, pal, nc);
    foreach (var f in files) { int fw, fh; var a = Load(f, out fw, out fh); if (fw != w || fh != h) throw new Exception("size of " + f);
      var edge = new bool[w*h];
      for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) { int i = y*w+x; if (a[i*4+3] <= 60 || a[i*4] < 160) continue;   // a light pixel of the drawing...
        for (int dy = -3; dy <= 3 && !edge[i]; dy++) for (int dx = -3; dx <= 3; dx++) { if (dx*dx+dy*dy > 9) continue; int X = x+dx, Y = y+dy;
          if (X < 0 || Y < 0 || X >= w || Y >= h || a[(Y*w+X)*4+3] <= 60) { edge[i] = true; break; } } }                    // ...next to the outside = outline
      for (int set = 0; set < 2; set++) { var z = new byte[a.Length];
        for (int i = 0; i < w*h; i++) { byte al = a[i*4+3]; if (al == 0) continue; int j = i*4;
          if (edge[i] || al <= 60) { for (int k = 0; k < 3; k++) z[j+k] = LINE[set][k]; z[j+3] = al; }
          else { for (int k = 0; k < 3; k++) z[j+k] = (byte)o[i*3+k]; z[j+3] = 255; } }
        Save(z, w, h, System.IO.Path.Combine(set == 0 ? outDir : outDir + "/done", System.IO.Path.GetFileName(f))); }
      int cw = (w+7)/8, ch = (h+7)/8; var px = new byte[w*h]; var cells = new byte[cw*ch]; for (int i = 0; i < cells.Length; i++) cells[i] = 48;
      for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) { int i = y*w+x; byte al = a[i*4+3]; if (al == 0) continue;
        if (edge[i] && al > 60) px[i] = 1; else if (al > 60) px[i] = dith[i]; else continue; cells[(y/8)*cw+x/8] = 49; }
      using (var q = new System.IO.BinaryWriter(System.IO.File.Create(System.IO.Path.Combine(outDir, System.IO.Path.GetFileNameWithoutExtension(f) + ".pix")))) {
        q.Write(new byte[] { 68, 77, 80, 49 }); q.Write((ushort)w); q.Write((ushort)h); q.Write((byte)(nc+4));
        q.Write(new byte[] { 0,0,0,0, LINE[0][2],LINE[0][1],LINE[0][0],255, 58,84,92,232, LINE[0][2],LINE[0][1],LINE[0][0],255 });
        for (int k = 0; k < nc; k++) q.Write(new byte[] { pal[k*3+2], pal[k*3+1], pal[k*3], 255 }); q.Write(cells); q.Write(px); } }
    return string.Format("{0}: {1} pictures, {2} x {3}{4}", System.IO.Path.GetFileNameWithoutExtension(full), files.Length, w, h, miss > 0 ? ", NO PHOTO for " + miss + " of " + (miss+n) + " pixels" : ""); }
}
'@
$all = (Get-Content "$root/pictures/map/layout.json" -Raw | ConvertFrom-Json).rooms | Group-Object name
$all | ForEach-Object -ThrottleLimit 5 -Parallel {
  $r = $_.Group[0]; $kx = $r.w / $r.mw; $ky = $r.h / $r.mh
  $place = foreach ($q in $_.Group) { (($q.px-$r.x)*$kx); (($q.py-$r.y)*$ky); ($q.pw*$kx); ($q.ph*$ky)
    if ($q.clip) { (($q.clip[0]-$r.x)*$kx); (($q.clip[1]-$r.y)*$ky); (($q.clip[2]-$r.x)*$kx); (($q.clip[3]-$r.y)*$ky) } else { -1; -1; 1e9; 1e9 } }
  [Photo]::Room($r.picture, [double[]]$place, "$using:src/$($r.name).png", [string[]]$r.shapes, $using:dst) } | Sort-Object
Add-Content "$dst/style.lua" "" -NoNewline
Set-Content "$dst/style.lua" "-- generated by tools/photo_rooms.ps1: photographs instead of grey pictures; the colours are in the pictures`n-- (rooms/ = not complete, rooms/done/ = complete), so the mod does not tint them`nlocal white = { R = 1.0, G = 1.0, B = 1.0, A = 1.0 }`nreturn { photo = true, normal = white, complete = white }"
Set-Content "$root/mod/versions/$Name/info.txt" "version: $Name`ncreated: $(Get-Date -Format 'yyyy-MM-dd HH:mm')`nlayout rules: as $Base`nchanges: як $Base, але замість сірих картинок знімки кімнат (RoomShot); контур бірюзовий = не пройдена, помаранчевий = пройдена (rooms/done); .pix = ті самі знімки для поступового відкриття (fog.lua)"
