#!/bin/bash

set -euo pipefail

echo "=============================================="
echo "Running custom commands"

# Keep the official ImmortalWrt version templates and machine version fields.

# -------------------------------------------------
# Keep native reset/upgrade reconnect defaults aligned with 99-w1700k-defaults.
FLASH_JS="feeds/luci/modules/luci-mod-system/htdocs/luci-static/resources/view/system/flash.js"
if [ ! -f "$FLASH_JS" ]; then
    echo "ERROR: LuCI flash.js not found" >&2
    exit 1
fi
count_literal() {
    awk -v needle="$1" '
        {
            line = $0
            while ((pos = index(line, needle)) != 0) {
                count++
                line = substr(line, pos + length(needle))
            }
        }
        END { print count + 0 }
    ' "$2"
}
FLASH_OLD=$(count_literal "'192.168.1.1'" "$FLASH_JS")
FLASH_NEW=$(count_literal "'192.168.8.1'" "$FLASH_JS")
if [ "$FLASH_OLD:$FLASH_NEW" != "3:0" ] && [ "$FLASH_OLD:$FLASH_NEW" != "0:3" ]; then
    echo "ERROR: LuCI reconnect defaults changed; review flash.js" >&2
    exit 1
fi
sed -i "s/'192\.168\.1\.1'/'192.168.8.1'/g" "$FLASH_JS"
[ "$(count_literal "'192.168.8.1'" "$FLASH_JS")" -eq 3 ] || exit 1

# -------------------------------------------------
# Import the custom apps and their backends from one packages revision.
PKG_REPO=$(mktemp -d)
trap 'rm -rf "$PKG_REPO"' EXIT

if ! git clone --depth=1 https://github.com/yahuisme/packages.git --branch main "$PKG_REPO"; then
    echo "ERROR: Failed to clone user packages repo!"
    exit 1
fi
PKG_SHA=$(git -C "$PKG_REPO" rev-parse HEAD)
PKG_URL=$(git -C "$PKG_REPO" remote get-url origin)
printf 'yahuisme/packages\t%s\t%s\n' "$PKG_URL" "$PKG_SHA" > .custom-revisions.tsv
echo "yahuisme/packages: $PKG_SHA"
recipes=(luci-app-wifi7 luci-app-airoha-npu luci-app-airoha-flowsense luci-app-airoha-fancontrol
         luci-app-easymesh prplmesh-easymesh luci-app-homeproxy sing-box-tiny)
for name in "${recipes[@]}"; do
    test -s "$PKG_REPO/$name/Makefile" || { echo "ERROR: missing $name/Makefile" >&2; exit 1; }
done
# Keep only the custom recipes and the tiny provider during the metadata rescan.
if [[ -e package/sing-box || -L package/sing-box ]]; then
    echo "ERROR: unexpected package/sing-box recipe" >&2
    exit 1
fi
if [ -d package/feeds ]; then
    for name in sing-box "${recipes[@]}"; do
        find package/feeds -type l -name "$name" -delete
    done
fi
for name in "${recipes[@]}"; do
    rm -rf -- "package/$name"
    cp -a -- "$PKG_REPO/$name" "package/$name"
done

# Required patches are versioned with the firmware workflow.
PATCH_DIR="$DK_USER/w1700k-patches"
overlay_targets=()
for file in \
    patches/002-w1700k-cpufreq-resources.patch \
    patches/003-airoha-fan-init.patch \
    patches/004-gemtek-disable-rtd2.patch \
    patches/005-eip93-cbc-dependency.patch \
    patches/006-w1700k-native-fit-check.patch \
    patches/007-w1700k-fit-release-retry.patch \
    patches/008-w1700k-recovery-volume-guard.patch \
    patches/009-curl-variant-deps.patch \
    patches/010-airoha-npu-tx-bufid.patch \
    patches/920-wifi-non-mlo-ap-txpower.patch \
    patches/921-wifi-fractional-txpower.patch \
    patches/922-wifi-iwinfo-band.patch \
    patches/610-w1700k-power-30.patch \
    patches/998-single-wiphy.patch \
    patches/999-luci-txpower.patch \
    tree/target/linux/airoha/patches-6.18/624-net-pcs-airoha-fix-rx-calibration.patch \
    tree/target/linux/airoha/patches-6.18/625-net-pcs-airoha-fix-USXGMII-rate-adaptation-on-speed.patch \
    tree/target/linux/airoha/patches-6.18/626-net-pcs-airoha-gate-in-band-USXGMII-on-completed-AN.patch \
    tree/target/linux/airoha/patches-6.18/627-net-pcs-airoha-relink-completed-live-USXGMII-speed-changes.patch \
    tree/target/linux/airoha/patches-6.18/628-net-pcs-airoha-AN7581-avoid-resetting-TXPCS-on-link-up.patch \
    tree/target/linux/airoha/patches-6.18/745-net-pcs-airoha-extend-manual-rx-calib-to-E2-silicon.patch \
    tree/target/linux/airoha/patches-6.18/746-net-dsa-mt7530-pre-deassert-phy-reset-gpios-before-mdio-scan.patch \
    tree/target/linux/airoha/patches-6.18/925-net-airoha-npu-fix-mailbox-notification-ordering.patch \
    tree/target/linux/airoha/patches-6.18/926-net-airoha-npu-mask-wlan-rx-irq.patch \
    tree/target/linux/airoha/patches-6.18/927-net-airoha-release-consumer-links.patch \
    tree/target/linux/airoha/patches-6.18/940-pmdomain-airoha-cpu-pll-fallback.patch \
    tree/target/linux/airoha/patches-6.18/941-mtd-ubi-report-bad-peb-reserve-deficit.patch \
    tree/package/kernel/mac80211/patches/subsys/999-dfs-cac-10s.patch \
    tree/package/kernel/mt76/patches/910-mt76-mt7996-disable-unneeded-puncturing.patch \
    tree/package/kernel/mt76/patches/911-mt76-mt7996-refresh-power-limits-on-txpower-changes.patch \
    tree/package/kernel/mt76/patches/913-mt76-mt7996-clean-up-truncated-txfree.patch \
    tree/package/kernel/mt76/patches/914-mt76-mt7996-free-rro-drop-buffers.patch \
    tree/package/network/utils/iwinfo/patches/998-fix-multi-radio-scan.patch \
    tree/package/network/utils/iwinfo/patches/999-fix-txpower-list.patch \
    tree/package/system/procd/patches/001-watchdog-reconcile-timeout.patch \
    tree/package/system/rpcd/patches/100-iwinfo-scan.patch \
    tree/package/system/uci/patches/100-check-commit-writes.patch; do
    [ -s "$PATCH_DIR/$file" ] || { echo "ERROR: Required patch missing or empty: $file" >&2; exit 1; }
    if [[ $file == tree/* ]]; then overlay_targets+=("${file#tree/}"); fi
done
# The remaining deltas and the formerly backported 915–919 fixes are
# reviewed together on this source and its native predecessor. Do not
# override the recipe or accept a source that lacks those native fixes.
MT76_RECIPE=package/kernel/mt76
if [ -e "$MT76_RECIPE/patches/series" ] || [ -L "$MT76_RECIPE/patches/series" ]; then
    echo 'ERROR: unreviewed mt76 patch series; review backport order' >&2
    exit 1
fi
MT76_VERSION=$(grep -E '^PKG_(SOURCE_VERSION|MIRROR_HASH):=' "$MT76_RECIPE/Makefile") || exit 1
if [ "$MT76_VERSION" != 'PKG_SOURCE_VERSION:=8ff5a5a13ace9dc7156bd53644243b30d9ef7df9
PKG_MIRROR_HASH:=0d3830403a1e03c10671eedf0cce4ad17f71132f69377de5bc839f2c2fea5e21' ]; then
    echo 'ERROR: unreviewed mt76 source; review backport absorption' >&2
    exit 1
fi
for target in "$MT76_RECIPE/patches"/91[0134]-*; do
    if [ -e "$target" ] || [ -L "$target" ]; then
        echo "ERROR: conflicting mt76 backport: ${target##*/}" >&2
        exit 1
    fi
done
MT76_NATIVE=100-wifi-mt76-mt7996-Use-tx_power-from-default-fw-if-EEP.patch
if ! (
    cd "$MT76_RECIPE/patches" || exit 1
    native=(*)
    [[ ${#native[@]} -eq 1 && ${native[0]} == "$MT76_NATIVE" && -f "$MT76_NATIVE" && ! -L "$MT76_NATIVE" ]] &&
        [[ $(sha256sum -- "$MT76_NATIVE") == "c8aba1f8bd5f76c1e3a7f06d0eb60bab28592cc76fda7c516df64de6111fe4b2  $MT76_NATIVE" ]]
); then
    echo 'ERROR: unreviewed mt76 native patches; review backport order' >&2
    exit 1
fi
AIROHA_PATCH_DIR=target/linux/airoha/patches-6.18
for target in "$AIROHA_PATCH_DIR"/62[4-8]-net-pcs-airoha-*; do
    if [ -e "$target" ] || [ -L "$target" ]; then
        echo "ERROR: conflicting Airoha PCS backport: $target" >&2
        exit 1
    fi
done
NPU_MAILBOX="$AIROHA_PATCH_DIR/924-net-airoha-npu-use-coherent-mailbox-dma.patch"
NPU_MAILBOX_SHA=$(sha256sum "$NPU_MAILBOX") || exit 1
if [ "$NPU_MAILBOX_SHA" != "8b0d5139616b22c03f43ab4c336cce7747859383dc0fab0ac8208b623385eb8b  $NPU_MAILBOX" ]; then
    echo 'ERROR: unreviewed Airoha NPU mailbox predecessor; review backport absorption' >&2
    exit 1
fi
for target in "$AIROHA_PATCH_DIR"/92[5-7]-*; do
    if [ -e "$target" ] || [ -L "$target" ]; then
        echo "ERROR: conflicting Airoha NPU backport: $target" >&2
        exit 1
    fi
done
# Require the native clock series with initialized reset values and PCIe polarity.
check_native_reset() (
    set -o pipefail
    export LC_ALL=C
    shopt -s nullglob
    cd "$AIROHA_PATCH_DIR" || return 1
    [[ ! -e series && ! -L series ]] || return 1
    # patch-kernel.sh reads non-directory entries regardless of suffix.
    local -a clock=()
    local file
    for file in 25[3-9]-* 600-08-* 612-0[34]-* 600-0[1-57]-* 600-09-* 600-1[0-2]-* \
                609-0[12]-* 610-0[1-3]-* 913-clk-en7523-reset-PCIE-HB-on-init*; do
        [[ ! -L "$file" ]] || return 1
        [[ -d "$file" ]] && continue
        case "$file" in
            # This SPI-only patch reuses a legacy clock slot.
            610-01-spi-airoha-rename-the-upper-DMA-address-register.patch)
                [[ -f "$file" && $(sha256sum -- "$file") == "8d4904f2c142ee940df9457e5789bb89adac0379d0d663bb976542c04f15bcc9  $file" ]] || return 1 ;;
            25[3-9]-*|600-08-*|612-0[34]-*) [[ -f "$file" ]] || return 1; clock+=("$file") ;;
            *) return 1 ;;
        esac
    done
    [[ ${#clock[@]} -eq 21 ]] || return 1
    local digest
    digest=$(sha256sum -- "${clock[@]}" | sha256sum) || return 1
    [[ "$digest" == '2123dbde6a3657e6078c04400188d6876d108959c9337b92d36c0a596824943b  -' ]]
)
if ! check_native_reset; then
    echo 'ERROR: unreviewed Airoha reset source; review native fix absorption' >&2
    exit 1
fi
EIP93_BLOCK=$(sed -n '/^define KernelPackage\/crypto-hw-eip93$/,/^endef$/p' package/kernel/linux/modules/crypto.mk) || exit 1
EIP93_SHA=$(printf '%s\n' "$EIP93_BLOCK" | sha256sum) || exit 1
if [ "$EIP93_SHA" != '7e9de5195ddd98c8112f82ce4f8c18d697e503adf951b33de9cb747a8e02b173  -' ]; then
    echo 'ERROR: unreviewed EIP93 package; review CBC dependency absorption' >&2
    exit 1
fi
# FullCone has its own reviewed replacement; all other copied patches are additions.
for target in "${overlay_targets[@]}" \
    feeds/luci/modules/luci-mod-status/patches/998-single-wiphy.patch \
    feeds/luci/modules/luci-mod-network/patches/999-luci-txpower.patch \
    package/firmware/wireless-regdb/patches/610-w1700k-power-30.patch; do
    if [[ -e $target || -L $target ]]; then
        echo "ERROR: conflicting native patch: $target" >&2
        exit 1
    fi
done
apply_patch() {
    local name=$1
    shift
    patch -p1 --fuzz=0 --batch --forward --no-backup-if-mismatch "$@" < "$PATCH_DIR/patches/$name"
}
# Check all four native changes before writing any of them.
native_patches=(
    006-w1700k-native-fit-check.patch
    007-w1700k-fit-release-retry.patch
    008-w1700k-recovery-volume-guard.patch
    005-eip93-cbc-dependency.patch
)
for file in "${native_patches[@]}"; do apply_patch "$file" --dry-run; done
for file in "${native_patches[@]}"; do apply_patch "$file"; done
# Preserve buildroot ownership when copying the patch overlay.
cp -a --no-preserve=ownership "$PATCH_DIR/tree/." .
apply_patch 002-w1700k-cpufreq-resources.patch
apply_patch 003-airoha-fan-init.patch
apply_patch 004-gemtek-disable-rtd2.patch
apply_patch 009-curl-variant-deps.patch
apply_patch 010-airoha-npu-tx-bufid.patch
# wifi-scripts installs directly from source; its Build/Prepare is empty.
apply_patch 921-wifi-fractional-txpower.patch
apply_patch 920-wifi-non-mlo-ap-txpower.patch
apply_patch 922-wifi-iwinfo-band.patch

mkdir -p feeds/luci/modules/luci-mod-status/patches
cp -f "$PATCH_DIR/patches/998-single-wiphy.patch" \
    feeds/luci/modules/luci-mod-status/patches/998-single-wiphy.patch
mkdir -p feeds/luci/modules/luci-mod-network/patches
cp -f "$PATCH_DIR/patches/999-luci-txpower.patch" \
    feeds/luci/modules/luci-mod-network/patches/999-luci-txpower.patch

# Status LED colors: upgrade green, running white; keep native boot/failsafe.
DTS=target/linux/airoha/dts/an7581-w1700k-ubi.dts
LED_SOURCE=$DTS
if grep -Fxq '#include "an7581-gemtek-common.dtsi"' "$DTS"; then
    LED_SOURCE=${DTS%/*}/an7581-gemtek-common.dtsi
fi
[ -f "$LED_SOURCE" ] || { echo "ERROR: LED alias source missing: $LED_SOURCE" >&2; exit 1; }
for alias in 'boot red red' 'failsafe blue blue' 'upgrade blue green' 'running green white'; do
    read -r state native preset <<< "$alias"
    property="^[[:space:]]*led-${state}[[:space:]]*="
    colors=$native
    [ "$LED_SOURCE" != "$DTS" ] || colors="$native|$preset"
    if [ "$(grep -Ec "$property" "$LED_SOURCE")" -ne 1 ] ||
       ! grep -Eq "${property}[[:space:]]*&led_status_($colors);[[:space:]]*$" "$LED_SOURCE"; then
        echo "ERROR: LED alias mismatch: $state" >&2
        exit 1
    fi
done
if [ "$LED_SOURCE" = "$DTS" ]; then
    sed -Ei 's/^([[:space:]]*led-upgrade[[:space:]]*=[[:space:]]*&led_status_)blue;/\1green;/;
             s/^([[:space:]]*led-running[[:space:]]*=[[:space:]]*&led_status_)green;/\1white;/' "$DTS"
else
    # The common DTSI also serves other boards. Override only on W1700K.
    # Match property names regardless of line breaks or inline overrides.
    properties='led-(boot|failsafe|upgrade|running)'
    local_aliases=$(grep -Eow "$properties" "$DTS" || [ "$?" -eq 1 ])
    override=$'\n&{/aliases} {\n\tled-upgrade = &led_status_green;\n\tled-running = &led_status_white;\n};'
    if [ -z "$local_aliases" ]; then
        printf '%s\n' "$override" >> "$DTS"
    elif [ "$(tail -n 5 "$DTS")" != "$override" ] ||
         [ "$local_aliases" != "$(grep -Eow "$properties" <<< "$override")" ]; then
        echo 'ERROR: LED alias mismatch: W1700K override' >&2
        exit 1
    fi
fi
# End status LED colors

# -------------------------------------------------
# Preinstall the author's latest signed Aurora APKs, keys and update source.
# The helper uses this source tree; no Aurora templates are modified.
python3 /cache-scripts/external_packages.py prepare .

# The temperature & fan overview widget ships as 15_temperature.js inside
# luci-mod-status. Core modules translate via luci-base's "base" domain, so
# append its strings to the upstream base.po for the Chinese UI.
BASE_PO="feeds/luci/modules/luci-base/po/zh_Hans/base.po"
CUSTOM_PO="$DK_PROFILE/po/zh_Hans/base-custom.po"
for PO in "$BASE_PO" "$CUSTOM_PO"; do
    [ -f "$PO" ] || { echo "ERROR: Required Chinese dictionary missing: $PO" >&2; exit 1; }
done
# gettext is already a builder dependency. Parse both inputs, prefer project
# translations on duplicate msgids, then replace only a validated merged PO.
PO_WORK=$(mktemp -d)
MERGED_PO="$PO_WORK/merged.po"
# Reuse the exact upstream header metadata for the headerless project fragment.
msggrep --force-po --msgid -e '^$' "$BASE_PO" -o "$PO_WORK/custom.po"
printf '\n' >> "$PO_WORK/custom.po"
cat "$CUSTOM_PO" >> "$PO_WORK/custom.po"
if ! { msgfmt -o /dev/null "$BASE_PO" && msgfmt -o /dev/null "$PO_WORK/custom.po" &&
       msgcat --use-first --no-wrap "$PO_WORK/custom.po" "$BASE_PO" -o "$MERGED_PO" &&
       msgfmt -o /dev/null "$MERGED_PO"; }; then
    rm -rf "$PO_WORK"
    echo "ERROR: Chinese dictionary validation/merge failed" >&2
    exit 1
fi
chmod --reference="$BASE_PO" "$MERGED_PO"
mv "$MERGED_PO" "$BASE_PO"
rm -rf "$PO_WORK"

echo "Airoha LuCI configuration completed."

# Reindex imported packages at defconfig; never proceed with stale metadata.
rm -f tmp/info/.*packageinfo* tmp/.packageinfo


# -------------------------------------------------
# Keep native CN/US rules; 610 only changes the remaining US rules.
# -------------------------------------------------
REGDB_NATIVE=package/firmware/wireless-regdb/patches/600-custom-change-txpower-and-dfs.patch
if [ "$(sha256sum -- "$REGDB_NATIVE")" != "6745413d5a9b8929918a71fe9b02b7e45f55481ec103cf3ff2a7dc8954d87e40  $REGDB_NATIVE" ]; then
    echo 'ERROR: unreviewed native regdb patch; review the local US delta' >&2
    exit 1
fi
cp -f "$PATCH_DIR/patches/610-w1700k-power-30.patch" package/firmware/wireless-regdb/patches/
echo "regdb patch: 610-w1700k-power-30.patch"

# Refresh the ImmortalWrt FullCone patch for firewall4 3722eadc.
# Native context now applies; retain the guarded probe and restricted-zone fallback.
FW4_RECIPE=package/network/config/firewall4
FW4_TARGET="$FW4_RECIPE/patches/001-firewall4-add-support-for-fullcone-nat.patch"
FW4_PATCH="$DK_PROFILE/firewall4-fullcone.patch"
if [[ ! -f $FW4_PATCH || ! -s $FW4_PATCH || -L $FW4_PATCH ]]; then
    echo 'ERROR: missing, empty or linked FullCone refresh' >&2
    exit 1
fi
if [[ ! -f $FW4_TARGET || -L $FW4_TARGET ]] ||
   ! grep -Fxq 'PKG_SOURCE_VERSION:=3722eadc088c3ab81389596ca9796112b436583a' "$FW4_RECIPE/Makefile" ||
   ! grep -Fxq 'PKG_MIRROR_HASH:=a95c6cfe419c7d4e22bda5608aa6e46c67dadc9c7096879702d614cc498759d0' "$FW4_RECIPE/Makefile" ||
   [[ $(sha256sum "$FW4_TARGET") != "ce720c5a15bcbf200b8706307c268157a550144d33424acf3680cd092aeb0111  $FW4_TARGET" ]]; then
    echo 'ERROR: unreviewed firewall4 source; check FullCone refresh and upstream absorption' >&2
    exit 1
fi
cp -f "$FW4_PATCH" "$FW4_TARGET"
# End firewall4 patch refresh.

# Apply after ImmortalWrt's 999-airoha-add-gemtek-w1700k.patch.
UBOOT_DIR=package/boot/uboot-airoha/patches
for name in 999-w1700k-dram.patch 999-w1700k-recovery.patch; do
    if [[ ! -f $DK_PROFILE/$name || ! -s $DK_PROFILE/$name || -L $DK_PROFILE/$name ||
          -e $UBOOT_DIR/$name || -L $UBOOT_DIR/$name ]]; then
        echo "ERROR: missing or conflicting W1700K chainloader patch: $name" >&2
        exit 1
    fi
    install -Dm644 "$DK_PROFILE/$name" "$UBOOT_DIR/$name"
done

echo "Custom commands completed"
