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

struct Ramp {
    double value = 0;
    double target = 0;
    double increment = 0;
    unsigned remaining = 0;

    void reset(double next) noexcept {
        value = target = next;
        remaining = 0;
    }

    void aim(double next, unsigned frames) noexcept {
        if (next != target) {
            target = next;
            increment = (next - value) / frames;
            remaining = frames;
        }
    }

    double step() noexcept {
        if (remaining) {
            --remaining;
            value = remaining ? value + increment : target;
        }
        return value;
    }
};

struct LowCut {
    struct Gains {
        double weight;
        double filterMix;
        double bypassMix;
    };

    Gains advance(double weight, bool bypass, unsigned transitionFrames) noexcept {
        const auto wet = weight == 0 ? 0.0 : 1.0;
        const auto dry = bypass ? 1.0 : 0.0;
        if (!primed) {
            coefficient.reset(weight);
            filterMix.reset(wet);
            bypassMix.reset(dry);
            primed = true;
        }
        coefficient.aim(weight, transitionFrames);
        filterMix.aim(wet, transitionFrames);
        bypassMix.aim(dry, transitionFrames);
        return {coefficient.step(), filterMix.step(), bypassMix.step()};
    }

    template<typename Sample>
    Sample apply(Sample input, unsigned channel, Gains gains, double trim) noexcept {
        if (gains.weight == 0) {
            low[channel] = 0;
        } else {
            low[channel] += gains.weight * (input - low[channel]);
            if (std::abs(low[channel]) < 1e-30) {
                low[channel] = 0;
            }
        }
        if (gains.bypassMix >= 1.0) {
            return input;
        }
        const auto filtered = (input - gains.filterMix * low[channel]) * trim;
        return static_cast<Sample>(gains.bypassMix == 0
            ? filtered : filtered + gains.bypassMix * (input - filtered));
    }

private:
    std::array<double, 2> low {};
    Ramp coefficient;
    Ramp filterMix;
    Ramp bypassMix;
    bool primed = false;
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
