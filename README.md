# TVPort 1.3.0 (brad-n fork)

<img src="docs/images/tvport/app-icon.png" alt="TVPort app icon" width="128" height="128">

## What this fork adds (brad-n/TVPort)

Changes in this fork that the TVPort and nxnative releases don't have yet, in plain terms. What changed in each release: [CHANGELOG.md](CHANGELOG.md) and [Releases](https://github.com/brad-n/TVPort/releases). This fork's TVPort is **version 1.3.0**, built on TVPort 1.2.3 (its release notes follow further down). About shows Version 1.3.0 with a build number that goes up with every change, so you can tell which build you're running. Upstream fixes we brought in early are listed with their pull request numbers, so they're easy to drop once upstream accepts them.

**Synced to upstream:** nxnative `main` at commit `730738e7` (earlier syncs `ced36121`, `dbf84998`, `04811a63`, `2ae28018`, `143c0d09`) (2026-11-15; 306 commits past the previous sync, among them: one owner for every texture the GPU holds, so nothing is freed while a frame still reads it; draw passes that no longer wait for each other because of a game's resized render targets; skip-if drawing for every game; texture views remembered by the Metal texture; every texture that dynamic resolution resizes taken from recycled memory; textures re-uploaded only where they changed; MetalFX and the game's own upscaler fixes; tessellation and wide lines). The Apple TV and iPhone keep this fork's smaller budget for that recycled memory (64 MB, freed after 1 s, no slack), a Mac takes upstream's. One upstream change is turned off for Ocarina of Time: its uniform reads stay branches (`shader_select_guards 0`), because upstream's select form lost the ground mist over Kokiri Forest on the Mac mini, whose GPU is the Apple TV's family.

**Engine fixes reach games you already built**
- **Patch changes re-apply:** when the engine's code patches for a game change (its patches, the code rewriter, or its game profile), TVPort now notices on the next build and rewrites that game's code again, instead of reusing the old result. It re-uses everything else already built (the extracted files and shaders), so this is much quicker than a first build. It needs your prod.keys file, as a first build does.

**Fixes for Ocarina of Time on the Apple TV (white bloom, terrain, memory readout)**
- **Woven lamps, leaves with holes, and a texture pack that mostly missed, on Switch 2 games (Prebuild ASTC, Store textures once):** the Switch 2 stores the small pieces inside each 64-byte tile of a texture in another order than the Switch, and the engine reads Switch 2 games that way, but the Mac tools that make the Apple TV's texture pack (`bntx_astc.py`) and shrink the game files (`tex_once.py`) still read them the Switch's way. So the pack held shuffled copies of nearly every texture of a Switch 2 game. Without Store textures once the engine looked for the right copies, mostly did not find them (Ocarina of Time in Link's house: 11,482 of 17,560 lookups missed) and fell back to slower textures it converts on the Apple TV while playing; with it, the shrunk files pointed at the shuffled copies (woven lamps, leaves with holes). The tools now read a game the way the engine does, from the same mark in the game's code (`--gob` sets it by hand); every pack is rebuilt once, and for Switch 2 games the next TVPort build makes the pack and the Apple TV's game files again and sends them.
- **Striped curtain and white specks in Link's house on the Apple TV (Store textures once):** with the house back, its cloth (the curtain, the bed cover) was lit wrongly by the shrunk copies of the area's baked lighting textures (textures with a single level, no smaller copies). For a while such textures were left unshrunk; the cause was the texture pack's wrong order above (with the pack in the Switch 2's order, shrunk baked lighting draws the house exactly as the original files do), so they are shrunk again (about 2 GB less for Ocarina than with the stopgap).
- **Link's house had no inside on the Apple TV (Store textures once):** the Apple TV's copy of the game files (made by Store textures once) put each shrunk texture file back in its old space as a short compressed stream followed by padding. Ocarina reads its bigger files in pieces of about 900 KB and decodes as it goes, and every shrunk file bigger than one piece, about 850 of them, ended its stream in the first piece: the game read those files again and again for as long as it ran (31 GB in 100 seconds, against 1.7 GB from the original files) and never finished loading them. The inside walls of Link's house were among them, so the house had none. The files are now packed as one stream that fills its space exactly, as the originals are, and load at once. The TVPort build makes the Apple TV's game files again by itself (the tool changed), so the next build and install fixes it; this also takes away a constant stream of file reads in every area.
- **Graphics memory let go and pinned again over and over (`DM_NVN_POOL_AGE_MS`, `DM_NVN_RESIDENCY_WINDOW_MS`, on by default):** the app keeps the pieces of game memory the GPU uses pinned in RAM and lets go of the ones it has not used lately. Both checks of "lately" counted the game's submissions, and Ocarina of Time submits 37 times a frame: "unused for 150 submissions" was 4 frames, and the memory budget looked back only two or three submissions. So pieces the next frame needed were let go and pinned again, one kernel call each: 2,854 calls and 3.9 s per 300 frames in Apple TV run 13. Now a piece must go unused for 5 s before it is let go, and the budget only lets go of what nothing used for 1 s. In Link's house on the Mac mini with run 13's settings: 1,211 calls per 300 frames standing still and 9,112 walking around before, 48 and 458 after, same picture; walking, frames went from 33 to 17 ms (p50). With a budget the house does not fit in (1,536 or 1,024 MB) the old check also kept turning a piece the GPU reads through raw pointers back into zeros, and the GPU hung within a minute; now it plays on. Two smaller fixes ride along: a texture made directly on part of a large memory piece now keeps that part pinned when the piece is re-cut (the budget could otherwise unpin it under the texture, which the Apple TV reads as zeros), and `DM_NVN_RESIDENCY_BUDGET_MB=auto` on the Apple TV is 75% of the app's memory limit (about 1,549 MB) instead of 2,048 MB, which was the whole limit.
- **White fog and white door bloom (`DM_NVN_FINITE_RG11`, on by default):** the ground mist divides by zero in some frames, and on the Switch the resulting infinity or NaN is stored as black in the main picture buffer. Here it was stored as the brightest value there is, and the glow effect spread it over the screen as a white fog and blinding white at doors. Graphics programs now store 0 for a non-finite colour whenever the buffer they draw into has that format (the only place this matters). Set `DM_NVN_FINITE_RG11=0` to turn it off. This changes the graphics programs, so they are rebuilt with the next build.
- **Terrain that goes flat after streaming (`DM_NVN_GWS_PAGES`, on by default):** after the GPU writes into some memory and the game then writes part of it, a leftover piece smaller than a page could never notice a later write, so Hyrule Field's height tiles stayed empty (upstream pull request #1876). `DM_NVN_GWS_PAGES=0` puts the old behaviour back.
- **Where the graphics memory goes (`DM_NVN_LEDGER=<seconds>`, off by default):** writes a `[ledger]` block to the run log every that many seconds: what Metal has allocated against what the game holds resident, render targets by size and format, textures (ASTC, BC, other), memory-pool buffers, heaps, waiting recycled heaps and upload staging. Meant to show what fills the 1.55 GB at Link's house.
- **Less graphics memory while a save loads (`DM_NVN_ALIAS_SWEEP_MB`, on by default where memory is tight: Apple TV, iPhone, iPad and Macs with 16 GB or less; `DM_NVN_C1_LAZY`, on everywhere):** loading a save makes about 800 temporary picture buffers for the new scene, and the game lets most of them go within seconds. The engine used to keep each one until the game happened to reuse its spot, about 30 seconds, which kept the graphics memory near its loading peak the whole time: the riskiest window for the Apple TV, which ends the app at about 2 GB. Now the ones nothing uses any more go after a second once more than 64 MB of them are waiting. On a Mac mini with the Apple TV's settings, the 30 seconds after the load starts now average 110-210 MB less and stay above 2 GB for 10 seconds instead of 27; load time and the picture are unchanged. The first few seconds of the load are not lower: the game itself still holds those buffers then. Each graphics program's built-in constants are also only set up the first time the program draws, instead of for every program loaded ahead of time. That matters when a build lacks its constants table (64 KB per program, about 470 MB for Ocarina of Time), and an Apple TV build now stops if that table, or the uniform-size table, doesn't match its graphics programs. The memory readout no longer counts small text pictures at 8 MB each.
- **Crash when Link learns an ocarina song ("-[NvPkg buffer]: unrecognized selector"):** a texture the game had written itself could, in one narrow moment while the game was freeing its memory, be handed to the drawing code as its bookkeeping record instead of the texture, and the app stopped. Every place that hands out a texture now unpacks the record first (a test reproduces the moment). Found by the ninboy-hat-for-macos fork.
- **Deku Tree wall holes (upstream issue #1678):** our shader build is past the change the report blames (`b97f0dc6`), and upstream has no fix for it yet. The report's shader, `35785cddc971290c`, is the one the `-fwrapv` fix (below) repairs, and that fix is in, so the holes may be gone already; this has not been checked on the TV, and no shader-translation change was made for it.

**Less memory while you play (every game; measured on Ocarina of Time with the Apple TV's settings on a Mac mini: 2.41 GB → 1.91 GB in Link's house)**
- **Command memory sized to what the game sends (`DM_NVN_ALLOC_FIT`, on by default):** the app keeps eight blocks of memory for the GPU commands it writes, and each grew to the largest batch the game ever sent and stayed there: 185 MB in Link's house, most of it left over from loading the save. Batches now go to a block of their own size, and memory left over from a loading screen is given back within seconds: 79-96 MB. Since the upstream sync of 2026-11-10 a frame's batches share one block (upstream's change, so the app no longer waits for a free one); the fit now chooses the block each frame starts in and still gives back what a loading screen left: 146 MB in Link's house, against 212 MB with upstream's sharing alone. `DM_NVN_ALLOC_FIT=0` gives upstream's choice.
- **Graphics programs prepared only when a picture needs them (`DM_NVN_SPEC_LAZY`, on by default on the Apple TV and iPhone):** before the first frame the app loads every graphics program the game has (8,376 in Ocarina of Time) and prepared a finished copy of most of them, plus spare variants few ever use, each a compile and some memory. Now a program is finished the first time a picture is drawn with it: in Link's house the app's own memory went from 461 to 285 MB. `DM_NVN_SPEC_LAZY=0` prepares them all up front as before.
- **A smaller zero buffer, and no leftovers from reading the shader list (always on):** the 64 MB buffer of zeros the app used to blank new textures is now 4 MB, used in strips; and reading the game's shader list left 24 MB of temporary text behind on a game thread that never cleans up.
- **No movie-network memory while the movie network is skipped (always on):** with `DM_MOVIE_NETWORK=bypass`, the Apple TV's setting, the movie-enhancement network never runs, but the app's own copy of it still set aside 88 MB of graphics memory at the first movie frame and kept it for good. It is no longer set up while the bypass is on.
- **Smaller records for the game's graphics programs (always on):** each graphics program the game loads (about 8,400 in Ocarina of Time) had a record with room for 128 resource bindings and two rarely used tables, a 5 KB block of memory each, 43 MB in all. Each record now holds what its program has, about 1.3 KB.
- **A colour texture laid over a depth texture's memory reads that depth texture (`DM_NVN_DEPTH_TWIN`, on by default):** a game can make a second, colour texture over the memory of a depth texture to read its depth values (Ocarina of Time makes a 4096x4096 one over its 4096x4096 depth target). The app gave it 64 MB of its own, which stayed blank because nothing copies depth into it. When the game reads it, it now reads the depth texture itself, as on the Switch; if the game draws into it or copies to it, it gets its own memory as before. `DM_NVN_DEPTH_TWIN=0` puts the old behaviour back. Ocarina only reads it, so its 64 MB go.
- **Measured together** (Mac mini with the Apple TV's settings and pipeline path): Link's house standing 2,040 → 1,825 MB (two runs a side), the balcony 2,071 → 1,895 MB (two runs a side); the same picture, frame time unchanged (the balcony's GPU time 1.1 ms more in both pairs, not attributed yet).
- **Game memory pinned for the GPU only where it is used (`DM_NVN_WIRE_BOUND`, on by default):** the app pins a piece of the game's memory for the GPU whole as soon as the GPU uses any part of it. Ocarina of Time uses a small part of a 305 MB piece that is all zeros otherwise, and two others like it, so about 320 MB more stayed pinned than needed, and the system kept writing those zeros to the game's memory file. Now only the parts in use are pinned, as was already done for pieces over 512 MB. Link's house: 814 → 496 MB pinned, 1.16 → 0.63 GB of changed game memory, the same picture and frame time.
- **Picture buffers the game has drawn over let go (`DM_NVN_RT_RETIRE`, on by default):** Ocarina of Time draws each frame's and each scene's picture buffers into the same 305 MB of memory over and over, and keeps the descriptions of buffers it no longer draws. The app gives each description its own memory, so they piled up to three times that: 650-720 MB on the Apple TV when Saria's cutscene ended the app. A buffer now goes once the game has drawn other pictures over every byte of its memory and has not used it for a quarter of a second (up to 2 s for one it keeps coming back to), which is when the Switch's copy is gone too; a buffer kept in the part of a larger picture the game leaves undrawn (its half-resolution 3D view) stays. Mac mini with the Apple TV's settings, Link's house through Saria's cutscene and a walk: these buffers 840-930 MB at the peak → 400-630 MB, 610-750 MB → 250-300 MB afterwards; the app's graphics memory 1.69-1.78 GB → 1.30-1.35 GB afterwards; the same picture
- **Picture buffers stored with lossy compression, as an option (`DM_NVN_RT_LOSSY=1`, off by default; from Fasen24-AI/swordboiMacNative, EmmanueleC's commit af07b1df5b):** the Apple TV 4K's chip (A15) and M2-or-later Macs can store a picture buffer with slightly lossy compression in half the memory. With the switch on, the game's own colour picture buffers of the formats the chip can compress that way are stored so, in the memory the app reuses between buffers too. Depth buffers, the main HDR scene buffer (a format with no lossy form), buffers that programs write into directly, 3D ones and small ones stay as they are, and so does everything on an older chip; a buffer the game keeps building on from frame to frame (a history, where the small errors could pile up) is turned back to lossless as soon as that shows. In Ocarina of Time few buffers qualify (some glow and haze buffers at a quarter of the screen, the text panels of the interface): on the Mac mini with the Apple TV's settings, Link's house through Saria's cutscene and a walk, the compressed buffers saved 36-70 MB at the busiest moment (about 43 in a typical run) and 10-17 MB afterwards (nine runs), and the app's graphics memory peaked at 1,512-1,747 MB against 1,576-1,719 MB without, a difference lost in the runs' own spread; the translation took 0.1 ms more a frame; frame and GPU time the same. The pictures show no difference we could see, text and the map included (gallery 180-189); a picture written through a lossy buffer whole comes back within 47-58 dB of the original, its largest error 15 of 255 on sharp edges, and a 60-frame history kept through one gathers no more
- **Zeroed game memory given back (`DM_GUEST_ZERO_PUNCH`, on by default on the Apple TV and iPhone):** game memory the app keeps in a file is checked every 10 seconds, and pages that only hold zeros and that nothing is using go back as empty space in the file: they no longer take memory or need writing out. A page is first locked against writes, so nothing can change it between the check and the release.
- **Where the memory goes (diagnostics, off by default):** `DM_NVN_LEDGER_TSV=<file>` writes every graphics object the app holds to a table, and `DM_GUEST_FILE_SCAN=1` now also says which of the game's changed memory pages belong to graphics memory: most of them are graphics memory the GPU was given, which counts as changed even when nothing wrote it, and the system does not count those pages against the app.
- **Memory relief before tvOS ends the app (`DM_NVN_MEM_RELIEF`, on by default on the Apple TV, iPhone and iPad):** when the app gets within 256 MB of the memory tvOS allows it, the engine gives back memory it was only keeping for reuse (spare render-target memory, render targets the game has already drawn over), and render targets from finished scenes are let go. It ended Ocarina of Time's out-of-memory crashes on the Apple TV (runs 20 and 21).

**A first launch in seconds on the Apple TV**
- **Graphics pipelines built on the Mac (Apple TV 4K, on by default):** a game's first launch after an install used to spend minutes on the Apple TV preparing its graphics pipelines before it showed anything (Ocarina of Time: 258 s). TVPort now builds them on the Mac for the Apple TV 4K's chip and ships them in the app, and the same launch took 6 s. It adds about 1 GB to the app. Older Apple TVs have no Metal 4, which the shipped pipelines need, and build as before.

**Movies on the Apple TV**
- **Convert movies (a TVPort build option, Automatic = on; `DM_MOVIE_HEVC=0` turns it off on the TV):** Switch 2 games ship their movies as AV1, which the Apple TV 4K's chip can't decode in hardware, so the app decoded them on the CPU and the picture fell behind the sound. TVPort now converts each AV1 movie to HEVC on the Mac while building (with VideoToolbox, through Homebrew's ffmpeg) and sends the result beside the game files; the Apple TV decodes it in hardware and hands the game the same pictures at the same times. The original movies stay in the game files and play whenever a converted one isn't there. On the Apple TV, Ocarina of Time's opening movie now keeps pace with its sound (150 s of picture in 157 s at 60 fps; as AV1 it took 258 s at 30 fps). Ocarina of Time: 1.00 GB more on the TV (its 1.64 GB of AV1 as HEVC). [Details](docs/reference/movies.md#av1-movies-as-hevc-sidecars-on-the-apple-tv).

**Smaller games on the Apple TV**
- **Store textures once:** the game's textures are kept once, in the Apple TV's own format, instead of twice (original plus converted copy). Mario Kart 8 Deluxe went from 21.5 GB to 13.6 GB.
- **A build whose converted textures could not be made stops instead of installing without them:** if converting the textures to the Apple TV's format fails during Build & Install, the build now stops there, before anything is sent, and says what failed and why it stopped. Before, it went on without them: the Apple TV can't read the game's own (BC) textures, so the game kept them uncompressed until it had converted them itself, and Ocarina of Time (Apple TV run 17) held about 600 more textures that way, 455 MB against 188, and ran out of memory. Fix the reason and build again, or set Compressed textures to Off for that game to build without them.
- **Compress game data:** the game file on the Apple TV is compressed without losing anything and unpacked as it's read. Mario Kart 8 Deluxe went from 13.6 GB to 9.3 GB.
- **More textures converted ahead of time:** more of the Switch's texture formats (BC4, BC5, BC6H) are converted on the Mac before install, so the Apple TV does less work while you play.
- **Graphics memory cap for games that read memory through pointers (opt-in):** some games, like Ocarina of Time, have graphics programs that follow raw addresses, so the app keeps all of the game's graphics memory pieces loaded into the GPU (about 1.6 GB) and the Apple TV's GPU runs out of memory. `DM_NVN_GMEM_BUDGET_MB=<n>` (or `auto`) limits that to the pieces recently used or known to be written, and loads others only when a draw needs them. Off by default; not yet tested on the TV.
- **Texture size cap for native ASTC textures:** large textures that are already in the Apple TV's format (mostly Switch 2 games) are shrunk to the cap you choose. At a cap of 256, Ocarina of Time's textures use about 90% less memory.
- **Give idle textures back when memory runs short (`DM_NVN_TEX_PURGE=1`, off by default):** the Apple TV ends the app at about 2 GB, and a lot of that is graphics memory holding textures the game has not drawn with for a while. When the app is within about 900 MB of that limit, textures that came from the game's files and have sat unused for a second or so are put aside: the system may take their memory, and after four more seconds they are emptied outright. The moment the game uses one again it comes back, rebuilt exactly from the game's data (or the converted copy on disk), and until it does the game sees a plain stand-in. Pictures the game draws into, and anything the game wrote to, are never touched. Tuning switches are `DM_NVN_TEX_PURGE_IDLE`, `_EMPTY_IDLE`, `_LOW_MB`, `_HIGH_MB`, `_KEEP_MB`, `_MIN_KB`. Idea from the yuchanns tvOS fork.
- **Texture detail the Apple TV never reads is left out:** Switch 2 games ship many textures already in the Apple TV's format, with detail levels above the TV's texture cap that the engine skips. The TV's copy of the game now holds zeros there, which take no space: Ocarina of Time's game image went from 24.7 GB to 19.5 GB.
- **Colour and lighting textures packed at ASTC 6x6:** the converted textures for colour (BC7) and HDR lighting (BC6H) are stored at 6x6 blocks, about half the size of 4x4; normal maps stay at 4x4, where 6x6 showed faint seams.
- **Trim shaders (a TVPort build option, off by default):** the Apple TV copy keeps every shader the game is known to use and packs the rest into one compressed archive, unpacked the first time a draw needs one. Ocarina of Time's shader library goes from 5.92 to 3.38 GB, Mario Kart 8 Deluxe's from 2.09 to 1.21 GB. Installing again reuses the trimmed library unless the game has since used a shader it packed.
- **Together:** Ocarina of Time went from 31.4 GB to 23.2 GB on the Apple TV and played without a problem in run 21. See [What fills a game on the Apple TV](docs/reference/tv-size.md).

**Less GPU work per frame (Ocarina of Time, untested on the Apple TV: each switch can be turned off in `env.txt`)**
- **The game's own upscaler is fast again after upstream made its math exact (every game with these networks):** upstream changed how the upscaler and movie networks round their numbers so they match the Switch 2's hardware exactly (nothing looked wrong before; the numbers were a hair off). On older Apple chips (M1, M2 and the Apple TV's A15) that made Ocarina of Time's upscaler pass three times slower, 1.0 to 3.3 ms a frame on the Mac mini. The same rounding is now done a different way the GPU handles well, giving exactly the same numbers (checked on 4.2 million values): 1.5 ms. No switch: it is simply how the shaders are built now.
- **No 20 fps dips when a heavy scene sits at 30 (`DM_FPS_REPROBE`, every 250 frames by default):** upstream's frame step stops trying 60 fps again for a scene that failed it twice. On a Mac (and possibly the Apple TV) the GPU then slows down at 30 fps until frames take 2.5 vsyncs, and the game drops to 20 fps for seconds. The fork tries 60 again every 250 frames, as it did before the 2026-11-15 sync, which keeps the GPU's clock up; `0` turns that off.
- **Draw-pass barriers with dynamic resolution (was `DM_NVN_BARRIER_HEAP`):** a game that resizes its render targets keeps the different sizes in one shared piece of memory, and the engine used to wait for the previous draw pass to finish before each new one, for the whole game (about 94 full waits a frame in Ocarina of Time). The fork's fix waited only around the passes into that memory. Since the 2026-11-15 upstream sync, upstream's draw barriers do it instead: the shared memory is made consistent at the start of each pass, before its pixels are drawn, so no pass waits because of it, and the switch is gone.
- **Skip saving what is cleared next / skip loading what is covered (were `DM_NVN_STORE_ELIDE` / `DM_NVN_LOAD_ELIDE`, both off):** gone with upstream's TBDR mode in the 2026-11-15 sync. Measured on Ocarina of Time they saved about 0.2 MB a frame and nothing, so both had stayed off.
- **Reflection probes check depth before shading (shader library, every game):** the graphics programs that draw Ocarina of Time's reflection probes keep a log of the game memory they read, and that bit of bookkeeping made the GPU shade every pixel of every object in a probe before checking whether something nearer hides it. They now check first, as the game's own programs do on the Switch. On a Mac mini a probe face costs half as much (2.0 → 1.0 ms) and the frames that draw one no longer stand out (1.1 → 0.1 ms extra), same picture; 415 of the game's 22,352 pixel programs change. An alpha-tested draw of such a program still checks after shading, as on the Switch. It takes effect with the next build's shader library, which is translated again in full.
- **Attachments a pass doesn't use are left out (`DM_NVN_DS_OMIT`, `DM_NVN_COLOR_OMIT`, on by default, every game):** a draw pass used to bring every picture it was given into the GPU, even one none of its draws touches. Ocarina of Time's depth prepass masks the whole colour picture and only writes depth, and several of its full-screen effects never test depth, yet each pass read the unused picture in from memory (and the prepass wrote its colour back). The host now looks ahead over the pass's draws and leaves such a picture out; a later draw that does use it starts a new pass first. Link's house and the balcony with the Apple TV's settings: 14 MB less memory traffic a frame (10 MB loaded, 4 MB stored, of about 220-280 MB), the same pictures. On the Mac mini the GPU time doesn't change (it has the bandwidth); on the Apple TV, at about 34 GB/s, that is roughly 0.4 ms a frame (an estimate, not yet measured there). `=0` brings the old behaviour back.
- **The last picture drawn only where it shows (`DM_NVN_WINDOW_AREA`, on by default, every game):** Ocarina of Time draws its finished 1920x1080 picture into the top-left corner of a 2560x1440 screen image, and the whole 2560x1440 image was read into the GPU and written back every frame just to change that corner. Now the pass covers only the corner and leaves the rest as it was: 28 MB → 16 MB of memory traffic a frame (Mac mini, Link's house, same GPU time there; the Apple TV, with a sixth of the memory bandwidth, spent 0.35 ms on that pass). Only the game's screen images get this, and a draw outside the corner still reaches the whole image. `DM_NVN_WINDOW_AREA=0` puts the old behaviour back.
- **1080p picture on a 4K TV (every game):** the Apple TV used to draw each frame at the TV's full 4K, even though games make a 1080p picture at most. It now draws at 1080p and lets the TV's own hardware scale it up, which saves a full-screen upscale every frame and about 75 MB of memory; docked Switch 2 games are also no longer told the screen is 4K, so they don't render 4K output. `DM_TV_MAX_WIDTH=0` restores the old behaviour. On a Mac, the launcher's **TV output** (4K, `DM_TV_OUTPUT=2160`) tells docked games the TV is 3840x2160, so a Switch 2 game with a 4K mode takes it.
- **Fewer GPU cache flushes (`DM_NVN_ALIAS_DIRTY=1`, off by default):** Ocarina of Time keeps most of its graphics memory in one 2.4 GB block, which the engine has to reach through overlapping windows. Every step of the GPU's work used to start or end with a flush that keeps those windows in agreement. Now the flush happens only after the GPU has actually written memory. Balcony: about 0.4 ms less GPU time a frame.
- **No empty GPU batches (`DM_NVN_EMPTY_SUB=1`, off by default, being checked):** the game splits each frame into many batches at its sync points, and a few have nothing in them. Each still went to the GPU, which then paused around it. Now an empty batch only marks its place. Balcony: the GPU's busy stretch per frame 26.8 → 25.3 ms. One of four test runs had a few seconds of slow frames that the others didn't, so it stays off until that's understood.
- **The GPU gets its first work of each batch sooner (`DM_NVN_CUT_FIRST=16`, `DM_NVN_CUT_DISPATCH=1`, both off by default):** the engine hands the GPU each submission in pieces while it keeps translating the rest. The first piece now goes after 16 draws instead of 64, and a compute job between two passes is a place where a piece can be handed over too. Ocarina of Time's main scene had no such place, so the GPU waited for all of it to be translated. Balcony: the GPU's busy stretch per frame about 0.4-0.6 ms shorter (two test sessions).
- **Wider compute reordering (`DM_NVN_CS_HOIST_WIDE=1`, off by default):** compute jobs between two draws on the same picture can now also move ahead of the drawing when GPU timers, occlusion queries or conditional drawing sit between them. Ocarina of Time gains nothing from it: its draws look up their textures by handle, so the engine can't prove a move is safe. Kept for other games.
- **GPU profile per command buffer (`DM_NVN_GPUPROF`, `dm/tools/gpuprof.py --gaps`):** the profile now also says when each batch of GPU work was recorded, handed over and run, so you can see whether the GPU waited for the engine. The pass dump names what ended each pass.
- **No border-colour fix where a game never needs it (`shader_border_emu 0` in a game profile, Ocarina of Time has it):** the graphics programs normally carry an extra check, and a spare copy of each picture lookup, in case a game wants a picture edge colour the Apple TV cannot draw. Ocarina of Time never asked for one in seven Apple TV runs, so its profile now leaves the check out: the programs compile about 15% faster and come out a few percent smaller, and the app does a little less work on every draw. If a scene ever does need it, the log says so and the setting goes back to 1.
- **Faster memory lookups in the graphics programs (`shader_raw_regs` and `shader_wide_device`, on for every game since the defaults pass below):** some of Ocarina's graphics programs read game memory through addresses they load, and every such read first looks up which block of memory the address is in. The ground mist (one full-screen fog layer) does 43 of these reads for every pixel. Each read went back to the block table, even when it read the same block as the read before. Now the program keeps the block it found last. (Writing the lookup's search once as a loop, `shader_raw_loop`, measured no faster and stays off.) A change earlier tonight (the read log) had also made these programs read their light records one number at a time; they read whole records again. On the Mac mini with the Apple TV settings, the ground-mist pass went from 2.1 to 1.7–1.8 ms a frame and the main lit pass (whose mesh program does 139 such reads) from 3.3 to 3.1 ms, about 0.6 ms less GPU work a frame in all; the picture is unchanged. Not yet measured on the Apple TV; its GPU is slower and has far less memory bandwidth, so the saving there may well be larger. Changing a key rebuilds the game's shaders.
- **Exact shortcuts that measured no faster on a Mac (`shader_fragw_fold`, `shader_ftz_cmp`, `shader_unord_cmp`, `shader_no_rescale`; on for every game since the defaults pass below):** four places where the translated programs do work that cannot change the result can be written shorter: every interpolated input multiplied by w and then by 1/w, number comparisons spelled out the long way (two kinds), and a divide by a screen scale that is always 1. On the Mac mini this made no difference we could measure; since they cannot change the picture, they are now on everywhere (one shader rebuild together with the upstream sync).
- **Where each frame's GPU time goes (diagnostics, all off by default):** to find out why Ocarina of Time's draws cost the GPU so much, the engine can now name every compute pass as well as every draw pass in Instruments traces and in its own GPU profile (`DM_NVN_ENC_LABEL=1` with `DM_NVN_GPUPROF`), drop only the mesh draws that have a task shader or only those without one (`DM_NVN_SKIP_MESH=task` / `notask`), drop chosen compute jobs (`DM_NVN_SKIP_CS`) and up to 64 pixel shaders (`DM_NVN_SKIP_FS`), and list each mesh draw in the pass dump. A small tool, `dm/gfx/tools/pipeline_stats.m`, prints the per-shader register and spill counts Xcode shows. What they found on a Mac mini: the cost per draw is almost all pixel shading, not the draws themselves (well under 2 µs a draw), led by the lit model shaders, which use every register the GPU allows; and the mist and reflection-probe shaders, which look up game memory through pointers at every pixel.

**On for every game now (defaults pass, 2026-11-09): fixes that change nothing in the picture except where a game needed them**
- **Skip-if drawing (`render_cond`):** some games tell the GPU "skip this clear or this draw if a counter says so"; without it Tears of the Kingdom and Animal Crossing: New Horizons came out black. The fork turned it on for each game the moment the game first asked. Upstream now does it for every game from the start and the profile key is gone (2026-11-15 sync); Portal 2's furniture, the reason the fork kept it off there, is fixed upstream.
- **Shorter graphics programs for every game (`shader_raw_regs`, `shader_wide_device`, `shader_no_rescale`, `shader_ftz_cmp`, `shader_unord_cmp`, `shader_fragw_fold`; on):** six ways of writing the translated programs more cheaply that give exactly the same results, which were switches only Ocarina of Time used (or none did). Games whose programs look up memory through addresses they load get the faster lookups Ocarina got (its ground mist pass went from 2.1 to 1.7 ms on the Mac mini); the other four remove work that cannot change any pixel. Each is checked by a test that compares results on the GPU, and any one can still be turned off in a game profile with `0`. Applies when a game's shaders are next built.

**Less CPU work per draw (every game; measured on Ocarina of Time on a Mac mini M2 Pro with the Apple TV's settings)**
- **Texture views reused from frame to frame:** Ocarina of Time makes new texture objects for its picture buffers every frame, over the same memory, and the engine made a new Metal view of each one every time (42-47 a frame with the Apple TV's settings). The fork brought upstream PR #2260 in early (`DM_NVN_VIEW_BY_TEX`); since the 2026-11-15 sync it is upstream's own view cache, keyed by the Metal texture, and the switch is gone.
- **The translator stops waiting for the Metal encoder after each batch (was `DM_NVN_ENC_ASYNC=1`, off):** removed in the 2026-11-15 sync: upstream's merged submissions replaced the commit path it changed. On the Mac it had changed nothing measurable, and it was never measured on an Apple TV.
- **Argument blocks reused across program switches and passes (was `DM_NVN_ARGS_CACHE=1`, off):** removed in the 2026-11-15 sync, where upstream's own tracking of what changed since a block was made took its place. On Ocarina of Time it reused about 3 of ~3,100 descriptions a frame.

**Settings for every game** (Advanced, in the Mac launcher, TVPort and SwitchTV's Options page)
- **Resolution scale (`DM_RES_SCALE`, 50 to 200%):** draws any game's 3D sharper (or lighter) than the game chose. The extra memory is capped (about 210 MB on an Apple TV) so a higher scale can't push the app out of memory.
- **Anisotropic filtering (`DM_NVN_ANISO`, game default to 16x):** sharper ground and walls seen at a shallow angle. Switch games ask for very little to save the console's GPU; Ocarina of Time asks for none on 148 of its 154 samplers.
- **4K TV output on the Mac (`DM_TV_OUTPUT=2160`):** a docked game is told the TV is 4K, so Switch 2 games with a 4K mode can use it.
- **Frame-rate counter in Mac apps (`DM_SHOW_FPS=1`):** the real frames shown per second.

**SwitchTV: one app on the Apple TV for all your games**

<img src="tvport/switchtv/Branding/switchtv-icon-source.png" alt="SwitchTV icon" width="160">

![SwitchTV on the tvOS Simulator: Recently Played and All Games, with the game in focus across the top](docs/images/switchtv-home.jpg)

SwitchTV is its own project, [brad-n/SwitchTV](https://github.com/brad-n/SwitchTV), with its own build tool; it needs no TVPort. TVPort includes it as a git submodule (`git clone --recursive`, or `git submodule update --init`) and keeps it up to date for you.

- **A launcher for the games TVPort built:** SwitchTV is an Apple TV app that lists every game you built with TVPort, with its box art: a large banner for the game you're on, a Continue Playing row, All Games, rows by genre, and a page of details for each game. Press Select to play. Hold Select (or press Play/Pause) for the details. A game that's no longer installed says to build it again instead.
- **On the Apple TV home screen:** with SwitchTV in the top row, its Top Shelf shows your recently played games and all your games, so you can start one without opening anything.
- **Recently played:** each game tells SwitchTV when you last played it, so Continue Playing and the Top Shelf stay in order.
- **Presets:** a Preset row (Performance, Balanced, Quality) at the top of the Mac settings window, the iPhone launcher and SwitchTV's Options page sets a measured group of settings for the device in one choice, and reads Custom once you change one of them. The values are in `dm/games/presets.tsv`; [Presets](docs/settings.md#presets) lists them and where each was measured.
- **Options for each game:** SwitchTV's Options page sets a game's picture and performance settings on the TV before you play, including a game's own options such as Ocarina of Time's grass, ground mist, reflections, simpler models and shadow cascades. A choice on the TV wins over what TVPort set when it built the game. Used on an Apple TV in run 21, where it turned anisotropic filtering up to 16x and the game applied it.
- **Kept up to date by TVPort:** after every Build & Install, and after you remove a game, TVPort refreshes SwitchTV on the Apple TV so the list matches what's installed. Nothing is sent when nothing changed. Turn this off in TVPort's Settings ("Keep SwitchTV up to date").
- **Art for Switch 2 games too:** the public title list has no Switch 2 games, so TVPort looks those up on Nintendo's own store for their icon, Top Shelf art and details.
- **Keep your home screen tidy:** tvOS doesn't let one app put others in a folder. Each new game appears at the end of the home screen, so make a "Games" folder once by hand: hold the clickpad on an app and choose New Folder.
- The source is in [brad-n/SwitchTV](https://github.com/brad-n/SwitchTV) (the submodule [`tvport/switchtv`](tvport/switchtv)). TVPort builds and installs it for you; there's nothing to set up. Games built by other tools are listed too, but SwitchTV can only open the ones built with the small addition its README describes.

**Switch 2 games (experimental)**
- **Ocarina of Time plays on the Apple TV:** the Switch 2 edition of The Legend of Zelda: Ocarina of Time now plays on an Apple TV 4K (3rd generation) through the whole opening, to control of Link and across Kokiri Forest, without crashing, at about 20 frames a second (30 in lighter spots), in 23.2 GB. It is the first Switch 2 game to run on an Apple TV; work on it is finished. The settings it needs, the results of each test session, what it took and what is still missing are in [Switch 2 games on the Apple TV](docs/switch2-apple-tv.md). New Switch 2 Apple TV work lands first on the [`switch2-experimental`](https://github.com/brad-n/TVPort/tree/switch2-experimental) branch, and comes to this one once a session on the TV shows it helps.
- **Plain-picture movies (`DM_MOVIE_NETWORK=bypass`):** Ocarina of Time runs its movies through a neural enhancement network that costs about 90 ms a frame on an Apple TV 4K (3rd generation), so movies played in slow motion. This option skips the network and scales the movie's own picture instead, about 1-2 ms a frame. It is off by default, and uses no MetalFX. Upstream now runs the network itself as the engine's own GPU programs by default (`DM_NDVE_ENGINE`, about half the GPU time on a Mac); `bypass` still takes precedence when set and skips the network entirely.
- **Game's own upscaler off (`DM_UPSCALER=bilinear`):** Ocarina of Time enlarges its picture (1536x864 to 2048x1152) with a neural network. This option, "Game's upscaler: Off (plain scale)" in the launcher, turns the network off and stretches the picture with a plain smooth scale instead: much less work for the Apple TV's GPU and no extra memory beyond one small image, at the cost of some sharpness. It never calls MetalFX, which has frozen an Apple TV. Off by default.
- **Ground mist off (`DM_GROUND_MIST=off`, off by default):** the soft haze that drifts over Kokiri Forest's floor in Ocarina of Time is one of the most expensive things the game draws. This option tells the game to skip drawing it (the haze's movement is still worked out, because the grass follows it). From Link's balcony the distant floor just looks a little clearer and darker; down on the forest floor, where the haze is thick, the scene looks noticeably darker and more saturated without it. Nothing else changes. On a Mac mini with the Apple TV's settings it saves about 2.2 ms of GPU time a frame, so expect several times that on an Apple TV.
- **Reflections refreshed less often (`DM_REFLECTION_INTERVAL=2`, `4` or `8`, off by default):** Ocarina of Time keeps small pictures of the surroundings for shiny and wet surfaces to reflect, and redraws one side of one of them every frame, which costs as much as a big part of the scene each time. With this option the game redraws them only on every 2nd, 4th or 8th frame, so reflections catch up with a change of light or place that much later. Standing still the picture is the same. Mac mini with the Apple TV's settings: about 0.7, 1.0 and 1.2 ms less GPU time a frame; 4 is the suggested setting.
- **Grass and ground cover off (`DM_FOLIAGE=off`, off by default):** Ocarina of Time draws its grass, ferns, clover, the ivy on walls and the moss fuzz on logs with a system of its own, and that system is one of the most expensive things in Kokiri Forest and even in Link's house (its grass carpet). This option tells the game to switch the system off, the way it already does for parts of it in some of its own scenes: no grass is drawn, and its GPU work and the graphics memory for its textures go. The ground underneath keeps its own texture, so floors and mossy mounds look smooth and bare; trees, the bushes and grass you can cut, Link's house door and everything else are unchanged (unlike the diagnostic `DM_NVN_SKIP_MESH=1`, which also loses the door). On a Mac mini with the Apple TV's settings it saves about 3.5 ms of GPU time a frame on the balcony and in Link's house (expect roughly 7 to 10 ms on an Apple TV, where the grass pass alone took 6.7 ms) and about 85-90 MB of graphics memory. Together with ground mist off and reflections every 8th frame (`DM_FOLIAGE=off`, `DM_GROUND_MIST=off`, `DM_REFLECTION_INTERVAL=8`) it is the light set for the Apple TV.
- **Simpler models and one shadow cascade (`DM_MODEL_LOD=<factor>`, `DM_SHADOW_CASCADES=1`, off by default):** Ocarina of Time switches to its simpler models as if they were further away (factor 4 saves about 3 ms a frame on a Mac mini), and draws one shadow cascade instead of several (about 0.3 ms, with softer shadows close up).
- **Star Fox draws sharper (`DM_RENDER_SCALE`, 0.5 to 2.0):** Star Fox draws its 3D at 768x432 on a 1080p TV, its own docked size, which a Switch 2 also uses. 2.0 draws 1536x864 and still holds 60 fps on a Mac mini M2.
- **Switch 2 game files (`.nup`):** TVPort finds and builds them, needs no keys, and names the app from the folder when the package carries no name.
- **Larger address space:** Switch 2 games reserve about 12.5 GB of memory addresses, which tvOS only allows with Apple's Extended Virtual Addressing permission. TVPort asks for it only for games that need it. This needs a paid Apple Developer Program account, plus a one-time step per game on Apple's developer site to enable the permission for that game's app ID.
- **App icon, Top Shelf art and game info from Nintendo's store:** the public title list TVPort normally uses has no Switch 2 games, so a Switch 2 game used to get no icon and no details in SwitchTV. When that list has nothing for a game, TVPort now looks the game up on Nintendo's own store page and uses its picture as the app icon and Top Shelf art, and its name, description, publisher, release date and genres in SwitchTV. It only fills gaps: artwork you chose, or anything the title list already has, is left alone, and with no internet the game just has no art, as before.

**Fixes from upstream pull requests, included early** (nxnative by seedds; not yet merged upstream)
- **#1486:** on iOS and tvOS the first GPU out-of-memory failure ends the game cleanly with a report of what was resident, instead of drawing broken frames. `DM_OOM_FAILS_MAX=32` brings back the old tolerance.
- **#1876:** see the terrain fix above.
- **#1491:** upload staging that shrinks when idle was already in this fork.
- **#1459:** the "use Apple's MetalFX upscaler" setting now works on Ocarina of Time. It was looking for the wrong file, so it did nothing.
- **A residency budget for the whole GPU set** (`DM_NVN_RESIDENCY_BUDGET_MB=<n>|auto`). The raw-memory cap only covered one way pools get wired; the set still overflowed through texture-upload and draw lookups (Ocarina of Time on the Apple TV 4K ran out of GPU memory at the world load). Over the budget, the least recently used memory pools leave the set, never one the current or a running submission uses; if what is in use alone is over the budget, the log says which kinds and how many MB, so you can tell a "frame too big" problem from a pool problem.
- **#1142:** the graphics code remembers the memory pool it looked up last and tries it first, which saves a little CPU time on every draw.
- **#1162:** the graphics code remembers when a draw has nothing waiting to be written before it, so repeated draws of the same material skip that check.
- **#1447, the guest's copy of an uploaded texture (`DM_TEX_RELEASE=1|2`, off by default):** once a texture is on the GPU, the game's own copy in memory is replaced by blank pages and the memory handed back (upstream measured about 2.3 GB on a Mac). Built in, but it does nothing on the Apple TV: the game's memory already lives in files there, where the pages cost no footprint, so the release is skipped on purpose. It also restores Link's hat embroidery when a texture is made again over released storage. The same pull request's terrain-holes fix was already in this tree.

## What’s new in TVPort 1.2.3 build 44

- Added separate Swap A/B and Swap X/Y controls. Existing combined swaps stay enabled, and new games inherit your most recent choices.
- Reduced automatic save checks to every 30 minutes. Backups are still created only when saves change, keeping the newest 10 automatic copies per game and player/save slot.
- Kept Updates & DLC attachments editable during automatic save checks and fixed the Add Files dialog.
- Kept separate generated game profiles when input files change, fixing the cached base-game profile error when adding an update. Previous profiles are preserved for switching back.
- Made Last Run show the complete available run log, added text-file export for build and run logs, and made the build log follow new output. Save Log now sits beside the status and Show/Hide Log controls.
- Kept the prod.keys picker visible in game settings.
- Made Crop to fill the default for new App Icons and when choosing replacement artwork. Top Shelf uses the App Icon image unless a separate cover is selected, with a clearer Use App Icon Image action.
- Added an in-app warning that Updates & DLC support is under development and may cause games to crash.

Known issue: Snufkin reached gameplay with the newer engine without the game update, but the updated game still crashes during loading. The latest updated-game log repeats the same null-pointer fault as earlier tests. The cause remains under investigation; Updates has not been isolated as the cause. This is not a confirmed crash fix.


## What’s new in TVPort 1.2.3

- Added a build queue: prepare several games, see Building and numbered Queued badges, and remove waiting games. Stop or a failed build pauses the queue until you resume it.
- Added each built game’s signing expiry, with a live countdown and local date and time.
- Kept the Mac awake during setup, conversion, building and installation. The display can still turn off, and normal sleep resumes when the work finishes or stops.
- Added a confirmation after a save is successfully restored and verified on Apple TV, with an in-app fallback when notifications are unavailable.
- Automatically back up saves for all supported games installed on the selected Apple TV, including games built on another Mac.
- Save automatic backups only when their contents change, keeping the newest 10 per game and player/save slot. Manual backups, local imports, safety backups and older unlabelled copies are preserved.
- Kept saved backups available to browse during automatic backup, with clearer progress and retry messages. Builds can wait in the queue until backup finishes.
- Added drag-to-position for App Icon and Top Shelf artwork, cached previews for faster switching, and Crop to fill as the default for new Top Shelf covers.
- Fixed artwork disappearing after Stop and build results or installation messages appearing on the wrong game.

See the [1.2.3 changelog](tvport/CHANGELOG-1.2.3.md) for validation and release details. Earlier features and instructions remain below.

## What’s new in TVPort 1.2

- Updated the embedded nxnative engine and shader tools while retaining TVPort’s Apple TV adaptations.
- Fixed Unity 6000.3 shader parsing and the Apple TV startup check that incorrectly rejected GPUs using decoded BC textures.
- Added drag-and-drop for game folders and NSP, XCI, NSZ and XCZ files.
- Added an Updates & DLC section: attach files from other folders or drives, check that they belong to the game, and apply them on the next Build & Install.
- Added a separate Top Shelf cover with PNG/JPEG import, a wide preview, and independent zoom and position controls.
- Made the full build log selectable and readable in dark mode. The frame-rate counter now defaults to off for new games.
- Added a new app icon and refined labels, alignment and toolbar spacing.
- Fixed Last Run Stats appearing out of view. It now opens in a dedicated panel with loading status, clear errors, Refresh and a selectable run log.

Existing features and instructions remain below.

Download [TVPort 1.2.3 build 44](https://github.com/0to101/TVPort/releases/tag/v1.2.3-build44). Earlier downloads remain available in the release history. See [the TVPort guide](tvport/README.md) for setup and build instructions.

## Features retained from TVPort 1.1

This fork builds on [the original TVPort](https://github.com/68hctmzzjf-svg/TVPort) with improvements to the Mac app’s library, artwork, controller settings and save management. It keeps the original TVPort and nxnative engine foundations, with the following additions:

- **Manage Saves:** browse supported games installed on your Apple TV, back up one game or all available saves, restore previous backups, and import compatible saves from Ryujinx or other emulators and native Mac games. Import adds a separate local copy without touching the Apple TV. Restore lets you choose an existing player/save slot, backs up its current save first, verifies the transfer, and attempts recovery if it fails. Backups can be opened in Finder and optionally stored in iCloud Drive.
- **Offline backup browsing:** see games with saved backups and open their save files in Finder even when the Apple TV is disconnected. Local imports work offline too. Restore and new Apple TV backups become available when the TV and game can be reached.
- **Game artwork:** automatic artwork lookup, custom images, and controls for scaling and cropping Apple TV icons. Artwork thumbnails also appear in the library and save manager. The lookup is adapted from NX2Apple, with its MIT attribution included; downloaded cover artwork is not bundled with the app or added by this fork to the repository.
- **Controller and frame-rate settings:** a per-game A/B and X/Y swap, clearer FPS-counter explanations, and a visible frame-rate selector that stays disabled until the game supports it.
- **Build locations:** choose a default build folder in Settings, then select that folder or a location next to the original files for each game. Existing builds are copied when changing location, with the originals kept.
- **New app icon:** a red TV-and-controller design with built-in dark and clear appearances that follow macOS icon settings.
- **Mac interface improvements:** a fixed-width sidebar, clearer setup status, revised buttons and spacing, game versions in save-manager headings, File-menu access to Settings and Manage Saves, and clearer Last Run Stats and Show Log actions. Removing the last library game no longer leaves the detail view referencing a deleted entry.
- **Safer automatic save recovery:** installation checks for both working and persistent saves before restoring a backup, and skips recovery when it cannot verify that saves are absent.
- **Upscaler choice per game:** a setting on each game's page to pick how its picture is scaled up: the game's own way (the default), Apple's MetalFX, or Off for simple scaling that leaves the most speed for the game. Turning it off is the way to give a demanding game more room on the Apple TV.
- **Ocarina of Time render scale:** a 3D resolution setting for The Legend of Zelda: Ocarina of Time, the same one Tears of the Kingdom and Breath of the Wild have. It fixes the game's 3D view at a fraction of its size (for example 75%) and turns off the game's changing resolution, which asks the Apple TV for less graphics memory when the world loads.
- **Ocarina of Time shadow map size:** a switch (`DM_SHADOW_MAP_SIZE`) for The Legend of Zelda: Ocarina of Time that makes the game's huge fixed-shadow picture smaller (for example 6144 instead of 12288 pixels a side, about 220 MB less graphics memory), which helps the Apple TV keep the game inside its memory limit. Its fixed (static) shadows get blurrier.

These fork-specific features are included in 1.2.3. The original project’s release downloads do not include them.

Play your own Nintendo Switch games on an Apple TV 4K. TVPort is a fork of [nxnative](https://github.com/seedds/nxnative) by seedds. It adds an Apple TV build of the engine and a Mac app that turns a game you own into an Apple TV app and installs it on your TV, with no command line.

Like nxnative, it is not an emulator: the game's own code runs on the Apple chip, and its graphics are rebuilt on Metal. Nothing from any game, and no keys, are in this repository or its releases. The project is not affiliated with Nintendo, Apple or any game publisher. Use it only with games you own and dumped from your own console.

## App preview

These screenshots use fictional games, dummy artwork and sample save records.

![TVPort game library and build settings with dummy games](docs/images/tvport/main-window.png)

![Manage Saves showing local imports, Apple TV backups and safety backups](docs/images/tvport/manage-saves.png)

## What TVPort adds

- **An Apple TV build** (tvOS 26 or later; tested on an Apple TV 4K, 3rd generation, A15, tvOS 27.2). The game's memory is backed by a file, which keeps large games under tvOS's 2 GB limit per app ([tvport/README.md](tvport/README.md#getting-past-the-memory-limit)). The A15 has no BC texture formats, so those textures are stored decompressed.
- **Saves that last.** tvOS can clear an app's caches at any time. Each save is copied to the app's preferences a few seconds after the game saves it, and comes back by itself. The Mac checks saves every 30 minutes while TVPort is open and backs them up only when they change, in iCloud Drive if you like.
- **"Who's playing?"** Each player on a shared TV gets their own saves. For a game with one save per console, such as Animal Crossing: New Horizons' island, each name is a resident of the same island instead.
- **The TVPort Mac app.** Pick a folder holding your game's NSP or XCI files and your `prod.keys`, pick your Apple TV, and press **Build & Install**. Settings for render mode, texture detail, 3D resolution, frame rate and heat appear when the game supports them. **Last Run** reads the TV's log and memory reports and says what went wrong in plain words.
- **Engine fixes found on the TV**, which help every game:
  - a leak of render-pass readback buffers on game threads (upstream has since removed those buffers);
  - normal speed for game versions the profile was not made for;
  - memory pools the GPU stops using are unwired, so tvOS can page them out;
  - new memory, paging and stall diagnostics.

## Games tested on the Apple TV

| Game | Version | Result |
|---|---|---|
| Super Mario Odyssey | 1.3.0 | Plays |
| Animal Crossing: New Horizons | 1.0.0 | Plays, one shared island for every player |
| The Legend of Zelda: Tears of the Kingdom | 1.4.2 | Plays at 30 fps in Handheld mode at 75% 3D resolution. Loading screens slow down a lot once the TV gets hot |
| Mario Kart 8 Deluxe | update v1507328 | Plays |
| The Legend of Zelda: Ocarina of Time (Switch 2) | update v131072 | Experimental, finished. Plays through the opening and Kokiri Forest at about 20 fps with the [Apple TV settings](docs/switch2-apple-tv.md#settings-for-ocarina-of-time-on-the-apple-tv) (grass, ground mist and full-size 3D off). Memory: 1,715 MB at its highest against the TV's limit of about 2,050 MB; 23.2 GB on the TV |

Many more games run on iPhone and iPad with nxnative; see the [games table](dm/games/README.md#games). On the Apple TV, a game needs a 64-bit build. Mario Kart 8 Deluxe before update 2.0 is 32-bit, for example, and cannot run.

## Getting started

1. **The Mac:** Apple silicon, with macOS 26.6 or later and Xcode 27.2 (see [Build from the command line](#build-from-the-command-line) below).
2. **The Apple TV:** an Apple TV 4K with tvOS 26 or later, in developer mode and paired with Xcode (**Window > Devices and Simulators**).
3. **An Apple ID signed in to Xcode** (**Settings > Accounts**). A free one works, but its installs stop opening after 7 days. **Build & Install** renews them.
4. **TVPort:** download `TVPort-1.2.zip` from [this fork’s releases](https://github.com/0to101/TVPort/releases), unzip it and open TVPort.app. It is signed ad hoc and not notarized, so the first time macOS refuses it: open **System Settings > Privacy & Security** and press **Open Anyway**.
5. **First run:** TVPort sets itself up and lists anything else the Mac needs in **Setup** (Homebrew packages; no .NET any more).
6. **Build your game:** add your game's folder and press **Build & Install**. A game's first build takes 30 to 60 minutes. After that a build takes a few minutes.

[tvport/README.md](tvport/README.md) has the details: the design, the memory and save mechanisms, the settings, and the limits.

## Credits

nxnative is by [seedds](https://github.com/seedds/nxnative), under the MIT License ([LICENSE](LICENSE)). The original TVPort is by [68hctmzzjf-svg](https://github.com/68hctmzzjf-svg/TVPort). TVPort's additions are under the same license. Artwork lookup includes code adapted from [NX2Apple](https://github.com/LNPANDY/NX2Apple); its [MIT notice](tvport/app/Resources/NX2Apple-LICENSE.txt) is included.

---

# nxnative

Play your own Nintendo Switch and Switch 2 games natively on Apple silicon Macs, iPhone and iPad. One script packs your game into a Mac app or an unsigned IPA that you sideload.

It is not an emulator: the game's own code runs directly on the Apple chip, with Switch graphics rebuilt on Metal. Nothing from any game is in this repository, and the project is not affiliated with Nintendo or any game publisher.

[Games](#games) · [Community front ends](#community-front-ends) · [Requirements](#requirements) · [How to play](#how-to-play) · [Discussions](#discussions) · [For developers](#for-developers)

## Games

Browse the community [Game Compatibility List](https://heyflorin.github.io/nx-game-list/) ([source](https://github.com/heyflorin/nx-game-list)) to filter games by platform and status or check your own games folder against the expected updates.

The full [tested games table](dm/games/README.md#games) includes original Switch games, tested builds, engines and graphics APIs. Each game's note records its tested platforms, progress and known issues.

These Switch 2 games have passed Mac gameplay testing. Build them from a [`.nup` file or a dump folder](#switch-2-games):

- [Animal Crossing: New Horizons – Nintendo Switch 2 Edition](dm/games/04006F8002326000/README.md)
- [Assassin's Creed Shadows](dm/games/04008150213A2000/README.md) — Animus Hub and opening Kyoto sequence tested with the Mac development build
- [Back to the Dawn](dm/games/040055202608A000/README.md) — title, character setup and opening sequence tested with the Mac development build
- [Bravely Default Flying Fairy HD Remaster](dm/games/0400DC401FCE6000/README.md)
- [Cronos: The New Dawn](dm/games/040023502410A000/README.md) — opening sequence and third-person gameplay tested with the Mac development build
- [Cyberpunk 2077](dm/games/0400DDB020648000/README.md)
- [DELTARUNE](dm/games/0400303021AAC000/README.md)
- [Devil May Cry 5](dm/games/0400CA902660C000/README.md)
- [Donkey Kong Bananza](dm/games/040074A01BF12000/README.md)
- [EA SPORTS FC 26](dm/games/0400C460219B2000/README.md)
- [eFootball Kick-Off!](dm/games/0400984020BE8000/README.md)
- [ELDEN RING Tarnished Edition](dm/games/0400F5802371E000/README.md)
- [Fallout 4 Anniversary Edition](dm/games/0400B7A02454A000/README.md) — character-creation mirror and opening Sanctuary Hills tested with the Mac development build
- [Fast Fusion](dm/games/040041E0212AE000/README.md)
- [FATAL FRAME II: Crimson Butterfly REMAKE](dm/games/04005550254B8000/README.md) — opening cutscene and forest path tested with the Mac development build
- [FINAL FANTASY VII REBIRTH](dm/games/04008BE0262BC000/README.md) — opening and Sector 0 tested with the Mac development build
- [FINAL FANTASY VII REMAKE INTERGRADE](dm/games/040093D0233B0000/README.md)
- [Fire Emblem Fortune's Weave](dm/games/04007EF01F8AE000/README.md) — up to 120 fps
- [Hades II – Nintendo Switch 2 Edition](dm/games/0400A00019DE0000/README.md)
- [Harvest Moon: Echoes of Teradea – Nintendo Switch 2 Edition](dm/games/0400839022642001/README.md)
- [HITMAN World of Assassination – Signature Edition](dm/games/04006CC0223D2000/README.md)
- [Hogwarts Legacy](dm/games/04009570209F8000/README.md)
- [Hollow Knight: Silksong – Nintendo Switch 2 Edition](dm/games/040013C00E930000/README.md)
- [Hyrule Warriors: Age of Imprisonment](dm/games/04003F40232DE000/README.md)
- [Kirby Air Riders](dm/games/040077201BE50000/README.md)
- [Kirby and the Forgotten Land – Nintendo Switch 2 Edition + Star-Crossed World](dm/games/04004D300C5AE001/README.md)
- [Kunitsu-Gami: Path of the Goddess](dm/games/04000470212CE000/README.md)
- [Lies of P: Complete Edition](dm/games/0400F0E024D46000/README.md)
- [Mario Kart 8 Deluxe](dm/games/0400152000022000/README.md)
- [Mario Kart World](dm/games/0400C3F00006E000/README.md)
- [Mario Tennis Fever](dm/games/0400D4201C6EA000/README.md)
- [Metroid Prime 4: Beyond – Nintendo Switch 2 Edition](dm/games/040019A01E2F2001/README.md)
- [Mewgenics](dm/games/04009B802881A000/README.md)
- [Mina the Hollower – Nintendo Switch 2 Edition](dm/games/0400DCD01F306000/README.md) — up to 120 fps
- [Minecraft: Nintendo Switch 2 Edition](dm/games/04008A90274EC000/README.md) — Vibrant Visuals world tested with the Mac development build
- [MONSTER HUNTER STORIES 3: TWISTED REFLECTION](dm/games/0400D1E0237CC000/README.md)
- [MOUSE: P.I. For Hire](dm/games/040094B02455C000/README.md)
- [Nintendo Switch 2 Welcome Tour](dm/games/040057C02159A000/README.md)
- [Nintendo Switch Sports Resort](dm/games/04008E001F098000/README.md)
- [Orbitals](dm/games/040032B023CA4000/README.md) — two players: a controller for player 2
- [Overcooked! 2 – Nintendo Switch 2 Edition](dm/games/04006FD0080B2001/README.md)
- [Persona 3 Reload](dm/games/040091C0232EE000/README.md)
- [Pikmin 4 – Nintendo Switch 2 Edition](dm/games/0400B7C00933A000/README.md)
- [Pokémon Legends: Z-A – Nintendo Switch 2 Edition](dm/games/0400F43008C44001/README.md)
- [Pokémon Pokopia](dm/games/0400A3A01EE4C000/README.md)
- [Pokémon Scarlet – Nintendo Switch 2 Edition](dm/games/0400A3D008C5C000/README.md)
- [PRAGMATA](dm/games/0400C76024710000/README.md)
- [Red Dead Redemption: Nintendo Switch 2 Edition](dm/games/040000B0196AA000/README.md)
- [Resident Evil 4](dm/games/0400569027BF4000/README.md)
- [Resident Evil 7 Biohazard Gold Edition](dm/games/0400101024F7A000/README.md)
- [Resident Evil Requiem](dm/games/0400A58024718000/README.md)
- [Resident Evil Village Gold Edition](dm/games/0400B78024F7E000/README.md)
- [Splatoon Raiders](dm/games/0400380020056000/README.md)
- [Star Fox](dm/games/0400E88025B1A000/README.md)
- [Star Wars Outlaws](dm/games/0400FED0215A4000/README.md)
- [Stellar Blade Complete Edition](dm/games/0400341027E14000/README.md)
- [Super Mario Bros. Wonder – Nintendo Switch 2 Edition + Meetup in Bellabel Park](dm/games/040015100B514001/README.md)
- [Super Mario Galaxy 2 – Nintendo Switch 2 Edition](dm/games/0400FD8022DAA000/README.md)
- [Super Mario Odyssey](dm/games/0400000000010000/README.md)
- [Super Mario Party Jamboree – Nintendo Switch 2 Edition + Jamboree TV](dm/games/0400965017338001/README.md)
- [The Adventures of Elliot: The Millennium Tales](dm/games/0400B6302227E000/README.md)
- [The Elder Scrolls IV: Oblivion Remastered](dm/games/0400A71024D16000/README.md)
- [The Elder Scrolls V: Skyrim Anniversary Edition](dm/games/04008C6024BB4000/README.md)
- [The Legend of Zelda: Breath of the Wild – Nintendo Switch 2 Edition](dm/games/04007EF00011E001/README.md)
- [The Legend of Zelda: Ocarina of Time](dm/games/0400486024DEC000/README.md)
- [The Legend of Zelda: Tears of the Kingdom – Nintendo Switch 2 Edition](dm/games/0400F2C0115B6001/README.md)
- [The Witcher 3: Wild Hunt – Nintendo Switch 2 Edition](dm/games/040012F028BC2000/README.md)
- [Xenoblade Chronicles: Definitive Edition – Nintendo Switch 2 Edition](dm/games/0400FF500E34A001/README.md)
- [Xenoblade Chronicles 2 – Nintendo Switch 2 Edition](dm/games/0400E95004038001/README.md)
- [Xenoblade Chronicles 3 – Nintendo Switch 2 Edition](dm/games/040074F013262001/README.md)
- [Xenoblade Chronicles X: Definitive Edition – Nintendo Switch 2 Edition](dm/games/0400453019AA8001/README.md)
- [Yakuza 0 Director's Cut](dm/games/0400BBB020FF0000/README.md)
- [Yoshi and the Mysterious Book](dm/games/0400245021D2C000/README.md)

## Community front ends

Community projects build on nxnative with tools to turn your games into apps for your iPhone, iPad or Mac without the command line, and libraries to organize and launch them. They are separate projects: questions and bugs about them go to their own pages.

- [NX2Apple](https://github.com/LNPANDY/NX2Apple) — Mac builder with a shared iPhone/iPad game library.
- [NX Play](https://github.com/varyform/nx-native-wrapper) — Mac library with device installs and save sync.
- [NxNative Launcher](https://github.com/rennan101us/nxnative_Launcher) — Mac launcher with guided builds and controller mapping.
- [nxnative Easy](https://github.com/nalancer08/nxnative-easy) — Mac game library with guided builds, iPhone and iPad installation and signature renewal, and iCloud save sync.
- [LumaNX](https://github.com/Xc1Ym/LumaNX) — Mac game builder with IPA export.
- [Cartouche](https://github.com/cartouche-app/Cartouche) — iPhone and iPad game library with storage installs, signature renewal and save sync, plus a Mac builder and launcher.
- [nxCompile](https://github.com/LowRezBandit/nxcompile) — Mac builder with batch builds, live logs, icon handling and `env.txt` editing.
- [nxLaunch](https://github.com/LowRezBandit/nxlaunch) — Fullscreen TV-mode Mac launcher with controller navigation, themes, audio and haptics.
- [Console](https://github.com/vTanco/nxnative-console) — Controller-driven Mac TV launcher with per-game settings, mods, cheats and player profiles.
- [Native Tactics](https://github.com/nativetactics/native-tactics) — Mac builder and game library with one-click nxnative setup, Switch 1/2 filtering, save import/sync and achievements.
- [Cartridge](https://github.com/Eriksrevenge1/cartridge) — Mac library and builder (nxnative fork) with a controller-driven full-screen mode, per-game settings, mods, cheats, and iPhone and iPad installation.

## Requirements

- **Mac:** Apple silicon, macOS 26.6 or later. Building games requires Xcode 27.0 or later (Xcode 27.2 recommended/tested).
- **iPhone:** A17 Pro chip or later, with iOS 26 or later.
- **iPad:** M1 chip or later, with iPadOS 26 or later.

The games' textures are BC-compressed, which older iPhones cannot read. Switch 2 builds are tested on the Mac; check each game's note for device-specific validation.

For a game without a profile, the script writes a survey and tries a provisional build with guessed settings. That build may not start; see [Port another game](docs/development.md#port-another-game).

## How to play

A minimal macOS GUI ([`gui/`](gui/README.md), prebuilt `.dmg` in [Releases](https://github.com/seedds/nxnative/releases)) is provided as a bare-minimum alternative to the command line. For a fuller library or launcher experience, see the [community front ends](#community-front-ends) above.

For a Switch 2 game, follow the [Switch 2 build instructions](#switch-2-games) with a `.nup` file or a dump folder.

### Build from the command line

You need a Mac with macOS 26.6 or later, [Xcode](https://developer.apple.com/download/all/?q=Xcode%2027.2) 27.2 (recommended; Xcode 27.0 or later minimum), [Homebrew](https://brew.sh) and an arm64 build of Python 3.12 or newer. To build an IPA, install Xcode's iOS platform (Xcode → Settings → Components).

The shaders are tested with Xcode 27.2's Metal compiler (minimum: Xcode 27.0 / Metal 32023.920; other versions at or above the minimum build with a note). Select Xcode before step 1: `sudo xcode-select -s /Applications/Xcode.app`. With several Xcode versions installed, name the recommended one `Xcode-27.2.app` and select it with `sudo xcode-select -s /Applications/Xcode-27.2.app`.

**1. Install the tools** (only once), in Terminal:

```
xcodebuild -downloadComponent MetalToolchain
git clone https://github.com/seedds/nxnative.git && cd nxnative
brew install xcodegen zstd glslang
python3 -m pip install lz4 "capstone>=5,<6" fonttools nsz zbic "backports.zstd; python_version < '3.14'"
```

**2. Put your Switch 1 game in a folder.** Include any updates and DLC you want to pack. The script reads `.nsp`, `.xci`, `.nsz` and `.xcz` files.

```
~/Games/MarioWonder/
  Super Mario Bros. Wonder [010015100B514000][v0].nsp
  Super Mario Bros. Wonder [010015100B514800][v327680].nsp
```

**3. Build**, with your game folder and your `prod.keys`:

```
python3 scripts/build_ipa_from_nsp.py ~/Games/MarioWonder -k ~/keys/prod.keys
```

For a Mac app, add `--platform mac-app` and open the resulting `.app` in Finder. By default, the script saves the IPA or Mac app in the game's folder. See [The packing script in detail](docs/development.md#the-packing-script-in-detail) for all options.

The first build takes 30–60 minutes and needs about twice the game's size plus 10 GB of free disk space. Rebuilding is much faster.

### Install

Install the IPA on your iPhone or iPad with a sideloading tool such as AltStore, Sideloadly or LiveContainer. If your tool offers **Increased Memory Limit**, turn it on: the bigger games need it. Note that LiveContainer disables Game Mode and caps apps at ~6 GB even on 12 GB iPhones (versus ~8 GB when installed directly, e.g. with `--prepare-xcode` and Xcode or a tool that enables Game Mode / Increased Memory Limit); for the heaviest games (such as *Ocarina of Time*), install directly rather than through LiveContainer.

Game too big to install? Build again with `--romfs separate`, and run the command the script prints once to copy the game files to your phone ([Quick reinstalls](docs/development.md#quick-reinstalls)). With AltServer, also add `--shader-files`: it cannot install a file of 2 GiB or more.

If a sideloading tool fails to extract a large IPA, try `--prepare-xcode` and [install from Xcode](docs/development.md#build-and-run-on-a-device-with-xcode).

Controls, saves and settings: [Playing](docs/playing.md).

### Switch 2 games

On the Apple TV, see [Switch 2 games on the Apple TV](docs/switch2-apple-tv.md) (experimental).

A Switch 2 game is built from one [NUP](https://github.com/a55uka/nup) container (a `.nup` file) or a folder of its files, not from NSPs. Neither needs `prod.keys`. A game this project has no profile for is surveyed and gets a provisional profile, as NSPs do ([Port another game](docs/development.md#port-another-game)), which may not boot. You get a Mac app; iPhone and iPad are untested.
Build a Switch 2 game from one [NUP](https://github.com/a55uka/nup) container (a `.nup` file) or a dump folder. Both inputs work without `prod.keys`. If the game has no profile in this project, the script surveys it and creates a provisional profile. The resulting build may fail to boot. See [Port another game](docs/development.md#port-another-game).

**From a `.nup` file**, which holds the base game, its updates and DLC in one file. Give the file, or a folder that holds it:

```
python3 scripts/build_ipa_from_nsp.py ~/Games/DonkeyKongBananza.nup --platform mac-app
```

[Hyrule Warriors: Age of Imprisonment](dm/games/04003F40232DE000/README.md) is played this way: its 47 GB NUP unpacks in under five minutes. A NUP that carries the game's control data (its NACP) and icon gives the app the game's name and icon; otherwise the name comes from the game's profile and the app has no icon unless you give it one with `--icon <image>` (`ICON` in Spyder; a JPEG or PNG of any size). The script also reads [NUPs with shifted metadata numbers](docs/reference/packing.md#a-nup-icon-is-written-as-control-data).

A Nintendo Switch 2 Edition of a Switch 1 game can hold both of its programs in one NUP: the Switch 1 program with the game data, and the Switch 2 program, which reads that data from the Switch 1 program and its Switch 2 files from the upgrade add-on. The script packs the Switch 2 program, with the Switch 1 program's game files beside its own and the add-on as DLC; `--program 0` packs the Switch 1 program instead.

A NUP without the base game can have an empty base record or omit the base record entirely. With no base record, every update must be marked `standalone_update`. In either case, the script reports that it is using the selected update as the whole game. That update needs a complete ExeFS and RomFS. If files are missing, pack a NUP with the base game. The script selects the newest update by default. Use `--package v<N>` to select another update. `v0` requires a base game. For a NUP without embedded DLC, pass `--aoc-dir <folder>` with numbered DLC RomFS images (`1.img`, `2.img`, …) ([Separate DLC for a NUP](docs/reference/packing.md#separate-dlc-for-a-nup)).

**From a folder of files**. The script expects this layout (`updates` and `dlc` are optional):

```
~/Games/DonkeyKongBananza/
  base/exefs/                     main, main.npdm, sdk, rtld
  base/romfs/
  updates/458752/exefs/           the update's version, as a decimal number
  updates/458752/romfs/           the patched RomFS, not a patch
  dlc/040074a01bf13001/0/romfs/   the DLC's title ID
```

```
python3 scripts/build_ipa_from_nsp.py ~/Games/DonkeyKongBananza --platform mac-app
```

You can also pass a complete update folder directly, for example `~/Games/DonkeyKongBananza/updates/458752`. The script treats a folder with `exefs/` and `romfs/` at its root as `base/`, including folders made by `nup extract`. Use `--icon <image>` (`ICON` in Spyder) to supply an icon for the app. To turn a dump folder into a NUP, run `nup pack ~/Games/DonkeyKongBananza game.nup`. See [The packing script in detail](docs/development.md#the-packing-script-in-detail) for more options.

## Discussions

Use [Discussions](https://github.com/seedds/nxnative/discussions) for questions, ideas and reports on how games run on your Mac or iPhone. File bug reports in [Issues](https://github.com/seedds/nxnative/issues) and include the log. Follow frame rate, resolution and which Macs hold 60 fps in [Ocarina of Time: state on main](https://github.com/seedds/nxnative/discussions/1789).

Packaged Mac and iOS apps for NVN games share new pipelines automatically and can download updated community lists from settings ([Prewarm contributions](docs/settings.md#prewarm-contributions)).

## For developers

[How it works](docs/development.md) · [Game notes](dm/games/README.md#games) · [Bring-up and debugging](docs/agents/README.md) · [Front ends](docs/frontends.md) · [Contributing](CONTRIBUTING.md)

## Acknowledgements

This project is built on other people's work ([licenses](dm/third_party/README.md)):

- **[d2r-mobile](https://github.com/jhaizhou-ops/d2r-mobile)** (MIT) developed this native-execution approach, for Diablo II: Resurrected. nxnative started as a copy of its generic parts: the NSO rewriter, the host that stands in for Horizon, the NVN-on-Metal layer and the iOS app shell. Fixes go both ways.
- **Ryujinx** (MIT): its shader translator (`Ryujinx.Graphics.Shader`, `Ryujinx.Common` and `Spv.Generator` 1.3.2, in `dm/third_party/ryujinx` with a few fixes listed in [its README](dm/third_party/ryujinx/README.md)) turns the games' shaders into SPIR-V. Its emulation of the kernel and system services is also a reference when the host's behaviour is in doubt.
- **[Atmosphère](https://github.com/Atmosphere-NX/Atmosphere)**: its kernel, mesosphère, is the reference for Horizon's synchronization semantics (address arbiter, condition variables).
- **[LibHac](https://github.com/Thealexbarney/LibHac)**: reads NSPs and layers updates over the base game in `dm/tools/nx_extract`.
- **[SPIRV-Cross](https://github.com/KhronosGroup/SPIRV-Cross)**: SPIR-V to Metal Shading Language.
- **[glslang](https://github.com/KhronosGroup/glslang)** compiles the GLSL of OpenGL games to SPIR-V for it.
- **[MacNativeGames](https://github.com/ly05010419/MacNativeGames)** (MIT): the GPU widening of 8-bit indices and in-pass clears in `dm/gfx/nvn/nvn_mtl.m`, and the visibility-counter lowering in the shader translator.

## License

MIT ([LICENSE](LICENSE)). Third-party code keeps its own license ([dm/third_party](dm/third_party/README.md)).
