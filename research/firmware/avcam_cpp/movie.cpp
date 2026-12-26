#include "firmware.hpp"
namespace avcam {

// @fw 639283a8
Word selectMovie24(Memory& m, Word alternate, Word preferB5, Word format, Word variant) {
    auto has = [&](Word mode) { return supportsMode(m, imagerSlot(m), mode); };
    bool uhd = format == 4;
    if (variant == 1 || variant == 2) {
        Word special = variant == 1 ? (uhd ? 0xad : 0x6d) : 0x6e;
        if ((variant == 1 || !uhd) && has(special)) return special;
        invoke(m, 0x6396f8c4, {0x63f6d1f9, 0x63f89992, variant == 1 ? 0x2d3u : 0x2e1u});
    }
    if (alternate) {
        if (!uhd) return 0x33;
        if (has(0x4d)) return 0x4d;
        return has(0x1f) ? 0x1f : 0x33;
    }
    if (m.byte(0x644b7306 + 0x21)) return 0x1f;
    if (uhd) {
        if (preferB5 && has(0xb5)) return 0xb5;
        if (has(0x1f)) return 0x1f;
    }
    Word fallback = preferB5 ? 0xb3 : 0x19;
    return has(fallback) ? fallback : 7;
}

// @fw 63d1dada
Word imageDefaults(Memory& m, Word mode, Word out) {
    Word flags = m.byte(out) & ~6u;
    Word kind = 0, ok = 1;
    switch (mode) {
    case 0x13: case 0x1f: case 0x46: case 0x89: case 0xb4: case 0xb5:
        flags |= 6;
        kind = 0x1b;
        break;
    case 0xa: case 0xb: case 0x2f: case 0x37: case 0x4e: case 0x66: case 0x68:
        kind = 1;
        break;
    case 1: case 3: case 5: case 7: case 8: case 0xf: case 0x12:
    case 0x44: case 0xb2: case 0xb3:
        break;
    default: ok = 0;
    }
    m.store8(out, flags);
    m.store8(out+1, kind);
    return ok;
}

// @fw 637716ac
Word splitDefault(Memory& m, Word mode, Word a, Word b) {
    if (a == b && a <= 1) return 1;
    // Native function uses a zeroed two-byte local. Use local storage via a view.
    struct Local : Memory {
        std::uint8_t bytes[2]{};
        Word byte(Word p) override { return bytes[p]; }
        void store8(Word p, std::uint8_t v) override { bytes[p] = v; }
    } tmp;
    if (imageDefaults(tmp, mode, 0)) return (tmp.byte(0) >> 2) & 1;
    invoke(m, 0x6396f8c4, {0x63f5bedc, mode});
    return 0;
}

// @fw 63923408
Word splitCountCode(Memory& m, Word mode, Word format, Word disable) {
    if (disable) return 0;
    if (m.byte(0x643bf438 + 0x10) == 2) return 1;
    if (!splitDefault(m, mode, 2, 2)) return 0;
    return format == 4 ? 2 : 1;
}

// @fw 63923d1c partial
Word buildMovieRecord(Memory& m, Word ctx, Word initial, Word arg2, Word arg3, Word arg4, Word alternate, Word arg6, Word arg7, Word out) {
    Word cfg = m.read(ctx + 0xc);
    if (((m.byte(cfg + 0x6a6) >> 2) & 31) != 7 || m.byte(cfg + 0x48) ||
        m.read(cfg + 0x1c) != 3 || m.byte(cfg + 0x70) || alternate || arg4 || arg6 || arg7)
        throw std::logic_error("unrecovered ModeControl branch");
    Word format = m.read(cfg + 0x28);
    Word mode = selectMovie24(m, alternate, m.byte(m.read(ctx + 0x34) + 0xb5),
                              format, m.read(cfg + 0x58));
    Word split = splitCountCode(m, mode, format, m.byte(m.read(ctx + 0x5c) + 0x5d));
    Word callback = m.read(0x64638120 + (split ? 0x1960 : 0x1008));
    // Only the three observed output fields. Later override paths are omitted.
    m.write(out, mode);
    m.write(out + 0xc, split);
    m.write(out + 0x24, callback);
    return 0; // Synthetic completion for this projection.
}
}
