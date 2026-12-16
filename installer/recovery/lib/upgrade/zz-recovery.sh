# Recovery runs from the existing UBI layout. Never let nand.sh format it
# on an attach failure. Loaded after nand.sh, also in sysupgrade stage 2.
nand_attach_ubi() {
	[ "$1" = ubi ] && nand_find_ubi "$1"
}
