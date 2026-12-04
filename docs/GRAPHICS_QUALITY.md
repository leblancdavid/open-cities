# Graphics quality and settings-menu plan

## Current state

The game uses Godot 4.6.3's Compatibility renderer. `project.godot` now
sets directional (sun) shadow resolution to **8192** (previously the engine
default, 4096) and soft-shadow filter quality to **High** (4, previously Low).
The goal is less visible stair-stepping without changing lighting, city assets,
collision or shadow coverage. Higher resolution and filtering cost GPU memory
and rendering time; performance across lower-end hardware is not yet measured.

The existing shared, height-fitted shadow depth and blended cascades remain
unchanged. These prevent tall-building clipping/camera-dependent shadows and
must be preserved independently of quality selection.

There is **no graphics menu, preset selector or saved quality preference yet**.
These are desktop defaults, not a claim of tested mobile support.

## Proposed presets

Starting values for implementation and profiling, not final hardware guarantees:

| Preset | Sun-shadow atlas | Filter |
|---|---:|---|
| Low | 2048 | Low |
| Medium | 4096 | Low |
| High | 8192 | High |

Keep High as the initial selection to preserve the current appearance; provide
an easy way to choose Medium or Low. Confirm that default during hardware testing.
Do not shorten shadow distance or alter caster depth just to meet a preset:
those settings protect scene correctness.

## Implementation phases

1. **Shared settings service and preset data**
   - Define versioned presets in shared `config/` data and a single controller
     in `game/`. Validate names, values and hardware limits.
   - Apply quality globally, independently of the selected city. City atmosphere
     still owns sun color/energy and other artistic presentation choices.
   - Check actual Compatibility-renderer support: use RenderingServer runtime
     APIs where supported; clearly label any setting that requires a restart.
     Merely writing ProjectSettings does not guarantee a live renderer change.
   - Fall back safely when a requested resolution is unsupported.
2. **Graphics menu and persistence**
   - Add Low / Medium / High selection, an explanation of the performance tradeoff,
     Apply, Cancel and Restore Defaults. Support mouse and keyboard navigation.
   - Store only explicit user preferences in a versioned `user://` ConfigFile;
     handle missing, malformed or obsolete settings without blocking startup.
   - Load preferences before rendering the world; reapply correctly after scene
     changes. Show pending restart requirements rather than silently ignoring them.
3. **Additional controls after profiling**
   - Consider anti-aliasing, render scale, shadow enable/quality and optional
     visual effects. Only expose features supported by the active renderer.
   - Individual overrides should display Custom, with an obvious preset reset.
     Renderer switching and automatic hardware tuning are separate future work.
   - Quality changes must never regenerate packages, modify reviewed assets,
     change placement/collision or run network/inference jobs.
4. **Validation and performance budgets**
   - Test preset mapping, validation/fallbacks, persistence/migration, cancel/reset,
     startup and scene-switch behavior.
   - Run native Godot import, integration and driving checks for each preset.
     Keep the synthetic tall-caster regression passing at every quality level.
   - Compare identical cameras at fixed resolution with vegetation/animation
     clocks frozen. Review diagonal edges, fine foliage, cascade transitions,
     moving-camera shimmer, tall casters and shadow attachment to buildings.
   - Measure GPU frame time and memory on integrated and discrete GPUs, recording
     resolution, renderer, hardware and effective settings. Set budgets from those
     results, not preset names. Report unsupported controls and baseline warnings.

## Shadow-change verification

Godot 4.6.3 Compatibility on an NVIDIA RTX 4070:

- Fixed-camera before/after captures saved locally in
  `work/shadow_smoothing_before/` and `work/shadow_smoothing_after/`.
  The probe freezes vegetation time.
- Height-fitted variant: 96 observations, zero incorrect classifications and
  zero camera-dependent samples both before and after.
- The deliberately broken old-depth control still reports 14 errors and seven
  camera-dependent samples; the quality change is not a replacement for depth fitting.
- All 373 Python tests, native Godot import and synthetic demo driving check passed.
- The probe now records shadow-filter quality alongside atlas resolution.

This verifies regression safety on one GPU, not a performance budget or exhaustive
visual coverage. Mobile and low-end hardware profiling remain outstanding.
