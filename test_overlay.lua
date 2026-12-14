-- SPDX-License-Identifier: AGPL-3.0-only
-- Run with lua test_overlay.lua from this directory; no mpv required.
local events, reqs, pending_page = {}, {}, nil
local pos, paused, now = 3600, false, 0
local duration, osd = nil, {}
local poll, killed, aborted, text, toggle
local starts, updates = 0, 0
local url='https://www.youtube.com/watch?v=abcdefghijk'
local tmp = os.tmpname(); os.remove(tmp)
assert(os.execute('mkdir -m 700 '..tmp))
local function exists(path)
    local f=io.open(tmp..'/'..path,'rb'); if not f then return false end; f:close(); return true
end
local mp = {
    get_property=function() return url end,
    get_property_number=function(name) if name=='duration' then return duration end; return pos end,
    get_property_native=function() return paused end,
    get_time=function() return now end,
    get_script_directory=function() return '.' end,
    create_osd_overlay=function() return {update=function(self) text=self.data; updates=updates+1 end} end,
    command_native=function() return {status=0,stdout=tmp..'\n'} end,
    command_native_async=function() starts=starts+1; return 123 end,
    abort_async_command=function(id) assert(id==123); aborted=true end,
    add_periodic_timer=function(_,fn) poll=fn; return {kill=function() killed=true end} end,
    osd_message=function(s) osd[#osd+1]=s end,
    register_event=function(name,fn) events[name]=fn end,
    add_key_binding=function(key,name,fn) assert(key=='Ctrl+j'); toggle=fn end,
}
package.loaded.mp=mp
package.loaded['mp.options']={read_options=function() end}
package.loaded['mp.msg']={warn=function() end,verbose=function() end}
package.loaded['mp.utils']={
    format_json=function(obj) reqs[#reqs+1]=obj; return 'mock request', nil end,
    parse_json=function() return pending_page end,
}
local function reply(page)
    pending_page=page
    local f=assert(io.open(tmp..'/response.json','w')); f:write('mock response'); f:close()
    poll()
end
local function message(id,at,body,author) return {id=id,offset_ms=at,author=author or 'Viewer',message=body} end
local function check()
    dofile('main.lua')
    events['file-loaded']()
    assert(#reqs==0 and starts==0 and not exists('enabled') and text=='', 'default off')
    toggle()
    assert(starts==1 and exists('enabled'))
    assert(reqs[1].mode=='seek' and reqs[1].at_ms==3540000)
    reply({id=1,first_ms=3000000,end_ms=4460000,has_next=true,items={message('a',3599000,'hello {unsafe}'),message('b',3602000,'future')}})
    assert(text:find('hello ｛unsafe｝',1,true) and not text:find('future',1,true))
    assert(text:find('\\pos(1464.0,36.0)',1,true) and text:find('\\1a&HD9&',1,true), 'panel position and alpha')
    assert(text:find('\\fnArial\\fs23.0',1,true) and text:find('\\b1\\1c&H',1,true), 'source style')
    assert(text:find('\\clip(1476,50,1873,342)',1,true), 'clip to panel')
    pos=3602; poll(); assert(not text:find('future',1,true), 'new line starts below clip')
    pos=3602.09; poll(); assert(text:find('future',1,true), 'scroll enters clip')
    pos=3603; poll(); assert(text:find('future',1,true)); assert(#reqs==1)
    local f=assert(io.open(tmp..'/overlay.ass-events','w')); f:write(text); f:close()
    -- Hidden: no update, no new requests, no worker teardown. Cached chat survives.
    toggle(); assert(killed and text=='' and not exists('enabled') and not aborted)
    local previous_updates=updates
    pos=4000; events.seek(); poll(); assert(#reqs==1 and updates==previous_updates)
    toggle(); assert(starts==1 and #reqs==1 and exists('enabled') and text:find('future',1,true))
    paused=true; poll(); assert(#reqs==1)
    paused=false; pos=4405; poll(); assert(reqs[2].mode=='next')
    -- A response may finish while hidden; it must not be applied until resume.
    toggle(); previous_updates=updates
    reply({id=2,first_ms=4400000,end_ms=5000000,has_next=true,items={message('old',4405000,'old')}})
    assert(#reqs==2 and updates==previous_updates and text=='')
    pos=4406; toggle(); assert(starts==1 and #reqs==2 and text:find('old',1,true))
    -- Resume after jumping outside the cached window.
    toggle(); pos=7200; events.seek(); poll(); assert(#reqs==2)
    toggle(); assert(reqs[3].mode=='seek' and reqs[3].at_ms==7140000 and starts==1)
    reply({id=3,first_ms=7000000,end_ms=7500000,has_next=true,items={message('c',7199000,'new position')}})
    assert(text:find('new position',1,true))
    pos=100; events.seek(); poll(); assert(reqs[4].mode=='seek')
    events['end-file'](); assert(aborted and text=='' and not exists('enabled'))
    events['file-loaded'](); assert(#reqs==4 and starts==1, 'next video starts off')
    -- Regression: synthetic messages with long, varied-width words. The old estimates
    -- wrapped the first message into three lines instead of two.
    pos=3600; toggle()
    reply({id=1,first_ms=3500000,end_ms=4460000,has_next=true,items={
        message('d',3572000,'I wonder what the layout of this narrow passage looks like now','@SampleUser'),
        message('e',3588000,'we should take a walk around the garden now?','@DemoUser'),
    }})
    local f=assert(io.open(tmp..'/overlay.ass-events','w')); f:write(text); f:close()
    local count=0
    for line in text:gmatch('[^\n]+') do if line:find('\\clip',1,true) then count=count+1 end end
    assert(count==4,'expected two lines per message; got '..count..'\n'..text)
    events['end-file']()
    url='https://www.twitch.tv/videos/123456789'
    pos=3600; paused=false; events['file-loaded'](); toggle()
    assert(reqs[#reqs].at_ms==3585000)
    local item=message('tw1',3599000,'Twitch demo'); item.color='#123456'
    reply({id=1,first_ms=3580000,end_ms=3620000,has_next=true,items={item}})
    assert(text:find('\\1c&H563412&',1,true),'Twitch color')
    assert(reqs[#reqs].mode=='next','Twitch buffer threshold')
    reply({id=2,first_ms=3610000,end_ms=3700000,has_next=true,items={item}})
    local count=#reqs; toggle(); pos=3650; poll(); assert(#reqs==count)
    toggle(); assert(#reqs==count,'cached Twitch resume')
    events['end-file']()

    -- The final page can advertise another page, then fail at the comments endpoint.
    local function tail_case(dur, kind, graceful)
        duration=dur; pos=6110; paused=false
        events['file-loaded'](); toggle()
        reply({id=1,first_ms=6052000,end_ms=6135000,has_next=true,items={message('last',6109000,'Final chat')}})
        assert(reqs[#reqs].mode=='next')
        local requests, notices=#reqs,#osd
        reply({id=2,error='GraphQL error; stopping: service error',error_kind=kind})
        if graceful then
            assert(text:find('Final chat',1,true),'final messages retained')
            assert(#osd==notices,'no EOF error OSD')
            pos=6140; poll(); assert(#reqs==requests,'no repeat request after probable EOF')
            toggle(); toggle(); assert(#reqs==requests,'resume retains EOF cache')
            pos=6000; events.seek(); poll(); assert(#reqs==requests+1 and reqs[#reqs].mode=='seek','earlier seek fetches again')
        else
            assert(#osd==notices+1 and text=='','non-EOF error remains visible')
            poll(); assert(#reqs==requests)
        end
        events['end-file']()
    end
    tail_case(6150,'twitch_comments_service',true)
    tail_case(7200,'twitch_comments_service',false)
    tail_case(nil,'twitch_comments_service',false)
    tail_case(6150,nil,false)
    duration=nil

end
local ok, err = pcall(check)
-- Optional artifact for checking libass layout, not part of plugin state.
local preview=io.open(tmp..'/overlay.ass-events','r')
if preview then local data=preview:read('*a'); preview:close(); if os.getenv('CHAT_TEST_PREVIEW') then local f=assert(io.open(os.getenv('CHAT_TEST_PREVIEW'),'w')); f:write(data); f:close() end end
for _,name in ipairs({'request.json','response.json','enabled','overlay.ass-events'}) do os.remove(tmp..'/'..name) end
os.remove(tmp)
assert(ok,err)
print('Overlay mock tests passed')
