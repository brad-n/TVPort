"""bntx_astc.py: the prebuilt ASTC cache is keyed and encoded by the engine's own code, so what it holds is what the runtime looks up.

Synthetic textures only (no game files). macOS with clang is required: the tool builds the engine's texture code into a library. Covers the container walk (Yaz0, SARC, zstd, embedded BNTX),
the BNTX header fields, the pack (layout, shared payloads, incremental runs) and, through the runtime's own functions, that every plane of every prebuilt texture is found in the pack by the
runtime's plane walk, with the blocks the runtime's encoder makes.
"""
import ctypes
import hashlib
import importlib.util
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
DM = TOOLS.parents[1]
sys.path.insert(0, str(TOOLS))   # the tool's worker processes import it by name
spec = importlib.util.spec_from_file_location('bntx_astc', TOOLS / 'bntx_astc.py')
tool = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = tool
spec.loader.exec_module(tool)

NVN = {0x1a01: 0x42, 0x1a06: 0x46, 0x1b01: 0x43, 0x1c01: 0x44, 0x2001: 0x4d, 0x2006: 0x4e, 0x1d01: 0x49, 0x1e01: 0x4b, 0x1f0a: 0x50}   # BC4 / BC5 / BC6H unsigned
BYTES_PER_BLOCK = {0x42: 8, 0x46: 8, 0x43: 16, 0x44: 16, 0x4d: 16, 0x4e: 16, 0x49: 8, 0x4b: 16, 0x50: 16}


def blocks(rng, nvn, w, h):
    """Random but valid-looking BC blocks for a w x h plane (BC7 mode 6; the others are noise, every bit pattern decodes)"""
    n = ((w + 3) // 4) * ((h + 3) // 4)
    bpb = BYTES_PER_BLOCK[nvn]
    out = bytearray(rng.randbytes(n * bpb))
    if nvn in (0x4d, 0x4e):
        for i in range(0, len(out), 16): out[i] = (out[i] & ~0x7f) | 0x40
    if nvn == 0x50:   # BC6H mode 11 (one subset, 10-bit endpoints): finite values
        for i in range(0, len(out), 16): out[i] = (out[i] & ~0x1f) | 0x03
    return bytes(out)


class Texture:
    """A texture to place in a BNTX: format, size, mips, layers, the packaged block height, and its linear planes by (level, layer)"""
    def __init__(self, fmt, w, h, mips=1, layers=1, dim=1, pkg=0, seed=0):
        self.fmt, self.w, self.h, self.mips, self.layers, self.dim, self.pkg = fmt, w, h, mips, layers, dim, pkg
        self.nvn = NVN.get(fmt, 0x42)
        rng = random.Random(seed or (fmt * 1000 + w * 7 + h))
        self.planes = {(l, y): blocks(rng, self.nvn, max(w >> l, 1), max(h >> l, 1)) for l in range(mips) for y in range(layers)} if fmt in NVN else {}
        self.target = {1: 1, 5: 4, 3: 8}.get(dim, 1)
        self.depth = layers if self.target in (4,) else (6 if self.target == 8 else 1)

    def storage(self, lib):
        size = lib.dm_texture_size(self.target, self.nvn, self.w, self.h, self.depth, self.mips, self.pkg + 1)
        buf = ctypes.create_string_buffer(size)
        for (l, y), plane in self.planes.items():
            pitch = ((max(self.w >> l, 1) + 3) // 4) * BYTES_PER_BLOCK[self.nvn]
            assert lib.dm_swizzle(self.target, self.nvn, self.w, self.h, self.depth, self.mips, self.pkg + 1, l, y, plane, pitch, buf) == 0
        return buf.raw


def bntx(lib, textures, prefix=b'', platform=b'NX  '):
    """A BNTX file with the fields tool.bntx_textures reads (and the usual places for the rest)"""
    n = len(textures)
    info_at = 0x50
    brti_at = info_at + 8 * n
    heads, offs_at = [], brti_at + 0x90 * n
    mip_tables = []
    cursor = offs_at + sum(8 * t.mips for t in textures)
    data_at = (cursor + 0x1ff) & ~0x1ff
    blocks_ = []
    data = bytearray()
    for t in textures:
        st = t.storage(lib) if t.fmt in NVN else bytes(256)
        start = data_at + 0x10 + len(data)
        blocks_.append((start, len(st)))
        offs = [start + lib.dm_level_offset(t.target, t.nvn, t.w, t.h, t.depth, t.mips, t.pkg + 1, i) for i in range(t.mips)] if t.fmt in NVN else [start] * t.mips
        mip_tables.append(offs)
        data += st + bytes(-len(st) % 0x200)
    out = bytearray(data_at + 0x10 + len(data))
    out[0:8] = b'BNTX\0\0\0\0'
    struct.pack_into('<IHBB', out, 8, 0x00040001, 0xfeff, 0x0c, 0x40)
    struct.pack_into('<I', out, 0x1c, len(out))
    out[0x20:0x24] = platform   # b'NX  ' on the Switch, b'Ounc' on the Switch 2
    struct.pack_into('<IQQ', out, 0x24, n, info_at, data_at)
    mo = offs_at
    for i, t in enumerate(textures):
        struct.pack_into('<Q', out, info_at + 8 * i, brti_at + 0x90 * i)
        b = brti_at + 0x90 * i
        out[b:b + 4] = b'BRTI'
        struct.pack_into('<BBHHH9I', out, b + 0x10, 0, 1, 0, 0, t.mips, 1, t.fmt, 0x20, t.w, t.h, 1, t.layers, t.pkg, 0)
        struct.pack_into('<IIII', out, b + 0x50, blocks_[i][1], 512, 0, t.dim)
        struct.pack_into('<Q', out, b + 0x70, mo)
        for k, o in enumerate(mip_tables[i]): struct.pack_into('<Q', out, mo + 8 * k, o)
        mo += 8 * t.mips
    out[data_at:data_at + 4] = b'BRTD'
    out[data_at + 0x10:] = data
    return prefix + bytes(out)


def sarc(members):
    names = b''
    entries = b''
    data = b''
    for i, (name, d) in enumerate(members):
        data += bytes(-len(data) % 16)
        entries += struct.pack('<IIII', 0, 0x01000000 | len(names) // 4, len(data), len(data) + len(d))
        names += name.encode() + b'\0'; names += bytes(-len(names) % 4)
        data += d
    sfat = b'SFAT' + struct.pack('<HHI', 12, len(members), 0x65) + entries
    sfnt = b'SFNT' + struct.pack('<HH', 8, 0) + names
    doff = 0x14 + len(sfat) + len(sfnt)
    doff = (doff + 15) & ~15
    head = b'SARC' + struct.pack('<HHIIHH', 0x14, 0xfeff, doff + len(data), doff, 0x100, 0)
    return head + sfat + sfnt + bytes(doff - (0x14 + len(sfat) + len(sfnt))) + data


def yaz0_encode(data):
    """A Yaz0 stream with literals and back-references (greedy, small window): the decoder is checked against the format's definition"""
    out = bytearray(b'Yaz0' + struct.pack('>I', len(data)) + bytes(8))
    i = 0
    while i < len(data):
        group_at = len(out); out.append(0); bits = 0
        for k in range(8):
            if i >= len(data): break
            best, dist = 0, 0
            for d in range(1, min(i, 4096) + 1):
                n = 0
                while n < 255 + 0x12 and i + n < len(data) and data[i + n] == data[i + n - d]: n += 1
                if n > best: best, dist = n, d
            if best >= 3:
                if best <= 0x11: out += bytes([((best - 2) << 4) | ((dist - 1) >> 8), (dist - 1) & 255])
                else: out += bytes([(dist - 1) >> 8, (dist - 1) & 255, best - 0x12])
                i += best
            else:
                out[group_at] |= 0x80 >> k; out.append(data[i]); i += 1
    return bytes(out)


def zstd_compress(d):
    z = tool.zstd_module()
    if z is not None: return z.compress(d)
    return subprocess.run(['zstd', '-q', '-c'], input=d, capture_output=True, check=True).stdout


class NvnTexdesc(ctypes.Structure):   # nvn_texdesc, dm/gfx/nvn/nvn_tex.h
    _fields_ = [('target', ctypes.c_int), ('format', ctypes.c_int), ('flags', ctypes.c_int), ('samples', ctypes.c_int), ('width', ctypes.c_uint32), ('height', ctypes.c_uint32),
                ('depth', ctypes.c_uint32), ('levels', ctypes.c_uint32), ('stride', ctypes.c_uint32), ('pkg_layout', ctypes.c_uint16), ('gob_order', ctypes.c_uint16)]   # gob_order: the order inside a GOB (0 the Switch's, 1 the Switch 2's)


PLANE_FN = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_size_t)


class Config(ctypes.Structure):   # nvn_astc_bg_config
    _fields_ = [('cache', ctypes.c_char_p), ('readonly', ctypes.c_char_p), ('queue_cap', ctypes.c_size_t), ('cache_max', ctypes.c_uint64), ('min_free', ctypes.c_uint64), ('threads', ctypes.c_uint)]


@unittest.skipUnless(sys.platform == 'darwin', 'builds the engine\'s Objective-C texture code')
def nso_with(ro):
    """An NSO (uncompressed, hashes checked) whose ro segment is ro: the sdk module of a game, as far as its build spec string goes"""
    segs, hdr, body, mo = (b'\x1f\x20\x03\xd5' * 0x40, ro, bytes(0x40)), bytearray(0x100), b'', 0
    hdr[:4] = b'NSO0'; hdr[0x40:0x60] = bytes(range(0x20))
    for i, seg in enumerate(segs):
        struct.pack_into('<III', hdr, 0x10 + i * 0x10, 0x100 + len(body), mo, len(seg)); struct.pack_into('<I', hdr, 0x60 + 4 * i, len(seg))
        hdr[0xa0 + 0x20 * i:0xc0 + 0x20 * i] = hashlib.sha256(seg).digest()
        body += seg; mo = (mo + len(seg) + 0xfff) & ~0xfff
    struct.pack_into('<I', hdr, 0xc, 0x38)
    return bytes(hdr + body)


class PrebuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.libpath = tool.build_library(str(cls.root / 'lib'))
        cls.lib = tool.lib_open(cls.libpath)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def textures(self):
        return [Texture(0x2001, 64, 40, mips=4, pkg=2), Texture(0x1a06, 37, 21, mips=3, pkg=0), Texture(0x1a01, 16, 16, mips=2, layers=3, dim=5, pkg=1),
                Texture(0x1c01, 128, 64, mips=5, pkg=3), Texture(0x1b01, 8, 8, mips=1), Texture(0x2006, 20, 36, mips=3, layers=6, dim=3, pkg=1)]

    def build_tree(self, name):
        lib = self.lib
        ts = self.textures()
        d = self.root / name
        (d / 'Model').mkdir(parents=True)
        (d / 'plain.bntx').write_bytes(bntx(lib, ts[:1]))
        # a BNTX inside a BFRES-like blob, inside a SARC, inside Yaz0
        blob = b'FRES    ' + bytes(0x40) + bntx(lib, [ts[1], ts[2]]) + bytes(100)
        inner = sarc([('a.bfres', blob), ('notes.txt', b'hello')])
        (d / 'Model' / 'kart.szs').write_bytes(yaz0_encode(sarc([('kart.bfres', blob), ('inner.sarc', inner)])))
        # zstd and nested SARC
        (d / 'tex.bntx.zs').write_bytes(zstd_compress(bntx(lib, ts[3:5])))
        (d / 'pack.pack.zs').write_bytes(zstd_compress(sarc([('t.bntx', bntx(lib, [ts[5]]))])))
        # not textures: an ASTC BNTX, BC4, garbage with a container name
        (d / 'astc.bntx').write_bytes(bntx(lib, [Texture(0x2d01, 32, 32, mips=1)]))
        (d / 'bad.szs').write_bytes(b'Yaz0' + struct.pack('>I', 1000) + bytes(8) + b'\x00\x01\x02')
        (d / 'cut.bntx').write_bytes(bntx(lib, ts[:1])[:300])
        (d / 'data.bin').write_bytes(bytes(1000))
        return d, ts

    def runtime_finds(self, ts, pack, cap=0, absent=None, block=4, bc1_block=None, fmt_blocks=(6, 4, 4)):
        """Every plane of every texture, as the RUNTIME enumerates and looks it up (nvn_astc_walk_planes + nvn_bc_astc_learn / fetch with the pack as the read-only cache).
        cap is DM_BC_MAX_DIM: the runtime skips nvn_bc_skip_levels(d, cap) levels (its bc_skip calls that function); the walk here starts there. Every plane of a skipped level is appended to `absent` when the pack lacks it"""
        L = self.lib
        L.nvn_bc_astc_bg_configure.argtypes = [ctypes.POINTER(Config)]
        L.nvn_bc_astc_learn.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint, ctypes.c_void_p]
        L.nvn_bc_astc_fetch.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint, ctypes.c_void_p, ctypes.c_size_t]
        L.nvn_bc_astc_encode.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_char_p,
                                         ctypes.POINTER(ctypes.c_int)]
        L.nvn_bc_skip_levels.argtypes = [ctypes.POINTER(NvnTexdesc), ctypes.c_int]
        L.nvn_bc_skip_levels.restype = ctypes.c_uint
        L.nvn_astc_walk_planes.argtypes = [ctypes.POINTER(NvnTexdesc), ctypes.c_void_p, ctypes.c_uint, PLANE_FN, ctypes.c_void_p]
        L.nvn_bc_astc_bg_configure(ctypes.byref(Config(None, str(pack).encode(), 1 << 20, 1 << 30, 0, 1)))
        found = []
        for t in ts:
            if t.fmt not in NVN: continue
            formats = [t.nvn] + ([0x41] if t.fmt == 0x1a01 else [])
            for fmt in formats:
                d = NvnTexdesc(t.target, fmt, 0, 1, t.w, t.h, t.depth, t.mips, 0, t.pkg + 1, ctypes.c_int.in_dll(L, 'nvn_gob_switch2').value)
                storage = ctypes.create_string_buffer(t.storage(L))
                seen = []
                skip = L.nvn_bc_skip_levels(ctypes.byref(d), cap)

                def cb(_, level, layer, w, h, bc, size):
                    plane = ctypes.string_at(bc, size)
                    seen.append((level, layer, plane == t.planes[(level, layer)]))   # deswizzle(swizzle(x)) == x: the runtime's walk sees the texture's planes
                    blk = (bc1_block or block) if fmt in (0x41, 0x42, 0x45, 0x46) else dict(zip((0x49, 0x4b, 0x50), fmt_blocks)).get(fmt, block)   # the runtime's astc_block_for(format)
                    if not blk: return 0   # the pack was built without the format
                    ok = L.nvn_bc_astc_learn(fmt, bc, size, w, h, blk, None) == 1
                    astc = ((w + blk - 1) // blk) * 16 * ((h + blk - 1) // blk)
                    got, want = ctypes.create_string_buffer(astc), ctypes.create_string_buffer(astc)
                    ok = ok and L.nvn_bc_astc_fetch(fmt, bc, size, w, h, blk, got, astc) == 1
                    hit = ctypes.c_int()
                    # the encoder given the texture's own linear plane (not the deswizzled copy): the blocks the pack holds are the ones this encoder makes
                    ok = ok and L.nvn_bc_astc_encode(fmt, t.planes[(level, layer)], size, w, h, blk, want, astc, None, None, ctypes.byref(hit)) == 0 and got.raw == want.raw
                    found.append(ok)
                    return 0
                fn = PLANE_FN(cb)
                self.assertEqual(L.nvn_astc_walk_planes(ctypes.byref(d), ctypes.cast(storage, ctypes.c_void_p), skip, fn, None), 0)
                self.assertTrue(all(s[2] for s in seen), (t.fmt, seen))
                self.assertEqual(len(seen), (t.mips - skip) * (t.layers if t.target != 8 else 6))
                if absent is not None:   # the levels the runtime leaves out: not in the pack
                    for level in range(skip):
                        for layer in range(t.layers if t.target != 8 else 6):
                            w, h = max(t.w >> level, 1), max(t.h >> level, 1)
                            plane = t.planes[(level, layer)]
                            absent.append(L.nvn_bc_astc_fetch(fmt, plane, len(plane), w, h, 4, ctypes.create_string_buffer(((w + 3) // 4) * 16 * ((h + 3) // 4)), ((w + 3) // 4) * 16 * ((h + 3) // 4)) != 1)
        return found

    # ---- BC4 / BC5 / BC6H, Switch 2 BNTX (platform tag Ounc) and dictionary zstd (Pack/ZsDic.pack.zs) ----
    def textures456(self):
        return [Texture(0x1d01, 64, 40, mips=4, pkg=2), Texture(0x1e01, 37, 21, mips=3, pkg=0), Texture(0x1f0a, 32, 32, mips=3, pkg=1), Texture(0x1e01, 16, 16, mips=2, layers=3, dim=5, pkg=1),
                Texture(0x1d02, 16, 16, mips=1), Texture(0x1e02, 16, 16, mips=1), Texture(0x1f05, 16, 16, mips=1)]   # the last three are BC4 / BC5 / BC6H signed: never in the pack

    def zsdic_tree(self, name, ts):
        """Switch 2 layout: the textures in .bntx.zs files whose platform tag is Ounc, one compressed with a dictionary from Pack/ZsDic.pack.zs"""
        z = tool.zstd_module()
        if z is None or not hasattr(z, 'train_dict'): self.skipTest('this Python has no zstd module with dictionary training')
        samples = [b'BNTX\0\0\0\0Ounc' + random.Random(i).randbytes(40) + (b'tex_%d_albedo.bntx ' % i) * 6 + bytes(300) for i in range(600)]
        zd = z.ZstdDict(z.train_dict(samples, 4096).dict_content)
        self.assertNotEqual(zd.dict_id, 0)
        d = self.root / name
        (d / 'Pack').mkdir(parents=True)
        (d / 'Pack' / 'ZsDic.pack.zs').write_bytes(zstd_compress(sarc([('pack.zsdic', zd.dict_content)])))
        with_dict = z.compress(bntx(self.lib, ts[:3], platform=b'Ounc'), zstd_dict=zd)
        self.assertEqual(tool.zstd_dict_id(with_dict), zd.dict_id)   # the frame names the dictionary
        (d / 'a.bntx.zs').write_bytes(with_dict)
        (d / 'b.bntx.zs').write_bytes(zstd_compress(bntx(self.lib, ts[3:], platform=b'Ounc')))   # no dictionary
        (d / 'c.bntx').write_bytes(bntx(self.lib, ts[:1], platform=b'NX  '))
        return d

    def test_bntx_platform_tag_ounc_is_accepted(self):
        b = bntx(self.lib, [Texture(0x1d01, 16, 16)], platform=b'Ounc')
        self.assertTrue(tool.bntx_ok(b, 0))
        self.assertTrue(tool.bntx_ok(bntx(self.lib, [Texture(0x1d01, 16, 16)]), 0))
        self.assertFalse(tool.bntx_ok(bntx(self.lib, [Texture(0x1d01, 16, 16)], platform=b'XXXX'), 0))

    def test_bc4_bc5_bc6h_are_prebuilt_and_looked_up_by_the_runtime(self):
        ts = self.textures456()
        d = self.zsdic_tree('tree456', ts)
        want_planes = {}
        for t in ts[:4]:
            want_planes[t.fmt] = want_planes.get(t.fmt, 0) + t.mips * t.layers
        for fb in ((6, 4, 4), (4, 6, 5), (5, 5, 6)):
            out = self.root / ('out456_%d%d%d' % fb)
            rep = tool.prebuild(str(d), str(out), 4, workers=2, log=lambda *_: None, fmt_blocks=fb)
            self.assertEqual(rep['fmt_blocks'], dict(bc4=fb[0], bc5=fb[1], bc6h=fb[2]))
            self.assertEqual(rep['plane_errors'], 0)
            self.assertEqual(rep['layout_differs'], 0)
            self.assertEqual(rep['container_errors'], 0)
            # the four eligible textures of a.bntx.zs (dictionary) + b.bntx.zs (Ounc, no dictionary); c.bntx repeats the first one
            cf = rep['converted_by_format']   # c.bntx repeats the first texture; it is only seen as a repeat when the same worker reads both files
            self.assertEqual((cf['BC5U'], cf['BC6HU'], cf['BC4U'] + rep['repeated_textures']), (2, 1, 2))
            self.assertEqual(rep['unique_planes'], sum(want_planes.values()))
            found = self.runtime_finds(ts[:4], out / 'astc-ro.pack', fmt_blocks=fb)
            self.assertEqual(len(found), sum(want_planes.values()))
            self.assertTrue(all(found), fb)
            # the signed forms are not covered, and looked up at another block the planes are absent
            if fb != (6, 4, 4):
                self.assertFalse(any(self.runtime_finds(ts[:4], out / 'astc-ro.pack', fmt_blocks=(6, 4, 4))[:3]) and all(self.runtime_finds(ts[:4], out / 'astc-ro.pack', fmt_blocks=(6, 4, 4))))
        # decoded bytes of the planes (R8, RG8, RG11B10) are what the report names as covered
        self.assertGreater(rep['decoded_bytes_covered'], 0)
        self.assertLess(rep['decoded_bytes_covered'], rep['decoded_rgba_bytes_covered'])
        # the blocks are part of the pack's fingerprint
        a = tool.prebuild(str(d), str(self.root / 'out456_644'), 4, workers=2, log=lambda *_: None)
        self.assertTrue(a['up_to_date'])
        b = tool.prebuild(str(d), str(self.root / 'out456_644'), 4, workers=2, log=lambda *_: None, fmt_blocks=(4, None, None))
        self.assertFalse(b['up_to_date'])
        with self.assertRaises(SystemExit): tool.prebuild(str(d), str(self.root / 'out456_bad'), 4, workers=2, log=lambda *_: None, fmt_blocks=(3, None, None))

    def test_a_format_can_be_left_out_of_the_pack(self):
        ts = self.textures456()
        d = self.zsdic_tree('tree456_off', ts)
        out = self.root / 'out456_off'
        rep = tool.prebuild(str(d), str(out), 4, workers=2, log=lambda *_: None, fmt_blocks=(0, 4, 0))
        self.assertEqual(rep['converted_by_format'], {'BC5U': 2})
        found = self.runtime_finds([t for t in ts[:4] if t.fmt == 0x1e01], out / 'astc-ro.pack', fmt_blocks=(0, 4, 0))
        self.assertTrue(found and all(found))

    def test_flags_match_the_host_makefile(self):
        mk = (DM / 'host/Makefile').read_text()
        line = next(l for l in mk.splitlines() if 'clang++' in l and 'ASTCENC_BLOCK_MAX_TEXELS' in l)
        for flag in tool.ASTC_FLAGS: self.assertIn(flag, line.split())

    def test_the_library_is_built_without_dsymutil(self):
        # -g on the run that compiles the library's own sources makes clang run dsymutil after the link; it hung for hours in two TVPort builds and the game went without a pack
        cmd = tool.library_link_command('/x/out.dylib', '-mmacosx-version-min=14.0', ['/x/a.o'])
        self.assertNotIn('-g', cmd)
        self.assertFalse(any(a.startswith(('-g', '-gdwarf', '-gfull')) for a in cmd), cmd)
        self.assertEqual(cmd[1:1 + len(tool.LINK_FLAGS)], tool.LINK_FLAGS)
        self.assertEqual([p for p in (self.root / 'lib').iterdir() if p.name.endswith(('.dSYM', '.part'))], [], 'no debug-symbol bundle and no unfinished library')

    def test_the_link_flags_are_part_of_the_pack_fingerprint(self):
        # the library is built from its sources and these flags: a change of either is another library, so another fingerprint, and a pack made before is rebuilt
        romfs = tempfile.mkdtemp(dir=self.root)   # an empty RomFS folder
        before_lib, before_fp = tool.sources_hash(), tool.fingerprint(romfs, 4)
        saved = tool.LINK_FLAGS
        try:
            tool.LINK_FLAGS = saved + ['-DTVPORT_TEST_FLAG']
            self.assertNotEqual(tool.sources_hash(), before_lib)
            self.assertNotEqual(tool.fingerprint(romfs, 4), before_fp)
        finally:
            tool.LINK_FLAGS = saved
        self.assertEqual(tool.sources_hash(), before_lib)

    def test_a_hung_compiler_is_stopped_with_what_it_started(self):
        # what a hung dsymutil under clang looks like: a child that holds the output pipes after its parent; the watchdog stops the whole group and says so
        with tempfile.TemporaryDirectory() as d:
            pidfile = Path(d) / 'child'
            script = f'sleep 60 & echo $! > {pidfile}; wait'
            t0 = time.monotonic()
            with self.assertRaisesRegex(RuntimeError, 'did not finish in 1 s'):
                tool.run(['/bin/sh', '-c', script], timeout=1)
            self.assertLess(time.monotonic() - t0, 30)
            child = int(pidfile.read_text())
            for _ in range(50):
                try: os.kill(child, 0)
                except ProcessLookupError: break
                time.sleep(0.1)
            else:
                self.fail('the child the command started is still running')
        with self.assertRaisesRegex(RuntimeError, r'failed \(3\)'):
            tool.run(['/bin/sh', '-c', 'echo oops >&2; exit 3'])
        tool.run(['/bin/sh', '-c', 'exit 0'])

    def test_yaz0_decodes_the_formats_stream(self):
        rng = random.Random(5)
        for data in (b'', b'a', bytes(700), rng.randbytes(3000), (b'abcabcabd' * 200) + rng.randbytes(50)):
            self.assertEqual(tool.unyaz0(yaz0_encode(data), self.lib), data)
        with self.assertRaises(ValueError): tool.unyaz0(b'Yaz0' + struct.pack('>I', 1000) + bytes(8) + b'\x00\x01', self.lib)

    def test_prebuilt_entries_are_what_the_runtime_looks_up(self):
        d, ts = self.build_tree('tree')
        out = self.root / 'out'
        rep = tool.prebuild(str(d), str(out), 4, workers=2, log=lambda *_: None)
        self.assertEqual(rep['eligible_textures'], 8)   # two of the six sit in two archives
        self.assertEqual(rep['converted_textures'] + rep['repeated_textures'], 8)
        self.assertEqual(rep['layout_differs'], 0)
        self.assertEqual(rep['plane_errors'], 0)
        self.assertGreaterEqual(rep['container_errors'], 1)   # bad.szs was counted and did not stop the run (cut.bntx is no BNTX: its size field passes the end of the file)
        expect_planes = sum(t.mips * (6 if t.target == 8 else t.layers) for t in ts)
        self.assertEqual(rep['unique_planes'], expect_planes)
        pack = out / 'astc-ro.pack'
        info = tool.read_pack_header(str(pack))
        self.assertIsNotNone(info)
        self.assertEqual(rep['entries'], info['entries'])
        found = self.runtime_finds(ts, pack)
        self.assertEqual(len(found), expect_planes + sum(t.mips * t.layers for t in ts if t.fmt == 0x1a01))   # BC1 is looked up under both of its NVN formats
        self.assertTrue(all(found), 'a plane the runtime walks is missing from the pack or differs from the runtime encoder')

    def test_per_format_blocks_are_the_ones_the_runtime_looks_up(self):
        # BC1 at its own block, every other format at --block: the prebuild keys and encodes each plane at its format's block, as astc_block_for does
        for block, bc1 in ((4, 6), (4, 5), (6, 5)):
            d, ts = self.build_tree(f'tree_pf{block}{bc1}')
            out = self.root / f'out_pf{block}{bc1}'
            rep = tool.prebuild(str(d), str(out), block, workers=2, log=lambda *_: None, bc1_block=bc1)
            self.assertEqual(rep['bc1_block'], bc1)
            self.assertEqual(rep['plane_errors'], 0)
            found = self.runtime_finds(ts, out / 'astc-ro.pack', block=block, bc1_block=bc1)
            self.assertTrue(found and all(found), (block, bc1))
        # looked up at the wrong BC1 block (the global one), the BC1 planes are not in the pack
        wrong = self.runtime_finds(ts, out / 'astc-ro.pack', block=block)
        self.assertFalse(all(wrong))
        self.assertTrue(any(wrong))   # the other formats are
        # the BC1 block is part of the pack's fingerprint
        same = tool.prebuild(str(d), str(out), block, workers=2, log=lambda *_: None, bc1_block=bc1)
        self.assertTrue(same['up_to_date'])
        other = tool.prebuild(str(d), str(out), block, workers=2, log=lambda *_: None, bc1_block=4 if bc1 != 4 else 6)
        self.assertFalse(other['up_to_date'])
        default = tool.prebuild(str(d), str(self.root / 'out_pf_default'), 4, workers=2, log=lambda *_: None)
        self.assertEqual(default['bc1_block'], 4)
        with self.assertRaises(SystemExit): tool.prebuild(str(d), str(self.root / 'out_pf_bad'), 4, bc1_block=3, log=lambda *_: None)

    def test_bc7_at_6x6_and_bc5_kept_at_4x4_is_what_the_runtime_looks_up(self):
        # TVPort's "matched" blocks (backend.MATCHED_BLOCKS): BC1, BC4, BC6H and BC7/BC2/BC3 at 6x6, BC5 at 4x4. The pack must be keyed at the block each format's runtime switch gives it
        d, ts = self.build_tree('tree_m66')
        small = tool.prebuild(str(d), str(self.root / 'out_m66'), 6, workers=2, log=lambda *_: None, bc1_block=6)
        big = tool.prebuild(str(d), str(self.root / 'out_m44'), 4, workers=2, log=lambda *_: None, bc1_block=6)
        self.assertEqual((small['plane_errors'], big['plane_errors']), (0, 0))
        found = self.runtime_finds(ts, self.root / 'out_m66' / 'astc-ro.pack', block=6, bc1_block=6)
        self.assertTrue(found and all(found))
        self.assertFalse(all(self.runtime_finds(ts, self.root / 'out_m66' / 'astc-ro.pack', block=4, bc1_block=6)))   # BC7 planes keyed at 4x4 are not in a 6x6 pack
        self.assertLess(small['astc_bytes'], big['astc_bytes'] * 0.6)   # 3.56 against 8 bits a texel for BC7/BC3/BC2 (BC1 is 6x6 in both)
        ts456 = self.textures456()
        d456 = self.zsdic_tree('tree456_m66', ts456)
        fb = (6, 4, 6)
        rep = tool.prebuild(str(d456), str(self.root / 'out456_m66'), 6, workers=2, log=lambda *_: None, bc1_block=6, fmt_blocks=fb)
        self.assertEqual((rep['plane_errors'], rep['fmt_blocks']), (0, dict(bc4=6, bc5=4, bc6h=6)))
        found = self.runtime_finds(ts456[:4], self.root / 'out456_m66' / 'astc-ro.pack', block=6, bc1_block=6, fmt_blocks=fb)
        self.assertTrue(found and all(found))
        # BC5 is not at 6x6 and BC6H not at 4x4 in this pack: the other combination finds neither format's planes
        other = self.runtime_finds(ts456[:4], self.root / 'out456_m66' / 'astc-ro.pack', block=6, bc1_block=6, fmt_blocks=(6, 6, 4))
        self.assertFalse(any(f for t, f in zip([t for t in ts456[:4] for _ in range(t.mips * t.layers)], other) if t.fmt in (0x1e01, 0x1f0a)))

    def test_texture_cap_packs_only_the_levels_the_runtime_keeps(self):
        lib = self.lib
        ts = [Texture(0x1a01, 2048, 1024, mips=6, pkg=4), Texture(0x1c01, 1024, 1024, mips=4, layers=2, dim=5, pkg=3), Texture(0x1a06, 1024, 1024, mips=3, layers=6, dim=3, pkg=1),
              Texture(0x1c01, 1024, 512, mips=1, pkg=2), Texture(0x1a06, 600, 300, mips=2, pkg=1)]
        d = self.root / 'captree'
        d.mkdir()
        (d / 'a.bntx').write_bytes(bntx(lib, ts))
        out = self.root / 'capout'
        base = tool.prebuild(str(d), str(self.root / 'capfull'), 4, workers=2, log=lambda *_: None)
        rep = tool.prebuild(str(d), str(out), 4, workers=2, log=lambda *_: None, max_dim=512)
        self.assertEqual(rep['max_dim'], 512)
        # 2048x1024 x6 mips: levels 0-1 left out (1024 > 512); 1024 array x4: level 0 left out; cube and a single-level texture are never cut; 600x300 x2: level 0 (600 > 512) left out, the last level stays
        kept = (6 - 2) + (4 - 1) * 2 + 3 * 6 + 1 + 1
        self.assertEqual(rep['unique_planes'], kept)
        self.assertEqual(base['unique_planes'], 6 + 4 * 2 + 3 * 6 + 1 + 2)
        self.assertLess(rep['pack_bytes'], base['pack_bytes'])
        absent = []
        found = self.runtime_finds(ts, out / 'astc-ro.pack', cap=512, absent=absent)
        self.assertTrue(found and all(found), 'a plane the runtime asks for under the cap is missing from the pack')
        self.assertEqual(len(absent), 2 * 2 + 1 * 2 + 1)   # the BC1 texture is looked up under both its NVN formats
        self.assertTrue(all(absent), 'the pack holds a level the runtime skips under the cap')
        # a cap change is another pack; the same cap is the same pack
        self.assertTrue(tool.prebuild(str(d), str(out), 4, workers=2, log=lambda *_: None, max_dim=512)['up_to_date'])
        self.assertFalse(tool.prebuild(str(d), str(out), 4, workers=2, log=lambda *_: None, max_dim=256)['up_to_date'])

    def test_pack_is_sorted_and_shares_the_bc1_payloads(self):
        d, ts = self.build_tree('tree2')
        out = self.root / 'out2'
        tool.prebuild(str(d), str(out), 4, workers=2, log=lambda *_: None)
        data = (out / 'astc-ro.pack').read_bytes()
        count, ioff, size = struct.unpack_from('<QQQ', data, 16)
        self.assertEqual(size, len(data))
        self.assertEqual(ioff + 48 * count, len(data))
        keys = [data[ioff + 48 * i:ioff + 48 * i + 32] for i in range(count)]
        self.assertEqual(keys, sorted(set(keys)))
        offsets = [struct.unpack_from('<Q', data, ioff + 48 * i + 32)[0] for i in range(count)]
        self.assertLess(len(set(offsets)), count)   # the BC1 planes' second key points at the same payload
        self.assertTrue(all(o % 16 == 0 for o in offsets))

    def test_incremental(self):
        d, ts = self.build_tree('tree3')
        out = self.root / 'out3'
        first = tool.prebuild(str(d), str(out), 4, workers=2, log=lambda *_: None)
        self.assertFalse(first['up_to_date'])
        stamp = (out / 'astc-ro.pack').stat().st_mtime_ns
        again = tool.prebuild(str(d), str(out), 4, workers=2, log=lambda *_: None)
        self.assertTrue(again['up_to_date'])
        self.assertEqual((out / 'astc-ro.pack').stat().st_mtime_ns, stamp)
        os.utime(d / 'plain.bntx', (1, 1))   # an input changed: rebuilt, from the entries already encoded
        third = tool.prebuild(str(d), str(out), 4, workers=2, log=lambda *_: None)
        self.assertFalse(third['up_to_date'])
        self.assertEqual(third['encoded_now'], 0)
        six = tool.prebuild(str(d), str(out), 6, workers=2, log=lambda *_: None)   # another block size is another pack
        self.assertFalse(six['up_to_date'])
        self.assertNotEqual(six['unique_planes'], 0)

    def test_scan_only_writes_no_pack(self):
        d, ts = self.build_tree('tree4')
        rep = tool.prebuild(str(d), str(self.root / 'out4'), 4, workers=1, scan_only=True, log=lambda *_: None)
        self.assertEqual(rep['converted_textures'] + rep['repeated_textures'], 8)
        self.assertFalse((self.root / 'out4' / 'astc-ro.pack').exists())

    def test_a_switch2_game_is_keyed_in_the_switch2_gob_order(self):
        # The Switch 2 orders a GOB's 16-byte pieces otherwise than the Switch (nvn_deswizzle.h nvn_gob_switch2); the runtime takes the order from the sdk module ("spec: Ounce",
        # loader.c dm_sdk_ounce). A pack keyed in the other order holds the keys of a shuffled image, which the runtime never asks for: Ocarina of Time (Switch 2) missed most of its
        # prebuilt planes, and with Store textures once their tags drew woven lamps and leaves with holes
        ts = [Texture(0x1c01, 64, 64, mips=3, pkg=2), Texture(0x1a06, 48, 40, mips=2, pkg=1), Texture(0x1d01, 64, 32, mips=2, pkg=0)]
        build = self.root / 's2build'; v = build / 'extract' / 'v1'
        (v / 'ExeFS').mkdir(parents=True); (v / 'RomFS').mkdir()
        (v / 'ExeFS' / 'sdk').write_bytes(nso_with(b'FS_ACCESS: { sdk_version: 20.5.19, spec: Ounce }\0'))
        romfs = tool.find_romfs(str(build))
        try:
            tool.lib_open(self.libpath, 1)   # the game tiled its textures in the Switch 2's order, and the runtime reads them so
            (v / 'RomFS' / 't.bntx').write_bytes(bntx(self.lib, ts, platform=b'Ounc'))
            self.assertEqual(tool.gob_switch2(romfs), 1)
            rep = tool.prebuild(str(build), str(self.root / 's2out'), 4, workers=2, log=lambda *_: None)
            self.assertEqual(rep['gob'], 'switch2')
            found = self.runtime_finds(ts, self.root / 's2out' / 'astc-ro.pack')
            self.assertTrue(found and all(found), 'a plane the runtime reads in the Switch 2 order is missing from the pack')
            # keyed in the Switch's order (what the tools did before): the runtime misses the planes past two block rows, and the pack's fingerprint differs
            rep1 = tool.prebuild(str(build), str(self.root / 's1out'), 4, workers=2, log=lambda *_: None, gob=0)
            self.assertEqual(rep1['gob'], 'switch')
            tool.lib_open(self.libpath, 1)
            self.assertIn(False, self.runtime_finds(ts, self.root / 's1out' / 'astc-ro.pack'))
            self.assertNotEqual(tool.read_pack_header(str(self.root / 's1out' / 'astc-ro.pack'))['fingerprint'],
                                tool.read_pack_header(str(self.root / 's2out' / 'astc-ro.pack'))['fingerprint'])
            self.assertNotEqual(tool.fingerprint(romfs, 4, gob=0), tool.fingerprint(romfs, 4))
        finally:
            tool.lib_open(self.libpath, 0)
        # a Switch 1 SDK, and a RomFS with no ExeFS beside it: the Switch's order
        (v / 'ExeFS' / 'sdk').write_bytes(nso_with(b'FS_ACCESS: { sdk_version: 17.5.0, spec: NX }\0'))
        self.assertEqual(tool.gob_switch2(romfs), 0)
        self.assertEqual(tool.gob_switch2(str(self.root / 'nowhere' / 'RomFS.img')), 0)
        self.assertEqual(tool.gob_of('switch2', romfs), 1)

    def test_build_folder_and_image_are_found(self):
        b = self.root / 'build' / 'extract' / 'v7'
        (b / 'ExeFS').mkdir(parents=True)
        (b / 'RomFS.img').write_bytes(b'DMROMFS1')
        (self.root / 'build' / 'extract' / 'v10').mkdir()
        (self.root / 'build' / 'extract' / 'v10' / 'RomFS.img').write_bytes(b'DMROMFS1')
        self.assertTrue(tool.find_romfs(str(self.root / 'build')).endswith('v10/RomFS.img'))


if __name__ == '__main__':
    unittest.main()
