// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * Candidate: one constant 16-entry table, 32-bit arithmetic.
 *
 * The driver's 32-bit tables hold 256 entries each but only 16 distinct
 * values: the high one depends on b >> 4 alone and the low one on b & 0xf
 * alone, and both are this same table. It costs a shift or a mask per
 * lookup and 64 bytes of constant data instead of 2 KiB built at load time.
 *
 * (C) 2026 Frank van de Pol <fvdpol@gmail.com>
 */

#include "candidate.h"

void nibble32_init(void)
{
	/* No lookup tables to build. */
}

static const u32 spread[16] = {
	0x00000000, 0x01000000, 0x00010000, 0x01010000,
	0x00000100, 0x01000100, 0x00010100, 0x01010100,
	0x00000001, 0x01000001, 0x00010001, 0x01010001,
	0x00000101, 0x01000101, 0x00010101, 0x01010101,
};

static inline void put_pair(u8 *dest, u8 a, u8 b)
{
	put_unaligned_le32(spread[a >> 4] | (spread[b >> 4] << 1), dest);
	put_unaligned_le32(spread[a & 0xf] | (spread[b & 0xf] << 1), dest + 4);
}

static inline void nibble32_encode_frame(u8 *dest, const u8 *src)
{
	put_pair(dest + 0, src[2], src[8]);
	put_pair(dest + 8, src[1], src[7]);
	put_pair(dest + 16, src[0], src[6]);
	put_pair(dest + 24, src[5], src[11]);
	put_pair(dest + 32, src[4], src[10]);
	put_pair(dest + 40, src[3], src[9]);
}

static inline u8 gather(u32 high, u32 low, int bit)
{
	u32 h = ((high >> bit) & 0x01010101U) * 0x08040201U;
	u32 l = ((low >> bit) & 0x01010101U) * 0x08040201U;

	return ((h >> 24) << 4) | (l >> 24);
}

static inline void nibble32_decode_frame(u8 *dest, const u8 *src)
{
	for (int half = 0; half < 2; half++) {
		for (int byte = 0; byte < 3; byte++) {
			const u8 *s = src + half * 0x20 + byte * 8;
			u32 high = get_unaligned_le32(s);
			u32 low = get_unaligned_le32(s + 4);

			for (int line = 0; line < 3; line++)
				dest[line * 6 + half * 3 + 2 - byte] =
					gather(high, low, line);
		}
	}
}

PLOYTEC_CANDIDATE_FROM_FRAME(nibble32, nibble32_encode_frame, nibble32_decode_frame);
