// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * In-kernel benchmark for the Ploytec codec.
 *
 * The kernel compiles the codec with other options than user space does (no
 * FPU or vector registers, stack protector, its own -march and -mtune), so
 * this checks whether the numbers from codecbench.py hold in the driver. It
 * runs once, when it is loaded, and prints to the kernel log.
 *
 * codec_shipped.c and codec_reference.c are verbatim copies of the driver's
 * ploytec_codec.c, made by build_kbench.sh. The driver itself has no hooks
 * for this.
 *
 * Every measurement is made twice:
 *   cached    the source is one buffer, read over and over
 *   uncached  the source is a ring of buffers larger than the L1 and L2 cache.
 *	       This is what the decoder sees in the driver: captured data comes
 *	       in by DMA, and is not in the cache when the URB completes.
 */

#define pr_fmt(fmt) KBUILD_MODNAME ": " fmt

#include <linux/ktime.h>
#include <linux/math64.h>
#include <linux/module.h>
#include <linux/perf_event.h>
#include <linux/random.h>
#include <linux/sched/signal.h>
#include <linux/slab.h>
#include <linux/sort.h>
#include <linux/utsname.h>

#include "ploytec_codec.h"

#define PKT_SIZE	512			// one bulk packet, one batch call
#define URB_PKTS	8			// the driver's largest URB
#define URB_SIZE	(URB_PKTS * PKT_SIZE)
#define ENC_PCM		(PLOYTEC_PLAYBACK_FRAMES * PLOYTEC_PLAYBACK_PCM_FRAME_SIZE)
#define DEC_PCM		(PLOYTEC_CAPTURE_FRAMES * PLOYTEC_CAPTURE_PCM_FRAME_SIZE)

#define RING		1024			// source buffers, 4 MiB
#define MAX_ROUNDS	101
#define SECTION_NS	(100 * NSEC_PER_USEC)	// aim for this long with IRQs off

typedef void (*batch_fn)(u8 *dest, const u8 *src, const int n_frames);

void shipped_ploytec_encode_batch(u8 *dest, const u8 *src, const int n_frames);
void shipped_ploytec_decode_batch(u8 *dest, const u8 *src, const int n_frames);
extern const char * const shipped_ploytec_codec_name;
void reference_ploytec_encode_batch(u8 *dest, const u8 *src, const int n_frames);
void reference_ploytec_decode_batch(u8 *dest, const u8 *src, const int n_frames);
extern const char * const reference_ploytec_codec_name;

static unsigned int rounds = 15;
module_param(rounds, uint, 0444);
MODULE_PARM_DESC(rounds, "Rounds per measurement; the median is reported");

struct direction {
	const char *name;
	unsigned int src_stride;
	unsigned int dst_stride;
	unsigned int frames;			// per packet
};

static const struct direction encode = {
	"encode", ENC_PCM, PKT_SIZE, PLOYTEC_PLAYBACK_FRAMES
};

static const struct direction decode = {
	"decode", PKT_SIZE, DEC_PCM, PLOYTEC_CAPTURE_FRAMES
};

static u8 *ring[RING];
static u8 *dst, *dst_want;
static struct perf_event *cycles;

/* One URB's worth of batch calls for each of @n buffers, starting at @first */
static void convert(batch_fn fn, const struct direction *d, unsigned int first,
		    unsigned int n, bool cached)
{
	for (unsigned int i = first; i < first + n; i++) {
		const u8 *src = ring[cached ? 0 : i % RING];

		for (int pkt = 0; pkt < URB_PKTS; pkt++)
			fn(dst + pkt * d->dst_stride, src + pkt * d->src_stride,
			   d->frames);
	}
}

static u64 timed_section(batch_fn fn, const struct direction *d,
			 unsigned int first, unsigned int n, bool cached)
{
	unsigned long flags;
	u64 start, elapsed;

	local_irq_save(flags);
	start = ktime_get_ns();
	convert(fn, d, first, n, cached);
	elapsed = ktime_get_ns() - start;
	local_irq_restore(flags);

	return elapsed;
}

static u64 read_cycles(void)
{
	u64 enabled, running;

	return cycles ? perf_event_read_value(cycles, &enabled, &running) : 0;
}

static int cmp_u32(const void *a, const void *b)
{
	u32 x = *(const u32 *)a, y = *(const u32 *)b;

	return x < y ? -1 : x > y;
}

static int measure(const char *codec, batch_fn fn, const struct direction *d,
		   bool cached)
{
	static u32 sample[MAX_ROUNDS];		// in 1/100 ns per frame
	u64 frames = (u64)RING * URB_PKTS * d->frames;
	unsigned int section = 1;
	u64 cyc, wall;
	u32 median, khz;

	/* Long enough for a coarse clock: the Raspberry Pi 1 counts microseconds */
	while (section < RING &&
	       timed_section(fn, d, 0, section, cached) < SECTION_NS)
		section *= 2;

	cyc = read_cycles();
	wall = ktime_get_ns();

	for (unsigned int r = 0; r < rounds; r++) {
		u64 ns = 0;

		for (unsigned int i = 0; i < RING; i += section)
			ns += timed_section(fn, d, i, section, cached);

		sample[r] = div64_u64(ns * 100, frames);

		if (fatal_signal_pending(current))
			return -EINTR;
	}

	/* This CPU was never idle, so cycles over time is its clock */
	wall = ktime_get_ns() - wall;
	cyc = read_cycles() - cyc;
	khz = div64_u64(cyc * 1000, div_u64(wall, 1000) ?: 1);

	cond_resched();

	sort(sample, rounds, sizeof(sample[0]), cmp_u32, NULL);
	median = sample[rounds / 2];

	/* Without a working cycle counter the last two read 0 */
	pr_info("%-18s %s %-8s %5u.%02u ns/frame (%u.%02u to %u.%02u) %6llu cycles/frame at %u MHz\n",
		codec, d->name, cached ? "cached" : "uncached",
		median / 100, median % 100,
		sample[0] / 100, sample[0] % 100,
		sample[rounds - 1] / 100, sample[rounds - 1] % 100,
		div_u64((u64)median * khz + 50000000, 100000000), khz / 1000);

	return 0;
}

/* Timing a codec that is wrong is pointless, so compare the two first */
static int check(const struct direction *d, batch_fn shipped, batch_fn reference)
{
	for (unsigned int i = 0; i < RING; i++) {
		memset(dst, 0, URB_SIZE);
		convert(reference, d, i, 1, false);
		memcpy(dst_want, dst, URB_SIZE);
		memset(dst, 0, URB_SIZE);
		convert(shipped, d, i, 1, false);
		if (memcmp(dst, dst_want, URB_SIZE)) {
			pr_err("%s: the two codecs disagree on buffer %u\n", d->name, i);
			return -EILSEQ;
		}
		cond_resched();
	}

	return 0;
}

static int run(void)
{
	static const struct {
		const struct direction *d;
		batch_fn shipped;
		batch_fn reference;
	} tests[] = {
		{ &encode, shipped_ploytec_encode_batch, reference_ploytec_encode_batch },
		{ &decode, shipped_ploytec_decode_batch, reference_ploytec_decode_batch },
	};
	int ret;

	for (int i = 0; i < ARRAY_SIZE(tests); i++) {
		ret = check(tests[i].d, tests[i].shipped, tests[i].reference);
		if (ret)
			return ret;
	}

	for (int i = 0; i < ARRAY_SIZE(tests); i++) {
		for (int cached = 1; cached >= 0; cached--) {
			ret = measure(shipped_ploytec_codec_name, tests[i].shipped,
				      tests[i].d, cached);
			if (!ret)
				ret = measure(reference_ploytec_codec_name,
					      tests[i].reference, tests[i].d, cached);
			if (ret)
				return ret;
		}
	}

	return 0;
}

static int __init kbench_init(void)
{
	struct perf_event_attr attr = {
		.type = PERF_TYPE_HARDWARE,
		.config = PERF_COUNT_HW_CPU_CYCLES,
		.size = sizeof(attr),
		.pinned = 1,
	};
	int ret = -ENOMEM;

	rounds = clamp(rounds, 1U, (unsigned int)MAX_ROUNDS);

	dst = kzalloc(URB_SIZE, GFP_KERNEL);
	dst_want = kzalloc(URB_SIZE, GFP_KERNEL);
	if (!dst || !dst_want)
		goto out;

	for (int i = 0; i < RING; i++) {
		ring[i] = kmalloc(URB_SIZE, GFP_KERNEL);
		if (!ring[i])
			goto out;
		get_random_bytes(ring[i], URB_SIZE);
	}

	migrate_disable();

	cycles = perf_event_create_kernel_counter(&attr, smp_processor_id(), NULL,
						  NULL, NULL);
	if (IS_ERR(cycles)) {
		pr_warn("no cycle counter (%ld), cycles read 0\n", PTR_ERR(cycles));
		cycles = NULL;
	}

	pr_info("benchmark on %s, CPU %d, %u rounds\n",
		init_utsname()->release, smp_processor_id(), rounds);

	ret = run();

	if (cycles)
		perf_event_release_kernel(cycles);

	migrate_enable();

	pr_info("benchmark %s\n", ret ? "FAILED" : "done");
out:
	for (int i = 0; i < RING; i++)
		kfree(ring[i]);
	kfree(dst_want);
	kfree(dst);

	return ret;
}

/* Nothing to undo: it exists so that the module can be unloaded */
static void __exit kbench_exit(void)
{
}

module_init(kbench_init);
module_exit(kbench_exit);

MODULE_DESCRIPTION("In-kernel benchmark for the Ploytec codec");
MODULE_LICENSE("GPL");
