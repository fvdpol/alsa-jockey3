/* SPDX-License-Identifier: GPL-2.0 */
/* Stub for <linux/cache.h>: the kernel's value for the architecture built for. */
#ifndef _STUB_LINUX_CACHE_H
#define _STUB_LINUX_CACHE_H

#if defined(__arm__) && __ARM_ARCH < 7
#define L1_CACHE_BYTES 32
#else
#define L1_CACHE_BYTES 64
#endif

#endif /* _STUB_LINUX_CACHE_H */
