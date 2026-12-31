# shellcheck shell=sh
# Recovery runs from the existing UBI layout. Never let nand.sh format it
# on an attach failure. Loaded after nand.sh, also in sysupgrade stage 2.
# shellcheck disable=SC3043 # BusyBox ash supports local variables.
RAMFS_COPY_BIN="$RAMFS_COPY_BIN cmp"

# The generic NAND dispatcher probes the file again in stage 2 and can
# select a whole-partition writer. Recovery only accepts the checked FIT.
nand_do_flash_file() {
	local bytes ubi fit status=0
	fit_check_image "$1" || return 1
	bytes="$(wc -c < "$1")" && [ "$bytes" -gt 0 ] || return 1
	# Require a matching prefix and a real mismatch at its last byte.
	printf '\320\015\376\355' | cmp -n 4 - "$1" || {
		echo 'Recovery: cmp -n FIT prefix check failed' >&2
		return 1
	}
	printf '\320\015\376\354' | cmp -n 4 - "$1" >/dev/null 2>&1 || status=$?
	[ "$status" -eq 1 ] || {
		echo 'Recovery: cmp -n FIT mismatch check failed' >&2
		return 1
	}
	nand_upgrade_fit "$1" cat || return 1
	if ! ubi="$(nand_find_ubi "$CI_UBIPART")" || [ -z "$ubi" ] ||
	   ! fit="$(nand_find_volume "$ubi" fit)" || [ -z "$fit" ] ||
	   ! cmp -n "$bytes" "$1" "/dev/$fit"; then
		echo 'Recovery: FIT readback failed' >&2
		return 1
	fi
}

# Native nand.sh otherwise restores any /tmp/sysupgrade.tgz it finds,
# even when this upgrade did not request a backup.
nand_do_restore_config() { return 0; }

nand_attach_ubi() {
	[ "$1" = ubi ] && nand_find_ubi "$1"
}

# Native lookup cannot distinguish a missing volume from a failed name read.
recovery_inventory() {
	local dir name count=0 fit='' root='' data='' provisioning=0
	for dir in "/sys/class/ubi/${1}_"*; do
		[ -d "$dir" ] || continue
		name="$(cat "$dir/name")" && [ -n "$name" ] || return 1
		count=$((count + 1))
		case "$name" in
			fit) fit="${dir##*/}" ;;
			"$CI_ROOTPART") root="${dir##*/}" ;;
			rootfs_data) data="${dir##*/}" ;;
			provisioning) provisioning=1 ;;
		esac
	done
	[ "$fit" = "$2" ] && [ "$root" = "$3" ] && [ "$data" = "$4" ] && echo "$count:$provisioning"
}

# Called by nand.sh for the exact volumes it is about to replace. UBI
# charges the rounded FIT size; UBIFS needs at least 17 LEBs for rootfs_data.
# Print the checked provisioning ID only if a new volume is needed.
recovery_check_space() {
	local ubi="$1" bytes="$2" data_max="$3" provision=0 max_volumes slot vol
	local dev="/sys/class/ubi/$1" inventory tool prov_id=''
	for tool in ubirmvol ubimkvol ubiupdatevol; do
		[ -x "$(command -v "$tool")" ] || {
			echo "Recovery: missing required tool: $tool" >&2
			return 1
		}
	done
	shift 3
	inventory="$(recovery_inventory "$ubi" "$@")" || {
		echo 'Recovery: cannot confirm UBI volume names' >&2
		return 1
	}
	max_volumes="$(cat "$dev/max_vol_count")" || return 1
	case "$max_volumes" in ''|0*|*[!0-9]*|????*) return 1;; esac
	if [ "${UPGRADE_OPT_ADD_PROVISIONING:-0}" -gt 0 ] && [ "${inventory#*:}" = 0 ]; then
		prov_id=$((max_volumes - 1))
		slot="${ubi}_$prov_id"
		if [ -e "/sys/class/ubi/$slot" ] || [ -L "/sys/class/ubi/$slot" ]; then
			case " $* " in
				*" $slot "*) ;;
				*) echo 'Recovery: provisioning volume slot is occupied' >&2; return 1;;
			esac
		fi
		provision=131072
	fi
	for vol; do
		shift
		[ -n "$vol" ] && set -- "$@" "/sys/class/ubi/$vol/reserved_ebs"
	done
	awk -v bytes="$bytes" -v data_max="$data_max" -v provision="$provision" -v slots="$max_volumes" -v count="${inventory%:*}" '
		FNR != 1 || $0 !~ /^(0|[1-9][0-9]*)$/ || length($0) > 9 { exit 1 }
		NR == 1 { leb = $0 + 0; next }
		NR == 2 { if ($0 + 0 != count || count > slots) exit 1; slots -= count; next }
		NR == 3 { total -= $0; next }
		{ total += $0 }
		END {
			if (NR != ARGC - 1 || leb < 15360 || bytes !~ /^[1-9][0-9]*$/ ||
			    length(bytes) > 9 || (data_max != "" && (data_max !~ /^[0-9]+$/ || data_max <= 16 * leb)) ||
			    slots + NR - 4 < 2 + (provision > 0) ||
			    total < int((bytes + leb - 1) / leb) + int((provision + leb - 1) / leb) + 17) exit 1
		}
	' "$dev/eraseblock_size" "$dev/volumes_count" "$dev/bad_peb_reserve_deficit" "$dev/avail_eraseblocks" "$@" || {
		echo 'Recovery: insufficient UBI capacity or invalid volume information' >&2
		return 1
	}
	echo "$prov_id"
}

# validate_firmware_image has already checked metadata and signatures.
# Status 74 makes a failed check non-forceable, even with sysupgrade -F.
platform_check_image() {
	notify_firmware_no_backup || return 74
	[ "$VALID" = 1 ] && [ "$(board_name)" = gemtek,w1700k-ubi ] || return 74
	fit_check_image "$1" || return 74
}
