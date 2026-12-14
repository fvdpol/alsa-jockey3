// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * Candidate: no lookup tables, 32-bit arithmetic.
 *
 * The encoder is the decoder run backwards, with the same constant: the
 * multiplication puts four copies of the nibble nine bits apart, so that each
 * lane ends up with the bit it must carry at its position 3. The copies do not
 * overlap, so there are no carries.
 *
 * (C) 2026 Frank van de Pol <fvdpol@gmail.com>
 */

#include "candidate.h"

void swar32_init(void)
{
	/* No lookup tables to build. */
}

static inline u32 spread(u32 nibble)
{
	return ((nibble * 0x08040201U) >> 3) & 0x01010101U;
}

static inline void put_pair(u8 *dest, u8 a, u8 b)
{
	put_unaligned_le32(spread(a >> 4) | (spread(b >> 4) << 1), dest);
	put_unaligned_le32(spread(a & 0xf) | (spread(b & 0xf) << 1), dest + 4);
}

static inline void swar32_encode_frame(u8 *dest, const u8 *src)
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

static inline void swar32_decode_frame(u8 *dest, const u8 *src)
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

PLOYTEC_CANDIDATE_FROM_FRAME(swar32, swar32_encode_frame, swar32_decode_frame);
