#include "LowCut.h"

#include "base/source/fstreamer.h"
#include "pluginterfaces/vst/ivstparameterchanges.h"
#include "public.sdk/source/main/pluginfactory.h"
#include "public.sdk/source/vst/vstaudioeffect.h"
#include "public.sdk/source/vst/vsteditcontroller.h"

#include <atomic>
#include <cstring>

namespace aemax {
using namespace Steinberg;
using namespace Steinberg::Vst;

const FUID processorID(0xE94BF691, 0x54FA4A4E, 0x87FB09B5, 0xAA8C1250);
const FUID controllerID(0xB74C214B, 0x4FF84B49, 0xBAC059D1, 0xE913D805);

#ifdef __APPLE__
IPlugView* createMacEditor(EditController* controller);
#endif

constexpr uint32 stateMagic = 0x4C434141;
constexpr uint32 stateVersion = 1;
constexpr uint32 defaultState = 49152;

uint32 pack(const Settings& settings) noexcept {
    return encodeTrim(settings.trim) | (settings.cutoff << 17) | (static_cast<uint32>(settings.bypass) << 19);
}

Settings unpack(uint32 state) noexcept {
    return {static_cast<double>(state & 0x1FFFF) / trimScale,
            (state >> 17) & 3, ((state >> 19) & 1) != 0};
}

bool readState(IBStream* input, uint32& state) {
    if (!input) {
        return false;
    }
    IBStreamer stream(input, kLittleEndian);
    uint32 magic = 0;
    uint32 version = 0;
    return stream.readInt32u(magic) && magic == stateMagic
        && stream.readInt32u(version) && version == stateVersion
        && stream.readInt32u(state) && state < (1u << 20) && unpack(state).trim <= 1.0;
}

struct ParameterCursor {
    IParamValueQueue* queue = nullptr;
    int32 index = 0;
    int32 nextOffset = 0;
    double nextValue = 0;
    bool available = false;

    void advance() {
        available = queue && index < queue->getPointCount()
            && queue->getPoint(index++, nextOffset, nextValue) == kResultTrue
            && std::isfinite(nextValue);
        if (available) {
            nextValue = std::clamp(nextValue, 0.0, 1.0);
            if (queue->getParameterId() == Trim) {
                nextValue = encodeTrim(nextValue) / trimScale;
            }
        }
    }

    bool consume(int32 sample, double& value) {
        bool changed = false;
        while (available && nextOffset <= sample) {
            value = nextValue;
            advance();
            changed = true;
        }
        return changed;
    }
};

class Processor final : public AudioEffect {
public:
    Processor() {
        setControllerClass(controllerID);
    }

    static FUnknown* make(void*) {
        return static_cast<IAudioProcessor*>(new Processor);
    }

    tresult PLUGIN_API initialize(FUnknown* context) override {
        const auto result = AudioEffect::initialize(context);
        if (result != kResultTrue) {
            return result;
        }
        addAudioInput(STR16("Input"), SpeakerArr::kStereo);
        addAudioOutput(STR16("Output"), SpeakerArr::kStereo);
        return kResultTrue;
    }

    tresult PLUGIN_API setBusArrangements(SpeakerArrangement* inputs, int32 inputCount,
                                          SpeakerArrangement* outputs, int32 outputCount) override {
        if (inputCount != 1 || outputCount != 1 || inputs[0] != outputs[0]
                || (inputs[0] != SpeakerArr::kMono && inputs[0] != SpeakerArr::kStereo)) {
            return kResultFalse;
        }
        return AudioEffect::setBusArrangements(inputs, inputCount, outputs, outputCount);
    }

    tresult PLUGIN_API setupProcessing(ProcessSetup& setup) override {
        if (!std::isfinite(setup.sampleRate) || setup.sampleRate <= 0.0) {
            return kInvalidArgument;
        }
        for (unsigned index = 0; index < weights.size(); ++index) {
            weights[index] = filterWeight(index, setup.sampleRate);
        }
        transitionFrames = static_cast<unsigned>(std::clamp(std::round(setup.sampleRate * 0.005), 1.0, 48000.0));
        return AudioEffect::setupProcessing(setup);
    }

    tresult PLUGIN_API setProcessing(TBool processing) override {
        if (processing) {
            filter = LowCut {};
        }
        return kResultTrue;
    }

    uint32 PLUGIN_API getLatencySamples() override { return 0; }
    uint32 PLUGIN_API getTailSamples() override { return kInfiniteTail; }

    tresult PLUGIN_API canProcessSampleSize(int32 size) override {
        return size == kSample32 || size == kSample64 ? kResultTrue : kResultFalse;
    }

    tresult PLUGIN_API getState(IBStream* output) override {
        if (!output) {
            return kInvalidArgument;
        }
        IBStreamer stream(output, kLittleEndian);
        return stream.writeInt32u(stateMagic) && stream.writeInt32u(stateVersion)
            && stream.writeInt32u(state.load(std::memory_order_relaxed)) ? kResultTrue : kResultFalse;
    }

    tresult PLUGIN_API setState(IBStream* input) override {
        uint32 loaded = 0;
        if (!readState(input, loaded)) {
            return kResultFalse;
        }
        state.store(loaded, std::memory_order_relaxed);
        return kResultTrue;
    }

    tresult PLUGIN_API process(ProcessData& data) override {
        auto initial = state.load(std::memory_order_relaxed);
        Settings settings = unpack(initial);
        std::array<ParameterCursor, 3> parameters {};
        if (auto* changes = data.inputParameterChanges) {
            for (int32 index = 0; index < changes->getParameterCount(); ++index) {
                if (auto* queue = changes->getParameterData(index); queue && queue->getParameterId() < parameters.size()) {
                    auto& cursor = parameters[queue->getParameterId()];
                    cursor.queue = queue;
                    cursor.advance();
                }
            }
        }
        if (data.numSamples > 0 && data.numInputs > 0 && data.numOutputs > 0) {
            const auto channels = data.inputs[0].numChannels;
            if (channels < 1 || channels > 2 || channels != data.outputs[0].numChannels) {
                return kInvalidArgument;
            }
            if (data.symbolicSampleSize == kSample32) {
                processFrames(data, channels, data.inputs[0].channelBuffers32, data.outputs[0].channelBuffers32,
                              settings, parameters);
            } else if (data.symbolicSampleSize == kSample64) {
                processFrames(data, channels, data.inputs[0].channelBuffers64, data.outputs[0].channelBuffers64,
                              settings, parameters);
            } else {
                return kInvalidArgument;
            }
        }
        applySteps(data.numSamples, settings, parameters);
        parameters[Trim].consume(data.numSamples, settings.trim);
        const auto finalState = pack(settings);
        if (initial != finalState) {
            state.compare_exchange_strong(initial, finalState, std::memory_order_relaxed);
        }
        return kResultTrue;
    }

private:
    static void applySteps(int32 frame, Settings& settings, std::array<ParameterCursor, 3>& parameters) {
        double cutoff = 0;
        if (parameters[Cutoff].consume(frame, cutoff)) {
            settings.cutoff = static_cast<unsigned>(std::llround(cutoff * 3.0));
        }
        double bypass = 0;
        if (parameters[Bypass].consume(frame, bypass)) {
            settings.bypass = bypass >= 0.5;
        }
    }

    template<typename Sample>
    void processFrames(ProcessData& data, int32 channels, Sample** input, Sample** output,
                       Settings& settings, std::array<ParameterCursor, 3>& parameters) {
        auto lastDb = settings.trim;
        auto trim = linearTrim(lastDb);
        int32 previousPoint = -1;
        auto& curve = parameters[Trim];
        const uint64 originalSilence = data.inputs[0].silenceFlags;
        uint64 outputSilence = (1ULL << channels) - 1;
        for (int32 frame = 0; frame < data.numSamples; ++frame) {
            applySteps(frame, settings, parameters);
            if (curve.consume(frame, settings.trim)) {
                previousPoint = frame;
            }
            double normalized = settings.trim;
            if (curve.available && curve.nextOffset > frame) {
                const double amount = static_cast<double>(frame - previousPoint) / (curve.nextOffset - previousPoint);
                normalized += amount * (curve.nextValue - normalized);
            }
            if (normalized != lastDb) {
                lastDb = normalized;
                trim = linearTrim(normalized);
            }
            const auto response = filter.advance(weights[settings.cutoff], settings.bypass, transitionFrames);
            for (int32 channel = 0; channel < channels; ++channel) {
                const auto bit = 1ULL << channel;
                const Sample source = originalSilence & bit ? Sample(0) : input[channel][frame];
                const Sample sample = filter.apply(source, static_cast<unsigned>(channel), response, trim);
                output[channel][frame] = sample;
                if (sample != Sample(0)) {
                    outputSilence &= ~bit;
                }
            }
        }
        data.outputs[0].silenceFlags = outputSilence;
    }

    static_assert(std::atomic<uint32>::is_always_lock_free, "VST parameter state needs lock-free atomics");
    std::atomic<uint32> state {defaultState};
    std::array<double, 4> weights {};
    unsigned transitionFrames = 240;
    LowCut filter;
};

class Controller final : public EditController {
public:
    static FUnknown* make(void*) {
        return static_cast<IEditController*>(new Controller);
    }

    tresult PLUGIN_API setParamNormalized(ParamID tag, ParamValue value) override {
        return std::isfinite(value) ? EditController::setParamNormalized(tag, value) : kInvalidArgument;
    }

#ifdef __APPLE__
    IPlugView* PLUGIN_API createView(FIDString name) override {
        return name && std::strcmp(name, ViewType::kEditor) == 0 ? createMacEditor(this) : nullptr;
    }
#endif

    tresult PLUGIN_API initialize(FUnknown* context) override {
        const auto result = EditController::initialize(context);
        if (result != kResultTrue) {
            return result;
        }
        auto* cutoff = new StringListParameter(STR16("Low Cut"), Cutoff);
        cutoff->appendString(STR16("Off"));
        cutoff->appendString(STR16("35 Hz"));
        cutoff->appendString(STR16("70 Hz"));
        cutoff->appendString(STR16("100 Hz"));
        parameters.addParameter(cutoff);
        parameters.addParameter(new RangeParameter(STR16("Output Trim"), Trim, STR16("dB"), -18, 6, 0));
        parameters.addParameter(STR16("Bypass"), nullptr, 1, 0,
                                ParameterInfo::kCanAutomate | ParameterInfo::kIsBypass, Bypass);
        return kResultTrue;
    }

    tresult PLUGIN_API setComponentState(IBStream* input) override {
        uint32 loaded = 0;
        if (!readState(input, loaded)) {
            return kResultFalse;
        }
        const auto settings = unpack(loaded);
        setParamNormalized(Trim, settings.trim);
        setParamNormalized(Cutoff, settings.cutoff / 3.0);
        setParamNormalized(Bypass, settings.bypass ? 1.0 : 0.0);
        return kResultTrue;
    }
};
} // namespace aemax

using namespace Steinberg;
using namespace Steinberg::Vst;

BEGIN_FACTORY_DEF("AudioEnhancerMAX", "https://www.fabriziodegni.com/AudioEnhancerMAX", "")
DEF_CLASS2(INLINE_UID_FROM_FUID(aemax::processorID), PClassInfo::kManyInstances,
           kVstAudioEffectClass, "AudioEnhancerMAX Low Cut", 0, PlugType::kFxEQ,
           AEMAX_PLUGIN_VERSION, kVstVersionString, aemax::Processor::make)
DEF_CLASS2(INLINE_UID_FROM_FUID(aemax::controllerID), PClassInfo::kManyInstances,
           kVstComponentControllerClass, "AudioEnhancerMAX Low Cut Controller", 0, "",
           AEMAX_PLUGIN_VERSION, kVstVersionString, aemax::Controller::make)
END_FACTORY
