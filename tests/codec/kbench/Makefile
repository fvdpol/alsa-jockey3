# SPDX-License-Identifier: GPL-2.0-or-later
# Built by build_kbench.sh, in a scratch directory with the codec copies.
obj-m := jockey3_codec_kbench.o
jockey3_codec_kbench-y := main.o codec_shipped.o codec_reference.o

rename = -Dploytec_encode_batch=$(1)_ploytec_encode_batch \
	 -Dploytec_decode_batch=$(1)_ploytec_decode_batch \
	 -Dploytec_codec_name=$(1)_ploytec_codec_name

CFLAGS_codec_shipped.o := $(call rename,shipped)
CFLAGS_codec_reference.o := $(call rename,reference) \
	-DCONFIG_SND_USB_JOCKEY3_REFERENCE_CODEC=1
