cmake_minimum_required(VERSION 3.25)
project(AEMAXLowCut VERSION 0.1.2 LANGUAGES C CXX)
if(APPLE)
    enable_language(OBJCXX)
endif()

set(VST3_SDK_DIR "" CACHE PATH "Local checkout of Steinberg VST3 SDK v3.8.1_build_84")
if(NOT EXISTS "${VST3_SDK_DIR}/CMakeLists.txt")
    message(FATAL_ERROR "Set VST3_SDK_DIR to the local, pinned VST3 SDK checkout.")
endif()

set(SMTG_CREATE_PLUGIN_LINK OFF CACHE BOOL "" FORCE)
set(SMTG_ENABLE_VSTGUI_SUPPORT OFF CACHE BOOL "" FORCE)
set(SMTG_ENABLE_VST3_PLUGIN_EXAMPLES OFF CACHE BOOL "" FORCE)
set(SMTG_ENABLE_VST3_HOSTING_EXAMPLES ON CACHE BOOL "" FORCE)
set(SMTG_RUN_VST_VALIDATOR OFF CACHE BOOL "" FORCE)

list(APPEND CMAKE_MODULE_PATH "${VST3_SDK_DIR}/cmake/modules")
add_subdirectory("${VST3_SDK_DIR}" vst3sdk)

set(public_sdk_SOURCE_DIR "${VST3_SDK_DIR}/public.sdk")
set(plugin aemax-low-cut)
smtg_add_vst3plugin(${plugin} PACKAGE_NAME "AudioEnhancerMAX Low Cut" SOURCES_LIST src/Plugin.cpp src/LowCut.h)
target_compile_features(${plugin} PRIVATE cxx_std_17)
target_link_libraries(${plugin} PRIVATE sdk)
target_compile_definitions(${plugin} PRIVATE AEMAX_PLUGIN_VERSION="${PROJECT_VERSION}")
smtg_target_add_plugin_resources(${plugin} RESOURCES "${VST3_SDK_DIR}/LICENSE.txt")
add_executable(aemax-low-cut-dsp-test EXCLUDE_FROM_ALL tests/dsp_transition.cpp)
target_compile_features(aemax-low-cut-dsp-test PRIVATE cxx_std_17)
target_compile_options(aemax-low-cut-dsp-test PRIVATE $<$<CXX_COMPILER_ID:AppleClang,Clang,GNU>:-UNDEBUG>
                                                       $<$<CXX_COMPILER_ID:MSVC>:/UNDEBUG>)
if(APPLE)
    find_library(AEMAX_APPKIT AppKit REQUIRED)
    target_sources(${plugin} PRIVATE src/MacEditor.mm)
    set_source_files_properties(src/MacEditor.mm PROPERTIES COMPILE_OPTIONS "-fobjc-arc")
    target_link_libraries(${plugin} PRIVATE "${AEMAX_APPKIT}")
    set(bundle_id "com.fabriziodegni.audioenhancermax.vst3.lowcut")
    smtg_target_set_bundle(${plugin} BUNDLE_IDENTIFIER "${bundle_id}" COMPANY_NAME "AudioEnhancerMAX")
    set_target_properties(${plugin} PROPERTIES
        MACOSX_BUNDLE_INFO_PLIST "${CMAKE_CURRENT_SOURCE_DIR}/macos/Info.plist.in"
        MACOSX_BUNDLE_GUI_IDENTIFIER "${bundle_id}"
        MACOSX_BUNDLE_SHORT_VERSION_STRING "${PROJECT_VERSION}"
        MACOSX_BUNDLE_BUNDLE_VERSION "3"
    )
endif()
