#ifndef AREG_BASE_SHAREDBUFFER_HPP
#define AREG_BASE_SHAREDBUFFER_HPP
/************************************************************************
 * This file is part of the Areg SDK core engine.
 * Areg SDK is dual-licensed under Free open source (Apache version 2.0 License)
 * and Commercial (with various pricing models) licenses, depending on the
 * nature of the project (commercial, research, academic or free).
 * You should have received a copy of the Areg SDK license description in LICENSE.txt.
 * If not, please contact to info[at]areg.tech
 *
 * \copyright   (c) 2017-2026 Aregtech (Artak Avetyan)
 * \file        areg/base/SharedBuffer.hpp
 * \ingroup     Areg SDK, Automated Real-time Event Grid Software Development Kit
 * \author      Artak Avetyan
 * \brief       Areg Platform, Shared Buffer with integrated streaming.
 *
 * \details     Flat, high-performance in-memory streaming buffer that shares its
 *              underlying heap allocation across copies via reference counting.
 *              The buffer is zero-virtual-dispatch on the hot path:
 *
 *              - A single unified cursor (mPosition) serves as BOTH the read and
 *                write position.  Writes land at mPosition and advance it by the
 *                number of bytes written.  When writing within already-written data
 *                (mPosition < biUsed) bytes are overwritten in-place.  When writing
 *                beyond the current end (mPosition >= biUsed) biUsed is extended.
 *                The Cursor interface (position / set_position) moves mPosition for
 *                both reads and writes.
 *              - write_data() and read_data() access buffer fields directly; no
 *                virtual calls occur inside either function.
 *
 * \note        SharedBuffer is NOT thread-safe. Use external synchronization when
 *              a single buffer is accessed concurrently.
 *
 ************************************************************************/

/************************************************************************
 * Include files.
 ************************************************************************/
#include "areg/base/areg_global.h"
#include "areg/base/BufferBase.hpp"
#include "areg/base/Cursor.hpp"
#include "areg/base/IOStream.hpp"

#include "areg/base/MemoryDefs.hpp"
#include "areg/base/String.hpp"
#include "areg/base/WideString.hpp"

#include <memory>

namespace areg {

class MessageEnvelope;

//////////////////////////////////////////////////////////////////////////
// SharedBuffer class declaration
//////////////////////////////////////////////////////////////////////////
/**
 * \brief   Reference-counted, streaming, in-memory byte buffer.
 *
 *          Copying a SharedBuffer shares the underlying heap block (no data copy);
 *          the block is freed when the last owner is destroyed.
 *          Any write operation enlarges the block with an amortised doubling strategy.
 *
 *          A single cursor (mPosition) is shared by both reads and writes.
 *          Writes land at the current cursor position: data inside biUsed is
 *          overwritten in-place; data beyond biUsed extends the buffer.
 *          To append after existing content call move_to_end() first; to
 *          rewind for reading call move_to_begin() / reset().
 *
 * \note    A write that fits lands in the block every copy shares; one that grows it
 *          moves only this object to a new block. Call clone() before writing to a
 *          buffer copies still hold; reading one from a stream (>>) detaches it.
 **/
class AREG_API SharedBuffer : public  BufferBase
{
    friend class FileBuffer;

//////////////////////////////////////////////////////////////////////////
// Constructors / destructor
//////////////////////////////////////////////////////////////////////////
public:

    /**
     * \brief   Constructs an empty buffer with the given block-growth step.
     *
     * \param   blockSize   Allocation increment in bytes, rounded up to
     *                      areg::BLOCK_SIZE (default: areg::BLOCK_SIZE).
     **/
    explicit SharedBuffer(uint32_t blockSize = areg::BLOCK_SIZE);

    /**
     * \brief   Constructs and pre-allocates space without writing any data.
     *
     * \param   reserveSize     Bytes to reserve upfront.
     * \param   blockSize       Allocation increment, rounded to areg::BLOCK_SIZE.
     **/
    SharedBuffer(uint32_t reserveSize, uint32_t blockSize);

    /**
     * \brief   Constructs and writes the supplied raw bytes into the buffer.
     *
     * \param   buffer      Data to copy into the buffer.
     * \param   size        Number of bytes.
     * \param   blockSize   Allocation increment (default: areg::BLOCK_SIZE).
     **/
    SharedBuffer(const uint8_t* buffer, uint32_t size, uint32_t blockSize = areg::BLOCK_SIZE);

    /**
     * \brief   Constructs, pre-allocates, then writes the supplied raw bytes.
     *          The reservation is enlarged to at least \a size if needed.
     *
     * \param   reserveSize     Bytes to reserve upfront.
     * \param   buffer          Data to copy into the buffer.
     * \param   size            Number of bytes in buffer.
     * \param   blockSize       Allocation increment (default: areg::BLOCK_SIZE).
     **/
    SharedBuffer( uint32_t       reserveSize
                , const uint8_t* buffer
                , uint32_t       size
                , uint32_t       blockSize = areg::BLOCK_SIZE);

    /**
     * \brief   Constructs and writes the string in the stream string format.
     *
     * \param   textString  The source string; nullptr is treated as "".
     * \param   blockSize   Allocation increment (default: areg::BLOCK_SIZE).
     **/
    explicit SharedBuffer(const char* textString, uint32_t blockSize = areg::BLOCK_SIZE);

    /**
     * \brief   Constructs and writes the wide string in the stream string format.
     *
     * \param   textString  The source string; nullptr is treated as L"".
     * \param   blockSize   Allocation increment (default: areg::BLOCK_SIZE).
     **/
    explicit SharedBuffer(const wchar_t* textString, uint32_t blockSize = areg::BLOCK_SIZE);

    /**
     * \brief   Share-constructs from src: the two objects reference the same
     *          heap block. The visible slice is preserved and the read cursor
     *          of the new object is reset to the beginning of that slice.
     **/
    SharedBuffer(const SharedBuffer& src) noexcept;

    /**
     * \brief   Move-constructs from src. The visible slice is preserved and
     *          the read cursor of the new object is reset to the beginning
     *          of that slice. The `src` is left invalid.
     **/
    SharedBuffer(SharedBuffer&& src) noexcept;

    /**
     * \brief   Zero-copy share-constructs from a MessageEnvelope.
     *          Both objects reference the same heap block.
     *
     * \param   envelope    Source envelope to share.
     **/
    SharedBuffer(const MessageEnvelope& envelope) noexcept;

    /**
     * \brief   Zero-copy move-constructs from a MessageEnvelope.
     *          Ownership of the heap block is transferred.
     *
     * \param   envelope    Source envelope to move from.
     **/
    SharedBuffer(MessageEnvelope&& envelope) noexcept;

    virtual ~SharedBuffer() noexcept = default;

//////////////////////////////////////////////////////////////////////////
// Operators
//////////////////////////////////////////////////////////////////////////
public:

    inline bool operator == (const SharedBuffer& other) const noexcept;
    inline bool operator != (const SharedBuffer& other) const noexcept;

    SharedBuffer& operator = (const SharedBuffer& src) noexcept;
    SharedBuffer& operator = (SharedBuffer&& src) noexcept;

    /**
     * \brief   Zero-copy assignment from a MessageEnvelope. Shares the same
     *          heap block; resets the view and cursor to the full raw allocation.
     *
     * \param   envelope    Source envelope to share.
     * \return  Reference to this buffer.
     **/
    SharedBuffer& operator = (const MessageEnvelope& envelope) noexcept;

    /**
     * \brief   Zero-copy move-assignment from a MessageEnvelope. Transfers heap
     *          ownership; \a envelope is left invalid. Resets view and cursor to
     *          the full raw allocation.
     *
     * \param   envelope    Source envelope to move from.
     * \return  Reference to this buffer.
     **/
    SharedBuffer& operator = (MessageEnvelope&& envelope) noexcept;

/************************************************************************/
// Friend global streaming operators
/************************************************************************/

    /**
     * \brief   Deserialises data from stream into this buffer and rewinds read cursor.
     **/
    friend inline const InStream& operator >> (const InStream& stream, SharedBuffer& input);

    /**
     * \brief   Serialises this buffer's data into stream and rewinds the output read cursor.
     **/
    friend inline OutStream& operator << (OutStream& stream, const SharedBuffer& output);

//////////////////////////////////////////////////////////////////////////
// Cursor interface overrides
//////////////////////////////////////////////////////////////////////////
public:

    /**
     * \brief   Returns the current read-cursor position in bytes relative to the
     *          beginning of the buffer.  Returns INVALID_CURSOR_POSITION if the
     *          buffer is not valid.
     **/
    [[nodiscard]]
    uint32_t position() const noexcept final;

    /**
     * \brief   Repositions the read cursor and returns the new position.
     *
     * \param   offset      Signed byte offset.
     * \param   startAt     Origin: Begin, Current, or End.
     * \return  New position, or INVALID_CURSOR_POSITION on failure.
     **/
    uint32_t set_position(int32_t offset, Cursor::SeekOrigin startAt) const noexcept final;

//////////////////////////////////////////////////////////////////////////
// OutStream interface overrides
//////////////////////////////////////////////////////////////////////////
public:
    using BufferBase::write;


    /** Serialises buf as a 32-bit length + data; an invalid buf as length 0. Returns the data bytes written. **/
    uint32_t write(const SharedBuffer& buf) final;

    /** Appends raw bytes at the end of written data. **/
    uint32_t write(const uint8_t* buf, uint32_t size) final;

    /** No-op for in-memory buffers. **/
    void flush() noexcept final;

    /**
     * \brief   Reserve and ensure additional size to the existing. If the free space of the stream to write
     *          is enough, no changes should be done. If the size of the stream is not enough, it should allocate
     *          additional space and should not loose existing data.
     * \param   addSize     The size to add if required.
     * \return  Returns true if the stream has enough space to write the data.
     **/
    bool ensure_size(uint32_t addSize) final;

//////////////////////////////////////////////////////////////////////////
// InStream interface overrides
//////////////////////////////////////////////////////////////////////////
public:
    using BufferBase::read;


    /** Reads a length-prefixed sequence into buf as a view; length 0 invalidates buf, a failure changes nothing. **/
    uint32_t read(SharedBuffer& buf) const noexcept final;

    /** Copies bytes from the current read position into buf. **/
    uint32_t read(uint8_t* buf, uint32_t size) const noexcept final;

    /** Resets the read cursor to the beginning of the buffer. **/
    void reset() const noexcept final;

//////////////////////////////////////////////////////////////////////////
// SharedBuffer API
//////////////////////////////////////////////////////////////////////////
public:

    /**
     * \brief   Ensures capacity for at least \a size bytes, optionally preserving
     *          existing content.
     *
     * \param   size    Total bytes required (not an increment).
     * \param   copy    If true, existing written bytes are copied into the new block
     *                  and mPosition is left after them (at biUsed).
     *                  If false, mPosition and biUsed are both reset to 0 -- any
     *                  in-progress write position is silently discarded.
     * \return  Available writable bytes after the operation; 0 on failure, which changes nothing.
     **/
    uint32_t reserve(uint32_t size, bool copy) noexcept;

    /**
     * \brief   Releases the shared block reference and resets the read cursor.
     **/
    inline void invalidate() noexcept;

    /**
     * \brief   Returns true if the buffer is empty or invalid.
     **/
    [[nodiscard]]
    inline bool is_empty() const noexcept;

    /**
     * \brief   Returns the number of bytes currently used in the buffer.
     **/
    [[nodiscard]]
    inline uint32_t size_used() const noexcept;

    /**
     * \brief   Sets the number of bytes marked as used in the buffer.
     *
     * \param   newSize     The new size in bytes. Must not exceed the buffer length.
     **/
    inline void set_size_used(uint32_t newSize) noexcept;

    /**
     * \brief   Returns a read-only pointer to the data buffer.
     **/
    [[nodiscard]]
    inline const uint8_t* buffer() const;

    /**
     * \brief   Returns a pointer to the data buffer.
     **/
    [[nodiscard]]
    inline uint8_t* buffer();

    /**
     * \brief   Returns a read-only pointer to the underlying raw buffer.
     **/
    [[nodiscard]]
    inline const areg::RawBuffer* byte_buffer()  const noexcept;

    /**
     * \brief   Returns the shared owner of the underlying heap block. Copying it (cheap: one atomic
     *          refcount increment) keeps the allocation alive without constructing a full SharedBuffer/
     *          Event. Used by batch send paths to retain drained message buffers until the writev
     *          completes, instead of moving heavyweight Event objects into a holding array.
     **/
    [[nodiscard]]
    inline const areg::RawBufferPtr& share_buffer() const noexcept;

    /**
     * \brief   Returns true if the buffer is valid.
     **/
    [[nodiscard]]
    inline bool is_valid() const noexcept;

    /**
     * \brief   Returns the total size of the buffer in bytes.
     **/
    [[nodiscard]]
    inline uint32_t size_available() const;

    /**
     * \brief   Returns the type of buffer (internal or external RPC buffer).
     **/
    [[nodiscard]]
    inline areg::BufferType type() const noexcept;

    /**
     * \brief   A SharedBuffer is writable only while it is an owner (not a zero-copy view).
     **/
    [[nodiscard]]
    bool can_write() const noexcept override;

    /**
     * \brief   Returns true when both buffers contain identical byte sequences.
     **/
    [[nodiscard]]
    bool is_equal(const SharedBuffer& other) const noexcept;

    /**
     * \brief   Returns true when the underlying block is shared by more than one owner.
     **/
    [[nodiscard]]
    inline bool is_shared() const noexcept;

    /**
     * \brief   Returns true when this instance is the sole owner of the underlying block
     *          (use_count == 1). Use to guard placement-new'd payload destructors.
     **/
    [[nodiscard]]
    inline bool is_unique() const noexcept;

    /**
     * \brief   Returns true when this instance owns the full backing allocation
     *          (i.e. is not a zero-copy view).  Equivalent to mViewEnd == 0.
     *          Only owner buffers can grow, resize, or write freely.
     **/
    [[nodiscard]]
    inline bool is_owner() const noexcept;

    /**
     * \brief   Returns true when this instance is a zero-copy view window into
     *          another buffer's allocation (created by operator>>(SharedBuffer&)).
     *          View buffers are read-only; call detach() to obtain a writable copy.
     **/
    [[nodiscard]]
    inline bool is_view() const noexcept;

    /**
     * \brief   Returns true when the read cursor is at (or before) the beginning.
     **/
    [[nodiscard]]
    inline bool is_begin() const noexcept;

    /**
     * \brief   Returns true when the read cursor equals the end of written data.
     **/
    [[nodiscard]]
    inline bool is_end() const noexcept;

    /** Returns the block-growth increment set at construction. **/
    [[nodiscard]]
    inline constexpr uint32_t block_size() const noexcept;

    /**
     * \brief   Returns a fully independent copy (deep copy) of this buffer.
     *          The returned buffer's read cursor is at position 0.
     **/
    [[nodiscard]]
    SharedBuffer clone() const;

    /**
     * \brief   Returns a fully independent owner copy of this buffer's data.
     *          For view buffers, copies [mViewStart, mViewEnd) into a fresh allocation
     *          and returns it as an owner buffer with cursor at 0.
     *          For owner buffers, equivalent to clone().
     *          Use this to obtain a writable buffer from a read-only view.
     **/
    [[nodiscard]]
    SharedBuffer detach() const;

//////////////////////////////////////////////////////////////////////////
// Zero-copy and direct-write fast-path methods
//
//  These bypass the virtual IOStream dispatch and avoid per-field memcpy
//  on the read path.  Use them when the caller knows the concrete type is
//  SharedBuffer (or a subclass) and maximum throughput is required.
//
//  read_ptr<T>  / read_array<T> : return a typed pointer DIRECTLY INTO
//  the buffer memory -- no copy, O(1) regardless of sizeof(T).  The caller
//  must not use the pointer after any write that causes buffer reallocation.
//
//  write_pod<T> / write_array<T>: append bytes without going through the
//  virtual write(uint8_t*,uint32_t) dispatch.
//////////////////////////////////////////////////////////////////////////
public:

    /**
     * \brief   Zero-copy scalar read: returns a const pointer into the buffer at the current
     *          read position and advances the cursor by sizeof(T). Returns nullptr if fewer
     *          than sizeof(T) bytes remain. No allocation, no copy.
     *
     * \tparam  T   Trivially-copyable type (POD, struct, enum, etc.).
     * \return  Pointer into the buffer, or nullptr on underflow.
     **/
    template <typename T>
    [[nodiscard]]
    inline const T* read_ptr() noexcept;

    /**
     * \brief   Zero-copy array read: returns a typed pointer to an array of \a count elements
     *          directly in the buffer and advances the cursor by count * sizeof(T). Returns
     *          nullptr if insufficient data remains. No copy.
     *
     * \tparam  T       Trivially-copyable element type.
     * \param   count   Number of elements to expose.
     * \return  Pointer into the buffer, or nullptr on underflow.
     **/
    template <typename T>
    [[nodiscard]]
    inline const T* read_array(uint32_t count) noexcept;

    /**
     * \brief   Direct write of a trivially-copyable value, bypassing virtual IOStream dispatch.
     *          Equivalent to write(reinterpret_cast<const uint8_t*>(&value), sizeof(T)) but
     *          avoids the virtual call.
     *
     * \tparam  T       Trivially-copyable type.
     * \param   value   Value to write.
     * \return  Bytes written (sizeof(T) on success, 0 on failure).
     **/
    template <typename T>
    inline uint32_t write_pod(const T& value) noexcept;

    /**
     * \brief   Direct write of an array of trivially-copyable values as a single memcpy,
     *          bypassing virtual IOStream dispatch.
     *
     * \tparam  T       Trivially-copyable element type.
     * \param   data    Pointer to array data.
     * \param   count   Number of elements.
     * \return  Number of bytes written.
     **/
    template <typename T>
    inline uint32_t write_array(const T* data, uint32_t count) noexcept;

//////////////////////////////////////////////////////////////////////////
// IOStream protected overrides
//////////////////////////////////////////////////////////////////////////
protected:

    /** Returns bytes available to read from the current read position. **/
    [[nodiscard]]
    uint32_t size_readable() const noexcept final;

    /** Returns bytes available to write (capacity minus written data). **/
    [[nodiscard]]
    uint32_t size_writable() const noexcept;

    /**
     * \brief   Returns the address of 'size' bytes at the read position and moves past them; nullptr
     *          if fewer bytes are left.
     **/
    [[nodiscard]]
    const uint8_t* read_view(uint32_t size) const noexcept final;

//////////////////////////////////////////////////////////////////////////
// SharedBuffer protected overrides
//////////////////////////////////////////////////////////////////////////
protected:

    /**
     * \brief   Initializes a buffer and optionally copies existing data.
     *
     * \param[out]  newBuffer   The buffer to initialize; if nullptr, the internal buffer is used.
     * \param       bufLength   The total length of the buffer.
     * \param       makeCopy    If true, copies existing data to the new buffer.
     * \return  Returns the current writing position in the initialized buffer; returns
     *          INVALID_CURSOR_POSITION if the buffer is invalid.
     **/
    uint32_t init_buffer(uint8_t* newBuffer, uint32_t bufLength, bool makeCopy) const noexcept final;

protected:

    /**
     * \brief   Sets dst to be a zero-copy read-only view into this buffer's data area.
     *          Call from derived-class operators that need to expose a sub-range of
     *          this buffer to a plain SharedBuffer without an intermediate copy.
     *
     * \param[out] dst       Target buffer that will receive the view.
     * \param   viewStart    First byte of the view (data-area offset; 0 = payload start).
     * \param   viewEnd      One-past-last byte of the view. Must be > 0; use size_used()
     *                       to expose the entire payload.
     **/
    inline void share_as_view(SharedBuffer& dst, uint32_t viewStart, uint32_t viewEnd) const noexcept;

    /**
     * \brief   Core read: copies up to \a size bytes starting from mPosition
     *          into buf and advances mPosition.
     *
     * \return  Bytes actually copied.
     **/
    uint32_t read_data(uint8_t* buf, uint32_t size) const noexcept;

    /**
     * \brief   Returns the address of 'size' bytes to write at the cursor; nullptr for a view.
     **/
    uint8_t* write_view(uint32_t size) noexcept final;

    /**
     * \brief   Returns a pointer to the readable data at mPosition, or nullptr
     *          when the cursor is at or past the end or the buffer is invalid.
     **/
    [[nodiscard]]
    inline const uint8_t* buffer_to_read() const noexcept;

    /**
     * \brief   Returns a pointer to the writable data at mPosition, or nullptr
     *          when the cursor is at or past the end or the buffer is invalid.
     **/
    [[nodiscard]]
    inline uint8_t* buffer_to_write() noexcept;

    /**
     * \brief   Returns a pointer to the underlying raw buffer.
     **/
    [[nodiscard]]
    inline areg::RawBuffer* byte_buffer() noexcept;

    /**
     * \brief   Returns a read-only pointer to the end of used space in the buffer.
     **/
    [[nodiscard]]
    inline const uint8_t* end_of_buffer() const noexcept;

    /**
     * \brief   Returns a pointer to the end of used space in the buffer.
     **/
    [[nodiscard]]
    inline uint8_t* end_of_buffer() noexcept;

    /**
     * \brief   Returns the header of the buffer object.
     **/
    [[nodiscard]]
    inline areg::BufferHeader* header() noexcept;

    /**
     * \brief   Returns the header of the buffer object.
     **/
    [[nodiscard]]
    inline const areg::BufferHeader* header() const noexcept;

//////////////////////////////////////////////////////////////////////////
// Member variables
//////////////////////////////////////////////////////////////////////////
protected:

    /**
     * \brief   Absolute start of the active view window (inclusive). 0 for non-view buffers.
     *          mBlockSize, mByteBuffer and mPosition are inherited from BufferBase.
     **/
    mutable uint32_t    mViewStart;

    /**
     * \brief   Absolute end of the active view window (exclusive). 0 means no view (use biUsed).
     *          For zero-copy views, mViewEnd = mViewStart + view_length.
     **/
    mutable uint32_t    mViewEnd;
};

//////////////////////////////////////////////////////////////////////////
// SharedBuffer inline implementation
//////////////////////////////////////////////////////////////////////////

inline bool SharedBuffer::operator == (const SharedBuffer& other) const noexcept
{
    return is_equal(other);
}

inline bool SharedBuffer::operator != (const SharedBuffer& other) const noexcept
{
    return !is_equal(other);
}

//////////////////////////////////////////////////////////////////////////
// Cursor overrides
//////////////////////////////////////////////////////////////////////////

//////////////////////////////////////////////////////////////////////////
// OutStream overrides
//////////////////////////////////////////////////////////////////////////

//////////////////////////////////////////////////////////////////////////
// InStream overrides
//////////////////////////////////////////////////////////////////////////

inline void SharedBuffer::invalidate() noexcept
{
    mPosition  = 0u;
    mReadShort = false;
    mViewStart = 0u;
    mViewEnd   = 0u;
    mByteBuffer.reset();
}

inline bool SharedBuffer::is_shared() const noexcept
{
    return is_valid() && (mByteBuffer.use_count() > 1);
}

inline bool SharedBuffer::is_unique() const noexcept
{
    return is_valid() && (mByteBuffer.use_count() == 1);
}

inline bool SharedBuffer::is_owner() const noexcept
{
    return (mViewEnd == 0u);
}

inline bool SharedBuffer::is_view() const noexcept
{
    return (mViewEnd != 0u);
}

inline bool SharedBuffer::is_empty() const noexcept
{
    return !is_valid() || (mByteBuffer->bufHeader.biUsed == 0);
}

inline uint32_t SharedBuffer::size_used() const noexcept
{
    if (!is_valid()) return 0u;
    return (mViewEnd > 0u ? mViewEnd - mViewStart : mByteBuffer->bufHeader.biUsed);
}

inline const uint8_t* SharedBuffer::buffer() const
{
    const areg::RawBuffer* const raw = mByteBuffer.get();
    return (raw != nullptr ? areg::buffer_data_read(raw) + mViewStart : nullptr);
}

inline uint8_t* SharedBuffer::buffer()
{
    areg::RawBuffer* const raw = mByteBuffer.get();
    return (raw != nullptr ? areg::buffer_data_write(raw) + mViewStart : nullptr);
}

inline bool SharedBuffer::is_valid() const noexcept
{
    return (mByteBuffer.get() != nullptr);
}

inline uint32_t SharedBuffer::size_available() const
{
    return (is_valid() ? mByteBuffer->bufHeader.biLength : 0);
}

inline areg::BufferType SharedBuffer::type() const noexcept
{
    return (is_valid() ? mByteBuffer->bufHeader.biBufType : areg::BufferType::Unknown);
}

inline void SharedBuffer::set_size_used(uint32_t newSize) noexcept
{
    if (!is_valid() || is_view() || (newSize > size_available()))
        return;

    mByteBuffer->bufHeader.biUsed = newSize;
    if (mPosition > newSize)
    {
        mPosition = newSize;
    }
}

inline const uint8_t* SharedBuffer::end_of_buffer() const noexcept
{
    return (is_valid() ? buffer() + size_used() : nullptr);
}

inline uint8_t* SharedBuffer::end_of_buffer() noexcept
{
    return (is_valid() ? buffer() + size_used() : nullptr);
}

inline areg::BufferHeader* SharedBuffer::header() noexcept
{
    return (is_valid() ? &(mByteBuffer.get()->bufHeader) : nullptr);
}

inline const areg::BufferHeader* SharedBuffer::header() const noexcept
{
    return (is_valid() ? &(mByteBuffer.get()->bufHeader) : nullptr);
}

inline bool SharedBuffer::is_begin() const noexcept
{
    return !is_valid() || (mPosition == mViewStart);
}

inline bool SharedBuffer::is_end() const noexcept
{
    if (!is_valid())
        return true;

    const uint32_t limit = (mViewEnd > 0u ? mViewEnd : mByteBuffer->bufHeader.biUsed);
    return (mPosition >= limit);
}

inline constexpr uint32_t SharedBuffer::block_size() const noexcept
{
    return mBlockSize;
}

inline const areg::RawBuffer* SharedBuffer::byte_buffer() const noexcept
{
    return mByteBuffer.get();
}

inline const areg::RawBufferPtr& SharedBuffer::share_buffer() const noexcept
{
    return mByteBuffer;
}

inline areg::RawBuffer* SharedBuffer::byte_buffer() noexcept
{
    return mByteBuffer.get();
}

inline void SharedBuffer::share_as_view(SharedBuffer& dst, uint32_t viewStart, uint32_t viewEnd) const noexcept
{
    dst.mByteBuffer = mByteBuffer;
    dst.mViewStart  = viewStart;
    dst.mViewEnd    = viewEnd;
    dst.mPosition   = viewStart;
    dst.mReadShort  = false;
}

inline const uint8_t* SharedBuffer::buffer_to_read() const noexcept
{
    const areg::RawBuffer* const raw = mByteBuffer.get();
    return (raw != nullptr ? areg::buffer_data_read(raw) + mPosition : nullptr);
}

inline uint8_t* SharedBuffer::buffer_to_write() noexcept
{
    areg::RawBuffer* raw = mByteBuffer.get();
    const uint8_t* buf   = areg::buffer_data_read(raw);
    return (raw != nullptr ? const_cast<uint8_t *>(buf) + mPosition : nullptr);
}

//////////////////////////////////////////////////////////////////////////
// IOStream protected overrides
//////////////////////////////////////////////////////////////////////////

/************************************************************************/
// Friend global streaming operators
/************************************************************************/

inline const InStream& operator >> (const InStream& stream, SharedBuffer& input)
{
    if (static_cast<const InStream*>(&stream) != static_cast<const InStream*>(&input))
    {
        stream.read(input);
        input.move_to_begin();
    }

    return stream;
}

inline OutStream& operator << (OutStream& stream, const SharedBuffer& output)
{
    if (static_cast<const OutStream*>(&stream) != static_cast<const OutStream*>(&output))
    {
        stream.write(output);
    }

    return stream;
}

//////////////////////////////////////////////////////////////////////////
// SharedBuffer zero-copy and direct-write template implementations
//////////////////////////////////////////////////////////////////////////

template <typename T>
inline const T* SharedBuffer::read_ptr() noexcept
{
    static_assert(std::is_trivially_copyable_v<T>, "read_ptr<T>() requires trivially-copyable T");
    return read_array<T>(1);
}

template <typename T>
inline const T* SharedBuffer::read_array(uint32_t count) noexcept
{
    static_assert(std::is_trivially_copyable_v<T>, "read_array<T>() requires trivially-copyable T");

    if (count == 0u)
        return nullptr;

    const areg::RawBuffer* const raw = mByteBuffer.get();
    if (raw == nullptr)
    {
        mReadShort = true;
        return nullptr;
    }

    const uint32_t limit = (mViewEnd != 0u ? mViewEnd : raw->bufHeader.biUsed);
    const uint64_t end{ static_cast<uint64_t>(mPosition) + static_cast<uint64_t>(sizeof(T)) * count };
    if (end > limit)
    {
        mReadShort = true;
        return nullptr;
    }

    const T* result = reinterpret_cast<const T*>(buffer_to_read());
    mPosition = static_cast<uint32_t>(end);
    return result;
}

template <typename T>
inline uint32_t SharedBuffer::write_pod(const T& value) noexcept
{
    static_assert(std::is_trivially_copyable_v<T>, "write_pod<T>() requires trivially-copyable T");
    return is_view() ? 0u : write_bytes(reinterpret_cast<const uint8_t*>(&value), static_cast<uint32_t>(sizeof(T)));
}

template <typename T>
inline uint32_t SharedBuffer::write_array(const T* data, uint32_t count) noexcept
{
    static_assert(std::is_trivially_copyable_v<T>, "write_array<T>() requires trivially-copyable T");
    if ((data == nullptr) || (count == 0u) || (count > areg::MAX_BUF_LENGTH / static_cast<uint32_t>(sizeof(T))))
        return 0u;

    return is_view() ? 0u : write_bytes(reinterpret_cast<const uint8_t*>(data), static_cast<uint32_t>(sizeof(T)) * count);
}

template<typename T>
inline std::enable_if_t<std::is_arithmetic_v<T> && !std::is_same_v<T, wchar_t>, SharedBuffer&>
operator << (SharedBuffer& stream, const T& value)
{
    stream.write_pod(value);
    return stream;
}

template<typename T>
inline std::enable_if_t<std::is_arithmetic_v<T> && !std::is_same_v<T, wchar_t>, const SharedBuffer&>
operator >> (const SharedBuffer& stream, T& value)
{
    stream.read(reinterpret_cast<uint8_t*>(&value), sizeof(T));
    return stream;
}

template<>
struct required_size<areg::SharedBuffer>
{
    [[nodiscard]]
    inline uint32_t operator()(const areg::SharedBuffer& buf) const noexcept
    {
        return static_cast<uint32_t>(sizeof(uint32_t)) + buf.size_used();
    }
};
} // namespace areg
#endif  // AREG_BASE_SHAREDBUFFER_HPP
