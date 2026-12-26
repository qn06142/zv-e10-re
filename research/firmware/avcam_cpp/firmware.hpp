#pragma once
#include <cstdint>
#include <initializer_list>
#include <stdexcept>

namespace avcam {
using Word = std::uint32_t;
using Args = std::initializer_list<Word>;

// All pointers are camera addresses. No host pointer casts or live MMIO.
struct Memory {
    virtual ~Memory() = default;
    virtual Word byte(Word address) = 0;
    virtual void store8(Word address, std::uint8_t value) = 0;
    Word read(Word p) {
        Word value = 0;
        for (Word i = 0; i < 4; ++i) value |= byte(p+i) << (8*i);
        return value;
    }
    void write(Word p, Word value) {
        for (Word i = 0; i < 4; ++i) store8(p+i, value >> (8*i));
    }
    virtual Word unresolved(Word target, Args) { throw Missing{target}; }
    struct Missing { Word target; };
};
Word invoke(Memory& m, Word address, Args args);
#include "symbols.inc"
}
