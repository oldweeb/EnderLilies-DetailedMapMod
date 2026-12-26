-- fog.lua: the parts of each room you have explored, for DetailedMap's main.lua (loaded with dofile).
--
-- The game puts a room on the map as soon as you enter it, and the mod drew the whole detailed room at
-- once. With this, the parts of a room that have been on screen are drawn as they are; the rest of the
-- room is faint (fog = dim in settings.txt) or not drawn (fog = hide), until you get there.
--
-- What you have seen is a grid of cells over the room's picture (CELL x CELL picture pixels; 8 px is
-- 100 world units), kept in explored.txt. The picture of a room seen only in part is built here from
-- rooms/<picture>.pix (the picture's pixels as runs of palette indexes, tools/fog_data.py) and saved as
-- fog/<room>.png for the game to load: a palette PNG whose deflate stream uses the fixed Huffman codes,
-- with every run of equal pixels as one literal plus copies of the byte before (and a row equal to the
-- row above as one copy of it). So a picture costs a few steps per run, not per pixel: a few ms.
-- Photographs (.pix starting with DMP1, tools/photo_rooms.ps1) do not shrink to runs: their pixels are copied
-- as they are, row by row, into a deflate stream without compression; the checksums take the most time
-- (up to some 60 ms for the biggest room, spread over many frames).
-- Every save slot has a file of its own, explored_<slot>.txt (F.useSlot); explored.txt is used while the
-- slot is not known. Nothing here touches the game; main.lua passes positions in and shows the pictures.

local F = {}
F.CELL = 8                       -- picture pixels per cell side
F.HALF_W, F.HALF_H = 1600, 900   -- around the camera, what counts as seen (world units; about one screen)
F.DIM = 0.3                      -- opacity of the parts not explored yet (fog = dim)
F.MIN_GAP = 1.0                  -- seconds between two new pictures of one room
F.mode = "dim"                   -- "dim", "hide" or "off"
F.on = false
F.seen = {}      -- room -> { full = true }, { old = true } (found before fog was on: settings.txt old_rooms says
                 -- how it looks) or { gw, gh, g (cell rows: strings of 0/1), ver, cver, csrc, pic, gen, last }
F.want = {}      -- rooms whose picture is to be built again
F.changed = {}   -- rooms whose picture changed (main.lua shows the new one and clears this)
F.pix = {}       -- picture name -> its pixel runs (a few kept)
F.pixOrder = {}
F.deadline = 0
F.builds = 0
F.log = print
F.notes = {}     -- log lines written while building a picture, logged after it (see say)

-- A picture is built inside a coroutine (a little per frame). UE4SS's own functions, print included,
-- fail there ("The lua state ... has no instance inside lua_instances"): inside one, lines wait in
-- F.notes and runJob logs them once the coroutine has yielded. Nothing else of UE4SS is used here.
local function say(msg)
    if coroutine.isyieldable() then
        F.notes[#F.notes + 1] = msg
    else
        F.log(msg)
    end
end

-- ---------------------------------------------------------------- checksums
local CRC = {}
for i = 0, 255 do
    local c = i
    for _ = 1, 8 do
        if c & 1 == 1 then c = 0xEDB88320 ~ (c >> 1) else c = c >> 1 end
    end
    CRC[i] = c
end

-- CRC-32 register `c` (start with 0xFFFFFFFF, finish with ~ 0xFFFFFFFF) run over string s
local function crcStr(c, s)
    local byte, n, i = string.byte, #s, 1
    while i + 7 <= n do
        local b1, b2, b3, b4, b5, b6, b7, b8 = byte(s, i, i + 7)
        c = CRC[(c ~ b1) & 255] ~ (c >> 8)
        c = CRC[(c ~ b2) & 255] ~ (c >> 8)
        c = CRC[(c ~ b3) & 255] ~ (c >> 8)
        c = CRC[(c ~ b4) & 255] ~ (c >> 8)
        c = CRC[(c ~ b5) & 255] ~ (c >> 8)
        c = CRC[(c ~ b6) & 255] ~ (c >> 8)
        c = CRC[(c ~ b7) & 255] ~ (c >> 8)
        c = CRC[(c ~ b8) & 255] ~ (c >> 8)
        i = i + 8
    end
    while i <= n do
        c = CRC[(c ~ byte(s, i)) & 255] ~ (c >> 8)
        i = i + 1
    end
    return c
end

-- Adler-32 (zlib's check of the raw data) over n bytes of value v, from sums a, b
local function adlerRun(a, b, v, n)
    b = (b + n * a + v * (n * (n + 1) // 2)) % 65521
    a = (a + n * v) % 65521
    return a, b
end

-- Adler-32 sums run over string s
local function adlerStr(a, b, s)
    local byte, n, i = string.byte, #s, 1
    while i + 7 <= n do
        local b1, b2, b3, b4, b5, b6, b7, b8 = byte(s, i, i + 7)
        b = b + 8 * a + 8 * b1 + 7 * b2 + 6 * b3 + 5 * b4 + 4 * b5 + 3 * b6 + 2 * b7 + b8
        a = a + b1 + b2 + b3 + b4 + b5 + b6 + b7 + b8
        i = i + 8
    end
    while i <= n do
        a = a + byte(s, i)
        b = b + a
        i = i + 1
    end
    return a % 65521, b % 65521
end

-- ---------------------------------------------------------------- deflate, fixed Huffman codes
local function reversed(code, len)
    local r = 0
    for _ = 1, len do
        r = (r << 1) | (code & 1)
        code = code >> 1
    end
    return r
end

local LITC, LITN = {}, {}        -- literal/length symbol -> code (bit-reversed, written LSB first), its length
for s = 0, 287 do
    local code, len
    if s <= 143 then code, len = 0x30 + s, 8
    elseif s <= 255 then code, len = 0x190 + s - 144, 9
    elseif s <= 279 then code, len = s - 256, 7
    else code, len = 0xC0 + s - 280, 8 end
    LITC[s], LITN[s] = reversed(code, len), len
end

local LBASE = { 3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83, 99, 115,
    131, 163, 195, 227, 258 }
local LEXT = { 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0 }
local LENC, LENN = {}, {}        -- copy length 3..258 -> its code with the extra bits, number of bits
do
    local i = 1
    for l = 3, 258 do
        while i < 29 and LBASE[i + 1] <= l do i = i + 1 end
        local sym = 256 + i
        LENC[l] = LITC[sym] | ((l - LBASE[i]) << LITN[sym])
        LENN[l] = LITN[sym] + LEXT[i]
    end
end

local DBASE = { 1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537,
    2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577 }
local DEXT = { 0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12, 13, 13 }
local function distCode(d)       -- copy distance 1..32768 -> code with the extra bits, number of bits
    local i = 1
    while i < 30 and DBASE[i + 1] <= d do i = i + 1 end
    return reversed(i - 1, 5) | ((d - DBASE[i]) << 5), 5 + DEXT[i]
end

-- length of the next copy when r bytes are left to copy: never leaves 1 or 2 bytes behind
local function copyLen(r)
    if r <= 258 then return r end
    if r - 258 < 3 then return r - 3 end
    return 258
end

-- ---------------------------------------------------------------- settings, saved state
local function readSettings(path)
    local t = {}
    local f = io.open(path, "r")
    if not f then return t end
    for line in f:lines() do
        local k, v = line:match("^%s*([%w_]+)%s*=%s*([^#%s]*)")
        if k then t[k:lower()] = v:lower() end
    end
    f:close()
    return t
end

local function newState(gw, gh)
    local g, zero = {}, string.rep("0", gw)
    for r = 1, gh do g[r] = zero end
    return { gw = gw, gh = gh, g = g, ver = 1, cver = 0, csrc = nil, pic = false, gen = 0, last = -100 }
end

-- the grid as runs of 0s and 1s (starting with 0s), "12,40,3,..."
local function encodeGrid(S)
    local s = table.concat(S.g)
    local out, pos, ch, n = {}, 1, "0", #s
    while pos <= n do
        local e = s:find(ch == "0" and "1" or "0", pos, true) or (n + 1)
        out[#out + 1] = tostring(e - pos)
        pos = e
        ch = (ch == "0") and "1" or "0"
    end
    if #out == 0 then return "0" end
    return table.concat(out, ",")
end

local function decodeGrid(gw, gh, runs)
    local parts, ch = {}, "0"
    for num in runs:gmatch("%d+") do
        parts[#parts + 1] = string.rep(ch, tonumber(num))
        ch = (ch == "0") and "1" or "0"
    end
    local s = table.concat(parts)
    if #s < gw * gh then s = s .. string.rep("0", gw * gh - #s) end
    local g = {}
    for r = 1, gh do g[r] = s:sub((r - 1) * gw + 1, r * gw) end
    return g
end

function F.save()
    local lines = { "# DetailedMap: the parts of each room you have explored (cells of 100 x 100 world units)." ..
        " Delete this file and the fog folder to start over." }
    local rows = {}
    for row in pairs(F.seen) do rows[#rows + 1] = row end
    table.sort(rows)
    for _, row in ipairs(rows) do
        local S = F.seen[row]
        if S.full then
            lines[#lines + 1] = row .. " 0 0 full - 0 0"
        elseif S.old then
            lines[#lines + 1] = row .. " 0 0 old - 0 0"
        elseif S.g then
            lines[#lines + 1] = string.format("%s %d %d %s %s %d %d", row, S.gw, S.gh, encodeGrid(S),
                S.csrc or "-", S.pic and 1 or 0, (S.cver ~= S.ver) and 1 or 0)
        end
    end
    local tmp = F.file .. ".tmp"
    local f = io.open(tmp, "w")
    if not f then
        say("fog: cannot write " .. tmp)
        return
    end
    f:write(table.concat(lines, "\n"), "\n")
    f:close()
    os.remove(F.file)
    local ok = os.rename(tmp, F.file)
    if not ok then say("fog: cannot rename " .. tmp) end
    F.dirty = false
end

local function load()
    local f = io.open(F.file, "r") or io.open(F.file .. ".tmp", "r")
    if not f then
        F.needMigrate = true
        return 0
    end
    local n = 0
    for line in f:lines() do
        local row, gw, gh, grid, src, file, stale = line:match("^(map_%S+) (%d+) (%d+) (%S+) (%S+) (%d) (%d)")
        if row then
            if grid == "full" then
                F.seen[row] = { full = true }
            elseif grid == "old" then
                F.seen[row] = { old = true }
            else
                gw, gh = tonumber(gw), tonumber(gh)
                local S = newState(gw, gh)
                S.g = decodeGrid(gw, gh, grid)
                S.cver = (stale == "0") and 1 or 0
                S.csrc = (src ~= "-") and src or nil
                S.pic = file == "1"
                S.gen = 1
                F.seen[row] = S
            end
            n = n + 1
        end
    end
    f:close()
    return n
end

-- ---------------------------------------------------------------- picture data (.pix)
-- P = { w, h, np, pal (index -> {r, g, b, a}), rows (y -> runs {index, length, index, length, ...};
--       equal rows share one table), ne (cell row -> "0101..": cells with something drawn) }
local function keepPix(name, P)
    F.pix[name] = P
    F.pixOrder[#F.pixOrder + 1] = name
    if #F.pixOrder > 4 then
        F.pix[table.remove(F.pixOrder, 1)] = nil
    end
    return P
end

-- a photograph: P = { photo = true, w, h, np, pal, ne, gw, gh, raw (one byte per pixel), at (where they start) }
function F.loadPhoto(name, s)
    local C = F.CELL
    local w, h, np, pos = string.unpack("<I2I2B", s, 5)
    local pal = {}
    for k = 0, np - 1 do
        pal[k] = { s:byte(pos, pos + 3) }
        pos = pos + 4
    end
    local gw, gh = (w + C - 1) // C, (h + C - 1) // C
    local ne = {}
    for cr = 1, gh do
        ne[cr] = s:sub(pos, pos + gw - 1)
        pos = pos + gw
    end
    if #s - pos + 1 ~= w * h then error(name .. ".pix: " .. (#s - pos + 1) .. " pixels, not " .. w .. " x " .. h) end
    return keepPix(name, { photo = true, w = w, h = h, np = np, pal = pal, ne = ne, gw = gw, gh = gh, raw = s, at = pos })
end

local function loadPix(name)
    local P = F.pix[name]
    if P then return P end
    local f = io.open(F.roomDir .. name .. ".pix", "rb")
    if not f then return nil end
    local s = f:read("a")
    f:close()
    if s and s:sub(1, 4) == "DMP1" then return F.loadPhoto(name, s) end
    if not s or s:sub(1, 4) ~= "DMF1" then return nil end
    local unpack, C = string.unpack, F.CELL
    local w, h, np, pos = unpack("<I2I2B", s, 5)
    local pal = {}
    for k = 0, np - 1 do
        pal[k] = { s:byte(pos, pos + 3) }
        pos = pos + 4
    end
    local gw, gh = (w + C - 1) // C, (h + C - 1) // C
    local rows, sets = {}, {}
    local prev, prevCells = nil, nil
    for y = 1, h do
        local cnt
        cnt, pos = unpack("<I2", s, pos)
        if cnt ~= 0xFFFF or prev == nil then
            local runs, cells, x = {}, {}, 0
            for i = 1, cnt do
                local k, n
                k, n, pos = unpack("<BI2", s, pos)
                runs[2 * i - 1], runs[2 * i] = k, n
                if k ~= 0 then
                    for c = x // C + 1, (x + n - 1) // C + 1 do cells[c] = true end
                end
                x = x + n
            end
            if x ~= w then error(name .. ".pix: row " .. y .. " has " .. x .. " pixels, not " .. w) end
            prev, prevCells = runs, cells
        end
        rows[y] = prev
        local cr = (y - 1) // C + 1
        local set = sets[cr]
        if not set then
            set = {}
            sets[cr] = set
        end
        for c in pairs(prevCells) do set[c] = true end
        if y % 64 == 0 and os.clock() > F.deadline then coroutine.yield() end
    end
    local ne = {}
    for cr = 1, gh do
        local set, t = sets[cr] or {}, {}
        for c = 1, gw do t[c] = set[c] and "1" or "0" end
        ne[cr] = table.concat(t)
    end
    P = { w = w, h = h, np = np, pal = pal, rows = rows, ne = ne, gw = gw, gh = gh }
    return keepPix(name, P)
end

-- ---------------------------------------------------------------- building a picture
-- cell row (string of 0/1) -> true (all seen), false (nothing seen) or {length px, seen, length px, seen, ...}
local function segments(m, gw, w)
    if not m:find("0", 1, true) then return true end
    if not m:find("1", 1, true) then return false end
    local C, segs, pos = F.CELL, {}, 1
    while pos <= gw do
        local seen = m:byte(pos) == 49                               -- 49: "1"
        local e = m:find(seen and "0" or "1", pos, true) or (gw + 1)  -- first cell of the next segment
        segs[#segs + 1] = math.min((e - 1) * C, w) - (pos - 1) * C
        segs[#segs + 1] = seen
        pos = e
    end
    return segs
end

local function mapRow(runs, fogMap)
    local out, m = {}, 0
    for i = 1, #runs, 2 do
        local v = fogMap[runs[i]]
        if m > 0 and out[m - 1] == v then
            out[m] = out[m] + runs[i + 1]
        else
            out[m + 1], out[m + 2] = v, runs[i + 1]
            m = m + 2
        end
    end
    return out
end

local function composeRow(runs, segs, fogMap)
    local out, m = {}, 0
    local ri, left = 1, runs[2]
    for si = 1, #segs, 2 do
        local need, seen = segs[si], segs[si + 1]
        while need > 0 and left do
            local k = runs[ri]
            local take = need < left and need or left
            local v = seen and k or fogMap[k]
            if m > 0 and out[m - 1] == v then
                out[m] = out[m] + take
            else
                out[m + 1], out[m + 2] = v, take
                m = m + 2
            end
            need, left = need - take, left - take
            if left == 0 then
                ri = ri + 2
                left = runs[ri + 1]
            end
        end
    end
    return out
end

local function sameRuns(a, b)
    if #a ~= #b then return false end
    for i = 1, #a do
        if a[i] ~= b[i] then return false end
    end
    return true
end

local function be32(v) return string.pack(">I4", v & 0xFFFFFFFF) end

local function chunk(tag, data)
    return be32(#data) .. tag .. data .. be32(crcStr(crcStr(0xFFFFFFFF, tag), data) ~ 0xFFFFFFFF)
end

-- the PNG file (a string) of picture P with the cells of grid g that are not seen yet in fog
function F.png(P, g)
    local C, w, h, np = F.CELL, P.w, P.h, P.np
    local fogMap = {}                    -- palette index -> index shown where not explored
    for k = 0, np - 1 do fogMap[k] = (F.mode == "hide" or k == 0) and 0 or (k + np - 1) end

    local bytes, nb, buf, nbits = {}, 0, 0, 0
    local function put(v, n)             -- n bits of v, least significant first (deflate's bit order)
        buf = buf | (v << nbits)
        nbits = nbits + n
        while nbits >= 8 do
            nb = nb + 1
            bytes[nb] = buf & 255
            buf = buf >> 8
            nbits = nbits - 8
        end
    end
    local D1C, D1N = distCode(1)
    local L = w + 1                      -- bytes per row: filter byte + one per pixel
    local DLC, DLN = distCode(L)

    put(1, 1)                            -- BFINAL: the only block
    put(1, 2)                            -- BTYPE 01: fixed Huffman codes
    local a, b = 1, 0                    -- Adler-32 of the raw rows
    local prevOut, cr0, segs, cache = nil, -1, nil, nil
    local fogged = {}
    for y = 1, h do
        local cr = (y - 1) // C + 1
        if cr ~= cr0 then
            cr0, segs, cache = cr, segments(g[cr], P.gw, w), {}
        end
        local runs = P.rows[y]
        local out = cache[runs]
        if not out then
            if segs == true then
                out = runs
            elseif segs == false then
                out = fogged[runs]
                if not out then
                    out = mapRow(runs, fogMap)
                    fogged[runs] = out
                end
            else
                out = composeRow(runs, segs, fogMap)
            end
            cache[runs] = out
        end
        if prevOut ~= nil and (out == prevOut or sameRuns(out, prevOut)) then
            local r = L                  -- the same as the row above: copy it (filter byte included)
            while r > 0 do
                local l = copyLen(r)
                put(LENC[l], LENN[l])
                put(DLC, DLN)
                r = r - l
            end
        else
            put(LITC[0], LITN[0])        -- filter byte: none
            for i = 1, #out, 2 do
                local v, n = out[i], out[i + 1]
                put(LITC[v], LITN[v])
                local r = n - 1
                while r >= 3 do
                    local l = copyLen(r)
                    put(LENC[l], LENN[l])
                    put(D1C, D1N)
                    r = r - l
                end
                for _ = 1, r do put(LITC[v], LITN[v]) end
            end
        end
        a, b = adlerRun(a, b, 0, 1)
        for i = 1, #out, 2 do a, b = adlerRun(a, b, out[i], out[i + 1]) end
        prevOut = out
        if y % 32 == 0 and os.clock() > F.deadline then coroutine.yield() end
    end
    put(LITC[256], LITN[256])            -- end of block
    if nbits > 0 then
        nb = nb + 1
        bytes[nb] = buf & 255
    end

    local parts = { "\120\1" }           -- zlib header (deflate, 32K window)
    for i = 1, nb, 4096 do parts[#parts + 1] = string.char(table.unpack(bytes, i, math.min(i + 4095, nb))) end
    parts[#parts + 1] = be32((b << 16) | a)
    local idat = table.concat(parts)

    local plte, trns = {}, {}
    for k = 0, np - 1 do
        local c = P.pal[k]
        plte[#plte + 1] = string.char(c[1], c[2], c[3])
        trns[#trns + 1] = string.char(c[4])
    end
    for k = 1, np - 1 do                 -- the same colours, faint: where not explored (fog = dim)
        local c = P.pal[k]
        plte[#plte + 1] = string.char(c[1], c[2], c[3])
        trns[#trns + 1] = string.char(math.floor(c[4] * F.DIM + 0.5))
    end
    return "\137PNG\r\n\26\n"
        .. chunk("IHDR", string.pack(">I4I4BBBBB", w, h, 8, 3, 0, 0, 0))
        .. chunk("PLTE", table.concat(plte))
        .. chunk("tRNS", table.concat(trns))
        .. chunk("IDAT", idat)
        .. chunk("IEND", "")
end

-- the same for a photograph; done: with the outline of a complete room
F.LINE_DONE = { 247, 203, 118 }
function F.photoPng(P, g, done)
    local C, w, h, raw = F.CELL, P.w, P.h, P.raw
    local out, n, zeros, segs = {}, 0, {}, nil
    for y = 1, h do
        if (y - 1) % C == 0 then segs = segments(g[(y - 1) // C + 1], P.gw, w) end
        local at = P.at + (y - 1) * w
        n = n + 1
        out[n] = "\0"                                                  -- filter byte: none
        local list = segs == true and { w, true } or segs == false and { w, false } or segs
        for i = 1, #list, 2 do
            local len, seen = list[i], list[i + 1]
            n = n + 1
            if seen then
                out[n] = raw:sub(at, at + len - 1)
            elseif F.mode == "hide" then
                zeros[len] = zeros[len] or string.rep("\0", len)
                out[n] = zeros[len]
            else
                out[n] = raw:sub(at, at + len - 1):gsub("[\4-\255]", "\2"):gsub("\1", "\3")
            end
            at = at + len
        end
        if y % 32 == 0 and os.clock() > F.deadline then coroutine.yield() end
    end
    local data = table.concat(out)
    local parts, a, b = { "\120\1" }, 1, 0
    for i = 1, #data, 65535 do                                         -- stored blocks: at most 65535 bytes each
        local len = math.min(65535, #data - i + 1)
        parts[#parts + 1] = string.pack("<BI2I2", i + len > #data and 1 or 0, len, ~len & 0xFFFF)
        parts[#parts + 1] = data:sub(i, i + len - 1)
    end
    for i = 1, #data, 8192 do
        a, b = adlerStr(a, b, data:sub(i, i + 8191))
        if os.clock() > F.deadline then coroutine.yield() end
    end
    parts[#parts + 1] = be32((b << 16) | a)
    local idat = table.concat(parts)
    local crc = crcStr(0xFFFFFFFF, "IDAT")
    for i = 1, #idat, 8192 do
        crc = crcStr(crc, idat:sub(i, i + 8191))
        if os.clock() > F.deadline then coroutine.yield() end
    end
    local plte, trns = {}, {}
    for k = 0, P.np - 1 do
        local c = P.pal[k]
        if done and (k == 1 or k == 3) then c = { F.LINE_DONE[1], F.LINE_DONE[2], F.LINE_DONE[3], c[4] } end
        plte[#plte + 1] = string.char(c[1], c[2], c[3])
        trns[#trns + 1] = string.char((k == 2 or k == 3) and math.floor(c[4] * F.DIM + 0.5) or c[4])
    end
    return "\137PNG\r\n\26\n"
        .. chunk("IHDR", string.pack(">I4I4BBBBB", w, h, 8, 3, 0, 0, 0))
        .. chunk("PLTE", table.concat(plte))
        .. chunk("tRNS", table.concat(trns))
        .. be32(#idat) .. "IDAT" .. idat .. be32(crc ~ 0xFFFFFFFF)
        .. chunk("IEND", "")
end

local function fogFile(row) return F.fogDir .. (F.slot and ("s" .. F.slot .. "_") or "") .. row .. ".png" end

-- runs inside a coroutine (F.step): builds the picture of `row` from picture `src` and the grid as it is now
-- (a photograph has "!photo" at the end of src, or "!done": with the outline of a complete room)
local function build(row, S, src)
    local t0 = os.clock()
    local plain = src:gsub("!%a+$", "")
    local P = loadPix(plain)
    if not P then
        say("fog: no " .. src .. ".pix: " .. row .. " is drawn whole")
        S.nofog = true
        F.changed[row] = true
        return
    end
    if P.gw ~= S.gw or P.gh ~= S.gh then          -- the picture changed size (other map data): start over
        local fresh = newState(P.gw, P.gh)
        for k, v in pairs(fresh) do S[k] = v end
    end
    local ver = S.ver
    local g = table.move(S.g, 1, S.gh, 1, {})     -- the grid may change while this waits for the next frame
    -- has every cell with something drawn been seen? any of them?
    local anySeen, anyFog = false, false
    for r = 1, S.gh do
        local m, ne = g[r], P.ne[r]
        if ne:find("1", 1, true) then
            if not m:find("0", 1, true) then
                anySeen = true
            elseif not m:find("1", 1, true) then
                anyFog = true
            else
                for c = 1, S.gw do
                    if ne:byte(c) == 49 then
                        if m:byte(c) == 49 then anySeen = true else anyFog = true end
                    end
                end
            end
        end
        if anySeen and anyFog then break end
    end
    if not anyFog then                             -- explored all of it: the plain picture from now on
        F.seen[row] = { full = true }
        os.remove(fogFile(row))
        F.changed[row], F.dirty = true, true
        say("fog: " .. row .. " explored")
        F.save()
        return
    end
    if not anySeen then                            -- nothing drawn has been on screen yet: no picture needed
        S.cver, S.csrc = ver, src
        if S.pic then
            S.pic = false
            F.changed[row] = true
        end
        F.dirty = true
        return
    end
    local data = P.photo and F.photoPng(P, g, src:sub(-5) == "!done") or F.png(P, g)
    if F.seen[row] ~= S then return end            -- another save was loaded meanwhile
    local f = io.open(fogFile(row), "wb")
    if not f then
        say("fog: cannot write " .. fogFile(row) .. ": " .. row .. " is drawn whole")
        S.nofog = true
        F.changed[row] = true
        return
    end
    f:write(data)
    f:close()
    S.cver, S.csrc, S.pic, S.gen = ver, src, true, S.gen + 1
    F.changed[row] = true
    F.builds = F.builds + 1
    if F.builds <= 30 then
        say(string.format("fog: picture of %s built (%d KB, %.0f ms)", row, #data // 1024, (os.clock() - t0) * 1000))
    end
    F.save()
end

local function runJob()
    local ok, err = coroutine.resume(F.job)
    for _, line in ipairs(F.notes) do F.log(line) end
    F.notes = {}
    if not ok then
        say("fog: building the picture of " .. tostring(F.jobRow) .. " failed: " .. tostring(err))
        local S = F.seen[F.jobRow]
        if S then S.nofog = true end
        F.changed[F.jobRow] = true
        F.job = nil
    elseif coroutine.status(F.job) == "dead" then
        F.job = nil
    end
end

-- ---------------------------------------------------------------- what main.lua calls

-- reads settings.txt and explored.txt; o = { modDir, roomDir, rooms, log }
function F.init(o)
    F.log = o.log or print
    F.roomDir = o.roomDir
    F.modDir = o.modDir
    F.file = o.modDir .. "\\explored.txt"
    local st = readSettings(o.modDir .. "\\settings.txt")
    if st.fog == "hide" or st.fog == "off" then F.mode = st.fog end
    F.oldRooms = (st.old_rooms == "fog") and "fog" or "full"
    local d = tonumber(st.dim or "")
    if d then F.DIM = math.max(0, math.min(1, d)) end
    F.fogAlpha = (F.mode == "hide") and 0 or F.DIM
    if F.mode == "off" then
        say("fog: off (settings.txt)")
        return
    end
    local probeRow = next(o.rooms)
    local pf = probeRow and io.open(o.roomDir .. probeRow .. ".pix", "rb")
    if not pf then
        say("fog: no .pix files in rooms (map data made without them), so no fog")
        return
    end
    pf:close()
    F.fogDir = o.modDir .. "\\fog\\"
    local probe = io.open(F.fogDir .. "probe.tmp", "wb")
    if probe then
        probe:close()
        os.remove(F.fogDir .. "probe.tmp")
    else
        F.fogDir = o.roomDir .. "fog_"
        say("fog: no fog folder in the mod folder; the pictures go to rooms")
    end
    local n = load()
    F.on = true
    say(string.format("fog: %s, old_rooms = %s, rooms explored in part or whole: %d%s", F.mode, F.oldRooms, n,
        F.needMigrate and " (first start: rooms already found will be drawn whole)" or ""))
end

-- the view is at pixel (px, py) of the picture of `row` (w x h pixels); hx, hy: half the view in pixels.
-- Marks those cells seen; true when something new was seen.
function F.explore(row, w, h, px, py, hx, hy)
    local S = F.seen[row]
    if S and S.old then
        if F.oldRooms ~= "fog" then return false end
        S = nil                                    -- old_rooms = fog: explored again from nothing
    end
    if S and (S.full or S.nofog) then return false end
    local C = F.CELL
    local gw, gh = (w + C - 1) // C, (h + C - 1) // C
    local c0 = math.max(1, math.floor((px - hx) / C) + 1)
    local c1 = math.min(gw, math.floor((px + hx) / C) + 1)
    local r0 = math.max(1, math.floor((py - hy) / C) + 1)
    local r1 = math.min(gh, math.floor((py + hy) / C) + 1)
    if c0 > c1 or r0 > r1 then return false end
    local key = row .. ":" .. c0 .. ":" .. c1 .. ":" .. r0 .. ":" .. r1
    if key == F.lastBox then return false end
    F.lastBox = key
    if S == nil or S.gw ~= gw or S.gh ~= gh then
        S = newState(gw, gh)
        F.seen[row] = S
    end
    local ones, changed = string.rep("1", c1 - c0 + 1), false
    for r = r0, r1 do
        local old = S.g[r]
        local new = old:sub(1, c0 - 1) .. ones .. old:sub(c1 + 1)
        if new ~= old then
            S.g[r] = new
            changed = true
        end
    end
    if changed then
        S.ver = S.ver + 1
        F.want[row] = true
        F.dirty = true
    end
    return changed
end

-- What room `row` shows, given `base` (the name of its picture as it would be without fog, hidden zones
-- applied): file path and texture key of its fog picture (nil: show `base`), and the opacity to show it with.
function F.picture(row, base)
    if not F.on then return nil, nil, 1 end
    local S = F.seen[row]
    if S and S.old then
        if F.oldRooms ~= "fog" then return nil, nil, 1 end
        S = nil
    end
    if S == nil then return nil, nil, F.needMigrate and 1 or F.fogAlpha end   -- (first start: not known yet)
    if S.full or S.nofog then return nil, nil, 1 end
    if S.cver ~= S.ver or S.csrc ~= base then F.want[row] = true end
    if S.pic then return fogFile(row), "fog:" .. (F.slot and (F.slot .. ":") or "") .. row .. ":" .. S.gen, 1 end
    return nil, nil, F.fogAlpha
end

-- Has point (px, py) of the picture of `row` (pixels; a door end of a connection line) been on screen?
-- The point is moved into the picture first, and a cell next to it counts too (a line ends at a room's
-- edge, where the drawing may stop a little short of it).
function F.seenAt(row, px, py)
    if not F.on or F.needMigrate then return true end
    local S = F.seen[row]
    if S and S.old then return F.oldRooms ~= "fog" end
    if S == nil then return false end
    if S.full or S.nofog or not S.g then return true end
    local C = F.CELL
    local c = math.max(1, math.min(S.gw, math.floor(px / C) + 1))
    local r = math.max(1, math.min(S.gh, math.floor(py / C) + 1))
    for rr = r - 1, r + 1 do
        local line = S.g[rr]
        if line then
            for cc = c - 1, c + 1 do
                if cc >= 1 and line:byte(cc) == 49 then return true end      -- 49: "1"
            end
        end
    end
    return false
end

-- the fog picture of `row` could not be loaded: build it again
function F.lost(row)
    local S = F.seen[row]
    if S and S.g then
        S.pic, S.cver = false, -1
        F.want[row] = true
    end
end

-- Work on the next picture for at most `budget` seconds. variantOf(row) gives the name of the room's
-- picture without fog; `current` (the player's room) goes first. Pictures that changed: F.changed.
function F.step(budget, variantOf, current)
    if not F.on then return end
    local now = os.clock()
    F.deadline = now + budget
    if F.job then
        runJob()
        return
    end
    local row = nil
    local cs = current and F.want[current] and F.seen[current]
    if cs and now - (cs.last or -100) >= F.MIN_GAP then
        row = current
    else
        for r in pairs(F.want) do
            local S = F.seen[r]
            if not S or not S.g or now - S.last >= F.MIN_GAP then
                row = r
                break
            end
        end
    end
    if row == nil then return end
    F.want[row] = nil
    local S = F.seen[row]
    if not S or not S.g or S.full or S.nofog then return end
    local src = variantOf(row)
    if S.cver == S.ver and S.csrc == src then return end
    S.last = now
    F.jobRow = row
    F.job = coroutine.create(function() build(row, S, src) end)
    runJob()
end

-- The save slot being played (a number). Each has its own file; one seen for the first time starts like the
-- first start with fog (F.migrate). True when it is another one than before: every room is to be shown again.
function F.useSlot(slot)
    if not F.on or slot == nil or slot == F.slot then return false end
    if F.slot == nil then
        F.legacy = F.seen                          -- explored.txt of 1.1, one for all saves (see F.migrate)
    elseif F.dirty then
        F.save()
    end
    F.slot = slot
    F.file = F.modDir .. "\\explored_" .. slot .. ".txt"
    F.seen, F.want, F.changed, F.lastBox = {}, {}, {}, nil
    F.job, F.dirty, F.needMigrate = nil, false, false
    local n = load()
    say(string.format("fog: save slot %d, rooms explored in part or whole: %d%s", slot, n,
        F.needMigrate and " (first time: rooms already found will be drawn as old_rooms says)" or ""))
    return true
end

-- First start with fog on: rooms the game already shows (`rows`) were found before. They are kept as
-- "old": drawn whole with settings.txt old_rooms = full, explored again with old_rooms = fog (the
-- setting can change later: it is read at every start).
function F.migrate(rows)
    if not F.needMigrate then return 0 end
    F.needMigrate = false
    local n = 0
    if #rows <= 1 then rows = {} end               -- a new game: its first room opens as you go, too
    for _, row in ipairs(rows) do
        local L = F.legacy and F.legacy[row]
        if not F.seen[row] and L and not L.old then
            -- updated from 1.1: what was explored of this room stays explored
            if L.g then
                local S = newState(L.gw, L.gh)
                table.move(L.g, 1, L.gh, 1, S.g)
                F.seen[row], F.want[row] = S, true
            else
                F.seen[row] = { full = true }
            end
        elseif not F.seen[row] then
            F.seen[row] = { old = true }
            n = n + 1
        end
    end
    F.save()
    say("fog: first start, rooms found before: " .. n .. (F.oldRooms == "fog" and " (to be explored again)" or " (drawn whole)"))
    return n
end

-- one line for F6
function F.status(row)
    if not F.on then return "fog: " .. F.mode end
    local S = row and F.seen[row]
    local state = "not seen"
    if S and S.old then state = "found before fog (old_rooms = " .. F.oldRooms .. ")"
    elseif S and S.full then state = "explored"
    elseif S and S.nofog then state = "drawn whole (no fog picture)"
    elseif S and S.g then
        local seen, all = 0, S.gw * S.gh
        for r = 1, S.gh do
            local _, k = S.g[r]:gsub("1", "")
            seen = seen + k
        end
        state = string.format("%d of %d cells seen, picture %s", seen, all, S.pic and ("#" .. S.gen) or "none")
    end
    return string.format("fog: %s, %s: %s, pictures built: %d", F.mode, tostring(row), state, F.builds)
end

return F
