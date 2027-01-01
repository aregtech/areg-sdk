#ifndef AREG_BASE_AREG_SWITCHES_H
#define AREG_BASE_AREG_SWITCHES_H
/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2027 Aregtech (Artak Avetyan)
 * \file        areg/base/areg_switches.h
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit 
 * \author      Artak Avetyan
 * \brief       Areg Platform, Framework Switches.
 *              This header should be included before using any of 
 *              Framework classes.
 *
 *              1.  To build framework as a shared library (export symbols), define one of preprocessor definitions:
 *                  EXP_AREG_DLL, or _EXP_AREG_DLL, or EXPORT_SHARED_SYMBOLS
 *
 *              2.  To build framework as a static library (export symbols), define one of preprocessor definitions:
 *                  EXP_AREG_LIB, or _EXP_AREG_LIB, or EXPORT_STATIC_SYMBOLS
 *
 *              3.  To link application with shared framework library (import symbols), define one of preprocessor definitions:
 *                  IMP_AREG_DLL, or _IMP_AREG_DLL, or IMPORT_SHARED_SYMBOLS
 *
 *              4.  To link application with static framework library (import symbols), define one of preprocessor definitions:
 *                  IMP_AREG_LIB, or _IMP_AREG_DLL, or IMPORT_STATIC_SYMBOLS
 *
 *              If none of these is defined, by default it will assume "IMP_ARE_DLL"
 *
 ************************************************************************/

/**
 * Do not define AREG_API, this is the job of switcher
 */
#ifdef  AREG_API
   #error   "AREG_API is already defined. Undefine before include this file!"
#endif

#if !defined(EXP_AREG_DLL) && !defined(EXP_AREG_LIB) && !defined(IMP_AREG_DLL) && !defined(IMP_AREG_LIB)
    #define IMP_AREG_DLL
#endif  // !defined(EXP_AREG_DLL) && !defined(EXP_AREG_LIB) && !defined(IMP_AREG_DLL) && !defined(IMP_AREG_LIB)

/**
 * \brief   Set Exports / Imports for dynamic and static libraries
 **/
#ifdef EXP_AREG_DLL
   #if defined(_MSC_VER)
      #define AREG_API          __declspec(dllexport)
   #elif defined(__CYGWIN__)
      #define AREG_API          __attribute__ ((dllexport))
   #elif defined(__GNUC__) && (__GNUC__ >= 4)
      #define AREG_API          __attribute__((visibility("default")))
   #else    // !defined(__GNUC__) && (__GNUC__ >= 4)
      #define AREG_API
   #endif   // (defined(_WINDOWS) || defined(WINDOWS) || defined(_WIN32))
#endif   // EXP_AREG_DLL

#ifdef IMP_AREG_DLL
   #if defined(_MSC_VER)
      #define AREG_API          __declspec(dllimport)
   #elif defined(__CYGWIN__)
      #define AREG_API          __attribute__ ((dllimport))
   #elif defined(__GNUC__) && (__GNUC__ >= 4)
      #define AREG_API          __attribute__((visibility("default")))
   #else    // !(__GNUC__ >= 4)
      #define AREG_API
   #endif   // (defined(_WINDOWS) || defined(WINDOWS) || defined(_WIN32))
#endif   // IMP_AREG_DLL

#if defined(EXP_AREG_LIB) || defined(IMP_AREG_LIB)
    #define AREG_API
#endif // defined(EXP_AREG_LIB) || defined(IMP_AREG_LIB)


#ifndef AREG_API
   #define AREG_API
#endif  // AREG_API

#if defined(WIN32) && !defined(_MINGW)
    #define AREG_API_IMPL   AREG_API
#else   // defined(WIN32) && !defined(_MINGW)
    #define AREG_API_IMPL
#endif   // defined(WIN32) && !defined(_MINGW)

/**
 * \brief   Marks a static constexpr data member of an AREG_API class.
 *          The Cygwin DLL then emits and exports it, as its clients import it.
 **/
#if defined(EXP_AREG_DLL) && defined(__CYGWIN__)
    #define AREG_API_CONST  [[gnu::used]]
#else   // defined(EXP_AREG_DLL) && defined(__CYGWIN__)
    #define AREG_API_CONST
#endif  // defined(EXP_AREG_DLL) && defined(__CYGWIN__)

// By default, compile with logs
#ifndef AREG_LOGGING
    #define AREG_LOGGING       1
#endif  // AREG_LOGGING

/**
 * \brief   Tells the generated code whether to log the values of parameters and attributes.
 *          By default, a debug build logs them and a release build does not.
 **/
#ifndef AREG_LOG_VALUES
    #ifdef NDEBUG
        #define AREG_LOG_VALUES 0
    #else   // !NDEBUG
        #define AREG_LOG_VALUES 1
    #endif  // NDEBUG
#endif  // AREG_LOG_VALUES

#endif   // AREG_BASE_AREG_SWITCHES_H
