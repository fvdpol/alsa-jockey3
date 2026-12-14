// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * Candidate: no lookup tables, 64-bit arithmetic.
 *
 * The encoder mirrors the decoder: the byte is replicated into all eight
 * byte lanes, each lane keeps the one bit it must carry, and adding 0x7f
 * moves "lane is not zero" into bit 7 of that lane. No carry leaves a lane,
 * because 0x80 + 0x7f is 0xff. Nothing is initialized at load time.
 *
 * (C) 2026 Frank van de Pol <fvdpol@gmail.com>
 */

#include "candidate.h"

void swar64_init(void)
{
	/* No lookup tables to build. */
}

static inline u64 spread(u8 b)
{
	u64 lanes = (b * 0x0101010101010101ULL) & 0x0102040810204080ULL;

	return ((lanes + 0x7f7f7f7f7f7f7f7fULL) >> 7) & 0x0101010101010101ULL;
}

static inline void put_pair(u8 *dest, u8 a, u8 b)
{
	put_unaligned_le64(spread(a) | (spread(b) << 1), dest);
}

static inline void swar64_encode_frame(u8 *dest, const u8 *src)
{
	put_pair(dest + 0, src[2], src[8]);
	put_pair(dest + 8, src[1], src[7]);
	put_pair(dest + 16, src[0], src[6]);
	put_pair(dest + 24, src[5], src[11]);
	put_pair(dest + 32, src[4], src[10]);
	put_pair(dest + 40, src[3], src[9]);
}

static inline u8 gather(u64 val, int bit)
{
	return (((val >> bit) & 0x0101010101010101ULL) * 0x8040201008040201ULL) >> 56;
}

static inline void swar64_decode_frame(u8 *dest, const u8 *src)
{
	for (int half = 0; half < 2; half++) {
		const u8 *s = src + half * 0x20;
		u64 msb = get_unaligned_le64(s + 0x00);
		u64 mid = get_unaligned_le64(s + 0x08);
		u64 lsb = get_unaligned_le64(s + 0x10);

		for (int line = 0; line < 3; line++) {
			u8 *d = dest + line * 6 + half * 3;

			d[0] = gather(lsb, line);
			d[1] = gather(mid, line);
			d[2] = gather(msb, line);
		}
	}
}

PLOYTEC_CANDIDATE_FROM_FRAME(swar64, swar64_encode_frame, swar64_decode_frame);
