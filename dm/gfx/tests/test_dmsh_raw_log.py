#!/usr/bin/env python3
"""The raw global memory read log (GlobalToStorage.EmitRawReadLog, the job's raw_read_log; the profile key shader_raw_read_log, which nvn_mtl.m DM_NVN_GMEM_MODE=learned needs): through the offline
translator (dmsh_xlate, arch sm86) a raw load sets the bit of the pool table entry it resolved, past the write bitmap's words, in its own helper and in the coalesced loads' dmsh_raw_base (both entries of
a straddling window); without the option nothing is logged. On this Mac's GPU, with a table built as the host builds it (nvn_gmem_map.h) of resident pools and a stub (its delta pointing into a page of zeros), a load of
a resident pool reads its bytes, a load of the stub reads 0, each sets its own entry's read bit, a pool nobody reads sets none, and the write bitmap stays empty.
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
from test_dmsh_raw_last import HDR_ARGS_MSL, HDR_LOAD_MSL, MAC_METAL, MAP_DEFINES, LDG, LDG_PT, STORE, EXIT, Translated, inst, waiting, s2r_tid, sts   # noqa: E402
import dmsh_abi   # noqa: E402

LOG_WORD = dmsh_abi.GMEM_MAP_ENTRIES // 32   # the read log's first word, past the write bitmap
INT = r'thread const int& _\d+, '
LOG_HELPER = re.compile(r'(?m)^int (_\d+)\((?:' + INT + r'){12}(?:const )?device (_\d+)& \w+, device (_\d+)& \w+\)\n\{\n')   # address, the 10 words of the table's header
RAW_BASE = re.compile(r'(?m)^int dmsh_raw_base\((?:' + INT + r'){13}(?:const )?device (_\d+)& \w+, device (_\d+)& \w+((?:, thread uint& _\d+)+)\)\n\{\n')

# Pools A (entry 1), B (entry 2, a stub), C (entry 3) and D (entry 4, never read), disjoint 4 KiB ranges. A, C and D are real buffers; B's delta points into the zero page, whose bytes are 0
SETUP = MAP_DEFINES + '''#import <Metal/Metal.h>
#include <stdio.h>
#include <string.h>
enum { POOLS = 4, WORDS = 1024, LANES = 64, STEPS = 8, ENTRIES = MAP_ENTRIES };
static const uint64_t GUEST[POOLS] = {0x10000000ull, 0x10001000ull, 0x10002000ull, 0x10003000ull};
static uint32_t value(int p, uint64_t off) { return (uint32_t)(p + 1) << 24 | (uint32_t)(off / 4); }
int main(int ac, char **av) { @autoreleasepool {
    id<MTLDevice> d = MTLCreateSystemDefaultDevice(); NSError *e = nil;
    id<MTLLibrary> l = [d newLibraryWithURL:[NSURL fileURLWithPath:@(av[1])] error:&e]; if (!l) { puts(e.description.UTF8String); return 2; }
    id<MTLComputePipelineState> ps = [d newComputePipelineStateWithFunction:[l newFunctionWithName:@"k"] error:&e]; if (!ps) { puts(e.description.UTF8String); return 2; }
    id<MTLBuffer> pool[POOLS], zb = nil;
    id<MTLBuffer> log = [d newBufferWithLength:ENTRIES / 8 * 2 options:MTLResourceStorageModeShared];
    memset(log.contents, 0, ENTRIES / 8 * 2);
    for (int p = 0; p < POOLS; p++) {
        pool[p] = [d newBufferWithLength:WORDS * 4 options:MTLResourceStorageModeShared]; uint32_t *w = pool[p].contents; for (int i = 0; i < WORDS; i++) w[i] = p == 1 ? 0 : value(p, i * 4);   // B is the stub: a page of zeros behind its entry
    }
    id<MTLBuffer> map = build_gmem_map(d, pool, GUEST, POOLS, WORDS * 4, &zb);
    ((uint32_t *)((uint8_t *)map.contents + (size_t)MAP_ENTRIES * DMSH_GMEM_MAP_ENTRY))[DMSH_GMEM_HDR_RLOG] = ac > 2 ? 0 : 1;   // as the host in learned mode; any second argument: not asked
'''
RUNNER = SETUP + '''    // each lane: A, A again (the same entry), B, C, B again, A, C, an address in no pool
    static const int64_t SEQ[STEPS][2] = {{0, 0}, {0, 4}, {1, 8}, {2, 16}, {1, 12}, {0, 20}, {2, 24}, {-1, 0x20000000}};
    id<MTLBuffer> addr = [d newBufferWithLength:LANES * STEPS * 8 options:MTLResourceStorageModeShared], out = [d newBufferWithLength:LANES * STEPS * 4 options:MTLResourceStorageModeShared];
    uint64_t *a = addr.contents; uint32_t want[LANES * STEPS];
    for (int lane = 0; lane < LANES; lane++) for (int s = 0; s < STEPS; s++) {
        int64_t p = SEQ[s][0]; uint64_t off = (uint64_t)SEQ[s][1] + (uint64_t)(lane * 8) % (WORDS * 4 - 64);
        a[lane * STEPS + s] = p < 0 ? (uint64_t)SEQ[s][1] : GUEST[p] + off; want[lane * STEPS + s] = p < 0 || p == 1 ? 0 : value((int)p, off);
    }
    id<MTLCommandQueue> q = [d newCommandQueue]; id<MTLCommandBuffer> c = [q commandBuffer]; id<MTLComputeCommandEncoder> ce = [c computeCommandEncoder];
    [ce setComputePipelineState:ps]; [ce setBuffer:map offset:0 atIndex:0]; [ce setBuffer:log offset:0 atIndex:1]; [ce setBuffer:addr offset:0 atIndex:2]; [ce setBuffer:out offset:0 atIndex:3];
    for (int p = 0; p < POOLS; p++) [ce useResource:pool[p] usage:MTLResourceUsageRead]; [ce useResource:zb usage:MTLResourceUsageRead];
    [ce dispatchThreads:MTLSizeMake(LANES, 1, 1) threadsPerThreadgroup:MTLSizeMake(32, 1, 1)]; [ce endEncoding]; [c commit]; [c waitUntilCompleted];
    const uint32_t *got = out.contents; int bad = 0;
    for (int i = 0; i < LANES * STEPS; i++) if (got[i] != want[i]) { if (bad++ < 8) printf("lane %d step %d: read 0x%x, want 0x%x\\n", i / STEPS, i % STEPS, got[i], want[i]); }
    const uint32_t *lg = log.contents; int wset = 0, rset = 0; uint32_t rbits = 0;
    for (int i = 0; i < ENTRIES / 32; i++) { wset += __builtin_popcount(lg[i]); rset += __builtin_popcount(lg[ENTRIES / 32 + i]); }
    rbits = lg[ENTRIES / 32];
    printf("bad %d of %d, write bits %d, read bits %d (word 0: 0x%x)\\n", bad, LANES * STEPS, wset, rset, rbits); return 0;
} }
'''
BASE_RUNNER = SETUP + '''    // a window inside C, and one that starts 8 bytes before the end of A and runs into the stub B
    uint32_t bases[4] = {(uint32_t)GUEST[2], 0, (uint32_t)(GUEST[0] + WORDS * 4 - 8), 0};
    id<MTLCommandQueue> q = [d newCommandQueue]; id<MTLCommandBuffer> c = [q commandBuffer]; id<MTLComputeCommandEncoder> ce = [c computeCommandEncoder];
    [ce setComputePipelineState:ps]; [ce setBuffer:map offset:0 atIndex:0]; [ce setBuffer:log offset:0 atIndex:1]; [ce setBytes:bases length:sizeof bases atIndex:2];
    [ce useResource:zb usage:MTLResourceUsageRead]; for (int p = 0; p < POOLS; p++) [ce useResource:pool[p] usage:MTLResourceUsageRead];
    [ce dispatchThreads:MTLSizeMake(1, 1, 1) threadsPerThreadgroup:MTLSizeMake(1, 1, 1)]; [ce endEncoding]; [c commit]; [c waitUntilCompleted];
    const uint32_t *lg = log.contents; int wset = 0, rset = 0;
    for (int i = 0; i < ENTRIES / 32; i++) { wset += __builtin_popcount(lg[i]); rset += __builtin_popcount(lg[ENTRIES / 32 + i]); }
    printf("write bits %d, read bits %d (word 0: 0x%x)\\n", wset, rset, lg[ENTRIES / 32]); return 0;
} }
'''


@unittest.skipUnless(os.environ.get('DMSH_TEST_XLATE'), 'set DMSH_TEST_XLATE to the offline translator')
class RawLog(Translated):
    def msl(self, **opt):
        code = (s2r_tid(9), s2r_tid(5), LDG, STORE)
        return self.translate(b''.join(inst(*waiting(i)) for i in code) + inst(*EXIT), shared=0x1000, **opt)

    def coalesced(self, **opt):   # four loads at +0, +4, +16, +32 from one base (test_dmsh_raw_last RawCoalesced)
        def ldg_off(rd, off): return (LDG_PT[0], (LDG_PT[1] & ~(0xff << 16) & ~(0xffffff << 40)) | rd << 16 | off << 40)
        code = (s2r_tid(9), s2r_tid(5), ldg_off(6, 0), ldg_off(7, 4), ldg_off(8, 16), ldg_off(10, 32), sts(6, 0), sts(7, 4), sts(8, 8), sts(10, 12))
        return self.translate(b''.join(inst(*waiting(i)) for i in code) + inst(*EXIT), shared=0x1000, **opt)

    def test_without_the_option_nothing_is_logged(self):
        for msl in (self.msl(), self.coalesced()):
            self.assertNotIn('atomic_fetch_or', msl)

    def test_with_the_option_a_load_logs_its_entry_past_the_write_bitmap(self):
        msl = self.msl(raw_read_log=True)
        m = LOG_HELPER.search(msl)
        self.assertTrue(m, msl[:3000])
        helper = msl[m.end():msl.index('\n}\n', m.end())]
        self.assertEqual(len(re.findall(r'atomic_fetch_or_explicit', helper)), 1)   # one log per helper, the lookup's
        self.assertRegex(helper, rf'\+ {LOG_WORD};')
        self.assertLess(helper.index('dmsh_raw_find('), helper.index('atomic_fetch_or_explicit'))   # after either path of the lookup

    def test_coalesced_loads_log_both_entries_in_their_lookup(self):
        msl = self.coalesced(raw_read_log=True)
        m = RAW_BASE.search(msl)
        self.assertTrue(m, msl[:3000])
        body = msl[m.end():msl.index('\n}\n', m.end())]
        self.assertEqual(len(re.findall(r'atomic_fetch_or_explicit', body)), 2)

    def run_gpu(self, kernel, runner, *extra):
        with tempfile.TemporaryDirectory() as w:
            w = Path(w)
            (w / 'k.metal').write_text(kernel)
            r = subprocess.run(MAC_METAL + [str(w / 'k.metal'), '-o', str(w / 'k.air')], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr[-3000:])
            subprocess.run(['xcrun', '-sdk', 'macosx', 'metallib', str(w / 'k.air'), '-o', str(w / 'k.metallib')], check=True)
            (w / 'r.m').write_text(runner)
            subprocess.run(['clang', '-fobjc-arc', '-framework', 'Metal', '-framework', 'Foundation', '-I', str(Path(__file__).resolve().parents[1] / 'nvn'), str(w / 'r.m'), '-o', str(w / 'r')], check=True, capture_output=True)
            out = subprocess.run([str(w / 'r'), str(w / 'k.metallib'), *extra], capture_output=True, text=True)
            return out.stdout + out.stderr

    @unittest.skipUnless(shutil.which('xcrun') and sys.platform == 'darwin', 'needs Metal')
    def test_reads_and_logs_on_gpu(self):
        msl = self.msl(raw_read_log=True)
        m = LOG_HELPER.search(msl)
        kernel = (msl[:msl.index('kernel void main0')] +
                  f'kernel void k(device {m.group(2)}& map [[buffer(0)]], device {m.group(3)}& log [[buffer(1)]], const device uint2* addr [[buffer(2)]], device uint* out [[buffer(3)]], uint id [[thread_position_in_grid]])\n'
                  '{\n' + HDR_LOAD_MSL + '    for (int s = 0; s < 8; s++)\n    {\n        int lo = int(addr[id * 8 + s].x), hi = int(addr[id * 8 + s].y);\n'
                  f'        out[id * 8 + s] = uint({m.group(1)}(lo, hi, {HDR_ARGS_MSL}, map, log));\n    }}\n}}\n')
        out = self.run_gpu(kernel, RUNNER)
        self.assertIn('bad 0 of 512, write bits 0, read bits 3 (word 0: 0xe)', out)   # entries 1, 2 and 3: 0b1110; entry 4 (D) unread
        self.assertIn('bad 0 of 512, write bits 0, read bits 0', self.run_gpu(kernel, RUNNER, 'off'))   # the header does not ask: the same reads, nothing logged

    @unittest.skipUnless(shutil.which('xcrun') and sys.platform == 'darwin', 'needs Metal')
    def test_coalesced_lookup_logs_on_gpu(self):
        msl = self.coalesced(raw_read_log=True)
        m = RAW_BASE.search(msl)
        words = m.group(3).count('thread uint&')
        kernel = (msl[:msl.index('kernel void main0')] +
                  f'kernel void k(device {m.group(1)}& map [[buffer(0)]], device {m.group(2)}& log [[buffer(1)]], const device uint2* bases [[buffer(2)]])\n'
                  '{\n' + HDR_LOAD_MSL + '    ' + ' '.join(f'uint w{n} = 0u;' for n in range(words)) + '\n    for (int i = 0; i < 2; i++)\n    {\n        int lo = int(bases[i].x), hi = int(bases[i].y);\n'
                  '        dmsh_raw_base(lo, hi, 36, ' + HDR_ARGS_MSL + ', map, log, ' + ', '.join(f'w{n}' for n in range(words)) + ');\n    }\n}\n')
        out = self.run_gpu(kernel, BASE_RUNNER)
        self.assertIn('write bits 0, read bits 3 (word 0: 0xe)', out)   # C by its own window; A and the stub B by the straddling one


if __name__ == '__main__':
    unittest.main()
