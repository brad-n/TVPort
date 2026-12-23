// iOS App entry: set the environment (game files, saves, shader libraries), write the host log to Documents/log.txt, create the window (front_ios.m), then run the host's dm_main on a big-stack thread.
// The game files (RomFS) ship inside the App at <App>/romfs; Documents/romfs.img (one image, scripts/push_romfs.sh; its name in any letter case, any *.img for a build with romfs.id) or a Documents/romfs folder is also accepted (lets you swap them without reinstalling). The DLC folder aoc/ likewise: Documents/aoc, else <App>/aoc.
#import <UIKit/UIKit.h>
#import <Metal/Metal.h>
#include <pthread.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "game_profile.h"   // game profile constants (the RomFS marker path)
#include "front.h"
#include "romfs_image.h"
#include "romfs_identity.h"
#include "player_env.h"
#include "env_file.h"
#if TARGET_OS_TV
#define DM_DATA_DIRECTORY NSCachesDirectory   // tvOS apps have no Documents to keep: Library/Caches holds the game files, the saves and the logs, and the system may purge it
#else
#define DM_DATA_DIRECTORY NSDocumentDirectory
#endif
#include "session_events.h"
#ifndef DM_PLAYER_BUILD
#define DM_PLAYER_BUILD 0
#endif

extern char **environ;
#if TARGET_OS_TV
void tv_record_last_played(void);   // SourcesTV/TVLastPlayed.m: tells SwitchTV (through its App Group) that this game was played just now
NSArray<NSString *> *tv_apply_switchtv_options(NSSet<NSString *> *from_launch);   // SourcesTV/TVOptions.m: the settings SwitchTV's Options page saved for this game; returns the variables it set
#endif

int dm_main(int argc, char **argv);   // dm/host/main.c compiled in with -Dmain=dm_main
UIViewController *front_ios_root(void);
#if !TARGET_OS_TV
UIInterfaceOrientationMask front_ios_app_orientations(void);   // front_ios.m: the orientations Rotation allows (DM_ROTATION)
#endif
void front_ios_focus_event(int ev);

static char *g_argv[4]; static int g_argc;

// Documents/romfs.img, one RomFS image file (dm/tools/romfs_image.py, scripts/push_romfs.sh): only a complete one counts. Its index is written last and ends the file, so a copy cut off partway is skipped
static int romfs_image_complete(NSString *path) {
    romfs_img *m = romfs_image_open(path.fileSystemRepresentation);
    if (!m) {
        if (errno != ENOENT) fprintf(stderr, "[RED] boot: invalid RomFS image %s (errno=%d); trying the folders\n", path.fileSystemRepresentation, errno);
        return 0;
    }
    romfs_image_close(m); return 1;
}
// A build made with DM_COPY_ROMFS=NO carries <App>/romfs.id (dm/host/romfs_identity.h): only a Documents/romfs.img with that identity is used. No romfs.id (the default build): any complete image
static int romfs_identity_accepts(NSString *img) {
    romfs_id want, got;
    int rc = romfs_id_check([NSBundle.mainBundle.resourcePath stringByAppendingPathComponent:@"romfs.id"].fileSystemRepresentation, img.fileSystemRepresentation, &want, &got);
    if (rc != ROMFS_ID_OK && rc != ROMFS_ID_NONE) fprintf(stderr, "[RED] boot: Documents/%s is not the image this build needs (verdict %d); not used\n", img.lastPathComponent.UTF8String, rc);
    return rc == ROMFS_ID_OK || rc == ROMFS_ID_NONE;
}
// The images in Documents: romfs.img in any letter case, romfs.img itself first. The NSP script writes the image as RomFS.img (extract/<version>/RomFS.img) and the Mac's
// file system ignores letter case, but iOS's does not: a copy made through Finder or the Files app keeps the source's name, which an exact lookup of romfs.img never finds.
// A build with romfs.id takes any *.img (a player may name it after the game, DarkSoulsRemastered.img): the identity picks the right one, so a stray image is skipped, not used
static NSArray<NSString *> *romfs_document_images(NSString *doc) {
    NSMutableArray<NSString *> *imgs = [NSMutableArray array];
    BOOL anyName = [NSFileManager.defaultManager fileExistsAtPath:[NSBundle.mainBundle.resourcePath stringByAppendingPathComponent:@"romfs.id"]];
    for (NSString *n in [NSFileManager.defaultManager contentsOfDirectoryAtPath:doc error:nil])
        if ([n caseInsensitiveCompare:@"romfs.img"] == NSOrderedSame || (anyName && ![n hasPrefix:@"."] && [n.pathExtension caseInsensitiveCompare:@"img"] == NSOrderedSame))
            [imgs addObject:[doc stringByAppendingPathComponent:n]];
    [imgs sortUsingComparator:^NSComparisonResult(NSString *a, NSString *b) {
        BOOL ea = [a.lastPathComponent isEqualToString:@"romfs.img"], eb = [b.lastPathComponent isEqualToString:@"romfs.img"];
        return ea != eb ? (ea ? NSOrderedAscending : NSOrderedDescending) : [a compare:b];
    }];
    return imgs;
}
static NSString *romfs_locate(NSString *prog) {   // prog: a game of several programs, the running program's folder in the app (p<N>); nil otherwise
    NSFileManager *fm = NSFileManager.defaultManager;
    NSString *doc = NSSearchPathForDirectoriesInDomains(DM_DATA_DIRECTORY, NSUserDomainMask, YES)[0];
    if (prog) {   // the program's files are in the app (Documents holds one image, one program's)
        NSString *p = [NSBundle.mainBundle.resourcePath stringByAppendingPathComponent:prog], *img = [p stringByAppendingPathComponent:@"romfs.img"], *d = [p stringByAppendingPathComponent:@"romfs"];
        if (romfs_image_complete(img)) return img;
        return [fm fileExistsAtPath:[d stringByAppendingPathComponent:@(DM_GAME_ROMFS_MARKER)]] ? d : nil;
    }
    for (NSString *img in romfs_document_images(doc)) {
        if (!romfs_image_complete(img) || !romfs_identity_accepts(img)) continue;
        // A folder copy from before images is now dead weight of up to many GB (often cut off partway). Deleting its 300,000 files here took longer than iOS allows an app to start
        // (Tears of the Kingdom: killed on a black screen), so it is moved aside at once and deleted in the background, leftovers of an interrupted delete included
        NSString *old = [doc stringByAppendingPathComponent:@"romfs"], *tmp = NSTemporaryDirectory();
        if ([fm fileExistsAtPath:old] && [fm moveItemAtPath:old toPath:[tmp stringByAppendingPathComponent:[@"romfs-old-" stringByAppendingString:NSUUID.UUID.UUIDString]] error:nil])
            fprintf(stderr, "boot: Documents/romfs moved aside for deletion (Documents/%s replaces it)\n", img.lastPathComponent.UTF8String);
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_BACKGROUND, 0), ^{
            NSFileManager *bfm = [NSFileManager new];
            for (NSString *n in [bfm contentsOfDirectoryAtPath:tmp error:nil]) if ([n hasPrefix:@"romfs-old-"]) [bfm removeItemAtPath:[tmp stringByAppendingPathComponent:n] error:nil];
        });
        return img;
    }
    NSString *bundledImage = [NSBundle.mainBundle.resourcePath stringByAppendingPathComponent:@"romfs.img"];
    NSString *documentFolder = [doc stringByAppendingPathComponent:@"romfs"];
    if ([fm fileExistsAtPath:[documentFolder stringByAppendingPathComponent:@(DM_GAME_ROMFS_MARKER)]]) return documentFolder;
    if (romfs_image_complete(bundledImage)) return bundledImage;
    for (NSString *d in @[[doc stringByAppendingPathComponent:@"romfs"], [NSBundle.mainBundle.resourcePath stringByAppendingPathComponent:@"romfs"]])
        if ([fm fileExistsAtPath:[d stringByAppendingPathComponent:@(DM_GAME_ROMFS_MARKER)]]) return d;   // only a directory containing the game profile's romfs_marker path counts (Mario: System/Resource, the resource size table)
    return nil;
}

// Add-on content (DLC): each DLC's RomFS image at <dir>/<index>.img (or a legacy <index>/ folder). Like the game files, Documents/aoc comes before <App>/aoc.
// A DM_AOC_DIR that is already set (env.txt, the launch environment) wins. The host mounts and counts the DLC from DM_AOC_DIR (hle_fs.c, hle_misc.c)
static void aoc_locate(void) {
    if (getenv("DM_AOC_DIR")) return;
    NSFileManager *fm = NSFileManager.defaultManager;
    NSString *doc = NSSearchPathForDirectoriesInDomains(DM_DATA_DIRECTORY, NSUserDomainMask, YES)[0];
    for (NSString *d in @[[doc stringByAppendingPathComponent:@"aoc"], [NSBundle.mainBundle.resourcePath stringByAppendingPathComponent:@"aoc"]]) {
        BOOL dir = NO;
        if (![fm fileExistsAtPath:d isDirectory:&dir] || !dir) continue;
        setenv("DM_AOC_DIR", d.fileSystemRepresentation, 0);
        fprintf(stderr, "boot: DLC from %s\n", d.fileSystemRepresentation);
        return;
    }
}

// Boot prerequisites (done before UIApplicationMain): directories / environment variables / log -- the host's early load reads these
// Why a slim build found no usable game files: the verdict on Documents/romfs.img (the first of romfs_document_images), in the log and for the screen (front_ios_boot_message). NULL when the build has no romfs.id
static char g_boot_message[640];
const char *front_ios_boot_message(void) { return g_boot_message[0] ? g_boot_message : NULL; }

static bool g_hud_enabled_from_saved_choice;
bool front_ios_hud_enabled_from_saved_choice(void) { return g_hud_enabled_from_saved_choice; }

// TVPort's tvOS host decodes BC textures in nvn_mtl.m, so hardware BC support is not a startup requirement there.
// Why this device cannot run the games: its GPU has no BC texture formats, which the games' textures use and the host does not decompress (dm/gfx/tex/README.md; the A16 and older,
// GitHub issue #704), so the screen says so instead of Metal aborting at the game's first BC texture. NULL on a supported device. Called by startGame (front_ios.m) once the launcher has set
// its switches, so this device check gives front_hud_env() a chance to enable the Performance HUD at Play (GitHub issue #840).
const char *front_ios_device_check(void) {
    static char msg[320]; static int done;
    if (done++) return msg[0] ? msg : NULL;
    id<MTLDevice> gpu = MTLCreateSystemDefaultDevice();   // the system default device, the one the graphics layers take
    if (!gpu) {
        snprintf(msg, sizeof msg, "No Metal GPU is available on this device.");
    } else {
        if (gpu.supportsBCTextureCompression) return NULL;
#if TARGET_OS_TV
        fprintf(stderr, "boot: GPU %s has no hardware BC texture support; using TVPort's texture decoder.\n", gpu.name.UTF8String);
        return NULL;
#else
        snprintf(msg, sizeof msg, "This device's GPU (%s) cannot read BC-compressed textures, which the games use. It needs an iPhone 15 Pro or newer (A17 Pro chip or later) or an iPad with an M1 chip or later.",
                 gpu.name.UTF8String);
#endif
    }
    fprintf(stderr, "[RED] boot: %s\n", msg);
    return msg;
}
static void romfs_identity_report(NSString *doc) {
    romfs_id want, got;
    int rc = romfs_id_check([NSBundle.mainBundle.resourcePath stringByAppendingPathComponent:@"romfs.id"].fileSystemRepresentation,
                            (romfs_document_images(doc).firstObject ?: [doc stringByAppendingPathComponent:@"romfs.img"]).fileSystemRepresentation, &want, &got);
    if (rc == ROMFS_ID_OK || rc == ROMFS_ID_NONE) return;
    romfs_id_message(rc, &want, &got, NSBundle.mainBundle.bundleIdentifier.UTF8String ?: "<bundle ID>", g_boot_message, sizeof g_boot_message);
    fprintf(stderr, "[RED] boot: %s\n", g_boot_message);
}

static bool boot_switches(NSString *doc, NSString *res) {
    NSFileManager *fm = NSFileManager.defaultManager;
    // A code variant's settings and RomFS overlay travel with its embedded executable. Load them together before the launcher or the host starts.
    NSString *variant = [res stringByAppendingPathComponent:@"dm/variant"];
    NSString *variantEnv = [variant stringByAppendingPathComponent:@"env.txt"];
    NSString *variantRom = [variant stringByAppendingPathComponent:@"romfs"];
    NSString *variantText = nil;
    if ([fm fileExistsAtPath:variant]) {
        variantText = [NSString stringWithContentsOfFile:variantEnv encoding:NSUTF8StringEncoding error:nil];
        BOOL directory = NO;
        if (!variantText.length || ![fm fileExistsAtPath:variantRom isDirectory:&directory] || !directory) {
            snprintf(g_boot_message, sizeof g_boot_message, "This app's game variant is missing its settings or game data. Rebuild the app.");
            fprintf(stderr, "[RED] boot: %s\n", g_boot_message);
            return false;
        }
    }
    // Environment switch files (for on-device diagnostics: a sideloaded app cannot be given environment variables from outside): one KEY=VALUE per line, # starts a comment (env_file.h). What sets a
    // variable, first to last, each only where nothing earlier did: the code variant's env.txt (which overrides the launch environment too: its code needs it); the launch environment; the player's
    // env.txt (Documents, Library/Caches on tvOS: hand edits); on the Apple TV, the choices SwitchTV's Options page saved (SourcesTV/TVOptions.m); the bundle's dm/env.txt (build_ipa.sh's DM_ENV_FILE:
    // the build's own values, TVPort's build choices among them); then the game's defaults
    NSMutableArray<NSString *> *from_file = [NSMutableArray array], *from_launch = [NSMutableArray array], *from_player = [NSMutableArray array], *from_switchtv = [NSMutableArray array];
    for (char **e = environ; *e; e++) {   // set at launch (Xcode, devicectl): before the env files, and the launcher keeps them
        const char *eq = strchr(*e, '='); NSString *k = eq && !strncmp(*e, "DM_", 3) ? [[NSString alloc] initWithBytes:*e length:(NSUInteger)(eq - *e) encoding:NSUTF8StringEncoding] : nil;
        if (k) [from_launch addObject:k];
    }
    for (NSString *raw in [variantText componentsSeparatedByCharactersInSet:NSCharacterSet.newlineCharacterSet]) {   // nil without a variant
        NSString *ln = [raw stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceCharacterSet]; NSRange eq = [ln rangeOfString:@"="];
        if (!ln.length || [ln hasPrefix:@"#"] || eq.location == NSNotFound || !eq.location) continue;
        NSString *k = [ln substringToIndex:eq.location], *v = [ln substringFromIndex:eq.location + 1];
        setenv(k.UTF8String, v.UTF8String, 1); [from_file addObject:k];
        fprintf(stderr, "boot: env %s=%s (variant/env.txt)\n", k.UTF8String, v.UTF8String);
    }
#if DM_PLAYER_BUILD
    // Player-facing choices belong to the launcher, including saved choices.
    // Neither old diagnostic files nor bundled defaults may lock those rows.
    // Dedicated iOS UI controls outside launcher.json are included too; DM_PAD_MAP has no iOS UI
    // and remains configurable through Documents/env.txt.
    NSMutableSet<NSString *> *launcher_keys = [NSMutableSet setWithArray:@[@"DM_USER", @"DM_LAN_PEERS", @"DM_SAVE_SYNC"]];
    NSData *settings_data = [NSData dataWithContentsOfFile:[res stringByAppendingPathComponent:@"dm/launcher.json"]];
    NSDictionary *settings_file = settings_data ? [NSJSONSerialization JSONObjectWithData:settings_data options:0 error:nil] : nil;
    for (NSDictionary *row in settings_file[@"settings"]) if ([row[@"env"] isKindOfClass:NSString.class]) [launcher_keys addObject:row[@"env"]];
    BOOL (^skip)(NSString *) = ^BOOL(NSString *k) {
        return dm_player_diagnostic_key(k.UTF8String) || [launcher_keys containsObject:k] || ([launcher_keys containsObject:@"DM_METAL_HUD"] && [k isEqualToString:@"MTL_HUD_ENABLED"]);
    };
#else
    BOOL (^skip)(NSString *) = nil;
#endif
    NSString *(^winner)(NSString *) = ^NSString *(NSString *k) { return dm_env_source(k, from_launch, from_player, from_switchtv); };   // for the log: what set a variable an env file finds set
    dm_env_file_apply([doc stringByAppendingPathComponent:@"env.txt"], "env.txt", from_player, skip, winner);   // the player's
    [from_file addObjectsFromArray:from_player];
#if TARGET_OS_TV
    [from_switchtv addObjectsFromArray:tv_apply_switchtv_options([NSSet setWithArray:from_launch])];   // the Apple TV has no launcher screen: SwitchTV's Options page is its saved choices, and they win over the build's
#endif
    dm_env_file_apply([[res stringByAppendingPathComponent:@"dm"] stringByAppendingPathComponent:@"env.txt"], "dm/env.txt", from_file, skip, winner);   // the build's
    // The RomFS overlay, first match wins: the code variant's (its code needs those files), then what an env file or the launch set, then the mod folders the NSP script packed
    // (--romfs-overlay → <App>/mods/<NNN>, in its priority order), which a player's own overlay can still replace
    NSMutableArray<NSString *> *overlay = [NSMutableArray array];
    if (variantText) { [overlay addObject:variantRom]; fprintf(stderr, "boot: embedded code variant's RomFS overlay is active\n"); }
    const char *extra = getenv("DM_ROMFS_OVERLAY");
    if (extra && *extra) [overlay addObject:@(extra)];
    NSString *mods = [res stringByAppendingPathComponent:@"mods"];
    for (NSString *name in [[fm contentsOfDirectoryAtPath:mods error:nil] sortedArrayUsingSelector:@selector(compare:)]) {
        BOOL directory = NO; NSString *mod = [mods stringByAppendingPathComponent:name];
        if ([name hasPrefix:@"."] || ![fm fileExistsAtPath:mod isDirectory:&directory] || !directory) continue;
        [overlay addObject:mod]; fprintf(stderr, "boot: packed mod folder %s\n", name.UTF8String);
    }
    if (overlay.count) setenv("DM_ROMFS_OVERLAY", [overlay componentsJoinedByString:@":"].fileSystemRepresentation, 1);
    setenv("DM_ENV_FILE_KEYS", [from_file componentsJoinedByString:@" "].UTF8String, 1);   // the launcher keeps what an env file set (LauncherSettings.swift)
    setenv("DM_ENV_LAUNCH_KEYS", [from_launch componentsJoinedByString:@" "].UTF8String, 1);   // and what the launch environment set (docs/frontends.md, Saved choices)
    return true;
}

static NSString *program_env(void);
static int boot_env(void) {
    NSFileManager *fm = NSFileManager.defaultManager;
    NSString *doc = NSSearchPathForDirectoriesInDomains(DM_DATA_DIRECTORY, NSUserDomainMask, YES)[0];
    NSString *res = NSBundle.mainBundle.resourcePath;
    for (NSString *d in @[@"save", @"temp"]) [fm createDirectoryAtPath:[doc stringByAppendingPathComponent:d] withIntermediateDirectories:YES attributes:nil error:nil];
    // Keep game files, scratch data and local save-backups out of device backups (Documents is backed up by default; a RomFS is many GB and APFS clones inside save-backups upload un-deduplicated). Live saves, logs and the pipeline list stay in the backup
    for (NSString *d in [@[@"romfs", @"aoc", @"temp", @"save-backups"] arrayByAddingObjectsFromArray:[romfs_document_images(doc) valueForKey:@"lastPathComponent"]]) {
        NSURL *u = [NSURL fileURLWithPath:[doc stringByAppendingPathComponent:d]]; NSError *e = nil;
        if ([fm fileExistsAtPath:u.path] && ![u setResourceValue:@YES forKey:NSURLIsExcludedFromBackupKey error:&e]) fprintf(stderr, "boot: %s could not be excluded from backup: %s\n", d.UTF8String, e.localizedDescription.UTF8String);
    }
    // Log: the host only writes to stderr; redirect it to Documents/log.txt (the previous one is kept as log.prev.txt), retrieve it from the Files app when something goes wrong
    NSString *log = [doc stringByAppendingPathComponent:@"log.txt"], *prev = [doc stringByAppendingPathComponent:@"log.prev.txt"];
    [fm removeItemAtPath:prev error:nil]; [fm moveItemAtPath:log toPath:prev error:nil];
    if (freopen(log.fileSystemRepresentation, "w", stderr)) setvbuf(stderr, NULL, _IOLBF, 0);
    bool switches_ok = boot_switches(doc, res);
    dm_session_events_init(doc.fileSystemRepresentation, NULL, 1);   // before program_env so a missing variant or RomFS writes boot_failed
    if (!switches_ok) { dm_session_events_end_boot_failed(); return 0; }
    front_hud_env();   // DM_METAL_HUD from the launch environment or an env file
    // On the M4 iPad Air, setting MTL_HUD_ENABLED at Play was too late. Apply the saved choice before UIApplicationMain (GitHub issue #840).
    const char *ignore_saved = getenv("DM_SAVED_CHOICES");
    if (!getenv("DM_METAL_HUD") && !getenv("MTL_HUD_ENABLED") && (!ignore_saved || strcmp(ignore_saved, "0"))) {
        id saved = [NSUserDefaults.standardUserDefaults objectForKey:@"launcher.DM_METAL_HUD"];
        if ([saved isKindOfClass:NSString.class] && [saved isEqualToString:@"1"]) {
            setenv("DM_METAL_HUD", "1", 0);
            front_hud_env();
            unsetenv("DM_METAL_HUD");   // Play still sets the app's HUD choice
            g_hud_enabled_from_saved_choice = getenv("MTL_HUD_ENABLED") != NULL;
        }
    }
    // Game language (nn::oe::GetDesiredLanguage, hle_oe.c): the one the IPA was packed with (the NSP script's LANGUAGE / --language → DMLanguage in Info.plist), unless an env file sets DM_LANG
    // (or the launcher, which replaces this default before the game starts)
    NSString *lang = [NSBundle.mainBundle objectForInfoDictionaryKey:@"DMLanguage"];
    if (!getenv("DM_LANG") && [lang isKindOfClass:NSString.class] && lang.length) setenv("DM_LANG", lang.UTF8String, 0);
    fprintf(stderr, "boot: game language %s\n", getenv("DM_LANG") ?: "en-US");
    NSString *dm = program_env();
    if (!dm) { romfs_identity_report(doc); fprintf(stderr, "boot: game files not found (Documents/romfs.img, Documents/romfs or <App>/romfs)\n"); dm_session_events_end_boot_failed(); return 0; }
    setenv("DM_SAVE", [doc stringByAppendingPathComponent:@"save"].fileSystemRepresentation, 0);
    setenv("DM_TEMP", [doc stringByAppendingPathComponent:@"temp"].fileSystemRepresentation, 0);
    setenv("DM_ALBUM_DIR", [doc stringByAppendingPathComponent:@"album"].fileSystemRepresentation, 0);   // local album screenshots (hle_album.c), visible in Files; created lazily on first save
    setenv("DM_SDCARD", [doc stringByAppendingPathComponent:@"sdmc"].fileSystemRepresentation, 0);   // SD card (hle_fs.c MountSdCard), visible in Files; created lazily on first mount
    setenv("DM_SYSTEM_DIR", [doc stringByAppendingPathComponent:@"system"].fileSystemRepresentation, 0);
    setenv("DM_GUEST_FILE_DIR", NSTemporaryDirectory().fileSystemRepresentation, 0);   // DM_GUEST_FILE (hle_svc.c) keeps the guest's memory in files there
    setenv("DM_FONT_DIR", [[res stringByAppendingPathComponent:@"dm"] stringByAppendingPathComponent:@"font"].fileSystemRepresentation, 0);   // Shared-font stand-ins (standard.ttf / nintendo_ext.ttf): iOS lacks the macOS font path
    aoc_locate();   // add-on content: Documents/aoc, else <App>/aoc; an empty Documents/aoc explicitly selects no DLC
    NSString *pso = [res stringByAppendingPathComponent:@"pso"];   // the pipeline archive made offline (build_ipa.sh, dm/gfx/tools/pso_offline.py): the shader pairs' bases, which the device then does not build
    if ([fm fileExistsAtPath:pso]) setenv("DM_PSO_BUNDLE", pso.fileSystemRepresentation, 0);
    // HEVC sidecars of the game's AV1 movies (TVPort's Convert movies, dm/tools/movie_hevc.py), sent beside romfs.img: decoded in hardware where the chip has no AV1 decoder (hle_movie_hevc.c).
    // An emptied one (Convert movies turned off) is not named; DM_MOVIE_HEVC=0 in an env file turns a pack off
    NSString *moviePack = [doc stringByAppendingPathComponent:@"movies-hevc.pack"];
    if ([[fm attributesOfItemAtPath:moviePack error:nil] fileSize] >= 64) setenv("DM_MOVIE_HEVC", moviePack.fileSystemRepresentation, 0);
    chdir(doc.fileSystemRepresentation);
    g_argv[0] = strdup("dmhost"); g_argv[1] = strdup(dm.fileSystemRepresentation); g_argc = 2;
    dm_host_preload_start(g_argc, g_argv);   // Module tables / relocation / takeover run early in the background, in parallel with UIKit startup (and the launcher: the settings it sets are read when the game starts)
    return 1;
}

// The running program's files (an app holding the programs of one game, build_ipa.sh PROGRAMS_TSV: Super Mario 3D All-Stars' launcher and the games it starts): dm/programs.txt lists them, and each has
// its own: <App>/p<N>/romfs.img (html and jit beside it), <App>/msl/p<N>, <App>/dm/p<N> (rewriter tables, shader tables, launcher settings) and its modules in sections tagged p<N> (DM_EMBED_TAG, loader.c).
// The host's profile is the program's (DM_PROGRAM, main.c dm_game_cur). oe::ExecuteProgram records the program and its parameters in Documents/program.bin (DM_EXEC_OUT, hle_oe.c), names it on screen, schedules a
// notification that opens the app (front_ios.m front_program_handoff) and ends; this start reads the record and takes it away, so a later start, after the player quit the game, is at the launcher as on the Switch.
// Started from the record, the settings screen stays away (DM_LAUNCHER=0): the player is on the way into a game. Returns the program's dm folder (the host's modules folder), nil when its game files are missing
static NSString *program_env(void) {
    NSFileManager *fm = NSFileManager.defaultManager;
    NSString *doc = NSSearchPathForDirectoriesInDomains(DM_DATA_DIRECTORY, NSUserDomainMask, YES)[0], *res = NSBundle.mainBundle.resourcePath;
    NSString *dmdir = [res stringByAppendingPathComponent:@"dm"], *msl = [res stringByAppendingPathComponent:@"msl"], *prog = nil;
    NSString *plist = [NSString stringWithContentsOfFile:[dmdir stringByAppendingPathComponent:@"programs.txt"] encoding:NSUTF8StringEncoding error:nil];
    if (plist) {
        NSArray *have = [plist componentsSeparatedByCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
        NSString *rec = [doc stringByAppendingPathComponent:@"program.bin"]; NSData *d = [NSData dataWithContentsOfFile:rec]; int32_t n = 0;
        if (d.length >= 4) { memcpy(&n, d.bytes, 4); [fm removeItemAtPath:rec error:nil]; setenv("DM_LAUNCHER", "0", 1); }
        if (![have containsObject:[NSString stringWithFormat:@"%d", n]]) { fprintf(stderr, "[RED] boot: program %d is not in this app; program 0\n", n); n = 0; d = nil; }
        prog = [NSString stringWithFormat:@"p%d", n];
        NSString *lp = [doc stringByAppendingPathComponent:@"launch_param.bin"];
        if (d.length > 4) { [[d subdataWithRange:NSMakeRange(4, d.length - 4)] writeToFile:lp atomically:YES]; setenv("DM_LAUNCH_PARAM", lp.fileSystemRepresentation, 1); }
        else { [fm removeItemAtPath:lp error:nil]; unsetenv("DM_LAUNCH_PARAM"); }
        setenv("DM_PROGRAM", [NSString stringWithFormat:@"%d", n].UTF8String, 1);
        setenv("DM_EMBED_TAG", prog.UTF8String, 1);
        setenv("DM_EXEC_OUT", rec.fileSystemRepresentation, 0);
        dmdir = [dmdir stringByAppendingPathComponent:prog]; msl = [msl stringByAppendingPathComponent:prog];
        setenv("DM_APP_DM", dmdir.fileSystemRepresentation, 1);   // the launcher's settings (Launcher.swift)
        // Expose every bundled program's RomFS and NVN shader library in the same DM_PROGRAMS table the Mac uses (hle_fs.c cross-program MountRom, nvn_mtl.m sibling shaders)
        NSMutableString *rows = [NSMutableString stringWithString:@"# The programs of this iOS app (main.m; hle_fs.c, nvn_mtl.m)\n"];
        for (NSString *tok in have) {
            if (!tok.length) continue;
            char *end = NULL; long idx = strtol(tok.UTF8String, &end, 10);
            if (!end || *end || idx < 0 || idx > 0xfff) continue;
            NSString *pk = [NSString stringWithFormat:@"p%ld", idx];
            NSString *pdir = [res stringByAppendingPathComponent:pk];
            NSString *pimg = [pdir stringByAppendingPathComponent:@"romfs.img"];
            NSString *pfold = [pdir stringByAppendingPathComponent:@"romfs"];
            BOOL isDir = NO;
            NSString *prom = [fm fileExistsAtPath:pimg] ? pimg : ([fm fileExistsAtPath:pfold isDirectory:&isDir] && isDir ? pfold : nil);
            NSString *pmsl = [[res stringByAppendingPathComponent:@"msl"] stringByAppendingPathComponent:pk];
            NSString *pshmap = [[[res stringByAppendingPathComponent:@"dm"] stringByAppendingPathComponent:pk] stringByAppendingPathComponent:@"shader_map.tsv"];
            [rows appendFormat:@"%ld", idx];
            if (prom) [rows appendFormat:@"\tDM_ROMFS=%@", prom];
            if ([fm fileExistsAtPath:pmsl]) [rows appendFormat:@"\tDM_MSL_DIR=%@", pmsl];
            if ([fm fileExistsAtPath:pshmap]) [rows appendFormat:@"\tDM_NVN_SHMAP=%@", pshmap];
            [rows appendString:@"\n"];
        }
        NSString *ptsv = [doc stringByAppendingPathComponent:@"programs.tsv"];
        if ([rows writeToFile:ptsv atomically:YES encoding:NSUTF8StringEncoding error:nil]) setenv("DM_PROGRAMS", ptsv.fileSystemRepresentation, 0);
        fprintf(stderr, "boot: program %d of %s (%zu bytes of launch parameter)\n", n, [[plist stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet] stringByReplacingOccurrencesOfString:@"\n" withString:@" "].UTF8String, d.length > 4 ? (size_t)d.length - 4 : 0);
    } else {
        // RestartProgram of a single-program app saves its opaque parameter before asking the player to reopen.
        NSString *record = [doc stringByAppendingPathComponent:@"restart_param.bin"];
        NSString *param = [doc stringByAppendingPathComponent:@"launch_param.bin"];
        setenv("DM_RESTART_OUT", record.fileSystemRepresentation, 1);
        if (!rename(record.fileSystemRepresentation, param.fileSystemRepresentation)) {
            setenv("DM_LAUNCH_PARAM", param.fileSystemRepresentation, 1);
            setenv("DM_LAUNCHER", "0", 1);
        } else if (errno != ENOENT) {
            fprintf(stderr, "[RED] boot: cannot consume restart parameter (errno %d)\n", errno);
        }
    }
    NSString *romfs = romfs_locate(prog);
    if (!romfs) return nil;
    fprintf(stderr, "boot: game files %s\n", romfs.fileSystemRepresentation);
    setenv("DM_ROMFS", romfs.fileSystemRepresentation, 0);
    // The RomFS of the application's other programs (scripts/pack_nup.py, a Switch 2 Edition's Switch 1 program), which the game mounts by program index (hle_fs.c): in the app beside its
    // RomFS, also when that RomFS is Documents/romfs.img
    NSString *sib = [(prog ? [NSBundle.mainBundle.resourcePath stringByAppendingPathComponent:prog] : NSBundle.mainBundle.resourcePath) stringByAppendingPathComponent:@"romfs_programs"];
    if ([fm fileExistsAtPath:sib]) setenv("DM_ROMFS_PROGRAMS", sib.fileSystemRepresentation, 0);
    setenv("DM_NVN_SHMAP", [dmdir stringByAppendingPathComponent:@"shader_map.tsv"].fileSystemRepresentation, 0);
    setenv("DM_MSL_DIR", msl.fileSystemRepresentation, 0);
    NSString *control = [dmdir stringByAppendingPathComponent:@"control.nacp"];   // the game's control data (build_ipa.sh program_tables; hle_fs.c control_read)
    if ([fm fileExistsAtPath:control]) setenv("DM_CONTROL_NACP", control.fileSystemRepresentation, 0);
    return dmdir;
}
static int g_boot_ok;

static void *boot_thread(void *p) {
    (void)p;
#if !TARGET_OS_TV
    static char alt[65536]; stack_t ss = {.ss_sp = alt, .ss_size = sizeof alt}; sigaltstack(&ss, 0);   // crash printing must work on the host thread too
#endif
    int rc = dm_main(g_argc, g_argv);
    fprintf(stderr, "boot: dm_main returned %d\n", rc);
    return NULL;
}
void front_ios_boot(void) {   // Called by front_ios.m once the window and Metal view exist
    static int once; if (once++ || !g_boot_ok) return;
    void front_ios_audio_session(void); front_ios_audio_session();   // set a short I/O buffer before the game opens audio output (front_ios.m)
    pthread_attr_t a; pthread_attr_init(&a); pthread_attr_setstacksize(&a, 64u << 20);   // the Switch main thread stack is set by npdm; the host gives plenty
    pthread_t t; pthread_create(&t, &a, boot_thread, NULL); pthread_detach(t);
}
int front_ios_boot_ok(void) { return g_boot_ok; }

@interface App : UIResponder <UIApplicationDelegate>
@end
@implementation App
- (UISceneConfiguration *)application:(UIApplication *)a configurationForConnectingSceneSession:(UISceneSession *)s options:(UISceneConnectionOptions *)o {
    return [[UISceneConfiguration alloc] initWithName:[s.role isEqualToString:UIWindowSceneSessionRoleExternalDisplayNonInteractive] ? @"TV" : @"Default" sessionRole:s.role];   // a TV (front_ios.m DmTVSceneDelegate)
}
#if !TARGET_OS_TV
// Replaces the Info.plist orientation list: Rotation (DM_ROTATION) can turn a phone upright, auto keeps the list (front_ios.m front_ios_app_orientations)
- (UIInterfaceOrientationMask)application:(UIApplication *)a supportedInterfaceOrientationsForWindow:(UIWindow *)w { return front_ios_app_orientations(); }
#endif
- (void)applicationWillTerminate:(UIApplication *)a { (void)a; dm_session_events_end_quit(); }
@end

// Scene lifecycle: create the window + hand focus events to front_ios.m
@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>
@property (strong, nonatomic) UIWindow *window;
@end
@implementation SceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)o {
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = front_ios_root();
    [self.window makeKeyAndVisible];
}
// A switchtv-<title ID>://play link (the SwitchTV launcher, Apple TV): opening the app is all it asks for, so the link needs no handling and its query is ignored
- (void)scene:(UIScene *)scene openURLContexts:(NSSet<UIOpenURLContext *> *)contexts {}
- (void)sceneWillResignActive:(UIScene *)s { front_ios_focus_event(0); }
- (void)sceneDidEnterBackground:(UIScene *)s { front_ios_focus_event(1); }
- (void)sceneWillEnterForeground:(UIScene *)s { front_ios_focus_event(2); }
- (void)sceneDidBecomeActive:(UIScene *)s {
    front_ios_focus_event(3);
#if TARGET_OS_TV
    tv_record_last_played();
#endif
}
@end

int main(int argc, char **argv) {
    @autoreleasepool { g_boot_ok = boot_env(); }
    @autoreleasepool { return UIApplicationMain(argc, argv, nil, NSStringFromClass(App.class)); }
}
