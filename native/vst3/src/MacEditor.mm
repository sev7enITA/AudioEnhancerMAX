#import <AppKit/AppKit.h>

#include "LowCut.h"
#include "public.sdk/source/vst/vsteditcontroller.h"

#include <cstring>

using namespace Steinberg;
using namespace Steinberg::Vst;

@interface AEMAXLowCutControls : NSView
- (instancetype)initWithController:(EditController*)controller;
- (void)refreshFromController;
- (void)detachController;
@end

@implementation AEMAXLowCutControls {
    EditController* _controller;
    NSPopUpButton* _cutoff;
    NSSlider* _trim;
    NSTextField* _trimValue;
    NSButton* _bypass;
}

- (instancetype)initWithController:(EditController*)controller {
    self = [super initWithFrame:NSMakeRect(0, 0, 352, 130)];
    if (!self) {
        return nil;
    }

    _controller = controller;
    NSTextField* cutoffLabel = [NSTextField labelWithString:@"Low Cut"];
    cutoffLabel.frame = NSMakeRect(18, 93, 92, 22);
    [self addSubview:cutoffLabel];
    _cutoff = [[NSPopUpButton alloc] initWithFrame:NSMakeRect(110, 90, 222, 27) pullsDown:NO];
    [_cutoff addItemsWithTitles:@[@"Off", @"35 Hz", @"70 Hz", @"100 Hz"]];
    [_cutoff setAccessibilityLabel:@"Low Cut"];
    _cutoff.target = self;
    _cutoff.action = @selector(changeCutoff:);
    [self addSubview:_cutoff];

    NSTextField* trimLabel = [NSTextField labelWithString:@"Output Trim"];
    trimLabel.frame = NSMakeRect(18, 54, 92, 22);
    [self addSubview:trimLabel];
    _trim = [NSSlider sliderWithValue:0 minValue:-18 maxValue:6 target:self action:@selector(changeTrim:)];
    _trim.frame = NSMakeRect(112, 52, 148, 25);
    _trim.continuous = NO;
    _trim.numberOfTickMarks = 25;
    _trim.allowsTickMarkValuesOnly = YES;
    [_trim setAccessibilityLabel:@"Output Trim"];
    [_trim setAccessibilityHelp:@"Output gain in decibels"];
    [self addSubview:_trim];

    _trimValue = [NSTextField labelWithString:@""];
    _trimValue.frame = NSMakeRect(264, 54, 69, 22);
    _trimValue.alignment = NSTextAlignmentRight;
    [self addSubview:_trimValue];

    _bypass = [NSButton checkboxWithTitle:@"Bypass" target:self action:@selector(changeBypass:)];
    _bypass.frame = NSMakeRect(18, 15, 155, 22);
    [self addSubview:_bypass];
    _cutoff.nextKeyView = _trim;
    _trim.nextKeyView = _bypass;
    [self refreshFromController];
    return self;
}

- (BOOL)isOpaque {
    return YES;
}

- (void)drawRect:(NSRect)dirtyRect {
    [[NSColor.windowBackgroundColor colorWithAlphaComponent:1.0] setFill];
    NSRectFill(dirtyRect);
}

- (void)viewDidChangeEffectiveAppearance {
    [super viewDidChangeEffectiveAppearance];
    [self setNeedsDisplay:YES];
}

- (void)refreshFromController {
    if (!_controller) {
        return;
    }
    const auto index = std::llround(_controller->getParamNormalized(aemax::Cutoff) * 3);
    const auto db = _controller->normalizedParamToPlain(aemax::Trim, _controller->getParamNormalized(aemax::Trim));
    [_cutoff selectItemAtIndex:index];
    _trim.doubleValue = db;
    _trimValue.stringValue = [NSString localizedStringWithFormat:@"%+.1f dB", db];
    _bypass.state = _controller->getParamNormalized(aemax::Bypass) >= 0.5
        ? NSControlStateValueOn : NSControlStateValueOff;
}

- (void)detachController {
    _controller = nullptr;
}

- (void)commitParameter:(ParamID)tag value:(ParamValue)value {
    if (!_controller || _controller->getParamNormalized(tag) == value) {
        return;
    }
    _controller->beginEdit(tag);
    _controller->setParamNormalized(tag, value);
    _controller->performEdit(tag, value);
    _controller->endEdit(tag);
    [self refreshFromController];
}

- (void)changeCutoff:(NSPopUpButton*)sender {
    [self commitParameter:aemax::Cutoff value:sender.indexOfSelectedItem / 3.0];
}

- (void)changeTrim:(NSSlider*)sender {
    if (_controller) {
        [self commitParameter:aemax::Trim value:_controller->plainParamToNormalized(aemax::Trim, sender.doubleValue)];
    }
}

- (void)changeBypass:(NSButton*)sender {
    [self commitParameter:aemax::Bypass value:sender.state == NSControlStateValueOn ? 1.0 : 0.0];
}
@end

namespace aemax {
namespace {

ViewRect editorSize(0, 0, 352, 130);

class MacEditor final : public EditorView {
public:
    explicit MacEditor(EditController* controller) : EditorView(controller, &editorSize) {}

    ~MacEditor() override {
        if (isAttached()) {
            removed();
        }
    }

    tresult PLUGIN_API isPlatformTypeSupported(FIDString platform) override {
        return platform && std::strcmp(platform, kPlatformTypeNSView) == 0 ? kResultTrue : kResultFalse;
    }

    tresult PLUGIN_API attached(void* parent, FIDString platform) override {
        if (!parent || isAttached() || isPlatformTypeSupported(platform) != kResultTrue || !NSThread.isMainThread) {
            return kInvalidArgument;
        }
        controls = [[AEMAXLowCutControls alloc] initWithController:getController()];
        [(__bridge NSView*)parent addSubview:controls];
        for (const auto tag : {Cutoff, Trim, Bypass}) {
            if (auto* parameter = getController()->getParameterObject(tag)) {
                parameter->addDependent(this);
            }
        }
        return EditorView::attached(parent, platform);
    }

    tresult PLUGIN_API removed() override {
        if (!isAttached()) {
            return kResultFalse;
        }
        for (const auto tag : {Cutoff, Trim, Bypass}) {
            if (auto* parameter = getController()->getParameterObject(tag)) {
                parameter->removeDependent(this);
            }
        }
        [controls detachController];
        [controls removeFromSuperview];
        controls = nil;
        return EditorView::removed();
    }

    void PLUGIN_API update(FUnknown*, int32 message) override {
        if (message == kChanged && NSThread.isMainThread) {
            [controls refreshFromController];
        }
    }

private:
    AEMAXLowCutControls* controls = nil;
};

} // namespace

IPlugView* createMacEditor(EditController* controller) {
    return new MacEditor(controller);
}
} // namespace aemax
