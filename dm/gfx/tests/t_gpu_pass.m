// GPU pass efficiency (DM_NVN_BARRIER=game): the draw-pass entry barrier decision, with an image heap present too (upstream's draw barriers, e7750541: no full
// barrier for it, the start barriers flush the aliases). ./t_gpu_pass
#include "../nvn/nvn_mtl.m"
void *front_metal_layer(void) { return NULL; }
module_t *module_of(const void *p) { (void)p; return NULL; }
module_t *g_mod; int g_nmod;
void svc_thread_dump(void) {}
uint64_t now_ns(void) { return bp_now(); }
static int checks, failed;
#define CHECK(c, label) do { checks++; if (!(c)) { failed++; fprintf(stderr, "FAIL: %s (line %d)\n", label, __LINE__); } } while (0)
static tex_t ta = {.magic=MAGIC('T','E','X',0), .serial=99601}, tb = {.magic=MAGIC('T','E','X',0), .serial=99602}, tc = {.magic=MAGIC('T','E','X',0), .serial=99603};
static id<MTLTexture> g_ha, g_hb; static id<MTLHeap> g_heap;

static void pass(id<MTLTexture> t, const char *what) {
    (void)what;
    MTL4RenderPassDescriptor *p = [MTL4RenderPassDescriptor new];
    p.colorAttachments[0].texture = t; p.colorAttachments[0].loadAction = MTLLoadActionClear; p.colorAttachments[0].storeAction = MTLStoreActionStore;
    p.colorAttachments[0].clearColor = MTLClearColorMake(1, 0, 0, 1);
    id<MTL4RenderCommandEncoder> e = enc_r_begin_pass(p); enc_r_end_pass(e);
}
static void barrier_case(void) {   // its game barrier orders indirect data, which takes the full entry barrier (an ORDER_PRIMITIVES one alone waits for a draw that needs it, DM_NVN_BARRIER_PRIM)
    uint64_t w0[6], w1[6], s0, f0, s1, f1;
    id<MTLTexture> plain = tex_mtl(&ta);
    // 1. no image heap: the relaxed barriers as before (the first pass of a run is full, the rest saved; a game barrier makes one full)
    state_reset(); memset(&R, 0, sizeof R); mtl_sub_begin(); g_last_end_relaxed = 0; g_game_barrier = 0;
    mtl_barrier_stats(&s0, &f0); mtl_barrier_why(w0);
    pass(plain, "a"); pass(plain, "b"); pass(plain, "c"); g_game_barrier = NVN_BARRIER_ORDER_INDIRECT_DATA_BIT; pass(plain, "d"); pass(plain, "e");
    mtl_barrier_stats(&s1, &f1); mtl_barrier_why(w1);
    CHECK(f1 - f0 == 2 && s1 - s0 == 3, "no heap: first pass and the pass after a game barrier are full, the other three saved");
    CHECK(w1[4] - w0[4] == 1 && w1[3] - w0[3] == 1, "no heap: reasons are 'previous encoder not relaxed' and 'game barrier'");
    CHECK(mtl_wait(mtl_sub_commit(), 5000000000ull), "submission completes");
    // 2. an image heap exists (one live family): no pass takes the full barrier for it; every start barrier carries the resource-alias flush (start_vis), a skipped one before the fragments
    NvImageHeap *owner = [NvImageHeap new]; owner->heap = g_heap; atomic_fetch_add(&g_image_heap_n, 1);
    objc_setAssociatedObject(g_ha, &g_image_heap_owner_key, owner, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    objc_setAssociatedObject(g_hb, &g_image_heap_owner_key, owner, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    state_reset(); memset(&R, 0, sizeof R); mtl_sub_begin(); g_last_end_relaxed = 0; g_game_barrier = 0; g_pass_swrite = 0;
    CHECK(start_vis() & MTL4VisibilityOptionResourceAlias, "with an image heap the start barriers carry the resource-alias flush");
    mtl_barrier_stats(&s0, &f0); mtl_barrier_why(w0);
    pass(plain, "1"); pass(plain, "2"); pass(plain, "3");   // full, saved, saved
    pass(g_ha, "h");                                        // heap attachment: saved (its aliases flushed before its fragments)
    pass(plain, "4"); pass(plain, "5");                     // saved, saved
    g_game_barrier = NVN_BARRIER_ORDER_INDIRECT_DATA_BIT; pass(plain, "6"); pass(plain, "7"); // game barrier: full; saved
    pass(plain, "8"); g_pass_swrite = 1; enc_r_end_pass(enc_r_begin_pass(({ MTL4RenderPassDescriptor *p = [MTL4RenderPassDescriptor new]; p.colorAttachments[0].texture = plain; p.colorAttachments[0].loadAction = MTLLoadActionClear; p.colorAttachments[0].storeAction = MTLStoreActionStore; p; })));   // shader writes: the next start barrier flushes (alias_mark), no full barrier
    g_pass_swrite = 0; pass(plain, "9");                    // saved
    mtl_barrier_stats(&s1, &f1); mtl_barrier_why(w1);
    // passes: 1 full, 2 s, 3 s, h s, 4 s, 5 s, 6 full (game), 7 s, 8 s, swrite pass s, 9 s
    CHECK(f1 - f0 == 2 && s1 - s0 == 9, "image heap: only the first pass and the one after a game barrier are full");
    CHECK(w1[4] - w0[4] == 1 && w1[3] - w0[3] == 1 && w1[0] - w0[0] == 0 && w1[1] - w0[1] == 0 && w1[2] - w0[2] == 0, "image heap: reasons are first and game barrier, none for the heap");
    // the data a heap pass wrote through one variant is there through the other after the relaxed passes that follow
    id<MTLBuffer> bf = [g_dev newBufferWithLength:256 options:MTLResourceStorageModeShared];
    [blit() copyFromTexture:g_hb sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0, 0, 0) sourceSize:MTLSizeMake(8, 8, 1) toBuffer:bf destinationOffset:0 destinationBytesPerRow:32 destinationBytesPerImage:256];
    CHECK(mtl_wait(mtl_sub_commit(), 5000000000ull) && !mtl_last_commit_error(), "heap submission completes");
    const uint8_t *px = bf.contents; int red = 1; for (int i = 0; i < 64; i++) red &= px[4 * i] == 255 && px[4 * i + 1] == 0 && px[4 * i + 3] == 255;
    CHECK(red, "the red a pass wrote to one heap variant reads back through the aliased variant");
    objc_setAssociatedObject(g_ha, &g_image_heap_owner_key, nil, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    objc_setAssociatedObject(g_hb, &g_image_heap_owner_key, nil, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    owner = nil;
}

int main(void) { @autoreleasepool {
    setenv("DM_NVN_BARRIER", "game", 1);
    mtl_init(); CHECK(barrier_game() == 1, "switches read");
    tex_t *all[] = {&ta, &tb, &tc};
    for (int i = 0; i < 3; i++) all[i]->d = (nvn_texdesc){.target = NVN_TEXTURE_TARGET_2D, .format = NVN_FORMAT_RGBA8, .width = 8, .height = 8, .depth = 1, .levels = 1, .samples = 1};
    MTLTextureDescriptor *d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm width:8 height:8 mipmapped:NO];
    d.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead; d.storageMode = MTLStorageModePrivate;
    MTLHeapDescriptor *hd = [MTLHeapDescriptor new]; hd.type = MTLHeapTypePlacement; hd.storageMode = MTLStorageModePrivate; hd.hazardTrackingMode = MTLHazardTrackingModeUntracked;
    hd.size = [g_dev heapTextureSizeAndAlignWithDescriptor:d].size; g_heap = [g_dev newHeapWithDescriptor:hd];
    g_ha = [g_heap newTextureWithDescriptor:d offset:0]; g_hb = [g_heap newTextureWithDescriptor:d offset:0];
    CHECK(g_heap && g_ha && g_hb, "placement heap with two aliased variants");
    barrier_case();
    printf("GPU_PASS: %d checks, %d failed\n", checks, failed); return failed != 0;
} }
