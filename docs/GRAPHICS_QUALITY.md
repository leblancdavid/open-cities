# Graphics quality and settings-menu plan

## Current state

The game uses Godot 4.6.3's Compatibility renderer. Press **F10** in the game
to cycle **High → Balanced → Low**. A brief label confirms the current preset.
To start in a specific mode, add `--graphics=balanced` or `--graphics=low` to
the game's arguments after Godot's `--` separator.

The existing shared, height-fitted shadow depth and blended cascades remain
unchanged. These prevent tall-building clipping/camera-dependent shadows and
must be preserved independently of quality selection.

High is still the default on a new launch. F10 affects only the current
session; there is no settings menu or saved preference yet.

## Presets

| Preset | Sun-shadow atlas | Requested filter | MSAA |
|---|---:|---|---:|
| Low | 2048 | Low | Off |
| Balanced | 4096 | Low | 2× |
| High | 8192 | High | 4× |

Presets leave shadow distance and caster depth intact. Lower settings trade
sharper shadow and object edges for less rendering work. Frame-rate gains
depend on the GPU, resolution and map.

### Integrated GPU check

On Godot 4.6.3 Compatibility with Radeon RX Vega 10 graphics, a fixed chase-camera
view at 1280×720 with VSync disabled averaged 18.6–19.4 ms per frame on High,
12.0 ms on Balanced, and 11.6 ms on Low. Each sample covered 160 frames after
warm-up. This is a stationary-view comparison; peak load while driving varies.
The live F10 switch passed, with the same bounded native drive passing on all
three presets.

## Implementation phases

1. **Graphics menu and persistence**
   - Add Low / Balanced / High selection, an explanation of the performance tradeoff,
     Apply, Cancel and Restore Defaults. Support mouse and keyboard navigation.
   - Store only explicit user preferences in a versioned `user://` ConfigFile;
     handle missing, malformed or obsolete settings without blocking startup.
   - Load preferences before rendering the world; reapply correctly after scene
     changes. Show pending restart requirements rather than silently ignoring them.
2. **Additional controls after profiling**
   - Consider anti-aliasing, render scale, shadow enable/quality and optional
     visual effects. Only expose features supported by the active renderer.
   - Individual overrides should display Custom, with an obvious preset reset.
     Renderer switching and automatic hardware tuning are separate future work.
   - Quality changes must never regenerate packages, modify reviewed assets,
     change placement/collision or run network/inference jobs.
3. **Validation and performance budgets**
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
