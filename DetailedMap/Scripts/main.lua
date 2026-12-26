-- DetailedMap: replaces Ender Lilies' rectangle rooms on the map with detailed room pictures.
-- Every room listed in ../rooms/rooms.lua gets its picture and its place in the detailed layout.
--
-- Triggered:
--   * automatically, right after the game refreshes a room widget (post-hook on WBP_Map_Level:RefreshCurrentMap)
--   * manually with F6 while the map is open (also writes all map rooms to UE4SS.log)
--
-- Safety: widgets are only touched inside the hook / key press that found them, never later.
-- (v1 kept a widget pointer for a delayed call; after a fast travel the widget was already
-- destroyed and the game crashed.)

local TAG = "[DetailedMap] "
local function log(msg) print(TAG .. tostring(msg) .. "\n") end

local src = debug.getinfo(1, "S").source
local MOD_DIR = src:match("^@(.*)[\\/]Scripts[\\/][^\\/]+$") or "."
local ROOM_DIR = MOD_DIR .. "\\rooms\\"

local okRooms, ROOMS = pcall(dofile, ROOM_DIR .. "rooms.lua")
if not okRooms or type(ROOMS) ~= "table" then
    log("cannot read rooms.lua: " .. tostring(ROOMS))
    ROOMS = {}
end

local okLinks, LINKS = pcall(dofile, ROOM_DIR .. "links.lua")
if not okLinks or type(LINKS) ~= "table" then
    log("cannot read links.lua: " .. tostring(LINKS))
    LINKS = {}
end

-- explored parts of the rooms (Scripts/fog.lua, settings.txt): what has not been on screen yet is
-- faint or not drawn. Nothing breaks without it: FOG.on stays false.
local FOG
do
    local ok, mod = pcall(dofile, MOD_DIR .. "\\Scripts\\fog.lua")
    if ok and type(mod) == "table" then
        FOG = mod
        local okInit, err = pcall(FOG.init, { modDir = MOD_DIR, roomDir = ROOM_DIR, rooms = ROOMS, log = log })
        if not okInit then
            log("fog: start failed: " .. tostring(err))
            FOG.on = false
        end
    else
        log("cannot read fog.lua: " .. tostring(mod))
        FOG = { on = false }
    end
end

local lastMiniKey = nil         -- minimap redraw key (declared early: afterRelocate resets it)
-- ---- timers: everything runs on the game thread. (v12 and earlier ran timers on UE4SS's async
-- thread via LoopAsync while the game thread ran our hooks at the same time; Lua isn't made for
-- that and the game crashed now and then, mostly right after start or when opening the map.)
local HAS_GT = type(LoopInGameThreadWithDelay) == "function" and type(ExecuteInGameThreadWithDelay) == "function"

local function every(ms, fn)        -- returns a handle (or nil) for stopLoop
    if HAS_GT then return LoopInGameThreadWithDelay(ms, fn) end
    LoopAsync(ms, function() ExecuteInGameThread(fn); return false end)
    return nil
end

local function stopLoop(handle)
    if handle ~= nil and type(CancelDelayedAction) == "function" then pcall(CancelDelayedAction, handle) end
end

local function later(ms, fn)
    if HAS_GT then ExecuteInGameThreadWithDelay(ms, fn) return end
    ExecuteWithDelay(ms, function() ExecuteInGameThread(fn) end)
end

-- while the game loads a level, keep away from its objects
local busyUntil = 0
pcall(RegisterLoadMapPreHook, function() busyUntil = math.huge end)
pcall(RegisterLoadMapPostHook, function() busyUntil = os.clock() + 2 end)

local DRAW_AS_IMAGE = 3        -- ESlateBrushDrawType::Image
local reported = {}            -- one-time log messages

-- small state and settings live in one table: a Lua chunk may have only 200 local names
local V = {}

local function once(key, msg)
    if not reported[key] then reported[key] = true; log(msg) end
end

-- slow steps are written to the log (a step over 8 ms is a visible hitch); at most 300 lines
local slowLines = 0
local function timed(label, fn, ...)
    local t0 = os.clock()
    V.parts = nil
    local ok, err = pcall(fn, ...)
    local ms = (os.clock() - t0) * 1000
    if ms > 8 and slowLines < 300 then
        slowLines = slowLines + 1
        log(string.format("slow: %s took %.0f ms%s", label, ms,
            V.parts and #V.parts > 0 and (" (" .. table.concat(V.parts, ", ") .. ")") or ""))
    end
    if not ok then once("err-" .. label .. tostring(err), label .. " failed: " .. tostring(err)) end
    return ok
end
V.roomCalls, V.roomTime = 0, 0      -- room refreshes from the game since the last relocate
-- parts of a step that took over 1 ms, for the "slow:" line (V.parts is filled by V.mark)
function V.mark(label)
    local now = os.clock()
    if V.parts == nil then V.parts, V.partAt = {}, now end
    local ms = (now - V.partAt) * 1000
    if ms >= 1 then V.parts[#V.parts + 1] = string.format("%s %.0f", label, ms) end
    V.partAt = now
end

local function valid(o)
    if o == nil or o.IsValid == nil then return false end
    local ok, v = pcall(function() return o:IsValid() end)
    return ok and v
end

local function nameOf(o)
    local ok, n = pcall(function() return o:GetFName():ToString() end)
    return ok and n or "?"
end

local function rowName(widget)
    local ok, name = pcall(function() return widget.GameMapHandle.RowName:ToString() end)
    return ok and name or nil
end

-- a widget of a user widget's tree by name. Every widget of one tree has the same outer (the
-- WidgetTree), so its path is <owner>.WidgetTree.<name>: one lookup. Walking the tree (below, the
-- fallback) took hundreds of calls for a big tree, and it ran for every room on every level change.
local directMiss = {}
local function walkTree(w, wanted, depth)
    if not valid(w) or depth > 8 then return nil end
    if nameOf(w) == wanted then return w end
    local okCount, n = pcall(function() return w:GetChildrenCount() end)
    if okCount and type(n) == "number" then
        for i = 0, n - 1 do
            local okChild, c = pcall(function() return w:GetChildAt(i) end)
            if okChild then
                local found = walkTree(c, wanted, depth + 1)
                if found then return found end
            end
        end
    end
    local okContent, c = pcall(function() return w:GetContent() end)
    if okContent and valid(c) then return walkTree(c, wanted, depth + 1) end
    return nil
end

local function findChild(w, wanted, depth)
    if w == nil then return nil end
    local okP, full = pcall(function() return w:GetFullName() end)
    local prefix = okP and type(full) == "string" and full:match("^%S+ (.*%.WidgetTree%.)[^%.]+$")
    if prefix then
        local o = StaticFindObject(prefix .. wanted)
        if valid(o) then return o end
    end
    local found = walkTree(w, wanted, depth or 0)
    if found and not directMiss[wanted] then
        directMiss[wanted] = true
        log("note: " .. wanted .. " was only found by walking the tree")
    end
    return found
end

local function loadTexture(widget, file)
    local krl = StaticFindObject("/Script/Engine.Default__KismetRenderingLibrary")
    if not valid(krl) then
        once("krl", "KismetRenderingLibrary not found")
        return nil
    end
    local ok, tex = pcall(function() return krl:ImportFileAsTexture2D(widget, file) end)
    if not ok then
        once("import-err", "ImportFileAsTexture2D failed: " .. tostring(tex))
        return nil
    end
    if not valid(tex) then
        once("import-nil", "ImportFileAsTexture2D returned nothing for " .. file)
        return nil
    end
    return tex
end

local COLLAPSED = 1             -- ESlateVisibility::Collapsed

-- size of the whole detailed layout (+ margin): the stock map is sized by an invisible
-- 6400x2700 "BG" image, scrolling and centering are clamped to it
local EXTENT_X, EXTENT_Y = 0, 0
for _, r in pairs(ROOMS) do
    if r.x and r.mw then EXTENT_X = math.max(EXTENT_X, r.x + r.mw) end
    if r.y and r.mh then EXTENT_Y = math.max(EXTENT_Y, r.y + r.mh) end
end
EXTENT_X, EXTENT_Y = EXTENT_X + 300, EXTENT_Y + 300

local function callScroll(sc)
    -- ScrollToCurrentMap has a bool out-param; try with and without a table for it
    if pcall(function() sc:ScrollToCurrentMap({}) end) then return true end
    return pcall(function() sc:ScrollToCurrentMap() end)
end

local function isLive(o)
    -- FindAllOf also returns blueprint templates (archetypes); only touch real, spawned widgets
    local ok, fn = pcall(function() return o:GetFullName() end)
    return ok and type(fn) == "string" and fn:find("/Engine/Transient", 1, true) ~= nil
end

local function liveOf(cls)
    local out = {}
    for _, o in ipairs(FindAllOf(cls) or {}) do
        if valid(o) and isLive(o) then out[#out + 1] = o end
    end
    return out
end

local function scrollables()
    local out = liveOf("WBP_MapScrollable_C")
    for _, o in ipairs(liveOf("WBP_MapScrollableTick_C")) do out[#out + 1] = o end
    return out
end

local function treeRoot(w)
    local root = nil
    pcall(function() root = w.WidgetTree.RootWidget end)
    return root
end

-- Runs once after a burst of room refreshes. It looks every widget up again (FindAllOf)
-- instead of keeping pointers, so nothing stale is touched after a level change.
local applyLinkSecrets, restoreLinks, applyLink, placeLinks   -- defined below (connection lines)
local afterRelocate                                            -- defined below, after find()


-- F6 diagnostics: where each map view is scrolled to
local function dumpViews()
    for _, sc in ipairs(scrollables()) do
        pcall(function()
            local map = findChild(treeRoot(sc), "WBP_Map", 0)
            local t = map.RenderTransform
            local o = map.Slot.LayoutData.Offsets
            log(string.format("view %s: DefaultScale %.2f, map translate (%.0f, %.0f) scale (%.2f, %.2f), map slot %.0fx%.0f",
                sc:GetFullName():match("[^%.]+$") or "?", sc.DefaultScale.X,
                t.Translation.X, t.Translation.Y, t.Scale.X, t.Scale.Y, o.Right, o.Bottom))
        end)
    end
end

local relocatePending = false
local function scheduleAfterRelocate()
    if relocatePending then return end
    relocatePending = true
    later(150, function()
        relocatePending = false
        timed("placing the maps", afterRelocate)
    end)
end

local HIDDEN = 2                 -- ESlateVisibility::Hidden
local complete = {}              -- row -> true when the game shows the room as complete
-- tints multiply the picture. Versions with grey pictures ship rooms/style.lua with the colours
-- (game look: teal / orange); older pale-blue versions keep their colours, complete ones go orange.
local TINT_NORMAL = { R = 1.0, G = 1.0, B = 1.0, A = 1.0 }
local TINT_COMPLETE = { R = 1.0, G = 0.62, B = 0.22, A = 1.0 }
do
    local okStyle, style = pcall(dofile, ROOM_DIR .. "style.lua")
    if okStyle and type(style) == "table" and style.normal and style.complete then
        TINT_NORMAL, TINT_COMPLETE = style.normal, style.complete
        V.photo = style.photo == true       -- photographs: the colours are in the pictures (rooms, rooms/done)
        log(V.photo and "style: photographs" or "style: game colours")
    end
end
local currentRow = nil           -- row name of the room the player is in (e.g. "map_church_12")
V.lastPlayer = nil           -- last player position (world Y, Z), for F6 diagnostics

-- Paths of the long-lived widgets/objects, rediscovered at most once a second. Every tick looks
-- them up by path (StaticFindObject returns nothing for an object that is gone), so no object
-- pointer is kept between ticks.
local paths = { pc = nil, mini = nil, layouts = {}, legends = {} }
V.lastDiscover = -10
V.lastHook = -10             -- os.clock() of the last game refresh we reacted to
V.QUIET = 0.4                -- seconds to stay away from the map widgets after such a burst

local function pathOf(o)
    local ok, full = pcall(function() return o:GetFullName() end)
    return ok and type(full) == "string" and full:match("^%S+ (.+)$") or nil
end

local function find(path)
    if not path then return nil end
    local o = StaticFindObject(path)
    if valid(o) then return o end
    return nil
end

local function discover()
    V.lastDiscover = os.clock()
    paths.pc = nil
    for _, cls in ipairs({ "ZenithPlayerController", "PlayerController" }) do
        for _, pc in ipairs(FindAllOf(cls) or {}) do
            if valid(pc) and paths.pc == nil and not (pathOf(pc) or ""):find("Default__", 1, true) then
                paths.pc = pathOf(pc)
            end
        end
    end
    local ac = liveOf("WBP_Map_Autocentered_C")[1]
    paths.mini = ac and pathOf(ac) or nil
    -- the game's own minimap button (right stick click) cycles its sizes, one of them off: say so in the log
    if ac then
        local shown, w = true, ac
        for _ = 1, 12 do
            local okV, vis = pcall(function() return w:IsVisible() end)
            if okV and vis == false then shown = false break end
            local okP, parent = pcall(function() return w:GetParent() end)
            if not okP or not valid(parent) then break end
            w = parent
        end
        if shown ~= V.miniShown then
            log(shown and "minimap: shown" or "minimap: hidden by the game (its minimap button, right stick click, shows it again)")
            V.miniShown = shown
        end
    end
    paths.legends = {}
    for _, lg in ipairs(liveOf("WBP_Map_Legend_C")) do
        local p = pathOf(lg)
        if p then paths.legends[#paths.legends + 1] = p end
    end
    paths.layouts = {}
    local miniTop = paths.mini and paths.mini:match("^(.-)%.WidgetTree%.")
    local all, hidden = 0, {}
    for _, lw in ipairs(liveOf("MapLayout_Widget_C")) do
        local p = pathOf(lw)
        if p then
            all = all + 1
            -- the menu it belongs to (first widget of the path) still on screen? Closed only when it is
            -- neither in the viewport nor inside another widget (and both could be asked); the minimap's
            -- always counts as shown
            local top = p:match("^(.-)%.WidgetTree%.")
            local shown = true
            if top and top ~= miniTop then
                local tw = find(top)
                local okV, inv = pcall(function() return tw:IsInViewport() end)
                local okP, parent = pcall(function() return tw:GetParent() end)
                if okV and inv == false and okP and not valid(parent) then shown = false end
            end
            if shown then paths.layouts[#paths.layouts + 1] = p else hidden[p] = true end
        end
    end
    V.hiddenLayout = hidden
    once("layouts-" .. all .. "-" .. #paths.layouts, string.format("maps alive: %d, on screen: %d", all, #paths.layouts))
end


afterRelocate = function()
    local nb, nl, nm, ns = 0, 0, 0, 0
    discover()
    if V.roomTime > 0.008 then
        log(string.format("slow: %d room refreshes from the game took %.0f ms in all", V.roomCalls, V.roomTime * 1000))
    end
    V.roomCalls, V.roomTime = 0, 0
    -- 1. the invisible BG image that gives the layout canvas its size
    for _, lp in ipairs(paths.layouts) do
        local bg = find(lp .. ".WidgetTree.BG")
        if valid(bg) and pcall(function() bg.Slot:SetSize({ X = EXTENT_X, Y = EXTENT_Y }) end) then nb = nb + 1 end
    end
    -- 2. connection lines (placeLinks, further down)
    nl = placeLinks() or 0
    -- 3. the scroll widgets compute the map centre from their WBP_Map slot size (6400x2700 in the asset)
    for _, sc in ipairs(scrollables()) do
        local map = findChild(treeRoot(sc), "WBP_Map", 0)
        if valid(map) and pcall(function() map.Slot:SetSize({ X = EXTENT_X, Y = EXTENT_Y }) end) then nm = nm + 1 end
    end
    -- 4. centre again on the current room, now that everything has its new place and size
    for _, sc in ipairs(scrollables()) do
        if callScroll(sc) then ns = ns + 1 end
    end
    lastMiniKey = nil -- make the minimap redraw with the moved lines on the next tick
    once(string.format("after-%d-%d-%d-%d", nb, nl, nm, ns),
        string.format("bg resized: %d, links moved: %d, map slots resized: %d, re-centered: %d", nb, nl, nm, ns))
end

-- Hidden zones (behind fake walls) appear on the map once the heroine has been inside them.
-- Remembered in revealed.txt in the mod folder ("map_church_12 1" = zone 1 of that room).
local REVEALED_FILE = MOD_DIR .. "\\revealed.txt"
local revealed = {}               -- row -> { [zone index] = true }
do
    local f = io.open(REVEALED_FILE, "r")
    if f then
        for line in f:lines() do
            local row, k = line:match("^(%S+)%s+(%d+)")
            if row then
                revealed[row] = revealed[row] or {}
                revealed[row][tonumber(k)] = true
            end
        end
        f:close()
    end
end

local function saveRevealed(row, k)
    local f = io.open(REVEALED_FILE, "a")
    if f then f:write(row .. " " .. k .. "\n"); f:close() end
end


-- the picture a room has without fog: the full one if it has no hidden zones or all are revealed,
-- otherwise rooms/<row>__m<mask>.png (bit k-1 set = zone k revealed). Returns its name and a cache key.
function V.basePicture(row)
    local info = ROOMS[row]
    if not info or not info.zones then return row, row end
    local mask, full = 0, 0
    for k = 1, #info.zones do
        full = full | (1 << (k - 1))
        if revealed[row] and revealed[row][k] then mask = mask | (1 << (k - 1)) end
    end
    if mask == full then return row, row end
    return row .. "__m" .. mask, row .. "#" .. mask
end
-- the picture fog.lua builds a partly explored room from ("!photo", "!done": a photograph, the outline of a
-- room not complete / complete)
function V.fogSource(row)
    local file = V.basePicture(row)
    if not V.photo then return file end
    return file .. (complete[row] and "!done" or "!photo")
end

-- which picture a room shows: file path, texture cache key and the opacity to show it with. A room
-- explored only in part shows its fog picture (fog.lua); one not explored at all its picture, faint.
-- Photographs (style.lua: photo = true) have a second set in rooms/done, with the outline of a complete room.
local function pictureOf(row)
    local file, key = V.basePicture(row)
    local dir = ROOM_DIR
    if V.photo and complete[row] then dir, key = ROOM_DIR .. "done\\", key .. "!done" end
    if FOG.on then
        local ok, fp, fk, alpha = pcall(FOG.picture, row, V.fogSource(row))
        if not ok then
            log("fog: " .. tostring(fp) .. " (fog off)")
            FOG.on = false
        elseif fp then
            return fp, fk, alpha or 1
        else
            return dir .. file .. ".png", key, alpha or 1
        end
    end
    return dir .. file .. ".png", key, 1
end

-- No blue frame around the current room: the player's icon says where you are. (See-through, not hidden: the
-- game owns the visibility.)
function V.hideFrame(root)
    local frame = findChild(root, "CurrentMapBorder", 0)
    if valid(frame) then pcall(function() frame:SetRenderOpacity(0) end) end
end

-- the colour a room's picture is multiplied with: the game's (complete or not), faint where fog says so
function V.tintOf(row)
    local t = complete[row] and TINT_COMPLETE or TINT_NORMAL
    local _, _, alpha = pictureOf(row)
    if alpha == nil or alpha >= 1 then return t end
    return { R = t.R, G = t.G, B = t.B, A = (t.A or 1) * alpha }
end

-- The part of a split room at point (ox, oy) of its unsplit picture, read from the picture itself
-- (info.cells: one char per cell x cell map units, '.' empty, '1'.. part number; tools/apply_layout.py):
-- the nearest part within 8 cells, on a tie the part the player was in. The parts' boxes overlap
-- (a lift shaft's box covers the ends of the corridors), so the boxes alone put the marker wrong.
V.cellRows, V.lastPiece = {}, {}
function V.pieceAt(info, ox, oy)
    local rows = V.cellRows[info]
    if rows == nil then
        rows = {}
        for r in string.gmatch(info.cells, "[^/]+") do rows[#rows + 1] = r end
        V.cellRows[info] = rows
    end
    local c = info.cell or 4
    local ci, cj = math.floor(ox / c) + 1, math.floor(oy / c) + 1
    local best, bd = nil, nil
    for dj = -8, 8 do
        local row = rows[cj + dj]
        if row then
            for di = -8, 8 do
                local b = ci + di >= 1 and row:byte(ci + di) or nil
                if b and b ~= 46 then                                -- 46: '.'
                    local k = b <= 57 and (b - 48) or (b - 87)       -- '1'..'9' then 'a'.. (10..)
                    local d = di * di + dj * dj
                    if bd == nil or d < bd or (d == bd and k == V.lastPiece[info]) then best, bd = k, d end
                end
            end
        end
    end
    return best
end

-- room-local world point (Y, Z) -> point in the room widget (map units from its top-left)
local function roomPoint(info, wy, wz)
    local u = (wy - info.ly0) / (info.ly1 - info.ly0)
    local v = (info.lz1 - wz) / (info.lz1 - info.lz0)
    u = math.max(0, math.min(1, u)); v = math.max(0, math.min(1, v))
    -- a room split into parts moved apart on the map lists the parts with their shift in the picture
    local ox, oy = u * (info.omw or info.mw), v * (info.omh or info.mh)
    if info.pieces and info.cells then
        local k = V.pieceAt(info, ox, oy)
        local pc = k and info.pieces[k]
        if pc then
            V.lastPiece[info] = k
            return ox + pc.sx, oy + pc.sy
        end
    end
    if info.pieces then
        local best, bd = nil, nil
        for _, pc in ipairs(info.pieces) do
            local ddx = math.max(pc.x0 - ox, 0, ox - pc.x1)
            local ddy = math.max(pc.y0 - oy, 0, oy - pc.y1)
            -- outside: distance; inside: prefer the smallest part (a tall shaft's box covers a lot)
            local d = ddx * ddx + ddy * ddy
            if d == 0 then d = -1 / ((pc.x1 - pc.x0) * (pc.y1 - pc.y0) + 1) end
            if bd == nil or d < bd then best, bd = pc, d end
        end
        if best then return ox + best.sx, oy + best.sy end
    end
    return ox, oy
end

-- fog (fog.lua): has the place of this room's respite been on screen? (its icon and name wait till then)
V.restPx = {}                 -- row -> { px, py }: the respite in the room's picture, pixels
function V.fogRestSeen(row)
    local info = ROOMS[row]
    if not FOG.on or not info or not info.rest then return true end
    local p = V.restPx[row]
    if not p then
        local nx, ny = roomPoint(info, info.rest.y, info.rest.z)
        p = { nx * info.w / info.mw, ny * info.h / info.mh }
        V.restPx[row] = p
    end
    local ok, seen = pcall(FOG.seenAt, row, p[1], p[2])
    return not ok or seen
end

local function playerLocation()
    local pc = find(paths.pc)
    if not pc then return nil end
    local ok, loc = pcall(function()
        local pawn = pc.Pawn
        if not valid(pawn) then return nil end
        return pawn:K2_GetActorLocation()
    end)
    if ok and loc ~= nil then return loc.Y, loc.Z end
    return nil
end

-- minimap size in its small mode (the stock one is 328 x 180)
local MINI_W, MINI_H = 520, 285
V.STOCK_MINI_W = 328

local lastView = nil -- F6 diagnostics: last minimap scroll values
V.lastTickKey = nil

-- Called often: puts the "you are here" icon where the player really is,
-- and keeps the minimap centred on the player instead of on the room's centre.
-- ===================== custom markers =====================
-- On the big map a faint "ghost" of the next marker sits in the middle of the view (its tip is the spot),
-- like Hollow Knight / Metroid Dread. R2 (or M) puts a marker there, or removes the marker already there
-- (then the ghost hides, so that marker stands out); L2 (or N) switches the colour of the ghost.
-- Over a respite icon its name shows above the ghost. The map legend gets two rows about the buttons.
-- Markers live in markers.txt next to this mod, in map units, and show on the big map and the minimap.
local UI_DIR = MOD_DIR .. "\\ui\\"
V.MARKERS_FILE = MOD_DIR .. "\\markers.txt"
local MARKER_COLORS = {
    { R = 1.00, G = 0.32, B = 0.32, A = 1.0 },   -- red
    { R = 1.00, G = 0.85, B = 0.24, A = 1.0 },   -- yellow
    { R = 0.38, G = 0.94, B = 0.48, A = 1.0 },   -- green
    { R = 0.75, G = 0.52, B = 0.99, A = 1.0 },   -- violet
}
V.MARKER_SIZE = 30        -- map units (the pin's height; its tip is the marked spot)
V.REMOVE_RADIUS = 20      -- map units: R2 near an existing marker removes it
V.GHOST_OPACITY = 0.5
V.ghostState = {}         -- big-map widget path -> what its ghost shows now
V.KEYS_PLACE = { "Gamepad_RightTrigger", "M" }
V.KEYS_COLOR = { "Gamepad_LeftTrigger", "N" }

local markers = {}            -- id -> { x = , y = , c = colour index }
V.nextMarkerId = 1
local markerColor = 1
V.markersVersion = 1      -- bumped on every change; layouts are re-synced when it differs
V.goneMarkers = {}        -- ids removed this session (their widgets must go too)

-- The map may be moved as a whole (rooms/shift.lua, tools/shift_layout.py: no room left of the map's
-- origin, where the game can't scroll). Markers remember the shift they were placed with.
local SHIFT = { x = 0, y = 0 }
do
    local ok, t = pcall(dofile, ROOM_DIR .. "shift.lua")
    if ok and type(t) == "table" then SHIFT = { x = t.x or 0, y = t.y or 0 } end
end
V.markersShift = { x = 0, y = 0 }     -- markers saved before shifts existed: no shift

do
    local f = io.open(V.MARKERS_FILE, "r")
    if f then
        for line in f:lines() do
            local c = line:match("^color%s+(%d+)")
            if c then markerColor = math.max(1, math.min(#MARKER_COLORS, tonumber(c))) end
            local sx, sy = line:match("^shift%s+([%-%d%.]+)%s+([%-%d%.]+)")
            if sx then V.markersShift = { x = tonumber(sx), y = tonumber(sy) } end
            local id, x, y, ci = line:match("^(%d+)%s+([%-%d%.]+)%s+([%-%d%.]+)%s+(%d+)")
            if id then
                id = tonumber(id)
                markers[id] = { x = tonumber(x), y = tonumber(y), c = tonumber(ci) }
                V.nextMarkerId = math.max(V.nextMarkerId, id + 1)
            end
        end
        f:close()
    end
end

local function saveMarkers()
    local f = io.open(V.MARKERS_FILE, "w")
    if not f then return end
    f:write("color " .. markerColor .. "\n")
    f:write(string.format("shift %.1f %.1f\n", SHIFT.x, SHIFT.y))
    for id, m in pairs(markers) do
        f:write(string.format("%d %.1f %.1f %d\n", id, m.x, m.y, m.c))
    end
    f:close()
end

if V.markersShift.x ~= SHIFT.x or V.markersShift.y ~= SHIFT.y then
    local dx, dy = SHIFT.x - V.markersShift.x, SHIFT.y - V.markersShift.y
    local n = 0
    for _, m in pairs(markers) do
        m.x, m.y = m.x + dx, m.y + dy
        n = n + 1
    end
    saveMarkers()
    log(string.format("map moved by (%.0f, %.0f): %d markers moved along", dx, dy, n))
end

-- textures of the icons, kept like the room pictures (checked by full name before reuse)
local uiTex = {}
local function fileTexture(context, file)
    local c = uiTex[file]
    if c then
        local ok, nm = pcall(function() return valid(c.tex) and c.tex:GetFullName() or nil end)
        if ok and nm == c.name then return c.tex end
    end
    local tex = loadTexture(context, file)
    if tex == nil then return nil end
    local okN, nm = pcall(function() return tex:GetFullName() end)
    uiTex[file] = { tex = tex, name = okN and nm or "?" }
    return tex
end

local function uiTexture(context, name)
    return fileTexture(context, UI_DIR .. name .. ".png")
end

local classes = {}
-- a new UMG widget of class `cls` (e.g. "Image") named `name` inside widget `owner`,
-- so it can be found again by path
local function newWidget(cls, owner, name)
    local c = classes[cls]
    if not valid(c) then
        c = StaticFindObject("/Script/UMG." .. cls)
        classes[cls] = c
    end
    if not valid(c) then once("nocls-" .. cls, "UMG class not found: " .. cls) return nil end
    local ok, w = pcall(function() return StaticConstructObject(c, owner.WidgetTree, FName(name)) end)
    if not ok or not valid(w) then once("nonew-" .. name, "could not create " .. name) return nil end
    pcall(function() w:SetVisibility(3) end)     -- HitTestInvisible: never takes input
    return w
end

-- A canvas drawn above everything else in canvas panel `parent` of widget `owner`.
-- The game draws the map with bExplicitCanvasChildZOrder: children of a canvas with the same ZOrder
-- share one draw layer, and a plain child of ours lands under the rooms' nested pictures (the
-- current room is nested deepest). An Overlay draws each child after the first one layer higher, so
-- `lift` empty spacers in front of our canvas raise it above the map; the high ZOrder is a second
-- way to the same end.
local function topCanvas(owner, parent, name, lift, w, h)
    local op = pathOf(owner)
    local c = op and find(op .. ".WidgetTree." .. name .. "_Canvas")
    if c then return c end
    local ov = newWidget("Overlay", owner, name)
    if not ov then return nil end
    local okS, slot = pcall(function() return parent:AddChildToCanvas(ov) end)
    if not okS or not valid(slot) then once("noslot-" .. name, "could not add " .. name) return nil end
    pcall(function()
        if w then      -- a fixed area from the top left corner
            slot:SetAnchors({ Minimum = { X = 0, Y = 0 }, Maximum = { X = 0, Y = 0 } })
            slot:SetAlignment({ X = 0, Y = 0 })
            slot:SetPosition({ X = 0, Y = 0 })
            slot:SetSize({ X = w, Y = h })
        else           -- the whole parent
            slot:SetAnchors({ Minimum = { X = 0, Y = 0 }, Maximum = { X = 1, Y = 1 } })
            slot:SetOffsets({ Left = 0, Top = 0, Right = 0, Bottom = 0 })
        end
    end)
    local okZ, errZ = pcall(function() slot:SetZOrder(100000) end)
    local okR, z = pcall(function() return slot:GetZOrder() end)
    once("zorder-" .. name, name .. ": SetZOrder " .. (okZ and "ok" or ("failed: " .. tostring(errZ)))
        .. ", reads back " .. tostring(okR and z or "?"))
    for i = 1, lift do
        local sp = newWidget("Spacer", owner, name .. "_Lift" .. i)
        if sp then pcall(function() ov:AddChildToOverlay(sp) end) end
    end
    c = newWidget("CanvasPanel", owner, name .. "_Canvas")
    if not c then return nil end
    pcall(function()
        local oslot = ov:AddChildToOverlay(c)
        oslot:SetHorizontalAlignment(0)             -- fill
        oslot:SetVerticalAlignment(0)
    end)
    log(name .. " layer added")
    return c
end

-- an Image added to canvas `canvas`; returns the image and its canvas slot
local function addImage(owner, canvas, name)
    local img = newWidget("Image", owner, name)
    if not img then return nil end
    local ok, slot = pcall(function() return canvas:AddChildToCanvas(img) end)
    if not ok or not valid(slot) then once("noslot-" .. name, "could not add " .. name) return nil end
    return img, slot
end

-- text in the game's own font, styled like `templ` (a TextBlock of the game) when given
local GAME_FONT = "/Game/_Zenith/Fonts/FOT-PearlStd-L_Font.FOT-PearlStd-L_Font"
local function styleText(tb, templ, size, color)
    local fontObj, face, sz
    if templ then
        pcall(function()
            fontObj = templ.Font.FontObject
            face = templ.Font.TypefaceFontName
            sz = templ.Font.Size
        end)
    end
    if not valid(fontObj) then fontObj = StaticFindObject(GAME_FONT) end
    pcall(function() if valid(fontObj) then tb.Font.FontObject = fontObj end end)
    pcall(function() tb.Font.TypefaceFontName = face or FName("Default") end)
    pcall(function() tb.Font.Size = size or sz or 19 end)
    if not color and templ then
        pcall(function()
            local c = templ.ColorAndOpacity.SpecifiedColor
            color = { R = c.R, G = c.G, B = c.B, A = c.A }
        end)
    end
    if color then
        pcall(function() tb:SetColorAndOpacity({ SpecifiedColor = color, ColorUseRule = 0 }) end)
    end
end

local function setText(tb, text)
    if type(text) == "string" then text = FText(text) end
    return pcall(function() tb:SetText(text) end)
end

-- ===================== connection lines =====================
-- The game's link widget (WBP_Map_Link) is a straight line between two dots; afterRelocate moves it to
-- the doors. The game draws it, with its white dots at the ends (they are the two ends of the line's own
-- brush; BaseA / BaseB are the lock and "unexplored" marks). A line that would cross rooms comes with
-- corner points (links.lua: pts, tools/route_links.py, rounded corners): the mod hides the game's line
-- and draws the bent one from plain bars plus the two end dots, above the rooms (DM_Routes). Only bent
-- lines and lines into hidden zones need the mod; a slow sweep keeps them in step with the game. A link with an end in a hidden zone not found yet
-- loses that end's dot and its line (za / zb, tools/link_zones.py). What the game shows is remembered
-- per part so it can be put back. On the big map the line under the ghost is highlighted.
local gameParts = {}          -- link path -> { keep = {part = visibility the game set}, mine = {part = true} }
local lineShown = {}          -- link name -> true when its line is on the map
local routeColor, routeThick = {}, {}
local GEO = {}                -- link name -> { x1, y1, x2, y2, ... } the line on the map
for name, info in pairs(LINKS) do
    if info.pts then
        GEO[name] = info.pts
    elseif info.len then
        local a = math.rad(info.angle)
        local dx, dy = math.cos(a) * info.len / 2, math.sin(a) * info.len / 2
        GEO[name] = { info.x - dx, info.y - dy, info.x + dx, info.y + dy }
    end
end

local function zoneHidden(row, k)
    return k ~= nil and not (revealed[row] and revealed[row][k])
end

-- Fog (fog.lua): a line shows once both its door ends have been on screen, the mark at a door (BaseA /
-- BaseB) once that door has. An end belongs to the room (ra / rb) whose box it is nearer to; its place
-- in that room's picture is worked out once.
V.linkEnds = {}               -- link name -> { a = { row, px, py }, b = { row, px, py } }
function V.fogHidesEnd(name, e)
    if not FOG.on then return false end
    local ends = V.linkEnds[name]
    if ends == nil then
        ends = {}
        local info, p = LINKS[name], GEO[name]
        local function boxDist(r, x, y)
            local dx = math.max(r.x - x, 0, x - (r.x + r.mw))
            local dy = math.max(r.y - y, 0, y - (r.y + r.mh))
            return dx * dx + dy * dy
        end
        local ra, rb = info and ROOMS[info.ra], info and ROOMS[info.rb]
        if p and ra and rb and ra.x and rb.x then
            local x1, y1, x2, y2 = p[1], p[2], p[#p - 1], p[#p]
            if boxDist(ra, x2, y2) + boxDist(rb, x1, y1) < boxDist(ra, x1, y1) + boxDist(rb, x2, y2) then
                x1, y1, x2, y2 = x2, y2, x1, y1
            end
            ends.a = { info.ra, (x1 - ra.x) * ra.w / ra.mw, (y1 - ra.y) * ra.h / ra.mh }
            ends.b = { info.rb, (x2 - rb.x) * rb.w / rb.mw, (y2 - rb.y) * rb.h / rb.mh }
        end
        V.linkEnds[name] = ends
    end
    local c = ends[e]
    if not c then return false end
    local ok, seen = pcall(FOG.seenAt, c[1], c[2], c[3])
    return ok and not seen
end

-- does fog hide any part of this link now?
function V.fogHidesLink(name)
    return FOG.on and (V.fogHidesEnd(name, "a") or V.fogHidesEnd(name, "b"))
end

local function shown(v)
    return v ~= nil and v ~= COLLAPSED and v ~= HIDDEN
end

local function visOf(w)
    local ok, v = pcall(function() return w:GetVisibility() end)
    return ok and tonumber(v) or nil
end

local function layoutOf(lp)
    return lp and lp:match("^(.*)%.WidgetTree%.[^%.]+$") or nil
end

local function segName(name, k)
    return "DM_Seg_" .. name .. "_" .. k
end

local function routeCanvas(lw, layoutPath)
    local c = find(layoutPath .. ".WidgetTree.DM_Routes_Canvas")
    if c then return c end
    local root = treeRoot(lw)
    if not valid(root) then return nil end
    -- above the rooms like the game's own lines (they go around the rooms), under the markers
    return topCanvas(lw, root, "DM_Routes", 3, EXTENT_X, EXTENT_Y)
end

-- the pieces of a bent line, made once per map (layout); true when they exist
-- measured on a screenshot: the game's line is about 3 px where ours was 7, and a little brighter
-- the game's thin line: about 0.12 of its brush height, a little lighter than plain grey
local LINE_GREY, LINE_SHARE, CAP_SHARE = 0.58, 0.12, 0.45

local function capName(name, e)
    return "DM_Cap_" .. name .. "_" .. e
end

-- the pieces of a bent line (plain bars: they stay sharp at any zoom, unlike a picture shrunk down),
-- and a dot at each end like the game's line has; true when they exist
local function ensureRoute(l, name, info, lp)
    local layoutPath = layoutOf(lp)
    if not layoutPath then return false end
    if find(layoutPath .. ".WidgetTree." .. segName(name, 1)) then return true end
    local lw = find(layoutPath)
    local canvas = lw and routeCanvas(lw, layoutPath)
    local line = findChild(treeRoot(l), "Link", 0)
    if not canvas or not valid(line) then return false end
    local brush = 12
    pcall(function()
        local t = line.Brush.ImageSize.Y
        if t and t > 0 then brush = t end
    end)
    once("brush", "game line brush height " .. tostring(brush))
    local color = { R = LINE_GREY, G = LINE_GREY, B = LINE_GREY, A = 1 }
    pcall(function()
        local c = line.ColorAndOpacity
        color = { R = LINE_GREY * c.R, G = LINE_GREY * c.G, B = LINE_GREY * c.B, A = c.A }
    end)
    local thick = math.max(1, brush * LINE_SHARE)
    routeColor[name], routeThick[name] = color, thick
    local p = GEO[name]
    for k = 1, #p / 2 - 1 do
        local x1, y1, x2, y2 = p[2 * k - 1], p[2 * k], p[2 * k + 1], p[2 * k + 2]
        local img, slot = addImage(lw, canvas, segName(name, k))
        if img and slot then
            local len = math.sqrt((x2 - x1) ^ 2 + (y2 - y1) ^ 2)
            pcall(function() img:SetColorAndOpacity(color) end)      -- the default brush is a plain white bar
            pcall(function()
                slot:SetAlignment({ X = 0.5, Y = 0.5 })
                slot:SetPosition({ X = (x1 + x2) / 2, Y = (y1 + y2) / 2 })
                slot:SetSize({ X = len + thick, Y = thick })   -- pieces overlap a little at the bends
            end)
            pcall(function() img:SetRenderTransformAngle(math.deg(math.atan(y2 - y1, x2 - x1))) end)
        end
    end
    V.made = (V.made or 0) + 1
    local tex = uiTexture(lw, "dot")
    local cap = brush * CAP_SHARE
    for _, e in ipairs({ "a", "b" }) do
        local x, y = p[1], p[2]
        if e == "b" then x, y = p[#p - 1], p[#p] end
        local img, slot = addImage(lw, canvas, capName(name, e))
        if img and slot then
            pcall(function() if tex then img:SetBrushFromTexture(tex, false) end end)
            pcall(function() img:SetColorAndOpacity(color) end)
            pcall(function()
                slot:SetAlignment({ X = 0.5, Y = 0.5 })
                slot:SetPosition({ X = x, Y = y })
                slot:SetSize({ X = cap, Y = cap })
                slot:SetZOrder(1)                                  -- over the bars
            end)
        end
    end
    lastMiniKey = nil
    return true
end

local function setRouteVisible(lp, name, info, vis)
    local layoutPath = layoutOf(lp)
    if not layoutPath or not GEO[name] then return end
    for k = 1, #GEO[name] / 2 - 1 do
        local seg = find(layoutPath .. ".WidgetTree." .. segName(name, k))
        if seg then pcall(function() seg:SetVisibility(vis) end) end
    end
    for _, e in ipairs({ "a", "b" }) do
        local c = find(layoutPath .. ".WidgetTree." .. capName(name, e))
        if c then pcall(function() c:SetVisibility(vis) end) end
    end
end

-- bring one link widget in line with the rules above; fromGame: the game has just set it up;
-- create: the bent line's pieces may be made now (not inside the game's own call)
applyLink = function(l, fromGame, create)
    local name = nameOf(l)
    local info = name and LINKS[name]
    if not info or not GEO[name] then return end
    local lp = pathOf(l)
    local layoutPath = layoutOf(lp)
    if not layoutPath then return end
    local parts = {}
    local root = nil
    for _, part in ipairs({ "BaseA", "BaseB", "Link" }) do
        local ok, w = pcall(function() return l[part] end)
        if not ok or not valid(w) then
            root = root or treeRoot(l)
            w = findChild(root, part, 0)
        end
        if valid(w) then parts[part] = w end
    end
    local hideA, hideB = zoneHidden(info.ra, info.za), zoneHidden(info.rb, info.zb)
    if FOG.on then
        hideA = hideA or V.fogHidesEnd(name, "a")
        hideB = hideB or V.fogHidesEnd(name, "b")
    end
    local on = shown(visOf(l)) and parts.Link ~= nil and shown(visOf(parts.Link)) and not (hideA or hideB)
    lineShown[name] = on
    if not (info.pts or info.za or info.zb or FOG.on) then return end     -- the game's line as it is
    local st = gameParts[lp]
    if not st then
        st = { mine = {} }
        gameParts[lp] = st
    end
    -- Visibility stays the game's (it turns its parts back on by itself): what we hide is made fully
    -- transparent instead, which the game leaves alone.
    local hide = { BaseA = hideA, BaseB = hideB }
    if info.pts then
        local drawn = find(layoutPath .. ".WidgetTree." .. segName(name, 1)) ~= nil
        if create and on and not drawn then drawn = ensureRoute(l, name, info, lp) end
        if drawn then setRouteVisible(lp, name, info, on and 3 or HIDDEN) end
        hide.Link = drawn or hideA or hideB         -- the game's straight line only while ours is missing
    else
        hide.Link = hideA or hideB
    end
    for part, w in pairs(parts) do
        if hide[part] then
            if not st.mine[part] then pcall(function() w:SetRenderOpacity(0) end) end
            st.mine[part] = true
        elseif st.mine[part] then
            pcall(function() w:SetRenderOpacity(1) end)
            st.mine[part] = nil
        end
    end
    lastMiniKey = nil
end

-- links waiting to be brought in line, done a few per frame (doing all 200 at once froze the game)
local linkQueue, linkQueued = {}, {}
-- every placed link, looked at a few at a time: is its line on or off now? (the game changes that
-- without always calling a function we hook; the sweep notices and queues the link)
local sweepList, sweepAt, sweptOn = {}, 1, {}
local function queueLink(lp)
    if lp and not linkQueued[lp] then
        linkQueued[lp] = true
        linkQueue[#linkQueue + 1] = lp
    end
end

-- On the big map, links far from the view wait (their dots and bent line are made when the view comes
-- near): less to make right after the map opens. near(lp) says whether to do one now.
local waiting = {}            -- link path -> true: out of sight, not done yet
local function processLinks(budget, near)
    local stop = os.clock() + budget
    local n = 0
    V.made = 0
    while #linkQueue > 0 and os.clock() < stop and V.made < 1 do
        local lp = table.remove(linkQueue, 1)
        linkQueued[lp] = nil
        if V.hiddenLayout and V.hiddenLayout[layoutOf(lp) or ""] then
            -- a closed menu's map: nothing to draw there
        elseif near and not near(lp) then
            waiting[lp] = true
        else
            local l = find(lp)
            if l then pcall(applyLink, l, false, true) end
            n = n + 1
        end
    end
    return n
end

local function sweepLinks(n)
    for _ = 1, n do
        if #sweepList == 0 then return end
        if sweepAt > #sweepList then sweepAt = 1 end
        local lp = sweepList[sweepAt]
        local l = nil
        if not (V.hiddenLayout and V.hiddenLayout[layoutOf(lp) or ""]) then l = find(lp) end
        if not l then
            table.remove(sweepList, sweepAt)            -- that map is gone
            sweptOn[lp] = nil
        else
            sweepAt = sweepAt + 1
            local name = nameOf(l)
            local info = name and LINKS[name]
            if info then
                local okL, line = pcall(function() return l.Link end)
                if not okL or not valid(line) then line = findChild(treeRoot(l), "Link", 0) end
                local on = shown(visOf(l)) and valid(line) and shown(visOf(line))
                    and not (zoneHidden(info.ra, info.za) or zoneHidden(info.rb, info.zb) or V.fogHidesLink(name))
                lineShown[name] = on
                if sweptOn[lp] ~= nil and sweptOn[lp] ~= on and (info.pts or info.za or info.zb or FOG.on) then
                    queueLink(lp)
                end
                sweptOn[lp] = on
            end
        end
    end
end

local lastWaitCheck = -10
local function wakeWaiting(near)
    if os.clock() - lastWaitCheck < 0.25 then return end
    lastWaitCheck = os.clock()
    for lp in pairs(waiting) do
        if near(lp) then
            waiting[lp] = nil
            queueLink(lp)
        end
    end
end

-- links of each map (layout) are placed once: from door to door and under the rooms; then queued
local LINK_NAMES = {}
for name in pairs(LINKS) do LINK_NAMES[#LINK_NAMES + 1] = name end
table.sort(LINK_NAMES)

placeLinks = function()
    local nl = 0
    -- connection lines: moved once per map so they run from door to door (the game never moves them
    -- again). A map counts as placed when one of its links already stands where it should (looked at,
    -- not remembered: a map can be rebuilt under the same name). Bent lines are then done a few per frame.
    for _, layoutPath in ipairs(paths.layouts) do
        local sample, sinfo
        for _, name in ipairs(LINK_NAMES) do
            sample = find(layoutPath .. ".WidgetTree." .. name)
            if sample then sinfo = LINKS[name]; break end
        end
        local placed = true
        if sample then
            local okP, ax, ay = pcall(function()
                local o = sample.Slot.LayoutData.Offsets           -- point anchors: Left / Top = position
                return o.Left, o.Top
            end)
            placed = okP and ax ~= nil and ay ~= nil
                and math.abs(ax - sinfo.x) < 0.5 and math.abs(ay - sinfo.y) < 0.5
        end
        if not placed then
            for _, name in ipairs(LINK_NAMES) do
                local lp = layoutPath .. ".WidgetTree." .. name
                local l = find(lp)
                if l then
                    local info = LINKS[name]
                    local ok = pcall(function()
                        local slot = l.Slot
                        local h = slot.LayoutData.Offsets.Bottom
                        if h == nil or h <= 0 then h = 3 end
                        slot:SetPosition({ X = info.x, Y = info.y })
                        slot:SetSize({ X = info.len, Y = h })
                        l:SetRenderTransformAngle(info.angle)
                    end)
                    if ok then nl = nl + 1 end
                    sweepList[#sweepList + 1] = lp
                    if info.pts or info.za or info.zb or V.fogHidesLink(name) then queueLink(lp) end
                end
            end
        end
    end
    return nl
end

applyLinkSecrets = function(l, fromGame)
    local name = nameOf(l)
    local info = LINKS[name]
    if not info then return end
    if info.pts or info.za or info.zb or V.fogHidesLink(name) then
        queueLink(pathOf(l))
    elseif FOG.on then
        local lp = pathOf(l)                       -- parts hidden by fog before: shown again
        local st = lp and gameParts[lp]
        if st and next(st.mine) then queueLink(lp) end
    end
end

-- fog: what has been seen in `row` changed, so the lines ending there may show now
function V.fogLinks(row)
    for name, info in pairs(LINKS) do
        if info.ra == row or info.rb == row then
            for _, layoutPath in ipairs(paths.layouts) do
                local lp = layoutPath .. ".WidgetTree." .. name
                if find(lp) then queueLink(lp) end
            end
        end
    end
end

-- a zone of `row` was revealed: the links ending in it get their dot and line back
restoreLinks = function(row)
    for name, info in pairs(LINKS) do
        if (info.ra == row and info.za) or (info.rb == row and info.zb) then
            for _, layoutPath in ipairs(paths.layouts) do
                local lp = layoutPath .. ".WidgetTree." .. name
                if find(lp) then queueLink(lp) end
            end
        end
    end
end

-- highlight of the line under the ghost (big map only)
local HL_COLOR = { R = 1.0, G = 0.84, B = 0.32, A = 1.0 }
V.HL_THICK, V.HL_DOT = 1.9, 1.6
local hl = { layout = nil, name = nil, saved = nil }

local function setHighlight(layoutPath, name, on)
    local info = LINKS[name]
    local l = info and find(layoutPath .. ".WidgetTree." .. name)
    if not l then return end
    local root = treeRoot(l)
    local dot = on and V.HL_DOT or 1.0
    for _, part in ipairs({ "BaseA", "BaseB" }) do              -- the game's marks, if any
        local b = findChild(root, part, 0)
        if valid(b) then pcall(function() b:SetRenderScale({ X = dot, Y = dot }) end) end
    end
    if find(layoutPath .. ".WidgetTree." .. segName(name, 1)) then
        for _, e in ipairs({ "a", "b" }) do
            local c = find(layoutPath .. ".WidgetTree." .. capName(name, e))
            if c then
                pcall(function() c:SetColorAndOpacity(on and HL_COLOR or (routeColor[name] or { R = 1, G = 1, B = 1, A = 1 })) end)
                pcall(function() c:SetRenderScale({ X = dot, Y = dot }) end)
            end
        end
        for k = 1, #GEO[name] / 2 - 1 do
            local seg = find(layoutPath .. ".WidgetTree." .. segName(name, k))
            if seg then
                pcall(function() seg:SetColorAndOpacity(on and HL_COLOR or (routeColor[name] or { R = 1, G = 1, B = 1, A = 1 })) end)
                pcall(function() seg:SetRenderScale({ X = 1, Y = on and V.HL_THICK or 1 }) end)
                pcall(function() seg.Slot:SetZOrder(on and 5 or 0) end)      -- above the other lines
            end
        end
    else
        local line = findChild(root, "Link", 0)
        if valid(line) then
            pcall(function()
                if on then
                    local c = line.ColorAndOpacity
                    hl.saved = { R = c.R, G = c.G, B = c.B, A = c.A }
                    line:SetColorAndOpacity(HL_COLOR)
                elseif hl.saved then
                    line:SetColorAndOpacity(hl.saved)
                end
            end)
            pcall(function() line:SetRenderScale({ X = 1, Y = on and V.HL_THICK or 1 }) end)
        end
    end
end

-- the shown line nearest to map point (x, y), within tol map units
local function lineNear(x, y, tol)
    local best, bd = nil, tol * tol
    for name, g in pairs(GEO) do
        if lineShown[name] then
            for k = 1, #g - 3, 2 do
                local x1, y1, x2, y2 = g[k], g[k + 1], g[k + 2], g[k + 3]
                if x >= math.min(x1, x2) - tol and x <= math.max(x1, x2) + tol
                    and y >= math.min(y1, y2) - tol and y <= math.max(y1, y2) + tol then
                    local dx, dy = x2 - x1, y2 - y1
                    local l2 = dx * dx + dy * dy
                    local t = l2 > 0 and math.max(0, math.min(1, ((x - x1) * dx + (y - y1) * dy) / l2)) or 0
                    local px, py = x1 + t * dx - x, y1 + t * dy - y
                    local d = px * px + py * py
                    if d < bd then best, bd = name, d end
                end
            end
        end
    end
    return best
end

local synced = {}             -- layout path -> markersVersion drawn there

local function syncMarkers()
    local anyId = next(markers)
    for _, lp in ipairs(paths.layouts) do
        -- a map opened again may get the same name as the old one: check a marker is really there
        local missing = anyId ~= nil and find(lp .. ".WidgetTree.DM_Marker_" .. anyId) == nil
        if synced[lp] ~= V.markersVersion or missing then
            local lw = find(lp)
            local root = lw and treeRoot(lw)
            local layer = valid(root) and topCanvas(lw, root, "DM_Markers", 12, EXTENT_X, EXTENT_Y) or nil
            if layer then
                local tex = uiTexture(lw, "marker")
                for id in pairs(V.goneMarkers) do
                    local w = find(lp .. ".WidgetTree.DM_Marker_" .. id)
                    if w then pcall(function() w:RemoveFromParent() end) end
                end
                for id, m in pairs(markers) do
                    local name = "DM_Marker_" .. id
                    local img, slot = find(lp .. ".WidgetTree." .. name), nil
                    if img then
                        slot = img.Slot
                    else
                        img, slot = addImage(lw, layer, name)
                    end
                    if img and slot and tex then
                        pcall(function()
                            img:SetBrushFromTexture(tex, false)
                            img:SetColorAndOpacity(MARKER_COLORS[m.c] or MARKER_COLORS[1])
                            slot:SetAnchors({ Minimum = { X = 0, Y = 0 }, Maximum = { X = 0, Y = 0 } })
                            slot:SetAlignment({ X = 0.5, Y = 1.0 })
                            slot:SetSize({ X = V.MARKER_SIZE, Y = V.MARKER_SIZE })
                            slot:SetPosition({ X = m.x, Y = m.y })
                        end)
                    end
                end
                synced[lp] = V.markersVersion
                lastMiniKey = nil     -- the minimap only redraws on request
            end
        end
    end
end

local function markersChanged()
    V.markersVersion = V.markersVersion + 1
    saveMarkers()
end

-- map point in the centre of the view of a big-map scroll widget, and the map's zoom there
local function viewCentre(sc)
    local map = findChild(treeRoot(sc), "WBP_Map", 0)
    if not valid(map) then return nil end
    local ok, x, y, zoom = pcall(function()
        local t = map.RenderTransform
        local s = t.Scale.X
        if s == nil or s <= 0 then s = 1 end
        local w, h = EXTENT_X, EXTENT_Y
        local okD, ds = pcall(function() return map:GetDesiredSize() end)
        if okD and ds ~= nil and ds.X ~= nil and ds.X > 0 then w, h = ds.X, ds.Y end
        return w / 2 - t.Translation.X / s, h / 2 - t.Translation.Y / s, s
    end)
    if ok then return x, y, zoom end
    return nil
end

-- the marker whose tip is near (x, y), if any
local function markerAt(x, y)
    local best, bd = nil, V.REMOVE_RADIUS * V.REMOVE_RADIUS
    for id, m in pairs(markers) do
        local dx, dy = m.x - x, m.y - y
        local d = dx * dx + dy * dy
        if d <= bd then best, bd = id, d end
    end
    return best
end

local function placeOrRemove(sc)
    local x, y = viewCentre(sc)
    if not x then return end
    local best = markerAt(x, y)
    if best then
        markers[best] = nil
        V.goneMarkers[best] = true
        log(string.format("marker %d removed", best))
    else
        local id = V.nextMarkerId
        V.nextMarkerId = V.nextMarkerId + 1
        markers[id] = { x = x, y = y, c = markerColor }
        V.goneMarkers[id] = nil
        log(string.format("marker %d placed at (%.0f, %.0f), colour %d", id, x, y, markerColor))
    end
    markersChanged()
end

-- respites: where their icons are on the map, and their names (the room's name, as fast travel shows it)
local REST_RADIUS = 22        -- map units: the ghost's tip this close to a respite icon shows its name
V.REST_NAMES = {}         -- English fallback, used only if the game's text can't be read
pcall(function()
    local t = dofile(UI_DIR .. "restnames.lua")
    if type(t) == "table" then V.REST_NAMES = t end
end)
local RESTS = nil
local function rests()
    if RESTS then return RESTS end
    RESTS = {}
    for row, info in pairs(ROOMS) do
        if info.rest and info.x then
            local nx, ny = roomPoint(info, info.rest.y, info.rest.z)
            RESTS[#RESTS + 1] = { row = row, x = info.x + nx, y = info.y + ny }
        end
    end
    return RESTS
end

-- shapes of the rooms with a respite (rooms/restshapes.lua, tools/rest_shapes.py): the name shows while
-- the ghost is anywhere over such a room, not only over its small icon
local okShapes, REST_SHAPES = pcall(dofile, ROOM_DIR .. "restshapes.lua")
if not okShapes or type(REST_SHAPES) ~= "table" then REST_SHAPES = {} end

local function overRoomShape(row, x, y)
    local info, shape = ROOMS[row], REST_SHAPES[row]
    if not info or not shape or not info.x then return false end
    local lx, ly = x - info.x, y - info.y
    if lx < 0 or ly < 0 or lx > info.mw or ly > info.mh then return false end
    local line = shape.rows[math.floor(ly / shape.cell) + 1]
    local c = math.floor(lx / shape.cell) + 1
    return line ~= nil and line:sub(c, c) == "#"
end

local function restNear(x, y)
    local best, bd = nil, REST_RADIUS * REST_RADIUS
    local inside, id = nil, nil
    for _, r in ipairs(rests()) do
        local dx, dy = r.x - x, r.y - y
        local d = dx * dx + dy * dy
        if d <= bd then best, bd = r.row, d end
        if overRoomShape(r.row, x, y) and (id == nil or d < id) then inside, id = r.row, d end
    end
    return best or inside
end

-- does the map show this room's respite icon (room found and the game shows the icon)?
local function restShown(row)
    for _, lp in ipairs(paths.layouts) do
        local w = find(lp .. ".WidgetTree." .. row)
        if w then
            local ok, vis = pcall(function()
                local icon = findChild(treeRoot(w), "RestPointIcon", 0)
                return w:IsVisible() and valid(icon) and icon:IsVisible()
            end)
            if ok and vis then return V.fogRestSeen(row) end
        end
    end
    return false
end

local restNameCache = {}
local function restName(row)
    local n = restNameCache[row]
    if n then return n end
    pcall(function()
        local lib = StaticFindObject("/Script/Engine.Default__KismetTextLibrary")
        local t = lib:TextFromStringTable(FName("/Game/_Zenith/Core/StringTables/ST_GameMap.ST_GameMap"), row)
        local str = t:ToString()
        if type(str) == "string" and str ~= "" and not str:find("MISSING", 1, true) then n = str end
    end)
    if not n then
        once("restname-" .. row, "no game text for " .. row .. ", using the built-in name")
        n = V.REST_NAMES[row] or row
    end
    restNameCache[row] = n
    return n
end

-- The map legend gets one row (marker icon + "Custom Markers"); the buttons go to the footer at the
-- bottom, next to the game's own (Scroll / Zoom / Toggle Legend / Close).
local LEGEND_KEY = "DM_LegendMarkers"
V.LEGEND_TEXT = "Custom Markers"
V.legendColor = {}        -- legend path -> marker colour its icon shows

local function legendRow(lg, vbox, key, templ, text)
    local row = newWidget("HorizontalBox", lg, key)
    local icon = newWidget("Image", lg, key .. "_Icon")
    local gap = newWidget("Spacer", lg, key .. "_Gap")
    local tb = newWidget("TextBlock", lg, key .. "_Text")
    if not (row and icon and gap and tb) then return end
    styleText(tb, templ)                         -- style first: it is read when the text is built
    setText(tb, text)
    local tex = uiTexture(lg, "marker")
    pcall(function() if tex then icon:SetBrushFromTexture(tex, false) end end)
    pcall(function() icon:SetBrushSize({ X = 32, Y = 32 }) end)
    pcall(function() gap:SetSize({ X = 50, Y = 1 }) end)
    pcall(function()
        local s1 = row:AddChildToHorizontalBox(icon)
        s1:SetHorizontalAlignment(2)             -- centre, like the game's legend icons
        s1:SetVerticalAlignment(2)
    end)
    pcall(function() row:AddChildToHorizontalBox(gap) end)
    pcall(function()
        local s3 = row:AddChildToHorizontalBox(tb)
        s3:SetVerticalAlignment(2)
    end)
    pcall(function() vbox:AddChildToVerticalBox(row) end)
end

-- live widgets of a class, remembered by path; looked up again right away when asked (`fresh`) or
-- when none of the remembered ones is alive (at most 10 times a second)
local scanned = {}
local function livePaths(cls, fresh)
    local known = scanned[cls] or { at = -10, paths = {} }
    local alive = {}
    for _, p in ipairs(known.paths) do if find(p) then alive[#alive + 1] = p end end
    if (fresh or #alive == 0) and os.clock() - known.at > 0.1 then
        alive = {}
        for _, o in ipairs(liveOf(cls)) do
            local p = pathOf(o)
            if p then alive[#alive + 1] = p end
        end
        known.at = os.clock()
    end
    known.paths = alive
    scanned[cls] = known
    return alive
end

local function updateLegends(fresh)
    for _, lgp in ipairs(livePaths("WBP_Map_Legend_C", fresh)) do
        local lg = find(lgp)
        if lg then
            if not find(lgp .. ".WidgetTree." .. LEGEND_KEY .. "_Icon") then
                local vbox = findChild(treeRoot(lg), "VerticalBox_81", 0)
                local templ = findChild(treeRoot(lg), "TextBlock_1", 0)
                if valid(vbox) then
                    legendRow(lg, vbox, LEGEND_KEY, templ, V.LEGEND_TEXT)
                    V.legendColor[lgp] = nil
                    log("legend row added")
                else
                    once("novbox", "legend list not found")
                end
            end
            if V.legendColor[lgp] ~= markerColor then
                local icon = find(lgp .. ".WidgetTree." .. LEGEND_KEY .. "_Icon")
                if icon then pcall(function() icon:SetColorAndOpacity(MARKER_COLORS[markerColor]) end) end
                V.legendColor[lgp] = markerColor
            end
        end
    end
end

-- Footer entries: copies of the game's "Zoom" entry (WBP_MainMenu_FooterEntry) with our button and
-- text. The button icon comes from the game's own tables (INPUT.<key>), so it looks like the others;
-- the key is switched between gamepad and keyboard as the game switches its icons.
local FE_FORMAT = "Format_5_74776F1E4FEB606E0B48E294F8804E92"
V.FE_ELEMENTS = "FormatElement_6_5E4BEEDD42F4AE8EC87A7999B0646969"
V.FOOTER_ENTRIES = {
    { text = "{0} Place Marker",  pad = "INPUT.Gamepad_RightTrigger", kb = "INPUT.M" },
    { text = "{0} Marker Colour", pad = "INPUT.Gamepad_LeftTrigger",  kb = "INPUT.N" },
}
V.lastPadKey = false      -- last key the map saw came from a gamepad
V.viewportPath = nil

-- Which icons does the game show now? The footer icons follow the game's input style (EInputStyle:
-- KEYBOARD, PS4, XBOXONE, ...), which can differ from "a gamepad is in use".
local function inputStyleName()
    local lib = StaticFindObject("/Script/Zenith.Default__InputBPFLibrary")
    local pc = find(paths.pc)
    local v = nil
    for _, try in ipairs({
        function() return lib:GetInputStyle(pc) end,
        function() return lib:GetInputStyle() end,
        function() return pc:GetInputStyle() end,
    }) do
        local ok, r = pcall(try)
        if ok and r ~= nil then v = r break end
    end
    if v == nil then return nil end
    local ok, nm = pcall(function()
        return StaticFindObject("/Script/Zenith.EInputStyle"):GetNameByValue(tonumber(v)):ToString()
    end)
    if ok and type(nm) == "string" and nm ~= "" then return nm end
    once("style-num", "input style value " .. tostring(v) .. " (name not readable: " .. tostring(nm) .. ")")
    return nil
end

local function usingGamepad()
    local style = inputStyleName()
    if style then
        once("style-" .. style, "input icon style: " .. style)
        return not style:find("KEYBOARD", 1, true)
    end
    local ok, r = pcall(function()
        local vp = V.viewportPath and find(V.viewportPath)
        if not vp then
            local eng = FindFirstOf("GameEngine")
            vp = eng.GameViewport
            V.viewportPath = pathOf(vp)
        end
        return vp:IsUsingGamepad()
    end)
    if ok and type(r) == "boolean" then
        once("padsrc", "input device comes from the game (IsUsingGamepad)")
        return r
    end
    once("padsrc2", "input device comes from key presses: " .. tostring(r))
    return V.lastPadKey
end

local function entryInput(e)
    local ok, v = pcall(function() return e.RichTextData[V.FE_ELEMENTS][1].CustomInput:ToString() end)
    return ok and v or nil
end

local function ourEntry(input)
    for k, fe in ipairs(V.FOOTER_ENTRIES) do
        if input == fe.pad or input == fe.kb then return k end
    end
    return nil
end

local function setEntry(e, fe, pad)
    local ok, err = pcall(function()
        e.RichTextData[FE_FORMAT] = FText(fe.text)
        e.RichTextData[V.FE_ELEMENTS][1].CustomInput = pad and fe.pad or fe.kb
    end)
    if not ok then once("fe-set", "footer entry not set: " .. tostring(err)) return false end
    pcall(function() e:SetupAndRefresh() end)
    return true
end

local footerDevice = {}       -- footer path -> device its entries show (true = gamepad)
V.footerFailed = {}       -- footer path -> true when entries could not be made (don't retry)

local function updateFooters(fresh)
    local pad = usingGamepad()
    for _, fp in ipairs(livePaths("WBP_MainMenu_Footer_C", fresh)) do
        local footer = find(fp)
        local box = footer and findChild(treeRoot(footer), "FooterEntryContainer", 0)
        if valid(box) then
            -- the map's footer is the one with the game's Zoom entry
            local zoom, zoomAt, have, n = nil, nil, {}, 0
            pcall(function() n = box:GetChildrenCount() end)
            for i = 0, n - 1 do
                local okC, e = pcall(function() return box:GetChildAt(i) end)
                if okC and valid(e) then
                    local input = entryInput(e)
                    local k = ourEntry(input)
                    if k then
                        have[k] = e
                    elseif input == "INPUT.MapZoom" then
                        zoom, zoomAt = e, i
                    end
                end
            end
            if zoom and not V.footerFailed[fp] then
                local added = false
                -- each new entry goes where Zoom is; added last to first, they read left to right
                -- as Place Marker | Marker Colour (seen in the game)
                for k = #V.FOOTER_ENTRIES, 1, -1 do
                    if not have[k] then
                        local okE, e = pcall(function()
                            local lib = StaticFindObject("/Script/UMG.Default__WidgetBlueprintLibrary")
                            return lib:Create(footer, zoom:GetClass(), find(paths.pc))
                        end)
                        if okE and valid(e) then
                            pcall(function() e.RichTextData = zoom.RichTextData end)
                            if setEntry(e, V.FOOTER_ENTRIES[k], pad) then
                                local okI = pcall(function() box:InsertChildAt(zoomAt, e) end)
                                if not okI then pcall(function() box:AddChild(e) end) end
                                pcall(function()      -- same spacing as the game's entries
                                    local zs, es = zoom.Slot, e.Slot
                                    es:SetPadding({ Left = zs.Padding.Left, Top = zs.Padding.Top,
                                        Right = zs.Padding.Right, Bottom = zs.Padding.Bottom })
                                    es:SetHorizontalAlignment(zs.HorizontalAlignment)
                                    es:SetVerticalAlignment(zs.VerticalAlignment)
                                end)
                                pcall(function() e:SetupAndRefresh() end)
                                have[k] = e
                                added = true
                            else
                                V.footerFailed[fp] = true
                            end
                        else
                            once("fe-create", "footer entry not created: " .. tostring(e))
                            V.footerFailed[fp] = true
                        end
                    end
                end
                if added then
                    footerDevice[fp] = pad
                    log("footer entries added")
                elseif footerDevice[fp] ~= pad then
                    for k, e in pairs(have) do setEntry(e, V.FOOTER_ENTRIES[k], pad) end
                    footerDevice[fp] = pad
                end
            end
        end
    end
end

local lastBigTick, lastBigScroll, lastUiUpdate = -10, nil, -10

-- keys: polled through the player controller, plus OnKeyDown of the map as a second source
local keyWas = {}
V.keyHit = {}             -- key name -> true when OnKeyDown saw it
V.lastAction = { place = -10, color = -10 }

local function pressed(pc, names, action)
    local hit = false
    for _, k in ipairs(names) do
        local okK, down = pcall(function() return pc:IsInputKeyDown({ KeyName = FName(k) }) end)
        down = okK and down == true
        if down and not keyWas[k] then hit = true end
        keyWas[k] = down
        if V.keyHit[k] then hit = true; V.keyHit[k] = nil end
    end
    if hit and os.clock() - V.lastAction[action] > 0.25 then
        V.lastAction[action] = os.clock()
        return true
    end
    return false
end

-- called every frame while a big map is on screen (hook on its Tick)
local function onBigMapTick(sc)
    if not valid(sc) then return end
    -- in a layer above the map: the ghost of the next marker in the middle of the view (same size as
    -- the markers, its tip on the centre) and, over a respite, the respite's name above the ghost
    local sp = pathOf(sc)
    if sp then
        local g = find(sp .. ".WidgetTree.DM_Ghost")
        local label = find(sp .. ".WidgetTree.DM_RestName")
        if not g or not label then
            local canvas = findChild(treeRoot(sc), "CanvasPanel_0", 0) or treeRoot(sc)
            local top = valid(canvas) and topCanvas(sc, canvas, "DM_Top", 32) or nil
            if top and not g then
                local slot
                g, slot = addImage(sc, top, "DM_Ghost")
                if g and slot then
                    local tex = uiTexture(sc, "marker")
                    pcall(function()
                        if tex then g:SetBrushFromTexture(tex, false) end
                        slot:SetAnchors({ Minimum = { X = 0.5, Y = 0.5 }, Maximum = { X = 0.5, Y = 0.5 } })
                        slot:SetAlignment({ X = 0.5, Y = 1.0 })
                        slot:SetPosition({ X = 0, Y = 0 })
                    end)
                    log("marker ghost added")
                end
            end
            if top and not label then
                label = newWidget("TextBlock", sc, "DM_RestName")
                if label then
                    local templ = nil
                    for _, lgp in ipairs(livePaths("WBP_Map_Legend_C")) do
                        templ = templ or find(lgp .. ".WidgetTree.TextBlock_1")
                    end
                    styleText(label, templ, 24, { R = 0.96, G = 0.94, B = 0.88, A = 1.0 })
                    pcall(function() label:SetShadowOffset({ X = 2, Y = 2 }) end)
                    pcall(function() label:SetShadowColorAndOpacity({ R = 0, G = 0, B = 0, A = 0.9 }) end)
                    pcall(function()
                        local ls = top:AddChildToCanvas(label)
                        ls:SetAnchors({ Minimum = { X = 0.5, Y = 0.5 }, Maximum = { X = 0.5, Y = 0.5 } })
                        ls:SetAlignment({ X = 0.5, Y = 1.0 })
                        ls:SetAutoSize(true)
                    end)
                    pcall(function() label:SetVisibility(2) end)     -- Hidden until over a respite
                    log("respite label added" .. (templ and "" or " (font without a template)"))
                end
            end
            V.ghostState[sp] = nil
        end
        local x, y, zoom
        local over, rest = nil, nil
        if g or label then
            x, y, zoom = viewCentre(sc)
            over = x and markerAt(x, y)
            rest = x and restNear(x, y)
            if rest and not restShown(rest) then rest = nil end
            -- touch the widgets only when something changed (this runs every frame)
            local state = tostring(over ~= nil) .. markerColor .. string.format("%.3f", zoom or 0) .. tostring(rest)
            if V.ghostState[sp] == state then g, label = nil, nil end
            V.ghostState[sp] = state
        end
        local size = V.MARKER_SIZE * (zoom or 1)
        if g then
            pcall(function()
                g:SetVisibility(over and 2 or 3)          -- Hidden over a marker, else HitTestInvisible
                local c = MARKER_COLORS[markerColor]
                g:SetColorAndOpacity({ R = c.R, G = c.G, B = c.B, A = V.GHOST_OPACITY })
                g.Slot:SetSize({ X = size, Y = size })
            end)
        end
        if label then
            if rest then
                setText(label, restName(rest))
                pcall(function() label.Slot:SetPosition({ X = 0, Y = -(size + 6) }) end)
                pcall(function() label:SetVisibility(3) end)
            else
                pcall(function() label:SetVisibility(2) end)
            end
        end
    end
    -- links of this map near the view first; the minimap's (and others') are not held back
    do
        local vx, vy, vz = viewCentre(sc)
        local near = nil
        if vx and sp then
            local r = 1400 / (vz or 1)
            local prefix = sp .. "."
            near = function(lp)
                if lp:sub(1, #prefix) ~= prefix then return true end
                local g = GEO[lp:match("([^%.]+)$")]
                if not g then return true end
                for k = 1, #g - 1, 2 do
                    if math.abs(g[k] - vx) < r and math.abs(g[k + 1] - vy) < r * 0.6 then return true end
                end
                return false
            end
            wakeWaiting(near)
        end
        processLinks(0.002, near)
    end
    -- the connection line under the ghost lights up (helps where several lines meet)
    if sp then
        local bl = nil
        for _, lp in ipairs(livePaths("MapLayout_Widget_C")) do
            if lp:sub(1, #sp + 1) == sp .. "." then bl = lp end
        end
        local want = nil
        if bl then
            local cx, cy, cz = viewCentre(sc)
            if cx then want = lineNear(cx, cy, math.max(4, 14 / (cz or 1))) end
        end
        if hl.layout ~= bl or hl.name ~= want then
            if hl.name and hl.layout and find(hl.layout) then pcall(setHighlight, hl.layout, hl.name, false) end
            hl.layout, hl.name, hl.saved = bl, want, nil
            if want and bl then pcall(setHighlight, bl, want, true) end
        end
    end
    -- the map just opened (or is a new one): find its legend and footer right away, no flicker
    local fresh = os.clock() - lastBigTick > 0.3 or lastBigScroll ~= sp
    lastBigTick, lastBigScroll = os.clock(), sp
    if fresh or os.clock() - lastUiUpdate > 0.2 then
        lastUiUpdate = os.clock()
        pcall(updateFooters, fresh)
        pcall(updateLegends, fresh)
    end
    local pc = find(paths.pc)
    if not pc then return end
    if pressed(pc, V.KEYS_COLOR, "color") then
        markerColor = markerColor % #MARKER_COLORS + 1
        saveMarkers()
    end
    if pressed(pc, V.KEYS_PLACE, "place") then
        if os.clock() - V.lastDiscover > 1 then discover() end
        placeOrRemove(sc)
        syncMarkers()
    end
end

local function onBigMapKey(sc, keyEvent)
    local ok, name = pcall(function()
        local lib = StaticFindObject("/Script/Engine.Default__KismetInputLibrary")
        return lib:GetKey(keyEvent).KeyName:ToString()
    end)
    if ok and type(name) == "string" then
        once("keyname", "map OnKeyDown sees keys (e.g. " .. name .. ")")
        V.keyHit[name] = true
        V.lastPadKey = name:find("^Gamepad") ~= nil
    else
        once("keyname-fail", "map OnKeyDown: key name not readable: " .. tostring(name))
    end
end

local applyToWidget  -- defined further down; the tick needs it when a hidden zone gets revealed
local texWanted = {}  -- rooms whose picture is still to be read (see loadWanted, further down)
local loadWanted

-- zone k of room `row` is now known: remember it and redraw that room wherever it is shown
local pendingRooms = {}   -- rooms whose picture must change (zone revealed)

local function revealZone(row, k, why)
    if revealed[row] and revealed[row][k] then return end
    revealed[row] = revealed[row] or {}
    revealed[row][k] = true
    saveRevealed(row, k)
    log("revealed " .. row .. " zone " .. k .. " (" .. why .. ")")
    -- the picture is swapped by the tick, outside level loading (ForceDisappear runs while a room loads)
    pendingRooms[row] = true
end

local function refreshPending()
    for row in pairs(pendingRooms) do
        pcall(restoreLinks, row)
        for _, lp in ipairs(paths.layouts) do
            local w = find(lp .. ".WidgetTree." .. row)
            if w then pcall(applyToWidget, w) end
        end
        lastMiniKey = nil
    end
    pendingRooms = {}
end

-- fake wall actor name -> zone, per room (from rooms.lua)
local wallZone = {}
for row, info in pairs(ROOMS) do
    if info.zones then
        for k, z in ipairs(info.zones) do
            for _, wname in ipairs(z.walls or {}) do
                wallZone[row] = wallZone[row] or {}
                wallZone[row][wname] = k
            end
        end
    end
end

-- The game hides a fake wall (Disappear when you find the secret, ForceDisappear when you enter a room
-- whose secret you found before - that is kept in the save). Reveal the zone of that wall.
local function onFakeWallGone(actor, why)
    local okN, name = pcall(function() return actor:GetFName():ToString() end)
    local okF, full = pcall(function() return actor:GetFullName() end)
    if not okN or not okF or type(full) ~= "string" then return end
    local folder = full:match("/AreaMaps/[^/]+/([^/%.]+)/")
    local row = folder and ("map_" .. folder:lower()) or currentRow
    local k = row and wallZone[row] and wallZone[row][name]
    if k then
        revealZone(row, k, why)
    else
        once("wall-" .. tostring(row) .. name, "fake wall " .. name .. " in " .. tostring(row) .. " has no zone")
    end
end

-- ===================== explored parts (fog.lua) =====================
-- What is on screen counts as explored: a box of about one screen around the view's centre, which is
-- the camera's when it is near the player (the camera stops at a room's edges), else the player.
-- Right after a room change the player may already stand in the new room while the map still names the
-- old one: a jump of the player, or a place outside the room's box, pauses this until the map catches up.
function V.fogExplore(info, py, pz)
    local last = V.fogLast
    V.fogLast = { py, pz, currentRow }
    if last then
        if last[3] ~= currentRow then
            V.fogHold = 0
        elseif math.abs(py - last[1]) > 1500 or math.abs(pz - last[2]) > 1500 then
            V.fogHold = os.clock() + 3
        end
    end
    if os.clock() < (V.fogHold or 0) then return end
    local m = 300
    if py < info.ly0 - m or py > info.ly1 + m or pz < info.lz0 - m or pz > info.lz1 + m then return end
    local vy, vz = py, pz
    local pc = find(paths.pc)
    if pc then
        local ok, loc = pcall(function() return pc.PlayerCameraManager:GetCameraLocation() end)
        if ok and loc ~= nil and type(loc.Y) == "number" and type(loc.Z) == "number"
            and math.abs(loc.Y - py) < 2500 and math.abs(loc.Z - pz) < 1500 then
            vy, vz = loc.Y, loc.Z
            once("fog-camera", "fog: the view follows the camera")
        end
    end
    local nx, ny = roomPoint(info, vy, vz)
    local sx, sy = info.w / info.mw, info.h / info.mh               -- picture pixels per map unit
    local wy = (info.omw or info.mw) / (info.ly1 - info.ly0)        -- map units per world unit
    local wz = (info.omh or info.mh) / (info.lz1 - info.lz0)
    FOG.explore(currentRow, info.w, info.h, nx * sx, ny * sy, FOG.HALF_W * wy * sx, FOG.HALF_H * wz * sy)
end

-- First start with fog on (no explored.txt yet): the rooms the game shows now were found before, and
-- stay drawn whole. Waits until the map has been quiet for a moment, so it shows every found room.
function V.fogMigrate()
    if os.clock() - V.lastHook < 1.5 or #paths.layouts == 0 then return end
    local rows = {}
    for row in pairs(ROOMS) do
        for _, lp in ipairs(paths.layouts) do
            local w = find(lp .. ".WidgetTree." .. row)
            if w then
                local ok, vis = pcall(function() return w:IsVisible() end)
                if ok and vis then
                    rows[#rows + 1] = row
                    break
                end
            end
        end
    end
    if #rows == 0 then return end
    FOG.migrate(rows)
    for row in pairs(ROOMS) do FOG.changed[row] = true end      -- (until now every room was drawn whole)
end

-- build the next fog picture a little at a time; rooms whose picture changed are shown again
function V.fogStep()
    local ok, err = pcall(FOG.step, 0.003, V.fogSource, currentRow)
    if not ok then
        log("fog: " .. tostring(err) .. " (fog off)")
        FOG.on = false
    end
    if next(FOG.changed) then
        for row in pairs(FOG.changed) do
            for _, lp in ipairs(paths.layouts) do
                local w = find(lp .. ".WidgetTree." .. row)
                if w then pcall(applyToWidget, w) end
            end
            pcall(V.fogLinks, row)
        end
        FOG.changed = {}
        lastMiniKey = nil
    end
end

-- Which save is played: the game's SaveSubsystem knows the slot's number. Explored parts are kept per slot;
-- if the number cannot be read, all saves share explored.txt (as in 1.1).
function V.fogSlot()
    if #paths.layouts == 0 then return end
    local slot = nil
    for _, o in ipairs(FindAllOf("SaveSubsystem") or {}) do
        if valid(o) and not (pathOf(o) or "Default__"):find("Default__", 1, true) then
            local ok, n = pcall(function() return o.SaveSlotIndex end)
            n = ok and math.tointeger(tonumber(n)) or nil
            if n and n >= 0 and n < 100 then slot = n end
        end
    end
    once("fog-slot-" .. tostring(slot), "fog: save slot " .. (slot and tostring(slot) or "not known, explored.txt is used for all saves"))
    if FOG.useSlot(slot) then
        currentRow = nil                                                    -- (the old save's room)
        for row in pairs(ROOMS) do FOG.changed[row] = true end
    end
end

-- The game draws the player's icon under the room's picture. That was fine while pictures were see-through;
-- now it goes on top: its container becomes the last child of the room's Overlay_0.
function V.raiseIcon(w)
    V.hideFrame(treeRoot(w))
    local ov = findChild(treeRoot(w), "Overlay_0", 0)
    local c = findChild(treeRoot(w), "Overlay_CurrentMapContainer", 0)
    if not valid(ov) or not valid(c) then once("raise-none", "player icon: its overlay was not found") return end
    local n = ov:GetChildrenCount()
    if ov:GetChildAt(n - 1):GetFullName() == c:GetFullName() then return end
    local s = ov:AddChildToOverlay(c)                                       -- (takes it out of its old place)
    s:SetHorizontalAlignment(0)                                             -- fill, as it was
    s:SetVerticalAlignment(0)
    once("raise", "player icon: drawn over the room's picture")
end

local function tick()
    if os.clock() - V.lastHook < V.QUIET then return end      -- the game is (re)building a map right now
    if os.clock() < busyUntil then return end              -- a level is loading
    V.mark("start")
    if os.clock() - V.lastDiscover > 1 then
        discover()
        if FOG.on then
            local okS, errS = pcall(V.fogSlot)
            if not okS then once("fog-slot", "fog: save slot: " .. tostring(errS)) end
        end
        V.mark("find maps")
    end
    if next(pendingRooms) then refreshPending(); V.mark("secret rooms") end
    if next(texWanted) then loadWanted(0.003); V.mark("pictures") end
    if FOG.on then V.fogStep(); V.mark("fog") end
    -- while the big map is open its own frames do the queue (with the view first)
    if #linkQueue > 0 and os.clock() - lastBigTick > 0.5 then
        processLinks(0.002)
        V.mark("lines " .. #linkQueue .. " left")
    end
    sweepLinks(8)
    V.mark("line check")
    pcall(syncMarkers)
    V.mark("markers")
    if currentRow == nil then return end
    local info = ROOMS[currentRow]
    if info == nil or info.ly0 == nil then return end
    local py, pz = playerLocation()
    if py == nil then return end
    V.lastPlayer = { py, pz }

    -- standing in a hidden zone reveals it (picture of the room changes everywhere it is shown)
    if info.zones then
        for k, z in ipairs(info.zones) do
            if not (revealed[currentRow] and revealed[currentRow][k])
                and py >= z.y0 and py <= z.y1 and pz >= z.z0 and pz <= z.z1 then
                revealZone(currentRow, k, "been there")
            end
        end
    end

    -- what is on screen counts as explored (after the first start's look at the rooms found before)
    if FOG.on then
        if FOG.needMigrate then
            pcall(V.fogMigrate)
        else
            local okE, errE = pcall(V.fogExplore, info, py, pz)
            if not okE then once("fog-explore", "fog: " .. tostring(errE)) end
        end
        V.mark("explored")
    end

    local nx, ny = roomPoint(info, py, pz)
    local dx, dy = nx - info.mw / 2, ny - info.mh / 2
    local mx, my = info.x + nx, info.y + ny

    -- nothing moved and no map was opened since the last tick: nothing to do
    local key = string.format("%s:%.1f:%.1f:%d:%s", currentRow, mx, my, #paths.layouts, tostring(paths.mini))
    if key == V.lastTickKey and key == lastMiniKey then return end
    V.lastTickKey = key

    -- 1. icon: room widgets are named after their row (…MapLayout_Widget.WidgetTree.map_church_12)
    for _, lp in ipairs(paths.layouts) do
        local w = find(lp .. ".WidgetTree." .. currentRow)
        if w then
            local okR, errR = pcall(V.raiseIcon, w)
            if not okR then once("raise-err", "player icon: " .. tostring(errR)) end
            local icon = findChild(treeRoot(w), "CurrentMapIcon", 0)
            if valid(icon) then pcall(function() icon:SetRenderTranslation({ X = dx, Y = dy }) end) end
        end
    end

    V.mark("player icon")
    -- 2. minimap: bigger, and scrolled so the player's point is in the middle of the view.
    -- The map widget is anchored at the view's centre; with render translation T and scale s
    -- a map point p shows at (p - size/2) * s + T, so T = -(p - size/2) * s centres p.
    local ac = find(paths.mini)
    if not ac then return end
    local needRender = key ~= lastMiniKey
    lastMiniKey = key
    pcall(function()
        local sb = ac.SizeBox_0
        if valid(sb) and math.abs(sb.WidthOverride - V.STOCK_MINI_W) < 1 then
            sb:SetWidthOverride(MINI_W)
            sb:SetHeightOverride(MINI_H)
            needRender = true
        end
    end)
    local sc = findChild(treeRoot(ac), "WBP_MapScrollable", 0)
    local map = sc and findChild(treeRoot(sc), "WBP_Map", 0)
    if not valid(map) then return end
    pcall(function()
        local sx = map.RenderTransform.Scale.X
        if sx == nil or sx <= 0 then sx = 1 end
        local w, h = EXTENT_X, EXTENT_Y
        local okD, ds = pcall(function() return map:GetDesiredSize() end)
        if okD and ds ~= nil and ds.X ~= nil and ds.X > 0 then w, h = ds.X, ds.Y end
        local t = { X = -(mx - w / 2) * sx, Y = -(my - h / 2) * sx }
        map:SetRenderTranslation(t)
        if needRender then
            -- the minimap sits in a RetainerBox that only redraws on request
            local rb = findChild(treeRoot(ac), "RetainerBox_MapAutoCentered", 0)
            if valid(rb) and pcall(function() rb:RequestRender() end) then
                once("rr-box", "minimap redraw: RetainerBox.RequestRender works")
            elseif pcall(function() ac:RequestRender() end) then
                once("rr-widget", "minimap redraw: widget RequestRender works")
            end
        end
        V.mark("minimap")
        lastView = string.format("minimap: scale %.2f, map size %.0fx%.0f, point (%.0f, %.0f) -> translate (%.0f, %.0f)",
            sx, w, h, mx, my, t.X, t.Y)
    end)
end

local tickStarted = false
local function startTick()          -- only once the map widgets exist (see the hook loop below)
    if tickStarted then return end
    tickStarted = true
    every(50, function() timed("tick", tick) end)
end

-- Texture cache. A texture stays alive while some room widget shows it, and the minimap (which lives
-- the whole play session) shows all of them. The cache is tied to that minimap: when another minimap
-- appears (title screen, reload) it starts over. Each hit is double-checked by its full name.
local texCache = {}       -- row -> { tex = UTexture2D, name = full name }
V.texCacheOwner = nil

-- the room's picture if it is loaded already (nothing is read from disk here)
local function cachedTexture(row)
    if paths.mini and paths.mini ~= V.texCacheOwner then
        texCache = {}
        V.texCacheOwner = paths.mini
    end
    local _, key = pictureOf(row)
    local c = texCache[key]
    if c then
        local ok, nm = pcall(function() return valid(c.tex) and c.tex:GetFullName() or nil end)
        if ok and nm == c.name then return c.tex, c.name end
    end
    return nil
end

local function roomTexture(widget, row)
    local tex, name = cachedTexture(row)
    if tex then return tex, name end
    local file, key = pictureOf(row)
    tex = loadTexture(widget, file)
    if tex == nil and key:sub(1, 4) == "fog:" then
        -- the fog picture is gone (fog folder emptied): build it again, show the plain picture meanwhile
        pcall(FOG.lost, row)
        file, key = pictureOf(row)
        tex = loadTexture(widget, file)
    end
    if tex == nil then return nil end
    local okN, nm = pcall(function() return tex:GetFullName() end)
    texCache[key] = { tex = tex, name = okN and nm or "?" }
    -- an older fog picture of this room is not needed any more
    V.fogKeys = V.fogKeys or {}
    local old = V.fogKeys[row]
    if old and old ~= key then texCache[old] = nil end
    if key:sub(1, 4) == "fog:" then V.fogKeys[row] = key else V.fogKeys[row] = nil end
    return tex, texCache[key].name
end

-- Rooms whose picture is not loaded yet. Reading all 168 at once (when the game rebuilt its HUD after a
-- level load) froze the game: they are read a few per tick instead, the player's room and those near
-- it first; until then a room keeps the game's own frame.
local texBatch = { n = 0, ms = 0 }
loadWanted = function(budget)
    local list = {}
    for row in pairs(texWanted) do list[#list + 1] = row end
    local c = currentRow and ROOMS[currentRow]
    if c and c.x then
        local cx, cy = c.x + (c.mw or 0) / 2, c.y + (c.mh or 0) / 2
        local function d(row)
            local r = ROOMS[row]
            if not r or not r.x then return math.huge end
            return (r.x + (r.mw or 0) / 2 - cx) ^ 2 + (r.y + (r.mh or 0) / 2 - cy) ^ 2
        end
        table.sort(list, function(a, b) return d(a) < d(b) end)
    end
    local t0 = os.clock()
    for _, row in ipairs(list) do
        if os.clock() - t0 > budget then break end
        texWanted[row] = nil
        local widgets = {}
        for _, lp in ipairs(paths.layouts) do
            local w = find(lp .. ".WidgetTree." .. row)
            if w then widgets[#widgets + 1] = w end
        end
        if #widgets > 0 and roomTexture(widgets[1], row) then
            texBatch.n = texBatch.n + 1
            for _, w in ipairs(widgets) do pcall(applyToWidget, w) end
        end
    end
    texBatch.ms = texBatch.ms + (os.clock() - t0) * 1000
    if not next(texWanted) and texBatch.n > 0 then
        -- (one picture is mostly a fog picture, every second while exploring: not worth a line)
        if texBatch.n > 1 then
            log(string.format("room pictures loaded: %d, %.0f ms in all, spread over many frames", texBatch.n, texBatch.ms))
        end
        texBatch = { n = 0, ms = 0 }
    end
end

function applyToWidget(widget)
    if not valid(widget) then return end
    local row = rowName(widget)
    if row == nil then return end
    local info = ROOMS[row]
    if info == nil then return end

    local root = nil
    pcall(function() root = widget.WidgetTree.RootWidget end)
    local img = findChild(root, "MapImage", 0)
    if not valid(img) then
        once("noimg-" .. row, row .. ": MapImage not found")
        return
    end

    -- Is the room complete (everything collected)? The game decides in RefreshCompletion and shows it
    -- by putting the T_Menu_Map_AreaComplete / T_Menu_Map_Area sprite on MapImage. Read that before
    -- our picture replaces it; once replaced, the last known answer is kept per room.
    local okCur, curName = pcall(function() return img.Brush.ResourceObject:GetFullName() end)
    if okCur and type(curName) == "string" then
        if curName:find("AreaComplete", 1, true) then
            complete[row] = true
        elseif curName:find("T_Menu_Map_Area", 1, true) then
            complete[row] = false
        end
    end

    -- one texture per room for the whole session (loading 168 PNGs on every map open caused a pause);
    -- if the room already shows it, only the colour is refreshed
    local tex, texName = cachedTexture(row)
    if tex == nil then texWanted[row] = true end           -- read later, a few per tick
    local showing = okCur and curName == texName

    local okBrush, err = tex == nil, nil
    if tex then okBrush, err = pcall(function()
        if not showing then
            img.Brush.DrawAs = DRAW_AS_IMAGE
            img.Brush.Margin.Left = 0
            img.Brush.Margin.Top = 0
            img.Brush.Margin.Right = 0
            img.Brush.Margin.Bottom = 0
            img:SetBrushFromTexture(tex, false)
        end
        img:SetColorAndOpacity(V.tintOf(row))
    end) end
    if not okBrush then
        once("brush-" .. row, row .. ": setting brush failed: " .. tostring(err))
        return
    end

    -- move/resize the room to its place in the detailed layout (x, y, mw, mh come from rooms.lua);
    -- a room already in place is left alone (the game refreshes every room on each level change)
    local okAt, ax, ay, aw, ah = pcall(function()
        local o = widget.Slot.LayoutData.Offsets               -- point anchors: Right / Bottom = size
        return o.Left, o.Top, o.Right, o.Bottom
    end)
    local inPlace = okAt and ax ~= nil and ay ~= nil and aw ~= nil and ah ~= nil
        and math.abs(ax - info.x) < 0.5 and math.abs(ay - info.y) < 0.5
        and math.abs(aw - info.mw) < 0.5 and math.abs(ah - info.mh) < 0.5
    if not inPlace then
        local okSlot, e2 = pcall(function()
            local slot = widget.Slot
            slot:SetPosition({ X = info.x, Y = info.y })
            slot:SetSize({ X = info.mw, Y = info.mh })
        end)
        if not okSlot then once("slot-" .. row, row .. ": move failed: " .. tostring(e2)) end
    end

    -- the rest point icon sits in the middle of the room; move it to where the rest point is
    if info.rest then
        local icon = findChild(root, "RestPointIcon", 0)
        if valid(icon) then
            local nx, ny = roomPoint(info, info.rest.y, info.rest.z)
            pcall(function() icon:SetRenderTranslation({ X = nx - info.mw / 2, Y = ny - info.mh / 2 }) end)
            -- fog: shown once its place has been on screen (see-through till then: the game owns its
            -- visibility). Done again whenever the room's fog picture changes (V.fogStep).
            local seen = V.fogRestSeen(row)
            pcall(function() icon:SetRenderOpacity(seen and 1 or 0) end)
        end
    end
    once("set-" .. row, row .. ": picture set")

    -- which room is the current one? the game only shows Overlay_CurrentMapContainer there
    local container = findChild(root, "Overlay_CurrentMapContainer", 0)
    if valid(container) then
        local okVis, vis = pcall(function() return container:GetVisibility() end)
        once("vistype", "visibility value type: " .. type(vis) .. " = " .. tostring(vis))
        vis = tonumber(vis)
        if okVis and vis ~= nil and vis ~= COLLAPSED and vis ~= HIDDEN and isLive(widget) then
            currentRow = row
        end
        if okVis and vis ~= COLLAPSED and vis ~= HIDDEN then V.hideFrame(root) end
    end

    lastMiniKey = nil                          -- the minimap redraws only on request
    if not inPlace then scheduleAfterRelocate() end
end

local function applyAll(dump)
    local list = liveOf("WBP_Map_Level_C")
    if #list == 0 then
        if dump then log("no map room widgets found (is the map open?)") end
        return
    end
    if dump then log("map room widgets: " .. #list) end
    for _, widget in ipairs(list) do
        if dump and valid(widget) then
            pcall(function()
                local o = widget.Slot.LayoutData.Offsets
                log(string.format("  %s at (%.1f, %.1f) size %.1f x %.1f", tostring(rowName(widget)),
                    o.Left, o.Top, o.Right, o.Bottom))
            end)
        end
        pcall(applyToWidget, widget)
    end
end

RegisterKeyBind(Key.F6, function()
    ExecuteInGameThread(function()
        pcall(applyAll, true); pcall(afterRelocate); pcall(dumpViews)
        pcall(discover)
        local py, pz = playerLocation()
        local info = currentRow and ROOMS[currentRow]
        if py and info then
            log(string.format("player at Y=%.0f Z=%.0f in %s (picture covers Y %.0f..%.0f, Z %.0f..%.0f)",
                py, pz, currentRow, info.ly0, info.ly1, info.lz0, info.lz1))
        else
            log("player position / current room unknown: " .. tostring(currentRow) .. " " .. tostring(py))
        end
        log(tostring(lastView))
        if FOG.status then
            local okF, line = pcall(FOG.status, currentRow)
            log(okF and line or ("fog: " .. tostring(line)))
        end
        local done = {}
        for r, c in pairs(complete) do if c then done[#done + 1] = r end end
        table.sort(done)
        log("complete rooms (" .. #done .. "): " .. table.concat(done, ", "))
    end)
end)

-- the room widget's blueprint is loaded only when a map is shown the first time: retry until hooked
local MAP_HOOKS = {
    "/Game/_Zenith/UI/Map/WBP_Map_Level.WBP_Map_Level_C:RefreshCurrentMap",
    -- the game re-checks completion here and puts its own sprite back on the room: redo ours after it
    "/Game/_Zenith/UI/Map/WBP_Map_Level.WBP_Map_Level_C:RefreshCompletion",
}
V.WALL_HOOKS = {
    ["/Game/_Zenith/Gameplay/LevelBlocks/BP_FakeWall.BP_FakeWall_C:Disappear"] = "found",
    ["/Game/_Zenith/Gameplay/LevelBlocks/BP_FakeWall.BP_FakeWall_C:ForceDisappear"] = "found before (save)",
}
V.KEY_HOOK = "/Game/_Zenith/UI/Map/WBP_MapScrollableTick.WBP_MapScrollableTick_C:OnKeyDown"
V.hooked = {}
V.mapReady = false
V.hookLoop = nil

local function hook(path, fn)
    if V.hooked[path] then return true end
    local ok = pcall(RegisterHook, path, function(self)
        -- runs inside the game's call, on the game thread: use the object right now, never later
        local okGet, o = pcall(function() return self:get() end)
        if okGet then pcall(fn, o) end
    end)
    if ok then
        V.hooked[path] = true
        log("hooked " .. path)
    end
    return ok
end

local function tryHooks()
    local all = true
    for _, path in ipairs(MAP_HOOKS) do
        if not hook(path, function(w)
            local t0 = os.clock()
            V.lastHook = t0
            applyToWidget(w)
            V.roomCalls, V.roomTime = V.roomCalls + 1, V.roomTime + (os.clock() - t0)
        end) then all = false end
    end
    if all and not V.mapReady then
        V.mapReady = true
        -- widgets built before the hooks existed (e.g. the minimap) are fixed up right away
        pcall(discover)
        pcall(applyAll, false)
        startTick()
    end
    for path, why in pairs(V.WALL_HOOKS) do
        if not hook(path, function(a) onFakeWallGone(a, why) end) then all = false end
    end
    if not hook("/Game/_Zenith/UI/Map/WBP_MapScrollableTick.WBP_MapScrollableTick_C:Tick",
        function(sc) timed("big map frame", onBigMapTick, sc) end) then all = false end
    if not hook("/Game/_Zenith/UI/Map/WBP_Map_Link.WBP_Map_Link_C:UpdateLinkVisibility",
        function(l) applyLinkSecrets(l, true) end) then all = false end
    if not V.hooked[V.KEY_HOOK] then
        local okK = pcall(RegisterHook, V.KEY_HOOK, function(self, geometry, keyEvent)
            local okS, sc = pcall(function() return self:get() end)
            local okE, ev = pcall(function() return keyEvent:get() end)
            if okS and okE then pcall(onBigMapKey, sc, ev) end
        end)
        if okK then V.hooked[V.KEY_HOOK] = true; log("hooked " .. V.KEY_HOOK) else all = false end
    end
    if all then stopLoop(V.hookLoop) end
end
V.hookLoop = every(1000, tryHooks)

log("v36 loaded, rooms with pictures: " .. (function() local n = 0 for _ in pairs(ROOMS) do n = n + 1 end return n end)()
    .. ", links: " .. (function() local n = 0 for _ in pairs(LINKS) do n = n + 1 end return n end)()
    .. ", game-thread timers: " .. tostring(HAS_GT)
    .. ", markers: " .. (function() local n = 0 for _ in pairs(markers) do n = n + 1 end return n end)())
