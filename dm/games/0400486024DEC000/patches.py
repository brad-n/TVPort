# The Legend of Zelda: Ocarina of Time (0400486024DEC000): the rewriter's patches of this game's own code. dm/tools/patch_nso.py loads every profile's patches.py;
# MATCH_FRAME_STEP as described there ("Registered patches"). Patches of Nintendo SDK module builds are in dm/tools/sdk_patches.py
import bisect
import struct
from nso_asm import ADRP, B, BEQ
from nso_match import Function, MatchError, _relative, _signed

# The game's frame ratio. Once a frame the function at main+0x6e6be0 (v131072) divides its base rate (60.0, or 30.0 while bit 0 of [x21+0x24f] is set) by the int frame rate at
# [x21+0x2c8] (fdiv s8,s1,s0 at +0xe4) and hands the result to the time object (main+0x3b4e300: ratio at +0x10, 1 / ratio at +0x14, round(60 / ratio) at +0x1c), which the game
# steps by; the frame's own time never enters it, so a frame that takes two vsyncs at rate 60 plays at half speed. The stub gives the ratio the host's step instead: step × base / unit,
# the unit the ticks a second the host counts the step in (state +0x38: 120, written by the loader for this stub, so 2 / 3 / 4 ticks are 60 / 40 / 30 fps; 0, a page nothing wrote
# there, divides by 60: the division's value when the host keeps frames 60 / rate vsyncs), and counts the units stepped (+0x30). The ratio is a float, so 3 ticks (25 ms, 40 fps on a
# 120 Hz screen) are a ratio of 1.5 at base 60 and 0.75 at base 30. Until the host has decided a step, and at fps_target 0, the division runs.
# s0 and x16 / x17 are free there (s0 is written again on every path before it is read; the function uses neither x16 nor x17); s1 keeps the base rate.
# Lichii (a GPL emulator; only the fact was taken) found the division (its notes: main+0x6E6CC4, 60 / [x21+0x2C8])
frame_ratio = (   # after the ADRP of the state page into x16; the ADRP into x17 after the first 7 words (the add has read x17 then), a B back to the site + 4 after words 14 and 15
    0xb9400211,   # ldr w17,[x16]          target fps (0 = off)
    0x340001f1,   # cbz w17,orig (+15)
    0xb9402211,   # ldr w17,[x16,#0x20]    step
    0x340001b1,   # cbz w17,orig (+13)     not decided yet
    0x1e230220,   # ucvtf s0,w17
    0xf9401a10,   # ldr x16,[x16,#0x30]
    0x8b110210,   # add x16,x16,x17
    0xf9001a30,   # str x16,[x17,#0x30]    units stepped
    0x1e210808,   # fmul s8,s0,s1          step × base rate
    0xb9403a30,   # ldr w16,[x17,#0x38]    the step's ticks a second (0 = 60)
    0x35000050,   # cbnz w16,+2
    0x52800790,   # mov w16,#60
    0x1e230200,   # ucvtf s0,w16
    0x1e201908,   # fdiv s8,s8,s0          / the unit
    0x1e201828)   # orig: fdiv s8,s1,s0
def frame_step_at(ctx, at, rs=None):   # rs: optional render-scale override (frame_step reads ctx.found when anchored)
    here, emit, fs_site, fs_put, FS_STATE_OFF, base = ctx.here, ctx.emit, ctx.site, ctx.put, ctx.state, ctx.base
    site = base + at
    fs_site(site, '2818201e')   # fdiv s8,s1,s0
    start = here(); emit(ADRP(16, here(), FS_STATE_OFF))
    for w in frame_ratio[:7]: emit(w)
    emit(ADRP(17, here(), FS_STATE_OFF))
    for w in frame_ratio[7:14]: emit(w)
    emit(B(here(), site + 4))
    emit(frame_ratio[14]); emit(B(here(), site + 4))   # orig: fdiv s8,s1,s0; back
    fs_put(site, [B(site, start)], 'frame ratio: the host\'s step × base rate / its unit (state +0x38: 120 = ticks of 1/120 s, else 60) instead of base rate / the game\'s frame rate (state page target fps; 0 = the game\'s ratio)')
    ctx.capabilities.add('FRAME_STEP_120')   # takes its step in ticks of 1/120 s: the loader writes 120 at +0x38, and 40 fps (3 ticks) is offered
    dynamic_resolution(ctx)
    (rs or render_scale)(ctx)
    shadow_map(ctx)
    probe_interval(ctx)
    ground_mist(ctx)
    foliage(ctx)
    model_lod(ctx)
    shadow_cascades(ctx)




def frame_step(ctx):
    found = getattr(ctx, 'found', None) or {}
    frame_step_at(ctx, found.get('frame_off', 0xe4))

# The game's dynamic resolution (game__gfx__DynamicResolutionParam: LoadThreshold, ReduceCounterMax, IncreaseCounterMax and a list of levels, each a ResolutionReduceScale and a
# Priority; on v131072 levels 0..9 at 0.75..0.333 of 2048x1152, 1536x864 to 683x384). Its update (main+0x805aa0) reads the frame's GPU load (about 0.2 ms a unit) into +0x8, subtracts
# its small model of the fixed costs and divides the rest by the square of the current scale: it takes the rest of the frame's cost to grow with the pixel count, as on the Switch 2
# its constants were tuned for. The level function (main+0x8065e0) adds that back times each level's scale squared and returns the best level under the threshold (+0x10, 83 = about
# 16.4 ms). On Apple GPUs this game's cost hardly depends on the resolution (mesh, compute and the upscaler's fixed 2048x1152 dominate): 683x384 cost 14.3 ms and 1536x864 14.7 ms on
# an M4 Pro, yet at 683x384 the extrapolation put 1536x864 at about 300 units against the 83 it allows, so the controller sat at its floor for good (game note, Dynamic resolution).
# The stub replaces the level function. With DM_DYNAMIC_RESOLUTION 0 (the default; state +0x40 0) it returns 0: full resolution. With 1 it climbs on what was measured at each
# level, with no model of how the cost grows. The threshold is the game's at 60 fps; under a host frame rate target below 60 (state +0, DM_FPS_TARGET 30) it is scaled by
# 60 / target, the GPU time a frame of that rate has (83 → 166, about 32.8 ms at 30 fps), so the resolution only drops when the frame would miss the target the player chose.
# One level down when the load (+0x8) has been over the threshold for 8 calls in a row, and that level is marked as not fitting; one level
# up when the load fits and the level above was never measured, fitted when it was last measured, or was measured more than 600 calls (about 10 s at 60 fps, 20 s at 30) ago; else the current level
# (+0x174). Nothing is decided or recorded until a level has held 8 calls: the load is read a few frames late, so before that it may be the previous level's. The 8 calls over in a
# row keep a single slow frame, or the first frames at a new size (its render targets), from marking a level that fits (on the full library at level 1: one burst to 90 against loads
# of 77-80 at levels 2 and 1). The game's counters still pace the steps (down after ReduceCounterMax frames, up after IncreaseCounterMax); its level count (+0x1a0) is the floor.
# The memory is in the state page: +0x200 calls, +0x204 the last call's level, +0x208 calls at it, +0x20c calls over in a row, +0x210 the load measured at each level (16 floats),
# +0x250 the call it was measured at (0 = never). Run against a model of the update (a level moves after the stub asked 5 times up or 2 times down; the load two frames late): a load
# of 70 at every level climbs from the floor to full size in 9 steps, as does Ocarina's measured 72-80 with a spike every 37 frames and a burst after each change; a load that grows
# with the pixel count settles at the highest level that fits and tries the one above once per 600 calls; a scene that gets lighter climbs again, a heavier one steps down.
# The function is a leaf: x2..x11, x16, x17 and s0..s2 are free, w0 its only result (the original also stores its predicted cost at +0x18, which only it and the update's own
# decision read). The update's fingerprint is required too: +0x8 and +0x174 are its fields
drs_controller = (   # drs_stub.s, assembled with clang; x0 the controller, x16 the state page (the ADRP before it)
    0xb9404211, 0x35000071, 0x2a1f03e0, 0xd65f03c0,                                                   # off (state +0x40 0): level 0
    0xbd401001, 0xbd400202, 0x1e202048, 0x540000ed, 0x52a84e0a, 0x1e270140, 0x1e202040, 0x5400006a,   # threshold, × 60 / the target fps (state +0, a float) under 60
    0x1e200821, 0x1e221821,
    0xbd400800, 0xb9417402, 0xb941a003, 0x7100005f, 0x1a9fa042, 0x528001e9, 0x6b09005f, 0x1a89d042,   # load, level (0..15), count
    0xb9420204, 0x11000484, 0xb9020204, 0xb9420605, 0xb9420a06, 0x6b0200bf, 0x1a8617e6, 0xb9020602,   # calls + 1; calls at this level
    0xb9020a06,
    0x35000046, 0xb9020e1f, 0x91084207, 0x91094208, 0x710020df, 0x540003cb,                           # a new level: none over; under 8 calls: stay
    0x1e212000, 0x540001ad, 0xb9420e0b, 0x1100056b, 0xb9020e0b, 0x7100217f, 0x540002eb,               # over: under 8 in a row, stay
    0xbc2258e0, 0xb8225904, 0x51000469, 0x1100044a, 0x6b09015f, 0x1a89d140, 0xd65f03c0,               # 8 in a row: record it, down one (to the floor)
    0xb9020e1f, 0xbc2258e0, 0xb8225904, 0x34000182, 0x51000449, 0xb869590a, 0x340000ea, 0x4b0a008a,   # fits: record it; at 0 stay; the level above's record
    0x7109615f, 0x54000088, 0xbc6958e2, 0x1e212040, 0x5400006a, 0x2a0903e0, 0xd65f03c0,               # never, stale or fitting: up one
    0x2a0203e0, 0xd65f03c0)                                                                           # or stay


# Under a host render scale below 1.0 (state +0x10, float bits in 1..0x3f7fffff), return level 0 (the game's full size, which render_scale then multiplies) so
# DM_DYNAMIC_RESOLUTION=1 does not fight DM_RENDER_SCALE. Self-contained (no jump into drs_controller), emitted only when render_scale also matches
drs_render_scale_guard = (   # x16 the state page; w17, w2 free (same leaf contract as drs_controller)
    0xb9401211,   # ldr w17, [x16, #0x10]   the host render scale's bits (1.0 = the game's own size)
    0x340000d1,   # cbz w17, +6             unset (0): fall through to drs_controller
    0x52a7f002,   # mov w2, #0x3f800000     1.0
    0x6b02023f,   # cmp w17, w2
    0x54000062,   # b.hs +3                 1.0 or more, negative, or NaN: fall through to drs_controller
    0x2a1f03e0,   # mov w0, wzr             level 0
    0xd65f03c0)   # ret


def dynamic_resolution(ctx):
    here, emit, fs_site, fs_put, FS_STATE_OFF = ctx.here, ctx.emit, ctx.site, ctx.put, ctx.state
    site = ctx.others.get('dynamic resolution')
    if site is None or ctx.others.get('dynamic resolution update') is None: return   # not both found in this build (a red line from the locator): the game's own dynamic resolution
    fs_site(site, '017c40bd')   # ldr s1,[x0,#0x7c]
    has_render_scale = ctx.others.get('render scale') is not None
    start = here(); emit(ADRP(16, here(), FS_STATE_OFF))
    if has_render_scale:
        for w in drs_render_scale_guard: emit(w)
    for w in drs_controller: emit(w)
    why = ('dynamic resolution level: 0 (full resolution) also under a render scale below 1.0, or with state +0x40 (DM_DYNAMIC_RESOLUTION) a climb on the load measured at each level'
           if has_render_scale else
           'dynamic resolution level: 0 (full resolution), or with state +0x40 (DM_DYNAMIC_RESOLUTION) a climb on the load measured at each level')
    fs_put(site, [B(site, start)], why)
    ctx.capabilities.add('DYNAMIC_RESOLUTION')


# Render scale (DM_RENDER_SCALE, state +0x10, dm/host/loader.c): the 3D views at that fraction of the game's own size, the dynamic resolution held at its top level (as Tears of the
# Kingdom's and Breath of the Wild's). The views' sizes come from the scale the engine stores at +0xd48 of its view-size update (str s0,[x20,#0xe5c]; v131072 main+0x31d3200, found by
# its fingerprint; the only float store to #0xe5c in main): the level's ResolutionReduceScale (0.75 at the top level) normalized by [x20+0xe58]/[x20+0xe50]. That store and the size
# loop after it (+0xdd8, which clears the "scale changed" bit 3 of [x20+0xe2c]) run only in a frame where the dynamic-resolution update (main+0x805aa0, which always returns the
# level's float scale in w0) answers status 0, a new scale: at a steady frame rate it answers status 2, so a stub at the store alone changes nothing until the game comes under load.
# Two stubs: at the update's answer (+0xce4, ubfx of its status byte) a host scale in (0.0, 1.0) whose last stored value (state +0x290, private area after drs_controller) does not
# match [x20+0xe5c] makes any non-1 status 0 so that frame recomputes the sizes (and re-applies if [x20+0xe5c] is ever reset); at the store (+0xd48) the scale is
# computed again with the host's scale in place of the level's ratio and recorded at state +0x290 (fork: upstream multiplies by both, so 0.5 drew 732x412 where the setting has always meant 960x540). The level stub above returns level 0 under such a scale, so the size is fixed; 1.0 (the loader's default) runs the
# game's own code. Registers and flags are preserved except x8 (the status read next) and s0 (stored, dead after +0xd48: reloaded at +0xd84).
# 1.1.3 (main+0x31a72a0, 0xfc4 bytes) has the same function with its argument kept on the stack instead of in w22, and x22 where x23 was: eight bytes less before
# these sites, the same words at +0xcdc and +0xd40 there (render_scale_113)
def _bcond(frm, to, cond): return 0x54000000 | (((to - frm) >> 2) & 0x7ffff) << 5 | cond
def _cbz_w(frm, to, rt): return 0x34000000 | (((to - frm) >> 2) & 0x7ffff) << 5 | rt


def render_scale_status_body(state_adrp, reg=20, field=0xe5c):   # 19 words; state_adrp is word 4 (ADRP x16, state) or MOV x16, x1 in unit tests
    at = lambda k: 4 * k
    return (
        0xd3609c08,                       # ubfx x8,x0,#32,#8      the original
        0xa9be47f0,                       # stp x16,x17,[sp,#-32]!
        0xd53b4210,                       # mrs x16,nzcv
        0xf9000bf0,                       # str x16,[sp,#16]
        state_adrp,                       # x16 = state page
        0xb9401211,                       # ldr w17,[x16,#0x10]    the host scale's bits
        _cbz_w(at(6), at(16), 17),        # cbz w17,done           unset
        0x53177e31,                       # lsr w17,w17,#23        sign + exponent (< 0x7f iff positive finite < 1.0)
        0x7101fe3f,                       # cmp w17,#0x7f
        _bcond(at(9), at(16), 0x2),       # b.hs done              1.0 or more, negative or NaN: the game's own
        0xb9429210,                       # ldr w16,[x16,#0x290]   last scaled value stored to [x<reg>,#<field>]
        0xb9400011 | ((field // 4) << 10) | (reg << 5),   # ldr w17,[x<reg>,#<field>]  current view scale
        0x6b11021f,                       # cmp w16,w17
        _bcond(at(13), at(16), 0x0),      # b.eq done              already applied and intact
        0x7100051f,                       # cmp w8,#1
        0x1a9f0108,                       # csel w8,w8,wzr,eq      keep status 1; any other status -> 0 (recompute sizes)
        0xf9400bf0,                       # done: ldr x16,[sp,#16]
        0xd51b4210,                       # msr nzcv,x16
        0xa8c247f0)                       # ldp x16,x17,[sp],#32


def render_scale_store_body(state_adrp, reg=20, field=0xe5c):   # 19 words; state_adrp is word 2 (ADRP x16, state) or MOV x16, x1 in unit tests
    at = lambda k: 4 * k
    return (
        0xadbf7ffe,                       # stp q30,q31,[sp,#-32]!
        0xa9bf47f0,                       # stp x16,x17,[sp,#-16]!
        state_adrp,                       # x16 = state page
        0xd53b4211,                       # mrs x17,nzcv
        0xbd40121e,                       # ldr s30,[x16,#0x10]    the host scale
        0x1e2023c8,                       # fcmp s30,#0.0
        _bcond(at(6), at(15), 0xd),       # b.le original          unset, negative or NaN
        0x1e2e101f,                       # fmov s31,#1.0
        0x1e3f23c0,                       # fcmp s30,s31
        _bcond(at(9), at(15), 0xa),       # b.ge original          1.0 or more
        0xbd400000 | (((field - 4) // 4) << 10) | (reg << 5),            # ldr s0,[x<reg>,#<field>-4]    the engine's own form, [+0xe58] x ratio / [+0xe50],
        0x1e3e0800,                       # fmul s0,s0,s30         with the host's scale in place of the level's ratio
        0xbd400000 | (((field - 0xc) // 4) << 10) | (reg << 5) | 31,     # ldr s31,[x<reg>,#<field>-12]
        0x1e3f1800,                       # fdiv s0,s0,s31
        0xbd029200,                       # str s0,[x16,#0x290]    applied value (checked by the status stub)
        0xbd000000 | ((field // 4) << 10) | (reg << 5),   # original: str s0,[x<reg>,#<field>]
        0xd51b4211,                       # msr nzcv,x17
        0xa8c147f0,                       # ldp x16,x17,[sp],#16
        0xacc17ffe)                       # ldp q30,q31,[sp],#32


def render_scale(ctx):
    here, emit = ctx.here, ctx.emit
    fn = ctx.others.get('render scale')
    if fn is None: return   # not found in this build: the game's own sizes
    found = getattr(ctx, 'found', None) or {}
    status_off, store_off, reg, field = found.get('render_scale', (0xce4, 0xd48, 20, 0xe5c))
    status, store = fn + status_off, fn + store_off
    store_word = 0xbd000000 | ((field // 4) << 10) | (reg << 5)
    ctx.site(status, '089c60d3')   # ubfx x8,x0,#32,#8: the update's status byte
    s = here()
    for w in render_scale_status_body(ADRP(16, s + 4 * 4, ctx.state), reg, field): emit(w)
    emit(B(here(), status + 4))
    ctx.put(status, [B(status, s)], 'dynamic-resolution status: a host render scale not yet stored asks for new 3D sizes (state +0x10)')
    ctx.site(store, struct.pack('<I', store_word).hex())   # str s0,[x<reg>,#<field>]
    s = here()
    for w in render_scale_store_body(ADRP(16, s + 4 * 2, ctx.state), reg, field): emit(w)
    emit(B(here(), store + 4))
    ctx.put(store, [B(store, s)], '3D view scale = the host render scale below 1.0 (1.0 = the game\'s own)')
    ctx.render_scale = 1


# ---------- Structural locators (survive updates that move code, spill registers or change callees) ----------
_s0_regs = {'s0', 'd0', 'q0', 'v0', 'b0', 'h0'}


def _find_word(img, te, word):
    pat = struct.pack('<I', word)
    out, pos = [], 0
    while True:
        i = img.find(pat, pos, te)
        if i < 0: return out
        if i % 4 == 0: out.append(i)
        pos = i + 4


def _enclosing_fn(starts, functions, addr):
    i = bisect.bisect_right(starts, addr) - 1
    if i < 0: return None
    s = starts[i]
    return s if addr < functions[s] else None


def _reg_dead_after(fn, start_off, regs, *, kill_on_bl=True):
    """True when no intra-function path from start_off reads any register in regs before overwriting it, calling bl (if caller-saved), or returning."""
    ops = fn._decoded()
    n = len(ops)
    seen, stack = set(), [start_off // 4]
    while stack:
        i = stack.pop()
        if i in seen or not 0 <= i < n: continue
        seen.add(i)
        op = ops[i]
        try: rd, wr = op.regs_access()
        except Exception as e: raise MatchError(f'cannot read registers at {op.address:#x}: {e}') from e
        if {op.reg_name(r) for r in rd} & regs: return False
        if {op.reg_name(r) for r in wr} & regs: continue
        mn = op.mnemonic
        if mn in ('ret', 'retaa', 'retab') or (kill_on_bl and mn == 'bl'): continue
        if mn in ('br', 'blr'): return False
        br = _relative(fn.words[i])
        if br:
            tgt = (op.address + br[1] - fn.start) // 4
            if mn == 'b':
                if not 0 <= tgt < n: return False
                stack.append(tgt)
            else:
                if 0 <= tgt < n: stack.append(tgt)
                stack.append(i + 1)
        else:
            stack.append(i + 1)
    return True


def _s0_dead_after(fn, start_off):
    """True when no intra-function path from start_off reads s0/d0/q0/v0 before overwriting it, calling bl, or returning."""
    return _reg_dead_after(fn, start_off, _s0_regs)


def _callers_of(module, target):
    """{fn_start: [bl_offset_in_fn, ...]} for every verified unwind function that directly calls target."""
    words = module.text
    out = {}
    for start, end in module.functions.items():
        for i in range(start // 4, end // 4):
            w = words[i]
            if w & 0xfc000000 != 0x94000000: continue
            if 4 * i + _signed(w & 0x3ffffff, 26) * 4 == target:
                out.setdefault(start, []).append(4 * i - start)
    return out


def _locate_frame_ratio(module, starts):
    """Locate the game's frame-ratio division (fcsel s1,s1,s2,eq; fdiv s8,s1,s0) and check constants and free registers."""
    hits = []
    for addr in _find_word(module.image, module.text_end, 0x1e201828):   # fdiv s8, s1, s0
        start = _enclosing_fn(starts, module.functions, addr)
        if start is None: continue
        fn = Function(module, start, [])
        idx = (addr - start) // 4
        if idx < 8: continue
        words = fn.words
        if 0x1e220c21 not in words[max(0, idx - 4):idx]: continue   # fcsel s1, s1, s2, eq
        win = words[max(0, idx - 24):idx]
        if 0x1e27d002 not in win or 0x5e21d800 not in win: continue   # fmov s2, #30.0; scvtf s0, s0
        # 60.0f loaded into s1 via mov wR, #0x42700000; fmov s1, wR
        has_60 = any(
            (w & 0xffffffe0) == 0x52a84e00
            and any(u == (0x1e270001 | ((w & 31) << 5)) for u in win[k + 1:k + 5])
            for k, w in enumerate(win)
        )
        if not has_60: continue
        # ldr s0, [xB, #0x2c8] and ldrb wF, [xB, #0x24f]; tst wF, #1 on the same base register xB
        bases = {(w >> 5) & 31 for w in win if (w & 0xfffffc1f) == 0xbd42c800}
        has_flag = any(
            (w & 0xfffffc00) == 0x39493c00 and ((w >> 5) & 31) in bases
            and any(u == (0x7200001f | ((w & 31) << 5)) for u in win[k + 1:])
            for k, w in enumerate(win)
        )
        if not has_flag: continue
        if fn.uses({'x16', 'x17'}):
            raise MatchError(f'frame ratio at {start:#x} uses x16/x17')
        if not _s0_dead_after(fn, (idx + 1) * 4):
            raise MatchError(f'frame ratio at {start:#x}+{idx * 4:#x} reads s0 after fdiv')
        hits.append((start, idx * 4))
    if len(hits) != 1:
        raise MatchError(f'{len(hits)} frame-ratio functions match (need exactly one)')
    return hits[0]


def _locate_drs(module):
    """Locate the dynamic-resolution leaf level function and its unique twice-calling update function."""
    hits = []
    for start, end in module.functions.items():
        if end - start < 0x100 or end - start > 0x600: continue
        if struct.unpack_from('<I', module.image, start)[0] != 0xbd407c01: continue   # ldr s1, [x0, #0x7c]
        fn = Function(module, start, [])
        ws = fn.words
        if any((w & 0xfc000000) == 0x94000000 for w in ws) or 0xd65f03c0 not in ws: continue   # must be a leaf returning via ret
        if not (any((w & 0xffffffe0) == 0xbd401000 for w in ws)      # ldr s?, [x0, #0x10] (threshold)
                and any((w & 0xffffffe0) == 0xb941a000 for w in ws)  # ldr w?, [x0, #0x1a0] (level count)
                and any((w & 0xffffffe0) == 0xbd40a800 for w in ws)):
            continue
        callers = _callers_of(module, start)
        if len(callers) != 1: continue
        (du_start, call_offs), = callers.items()
        if len(call_offs) != 2: continue
        du = Function(module, du_start, [])
        du_ws = du.words
        # Controller this saved from x0 into a callee-saved register xR (mov xR, x0)
        this_regs = [w & 31 for w in du_ws[:24] if (w & 0xffffffe0) == 0xaa0003e0 and 19 <= (w & 31) <= 28]
        ok = any(
            any((w & 0xffffffe0) == (0xbd000800 | (r << 5)) for w in du_ws)       # str s?, [xR, #0x8] (load)
            and any((w & 0xffffffe0) == (0xbd001000 | (r << 5)) for w in du_ws)   # str s?, [xR, #0x10] (threshold)
            and any((w & 0xffffffe0) == (0xb9417400 | (r << 5)) for w in du_ws)   # ldr w?, [xR, #0x174] (level)
            and any((w & 0xffffffe0) == (0xb9017400 | (r << 5)) for w in du_ws)   # str w?, [xR, #0x174]
            for r in this_regs
        )
        if ok: hits.append((start, du_start))
    if len(hits) != 1:
        raise MatchError(f'{len(hits)} dynamic-resolution pairs match (need exactly one)')
    return hits[0]


def _locate_render_scale(module, du_start):
    """Locate the view-size update calling drs_update, its status ubfx and its final scale store [xR, #field]."""
    callers = _callers_of(module, du_start)
    if len(callers) != 1:
        raise MatchError(f'{len(callers)} callers of dynamic-resolution update {du_start:#x} (need exactly one)')
    (rs_start, call_offs), = callers.items()
    if len(call_offs) != 1:
        raise MatchError(f'render-scale function {rs_start:#x} calls dynamic-resolution update {len(call_offs)} times (need 1)')
    fn = Function(module, rs_start, [])
    ws = fn.words
    status_idx = call_offs[0] // 4 + 1
    if status_idx >= len(ws) or ws[status_idx] != 0xd3609c08:   # ubfx x8, x0, #32, #8
        raise MatchError(f'render-scale function {rs_start:#x} lacks ubfx x8,x0,#32,#8 after update call')
    hi = min(len(ws), status_idx + 0x28)
    win = ws[status_idx + 1:hi]
    if 0x1e2c1000 not in win or 0x1e2d1001 not in win or 0x1e270000 not in win:   # 0.5f, 0.75f, fmov s0, w0
        raise MatchError(f'render-scale function {rs_start:#x} lacks expected scale constants after status')
    stores = []
    for i in range(status_idx + 5, hi):
        w0, w1, w2, w3, w4 = ws[i - 4], ws[i - 3], ws[i - 2], ws[i - 1], ws[i]
        if w1 != 0x1e200820 or w3 != 0x1e211800: continue               # fmul s0, s1, s0; fdiv s0, s0, s1
        if (w0 & 0xffc0001f) != 0xbd400001 or (w2 & 0xffc0001f) != 0xbd400001: continue   # ldr s1, [xR, #a/#b]
        reg = (w0 >> 5) & 31
        if not 19 <= reg <= 28 or ((w2 >> 5) & 31) != reg: continue
        if (w4 & 0xffc003ff) != (0xbd000000 | (reg << 5)): continue     # str s0, [xR, #field]
        field = ((w4 >> 10) & 0xfff) * 4
        if field < 0x4000: stores.append((i * 4, reg, field))
    if len(stores) != 1:
        raise MatchError(f'render-scale function {rs_start:#x} has {len(stores)} scale stores (need 1)')
    store_off, reg, field = stores[0]
    status_off, store_idx = status_idx * 4, store_off // 4
    for i, w in enumerate(ws):
        if status_idx <= i < store_idx:
            continue
        br = _relative(w)
        if br and status_off < i * 4 + br[1] <= store_off:
            raise MatchError(f'render-scale function {rs_start:#x} enters status..store window at +{i * 4 + br[1]:#x}')
    base_regs = {f'x{reg}', f'w{reg}'}
    for op in fn._decoded()[status_idx + 1:store_idx]:
        try:
            _, wr = op.regs_access()
        except Exception as e:
            raise MatchError(f'cannot read registers at {op.address:#x}: {e}') from e
        if {op.reg_name(r) for r in wr} & base_regs:
            raise MatchError(f'render-scale function {rs_start:#x}+{op.address - rs_start:#x} overwrites x{reg}')
    if not _s0_dead_after(fn, store_off + 4):
        raise MatchError(f'render-scale function {rs_start:#x}+{store_off:#x} reads s0 after scale store')
    return rs_start, (status_off, store_off, reg, field)


def locate_ocarina(module):
    starts = sorted(module.functions)
    fr_start, fr_off = _locate_frame_ratio(module, starts)
    dl_start, du_start = _locate_drs(module)
    rs_start, rs_info = _locate_render_scale(module, du_start)
    found = {'frame_off': fr_off, 'render_scale': rs_info}
    others = {'dynamic resolution': dl_start, 'dynamic resolution update': du_start, 'render scale': rs_start}
    return fr_start, found, others


def cbz_w(frm, to, rt):
    off = to - frm
    assert -(1 << 20) <= off < (1 << 20) and off % 4 == 0
    return 0x34000000 | (((off >> 2) & 0x7FFFF) << 5) | rt


def cbnz_w(frm, to, rt):
    return cbz_w(frm, to, rt) | 0x01000000


def shadow_map(ctx):   # fork: v131072's own addresses (every site asserts its bytes); a rule's function at another offset (another build) gets none
    if ctx.base != 0x6e6be0: return
    here, emit = ctx.here, ctx.emit
    # Static shadow map size (state +0xa0, u32 pixels written by the loader: DM_SHADOW_MAP_SIZE, 0 = the game's). The game keeps two depth textures (format 0x5a, Depth16) for its static
    # depth shadows, the samplers cSamplerFineStaticDepthShadow / cSamplerCoarseStaticDepthShadow: a fine one of 12288x12288 (296 MB of the graphics memory on tvOS) and a coarse one of
    # 4096x4096. Both sizes are literals, not the StaticSdwWidth parameter (4096 in Main.gsys__ModelSceneConfigParam, read into the config at +0x548). The fine one is made at
    # main+0xc30c24 / main+0xc30c2c (width and height of the texture info of the function at main+0xc30870) and once more at main+0x344d78 (the call main+0xc2f3f0, which makes a render
    # target of one size for both sides); the stubs put the host's size in place of the literal, so the game itself allocates the smaller texture and sizes its viewports from it. Each
    # stub clobbers only the register the displaced mov wrote. No other 0x3000 / 12288.0 / 1/12288 literal belongs to the map (searched in the whole of main's code)
    for site, rd in ((0xc30c24, 3), (0xc30c2c, 4), (0x344d78, 3)):
        ctx.site(site, (0x52860000 | rd).to_bytes(4, 'little').hex())   # mov wN,#0x3000
        start = here()
        emit(ADRP(rd, here(), ctx.state))
        emit(0xb940a000 | (rd << 5) | rd)   # ldr wN,[xN,#0xa0]     the host's size
        emit(cbnz_w(here(), here() + 8, rd))   # set: keep it
        emit(0x52860000 | rd)   # mov wN,#0x3000        the game's own
        emit(B(here(), site + 4))
        ctx.put(site, [B(site, start)], 'static shadow map size = the host size (0 = the game\'s 12288)')


# Reflection probe interval (state +0xa8, u32 written by the loader: DM_REFLECTION_INTERVAL, 0 or 1 = the game's): a quality trade for slower GPUs. The scene's cube map
# scheduler (main+0x33d6a0 on v131072; its draw main+0x268d10) keeps per probe slot (0x1c0 bytes, at [+0xef0], [+0xee8] of them) the faces done (s8 +0x1b8) and the faces to have
# done after this frame (s8 +0x1b9). Once a frame it hands out a budget of faces, [+0x268] in all and at most the byte [+0xb] per slot (1; 7 for a few frames after a scene
# change, main+0x334390): target = min(done + min([+0xb], budget left), 7). The draw renders faces done..target-1 (each a 128x128 scene render of about 220 draws); at 7 it runs
# the filter chain (main+0x84e790: 7 mips, two 6-target passes each) and the slot is released two calls later. On the balcony: a face on each of 6 frames, the filter on the 7th,
# one idle frame. The stub replaces the budget load: on frames whose number (state +0xac, the host's present count) is not a multiple of the interval the budget is 0, so no
# slot moves (target = done: no face, no filter). The cycle stretches to about 7 x interval frames; what a probe shows lags its surroundings that much longer. w9 is dead at the
# site (its next instruction loads it); x16 / x17 appear nowhere in the function
def probe_interval(ctx):
    base = ctx.others.get('probe scheduler')
    if base is None: return   # not found in this build (a red line from the locator): the game's own schedule
    here, emit = ctx.here, ctx.emit
    site = base + 0x90
    ctx.site(site, '6a6a42b9')   # ldr w10,[x19,#0x268]
    start = here()
    emit(0xb9426a6a)   # ldr w10,[x19,#0x268]   the original: the frame's face budget
    emit(ADRP(16, here(), ctx.state))
    emit(0xb940aa11)   # ldr w17,[x16,#0xa8]    the interval
    back = here() + 4 * 8
    emit(cbz_w(here(), back, 17))   # 0: the game's own
    emit(0x7100063f)   # cmp w17,#1
    emit(BEQ(here(), back))   # 1: every frame
    emit(0xb940ae10)   # ldr w16,[x16,#0xac]    frames presented
    emit(0x1ad10a09)   # udiv w9,w16,w17
    emit(0x1b11c129)   # msub w9,w9,w17,w16     frame % interval
    emit(cbz_w(here(), back, 9))   # the interval's frame: the game's budget
    emit(0x5280000a)   # mov w10,#0             other frames: no face
    assert here() == back
    emit(B(here(), site + 4))
    ctx.put(site, [B(site, start)], 'reflection probe faces only on every Nth frame (state +0xa8, DM_REFLECTION_INTERVAL; 0 or 1 = every frame, the game\'s)')
    ctx.capabilities.add('REFLECTION_INTERVAL')


# Ground mist (state +0xa4, u32 written by the loader: DM_GROUND_MIST=off, 1; 0 = the game's): a quality trade for slower GPUs. The mist over Kokiri Forest's floor is a fluid
# volume: agl's eularian_fluid_simulation computes it (about 80 dispatches a frame, 0.24 ms on a Mac mini M2 Pro) and its drawer (main+0x26b110 on v131072, called from the
# scene's draw at main+0x642ee0 with [scene+0xb80]) draws its own half-size depth (three passes), then ray-marches the volume in one task / mesh draw (fragment shader
# 5ad65c0eefd09c7f, 1.8 ms at 480x270 on the Mini) into the half-size translucent effects targets, which the effects pass cleared and the next draws add to; the drawer off saves
# about 2.2 ms a frame there. It returns at once unless its byte +0x18 is 1; the stub makes it read 0 when the mist is off. The simulation still runs: Foliage, Model and FoliageShader shaders sample its velocity (cFluidSimulationVelocity), so grass keeps moving with it.
# The draw adds into targets that are cleared and shared every frame, so it cannot run at half rate or a lower resolution on its own: off is the one level. x16 / x17
# appear nowhere in the function
def ground_mist(ctx):
    base = ctx.others.get('fluid draw')
    if base is None: return   # not found in this build: the game's mist
    here, emit = ctx.here, ctx.emit
    site = base + 0x24
    ctx.site(site, '08604039')   # ldrb w8,[x0,#0x18]
    start = here()
    emit(0x39406008)   # ldrb w8,[x0,#0x18]     the original: the drawer's enabled byte
    emit(ADRP(16, here(), ctx.state))
    emit(0xb940a611)   # ldr w17,[x16,#0xa4]    1 = off
    back = here() + 4 * 2
    emit(cbz_w(here(), back, 17))
    emit(0x52800008)   # mov w8,#0              off: the drawer reads as disabled
    assert here() == back
    emit(B(here(), site + 4))
    ctx.put(site, [B(site, start)], 'fluid volume draw (ground mist) skipped (state +0xa4, DM_GROUND_MIST=off; 0 = the game\'s)')
    ctx.capabilities.add('GROUND_MIST')


# Foliage off (state +0xb0, u32 written by the loader: DM_FOLIAGE=off, 1; 0 = the game's): a quality trade for slower GPUs. Grass, ferns, clover, the moss fur on logs and the
# other ground cover are game::foliage, one module (its singleton at main+0x4e22540 on v131072; Pack/Foliage.pack, a 248 MB "Foliage Scene Heap") with a class per model type
# (Turf, Turf1, Moss, Frost, Forest, Stone, Leaf, Flower, impostors ...), whose slot 8 says whether that type is on: the module's per-frame calc, the render list, the draws and
# the GPU calc node (main+0x2710a0, the FoliageShader compute) all ask it. The grass is drawn by the turf draw lists (main+0x2c022a0 / main+0x2c02820: task 99280b7b, mesh
# eb021183, fragment 087ef21b) and per-draw callbacks of the generic model renderer. The game turns parts of it off itself: timeline commands set the module's bytes +0x141
# (grass: the draw lists and the callbacks return before drawing) and +0x142 (the forest), and its debug word +0x2b0 has a hide bit per type in +0x2b1 (bit 0 Turf / Turf1,
# 1 Moss / Frost, 2 Stone, 3 Forest; 0 in play, read and never written). The stub, at the entry of the module's per-frame calc (main+0x2c00a40, slot 6 of its vtable: x0 is the
# module; x9..x11, x16 and x17 are free at a function's entry), sets both bytes and the four hide bits every frame while the option is on, so the game's own checks skip the
# foliage draws, the per-type calc and the foliage compute (FoliageShader f85fe649 and its siblings) from then on, whatever its timelines set. 2 (diagnostics only; the loader
# never writes it) clears them again, for an A/B inside one run. Nothing else reads the foliage outputs: the fluid simulation the grass samples runs on, and grass cutting is
# its own module (main+0x563d90)
def foliage(ctx):
    base = ctx.others.get('foliage calc')
    if base is None: return   # not found in this build: the game's foliage
    here, emit = ctx.here, ctx.emit
    ctx.site(base, '083040b9')   # ldr w8,[x0,#0x30]
    start = here()
    emit(0xb9403008)   # ldr w8,[x0,#0x30]      the original: the module's flags
    emit(ADRP(16, here(), ctx.state))
    emit(0xb940b211)   # ldr w17,[x16,#0xb0]    1 = off
    back = here() + 4 * 11
    emit(cbz_w(here(), back, 17))   # 0: the game's own
    for w in (0x7100063f,   # cmp w17,#1
              0x1a9f17e9,   # cset w9,eq           1 = off, 2 = on again (diagnostics)
              0x39050409,   # strb w9,[x0,#0x141]  grass off (the game's own)
              0x39050809,   # strb w9,[x0,#0x142]  forest off (the game's own)
              0xb942b00a,   # ldr w10,[x0,#0x2b0]
              0x12146d4a,   # and w10,w10,#0xfffff0ff
              0x4b0903eb,   # neg w11,w9
              0x12180d6b,   # and w11,w11,#0xf00   the hide bits of Turf / Turf1, Moss / Frost, Stone, Forest
              0x2a0b014a,   # orr w10,w10,w11
              0xb902b00a):  # str w10,[x0,#0x2b0]
        emit(w)
    assert here() == back
    emit(B(here(), base + 4))
    ctx.put(base, [B(base, start)], 'foliage off: the module\'s grass / forest disables and type hide bits set each frame (state +0xb0, DM_FOLIAGE=off; 0 = the game\'s)')
    ctx.capabilities.add('FOLIAGE')


# Model level of detail (state +0xb4, float written by the loader: DM_MODEL_LOD, above 1 up to 8; 0 = the game's): a quality trade for slower GPUs. Each model picks its mesh level once a
# frame from its level data (model +0x78 → +0x18) and the graphics module's settings (the object of the frame update main+0x31d3200), in one of two ways:
#  - by size on screen: the model's projected size (a fraction of the screen height) x 1080 (the module's +0x1510, a constant: the game's own render size never enters) is divided
#    by the level scale of its kind (+0x1518[kind]) x the module's pixel scale (+0x1514, which the timeline command OneshotSetPixelScaleForModelLod sets), and the level is the
#    first whose threshold (level data +0x48[i]) that size still reaches. The stubs multiply that divisor by the host's factor, so a model takes each lower level at 1/factor
#    of the size on screen it took it at, as if it were that many times farther away;
#  - by distance: the module's start distance coefficient (+0xd90: ModelLodParam's LodStartDistCoefForHandheld, 0.8, or ForConsole, 1.0, which the frame update copies by the
#    operation mode) scales the level data's start distance (+0x40); the stubs divide the coefficient by the factor, so the lower levels start that many times nearer, as
#    handheld mode already does at 0.8.
# The choice is written out five times: three inlined copies in the model scene's per-model calc (main+0x7bb80 on v131072, its callers main+0x795a0 and main+0x798a0; the
# copies the game ran on Link's balcony, about 55 choices by size and 24 by distance a frame, counted by diagnostic stubs), and the module's own level function (its vtable's
# main+0x31d48b0) with main+0x31d4d80, the caller that inlines it when the slot holds it (neither ran there). Sites and the registers each stub may use:
#  - the calc's size copies: ldr s3,[x20,#0x1514] (the pixel scale) x the factor; s4 and x11 are written by the next two instructions before anything reads them;
#  - the calc's distance copies: ldr s4,[x20,#0xd90] / the factor; s5 and x8 are written by the next instructions before anything reads them, and the flags of the fcmp before the
#    site, which an fcsel after it reads, are left alone (cbz, fmov and fdiv set none);
#  - the level function and its caller: fmul s3,s4,s3 (scale x pixel scale) x the factor and ldr s5,[xN,#0xd90] / the factor; s4 is dead after the fmul, and s7, x16 and x17
#    appear nowhere before their next write in either function; no flags are live there.
# The levels are chosen for 1080 lines whatever size the game renders (864 at its full size, 432 at DM_RENDER_SCALE=0.5), so at 0.5 a factor of 2.5 gives about the
# triangles a pixel the game has at its full size. Apple GPUs shade a 2x2 quad for every pixel a triangle touches, so thin and small triangles cost fragment work too: the
# Great Deku Tree's beard of hanging roots is most of its pass
model_calc_size, model_calc_distance = (0x26c4, 0x8a80, 0xabe4), (0x34a0, 0x91bc, 0xb9c4)   # in the model scene calc: its three copies of the choice
def model_lod(ctx):
    calc, func, inline = ctx.others.get('model calc'), ctx.others.get('model lod'), ctx.others.get('model lod inline')
    if calc is None or func is None or inline is None: return   # not all found in this build: the game's own level of detail
    here, emit = ctx.here, ctx.emit
    def stub(site, original, words, reason):   # the original instruction, then the words (which end at the point the factor is 0 jumps to), then back
        ctx.site(site, original.to_bytes(4, 'little').hex())
        start = here()
        emit(original)
        for w in words(here()): emit(w)
        emit(B(here(), site + 4))
        ctx.put(site, [B(site, start)], reason)
    for off in model_calc_size:
        stub(calc + off, 0xbd551683,   # ldr s3,[x20,#0x1514]   the module's pixel scale
             lambda at: [ADRP(11, at, ctx.state),
                         0xb940b56b,   # ldr w11,[x11,#0xb4]   the factor (float bits)
                         cbz_w(at + 8, at + 20, 11),   # 0: the game's own
                         0x1e270164,   # fmov s4,w11
                         0x1e240863],   # fmul s3,s3,s4        the pixel scale x the factor
             'model level by size on screen (model scene calc): the pixel scale x the host factor (state +0xb4, DM_MODEL_LOD; 0 = the game\'s)')
    for off in model_calc_distance:
        stub(calc + off, 0xbd4d9284,   # ldr s4,[x20,#0xd90]   the start distance coefficient
             lambda at: [ADRP(8, at, ctx.state),
                         0xb940b508,   # ldr w8,[x8,#0xb4]
                         cbz_w(at + 8, at + 20, 8),
                         0x1e270105,   # fmov s5,w8
                         0x1e251884],   # fdiv s4,s4,s5        the coefficient / the factor
             'model level by distance (model scene calc): the start distance coefficient / the host factor (state +0xb4, DM_MODEL_LOD; 0 = the game\'s)')
    for base, size_site, dist_site, module in ((func, 0x14c, 0x1e4, 21), (inline, 0x228, 0x2a4, 19)):
        stub(base + size_site, 0x1e230883,   # fmul s3,s4,s3   the level's scale x the pixel scale
             lambda at: [ADRP(16, at, ctx.state),
                         0xb940b611,   # ldr w17,[x16,#0xb4]
                         cbz_w(at + 8, at + 20, 17),
                         0x1e270224,   # fmov s4,w17
                         0x1e240863],   # fmul s3,s3,s4
             'model level by size on screen (level function): the divisor x the host factor (state +0xb4, DM_MODEL_LOD; 0 = the game\'s)')
        stub(base + dist_site, 0xbd4d9005 | (module << 5),   # ldr s5,[x21 or x19,#0xd90]
             lambda at: [ADRP(16, at, ctx.state),
                         0xb940b611,   # ldr w17,[x16,#0xb4]
                         cbz_w(at + 8, at + 20, 17),
                         0x1e270227,   # fmov s7,w17
                         0x1e2718a5],   # fdiv s5,s5,s7
             'model level by distance (level function): the start distance coefficient / the host factor (state +0xb4, DM_MODEL_LOD; 0 = the game\'s)')
    ctx.capabilities.add('MODEL_LOD')

# Shadow cascades (state +0xb8, u32 written by the loader: DM_SHADOW_CASCADES, 1 or 2; 0 = the game's): a quality trade for slower GPUs. The dynamic depth shadow of the sun is
# a cascade of depth maps (1000x1000 Depth16 each on the Apple TV's run 18, one pass a cascade); their number is gsys ModelSceneConfigParam's DepthShadowCascadeNum0 (3 in
# /gsys/ModelSceneConfigParam/Main; its splits DepthShadowNear00..03 2, 32, 64, 200 m). The parameter binder (main+0x35667c0 on v131072) reads each key from the file into its
# field as it visits it; the stub, right after the visit of DepthShadowCascadeNum0 (field +0x394), lowers the value to the host's, so the shadow setup made from the parameters
# has fewer cascades: the nearest ones are kept, and shadows end at the last kept split. Read once, when the parameters load (at boot), so it cannot change in a running game.
# x8 and x9 are written again by the binder before they are read, and the stub ends on the original cmp, so the flags are the binder's
def shadow_cascades(ctx):
    base = ctx.others.get('scene config binder')
    if base is None: return   # not found in this build: the game's cascades
    here, emit = ctx.here, ctx.emit
    site = base + 0x2408
    ctx.site(site, '1f040071')   # cmp w0,#1   after the visit of DepthShadowCascadeNum0
    start = here()
    emit(0xb9439689)   # ldr w9,[x20,#0x394]   the cascades the file gave
    emit(ADRP(8, here(), ctx.state))
    emit(0xb940b908)   # ldr w8,[x8,#0xb8]     the host's number
    done = here() + 4 * 4
    emit(cbz_w(here(), done, 8))   # 0: the game's own
    emit(0x6b08013f)   # cmp w9,w8
    emit(0x1a898109)   # csel w9,w8,w9,hi      the file's above the host's: the host's
    emit(0xb9039689)   # str w9,[x20,#0x394]
    assert here() == done
    emit(0x7100041f)   # cmp w0,#1             the original
    emit(B(here(), site + 4))
    ctx.put(site, [B(site, start)], 'shadow cascades: DepthShadowCascadeNum0 lowered to the host\'s number as the parameters load (state +0xb8, DM_SHADOW_CASCADES; 0 = the game\'s)')
    ctx.capabilities.add('SHADOW_CASCADES')


# The functions the quality options above are found by, each on its own (nso_match: one not found is left out with a red line, the rest still goes in)
quality_functions = {
                'probe scheduler': {'size': 0xa84, 'fingerprints': ['1cf03d90dce3429a92cc48b83ac150ef3dbe9cd4b00a4c494d1eb6a69086df6b']},   # main+0x33d6a0
                'fluid draw': {'size': 0x13f8, 'fingerprints': ['c7b343dde31d4f1d1c315bdbb0db303d16282868356312ec51b2a83a83e6b3f8']},   # main+0x26b110
                'foliage calc': {'size': 0x6f8, 'fingerprints': ['34cac4f1d8c1a00d12efcb767c1213da3d6c5d692cb61254da2cb1b926d49891']},   # main+0x2c00a40
                'model calc': {'size': 0xc374, 'fingerprints': ['53bcd5b0e1917420e07d170b994836b48554e140292c6b4cbe1640f7e8cfa791']},   # main+0x7bb80
                'model lod': {'size': 0x4a8, 'fingerprints': ['739352a7c0fe91d8a0ab0ab62096f5735eafd8577e8b907136f0904367e65440']},   # main+0x31d48b0
                'model lod inline': {'size': 0x860, 'fingerprints': ['9689ff1833cbbb9e47ffd604d9e1bca6ef31a73c2f7520492e9681ca59397461']},   # main+0x31d4d80
                'scene config binder': {'size': 0xbe1c, 'fingerprints': ['9a6c3c997131c75bd152e7de43e419351d80f8dd07169234009d6fee266f707f']}}


MATCH_FRAME_STEP = {'main': [
    {'name': 'frame ratio from the host\'s step',
     'anchor': 'frame-ratio division and DRS / render-scale call chain',
     'locate': locate_ocarina,
     'others': ('dynamic resolution', 'dynamic resolution update', 'render scale'),
     'optional': quality_functions,
     'stub': frame_step,
     'reviewed': [
         {'frame_off': 0xe4,  'render_scale': (0xce4, 0xd48, 20, 0xe5c)},   # 1.1.1 (v131072)
         {'frame_off': 0x108, 'render_scale': (0xcdc, 0xd40, 20, 0xe5c)},   # 1.1.3 (v0)
         {'frame_off': 0x108, 'render_scale': (0xcd4, 0xd38, 20, 0xe54)},   # 1.0.0 base
     ]},
]}

# The movie player's pictures per frame. Once a frame the player's update (main+0x3b5ca60 on v131072) adds the frame's time (the time object's +0x18, the frame ratio / 60 s, times
# 60) to a count at +0x8, takes its whole pictures (the movie's rate at the player's +0x324; the title's and the opening's are 60 fps) and advances that many (main+0x3b61ea0 pops them from its
# queue and shows the last), but never more than the player's +0x20 (csel at main+0x3b5cb2c), and the count keeps what was left. The constructor (main+0x3b5cec0) sets +0x20 to
# 1, or to 2 when its last argument is 2 or more (cmp w27, #2; cinc w8, w28, ge at +0x1c4, w28 = 1), and the queue's size at +0x50 to twice that; the game's one caller passes 1
# (main+0x3b5c55c). So a frame of two vsyncs shows one picture where the movie had two, the picture falls behind for good (the count only grows), and the movie's sound, a stream of
# the sound engine on real time, runs ahead and ends before the picture: at a 30 fps frame step a movie played at exactly 0.500 of its speed (58.00 s of movie in 115.95 s) with
# the count at 1,350 pictures after 45 s. The console holds one vsync a frame in its movies, so the limit never shows there; here the frame step hands the game steps of 2 and 3.
# The cut gives the constructor's own value for 2 (+0x20 = 2, +0x50 = 4), so a frame of two vsyncs shows every second picture and a movie that fell behind catches up at two
# pictures a frame: at the 30 fps frame step 1.000 (95.00 s in 94.97 s).
movie_pictures = 'movie pictures a frame: up to 2, the constructor\'s value for an argument of 2 or more, whatever its caller passes (1)'
# The update's cap, 3. The constructor's limit also sizes the decoder's pipeline: the picture pool is twice it (video-frame-count, registered from a four-slot array at the player's
# +0x168, which the teardown frees slot by slot) and the inputs in flight are as many as it (their buffers two slots at +0x188 and +0x190: main+0x3b5ff30 takes slot 0 for an id of
# 2 or more). So 3 cannot be the limit: with the game's pool of 6 the registration wrote over the two input buffers (the game stopped at the movie's start with a copy to a null
# pointer in sdk), and with the pool kept at 4 the third input reused slot 0 while in flight (a VideoToolbox decode error after 150 pictures of the title movie). The frame step's
# largest hold is 3 vsyncs, and with a cap of 2 each such frame left the picture one behind for as long as the step stayed at 2. The update reads the limit only for its cap
# (ldr w9, [x0, #0x20] at +0xc0, before the csel); the cut puts 3 there and leaves the limit, the pool and the inputs at the constructor's 2. The advance pops up to that many from
# its own queue and stops when the queue is empty, so a frame takes a third picture only when the decoder has one.
movie_cap = 'movie update cap: 3 pictures a frame, the frame step\'s largest hold, in place of the limit (2), which also sizes the decoder pipeline'
# The movie's frame, which its event follows. The event that plays a movie (its update main+0x3b3e9a0 on v131072) reads the movie's frame (its vtable's +0x78, main+0x3b3ec10: the
# movie object's int at +0x2f8) and moves its timeline up to it when the timeline is behind (main+0x122d520), then measures the movie's sound stream against it (main+0x3b3ea50).
# The opening's timeline carries its subtitles, the narrator's voice lines (EventFlowMsg/Dm_Kokiri_0000, played with them), its rumble and the title logo
# (EventOpenOpeningTitle). The movie's draw (main+0x3b5c710, and main+0x3b5c870 for its first draw) adds 1 to that frame each frame a picture is on screen (ldr, add #1,
# str at +0xb4 and +0x98), so the frame counts frames drawn, not pictures shown: the same while the player takes one picture a frame, half of them when it takes two. With the
# cut above, a frame of two vsyncs showed the picture in real time but the subtitles and voice at half speed, and the logo, due after the movie's end, never showed. The cut
# sets the frame to the pictures the player has taken (the player's +0xc: its update adds what it advances each frame; reset when a movie starts, as +0x2f8 is), so the
# timeline follows the picture whatever the frame takes. The player is the object at +0x10, already read by both draws (main+0x3b5ce80 on it) just before.
movie_frame = 'movie frame: the pictures the player has taken (its +0xc), not 1 more for each frame drawn'


_flag_writers = frozenset((
    'cmp', 'cmn', 'tst', 'fcmp', 'fcmpe', 'ccmp', 'ccmn', 'msr',
    'adds', 'subs', 'ands', 'bics', 'adcs', 'sbcs', 'bl', 'blr',
))


def _find_unique_cstr(img, te, text):
    needle = text + b'\0'
    hits, pos = [], te
    while True:
        i = img.find(needle, pos)
        if i < 0: break
        if i == te or img[i - 1] == 0: hits.append(i)
        pos = i + 1
    if len(hits) != 1:
        raise MatchError(f'expected 1 {text.decode("ascii")!r} string, found {len(hits)}')
    return hits[0]


def _str_ref_fns(module, starts, target_va):
    ws = module.text
    page, lo = target_va & ~0xfff, target_va & 0xfff
    fns = set()
    for i, w in enumerate(ws):
        pc = i * 4
        if (w & 0x9f000000) == 0x10000000:   # adr xD, target_va
            imm = _signed(((w >> 5) & 0x7ffff) << 2 | ((w >> 29) & 3), 21)
            if pc + imm == target_va and (fn := _enclosing_fn(starts, module.functions, pc)) is not None:
                fns.add(fn)
        elif (w & 0x9f000000) == 0x90000000:   # adrp xD, page; ... add x*, xD, #lo
            imm = _signed(((w >> 5) & 0x7ffff) << 2 | ((w >> 29) & 3), 21)
            if (pc & ~0xfff) + (imm << 12) == page:
                rd = w & 31
                for j in range(i + 1, min(i + 9, len(ws))):
                    u = ws[j]
                    if (u & 0xfffffc00) == (0x91000000 | (lo << 10)) and ((u >> 5) & 31) == rd:
                        if (fn := _enclosing_fn(starts, module.functions, pc)) is not None:
                            fns.add(fn)
                        break
                    if _relative(u) or u in (0xd65f03c0, 0xd65f0bff, 0xd65f0fff):
                        break
    return fns


def _locate_movie_pictures(module):
    """Locate the movie player constructor's 1-vs-2 picture-limit cinc structurally."""
    starts = sorted(module.functions)
    mm = _find_unique_cstr(module.image, module.text_end, b'MultimediaHeap')
    mt = _find_unique_cstr(module.image, module.text_end, b'MovieOperateThread')
    cands = sorted(_str_ref_fns(module, starts, mm) & _str_ref_fns(module, starts, mt))
    if len(cands) != 1:
        raise MatchError(f'expected 1 movie player constructor referencing MultimediaHeap/MovieOperateThread, found {len(cands)}')
    s = cands[0]
    fn = Function(module, s, [])
    ws, ops, targets = fn.words, fn._decoded(), fn.branch_targets()
    hits = []
    for i, w in enumerate(ws):
        if (w & 0xffe0fc00) != 0x1a80b400: continue   # cinc wD, wOne, ge
        r_d, r_n, r_m = w & 31, (w >> 5) & 31, (w >> 16) & 31
        if r_n != r_m or r_d == 31 or r_n == 31: continue
        # Preceding straight-line cmp wArg, #2 with no intervening branch, target, flag write, or wOne clobber.
        cmp_i = None
        for j in range(i - 1, max(-1, i - 14), -1):
            if s + (j + 1) * 4 in targets: break
            u = ws[j]
            if (u & 0xfffffc1f) == 0x7100081f:   # cmp wArg, #2
                cmp_i = j; break
            op = ops[j]
            if _relative(u) or op.mnemonic in _flag_writers or op.mnemonic in ('br', 'ret', 'retaa', 'retab'):
                break
            _, wr = op.regs_access()
            if {f'w{r_n}', f'x{r_n}', 'nzcv'} & {op.reg_name(r) for r in wr}:
                break
        if cmp_i is None: continue
        if not any(ws[k] in (0x52800020 | r_n, 0x320003e0 | r_n) for k in range(cmp_i)):
            continue
        # Follow straight-line: str wD, [xSelf, #0x20]; lsl wD2, wD, #1; stp wD2, w16, [xSelf, #0x50] (with w16 == #0x10).
        str_i = lsl_i = stp_i = None
        r_self = r_d2 = r_16 = None
        bad = False
        for j in range(i + 1, min(len(ws), i + 12)):
            if s + j * 4 in targets: break
            u = ws[j]
            if str_i is None and (u & 0xfffffc1f) == (0xb9002000 | r_d):
                rs = (u >> 5) & 31
                if 19 <= rs <= 28 and rs != r_d:
                    str_i, r_self = j, rs
                    continue
            elif str_i is not None and lsl_i is None and (u & 0xffffffe0) == (0x531f7800 | (r_d << 5)):
                cand_d2 = u & 31
                if cand_d2 != r_self:
                    lsl_i, r_d2 = j, cand_d2
                    continue
            elif lsl_i is not None and (u & 0xffff83ff) == (0x290a0000 | (r_self << 5) | r_d2):
                cand_16 = (u >> 10) & 31
                if cand_16 != r_self:
                    stp_i, r_16 = j, cand_16
                    break
            op = ops[j]
            if _relative(u) or op.mnemonic in ('bl', 'br', 'blr', 'ret', 'retaa', 'retab'):
                bad = True; break
            _, wr = op.regs_access()
            wset = {op.reg_name(r) for r in wr}
            if str_i is None and ({f'w{r_d}', f'x{r_d}'} & wset):
                bad = True; break
            if str_i is not None and ({f'w{r_self}', f'x{r_self}'} & wset):
                bad = True; break
            if str_i is not None and lsl_i is None and ({f'w{r_d}', f'x{r_d}'} & wset):
                bad = True; break
            if lsl_i is not None and ({f'w{r_d2}', f'x{r_d2}'} & wset):
                bad = True; break
        if bad or stp_i is None: continue
        mov16 = [k for k in range(max(0, cmp_i - 8), stp_i) if ws[k] in (0x52800200 | r_16, 0x321c03e0 | r_16)]
        if not mov16: continue
        if any({f'w{r_16}', f'x{r_16}'} & {ops[k].reg_name(r) for r in ops[k].regs_access()[1]} for k in range(mov16[-1] + 1, stp_i)):
            continue
        hits.append((i * 4, w, r_d))
    if len(hits) != 1:
        raise MatchError(f'expected 1 movie player limit cinc in {s:#x}, found {len(hits)}')
    off, old_w, r_d = hits[0]
    old_hex = struct.pack('<I', old_w).hex()
    new_hex = struct.pack('<I', 0x52800040 | r_d).hex()   # mov w<r_d>, #2
    why = f'{movie_pictures} (cinc w{r_d}, w{(old_w >> 5) & 31}, ge → mov w{r_d}, #2)'
    return s, [(off, old_hex, new_hex, why)]


def _locate_movie_cap(module):
    """Locate the movie player update's +0x20 cap load before its min(pictures, cap) clamp structurally."""
    starts = sorted(module.functions)
    ws = module.text
    hits = []
    for k, w in enumerate(ws):
        if (w & 0xfffffc00) != 0xb9402000: continue   # ldr wCap, [xPlayer, #0x20]
        r_cap, r_pl = w & 31, (w >> 5) & 31
        if r_cap == 31 or r_pl == 31 or r_cap == r_pl: continue
        if k < 4 or k + 12 >= len(ws): continue
        w_csinc, w_cmp, w_csel = ws[k + 1], ws[k + 2], ws[k + 3]
        if (w_csinc & 0xfffffc00) != 0x1a9f1400: continue   # csinc wPics, wPics, wzr, ne
        r_pics = w_csinc & 31
        if ((w_csinc >> 5) & 31) != r_pics or r_pics == r_cap: continue
        if w_cmp != (0x6b00001f | (r_cap << 16) | (r_pics << 5)): continue   # cmp wPics, wCap
        if (w_csel & 0xffffffe0) != (0x1a80b000 | (r_cap << 16) | (r_pics << 5)): continue   # csel wAdv, wPics, wCap, lt
        r_adv = w_csel & 31
        w_m3, w_m2, w_m1 = ws[k - 3], ws[k - 2], ws[k - 1]
        if (w_m3 & 0xfffffc00) != 0xb9400c00: continue   # ldr wTmp, [xSelf, #0xc]
        r_tmp, r_self = w_m3 & 31, (w_m3 >> 5) & 31
        if not (19 <= r_self <= 28): continue
        if (w_m2 & 0xffe0fc00) != 0x2a000000: continue   # orr wOrr, wPics, wTmp
        r_orr = w_m2 & 31
        if {(w_m2 >> 5) & 31, (w_m2 >> 16) & 31} != {r_pics, r_tmp}: continue
        if w_m1 != (0x7100001f | (r_orr << 5)): continue   # cmp wOrr, #0
        s = _enclosing_fn(starts, module.functions, k * 4)
        if s is None or (k + 4) * 4 > module.functions[s]: continue
        fn = Function(module, s, [])
        fws, targets = fn.words, fn.branch_targets()
        rel_k = k - s // 4
        if any(s + (rel_k + d) * 4 in targets for d in (0, 1, 2, 3)):
            continue
        # Verify movie fps load ([xPlayer, #0x324]), 60.0f constant, accumulator store ([xSelf, #8]),
        # post-clamp bl + taken counter increment ([xSelf, #0xc] += wAdv), and wCap dead after csel.
        has_fps = any((u & 0xffffffe0) == (0xbd432400 | (r_pl << 5)) for u in fws)
        has_60 = any((u & 0xffffffe0) == 0x52a84e00 for u in fws)
        has_acc = any((u & 0xffffffe0) == (0xbd000800 | (r_self << 5)) for u in fws)
        has_inc = any(
            (fws[j] & 0xffffffe0) == (0xb9400c00 | (r_self << 5))
            and j + 2 < len(fws)
            and fws[j + 1] == (0x0b000000 | (r_adv << 16) | ((fws[j] & 31) << 5) | (fws[j] & 31))
            and fws[j + 2] == (0xb9000c00 | (r_self << 5) | (fws[j] & 31))
            and any((fws[b] & 0xfc000000) == 0x94000000 for b in range(rel_k + 4, j))
            for j in range(rel_k + 5, min(len(fws) - 2, rel_k + 20))
        )
        if not (has_fps and has_60 and has_acc and has_inc): continue
        if not _reg_dead_after(fn, (rel_k + 4) * 4, {f'w{r_cap}', f'x{r_cap}'}, kill_on_bl=r_cap < 19):
            continue
        hits.append((s, rel_k * 4, w, r_cap, r_pl))
    if len(hits) != 1:
        raise MatchError(f'expected 1 movie player update cap site, found {len(hits)}')
    s, off, old_w, r_cap, r_pl = hits[0]
    old_hex = struct.pack('<I', old_w).hex()
    new_hex = struct.pack('<I', 0x52800060 | r_cap).hex()   # mov w<r_cap>, #3
    why = f'{movie_cap} (ldr w{r_cap}, [x{r_pl}, #0x20] → mov w{r_cap}, #3)'
    return s, [(off, old_hex, new_hex, why)]


def _locate_movie_frame(module):
    """Locate both movie draw functions' +0x2f8 frame increments (immune to callee-hash drift across updates)."""
    starts = sorted(module.functions)
    ws = module.text
    hits = []
    for add_addr in _find_word(module.image, module.text_end, 0x11000508):   # add w8, w8, #1
        k = add_addr // 4
        if k < 6 or k + 1 >= len(ws): continue
        ldr_w, str_w = ws[k - 1], ws[k + 1]
        if (ldr_w & 0xfffffc1f) != 0xb942f808: continue   # ldr w8, [xR, #0x2f8]
        reg = (ldr_w >> 5) & 31
        if not 19 <= reg <= 28 or str_w != (0xb902f808 | (reg << 5)): continue   # str w8, [xR, #0x2f8]
        # Directly preceded by: ldr x0, [xR, #0x10]; bl <helper>; tbz w0, #0, ...; mov w8, #1; strb w8, [xR, #0x29]
        if (ws[k - 6] != (0xf9400800 | (reg << 5))
                or (ws[k - 5] & 0xfc000000) != 0x94000000
                or (ws[k - 4] & 0xfff8001f) != 0x36000000
                or ws[k - 3] != 0x52800028
                or ws[k - 2] != (0x3900a408 | (reg << 5))):
            continue
        start = _enclosing_fn(starts, module.functions, add_addr)
        if start is None or add_addr - start < 24 or add_addr + 8 > module.functions[start]: continue
        idx = (add_addr - start) // 4
        helper = add_addr - 20 + _signed(ws[k - 5] & 0x3ffffff, 26) * 4
        old_hex = struct.pack('<II', ldr_w, 0x11000508).hex()
        new_hex = struct.pack('<II', 0xf9400808 | (reg << 5), 0xb9400d08).hex()   # ldr x8, [xR, #0x10]; ldr w8, [x8, #0xc]
        why = f'{movie_frame} (ldr w8, [x{reg}, #0x2f8]; add w8, w8, #1 → ldr x8, [x{reg}, #0x10]; ldr w8, [x8, #0xc])'
        hits.append((start, helper, ((idx - 1) * 4, old_hex, new_hex, why)))
    if len(hits) != 2 or hits[0][1] != hits[1][1] or hits[0][0] == hits[1][0]:
        raise MatchError(f'{len(hits)} movie draw frame-increment sites match (need 2 distinct draws sharing their player query)')
    return [(s, [cut]) for s, _, cut in sorted(hits)]


MATCH_CUTS = {'main': [
    {'name': movie_pictures, 'locate': _locate_movie_pictures},
    {'name': movie_cap, 'locate': _locate_movie_cap},
    {'name': movie_frame, 'locate': _locate_movie_frame},
]}

BINDING = [
    {'what': 'movie pictures a frame: up to 2', 'now': 'game', 'goal': 'game', 'purpose': 'frame rate',
     'why': "the game's own movie player constructor, located structurally via its MultimediaHeap/MovieOperateThread string references and +0x20/+0x50 limit-and-queue setup so updates that reorder code, reallocate registers, or change callees still match; Breath of the Wild's and Tears of the Kingdom's movies go through subsdk0's movie::Decoder, not a player in main",
     'checked': 'v131072 (1.1.1) main: structural locator matches main+0x3b5cec0 +0x1c4 byte-identically to the former fingerprint and matches 0/40 other Switch 1/2 mains on the drive (2026-12-16); 1.0.0 (main+0x3aff870) and 1.1.3 (main+0x3b3e800) had the same constructor body and limit cut; the opening movie timed at a 30 fps frame step without and with the cut (2026-11-12, 1.1.3 2026-12-12)'},
    {'what': 'movie update cap: 3 pictures a frame', 'now': 'game', 'goal': 'game', 'purpose': 'frame rate',
     'why': "the game's own movie player update, located structurally via its +0x324 fps division, +0x20 cap load, min(pictures, cap) clamp, and +0xc advance increment with post-csel register-liveness verification so updates still match; it goes with the player's two-picture cut and has no wider binding",
     'checked': 'v131072 (1.1.1) main: structural locator matches main+0x3b5ca60 +0xc0 byte-identically to the former fingerprint and matches 0/40 other Switch 1/2 mains on the drive (2026-12-16); 1.0.0 (main+0x3aff410) and 1.1.3 (main+0x3b3e3a0) had the same update body and cap cut; the opening with frames forced to three vsyncs at cap 2, limit 3 with pool 4 (decode error) and cap 3 (2026-11-16, 1.1.3 2026-12-12)'},
    {'what': 'movie frame: the pictures the player has taken', 'now': 'game', 'goal': 'game', 'purpose': 'frame rate',
     'why': "the game's own movie draw functions, located structurally by their shared player-query call and +0x2f8 increment so updates that change callees or layout still match; it is the counter the same game's player keeps, so it goes with the player's two-picture cut and has no wider binding",
     'checked': '1.0.0 and v131072 mains: structural locator matches both draws uniquely (1.0.0 main+0x3aff0c0/+0x3aff220, 1.1.1 main+0x3b5c710/+0x3b5c870, byte-identical on 1.1.1); 1.1.3 draws verified in PR #4018 (main+0x3b3e050/+0x3b3e1b0, same normalized body and cuts); structural match on 1.1.3 pending retest'},
    {'what': 'frame ratio from the host\'s step', 'now': 'game', 'goal': 'game', 'purpose': 'frame rate',
     'why': "the game's own frame-ratio division, located structurally by its 30/60 fcsel+fdiv pattern with x16/x17 and forward s0-liveness checks so updates that reorder code or globals still match",
     'checked': '1.0.0 and v131072 mains: structural locator matches uniquely (1.0.0 main+0x6b5900 +0x108, 1.1.1 main+0x6e6be0 +0xe4, byte-identical on 1.1.1); 1.1.3 main+0x6a3f30 +0x108 verified in PR #4018 (2026-12-12), structural match on 1.1.3 pending retest; stub in ticks of 1/120 s run natively in test_frame_ratio_stub.py'},
    {'what': 'dynamic resolution: full size, or a climb on the load measured at each level', 'now': 'game', 'goal': 'game', 'purpose': 'rendering',
     'why': "the game's own dynamic-resolution leaf level function and its unique twice-calling update, located structurally with controller-field (+0x8, +0x10, +0x174, +0x1a0) checks so updates still match; switchable (DM_DYNAMIC_RESOLUTION)",
     'checked': '1.0.0 and v131072 mains: structural locator matches uniquely (1.0.0 main+0x7e8920/0x7e7de0, 1.1.1 main+0x8065e0/0x805aa0, byte-identical on 1.1.1); 1.1.3 main+0x7e27c0/0x7e1c80 verified in PR #4018, structural match on 1.1.3 pending retest; 30 fps threshold scaling checked in test_ocarina_drs.py and in play on M2 Air (PR #1954)'},
    {'what': 'render scale: the 3D views at a fraction of the game\'s own size (DM_RENDER_SCALE)', 'now': 'game', 'goal': 'game', 'purpose': 'rendering',
     'why': "the game's own view-size update (unique caller of the dynamic-resolution update), located structurally with its status ubfx, final scale store register/offset and forward s0-liveness verified so site shifts and field-offset changes survive updates",
     'checked': '1.0.0 and v131072 mains: structural locator matches uniquely (1.0.0 main+0x317be20 +0xcd4/+0xd38 [x20,#0xe54], 1.1.1 main+0x31d3200 +0xce4/+0xd48 [x20,#0xe5c], byte-identical on 1.1.1); 1.1.3 main+0x31a72a0 +0xcdc/+0xd40 [x20,#0xe5c] verified in PR #4018, structural match on 1.1.3 pending retest; stubs executed on ARM64 in test_ocarina_drs.py'},
    {'what': 'reflection probe faces only on every Nth frame (DM_REFLECTION_INTERVAL)', 'now': 'game', 'goal': 'game', 'purpose': 'rendering',
     'why': "the face budget load of the game's cube map scheduler, found by the scheduler function's fingerprint on any build that keeps it; switchable, off by default",
     'checked': 'v131072 main: one function with this fingerprint; its slots, budget and the draw read by disassembly, the call paths of the probe passes traced in play (2026-11-09)'},
    {'what': 'ground mist off: the fluid volume draw skipped (DM_GROUND_MIST)', 'now': 'game', 'goal': 'game', 'purpose': 'rendering',
     'why': "the enabled byte of the game's fluid volume drawer, found by its function's fingerprint on any build that keeps it; switchable, off by default",
     'checked': 'v131072 main: one function with this fingerprint; the mist draw and the simulation dispatches traced to it in play (2026-11-09)'},
    {'what': 'foliage off: the foliage module\'s grass / forest disables and type hide bits set each frame (DM_FOLIAGE)', 'now': 'game', 'goal': 'game', 'purpose': 'rendering',
     'why': "the foliage module's per-frame calc, found by its function's fingerprint on any build that keeps it; the flags are the module's own (its timeline disables and debug hide bits); switchable, off by default",
     'checked': 'v131072 main: one function with this fingerprint (slot 6 of the module vtable); the flags\' readers (turf draw lists, per-draw callbacks, the type classes\' slot 8, the GPU calc node) read by disassembly; each gate switched in play on the balcony with shots and the encoders per phase (2026-11-10)'},
    {'what': 'model level of detail: the size on screen and the start distance seen through a factor (DM_MODEL_LOD)', 'now': 'game', 'goal': 'game', 'purpose': 'rendering',
     'why': "the graphics module's pixel scale and start distance coefficient where the game's model scene calc and its level function read them, found by the three functions' fingerprints on any build that keeps them; switchable, off by default",
     'checked': 'v131072 main: one function with each fingerprint; the level choice read by disassembly (its three copies in the model scene calc and the module\'s level function), the free registers at each site; counters in the stubs in play on the balcony: about 55 size and 24 distance choices a frame in the calc, none in the level function (2026-11-12)'},
    {'what': 'shadow cascades: DepthShadowCascadeNum0 lowered as the parameters load (DM_SHADOW_CASCADES)', 'now': 'game', 'goal': 'game', 'purpose': 'rendering',
     'why': "the visit of DepthShadowCascadeNum0 in gsys ModelSceneConfigParam's binder, found by its function's fingerprint on any build that keeps it; switchable, off by default",
     'checked': 'v131072 main: one function with this fingerprint, the key, field offset and default read by disassembly; one cascade pass a frame instead of three in play on the balcony (2026-11-12)'},
    {'what': 'static shadow map size (DM_SHADOW_MAP_SIZE)', 'now': 'game', 'goal': 'game', 'purpose': 'rendering',
     'why': "the literal 12288 (mov wN,#0x3000) of the fine static depth shadow texture, written only when the matched frame step's function is at v131072's main+0x6e6be0 (every site asserts its bytes)",
     'checked': 'v131072 main: the only 0x3000 / 12288.0 literals that belong to the map, searched in the whole of its code'},
]
