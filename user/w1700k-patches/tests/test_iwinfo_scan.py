"""Pinned libiwinfo source contracts and optional wifi-scripts ucode replay.
No executed C or real RF scans.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / 'fixtures/iwinfo-scan'
PATCHES = ROOT / 'tree/package/network/utils/iwinfo/patches'
PATCH = PATCHES / '998-fix-multi-radio-scan.patch'


def function(source, name):
    match = re.search(r'\b' + re.escape(name) + r'\([^;{}]*\)\s*\{', source)
    if match is None:
        raise AssertionError('missing function: ' + name)
    begin = source.index('{', match.start())
    depth, end = 1, begin + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[begin:end]


class IwinfoScan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='iwinfo-scan-')
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name)
        manifest = json.loads((FIXTURES / 'manifest.json').read_text())
        for name, record in manifest['files'].items():
            data = (FIXTURES / name).read_bytes()
            assert hashlib.sha256(data).hexdigest() == record['sha256'], name
            if 'source' in record:
                dest = cls.root / record['source']
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
        for patch in [FIXTURES / '100-multi_radio.patch.fixture',
                      *sorted(PATCHES.glob('*.patch'))]:
            result = subprocess.run(['patch', '-p1', '--batch', '--fuzz=0',
                                     '--no-backup-if-mismatch', '-i', str(patch)],
                                    cwd=cls.root, text=True, capture_output=True)
            assert result.returncode == 0, result.stdout + result.stderr
        cls.source = (cls.root / 'iwinfo_nl80211.c').read_text()

    def test_existing_interfaces_are_selected_by_requested_radio(self):
        # The same phy must not make radio2 reuse the active radio0 netdev.
        body = function(self.source, 'nl80211_phy2ifname')
        self.assertIn('nl80211_radio_mask_from_uci(ifname, &radio_mask)', body)
        self.assertIn('nl80211_get_netdev_data(e->d_name, &data)', body)
        netdev = function(self.source, 'nl80211_get_netdev_data')
        self.assertNotIn('nl80211_phy2ifname', netdev)
        self.assertIn('nl80211_request(ifname, NL80211_CMD_GET_INTERFACE', netdev)
        self.assertIn('data.radio_mask != radio_mask', body)
        self.assertLess(body.index('data.radio_mask != radio_mask'),
                        body.index('strncpy(nif'))
        self.assertIn('continue;', body[body.index('data.radio_mask != radio_mask'):])

    def test_radio_mask_is_retained_without_collapsing_multilink_masks(self):
        body = function(self.source, 'nl80211_get_mode_cb')
        self.assertIn('data->radio_mask = mask;', body)
        self.assertIn('data->radio_mask = 0;', function(self.source, 'nl80211_get_netdev_data'))
        self.assertIn('uint32_t radio_mask;', self.source)

    def test_temporary_scan_interface_is_bound_and_creation_failure_is_visible(self):
        body = function(self.source, 'nl80211_ifadd')
        self.assertIn('nl80211_radio_mask_from_uci(ifname, &radio_mask)', body)
        self.assertRegex(body, r'if \(radio_mask\)\s+NLA_PUT_U32\(req->msg, NL80211_ATTR_VIF_RADIO_MASK, radio_mask\);')
        self.assertRegex(body, r'if \(nl80211_send\(req, NULL, NULL\)\)\s+return NULL;')
        self.assertLess(body.index('NL80211_ATTR_VIF_RADIO_MASK'), body.index('nl80211_send'))

    def test_txpower_list_uses_only_a_known_frequency(self):
        query = function(self.source, 'nl80211_get_txpwrlist')
        callback = function(self.source, 'nl80211_get_txpwrlist_cb')
        self.assertRegex(query,
                         r'if \(nl80211_get_frequency\(ifname, &txpwrlist.freq\) \|\| txpwrlist.freq <= 0\)\s+'
                         r'txpwrlist.freq = nl80211_disabled_freq\(ifname\);\s+if \(txpwrlist.freq <= 0\)\s+goto out;')
        helper = function(self.source, 'nl80211_disabled_freq')
        self.assertIn('strcmp(disabled, "1")', helper)
        for band in ('2g', '5g', '6g'):
            self.assertIn(f'strcmp(band, "{band}")', helper)
        self.assertNotIn('"txpower"', helper)
        self.assertIn('freqs[NL80211_FREQUENCY_ATTR_DISABLED]', callback)
        self.assertLess(query.index('nl80211_get_frequency('), query.index('nl80211_get_protocol_features('))
        self.assertNotIn('nl80211_get_channel(', query)
        self.assertIn('if (freq_cmp == txpwrlist->freq)', callback)
        self.assertNotIn('nl80211_freq2channel(', callback)
        self.assertRegex(query, r'out:\s+\*len = 0;\s+return -1;')

    def test_txpower_list_fits_uint16_mw_and_includes_ceiling_once(self):
        query = function(self.source, 'nl80211_get_txpwrlist')
        self.assertLess(int(10 ** 4.8), 2**16)
        self.assertGreater(int(10 ** 4.9), 2**16 - 1)
        self.assertIn('txpwrlist.dbm_max < 0 || txpwrlist.dbm_max > 48', query)
        self.assertIn('for (i = 0; i <= txpwrlist.dbm_max; i++)', query)
        self.assertEqual(query.count('iwinfo_dbm2mw('), 1)
        self.assertIn('*len = i * sizeof(entry);', query)

    def test_uci_radio_index_is_explicit_and_bounded(self):
        body = function(self.source, 'nl80211_radio_mask_from_uci')
        self.assertIn('uci_lookup_option(uci_ctx, s, "radio")', body)
        self.assertIn('strtoul(value, &end, 10)', body)
        self.assertIn('end != value && !*end && idx < 32', body)
        self.assertIn('1U << idx', body)
        self.assertIn('iwinfo_uci_free();', body)
        self.assertNotIn('atoi(', body)

    def test_invalid_explicit_radio_does_not_fall_back_to_any_radio(self):
        body = function(self.source, 'nl80211_radio_mask_from_uci')
        self.assertIn('opt->type != UCI_TYPE_STRING', body)
        self.assertIn("*value < '0' || *value > '9'", body)
        self.assertIn('ret = -1;', body)
        self.assertIn('return ret;', body)
        for name in ('nl80211_phy2ifname', 'nl80211_ifadd'):
            with self.subTest(name=name):
                self.assertRegex(function(self.source, name),
                    r'if \(nl80211_radio_mask_from_uci\(ifname, &radio_mask\)\)\s+return NULL;')

    def test_scan_resolves_custom_uci_names_but_not_netdevs_or_raw_phys(self):
        # LuCI passes the section name unchanged, e.g. "upstairs". Match
        # nl80211_msg() precedence, including a real netdev named radio0.
        scan = function(self.source, 'nl80211_get_scanlist')
        dispatch = scan[:scan.index('nl80211_phy2ifname(ifname)')]
        self.assertNotIn('"radio"', dispatch)
        self.assertIn('if (!nl80211_is_ifname(ifname) && nl80211_phy_idx_from_phy(ifname) < 0 && '
                      'nl80211_phy_idx_from_uci(ifname) >= 0)', ' '.join(dispatch.split()))
        self.assertIn('return nl80211_get_scanlist(res, buf, len);', scan)
        self.assertLess(scan.index('nl80211_ifadd(ifname)'), scan.index('nl80211_get_scanlist_wpactl('))
        self.assertLess(scan.index('nl80211_get_scanlist_wpactl('), scan.index('nl80211_get_netdev_data('))

    def test_disabled_radio_preserves_native_temporary_scan_and_cleanup(self):
        body = function(self.source, 'nl80211_get_scanlist')
        self.assertIn('else if ((res = nl80211_ifadd(ifname)) != NULL)', body)
        self.assertRegex(body, r'rv = nl80211_get_scanlist\(res, buf, len\);\s+nl80211_ifdel\(res\);\s+return rv;')
        self.assertNotIn('disabled', body)
        self.assertNotIn('iwinfo_ifdown(ifname)', body[:body.index('/* WPA supplicant */')])

    def test_filter_before_consuming_scan_slots(self):
        mode = function(self.source, 'nl80211_get_mode_cb')
        self.assertIn('mask && !(mask & (mask - 1))', mode)
        self.assertIn('NL80211_ATTR_WIPHY_FREQ', mode)
        cb = function(self.source, 'nl80211_get_scanlist_cb')
        self.assertLess(cb.index('sl->band &&'), cb.index('memset(sl->e'))
        self.assertIn('!= sl->band', cb)
        self.assertIn('.band = band,', function(self.source, 'nl80211_get_scanlist_nl'))
        scan = function(self.source, 'nl80211_get_scanlist')
        self.assertIn('!nl80211_is_ifname(ifname)', scan)
        self.assertIn('nl80211_get_scanlist_nl(ifname, buf, len, data.band)', scan)

    def test_interleaved_scan_events(self):
        code = ' '.join(self.source.split())
        # Replay the callback's gates as a source contract (not native C).
        stop = 'cv->recv = gnlh->cmd; return NL_STOP;'
        self.assertIn(stop, code)
        before = code.split(stop)[0]
        local = 'if (rem || ifindex != cv->ifindex) return NL_SKIP;' in before
        start = 'if (gnlh->cmd == NL80211_CMD_TRIGGER_SCAN) cv->started = true;'
        gate = ('if (!cv->started || (gnlh->cmd != NL80211_CMD_NEW_SCAN_RESULTS && '
                'gnlh->cmd != NL80211_CMD_SCAN_ABORTED)) return NL_SKIP;')

        def first(events):
            started = False
            for index, cmd in events:
                if local and index != 7:
                    continue
                if cmd == 'start':
                    started = start in before
                elif started or gate not in before:
                    return cmd

        for result, opposite in [('done', 'abort'), ('abort', 'done')]:
            with self.subTest(result=result):
                self.assertEqual(first([(7, 'start'), (8, opposite), (7, result), (7, opposite)]), result)
                self.assertIsNone(first([(7, 'start'), (None, result), (8, result)]))
                self.assertEqual(first([(8, 'start'), (7, opposite), (7, 'start'), (7, result)]), result)
        self.assertIn('if (rem || ifindex != cv->ifindex) return NL_SKIP; ' + start + ' ' + gate + ' ' + stop, code)
        self.assertIn('!genlmsg_valid_hdr(hdr, 0)', code)
        self.assertIn('if (ifindex || attr->nla_type != NL80211_ATTR_IFINDEX || '
                      'nla_len(attr) != sizeof(uint32_t)) return NL_SKIP; ifindex = nla_get_u32(attr);', code)

    def test_only_completed_scans_can_dump_cached_results(self):
        code = ' '.join(self.source.split())
        self.assertIn('nl_socket_add_membership(events, cv.id)', code)
        self.assertIn('nl_socket_set_nonblocking(events)', code)
        self.assertIn('nl_socket_modify_cb(events, NL_CB_VALID, NL_CB_CUSTOM, nl80211_wait_cb, &cv)', code)
        self.assertIn('nla_put_u32(req->msg, NL80211_ATTR_IFINDEX, ifindex)', code)
        self.assertIn('if (!ifindex) goto out;', code)
        self.assertIn('nl80211_subscribe(events, "nl80211", "scan") || '
                      'nl80211_scan_request(ifindex, NL80211_CMD_TRIGGER_SCAN, 0, NULL, NULL) || '
                      'nl80211_wait(events, ifindex) != NL80211_CMD_NEW_SCAN_RESULTS) goto out; '
                      'if (nl80211_scan_request(ifindex, NL80211_CMD_GET_SCAN, NLM_F_DUMP,', code)
        self.assertIn('struct nl80211_scan_event cv = { .ifindex = ifindex };', code)
        self.assertIn('deadline = now + 20000;', code)
        self.assertIn('clock_gettime(CLOCK_MONOTONIC,', code)
        self.assertIn('now >= deadline', code)
        self.assertIn('poll(&pfd, 1, deadline - now)', code)
        self.assertIn('nl_recvmsgs_default(events) < 0', code)
        self.assertIn('nl_socket_free(events);', code)
        # The pinned, fully patched source includes the original failure epilogue.
        self.assertIn('*len = 0; return -1;', ' '.join(function(self.source, 'nl80211_get_scanlist_nl').split()))

    def test_running_ap_scan_never_changes_interface_state(self):
        scan = function(self.source, 'nl80211_get_scanlist')
        ap = scan.split('if (data.mode == IWINFO_OPMODE_MASTER)', 1)[-1].split('else if (data.mode', 1)[0]
        self.assertIn('IFF_UP', ap)
        self.assertIn('return nl80211_get_scanlist_nl(ifname, buf, len, data.band);', ap)
        self.assertNotIn('iwinfo_ifup(', ap)
        self.assertNotIn('iwinfo_ifdown(ifname)', scan)
        self.assertNotIn('nl80211_hostapd_hup', scan)
        self.assertIn('iwinfo_ifdown(res)', scan)

    def test_pinned_immortalwrt_recipe_uses_verified_iwinfo_source(self):
        manifest = json.loads((FIXTURES / 'manifest.json').read_text())
        self.assertRegex(manifest['revisions']['immortalwrt'], r'^[0-9a-f]{40}$')
        recipe = (FIXTURES / 'Makefile.fixture').read_text()
        self.assertIn('PKG_SOURCE_VERSION:=' + manifest['revisions']['iwinfo'], recipe)
        self.assertEqual(list(self.root.rglob('*.orig')), [])
        self.assertTrue(PATCH.is_file(), 'radio scan fix must be shipped')


@unittest.skipUnless(os.environ.get('TXPOWER_SOURCE') and shutil.which('ucode'),
                     'set TXPOWER_SOURCE to pristine core and provide native ucode')
class WifiScriptsScan(unittest.TestCase):
    def test_only_indexed_single_radio_interfaces_filter_the_shared_dump(self):
        # Substitute the module's imports and connections, not update() or scan().
        mocks = """
let status = {};
let ubus = { call: () => status };
let libubus = { STATUS_TIMEOUT: 7 };
let bss_ubus = { call: () => null, error: () => 0 };
let wifi_devices = {}, countries = {}, wlan_data = {};
let stat = () => null, readfile = () => '';
let nl80211 = {
    const: { NL80211_CMD_GET_WIPHY: 0, NL80211_CMD_GET_INTERFACE: 1, NL80211_CMD_GET_SCAN: 2,
             NL80211_CMD_NEW_SCAN_RESULTS: 3, NL80211_CMD_SCAN_ABORTED: 4 },
    error: () => null,
    waitfor: (cmds, timeout) => timeout ? { cmd: 3, msg: { dev: 'ap0' } } : null,
    request: (cmd) => {
        if (cmd === 0) return [{ wiphy: 0, wiphy_bands: [] }];
        if (cmd === 1) return [{ ifname: 'ap0', iftype: 3, wiphy: 0 }];
        if (cmd == 2) return map([2484, 5180, 5935], (frequency) => ({ bss: {
            frequency, bssid: 'aa:bb:cc:dd:ee:ff', signal_mbm: -6000, information_elements: []
        } }));
        return [];
    }
};
"""
        harness = """
function bands(configs) {
    status = {};
    for (let i, config in configs)
        status['radio' + i] = { config, interfaces: [{ ifname: 'ap0', config: {} }] };
    update();
    return map(scan('ap0'), (cell) => cell.band);
}
printf('%J', map(json(ARGV[0]), bands));
"""
        all_bands = ['2.4', '5', '6']
        cases = [([{'band': '5g'}], all_bands),
                 *[([{'band': '5g', 'radio': idx}], all_bands) for idx in (None, -1, '-1')],
                 ([{'band': '2g', 'radio': 0}], ['2.4']),
                 ([{'band': '5g', 'radio': '0'}], ['5']),
                 ([{'band': '6g', 'radio': 2}], ['6']),
                 ([{'band': '2g', 'radio': 0}, {'band': '6g', 'radio': 2}], all_bands)]
        with tempfile.TemporaryDirectory() as tmp:
            package = Path('package/network/config/wifi-scripts')
            module = package / 'files-ucode/usr/share/ucode/iwinfo.uc'
            for path in (package / 'Makefile', module):
                (tmp / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(Path(os.environ['TXPOWER_SOURCE']) / path, tmp / path)
            subprocess.run(['patch', '-p1', '--batch', '--forward', '--fuzz=0', '-i',
                            ROOT / 'patches/922-wifi-iwinfo-band.patch'], cwd=tmp, check=True)
            source = (tmp / module).read_text()
            body = source[source.index('export let phys;'):].replace('export ', '')
            result = subprocess.run(['ucode', '-e', mocks + body + harness,
                                     json.dumps([configs for configs, _ in cases])],
                                    cwd=tmp, capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        actual = json.loads(result.stdout)
        self.assertEqual(len(actual), len(cases))
        for (configs, expected), bands in zip(cases, actual):
            with self.subTest(configs=configs):
                self.assertEqual(bands, expected)


if __name__ == '__main__':
    unittest.main(verbosity=2)
