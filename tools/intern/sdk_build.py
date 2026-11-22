"""What a configured areg build directory was configured with, read from its CMakeCache.txt."""
import os


def cache_value(build_dir, name):
    """The value of a CMake cache entry of build_dir, or None when it has no such entry."""
    try:
        with open(os.path.join(build_dir, 'CMakeCache.txt'), encoding='utf-8',
                  errors='replace') as handle:
            for line in handle:
                key, _, value = line.partition('=')
                if key.partition(':')[0] == name:
                    return value.strip()
    except OSError:
        pass
    return None


def logging_off(build_dir):
    """True when build_dir was configured with AREG_LOGGING off."""
    value = cache_value(build_dir, 'AREG_LOGGING')
    return value is not None and value.upper() in ('OFF', '0', 'FALSE', 'NO', 'N')


def logging_off_refusal(lib):
    """The refusal for a library directory built with AREG_LOGGING off, or None. The checks
    that read what an application logs pass nothing against such a build."""
    build_dir = os.path.dirname(os.path.abspath(lib))
    if not logging_off(build_dir):
        return None
    return ('{} was configured with AREG_LOGGING=OFF, so no application built against it logs '
            'and every expected line is missing. Configure it with -DAREG_LOGGING=ON (the default), '
            'or pass --lib of a build with logging on'.format(build_dir))
