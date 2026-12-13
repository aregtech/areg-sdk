#ifndef AREG_SYSTEM_POSIX_AREG_POSIX_H
#define AREG_SYSTEM_POSIX_AREG_POSIX_H

/************************************************************************
* \file        areg/system/posix/areg_posix.h
* \ingroup     Framework globals
* \author      Artak Avetyan
* \brief       Areg Framework, platform dependent includes. POSIX specific directives
*
************************************************************************/
/************************************************************************
* Include files.
************************************************************************/

#ifdef _POSIX
    #ifndef POSIX
        #define POSIX   _POSIX
    #endif  // POSIX
#endif // _POSIX

#ifdef POSIX
    #ifndef _POSIX
        #define _POSIX  POSIX
    #endif  // _POSIX
#endif  // POSIX

#ifndef	_POSIX_C_SOURCE
    #define _POSIX_C_SOURCE  200809L
#endif	// _POSIX_C_SOURCE

#ifndef _DEFAULT_SOURCE
    #define _DEFAULT_SOURCE
#endif	// _DEFAULT_SOURCE

// The bitness of the target is the size of a pointer, as the compiler reports it.
#if (defined(__SIZEOF_POINTER__) && (__SIZEOF_POINTER__ == 8)) || defined(__LP64__) || defined(_LP64)

    #if defined(BIT32) || defined(_BIT32)
        #error  BIT32 is defined for a 64-bit target. Remove the definition, the bitness is taken from the compiler.
    #endif // defined(BIT32) || defined(_BIT32)

    #ifndef BIT64
        #define BIT64
    #endif // !BIT64

    #ifndef _BIT64
        #define _BIT64
    #endif // !_BIT64

#elif defined(__SIZEOF_POINTER__) && (__SIZEOF_POINTER__ == 4)

    #if defined(BIT64) || defined(_BIT64)
        #error  BIT64 is defined for a 32-bit target. Remove the definition, the bitness is taken from the compiler.
    #endif // defined(BIT64) || defined(_BIT64)

    #ifndef BIT32
        #define BIT32
    #endif // !BIT32

    #ifndef _BIT32
        #define _BIT32
    #endif // !_BIT32

#else // __SIZEOF_POINTER__

    #error  Cannot detect the target bitness

#endif // __SIZEOF_POINTER__

#if defined(POSIX) || defined(_POSIX)

    #ifndef _POSIX_THREADS
        #define _POSIX_THREADS
    #endif // !_POSIX_THREADS

    #ifndef _POSIX_TIMERS
        #define _POSIX_TIMERS
    #endif  // _POSIX_TIMERS

    #ifdef __APPLE__
        #ifndef _DARWIN_C_SOURCE
            #define _DARWIN_C_SOURCE
        #endif  // _DARWIN_C_SOURCE
        #include <sys/types.h>
        #include <sys/sysctl.h>
    #else   // !__APPLE__
        #include <sys/types.h>
        #include <unistd.h>
    #endif  // __APPLE__

    #ifdef   AREG_THREAD_LOCAL
        #undef  AREG_THREAD_LOCAL
    #endif  // AREG_THREAD_LOCAL

    #define AREG_THREAD_LOCAL __thread

#endif // defined(POSIX) || defined(_POSIX)

// enable using safe POSIX calls.
#ifdef __STDC_LIB_EXT1__
    #ifndef __STDC_WANT_LIB_EXT1__
        #define __STDC_WANT_LIB_EXT1__      1
    #endif  // __STDC_WANT_LIB_EXT1__
#else   // __STDC_LIB_EXT1__
    #ifndef __STDC_WANT_LIB_EXT1__
        #define __STDC_WANT_LIB_EXT1__      0
    #endif  // __STDC_WANT_LIB_EXT1__
#endif  // __STDC_LIB_EXT1__

#endif // AREG_SYSTEM_POSIX_AREG_POSIX_H
