-- SPDX-License-Identifier: AGPL-3.0-only
-- YouTube and Twitch replay chat overlay for mpv, using a persistent Python worker.
local mp = require 'mp'
local utils = require 'mp.utils'
local options = require 'mp.options'
local msg = require 'mp.msg'
local home = os.getenv('HOME') or ''
local o = {
    python = home .. '/.venvs/chat-replay/bin/python',
    cookies = '', auto_load = false, toggle_key = 'Ctrl+j',
    font_name = 'Arial', font_size = 23, lines = 10, line_height = 29,
    panel_width = 420, padding = 14, margin_right = 36, margin_top = 36,
    background_opacity = 0.15, corner_radius = 9, scroll_ms = 170,
    wrap_scale = 1.0,
    linger = 0, lookback = 60, prefetch = 60, poll = 0.033,
    twitch_lookback = 15, twitch_prefetch = 30,
    max_history = 30000,
    -- Accepted for compatibility with older config files; no longer used.
    x = 24, y = 665, wrap_chars = 62,
}
options.read_options(o, 'mpv-youtube-chat')
local source = debug.getinfo(1, 'S').source
local script_dir = (mp.get_script_directory and mp.get_script_directory()) or source:match('^@(.+)/[^/]+$') or '.'
local overlay = mp.create_osd_overlay('ass-events')
overlay.res_x, overlay.res_y, overlay.z = 1920, 1080, 10
local session, timer, last_draw = nil, nil, nil
local enabled = o.auto_load
local function draw(s)
    if s == last_draw then return end
    last_draw = s
    overlay.data = s
    overlay:update()
end
local function clean(s)
    -- Neutralize ASS commands and line breaks from untrusted chat messages.
    return tostring(s or ''):gsub('[%c]', ' '):gsub('\\', '＼'):gsub('{', '｛'):gsub('}', '｝')
end
-- Username palette (BGR). Stable across sessions and independent of order.
local palette = {'B469FF','EC76B4','7FFF00','6969FF','20A5DA','6AB56A',
    '3D72FF','FF8888','FFA74D','B7E76E','1483FC','FFC87F','90D2FF',
    '507FFF','A58F9F','A9A76E','FF67FF','D3967F','C1A8FF','FFA1C1',
    '7D7DD2','89AE6C','4583DA','DC9BE2','F296B8','B8E38D','9473DB',
    '1BFFFE','BE73CB','67BA61'}
local function author_color(author)
    local hash = 0
    for i=1,#author do hash = (hash*31+author:byte(i)) % 2147483647 end
    return palette[hash % #palette+1]
end
local function clamp(v,lo,hi) return math.max(lo,math.min(hi,v)) end
local font_size = clamp(o.font_size, 8, 90)
local line_height = math.max(font_size+2,o.line_height)
local line_count = math.floor(clamp(o.lines,1,30))
local padding = clamp(o.padding,0,50)
local width = clamp(o.panel_width,120,1800)
line_count=math.max(1,math.min(line_count,math.floor((1080-2*padding-2)/line_height)))
local height = line_count*line_height+2*padding+2
local left = clamp(1920-o.margin_right-width,0,1920-width)
local top = clamp(o.margin_top,0,math.max(0,1080-height))
local clip_left, clip_top = left+padding-2, top+padding
local clip_right, clip_bottom = left+width-padding+3, top+height-padding
local text_x = left+padding
local font = clean(o.font_name)
local scroll_ms = clamp(o.scroll_ms,0,2000)
-- Arial-compatible Arimo advance widths, in thousandths of an em.
-- ASS font size describes font height rather than the full em. In libass,
-- Arial/Arimo advances at fs23 are about 0.895 times nominal 23px advances.
-- The scale is adjustable for alternate fonts or font fallback.
local metrics = dofile(script_dir..'/font_metrics.lua')
local ascii_regular, ascii_bold = metrics.regular, metrics.bold
local wrap_scale = clamp(o.wrap_scale,0.5,2.0)
local function glyph_width(ch,bold)
    local byte=ch:byte(1)
    local w
    if #ch==1 and byte>=32 and byte<=126 then
        w=(bold and ascii_bold or ascii_regular)[byte-31]/1000
    elseif #ch==2 then
        w=bold and 0.68 or 0.62
    elseif #ch==4 then
        w=1.15 -- emoji and supplementary-plane characters
    else
        w=1.05 -- CJK and other font fallback
    end
    return w*font_size*0.895*wrap_scale
end
local function message_rows(item)
    if item.rows then return item.rows end
    local author, body = clean(item.author), clean(item.message)
    if item.amount and item.amount ~= '' then body = '['..clean(item.amount)..'] '..body end
    local glyphs, rows = {}, {}
    local function append(str,bold)
        for ch in str:gmatch('[%z\1-\127\194-\244][\128-\191]*') do
            glyphs[#glyphs+1] = {ch=ch,bold=bold,w=glyph_width(ch,bold)}
        end
    end
    append(author..':',true); append(' '..body,false)
    local color = author_color(author)
    if type(item.color)=='string' and item.color:match('^#%x%x%x%x%x%x
    local function emit(a,b)
        while a<=b and glyphs[a].ch==' ' do a=a+1 end
        while b>=a and glyphs[b].ch==' ' do b=b-1 end
        if a>b then return end
        local chunks, prev = {}, nil
        for i=a,b do
            local g=glyphs[i]
            if prev~=g.bold then
                chunks[#chunks+1] = g.bold and ('{\\b1\\1c&H'..color..'&}') or '{\\b0\\1c&H00F4F2F1&}'
                prev=g.bold
            end
            chunks[#chunks+1]=g.ch
        end
        rows[#rows+1]=table.concat(chunks)
    end
    local limit = math.max(30,width-2*padding-2)
    local start=1
    while start<=#glyphs do
        local i, used, space = start,0,nil
        while i<=#glyphs and (i==start or used+glyphs[i].w<=limit) do
            used=used+glyphs[i].w
            if glyphs[i].ch==' ' then space=i end
            i=i+1
        end
        if i<=#glyphs and space and space>start then
            emit(start,space-1); start=space+1
        else
            emit(start,i-1); start=i
        end
        while start<=#glyphs and glyphs[start].ch==' ' do start=start+1 end
    end
    item.rows=rows
    return rows
end
local function rounded_path(w,h,r)
    r=math.floor(clamp(r,0,math.min(w,h)/2)+0.5)
    w,h=math.floor(w+0.5),math.floor(h+0.5)
    if r==0 then return string.format('m 0 0 l %d 0 %d %d 0 %d',w,w,h,h) end
    local k=math.floor(r*0.55+0.5)
    return string.format('m %d 0 l %d 0 b %d 0 %d %d %d %d l %d %d b %d %d %d %d %d %d l %d %d b %d %d 0 %d 0 %d l 0 %d b 0 %d %d 0 %d 0',
        r,w-r,w-r+k,w,r-k,w,r,w,h-r,w,h-r+k,w-r+k,h,w-r,h,r,h,r-k,h,h-r+k,h-r,r,r-k,r-k,r)
end
local function render(s,t)
    -- Binary search for the last message at or before the current playback time.
    local l,r=1,#s.items
    while l<=r do
        local m=math.floor((l+r)/2)
        if s.items[m].offset_ms<=t then l=m+1 else r=m-1 end
    end
    if r<1 then draw(''); return end
    local function expired(item) return o.linger>0 and item.offset_ms<t-o.linger*1000 end
    local shift=0
    if scroll_ms>0 then
        for i=r,1,-1 do
            local item=s.items[i]; local age=t-item.offset_ms
            if age>=scroll_ms or expired(item) then break end
            shift=shift+#message_rows(item)*line_height*(1-age/scroll_ms)
        end
    end
    -- A burst of new messages may push many lines below the clip temporarily.
    shift=math.min(shift,2*height)
    local rows, max_rows = {}, line_count+math.ceil(shift/line_height)+2
    for i=r,1,-1 do
        local item=s.items[i]
        if expired(item) or #rows>=max_rows then break end
        local chunks=message_rows(item)
        for j=#chunks,1,-1 do
            if #rows>=max_rows then break end
            rows[#rows+1]=chunks[j]
        end
    end
    if #rows==0 then draw(''); return end
    local events={}
    local opacity=clamp(o.background_opacity,0,1)
    if opacity>0 then
        events[#events+1]=string.format('{\\an7\\pos(%.1f,%.1f)\\bord0\\shad0\\fscx100\\fscy100\\1c&H00161210&\\1a&H%02X&\\p1}%s{\\p0}',
            left,top,math.floor((1-opacity)*255+0.5),rounded_path(width,height,o.corner_radius))
    end
    for i=#rows,1,-1 do
        local y=clip_bottom-i*line_height+shift
        if y<clip_bottom and y+line_height>clip_top then
            events[#events+1]=string.format('{\\an7\\pos(%.1f,%.1f)\\clip(%d,%d,%d,%d)\\fn%s\\fs%.1f\\fscx100\\fscy100\\fsp0\\bord0.7\\shad0\\q2\\b0\\1c&H00F4F2F1&\\1a&H00&\\3c&H000000&\\3a&H56&}',
                text_x,y,math.floor(clip_left),math.floor(clip_top),math.floor(clip_right),math.floor(clip_bottom),font,font_size)..rows[i]
        end
    end
    draw(table.concat(events,'\n'))
end
local function read_json(path)
    local f = io.open(path,'rb'); if not f then return nil end
    local data = f:read('*a'); f:close()
    return utils.parse_json(data)
end
local function write_json(path, obj)
    local data, err = utils.format_json(obj)
    if not data then return nil, 'JSON encoding failed: '..tostring(err) end
    local tmp = path .. '.tmp'
    local f, open_err = io.open(tmp,'wb'); if not f then return nil,open_err end
    local ok, e = f:write(data)
    local closed, close_err = f:close()
    if not ok or not closed then
        os.remove(tmp)
        return nil, e or close_err
    end
    local renamed, rename_err = os.rename(tmp,path)
    if not renamed then os.remove(tmp) end
    return renamed, rename_err
end
local function failure(s, error)
    s.failed = true
    msg.warn('Replay chat: '..tostring(error))
    if enabled then
        mp.osd_message('Replay chat: '..tostring(error), 5)
        draw('')
    end
end
local function set_gate(s,on)
    local path=s.dir..'/enabled'
    if not on then os.remove(path); return true end
    local f,err=io.open(path,'wb'); if not f then return nil,err end
    local ok,close_err=f:close(); return ok,close_err
end
local function stop_timer()
    if timer then timer:kill(); timer=nil end
end
local function stop()
    local s = session; session = nil
    stop_timer()
    if s then
        set_gate(s,false)
        if s.process then mp.abort_async_command(s.process) end
        for _, f in ipairs({'request.json','request.json.tmp','response.json','response.tmp'}) do
            os.remove(s.dir..'/'..f)
        end
        os.remove(s.dir)
    end
    draw('')
end
local function request(s, mode, at, target)
    if not enabled then return end
    s.id = s.id+1
    local req = {id=s.id,mode=mode,at_ms=math.floor(math.max(0,at))}
    os.remove(s.dir..'/response.json')
    local ok, err = write_json(s.dir..'/request.json',req)
    if not ok then failure(s,err); return end
    req.target_ms=target or at
    s.pending = req
end
local function merge(s, page, t)
    local p = s.pending; s.pending = nil
    if p.stale then return end
    if page.error then failure(s,page.error); return end
    for _, warning in ipairs(page.warnings or {}) do msg.warn(warning) end
    local prev_end = s.hi
    if type(page.first_ms)~='number' then page.first_ms=nil end
    if type(page.end_ms)~='number' then page.end_ms=nil end
    if p.mode == 'seek' then
        s.items, s.seen = {}, {}
        s.lo = math.min(p.at_ms,page.first_ms or p.at_ms)
        s.hi = page.end_ms or (not page.has_next and p.at_ms or nil)
    else
        s.hi = math.max(s.hi or 0,page.end_ms or 0)
    end
    for _, item in ipairs(page.items or {}) do
        if item.id and type(item.offset_ms)=='number' and not s.seen[item.id] then
            s.items[#s.items+1] = item; s.seen[item.id] = true
        end
    end
    table.sort(s.items,function(a,b) return a.offset_ms < b.offset_ms end)
    -- Cap memory while retaining the most recent playback window.
    local cap = math.max(1000, o.max_history)
    if #s.items > cap then
        local first = math.max(1,#s.items-cap+1)
        -- Do not discard the current playback position just to satisfy the cap.
        if s.items[first].offset_ms <= t-math.max(s.lookback,o.linger)*1000 then
            local kept = {}
            for i=1,first-1 do s.seen[s.items[i].id]=nil end
            for i=first,#s.items do kept[#kept+1]=s.items[i] end
            s.items=kept; s.lo=math.max(s.lo or 0,kept[1].offset_ms)
        end
    end
    s.has_next = page.has_next and true or false
    if page.stalled then
        s.has_next=false
        s.pagination_stalled=true
        msg.warn('Twitch chat pagination stalled; toggle chat to retry')
    end
    -- If a batch has no timestamp or makes no progress, avoid a tight request loop.
    s.retry_at = 0
    if s.has_next and (not page.end_ms or (p.mode=='next' and prev_end and s.hi<=prev_end)) then
        s.retry_at = mp.get_time()+15
        s.stalled = true
    else
        s.stalled = false
    end
    msg.verbose(string.format('chat %s: %s..%s ms, %d messages, %s s',p.mode,tostring(page.first_ms),tostring(page.end_ms),#(page.items or {}),tostring(page.elapsed_s)))
end
local function in_window(s,t)
    return s.lo and t>=s.lo and ((s.hi and t<=s.hi) or (s.hi and not s.has_next))
end
local function tick()
    local s = session; if not enabled or not s or s.failed then return end
    local pos = mp.get_property_number('time-pos'); if not pos then return end
    local t = math.floor(pos*1000)
    if s.pending then
        local page=read_json(s.dir..'/response.json')
        if page and page.id==s.pending.id then merge(s,page,t) end
    end
    if s.seek_event then
        s.seek_event = false
        if not in_window(s,t) then
            -- A seek outside buffered history invalidates an outstanding request.
            if s.pending and math.abs(t-(s.pending.target_ms or s.pending.at_ms))>math.max(2000,s.lookback*1000) then s.pending.stale=true end
            s.items,s.seen,s.lo,s.hi = {},{},nil,nil
            s.has_next,s.stalled,s.retry_at = false,false,0
            s.pagination_stalled=false
        end
    end
    if s.failed then return end
    render(s,t)
    if s.pending or s.pagination_stalled or mp.get_time() < (s.retry_at or 0) then return end
    if not s.lo or t<s.lo then
        request(s,'seek',math.max(0,t-s.lookback*1000),t)
    elseif not mp.get_property_native('pause') or (s.hi and t>=s.hi) then
        if s.stalled then
            -- Retry with a fresh seek, never repeatedly paginate a stuck token.
            request(s,'seek',t)
        elseif s.has_next and s.hi and t+s.prefetch*1000>=s.hi then
            request(s,'next',t)
        end
    end
end
local function get_url()
    local url = mp.get_property('path',''):gsub('^ytdl://','')
    local host=url:match('^https?://([^/]+)')
    if host=='youtube.com' or host=='www.youtube.com' or host=='m.youtube.com' or host=='youtu.be' then return url,'youtube' end
    if (host=='twitch.tv' or host=='www.twitch.tv' or host=='m.twitch.tv') and url:match('^https?://[^/]+/videos/%d+') then
        return url,'twitch'
    end
end
local function start()
    stop()
    local url,provider=get_url(); if not enabled or not url then return end
    local tmp=mp.command_native({name='subprocess',args={'mktemp','-d','/tmp/mpv-youtube-chat.XXXXXXXX'},capture_stdout=true,capture_stderr=true,playback_only=false})
    if not tmp or tmp.status~=0 then mp.osd_message('Replay chat: mktemp failed'); return end
    local dir=tmp.stdout:gsub('%s+$','')
    local s={dir=dir,id=0,items={},seen={},retry_at=0,provider=provider,
        lookback=math.max(0,provider=='twitch' and o.twitch_lookback or o.lookback),
        prefetch=math.max(0,provider=='twitch' and o.twitch_prefetch or o.prefetch)}
    session=s
    local ok,err=set_gate(s,true)
    if not ok then failure(s,err); return end
    local args={o.python,script_dir..'/chat_worker.py',url,dir}
    if o.cookies~='' then args[#args+1]='--cookies'; args[#args+1]=o.cookies end
    s.process=mp.command_native_async({name='subprocess',args=args,capture_stdout=false,capture_stderr=true,playback_only=false},function(success,result,err)
        if session~=s then return end
        s.process=nil
        failure(s,(result and result.stderr and result.stderr~='' and result.stderr) or err or 'chat worker stopped')
    end)
    timer=mp.add_periodic_timer(math.max(0.02,o.poll),tick)
    tick()
end
local function suspend()
    stop_timer()
    if session then set_gate(session,false) end
    draw('')
end
local function resume()
    if not session or session.failed or session.pagination_stalled then start(); return end
    local ok,err=set_gate(session,true)
    if not ok then failure(session,err); return end
    session.seek_event=true  -- playback may have moved while hidden
    timer=mp.add_periodic_timer(math.max(0.02,o.poll),tick)
    tick()
end
mp.register_event('file-loaded',function()
    enabled=o.auto_load
    start()
end)
mp.register_event('end-file',stop)
mp.register_event('shutdown',stop)
mp.register_event('seek',function() if enabled and session then session.seek_event=true end end)
mp.add_key_binding(o.toggle_key~='' and o.toggle_key or nil,'youtube-chat-toggle',function()
    enabled=not enabled
    if enabled then resume() else suspend() end
    mp.osd_message('Replay chat '..(enabled and 'enabled' or 'disabled'))
end)
) then
        color = item.color:sub(6,7)..item.color:sub(4,5)..item.color:sub(2,3)
    end
    local function emit(a,b)
        while a<=b and glyphs[a].ch==' ' do a=a+1 end
        while b>=a and glyphs[b].ch==' ' do b=b-1 end
        if a>b then return end
        local chunks, prev = {}, nil
        for i=a,b do
            local g=glyphs[i]
            if prev~=g.bold then
                chunks[#chunks+1] = g.bold and ('{\\b1\\1c&H'..color..'&}') or '{\\b0\\1c&H00F4F2F1&}'
                prev=g.bold
            end
            chunks[#chunks+1]=g.ch
        end
        rows[#rows+1]=table.concat(chunks)
    end
    local limit = math.max(30,width-2*padding-2)
    local start=1
    while start<=#glyphs do
        local i, used, space = start,0,nil
        while i<=#glyphs and (i==start or used+glyphs[i].w<=limit) do
            used=used+glyphs[i].w
            if glyphs[i].ch==' ' then space=i end
            i=i+1
        end
        if i<=#glyphs and space and space>start then
            emit(start,space-1); start=space+1
        else
            emit(start,i-1); start=i
        end
        while start<=#glyphs and glyphs[start].ch==' ' do start=start+1 end
    end
    item.rows=rows
    return rows
end
local function rounded_path(w,h,r)
    r=math.floor(clamp(r,0,math.min(w,h)/2)+0.5)
    w,h=math.floor(w+0.5),math.floor(h+0.5)
    if r==0 then return string.format('m 0 0 l %d 0 %d %d 0 %d',w,w,h,h) end
    local k=math.floor(r*0.55+0.5)
    return string.format('m %d 0 l %d 0 b %d 0 %d %d %d %d l %d %d b %d %d %d %d %d %d l %d %d b %d %d 0 %d 0 %d l 0 %d b 0 %d %d 0 %d 0',
        r,w-r,w-r+k,w,r-k,w,r,w,h-r,w,h-r+k,w-r+k,h,w-r,h,r,h,r-k,h,h-r+k,h-r,r,r-k,r-k,r)
end
local function render(s,t)
    -- Binary search for the last message at or before the current playback time.
    local l,r=1,#s.items
    while l<=r do
        local m=math.floor((l+r)/2)
        if s.items[m].offset_ms<=t then l=m+1 else r=m-1 end
    end
    if r<1 then draw(''); return end
    local function expired(item) return o.linger>0 and item.offset_ms<t-o.linger*1000 end
    local shift=0
    if scroll_ms>0 then
        for i=r,1,-1 do
            local item=s.items[i]; local age=t-item.offset_ms
            if age>=scroll_ms or expired(item) then break end
            shift=shift+#message_rows(item)*line_height*(1-age/scroll_ms)
        end
    end
    -- A burst of new messages may push many lines below the clip temporarily.
    shift=math.min(shift,2*height)
    local rows, max_rows = {}, line_count+math.ceil(shift/line_height)+2
    for i=r,1,-1 do
        local item=s.items[i]
        if expired(item) or #rows>=max_rows then break end
        local chunks=message_rows(item)
        for j=#chunks,1,-1 do
            if #rows>=max_rows then break end
            rows[#rows+1]=chunks[j]
        end
    end
    if #rows==0 then draw(''); return end
    local events={}
    local opacity=clamp(o.background_opacity,0,1)
    if opacity>0 then
        events[#events+1]=string.format('{\\an7\\pos(%.1f,%.1f)\\bord0\\shad0\\fscx100\\fscy100\\1c&H00161210&\\1a&H%02X&\\p1}%s{\\p0}',
            left,top,math.floor((1-opacity)*255+0.5),rounded_path(width,height,o.corner_radius))
    end
    for i=#rows,1,-1 do
        local y=clip_bottom-i*line_height+shift
        if y<clip_bottom and y+line_height>clip_top then
            events[#events+1]=string.format('{\\an7\\pos(%.1f,%.1f)\\clip(%d,%d,%d,%d)\\fn%s\\fs%.1f\\fscx100\\fscy100\\fsp0\\bord0.7\\shad0\\q2\\b0\\1c&H00F4F2F1&\\1a&H00&\\3c&H000000&\\3a&H56&}',
                text_x,y,math.floor(clip_left),math.floor(clip_top),math.floor(clip_right),math.floor(clip_bottom),font,font_size)..rows[i]
        end
    end
    draw(table.concat(events,'\n'))
end
local function read_json(path)
    local f = io.open(path,'rb'); if not f then return nil end
    local data = f:read('*a'); f:close()
    return utils.parse_json(data)
end
local function write_json(path, obj)
    local data, err = utils.format_json(obj)
    if not data then return nil, 'JSON encoding failed: '..tostring(err) end
    local tmp = path .. '.tmp'
    local f, open_err = io.open(tmp,'wb'); if not f then return nil,open_err end
    local ok, e = f:write(data)
    local closed, close_err = f:close()
    if not ok or not closed then
        os.remove(tmp)
        return nil, e or close_err
    end
    local renamed, rename_err = os.rename(tmp,path)
    if not renamed then os.remove(tmp) end
    return renamed, rename_err
end
local function failure(s, error)
    s.failed = true
    msg.warn('Replay chat: '..tostring(error))
    if enabled then
        mp.osd_message('Replay chat: '..tostring(error), 5)
        draw('')
    end
end
local function set_gate(s,on)
    local path=s.dir..'/enabled'
    if not on then os.remove(path); return true end
    local f,err=io.open(path,'wb'); if not f then return nil,err end
    local ok,close_err=f:close(); return ok,close_err
end
local function stop_timer()
    if timer then timer:kill(); timer=nil end
end
local function stop()
    local s = session; session = nil
    stop_timer()
    if s then
        set_gate(s,false)
        if s.process then mp.abort_async_command(s.process) end
        for _, f in ipairs({'request.json','request.json.tmp','response.json','response.tmp'}) do
            os.remove(s.dir..'/'..f)
        end
        os.remove(s.dir)
    end
    draw('')
end
local function request(s, mode, at, target)
    if not enabled then return end
    s.id = s.id+1
    local req = {id=s.id,mode=mode,at_ms=math.floor(math.max(0,at))}
    os.remove(s.dir..'/response.json')
    local ok, err = write_json(s.dir..'/request.json',req)
    if not ok then failure(s,err); return end
    req.target_ms=target or at
    s.pending = req
end
local function merge(s, page, t)
    local p = s.pending; s.pending = nil
    if p.stale then return end
    if page.error then failure(s,page.error); return end
    local prev_end = s.hi
    if type(page.first_ms)~='number' then page.first_ms=nil end
    if type(page.end_ms)~='number' then page.end_ms=nil end
    if p.mode == 'seek' then
        s.items, s.seen = {}, {}
        s.lo = math.min(p.at_ms,page.first_ms or p.at_ms)
        s.hi = page.end_ms
    else
        s.hi = math.max(s.hi or 0,page.end_ms or 0)
    end
    for _, item in ipairs(page.items or {}) do
        if item.id and type(item.offset_ms)=='number' and not s.seen[item.id] then
            s.items[#s.items+1] = item; s.seen[item.id] = true
        end
    end
    table.sort(s.items,function(a,b) return a.offset_ms < b.offset_ms end)
    -- Cap memory while retaining the most recent playback window.
    local cap = math.max(1000, o.max_history)
    if #s.items > cap then
        local first = math.max(1,#s.items-cap+1)
        -- Do not discard the current playback position just to satisfy the cap.
        if s.items[first].offset_ms <= t-math.max(o.lookback,o.linger)*1000 then
            local kept = {}
            for i=1,first-1 do s.seen[s.items[i].id]=nil end
            for i=first,#s.items do kept[#kept+1]=s.items[i] end
            s.items=kept; s.lo=math.max(s.lo or 0,kept[1].offset_ms)
        end
    end
    s.has_next = page.has_next and true or false
    -- If a batch has no timestamp or makes no progress, avoid a tight request loop.
    s.retry_at = 0
    if s.has_next and (not page.end_ms or (p.mode=='next' and prev_end and s.hi<=prev_end)) then
        s.retry_at = mp.get_time()+15
        s.stalled = true
    else
        s.stalled = false
    end
    msg.verbose(string.format('chat %s: %s..%s ms, %d messages, %s s',p.mode,tostring(page.first_ms),tostring(page.end_ms),#(page.items or {}),tostring(page.elapsed_s)))
end
local function in_window(s,t)
    return s.lo and t>=s.lo and ((s.hi and t<=s.hi) or (s.hi and not s.has_next))
end
local function tick()
    local s = session; if not enabled or not s or s.failed then return end
    local pos = mp.get_property_number('time-pos'); if not pos then return end
    local t = math.floor(pos*1000)
    if s.pending then
        local page=read_json(s.dir..'/response.json')
        if page and page.id==s.pending.id then merge(s,page,t) end
    end
    if s.seek_event then
        s.seek_event = false
        if not in_window(s,t) then
            -- A seek outside buffered history invalidates an outstanding request.
            if s.pending and math.abs(t-(s.pending.target_ms or s.pending.at_ms))>math.max(2000,o.lookback*1000) then s.pending.stale=true end
            s.items,s.seen,s.lo,s.hi = {},{},nil,nil
            s.has_next,s.stalled,s.retry_at = false,false,0
        end
    end
    if s.failed then return end
    render(s,t)
    if s.pending or mp.get_time() < (s.retry_at or 0) then return end
    if not s.lo or t<s.lo then
        request(s,'seek',math.max(0,t-o.lookback*1000),t)
    elseif not mp.get_property_native('pause') or (s.hi and t>s.hi) then
        if s.stalled then
            -- Retry with a fresh seek, never repeatedly paginate a stuck token.
            request(s,'seek',t)
        elseif s.has_next and s.hi and t+o.prefetch*1000>=s.hi then
            request(s,'next',t)
        end
    end
end
local function get_url()
    local url = mp.get_property('path',''):gsub('^ytdl://','')
    local host=url:match('^https?://([^/]+)')
    if host=='youtube.com' or host=='www.youtube.com' or host=='m.youtube.com' or host=='youtu.be' then return url end
end
local function start()
    stop()
    local url=get_url(); if not enabled or not url then return end
    local tmp=mp.command_native({name='subprocess',args={'mktemp','-d','/tmp/mpv-youtube-chat.XXXXXXXX'},capture_stdout=true,capture_stderr=true,playback_only=false})
    if not tmp or tmp.status~=0 then mp.osd_message('Replay chat: mktemp failed'); return end
    local dir=tmp.stdout:gsub('%s+$','')
    local s={dir=dir,id=0,items={},seen={},retry_at=0}
    session=s
    local ok,err=set_gate(s,true)
    if not ok then failure(s,err); return end
    local args={o.python,script_dir..'/chat_worker.py',url,dir}
    if o.cookies~='' then args[#args+1]='--cookies'; args[#args+1]=o.cookies end
    s.process=mp.command_native_async({name='subprocess',args=args,capture_stdout=false,capture_stderr=true,playback_only=false},function(success,result,err)
        if session~=s then return end
        s.process=nil
        failure(s,(result and result.stderr and result.stderr~='' and result.stderr) or err or 'chat worker stopped')
    end)
    timer=mp.add_periodic_timer(math.max(0.02,o.poll),tick)
    tick()
end
local function suspend()
    stop_timer()
    if session then set_gate(session,false) end
    draw('')
end
local function resume()
    if not session or session.failed then start(); return end
    local ok,err=set_gate(session,true)
    if not ok then failure(session,err); return end
    session.seek_event=true  -- playback may have moved while hidden
    timer=mp.add_periodic_timer(math.max(0.02,o.poll),tick)
    tick()
end
mp.register_event('file-loaded',function()
    enabled=o.auto_load
    start()
end)
mp.register_event('end-file',stop)
mp.register_event('shutdown',stop)
mp.register_event('seek',function() if enabled and session then session.seek_event=true end end)
mp.add_key_binding(o.toggle_key~='' and o.toggle_key or nil,'youtube-chat-toggle',function()
    enabled=not enabled
    if enabled then resume() else suspend() end
    mp.osd_message('Replay chat '..(enabled and 'enabled' or 'disabled'))
end)
