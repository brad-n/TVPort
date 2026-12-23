"""DM_TV_OUTPUT (1080 or 2160): every place the host tells a game the display size reads it (hle_oe.c dm_display_size, hle_vi.c, hle_vk.m), the setting is documented, and
the switch is read only on a Mac. The reported sizes per mode are checked by dm/host/tests/t_oe.c."""
import os, re, unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))


def read(*p):
    with open(os.path.join(ROOT, *p), encoding='utf-8') as f: return f.read()


class TvOutput(unittest.TestCase):
    def test_every_display_report_follows_it(self):
        oe, vi, vk = read('dm/host/hle_oe.c'), read('dm/gfx/hle_vi.c'), read('dm/gfx/vk/hle_vk.m')
        self.assertRegex(oe, r'h_oe_DefRes, int \*w, int \*h\) \{\s*dm_display_size\(w, h\);')
        self.assertIn('dm_tv_output() == 2160', vi)
        self.assertRegex(vi, r'k_buf_max_res\[4\]\[2\] = \{\{1280, 720\}, \{1920, 1080\}, \{2560, 1440\}, \{3840, 2160\}\}')   # tier 3 is 4K
        # the tier both vi replies use: DM_DISPLAY_RES when it names one, else DM_TV_OUTPUT=2160's 4K, else what the screen holds
        self.assertRegex(vi, r'(?s)int ov = display_res_override\(\);\s+if \(ov >= 0\) \{[^\n]*return \(uint32_t\)ov; \}\s+'
                             r'if \(dm_tv_output\(\) == 2160\) \{ \*w = 3840; \*h = 2160; return 3; \}[^\n]*\s+if \(!front_display_pixels')
        # ListDisplays: the largest layer is that tier for a Switch 2 game, 4K under DM_TV_OUTPUT=2160 for a Switch 1 game
        self.assertRegex(vi, r'r = dm_sdk_ounce\(\) \? buf_max_res\(&w, &h, &fixed\) : dm_opmode\(\) == 1 && dm_tv_output\(\) == 2160 \? 3 : 1;')
        self.assertRegex(vi, r'lim\[3\] = \{1, \(uint64_t\)k_buf_max_res\[r\]\[0\], \(uint64_t\)k_buf_max_res\[r\]\[1\]\}')
        self.assertRegex(vi, r'h_vi_BufMaxRes[^}]*?r = buf_max_res\(')                  # QueryDisplayBufferMaxResolution: the same tier
        # the Vulkan surface: a Switch 2 game's docked tier, else 4K under DM_TV_OUTPUT=2160, and a swapchain may be as large as the surface
        self.assertRegex(vk, r'(?s)surf_ext\(void\) \{.*?dm_vi_docked_res\(&w, &h\)\) return.*?dm_opmode\(\) && dm_tv_output\(\) == 2160\) return \(VkExtent2D\)\{3840, 2160\};')
        self.assertRegex(vk, r'c->currentExtent = surf_ext\(\);.*maxImageExtent = \(VkExtent2D\)\{umax\(1920, c->currentExtent.width\), umax\(1080, c->currentExtent.height\)\}')

    def test_only_a_mac_reads_it(self):
        oe = read('dm/host/hle_oe.c')
        self.assertRegex(oe, r'#if TARGET_OS_OSX\s+const int mac = 1;\s+#else\s+const int mac = 0;')
        self.assertIn('return mac && e && atoi(e) == 2160 ? 2160 : 1080;', oe)

    def test_documented(self):
        rows = [l.split('\t') for l in read('docs/env_switches.tsv').splitlines()]
        row = [r for r in rows if r[0] == 'DM_TV_OUTPUT']
        self.assertEqual(len(row), 1); self.assertEqual(row[0][1], 'player')
        self.assertIn('### TV output', read('docs/settings.md'))
        self.assertIn('(`DM_TV_OUTPUT`)', read('docs/reference/rendering.md'))
        self.assertRegex(read('README.md'), r'DM_TV_OUTPUT')


if __name__ == '__main__': unittest.main()
