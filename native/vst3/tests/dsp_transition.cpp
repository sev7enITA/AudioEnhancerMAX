#include "../src/LowCut.h"

#include <cassert>
#include <cmath>
#include <cstdio>

namespace {
void checkTransitions(double sampleRate) {
    const auto frames = static_cast<unsigned>(std::round(sampleRate * .005));
    const auto cutoff = aemax::filterWeight(2, sampleRate);
    aemax::LowCut filter;
    constexpr double input = 0.5;

    auto active = filter.advance(cutoff, false, frames);
    assert(active.weight == cutoff && active.filterMix == 1 && active.bypassMix == 0);
    auto previous = filter.apply(input, 0, active, 1);
    assert(std::abs(previous - (input - cutoff * input)) < 1e-14);
    for (unsigned index = 1; index < static_cast<unsigned>(sampleRate); ++index) {
        previous = filter.apply(input, 0, filter.advance(cutoff, false, frames), 1);
    }

    const auto bypassStart = filter.advance(cutoff, true, frames);
    assert(std::abs(bypassStart.bypassMix - 1.0 / frames) < 1e-15);
    auto current = filter.apply(input, 0, bypassStart, 1);
    assert(current > previous && current < input);
    for (unsigned index = 1; index < frames; ++index) {
        previous = current;
        current = filter.apply(input, 0, filter.advance(cutoff, true, frames), 1);
        assert(current >= previous);
    }
    assert(current == input);

    auto filteredAgain = filter.advance(cutoff, false, frames);
    assert(filteredAgain.bypassMix < 1);
    const auto newCutoff = aemax::filterWeight(3, sampleRate);
    auto changing = filter.advance(newCutoff, false, frames);
    assert(changing.weight > cutoff && changing.weight < newCutoff);
    for (unsigned index = 1; index < frames; ++index) {
        changing = filter.advance(newCutoff, false, frames);
    }
    assert(changing.weight == newCutoff && changing.bypassMix == 0);

    for (unsigned index = 0; index < frames; ++index) {
        active = filter.advance(0, false, frames);
        filter.apply(input, 0, active, 1);
    }
    assert(active.weight == 0 && active.filterMix == 0);
    assert(std::signbit(filter.apply(-0.0, 0, active, 1)));
}
} // namespace

int main() {
    for (const auto rate : {44100.0, 48000.0, 96000.0}) {
        checkTransitions(rate);
        std::printf("PASS fixed playback and 5 ms bypass/cutoff transitions at %.0f Hz\n", rate);
    }
}
