#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>

namespace aemax {

enum Parameter : std::uint32_t { Trim = 0, Cutoff = 1, Bypass = 2 };
constexpr std::array<double, 4> cutoffHz = {0, 35, 70, 100};

struct Settings {
    double trim = 0.75;
    unsigned cutoff = 0;
    bool bypass = false;
};

struct LowCut {
    std::array<double, 2> low {};

    template<typename Sample>
    Sample apply(Sample input, unsigned channel, double weight, double trim, bool bypass) noexcept {
        if (weight == 0) {
            low[channel] = 0;
        } else {
            low[channel] += weight * (input - low[channel]);
            if (std::abs(low[channel]) < 1e-30) {
                low[channel] = 0;
            }
        }
        return bypass ? input : static_cast<Sample>((input - low[channel]) * trim);
    }
};

inline double filterWeight(unsigned position, double sampleRate) noexcept {
    return -std::expm1(-6.283185307179586 * cutoffHz[position] / sampleRate);
}

constexpr double trimScale = 65536.0;

inline std::uint32_t encodeTrim(double normalized) noexcept {
    return static_cast<std::uint32_t>(std::llround(normalized * trimScale));
}

inline double linearTrim(double normalized) noexcept {
    const double db = -18.0 + 24.0 * normalized;
    return std::pow(10.0, db / 20.0);
}

} // namespace aemax
