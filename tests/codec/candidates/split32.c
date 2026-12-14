// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * Candidate: two 256-entry tables, 32-bit arithmetic.
 *
 * The layout the driver used up to v6, with each source byte loaded once. The
 * tables hold 16 distinct values each, so the driver now has one table of 16
 * entries, which costs a shift or a mask per lookup. This candidate is here to
 * measure what that costs on a slow CPU, against 2 KiB of data cache.
 *
 * (C) 2026 Frank van de Pol <fvdpol@gmail.com>
 */

#include "candidate.h"

static u32 spread_high[256];
static u32 spread_low[256];

void split32_init(void)
{
	for (int b = 0; b < 256; b++) {
		spread_high[b] = 0;
		spread_low[b] = 0;
		for (int i = 0; i < 4; i++) {
			spread_high[b] |= (u32)((b >> (7 - i)) & 1) << (i * 8);
			spread_low[b] |= (u32)((b >> (3 - i)) & 1) << (i * 8);
		}
	}
}

static inline void put_pair(u8 *dest, u8 a, u8 b)
{
	put_unaligned_le32(spread_high[a] | (spread_high[b] << 1), dest);
	put_unaligned_le32(spread_low[a] | (spread_low[b] << 1), dest + 4);
}

static inline void split32_encode_frame(u8 *dest, const u8 *src)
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

static inline void split32_decode_frame(u8 *dest, const u8 *src)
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

PLOYTEC_CANDIDATE_FROM_FRAME(split32, split32_encode_frame, split32_decode_frame);
