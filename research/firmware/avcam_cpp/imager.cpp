#include "firmware.hpp"
namespace avcam {

// @fw 637aac18
Word imagerSlot(Memory& m) {
    return m.read(0x64638120 + 0x17c);
}

// @fw 63d2a620
Word supportsMode(Memory& m, Word slot, Word mode) {
    Word driver = m.read(slot);
    Word method = m.read(m.read(driver) + 0xec);
    return invoke(m, method, {driver, mode});
}

// @fw 63d2ad5c
Word modeCount(Memory& m, Word provider) {
    return m.read(provider + 4);
}

// @fw 63d2ad60
Word modeList(Memory& m, Word provider) {
    return m.read(provider + 8);
}

// @fw 63d2abf0
Word findMode(Memory& m, Word /*context*/, Word mode, Word list, Word count) {
    for (Word i = 0; i < count; ++i)
        if (m.read(list + 4*i) == mode) return i & 255;
    return 0xff;
}

// @fw 63d2ae04
Word imx284SupportsMode(Memory& m, Word driver, Word mode) {
    Word provider = m.read(driver + 0x284);
    Word list = modeList(m, provider);
    return findMode(m, driver + 0x1c, mode, list, modeCount(m, provider)) != 0xff;
}
}
