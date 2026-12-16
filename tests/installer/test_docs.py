"""ImmortalWrt first-flash guide; no network or device writes."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]
RELEASES = 'https://github.com/yahuisme/w1700k-immortalwrt/releases?q=W1700K-ImmortalWrt-'
GUIDE = 'w1700k-first-flash.md'


class InstallerDocsTest(unittest.TestCase):
    def test_immortalwrt_has_a_complete_guide(self):
        readme = (ROOT / 'README.md').read_text()
        installer_readme = (ROOT / 'installer/README.md').read_text()
        self.assertTrue((ROOT / GUIDE).is_file(), GUIDE)
        text = (ROOT / GUIDE).read_text()
        self.assertIn(f']({GUIDE})', readme)
        self.assertIn(f'](../{GUIDE})', installer_readme)
        routing, reinstall = installer_readme.split('\n\n')[1:3]
        self.assertIn(f'](../{GUIDE}#升级与迁移)', routing)
        self.assertIn('## 升级与迁移\n', text)
        for requirement in ('修正版 Chainloader', 'gemtek,w1700k-ubi', '2.0', '无需完整重装'):
            self.assertIn(requirement, routing)
        self.assertIn('布局旧／不明', reinstall)
        self.assertIn('完整重装会清除原有系统与配置', reinstall)
        self.assertIn('[PuTTY 中文版](https://github.com/larryli/putty)', text)
        self.assertIn('[Tftpd64 官方下载](https://github.com/PJO2/tftpd64/releases/)', text)
        self.assertIn('# W1700K ImmortalWrt', text)
        self.assertIn(RELEASES, readme)
        self.assertIn(RELEASES, text)
        self.assertIn('[返回项目首页](README.md)', text)
        self.assertEqual(re.findall(r'^## ([1-4])\. ', text, re.M), ['1', '2', '3', '4'])
        self.assertNotIn('tclinux.bin', text)
        for suffix in ('chainload-uboot', 'initramfs-installer', 'squashfs-sysupgrade'):
            self.assertIn(f'immortalwrt-airoha-an7581-gemtek_w1700k-ubi-{suffix}.itb', text)
        self.assertNotIn('openwrt-airoha-an7581-', text)
        for value in ('192.168.8.1', '`root`', '初始密码：留空', '不接 VCC',
                      '必须使用 3.3V TTL', '0x100000', '下载失败时不要擦写',
                      'Boot installer via TFTP.', '同一次发布',
                      'flash erase 0x600000 0x100000',
                      'flash write 0x600000 0x100000 0x89000000'):
            self.assertIn(value, text)
        self.assertTrue(text.endswith('\n'))
        self.assertNotIn('/releases/latest', text)
        self.assertNotIn('w1700k-ubi2-installer', text)
        self.assertNotRegex(text, r'(?:0\. Exit|\d+\. Boot installer via TFTP)')
        self.assertIn('# W1700K ImmortalWrt 首次刷机 / 完整重装（含救砖）\n', text)
        self.assertIn('在原厂 U-Boot 中刷入 Chainloader，再启动 Installer 安装系统', text)
        self.assertIn('无法进入原厂 U-Boot 时，本教程不适用', text)
        self.assertIn('会清除原有系统与配置', text)
        self.assertIn('UBI2 兼容版本为 2.0', text)
        preparation = text.split('## 1. 准备', 1)[1].split('## 2.', 1)[0]
        self.assertIn('](installer/README.md#硬件要求)', preparation)
        self.assertNotRegex(preparation, r'\b(?:128|256) KiB\b|NAND 芯片的数据手册')
        self.assertNotRegex(text, r'跳过|只执行|只需第二个|mtd list')
        downloads, originals = preparation.split('<details>', 1)
        self.assertIn(r'`C:\tftp`，只放这两个文件', downloads)
        self.assertIn('同一次发布', downloads)
        for name in ('chainload-uboot.itb', 'initramfs-installer.itb'):
            self.assertIn(f'`…-{name}` | `{name}`', downloads)
            self.assertIn(f'immortalwrt-airoha-an7581-gemtek_w1700k-ubi-{name}', originals)
        flash, installer = text.split('### 写入 Chainloader', 1)[1].split('### 启动 Installer', 1)
        intro, download, transfer, prepare, checks = re.split(r'```text\n(.*?)\n```', flash, flags=re.S)
        self.assertIn('不能在替换版 U-Boot 中执行', intro)
        self.assertIn('`ECNT>`', intro)
        # The stock TFTP window is short. Nothing may queue behind the transfer.
        self.assertEqual(download.splitlines(), [
            'setenv serverip 192.168.1.10',
            'setenv ipaddr 192.168.1.1',
            'tftpboot 0x89000000 chainload-uboot.itb',
        ])
        for value in ('`chainload-uboot.itb`', '`0x89000000`', '`0x100000`', '字节数', '下载失败时不要擦写'):
            self.assertIn(value, transfer)
        self.assertIn('可尝试整段粘贴下面五行', transfer)
        self.assertEqual(prepare.splitlines(), [
            r'setenv one flash read 0x600000 0x100000 \$loadaddr',
            'setenv two "; bootm"',
            'setenv bootcmd "$one$two"',
            'printenv bootcmd',
            'cmp.b 0x89000000 0x89000000 1',
        ])
        self.assertNotRegex(flash, r'备份|bootcmd_orig|保存到电脑|&&|if flash')
        before_write, write = checks.split('\n1. ', 1)
        self.assertIn('改为逐行输入', before_write)
        for value in ('`bootcmd=flash read 0x600000 0x100000 $loadaddr; bootm`',
                      '`Total of 1 byte(s) were the same`', '不要擦写', '逐条执行', '不要整段粘贴',
                      '`initramfs-installer.itb`', '不要断电', '不要重启'):
            self.assertIn(value, before_write)
        self.assertNotIn('setenv installfile', flash)
        # Require separate operator checkpoints, including a full-length comparison before save.
        self.assertEqual(re.findall(r'`([^`\n]+)`', write), [
            'flash erase 0x600000 0x100000',
            'flash write 0x600000 0x100000 0x89000000',
            'flash read 0x600000 0x100000 0x81800000',
            'cmp.b 0x89000000 0x81800000 0x100000',
            'Total of 1048576 byte(s) were the same',
            'saveenv',
            'reset',
        ])
        self.assertIn('不要保存、不要重启', write.split('`saveenv`')[0])
        self.assertIn('确认保存成功', write.split('`saveenv`')[1].split('`reset`')[0])
        self.assertIn('尚未擦写', text.split('**TFTP 失败**', 1)[1])
        installer = installer.split('## 4.', 1)[0]
        before, after = installer.split('`Boot installer via TFTP.`', 1)
        self.assertIn('不要中断原厂倒计时', before)
        self.assertIn('约 3 秒', before)
        self.assertNotRegex(installer, r'```|`Exit`|U-Boot>|setenv|boot_installer|saveenv')
        checks = after.split('`yes` 并按 Enter', 1)[0]
        for value in ('`initramfs-installer.itb`', '字节数', '不要确认安装', '清空整个 UBI'):
            self.assertIn(value, checks)
        self.assertIn('Initialize/reinstall UBI2 on mtd2 and erase its contents? (yes/no)', after)
        self.assertIn('[installer] Install complete. Rebooting...', after)
        for value in ('`yes` 并按 Enter', 'DHCP 获得的 IPv4 默认网关', 'TTL 串口启动日志'):
            self.assertIn(value, text)
        self.assertIn('## 硬件要求\n', installer_readme)
        self.assertIn('擦除块为 128 KiB、页大小为 2 KiB', installer_readme)
        self.assertIn('规格不符或不明时，不要写入 Chainloader', installer_readme)
        retired_guide = 'w1700k-openwrt-first-flash.md'
        self.assertFalse((ROOT / retired_guide).exists())
        self.assertNotIn(retired_guide, readme + installer_readme)
        self.assertNotIn('releases?q=W1700K-OpenWrt-', text + readme)
        self.assertIn('`chainload-uboot.itb` | 在原厂 U-Boot 中首次刷入或重刷 Chainloader |', readme)
        self.assertNotRegex(readme, r'(?m)^## (?:首次刷机|日常升级|升级与迁移)')

    def test_rescue_is_not_a_reinstall(self):
        guide = (ROOT / GUIDE).read_text()
        rescue = guide.split('## 按键救援\n')[1].split('\n## ')[0]
        for value in ('不要按住 Reset 通电', 'w1700k-rescue', 'http://192.168.1.1',
                      'squashfs-sysupgrade.itb', '不保留配置', '普通升级不会更新', 'provisioning'):
            self.assertIn(value, rescue)
        self.assertNotIn('flash erase', rescue)

    def test_from_openwrt_route_depends_on_layout_not_distribution(self):
        readme = (ROOT / 'README.md').read_text()
        guide = (ROOT / GUIDE).read_text()
        routing, _, _ = guide.partition('## 1. 准备\n')
        upgrade = guide.split('## 升级与迁移\n', 1)[1].split('\n## ', 1)[0]
        self.assertIn('旧分区布局或布局不明', routing)
        for anchor in ('1-准备', '升级与迁移', '按键救援'):
            self.assertIn(f'](#{anchor})', routing)
        self.assertIn(f']({GUIDE}#升级与迁移)', readme)
        for value in ('修正版 Chainloader', '`gemtek,w1700k-ubi`', 'UBI2 兼容版本为 2.0',
                      '旧布局或布局不明', '从 OpenWrt 迁移时不保留配置，也不要整包恢复旧配置',
                      '`sysupgrade -T -n <镜像路径>`', '仅校验，不刷写', '校验失败时不要强制刷写'):
            self.assertIn(value, upgrade)
        self.assertNotIn('不要使用 sysupgrade', guide)


if __name__ == '__main__':
    unittest.main()
