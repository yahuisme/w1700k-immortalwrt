# Recovery runs from the existing UBI layout. Never let nand.sh format it
# on an attach failure. Loaded after nand.sh, also in sysupgrade stage 2.
nand_attach_ubi() {
	[ "$1" = ubi ] && nand_find_ubi "$1"
}

# validate_firmware_image has already checked metadata and signatures.
# Status 74 makes a failed check non-forceable, even with sysupgrade -F.
platform_check_image() {
	notify_firmware_no_backup || return 74
	[ "$VALID" = 1 ] && [ "$(board_name)" = gemtek,w1700k-ubi ] || return 74
	fit_check_image "$1" || return 74
}
