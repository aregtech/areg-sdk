#ifndef EXAMPLES_35_LOGLATENCY_COMMON_RESULT_FILE_HPP
#define EXAMPLES_35_LOGLATENCY_COMMON_RESULT_FILE_HPP
//============================================================================
// Name        : result_file.hpp
// Author      : Artak Avetyan
// Version     :
// Copyright   : (c) 2021-2026 Aregtech (Artak Avetyan).
// Description : Result files of the logging benchmark. Each program appends
//               its CSV lines at the end of a run, and writes the header line
//               first when the file is new or empty.
//============================================================================

#include "areg/base/areg_global.h"
#include "areg/base/DateTime.hpp"
#include "areg/base/File.hpp"
#include "areg/base/String.hpp"

#include <cstring>
#include <string>
#include <string_view>
#include <vector>

namespace loglatency
{
    //!< Extension of the result files.
    constexpr std::string_view  FILE_EXT    { ".csv" };

    /**
     * \brief   Returns the path of a result file: '<name>.csv', or '<YYYYmmdd>-<tag>.csv' in the
     *          current directory when the name is empty.
     **/
    inline areg::String result_path(const std::string & name, const char * tag)
    {
        areg::String path;
        if (name.empty())
        {
            path  = areg::File::current_dir();
            path += areg::File::PATH_SEPARATOR;
            path += areg::DateTime::now().format_time("%Y%m%d");
            path += "-";
            path += tag;
        }
        else
        {
            path = areg::File::file_full_path(name.c_str());
            if (path.ends_with(FILE_EXT.data(), false))
                path.substring(0, path.length() - static_cast<areg::CharCount>(FILE_EXT.size()));
        }

        path += FILE_EXT.data();
        return path;
    }

    /**
     * \brief   Appends one line to the result file and writes the header line first when the
     *          file is new or empty. Returns false when the file cannot be opened or written.
     **/
    inline bool append_line(const areg::String & path, std::string_view header, const std::string & line)
    {
        const uint32_t mode = static_cast<uint32_t>(areg::FileBase::OpenMode::Write)
                            | static_cast<uint32_t>(areg::FileBase::OpenMode::Text)
                            | static_cast<uint32_t>(areg::FileBase::OpenMode::OpenAlways);

        areg::File file;
        if (!file.open(path, mode))
            return false;

        bool result{ true };
        if (file.length() == 0u)
        {
            const uint32_t size = static_cast<uint32_t>(header.size());
            result = (file.write(reinterpret_cast<const uint8_t *>(header.data()), size) == size);
        }
        else
        {
            result = file.move_to_end();
        }

        if (result)
        {
            const uint32_t size = static_cast<uint32_t>(line.size());
            result = (file.write(reinterpret_cast<const uint8_t *>(line.data()), size) == size);
        }

        file.close();
        return result;
    }

    //!< Returns true if the text can be written into one CSV field as it is.
    inline bool is_csv_field(const char * text)
    {
        return (std::strpbrk(text, ",\"\r\n") == nullptr);
    }

    //!< Nearest rank: the smallest sample that at least permille / 1000 of the samples do not exceed.
    inline double percentile(const std::vector<uint32_t> & sorted, uint64_t permille)
    {
        if (sorted.empty())
            return 0.0;

        const uint64_t rank{ (permille * static_cast<uint64_t>(sorted.size()) + 999u) / 1000u };
        return static_cast<double>(sorted[static_cast<std::size_t>(rank > 0u ? rank - 1u : 0u)]);
    }

    //!< Returns the local date and time for the timestamp column, YYYY-MM-DD HH:MM:SS.mmm.
    inline areg::String timestamp()
    {
        return areg::DateTime::now().format_time("%Y-%m-%d %H:%M:%S.%l");
    }

    //!< Returns the microseconds since 1 January 1970, the clock of the log time stamps.
    inline uint64_t now_us()
    {
        return static_cast<uint64_t>(areg::DateTime::timestamp());
    }
}

#endif  // EXAMPLES_35_LOGLATENCY_COMMON_RESULT_FILE_HPP
