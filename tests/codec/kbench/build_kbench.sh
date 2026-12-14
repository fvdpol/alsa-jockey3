#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
#
# Build the in-kernel codec benchmark for test targets.
#
#   build_kbench.sh <target>...          e.g. arm64-prod armhf-prod
#
# Uses the object tree that build_kernel.sh left in ~/kbuild/<target>, so the
# module loads on that kernel and is compiled with exactly its options. The
# result goes to tests/codec/build/kbench/<target>/, or to $OUT/<target>/.
#
# The source tree must be the version the object tree was built from. Set
# KSRC to a worktree of that version if ~/sound-build has moved on.

set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../.." && pwd)
KBUILD=${KBUILD:-$HOME/kbuild}
KSRC=${KSRC:-$HOME/sound-build}
OUT=${OUT:-$REPO/tests/codec/build/kbench}

[ $# -gt 0 ] || { echo "usage: build_kbench.sh <target>..." >&2; exit 2; }

for target in "$@"; do
	obj=$KBUILD/$target
	case "$target" in
	x86_64-*) arch=x86   cross= ;;
	i386-*)   arch=x86   cross= ;;
	arm64-*)  arch=arm64 cross=aarch64-linux-gnu- ;;
	armhf-*)  arch=arm   cross=arm-linux-gnueabihf- ;;
	*) echo "unknown target '$target'" >&2; exit 2 ;;
	esac

	release=$(cat "$obj/include/config/kernel.release")
	src=$(make -s -C "$KSRC" kernelversion)
	case "$release" in
	"$src"*) ;;
	*)
		echo "$target was built as $release, but $KSRC is $src:" \
		     "set KSRC to a worktree of the right version" >&2
		exit 1 ;;
	esac

	# kbuild cannot handle a path with a space in it, which ours has
	work=$(mktemp -d)
	trap 'rm -rf "${work:?}"' EXIT
	cp "$HERE/Makefile" "$work/Makefile"
	cp "$HERE/jockey3_codec_kbench.c" "$work/main.c"
	cp "$REPO/ploytec_codec.h" "$work/"
	cp "$REPO/ploytec_codec.c" "$work/codec_shipped.c"
	cp "$REPO/ploytec_codec.c" "$work/codec_reference.c"

	make -s -C "$KSRC" O="$obj" ARCH="$arch" CROSS_COMPILE="$cross" \
		M="$work" KCFLAGS=-Werror modules

	mkdir -p "$OUT/$target"
	cp "$work/jockey3_codec_kbench.ko" "$OUT/$target/"
	rm -rf "${work:?}"
	trap - EXIT
	echo "$target: $OUT/$target/jockey3_codec_kbench.ko ($release)"
done
