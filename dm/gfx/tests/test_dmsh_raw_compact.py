#!/usr/bin/env python3
"""The raw global memory lookup's last entry in private words (the profile key shader_raw_regs, the job's raw_regs; GlobalToStorage.EmitRawLastHolds / EmitRawLastStore): each raw helper, and the
coalesced loads' dmsh_raw_base, keeps the start, span and delta of the pool table entry it chose last (and the entry's index, for the write log, in a helper that writes) in an array of its own, zero at
the start, and tries it before the radix directory.
Through the offline translator (dmsh_xlate, arch sm86): without the option the shader is upstream's, and shader_raw_loop changes nothing; with it the hit's test reads the private words alone. On this
Mac's GPU, over test_dmsh_raw_last's tables (adjacent pools, gaps, pools above and across 4 GiB, an entry with no span): the same reads whatever the lookup before found, each lane in its own order;
a second lookup in the same pool still reads right when it is given an empty table (so it read none), in a load and in dmsh_raw_base; windows that run past the kept entry's end; stores through the
kept entry set its write log bit; and with the read log each entry is logged by the lookup that chose it, stub entries included.
Needs DMSH_TEST_XLATE (the translator) like the other translator tests."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dmsh_raw_last as last   # noqa: E402
import test_dmsh_raw_log as log   # noqa: E402
from test_dmsh_raw_last import ATOMG_INC, EXIT, LDG, LDG128, LDG_PT, MAC_METAL, STORE, Translated, inst, s2r_tid, sts, waiting   # noqa: E402

INTS = r'(?:thread const int& _\d+, ){%d}'
REGS = r', thread spvUnsafeArray<uint, %d>& (_\d+)\)\n\{\n'
HELPER = re.compile(r'(?m)^int (_\d+)\(' + INTS % 2 + r'const device (_\d+)& \w+' + REGS % 5)
RW_LOAD = re.compile(r'(?m)^int (_\d+)\(' + INTS % 2 + r'device (_\d+)& \w+' + REGS % 5)
RW_ATOM = re.compile(r'(?m)^int (_\d+)\(' + INTS % 4 + r'device (_\d+)& \w+, device (_\d+)& \w+' + REGS % 6)
LOG_LOAD = re.compile(r'(?m)^int (_\d+)\(' + INTS % 2 + r'device (_\d+)& \w+, device (_\d+)& \w+' + REGS % 5)
BASE = re.compile(r'(?m)^int dmsh_raw_base\(' + INTS % 3 + r'(?:const )?device (_\d+)& \w+(?:, device (_\d+)& \w+)?((?:, thread [^,]*(?:<uint, 5>)?& _\d+)+)\)\n\{\n')
OFF_FN = re.compile(r'(?m)^int (_\d+)\([^)]+\)\n\{\n    int _\d+ = _\d+ \+ 4;\n    bool ')
ZERO5 = 'spvUnsafeArray<uint, 5>({ 0u, 0u, 0u, 0u, 0u })'
GPU = unittest.skipUnless(shutil.which('xcrun') and sys.platform == 'darwin', 'needs Metal')


def ldg_off(rd, off): return (LDG_PT[0], (LDG_PT[1] & ~(0xff << 16) & ~(0xffffff << 40)) | rd << 16 | off << 40)


@unittest.skipUnless(os.environ.get('DMSH_TEST_XLATE'), 'set DMSH_TEST_XLATE to the offline translator')
class RawCompact(Translated):
    def build(self, code, **opt): return self.translate(b''.join(inst(*waiting(i)) for i in code) + inst(*EXIT), shared=0x1000, **opt)

    def loads(self, **opt): return self.build((s2r_tid(9), s2r_tid(5), LDG, STORE, (LDG[0], LDG[1] | 4 << 40), STORE), **opt)   # test_dmsh_raw_last's two loads

    def coalesced(self, **opt):   # four loads at +0, +4, +16, +32 from one base (test_dmsh_raw_last RawCoalesced)
        return self.build((s2r_tid(9), s2r_tid(5), ldg_off(6, 0), ldg_off(7, 4), ldg_off(8, 16), ldg_off(10, 32), sts(6, 0), sts(7, 4), sts(8, 8), sts(10, 12)), **opt)

    def find(self, rx, msl):
        m = rx.search(msl); self.assertTrue(m, msl[:5000]); return m, msl[m.end():msl.index('\n}\n', m.end())]

    def base_call(self, m, words):   # dmsh_raw_base's private words in its own order: (declarations, arguments), words the array's name
        args, decls, names = [], [], iter(('h0lo', 'h0hi', 'h1lo', 'h1hi', 'sp', 'r1'))
        for p in m.group(3).split(', thread ')[1:]:
            if p.startswith('spvUnsafeArray'): args.append(words)
            else: args.append(next(names)); decls.append(f'uint {args[-1]} = 0u;')
        self.assertEqual(args.count(words), 1); self.assertEqual(len(args), 7)
        return ' '.join(decls), ', '.join(args)

    def run_gpu(self, kernel, runner):
        with tempfile.TemporaryDirectory() as w:
            w = Path(w); (w / 'k.metal').write_text(kernel); (w / 'r.m').write_text(runner)
            r = subprocess.run(MAC_METAL + [str(w / 'k.metal'), '-o', str(w / 'k.air')], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr[-3000:])
            subprocess.run(['xcrun', '-sdk', 'macosx', 'metallib', str(w / 'k.air'), '-o', str(w / 'k.metallib')], check=True)
            subprocess.run(['clang', '-fobjc-arc', '-framework', 'Metal', '-framework', 'Foundation', str(w / 'r.m'), '-o', str(w / 'r')], check=True, capture_output=True)
            out = subprocess.run([str(w / 'r'), str(w / 'k.metallib')], capture_output=True, text=True); return out.stdout + out.stderr

    def test_without_the_option_the_shader_is_upstreams(self):
        for make in (self.loads, self.coalesced):
            msl = make()
            self.assertEqual(msl, make(raw_regs=False)); self.assertEqual(msl, make(raw_loop=True))
            self.assertNotIn('spvUnsafeArray<uint, 5>', msl)

    def test_a_hit_tests_private_words_only(self):
        msl = self.loads(raw_regs=True)
        m, h = self.find(HELPER, msl); rng = re.escape(m.group(3))
        hit = h[:h.index('if (')]
        self.assertRegex(hit, rng + r'\[2\]'); self.assertNotIn('_m0[', hit)   # the span; no table word
        self.assertEqual(sorted(re.findall(rng + r'\[(\d)\] = ', h)), list('01234'))   # a choice writes all five, once
        self.assertEqual(h.count('dmsh_raw_find('), 1)
        main = msl[msl.index('kernel void main0'):]
        self.assertEqual(len(re.findall(r'spvUnsafeArray<uint, 5> _\d+ = ' + re.escape(ZERO5) + ';', main)), 1)   # one array for the helper both loads call, zero at the start

    def test_the_coalesced_lookup_keeps_its_first_entry_only(self):
        m, h = self.find(BASE, self.coalesced(raw_regs=True))
        self.assertNotIn('_m0[', h[:h.index('if (')])
        self.assertEqual(h.count('dmsh_raw_find('), 2)   # the window's start on a miss, and the entry past the first one's end
        self.assertEqual(len(re.findall(r'_\d+\[\d\] = ', h)), 5)

    def test_each_width_has_words_of_its_own(self):
        msl = self.build((s2r_tid(9), s2r_tid(5), LDG, STORE, LDG128, sts(12, 0), sts(15, 12)), raw_regs=True)
        self.assertEqual(msl[msl.index('kernel void main0'):].count(ZERO5 + ';'), 2)

    @GPU
    def test_reads_on_gpu(self):
        m, _ = self.find(HELPER, msl := self.loads(raw_regs=True))
        # lanes start at different steps, so at one step the lanes of a SIMD group hit, miss and leave the pools apart
        for turn in ('s', '(s + int(id)) % 26', '(s * 5 + int(id) * 3) % 26'):
            kernel = (msl[:msl.index('kernel void main0')] +
                      f'kernel void k(const device {m.group(2)}& map [[buffer(0)]], const device uint2* addr [[buffer(1)]], device int* out [[buffer(2)]], uint id [[thread_position_in_grid]])\n'
                      '{\n    spvUnsafeArray<uint, 5> range = ' + ZERO5 + ';\n    for (int s = 0; s < 26; s++)\n    {\n'
                      f'        int t = {turn}, lo = int(addr[id * 26 + t].x), hi = int(addr[id * 26 + t].y);\n        out[id * 26 + t] = {m.group(1)}(lo, hi, map, range);\n    }}\n}}\n')
            self.assertIn('bad 0 of 1664', self.run_gpu(kernel, last.RUNNER), turn)

    @GPU
    def test_a_hit_reads_no_table_word_on_gpu(self):
        m, _ = self.find(HELPER, msl := self.loads(raw_regs=True))
        # each address first through the table, then 4 bytes on through a table that holds nothing: right wherever the first found a pool with a span, else 0
        kernel = (msl[:msl.index('kernel void main0')] +
                  f'kernel void k(const device {m.group(2)}& map [[buffer(0)]], const device uint2* addr [[buffer(1)]], device int* out [[buffer(2)]], uint id [[thread_position_in_grid]])\n'
                  '{\n    for (int s = 0; s < 26; s++)\n    {\n        spvUnsafeArray<uint, 5> range = ' + ZERO5 + ';\n        int lo = int(addr[id * 26 + s].x), hi = int(addr[id * 26 + s].y);\n'
                  f'        int first = {m.group(1)}(lo, hi, map, range);\n        const device {m.group(2)}& none = *reinterpret_cast<const device {m.group(2)}*>(reinterpret_cast<const device char*>(&map) + {EMPTY});\n'
                  f'        int again = {m.group(1)}(lo, hi, none, range);\n        out[id * 26 + s] = again == (range[2] != 0u ? first : 0) ? first : -1;\n    }}\n}}\n')
        self.assertIn('bad 0 of 1664', self.run_gpu(kernel, with_empty_table(last.RUNNER)))

    @GPU
    def test_coalesced_reads_on_gpu(self):
        msl = self.coalesced(raw_regs=True)
        m, _ = self.find(BASE, msl); off_fn = OFF_FN.search(msl); self.assertTrue(off_fn, msl[:4000])
        decls, args = self.base_call(m, 'range')
        # the runner's windows (inside pools, past their ends into the next pool, a gap or nothing) in several orders with one set of kept words; then each once more, the start's entry from the words alone
        for order in ('i', '7 - i', '(i * 3 + 2) % 8', '(i * 5 + 1) % 8'):
            for empty in (0, 1):
                again = (f'        if (range[2] != 0u && r0 >= 36)\n        {{\n            const device {m.group(1)}& none = *reinterpret_cast<const device {m.group(1)}*>(reinterpret_cast<const device char*>(&map) + {EMPTY});\n'
                         f'            r0 = dmsh_raw_base(lo, hi, 36, none, {args});\n        }}\n') if empty else ''
                kernel = (msl[:msl.index('kernel void main0')] +
                          f'kernel void k(const device {m.group(1)}& map [[buffer(0)]], const device uint2* bases [[buffer(1)]], device int* out [[buffer(2)]])\n'
                          '{\n    ' + decls + '\n    spvUnsafeArray<uint, 5> range = ' + ZERO5 + ';\n    const int offs[4] = {0, 4, 16, 32};\n    for (int i = 0; i < 8; i++)\n    {\n'
                          f'        int n = {order}, lo = int(bases[n].x), hi = int(bases[n].y);\n        int r0 = dmsh_raw_base(lo, hi, 36, map, {args});\n' + again +
                          f'        for (int j = 0; j < 4; j++)\n            out[n * 4 + j] = {off_fn.group(1)}(int(h0lo), int(h0hi), r0, int(h1lo), int(h1hi), int(sp), int(r1), offs[j]);\n    }}\n}}\n')
                self.assertIn('bad 0 of 32', self.run_gpu(kernel, with_empty_table(last.COALESCE_RUNNER)), (order, empty))

    @GPU
    def test_writes_through_the_kept_entry_log_it_on_gpu(self):
        msl = self.build((s2r_tid(9), s2r_tid(5), LDG, STORE, ATOMG_INC, STORE), raw_regs=True)
        self.find(RW_LOAD, msl); m, h = self.find(RW_ATOM, msl)
        self.assertEqual(sorted(re.findall(re.escape(m.group(4)) + r'\[(\d)\] = ', h)), list('012345'))   # the index too
        # two rounds over A, A, B, A, C (no span), nothing: each write lands once a round in its own pool, and the log holds the three entries and no other bit
        kernel = (msl[:msl.index('kernel void main0')] +
                  f'kernel void k(device {m.group(2)}& map [[buffer(0)]], device {m.group(3)}& log [[buffer(1)]], const device uint2* addr [[buffer(2)]], device int* out [[buffer(3)]])\n'
                  '{\n    spvUnsafeArray<uint, 6> range = spvUnsafeArray<uint, 6>({ 0u, 0u, 0u, 0u, 0u, 0u });\n    const int seq[6] = {2, 0, 3, 1, 4, 5};\n'
                  f'    for (int r = 0; r < 2; r++) for (int s = 0; s < 6; s++) {{ int n = seq[s]; out[r * 6 + n] = {m.group(1)}(int(addr[n].x), int(addr[n].y), r, r + 1, map, log, range); }}\n}}\n')
        out = self.run_gpu(kernel, WRITE_RUNNER)
        self.assertIn('ok=1 bits=0xe others=0', out)

    @GPU
    def test_the_read_log_names_every_entry_read_on_gpu(self):
        msl = self.loads(raw_regs=True, raw_read_log=True)
        m, h = self.find(LOG_LOAD, msl)
        self.assertEqual(h.count('atomic_fetch_or_explicit'), 1); self.assertLess(h.index('dmsh_raw_find('), h.index('atomic_fetch_or_explicit'))
        kernel = (msl[:msl.index('kernel void main0')] +
                  f'kernel void k(device {m.group(2)}& map [[buffer(0)]], device {m.group(3)}& log [[buffer(1)]], const device uint2* addr [[buffer(2)]], device uint* out [[buffer(3)]], uint id [[thread_position_in_grid]])\n'
                  '{\n    spvUnsafeArray<uint, 5> range = ' + ZERO5 + ';\n    for (int s = 0; s < 8; s++)\n    {\n        int lo = int(addr[id * 8 + s].x), hi = int(addr[id * 8 + s].y);\n'
                  f'        out[id * 8 + s] = uint({m.group(1)}(lo, hi, map, log, range));\n    }}\n}}\n')
        self.assertIn('bad 0 of 512, write bits 0, read bits 3 (word 0: 0xe)', self.run_gpu(kernel, spans(log.RUNNER)))   # the stub B reads zeros and is logged

    @GPU
    def test_the_coalesced_read_log_on_gpu(self):
        msl = self.coalesced(raw_regs=True, raw_read_log=True)
        m, _ = self.find(BASE, msl); decls, args = self.base_call(m, 'range')
        kernel = (msl[:msl.index('kernel void main0')] +
                  f'kernel void k(device {m.group(1)}& map [[buffer(0)]], device {m.group(2)}& log [[buffer(1)]], const device uint2* bases [[buffer(2)]])\n'
                  '{\n    ' + decls + '\n    spvUnsafeArray<uint, 5> range = ' + ZERO5 + ';\n    for (int i = 0; i < 2; i++)\n    {\n        int lo = int(bases[i].x), hi = int(bases[i].y);\n'
                  f'        dmsh_raw_base(lo - 64 * i, hi, 36, map, log, {args});\n        dmsh_raw_base(lo, hi, 36, map, log, {args});\n    }}\n}}\n')   # the second window's start is a hit, and its straddle still logs the stub B
        self.assertIn('write bits 0, read bits 3 (word 0: 0xe)', self.run_gpu(kernel, spans(log.BASE_RUNNER)))


# a second, all-zero table (an empty directory) behind the first in the same buffer, for lookups that must not need one
def with_empty_table(runner):
    a = 'newBufferWithLength:MAP_ENTRIES * 32 + 65536 '
    assert a in runner
    return runner.replace(a, 'newBufferWithLength:2 * (MAP_ENTRIES * 32 + 65536) ')


def spans(runner):   # test_dmsh_raw_log's table with each entry's span, as the host writes it
    a = 'if (p == 1) t[(p + 1) * 8 + 6] = 1;'
    assert a in runner
    return runner.replace(a, 't[(p + 1) * 8 + 7] = WORDS * 4; ' + a)


EMPTY = str(last.dmsh_abi.GMEM_MAP_ENTRIES * 32 + 65536)
WRITE_RUNNER = last.MAP_DEFINES + '''#import <Metal/Metal.h>
#include <stdio.h>
int main(int ac, char **av) { @autoreleasepool {
    id<MTLDevice> d = MTLCreateSystemDefaultDevice(); NSError *e = nil;
    id<MTLLibrary> l = [d newLibraryWithURL:[NSURL fileURLWithPath:@(av[1])] error:&e]; if (!l) { puts(e.description.UTF8String); return 2; }
    id<MTLComputePipelineState> ps = [d newComputePipelineStateWithFunction:[l newFunctionWithName:@"k"] error:&e]; if (!ps) { puts(e.description.UTF8String); return 2; }
    id<MTLBuffer> pool[3], map = [d newBufferWithLength:MAP_ENTRIES * 32 + 65536 options:MTLResourceStorageModeShared], log = [d newBufferWithLength:MAP_ENTRIES / 8 options:MTLResourceStorageModeShared];
    uint32_t *t = map.contents; memset(t, 0, map.length); memset(log.contents, 0, MAP_ENTRIES / 8); for (int k = 1; k < MAP_ENTRIES; k++) memset(t + k * 8, 0xff, 8);
    uint64_t guest[3] = {0x10000000ull, 0x10001000ull, 0x3fffff800ull};
    for (int p = 0; p < 3; p++) {
        pool[p] = [d newBufferWithLength:4096 options:MTLResourceStorageModeShared]; memset(pool[p].contents, 0, 4096);
        uint64_t s = guest[p], *ent = (uint64_t *)(t + (p + 1) * 8); ent[0] = s; ent[1] = s + 4096; ent[2] = pool[p].gpuAddress - s; t[(p + 1) * 8 + 6] = 0; t[(p + 1) * 8 + 7] = p < 2 ? 4096 : 0;
    }
    radix_build(t, 3);
    id<MTLBuffer> addr = [d newBufferWithLength:6 * 8 options:MTLResourceStorageModeShared], out = [d newBufferWithLength:12 * 4 options:MTLResourceStorageModeShared];
    uint64_t *a = addr.contents; a[0] = guest[0] + 8; a[1] = guest[0] + 0xffc; a[2] = guest[0]; a[3] = guest[1]; a[4] = guest[2] + 0x804; a[5] = guest[1] + 4096;
    id<MTLCommandQueue> q = [d newCommandQueue]; id<MTLCommandBuffer> c = [q commandBuffer]; id<MTLComputeCommandEncoder> ce = [c computeCommandEncoder];
    [ce setComputePipelineState:ps]; [ce setBuffer:map offset:0 atIndex:0]; [ce setBuffer:log offset:0 atIndex:1]; [ce setBuffer:addr offset:0 atIndex:2]; [ce setBuffer:out offset:0 atIndex:3];
    for (int p = 0; p < 3; p++) [ce useResource:pool[p] usage:MTLResourceUsageRead | MTLResourceUsageWrite];
    [ce dispatchThreads:MTLSizeMake(1, 1, 1) threadsPerThreadgroup:MTLSizeMake(1, 1, 1)]; [ce endEncoding]; [c commit]; [c waitUntilCompleted];
    const uint32_t *p0 = pool[0].contents, *p1 = pool[1].contents, *p2 = pool[2].contents, *lg = log.contents; const int *got = out.contents; int others = 0, bad = 0, sum = 0;
    for (int i = 1; i < MAP_ENTRIES / 32; i++) others += __builtin_popcount(lg[i]);
    for (int r = 0; r < 2; r++) for (int n = 0; n < 6; n++) if (got[r * 6 + n] != (n == 5 ? 0 : r)) bad++;   // compare r, store r + 1: returns what was there
    for (int p = 0; p < 3; p++) for (int i = 0; i < 1024; i++) sum += (int)((uint32_t *)pool[p].contents)[i];
    printf("ok=%d bits=0x%x others=%d\\n", !bad && sum == 10 && p0[2] == 2 && p0[0x3ff] == 2 && p0[0] == 2 && p1[0] == 2 && p2[0x201] == 2, lg[0], others); return 0;
} }
'''


if __name__ == '__main__':
    unittest.main()
