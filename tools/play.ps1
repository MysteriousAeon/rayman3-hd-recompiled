<#
.SYNOPSIS
    Launch the native Rayman 3 HD build for a human playtest: visible window, real keyboard and controller.

.DESCRIPTION
    Starts r3hd.exe with the M8 playtest profile (R3HD_PLAY): no hidden mode, no scheduled input, no
    game-derived dumps, no per-key trace. Everything the session writes stays under private/play/:
      profiles/<Profile>/user   persistent profile and save data (never deleted by this script)
      cache                     shader cache
      sessions/<timestamp>      runtime.log, m2_faults.log, crash record, session.json
    See reports/milestone8/PLAYTEST.md for controls and what to report.

    Licence mode (D-032, reports/milestone9/REPORT.md):
      -License full    default, and the default of r3hd.exe itself (user decision, D-032: the game files are
                       assumed legally obtained). The host sets license_mask=1 (bit 0 only, the bit the title
                       tests); the title runs as the full version and saves under the profile directory. This
                       is a runtime compatibility setting; nothing verifies ownership or any Xbox Live
                       entitlement.
      -License trial   sets R3HD_TRIAL for this launch: the runtime reports mask 0 and the title runs as its
                       trial (trailer at start-up, "Unlock Full Game", Load and Album dimmed, no saving).
    The mode is printed at launch and recorded in session.json. license_mask is refused in -ExtraArgs.

    Rendering resolution (D-042, reports/milestone15/REPORT.md):
      -RenderScale auto   default. The title renders a 1280x720 image; the host renderer draws it N times larger
                          along each axis (render targets, depth, viewports, resolves) and the title still sees
                          1280x720. auto picks the smallest N (up to 3) whose image covers the 16:9 picture shown
                          on the target, not the black bars beside or above it: the display mode in -Fullscreen
                          (2560x1440 -> 2, i.e. a native 2560x1440 3D image; 2560x1600 -> 2 for its 2560x1440
                          picture), the window size otherwise (1280x720 window -> 1).
      -RenderScale 1      original resolution (1280x720, stretched to the window): the compatibility mode.
      -RenderScale 2|3    2560x1440 or 3840x2160 internal image, whatever the window size.
    The choice is printed at launch and recorded in launch.json / session.json. resolution_scale and
    draw_resolution_scale_x / _y are refused in -ExtraArgs.

    Display mode (M30, D-067): -Display windowed (default) | fullscreen; -Fullscreen is the same as
    -Display fullscreen. Like the rendering resolution, cursor and save clock it is a preference that an
    installation's settings.json may hold (the Settings launcher saves it); a parameter named here wins.

    Window size and diagnostics (M31, D-068): -WindowSize auto|1280x720|1600x900|1920x1080|2560x1440 (physical
    pixels, windowed only, fitted to the primary display) and -Diagnostics standard|detailed. Both are preferences
    of settings.json as well. Standard keeps at most two rotated runtime logs, samples repetitive known runtime
    lines, and in an installed home removes session folders beyond the 10 newest (never save_history).

    Game language (D-136): -GameLanguage en|fr|es|it|de selects native text, subtitles and voices next launch.
    Turkish and current PT-BR translation mods need English (en). Settings/interface language is independent.

    Automated agents must not start the visible window: only -DryRun and -Collect are unattended-safe.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\play.ps1
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\play.ps1 -Fullscreen
    Borderless fullscreen at the desktop resolution; on a 2560x1440 display the 3D image is rendered at 2560x1440.
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\play.ps1 -Fullscreen -RenderScale 1
    Fullscreen at the original 1280x720 rendering resolution (stretched), for comparison.
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\play.ps1 -Fullscreen -Profile second
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\play.ps1 -License trial
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\play.ps1 -Collect
#>
param(
    [string]$Profile = 'default',
    [ValidateSet('trial', 'full')][string]$License = 'full',
    [switch]$Fullscreen,
    # M30 (D-067): the display mode as a registry setting (a preference kept in settings.json). -Fullscreen is the
    # same as -Display fullscreen and, like any parameter named on the command line, wins over the saved choice.
    [ValidateSet('windowed', 'fullscreen')][string]$Display = 'windowed',
    # M31 (D-068): the window's client size in physical pixels (windowed only). auto = the runtime's 1280x720 window
    # scaled by the Windows display scaling, as before. A size is converted to the logical size the runtime takes
    # (it multiplies by the scaling) and reduced to the largest that fits the primary display's work area. It never
    # changes the guest video mode (m31_runtime_patch.py) or the rendering resolution. -Width / -Height (logical
    # pixels, developer use) win over it.
    [ValidateSet('auto', '1280x720', '1280x800', '1600x900', '1920x1080', '1920x1200', '2560x1440', '2560x1600', '1720x720', '2560x720', '2560x1080', '3440x1440')][string]$WindowSize = 'auto',
    [ValidateSet('auto', '1', '1.5', '2', '3')][string]$RenderScale = 'auto',
    # M31 (D-068): 'standard' bounds what a session records: at most two rotated runtime logs (5 MB each) beside the
    # current one, repetitive known runtime lines sampled (R3HD_PLAY sessions), and in an installed home the 10
    # newest session folders (save_history is never touched). 'detailed' = the M30 behaviour (20 rotations, every
    # line); the session count limit of an installed home still applies.
    [ValidateSet('standard', 'detailed')][string]$Diagnostics = 'standard',
    [ValidateSet('off', 'on')][string]$DiscordPresence = 'on',
    [ValidateSet('auto', 'xbox', 'playstation')][string]$ButtonPrompts = 'auto',
    # D-102 / D-105: DualSense light bar by world and power-up, and a gentle R2 resistance armed in gameplay;
    # both off by default, independent of each other and of the presets; a non-DualSense pad is never written.
    # D-108: the resistance force in percent of the D-105 force (0 = no resistance, the trigger cleared); read once at
    # game start. A new installation's Settings store both options on (the parameter defaults stay the vanilla column).
    [ValidateSet('off', 'on')][string]$DualSenseLight = 'off',
    [ValidateSet('off', 'on')][string]$DualSenseTrigger = 'off',
    [ValidateRange(0, 100)][int]$DualSenseTriggerStrength = 30,
    # D-141: optional controller-speaker effect for a USB DualSense (off by default; volume in percent, read once at game start).
    [ValidateSet('off', 'on')][string]$DualSenseSpeaker = 'off',
    [ValidateRange(0, 100)][int]$DualSenseSpeakerVolume = 50,
    # D-138: native mouse controls, off by default and independent of the presets. MouseCamera turns the camera with the
    # mouse (--mnk_mouse; the legacy -Mouse switch below is the same as -MouseCamera on); MouseSensitivity is a percent,
    # 50 = the runtime's default sensitivity 1.0 (--mnk_sensitivity = 2 ** ((percent - 50) / 25)); MouseButtons lets the
    # mouse buttons assigned in the keyboard map act in gameplay (--mnk_mouse_buttons).
    [ValidateSet('off', 'on')][string]$MouseCamera = 'off',
    [ValidateRange(1, 100)][int]$MouseSensitivity = 50,
    [ValidateSet('off', 'on')][string]$MouseButtons = 'off',
    # G6-P205 (D-432): controller stick deadzones (percent of full deflection, 30 = the title's own dead zone) and the
    # camera sensitivity (percent of the title's own turn rate, 100 = the original and its fastest); physical pads
    # only, read once at game start (R3HD_PAD_LEFT_DEADZONE / R3HD_PAD_RIGHT_DEADZONE / R3HD_PAD_CAMERA).
    [ValidateRange(20, 100)][int]$ControllerCameraSensitivity = 100,
    [ValidateSet('off', 'horizontal', 'vertical', 'both')][string]$ControllerInvertCamera = 'off',  # G6-P258 (D-479)
    [ValidateRange(5, 60)][int]$ControllerLeftDeadzone = 30,
    [ValidateRange(5, 60)][int]$ControllerRightDeadzone = 30,
    [ValidateRange(0, 100)][int]$ControllerVibration = 100,  # G6-P263 (D-490): percent of the game's own strength
    [ValidateRange(50, 150)][int]$Brightness = 100,
    [ValidateSet('off', 'on')][string]$ScaleWhenSlow = 'off',  # G6-P273 (D-502)
    [ValidateSet('smooth', 'sharp', 'very_sharp')][string]$PictureScaling = 'smooth',  # G6-P272 (D-501)
    [ValidateSet('off', 'on')][string]$MonoSound = 'off',  # G6-P269 (D-495)
    [ValidateSet('on', 'off', 'pause')][string]$BackgroundSound = 'on',
    # M16 (D-043): 'precise' delivers the guest vblank at its deadline (regular frame starts); 'pinned' keeps
    # the SDK's millisecond polling. Default precise since M17 (D-046): it gives the title the constant 16 ms
    # simulation step of an exact 60 Hz vblank; 'pinned' remains for comparison.
    [ValidateSet('pinned', 'precise')][string]$Pacing = 'precise',
    # M18 (D-047): 'fixed' applies the revisit-mode compatibility correction (a finished or re-chosen revisit
    # returns to the campaign instead of the end-of-game hub); 'original' keeps the title's own behaviour.
    [ValidateSet('fixed', 'original')][string]$Revisit = 'fixed',
    # M21 (D-050): 'auto' hides the mouse cursor over the game window while that window has the focus (mouse
    # movement shows it for a few seconds; focus loss, minimize and exit always show it). 'visible' keeps the
    # SDK's always-visible cursor. Nothing moves, confines or captures the pointer in either mode.
    [ValidateSet('auto', 'visible')][string]$Cursor = 'auto',
    # M21 (D-050): 'local' gives the title this PC's time zone, so the save list shows local time; 'utc' keeps
    # the SDK's answer (no zone: the title shows UTC). Saves and the guest clock are UTC in both modes.
    [ValidateSet('local', 'utc')][string]$SaveClock = 'local',
    # Issue #2 / D-136: native console language, independent of Settings UI and text mods.
    [ValidateSet('en', 'fr', 'es', 'it', 'de')][string]$GameLanguage = 'en',
    # M23 (D-052, D-054): 'original' draws the two-layer translucent sheets of the `tvt_tVT` shader (haze in The
    # Bog of Murk, clouds in the Land of the Livid Dead) as the Xbox 360 HD release does: both layers on the
    # first layer's texture coordinates. 'separate' gives the second layer its own coordinates and scroll
    # offset, as the title's own vertex shader and the original pixel shader in its source file do. Supported
    # enhancement, off by default here. -WaterLayers is the option's first name and still works.
    [Alias('WaterLayers')][ValidateSet('original', 'separate')][string]$LayerCoords = 'original',
    # M26 (D-058): texture pages the Xbox 360 HD release stores the other way up from their meshes (the
    # Robo-Pirate statues of Hoodlum Headquarters): 'original' = the release's own data, 'corrected' = those
    # listed pages are mirrored top to bottom as they are read (exact, nothing written to disk). Supported
    # enhancement, off by default here.
    [ValidateSet('original', 'corrected')][string]$TextureOrient = 'original',
    # HD+ lighting L1 (D-150, D-151): 'original' runs the Xbox 360 HD release's final red-correction pass
    # (Hoodlum Headquarters, Tower of the Leptys, Reflux's arena: deep red turns pink); 'bypass' makes that pass copy
    # the picture unchanged. Off by default here (the vanilla column); HD+ selects bypass.
    [ValidateSet('original', 'bypass')][string]$RedCorrection = 'original',
    # Clearleaf sky (E-351, D-155, D-156): 'original' keeps the Xbox 360 HD release's black scene clear;
    # 'background' clears to the level's own background colour in wood_11 (Clearleaf Forest) and swamp_60 (Bog of
    # Murk) only. Off by default here (the vanilla column); HD+ selects background.
    [ValidateSet('original', 'background')][string]$SkyClear = 'original',
    # Lit UV scroll (E-353, D-158, D-159): 'original' draws the title's `1t_d_lighting` vertex shader as the Xbox 360
    # HD release does (the fist-charge trail stays a faint wisp); 'applied' adds the UV offset the engine writes, as
    # the title's other vertex shaders do. Off by default here (the vanilla column); HD+ selects applied.
    [ValidateSet('original', 'applied')][string]$LitUvScroll = 'original',
    [ValidateSet('original', 'restored')][string]$PowerSwirl = 'original',
    # D-219: HD+ power-up canister colours (beam and ring pages, exact read overlay). Off here (the vanilla column).
    [ValidateSet('original', 'restored')][string]$BeamColor = 'original',
    # D-221: HD+ out-of-range lock-on indicator colour (one fix page, exact read overlay). Off here (the vanilla column).
    [ValidateSet('original', 'restored')][string]$LockonColor = 'original',
    # D-363: HD+ Grand Minimus crown cutout (blend_byte 0x03 -> 0x08 across 10 verified .lvl bundles, exact read overlay). Off here (the vanilla column).
    [ValidateSet('original', 'cutout')][string]$CrownCutout = 'original',
    [ValidateSet('original', 'separate')][string]$EnemyOutfits = 'original',
    # D-447: HD+ music and sound loops play the region their banks declare, without the XMA padding. Off here (the vanilla column).
    [ValidateSet('original', 'seamless')][string]$SeamlessLoops = 'seamless',
    # G6-P235: texture filtering of the world, the title's own edge smoothing, the box behind "Saving..."
    # (tools/m2_host/r3hd_picture.h). Off here (the vanilla column).
    [ValidateSet('original', 'trilinear', 'aniso4', 'aniso8', 'aniso16')][string]$TextureFilter = 'original',
    [ValidateSet('original', 'corrected', 'off')][string]$EdgeSmoothing = 'original',
    [ValidateSet('original', 'light')][string]$SavingBox = 'original',
    # G6-P232: a wider 3D view on 21:9 to 32:9 screens (tools/m2_host/r3hd_ultrawide.h).
    [ValidateSet('off', 'on')][string]$Ultrawide = 'off',
    # G6-P280: how much of the scene the camera shows while the player has control (tools/m2_host/r3hd_view_angle.h).
    [ValidateSet('original', 'wide10', 'wide20', 'wide30')][string]$FieldOfView = 'original',
    # G6-P242 (D-466): 4x multisampling of the world (tools/r3hd_msaa.h).
    [ValidateSet('off', 'on')][string]$Msaa = 'off',
    # D-220: host display V-Sync (D3D12 Present sync interval 1, launch-time preference). Not the SDK's `vsync`
    # cvar (guest vblank scheduling, E-265). Off keeps the pinned Present(0) with tearing allowed.
    [ValidateSet('off', 'on')][string]$VSync = 'off',
    # D-396 / D-397: Experimental 120 Hz D3D12 midpoint frame generation (Windows D3D12 only; 60 Hz guest simulation unchanged).
    [ValidateSet('off', 'on')][string]$FrameGen = 'off',
    # G6-P199 (D-421): the output frame rate limit, 60 (original) ... 360 or unlimited (Frame Generation off only).
    # With -FrameGen on it is the Frame Generation output (120 ... 360; below 120 and unlimited run as 120).
    # tools\r3hd_settings.py frame_rate_plan decides the runtime mode and every R3HD_EXP_* rate variable.
    [ValidatePattern('^([6-9][0-9]|[12][0-9][0-9]|3[0-5][0-9]|360|unlimited)$')][string]$FrameRateLimit = '60',
    # G6-P199 (D-421): diagnostic and research launches only. Keeps the inherited R3HD_EXP_* rate variables
    # (R3HD_EXP_NATIVE_FPS, R3HD_EXP_NATIVE_120, ...) instead of the frame rate settings; without it a normal launch
    # sets or clears every one of them, so a stale variable never changes what the game runs.
    [switch]$DiagnosticRateEnvironment,
    # Local research launch override. The Settings registry still accepts off/on.
    [switch]$ExperimentalHybridFrameGen,
    # G6-P196 (D-416): explicit 2x output target for the hybrid path (121..360; source = output / 2, half-integer
    # sources for odd outputs). 0 keeps the G6-P195 Native120 -> 240 selection.
    [ValidateRange(0, 360)][int]$ExperimentalFrameGenOutputFps = 0,
    [ValidateSet('original', 'delayed')][string]$ComboClose = 'original',
    # M44 (D-081, experimental): 'original' shows a voiced line's subtitle during gameplay only as the Xbox 360 HD
    # release does (in cinematic mode, or for the title's own short list of lines); 'all' lets the title's own
    # subtitle update show every voiced line it starts, with its own text and timing. D-090: a preference (Settings).
    [ValidateSet('original', 'all')][string]$GameplaySubtitles = 'original',
    # G6-P211 (D-438, Issue #18): 'original' keeps Subtitle_dark_frame.tga at 100%, 'subtle' lowers opacity to 50%, 'off' hides it.
    [ValidateSet('original', 'subtle', 'off')][string]$SubtitleBackground = 'original',
    # G6-P295 (D-525): larger subtitles.
    [ValidateSet('original', 'large', 'larger')][string]$SubtitleSize = 'original',
    # Issue #6 (D-301): 'f5' lets F5 hide / show the score and Combo Meter during ordinary gameplay (consumed by the
    # game window, never passed to a gameplay binding); 'off' registers nothing and leaves the HUD as the title draws it.
    [ValidateSet('off', 'f5')][string]$HudToggle = 'off',
    # M27 (D-060): a preset from config/settings/registry.json (vanilla, hdplus, custom) and / or a settings file
    # written by tools\r3hd_settings.py write. Without either, the defaults above are the vanilla preset. A
    # parameter named on the command line always wins over the preset.
    [ValidateSet('', 'vanilla', 'hdplus', 'custom')][string]$Preset = '',
    [string]$SettingsFile = '',
    # M32 (D-069): a keyboard layout of config/controls/keymap.json for this launch (modern, original_pc); without it
    # the settings file's keys apply, else the keymap's default layout. keybind_* settings in -ExtraArgs win over both.
    [string]$KeyLayout = '',
    # M33 (D-070): 'on' applies the enabled, valid data-only mods of PLAYROOT\mods (HOME\mods); 'off' launches the
    # game's own data whatever is enabled (the no-mod fallback). Mods are never part of Vanilla / HD+ / Custom.
    [ValidateSet('on', 'off')][string]$Mods = 'on',
    # M28 (D-063): where things live, highest precedence first: these parameters, then R3HD_GAME_DIR /
    # R3HD_BIN_DIR / R3HD_PLAY_ROOT, then a per-user home (-UserHome, else R3HD_HOME: HOME\data\content, HOME\bin,
    # HOME itself for profiles / cache / sessions, HOME\settings.json), then the repository's private\ layout.
    # tools\r3hd_paths.py resolve gives the same answer; m28_portable_regression.py keeps them equal.
    [string]$UserHome = '',
    [string]$GameDir = '',
    [string]$BinDir = '',
    [string]$PlayRoot = '',
    [switch]$NoKeyboard,
    [switch]$Mouse,
    [ValidateSet('info', 'debug', 'warn')][string]$LogLevel = 'info',
    [int]$Width = 0,
    [int]$Height = 0,
    # D-114: developer use only. The SDK's settings overlay (F4) and the BIN\r3hd.toml its "Save to config" writes
    # (which outranks every setting this script does not pass). Without it F4 is off (--bind_settings=None) and an
    # existing BIN\r3hd.toml is moved, unchanged, to PLAYROOT\dev_overlay_config\ before the game starts.
    # F3 is also developer-only: its continuous UI redraws inflate host-present FPS.
    [switch]$DevOverlay,
    # Extra runtime cvars, e.g. -ExtraArgs --vsync=false. Passed through unchanged; recorded in session.json.
    [string[]]$ExtraArgs = @(),
    # Print and validate the launch without starting anything.
    [switch]$DryRun,
    # Bundle the text diagnostics of the most recent session into diagnostics.zip (still private).
    [switch]$Collect,
    # Print the log census of an existing session or run directory and exit (starts nothing).
    [string]$Summarize = '',
    # Only with the user's explicit approval for that one launch.
    [switch]$AllowFromAgent,
    # This supervisor is the child of the portable RecompLauncher relay instead of the native launcher.
    [switch]$RecompLauncher
)
$ErrorActionPreference = 'Stop'

if ($RecompLauncher) {
    # Keep the same mutex as the native launcher for this PowerShell process's lifetime.
    $createdPlayMutex = $false
    $recompLauncherPlayMutex = [System.Threading.Mutex]::new($true, 'Local\Rayman3HDRecompPlay', [ref]$createdPlayMutex)
    # G6-P170 (D-387): refused before a start, as the relay's own refusals (2); 1 stays an unclean session.
    if (-not $createdPlayMutex) { [Console]::Error.WriteLine('Rayman 3 HD is already starting or playing.'); exit 2 }
}
# G6-P171 (D-388): under RecompLauncher every refusal before the game process exists (settings, preflight, a start
# Windows refused) ends with 2, the launcher's exit_codes message; after a start, errors keep the existing 1.
# Other modes are unchanged: `break` rethrows the error as before.
$script:gameProcessStarted = $false
trap {
    if ($RecompLauncher -and -not $script:gameProcessStarted) {
        [Console]::Error.WriteLine("Rayman 3 HD Recompiled: $($_.Exception.Message)")
        exit 2
    }
    break
}

$repo = Split-Path -Parent $PSScriptRoot
$homeRoot = if ($UserHome) { $UserHome } elseif ($env:R3HD_HOME) { $env:R3HD_HOME } else { '' }
# A relative path given by a parameter, a variable or the home is taken from the current directory and made absolute
# (tools\r3hd_paths.py does the same); the repository default is left exactly as it always was.
function ConvertTo-FullPath([string]$Path) { return $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path) }
# G5-P4b (D-248): the launcher's mod-plan call and structural-session end. The hidden recovery test
# (tools\experiments\modding_feasibility\g5p4b_recovery.py) loads these three function definitions from this file
# (PowerShell parser) and calls them unchanged. Nothing in them starts a game.
#
# A development structural session (G5-P2b, D-245) arms MODS\structural_session.json when `plan` activates a
# structural transaction, before the game starts. After the game process ends, the marker is cleared only when the
# session ended in an orderly way: exit code 0, no crash record, AND the runtime's own orderly-shutdown line in the
# session's log (the window-close path logs 'Title terminated; hard-exiting process.', a guest-initiated exit logs
# 'Execution complete'; a process terminated from outside writes neither). An exit code of 0 alone is not trusted.
# Anything else keeps the marker; the next launch then refuses structural mods until `structural-recovery clear`.

function Invoke-R3hdModsPlan([string]$Python, [string]$Tools, [string]$ModsRoot, [string]$Cache, [string]$Game,
                             [string]$HomeRoot, [string]$Stamp, [bool]$DryRun) {
    # The mod tool exactly as a launch uses it: `list` for a dry run, otherwise `plan` with the session id.
    $modsArgs = @((Join-Path $Tools 'r3hd_mods.py'), $(if ($DryRun) { 'list' } else { 'plan' }), '--json',
        '--mods-root', $ModsRoot, '--cache', $Cache, '--game-dir', $Game)
    if ($HomeRoot) { $modsArgs += @('--home', $HomeRoot) }
    if (-not $DryRun) { $modsArgs += @('--session', $Stamp) }   # G5-P2b: names a development structural session
    try { return (& $Python @modsArgs | Out-String) | ConvertFrom-Json } catch { return $null }
}

function Test-R3hdOrderlyExit([string]$Session, $ExitCode) {
    # Whether the game process of a session ended in an orderly way (see above). Read-only.
    $crash = Test-Path -LiteralPath (Join-Path $Session 'r3hd_crash.txt')
    $line = $null
    foreach ($file in @(Get-ChildItem -LiteralPath $Session -Filter 'runtime*.log' -File -ErrorAction SilentlyContinue)) {
        foreach ($needle in @('Title terminated; hard-exiting process.', 'Execution complete')) {
            if (-not $line -and (Select-String -LiteralPath $file.FullName -SimpleMatch -Pattern "] $needle" -Quiet)) {
                $line = $needle
            }
        }
    }
    return [ordered]@{
        controlled = (($null -ne $ExitCode) -and ($ExitCode -eq 0) -and (-not $crash) -and [bool]$line)
        exit_code = $ExitCode
        crash_report = $crash
        orderly_line = $line
    }
}

function Complete-R3hdStructuralSession([string]$Python, [string]$Tools, [string]$ModsRoot, [string]$Stamp, $Marker,
                                        [string]$Session, $ExitCode) {
    # Ends the session's structural marker: cleared only for this session and plan after an orderly exit.
    $exit = Test-R3hdOrderlyExit $Session $ExitCode
    $end = $null
    try {
        $end = (& $Python (Join-Path $Tools 'r3hd_mods.py') structural-end --json --mods-root $ModsRoot `
            --session $Stamp --plan-sha ([string]$Marker.plan_sha256) `
            --controlled $(if ($exit.controlled) { 'yes' } else { 'no' }) | Out-String) | ConvertFrom-Json
    } catch { $end = $null }
    return [ordered]@{ exit = $exit; end = $end }
}

function Clear-R3hdUnstartedStructuralSession([string]$Python, [string]$Tools, [string]$ModsRoot, [string]$Stamp, $Marker) {
    # G6-P74 (D-323): after a start Windows refused (a thrown Start-Process error: no game process existed, so no game
    # read the plan), ends the marker THIS attempt armed: its session must be this stamp, and `structural-end` re-reads
    # the file and clears it only for that session and plan; another session's, a malformed or a changed marker is kept.
    # Never `structural-recovery clear`. Returns cleared and, when kept, the reason (the marker then stays, as before).
    if (-not $Marker -or [string]$Marker.session -ne $Stamp) { return [ordered]@{ cleared = $false; reason = 'not armed by this attempt' } }
    $end = $null
    try {
        $end = (& $Python (Join-Path $Tools 'r3hd_mods.py') structural-end --json --mods-root $ModsRoot `
            --session $Stamp --plan-sha ([string]$Marker.plan_sha256) --controlled yes | Out-String) | ConvertFrom-Json
    } catch { $end = $null }
    if ($end -and $end.cleared -eq $true) { return [ordered]@{ cleared = $true; reason = $null } }
    $why = if (-not $end) { 'the mod tool gave no result' } elseif ($end.reason) { [string]$end.reason } elseif ($end.detail) { "$($end.code): $($end.detail)" } else { "marker $($end.marker)" }
    return [ordered]@{ cleared = $false; reason = $why }
}
if ($homeRoot) { $homeRoot = ConvertTo-FullPath $homeRoot }
function Resolve-R3hdPath([string]$Explicit, [string]$EnvName, [string]$HomeRelative, [string]$Legacy) {
    if ($Explicit) { return (ConvertTo-FullPath $Explicit) }
    $fromEnv = [Environment]::GetEnvironmentVariable($EnvName)
    if ($fromEnv) { return (ConvertTo-FullPath $fromEnv) }
    if ($homeRoot) { return $(if ($HomeRelative) { Join-Path $homeRoot $HomeRelative } else { $homeRoot }) }
    return (Join-Path $repo $Legacy)
}
$bin = Resolve-R3hdPath $BinDir 'R3HD_BIN_DIR' 'bin' 'private/work/rex/out/build/win-amd64-release'
$exe = Join-Path $bin 'r3hd.exe'
$game = Resolve-R3hdPath $GameDir 'R3HD_GAME_DIR' 'data\content' 'private/extracted/5841123F'
$play = Resolve-R3hdPath $PlayRoot 'R3HD_PLAY_ROOT' '' 'private/play'
$legacyPlay = ($play -eq (Join-Path $repo 'private/play'))
$historyText = if ($legacyPlay) { 'private\play\save_history' } else { Join-Path $play 'save_history' }
$sessions = Join-Path $play 'sessions'
# A home's settings.json is the installer's saved choice; it applies when neither -Preset nor -SettingsFile is named.
$homeSettings = if ($homeRoot) { Join-Path $homeRoot 'settings.json' } else { '' }
if ($homeSettings -and -not $Preset -and -not $SettingsFile -and (Test-Path -LiteralPath $homeSettings -PathType Leaf)) { $SettingsFile = $homeSettings }
$xexSha256 = '77a4df54340aebcc79eb0f0053938c03b8efd2efdd3ffee26c00fdfef3c6e8ca'

function Get-FileSha256([string]$Path) {
    $stream = [System.IO.File]::OpenRead($Path)
    $hash = [System.Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($hash.ComputeHash($stream)).Replace('-', '').ToLowerInvariant() }
    finally { $hash.Dispose(); $stream.Dispose() }
}

function Get-R3hdRuntimeProblems([string]$HomeRoot, [string]$BinPath, [string]$SystemRootPath) {
    $portable = $false
    if ($HomeRoot) {
        $statePath = Join-Path $HomeRoot 'installer.json'
        if (Test-Path -LiteralPath $statePath -PathType Leaf) {
            try {
                $stateText = Get-Content -LiteralPath $statePath -Raw -Encoding UTF8
                if (-not $stateText -or -not $stateText.TrimStart().StartsWith('{')) { throw 'Expected an object' }
                $state = $stateText | ConvertFrom-Json
                if ($null -eq $state -or $state -isnot [PSCustomObject]) { throw 'Expected an object' }
            } catch { throw "PREFLIGHT: Cannot read installation state: $statePath" }
            $portable = $state.distribution -ceq 'portable'
        }
    }
    $runtimeDir = if ($portable) { $BinPath } else { Join-Path $SystemRootPath 'System32' }
    foreach ($dll in 'MSVCP140.dll', 'VCRUNTIME140.dll', 'VCRUNTIME140_1.dll') {
        if (-not (Test-Path -LiteralPath (Join-Path $runtimeDir $dll) -PathType Leaf)) {
            if ($portable) { "Portable Microsoft Visual C++ runtime missing: $dll (extract a fresh ZIP; keep your user files)" }
            else { "Microsoft Visual C++ runtime missing: $dll (install the Microsoft Visual C++ Redistributable 2015-2022 x64 from aka.ms/vs/17/release/vc_redist.x64.exe)" }
        }
    }
}

function Get-PrimaryDisplayMode {
    # Current mode of the primary display in physical pixels; $null if the query fails.
    try {
        Add-Type -Namespace R3hd -Name Display -MemberDefinition @'
[StructLayout(LayoutKind.Sequential, CharSet = CharSet.Ansi)]
public struct DEVMODE {
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)] public string dmDeviceName;
    public short dmSpecVersion; public short dmDriverVersion; public short dmSize; public short dmDriverExtra;
    public int dmFields; public int dmPositionX; public int dmPositionY; public int dmDisplayOrientation;
    public int dmDisplayFixedOutput; public short dmColor; public short dmDuplex; public short dmYResolution;
    public short dmTTOption; public short dmCollate;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)] public string dmFormName;
    public short dmLogPixels; public int dmBitsPerPel; public int dmPelsWidth; public int dmPelsHeight;
    public int dmDisplayFlags; public int dmDisplayFrequency; public int dmICMMethod; public int dmICMIntent;
    public int dmMediaType; public int dmDitherType; public int dmReserved1; public int dmReserved2;
    public int dmPanningWidth; public int dmPanningHeight;
}
[DllImport("user32.dll", CharSet = CharSet.Ansi)]
public static extern bool EnumDisplaySettingsA(string deviceName, int modeNum, ref DEVMODE devMode);
'@ -ErrorAction Stop
        $mode = New-Object R3hd.Display+DEVMODE
        $mode.dmSize = [System.Runtime.InteropServices.Marshal]::SizeOf($mode)
        if ([R3hd.Display]::EnumDisplaySettingsA([NullString]::Value, -1, [ref]$mode) -and $mode.dmPelsWidth -gt 0 -and $mode.dmPelsHeight -gt 0) {
            return @($mode.dmPelsWidth, $mode.dmPelsHeight, $mode.dmDisplayFrequency)
        }
    } catch { }
    return $null
}

function Get-PrimaryWorkArea {
    # M31: the primary display's work area (physical pixels) and its DPI, read per-monitor DPI aware on this thread
    # only (the previous awareness is restored; nothing on the desktop changes). $null if the query fails.
    try {
        Add-Type -Namespace R3hd -Name Monitor -MemberDefinition @'
[StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
[StructLayout(LayoutKind.Sequential)] public struct POINT { public int X, Y; }
[StructLayout(LayoutKind.Sequential)] public struct MONITORINFO { public int cbSize; public RECT rcMonitor; public RECT rcWork; public int dwFlags; }
[DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
[DllImport("user32.dll")] public static extern IntPtr MonitorFromPoint(POINT point, int flags);
[DllImport("user32.dll")] public static extern bool GetMonitorInfoW(IntPtr monitor, ref MONITORINFO info);
[DllImport("shcore.dll")] public static extern int GetDpiForMonitor(IntPtr monitor, int type, out uint dpiX, out uint dpiY);
[DllImport("user32.dll")] public static extern bool AdjustWindowRectExForDpi(ref RECT rect, int style, bool menu, int exStyle, uint dpi);
'@ -ErrorAction Stop
        $old = [R3hd.Monitor]::SetThreadDpiAwarenessContext([IntPtr](-4))
        try {
            $monitor = [R3hd.Monitor]::MonitorFromPoint((New-Object R3hd.Monitor+POINT), 1)
            $info = New-Object R3hd.Monitor+MONITORINFO
            $info.cbSize = [System.Runtime.InteropServices.Marshal]::SizeOf($info)
            [uint32]$dpiX = 0; [uint32]$dpiY = 0
            if (-not [R3hd.Monitor]::GetMonitorInfoW($monitor, [ref]$info)) { return $null }
            if ([R3hd.Monitor]::GetDpiForMonitor($monitor, 0, [ref]$dpiX, [ref]$dpiY) -ne 0 -or $dpiX -lt 48) { return $null }
            # The frame of a resizable window (WS_OVERLAPPEDWINDOW, as SDL creates it) at this DPI.
            $frame = New-Object R3hd.Monitor+RECT
            if (-not [R3hd.Monitor]::AdjustWindowRectExForDpi([ref]$frame, 0x00CF0000, $false, 0, $dpiX)) { return $null }
            return [ordered]@{ width = $info.rcWork.Right - $info.rcWork.Left; height = $info.rcWork.Bottom - $info.rcWork.Top
                dpi = [int]$dpiX; frame_width = $frame.Right - $frame.Left; frame_height = $frame.Bottom - $frame.Top }
        } finally { if ($old -ne [IntPtr]::Zero) { [void][R3hd.Monitor]::SetThreadDpiAwarenessContext($old) } }
    } catch { return $null }
}

function Get-AutoRenderScale($Width, $Height) {
    # D-333 Policy A (G6-P85): -RenderScale auto. The SDK presenter shows the 16:9 image in the largest 16:9 rectangle
    # inside the Width x Height target (present_letterbox; black bars elsewhere): min(W, H*16/9) x min(H, W*9/16).
    # A 1280N x 720N image covers that rectangle exactly when it reaches the target's width or its height, so Auto is
    # the smallest N with 1280N >= W or 720N >= H: min(ceil(W/1280), ceil(H/720)), integers only, clamped 1..3. On a
    # 16:9 target this equals the earlier whole-target rule max(ceil(W/1280), ceil(H/720)). A missing, unreadable or
    # non-positive size is taken as 1280x720 (scale 1). Pure: tested by tools\m15_resolution_regression.py.
    try { $w = [long]$Width; $h = [long]$Height } catch { return 1 }
    if ($w -le 0 -or $h -le 0) { return 1 }
    $r = [long]0
    $nw = [Math]::DivRem($w, [long]1280, [ref]$r); if ($r -gt 0) { $nw++ }
    $nh = [Math]::DivRem($h, [long]720, [ref]$r); if ($r -gt 0) { $nh++ }
    return [int][Math]::Min([long]3, [Math]::Max([long]1, [Math]::Min($nw, $nh)))
}

function Get-WideColumns([int]$Scale, $Width, $Height, [bool]$Auto) {
    # G6-P232: with the ultrawide view the same 1280 columns cover a wider picture. The factor for the columns that keeps
    # them as fine as the rows (a hair of tolerance: 3440x1440 is not exactly 21:9), at most 4; Auto takes no more than the
    # screen shows. $Scale itself on 16:9 and narrower targets. Pure: tools\g6p232_ultrawide_regression.py.
    if ($Width -le 0 -or $Height -le 0) { return $Scale }
    $aspect = [Math]::Min(32.0 / 9.0, $Width / [double]$Height)
    if ($aspect -lt 1.85) { return $Scale }
    $columns = [Math]::Min(4, [Math]::Ceiling($Scale * $aspect * 9.0 / 16.0 - 0.05))
    if ($Auto) { $columns = [Math]::Min($columns, [Math]::Ceiling($Width / 1280.0)) }
    return [int][Math]::Max($Scale, $columns)
}

function Get-WindowPlan([string]$Size, $Area) {
    # M31 (D-068): the client size in physical pixels for -WindowSize, fitted to the work area, and the logical size
    # the runtime is given (it multiplies by the display scaling, SDL_GetWindowDisplayScale). Pure: tested by
    # tools\m31_regression.py with made-up work areas.
    $sizes169 = @('2560x1440', '1920x1080', '1600x900', '1280x720')
    $sizes1610 = @('2560x1600', '1920x1200', '1280x800')
    $sizesWide = @('3440x1440', '2560x1080', '2560x720', '1720x720')  # G6-P232
    $sizes = if ($sizes1610 -contains $Size) { $sizes1610 } elseif ($sizesWide -contains $Size) { $sizesWide } else { $sizes169 }
    $dpi = if ($Area) { [int]$Area.dpi } else { 96 }
    if ($Size -eq 'auto') {
        $w = [int][Math]::Round(1280 * $dpi / 96.0); $h = [int][Math]::Round(720 * $dpi / 96.0)
        return [ordered]@{ requested = 'auto'; width = $w; height = $h; logical_width = 0; logical_height = 0; dpi = $dpi; fitted = $false
            note = $(if ($Area) { 'runtime default window, 1280x720 scaled by the display scaling' } else { 'runtime default window (display not read)' }) }
    }
    $pick = $Size
    $fitted = $false
    if ($Area) {
        $fits = { param($s) $p = $s -split 'x'; ([int]$p[0] + $Area.frame_width) -le $Area.width -and ([int]$p[1] + $Area.frame_height) -le $Area.height }
        if (-not (& $fits $pick)) {
            $fitted = $true
            $pick = $null
            if ($sizesWide -contains $Size) {
                # G6-P232: a wide window keeps its shape: the largest that fits, not the next listed one (often 21:9 for 32:9).
                $p = $Size -split 'x'; $sw = [int]$p[0]; $sh = [int]$p[1]
                $w = [int][Math]::Min($Area.width - $Area.frame_width, [Math]::Floor(($Area.height - $Area.frame_height) * $sw / $sh)); $w -= $w % 2
                $h = [int][Math]::Floor($w * $sh / $sw); $h -= $h % 2
                $pick = "${w}x$h"
            } else {
                $pick = $sizes | Where-Object { [int](($_ -split 'x')[0]) -lt [int](($Size -split 'x')[0]) -and (& $fits $_) } | Select-Object -First 1
            }
            if (-not $pick) {
                # Nothing listed fits (a small or very scaled screen): the largest 16:9 client that does.
                $h = [Math]::Min($Area.height - $Area.frame_height, [Math]::Floor(($Area.width - $Area.frame_width) * 9 / 16))
                $h = [int]([Math]::Max(360, $h) - ([Math]::Max(360, $h) % 2))
                $w = [int][Math]::Floor($h * 16 / 9); $w -= $w % 2
                $pick = "${w}x$h"
            }
        }
    }
    $p = $pick -split 'x'
    $w = [int]$p[0]; $h = [int]$p[1]
    return [ordered]@{ requested = $Size; width = $w; height = $h
        logical_width = [int][Math]::Round($w * 96.0 / $dpi); logical_height = [int][Math]::Round($h * 96.0 / $dpi); dpi = $dpi; fitted = $fitted
        note = $(if (-not $Area) { 'display not read: taken as 100 % scaling, not fitted' } elseif ($fitted) { "reduced to fit the work area $($Area.width)x$($Area.height)" } else { 'fits' }) }
}

function Start-R3hdGameProcess([string]$Exe, [string]$Arguments, [string]$Session) {
    # G6-P72: Windows PowerShell 5.1 resolves Start-Process -FilePath and -WorkingDirectory as wildcard paths. A home
    # whose path holds [ ] ('D:\Games\Rayman 3 HD [PC]') then failed with "file not found", or, when the pattern
    # matched another folder, ran in that folder. Both are passed escaped, so they name exactly these paths.
    return Start-Process -FilePath ([Management.Automation.WildcardPattern]::Escape($Exe)) -ArgumentList $Arguments `
        -WorkingDirectory ([Management.Automation.WildcardPattern]::Escape($Session)) -PassThru
}

function Remove-R3hdUnstartedSnapshot($Keeper, [bool]$Created) {
    # G6-P73 (D-322): the profile copy taken just before a start that Windows refused. No game process existed, so the
    # copy duplicates the profile that is still in place. It is removed only when this launch created the session's
    # history folder, the folder holds exactly that one copy (000 with snapshot.json and user) and the profile has not
    # changed since; anything else is kept. Earlier sessions' history is never touched.
    if (-not $Keeper -or -not $Created -or $Keeper.Index -ne 1) { return $false }
    $root = $Keeper.HistoryRoot
    $items = @(Get-ChildItem -LiteralPath $root -Force -ErrorAction Stop)
    if ($items.Count -ne 1 -or $items[0].Name -ne '000' -or -not $items[0].PSIsContainer) { return $false }
    $inner = @(Get-ChildItem -LiteralPath $items[0].FullName -Force -ErrorAction Stop | ForEach-Object { $_.Name } | Sort-Object)
    if (($inner -join '|') -ne 'snapshot.json|user') { return $false }
    if ((Get-ProfileFingerprint $Keeper.UserRoot) -ne $Keeper.Last) { return $false }
    Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction Stop
    return $true
}

function Get-SessionsToPrune([string]$Root, [int]$Keep) {
    # M31 (D-068): session folders (timestamp names only) beyond the $Keep newest; never anything else.
    $all = @(Get-ChildItem -LiteralPath $Root -Directory -ErrorAction SilentlyContinue | Where-Object { $_.Name -match '^\d{8}-\d{6}$' } | Sort-Object Name)
    if ($all.Count -le $Keep) { return @() }
    return @($all[0..($all.Count - $Keep - 1)])
}

function Get-DevConfigPlan([string]$Bin, [string]$Play, [string]$Stamp, [bool]$Keep) {
    # D-114: the SDK loads BIN\r3hd.toml (written only by the F4 overlay's "Save to config"; the port never ships or
    # writes one) and it outranks every setting not passed on the command line. A normal launch moves it, unchanged,
    # to PLAYROOT\dev_overlay_config\r3hd-<stamp>.toml; -DevOverlay keeps it in place. Pure: nothing is moved here.
    $source = Join-Path $Bin 'r3hd.toml'
    if (-not (Test-Path -LiteralPath $source)) { return [ordered]@{ state = 'none'; source = $source; target = $null } }
    if ($Keep) { return [ordered]@{ state = 'kept'; source = $source; target = $null } }
    $dir = Join-Path $Play 'dev_overlay_config'
    $target = Join-Path $dir "r3hd-$Stamp.toml"
    for ($n = 1; Test-Path -LiteralPath $target; $n++) { $target = Join-Path $dir "r3hd-$Stamp-$n.toml" }
    return [ordered]@{ state = 'set_aside'; source = $source; target = $target }
}

function Move-DevConfig($Plan) {
    # Moves the file named by Get-DevConfigPlan; never deletes or rewrites it. A failure stops the launch (the game
    # would otherwise run with the file's overrides).
    if ($Plan.state -ne 'set_aside') { return }
    if (-not (Test-Path -LiteralPath $Plan.source -PathType Leaf)) { throw "PREFLIGHT: $($Plan.source) is not a file; move or remove it, or launch with -DevOverlay" }
    try {
        New-Item -ItemType Directory -Path (Split-Path -Parent $Plan.target) -Force | Out-Null
        Move-Item -LiteralPath $Plan.source -Destination $Plan.target -ErrorAction Stop
    } catch { throw "PREFLIGHT: $($Plan.source) (developer overlay settings) could not be moved to $($Plan.target): $($_.Exception.Message)" }
}

function Get-LogFiles([string]$Session) {
    # runtime.N.log are older rotations (highest N first), runtime.log is the newest part.
    $rotated = @(Get-ChildItem -LiteralPath $Session -Filter 'runtime.*.log' -ErrorAction SilentlyContinue |
        Sort-Object { [int]($_.Name -replace '^runtime\.(\d+)\.log$', '$1') } -Descending)
    $current = Join-Path $Session 'runtime.log'
    $files = @($rotated | ForEach-Object { $_.FullName })
    if (Test-Path -LiteralPath $current) { $files += $current }
    return ,$files
}

function Get-LogCensus([string]$Session) {
    # guest_license_masks: every distinct value the title received from XamContentGetLicenseMask in this session.
    $census = [ordered]@{ lines = 0; warning = 0; error = 0; critical = 0; stub_imports = 0; guest_license_masks = @(); last_lines = @() }
    $masks = New-Object 'System.Collections.Generic.SortedSet[string]'
    $tail = New-Object 'System.Collections.Generic.Queue[string]'
    $drawScale = $null
    $gpuAdapter = $null
    $gpuDriver = $null
    $gpuSelection = $null
    $swapchain = $null
    $lastStage = $null
    $fgRuntime = $null
    $errFirst = New-Object 'System.Collections.Generic.List[string]'
    $errLast = New-Object 'System.Collections.Generic.Queue[string]'
    foreach ($file in (Get-LogFiles $Session)) {
        foreach ($line in [System.IO.File]::ReadLines($file)) {
            $census.lines++
            if ($line.Contains('] [warning] ')) { $census.warning++ }
            elseif ($line.Contains('] [error] ') -or $line.Contains('] [critical] ')) {
                if ($line.Contains('] [error] ')) { $census.error++ } else { $census.critical++ }
                if ($errFirst.Count -lt 4) { $errFirst.Add($line) }
                else { $errLast.Enqueue($line); if ($errLast.Count -gt 4) { [void]$errLast.Dequeue() } }
            }
            if ($line.Contains(' stub=true count=1 ')) { $census.stub_imports++ }
            if ($line.Contains('M6 license ') -and $line -match ' mask=([0-9A-Fa-f]{8})') { [void]$masks.Add($Matches[1].ToUpperInvariant()) }
            # G6-P190: capture already-logged GPU adapter, driver, swapchain, startup stage, and FrameGen runtime state.
            if ($line.Contains('DXGI adapter: ') -and $line -match 'DXGI adapter:\s+(.+)$') {
                $gpuAdapter = $Matches[1].Trim()
                if (-not $lastStage -or $lastStage -eq 'host_start') { $lastStage = 'd3d12_adapter' }
            } elseif ($line.Contains('R3HD_GPU select ') -and $line -match 'R3HD_GPU select\s+(.+)$') {
                # G6-P199 (D-422): which adapter policy chose the GPU (high_performance, or why the OS order was kept).
                $gpuSelection = $Matches[1].Trim()
            } elseif ($line.Contains('DXGI driver: ') -and $line -match 'DXGI driver:\s+(\d+\.\d+\.\d+\.\d+)\b') {
                $gpuDriver = $Matches[1]
            } elseif ($line.Contains('M3 host_swapchain_create ') -and $line -match '\bsize=(\d+x\d+)\b') {
                $swapchain = $Matches[1]
                if ($lastStage -in @($null, 'host_start', 'd3d12_adapter')) { $lastStage = 'swapchain_created' }
            } elseif ($line.Contains('M2 host_start')) {
                if (-not $lastStage) { $lastStage = 'host_start' }
            } elseif ($line.Contains('M2 xex_loaded')) {
                if ($lastStage -notin @('runtime_initialized', 'launch_prepared', 'presenting', 'orderly_exit')) { $lastStage = 'xex_loaded' }
            } elseif ($line.Contains('M2 runtime_initialized')) {
                if ($lastStage -notin @('launch_prepared', 'presenting', 'orderly_exit')) { $lastStage = 'runtime_initialized' }
            } elseif ($line.Contains('M2 launch_prepared')) {
                if ($lastStage -notin @('presenting', 'orderly_exit')) { $lastStage = 'launch_prepared' }
            } elseif ($line.Contains('M3 host_present count=1 ')) {
                if ($lastStage -ne 'orderly_exit') { $lastStage = 'presenting' }
            } elseif ($line.Contains('] Title terminated; hard-exiting process.') -or $line.Contains('] Execution complete')) {
                $lastStage = 'orderly_exit'
            }
            if ($line.Contains('R3HD_FG ')) {
                if (-not $fgRuntime) { $fgRuntime = [ordered]@{ active = $false } }
                if ($line -match 'R3HD_FG active=1 mode=([A-Za-z0-9_]+) swapchain=(\d+x\d+)') {
                    $fgRuntime.active = $true; $fgRuntime.mode = $Matches[1]; $fgRuntime.swapchain = $Matches[2]
                } elseif ($line.Contains('R3HD_FG vsync_refresh_limited=1')) {
                    $fgRuntime.vsync_refresh_limited = $true
                } elseif ($line -match 'R3HD_FG shutdown total_orig=(\d+) total_mid=(\d+) skip_budget=(\d+) skip_cadence=(\d+) superseded=(\d+) vsync_lim=(\d+) budget_lock=(\d+)') {
                    $fgRuntime.orig = [int]$Matches[1]; $fgRuntime.mid = [int]$Matches[2]
                    $fgRuntime.skip_budget = [int]$Matches[3]; $fgRuntime.skip_cadence = [int]$Matches[4]
                    $fgRuntime.vsync_lim = [int]$Matches[6]; $fgRuntime.budget_lock = [int]$Matches[7]
                    $fgRuntime.shutdown = $true
                } elseif ($line -match 'R3HD_FG stats window=\d+ orig=(\d+) mid=(\d+) skip_budget=(\d+) skip_cadence=(\d+) superseded=(\d+).*?vsync_lim=(\d+) budget_lock=(\d+)') {
                    $fgRuntime.orig = [int]$Matches[1]; $fgRuntime.mid = [int]$Matches[2]
                    $fgRuntime.skip_budget = [int]$Matches[3]; $fgRuntime.skip_cadence = [int]$Matches[4]
                    $fgRuntime.vsync_lim = [int]$Matches[6]; $fgRuntime.budget_lock = [int]$Matches[7]
                }
            }
            # G6-P96 / G6-P141: M15 draw_scale records the actual renderer scale after device capability clamping (early in the log).
            if ($line.Contains('M15 draw_scale ') -and $line -match '\bM15 draw_scale x=(\d{1,2}) y=(\d{1,2}) as_requested=(true|false)\b') {
                $dx = 0; $dy = 0
                if ([int]::TryParse($Matches[1], [ref]$dx) -and [int]::TryParse($Matches[2], [ref]$dy) -and $dx -ge 1 -and $dx -le 16 -and $dy -ge 1 -and $dy -le 16) {
                    $drawScale = [ordered]@{ x = $dx; y = $dy; as_requested = ($Matches[3] -eq 'true') }
                }
            }
            if ($line.Contains('G6P89 active=1')) {
                if ($drawScale) { $drawScale.den = 2 }
                else { $drawScale = [ordered]@{ x = 3; y = 3; den = 2; as_requested = $true } }
            } elseif ($line.Contains('G6P89 active=0 requested=1')) {
                if ($drawScale) { $drawScale.as_requested = $false }
            }
            $tail.Enqueue($line); if ($tail.Count -gt 15) { [void]$tail.Dequeue() }
        }
    }
    $census.guest_license_masks = @($masks)
    if ($drawScale) { $census.draw_scale = $drawScale }
    if ($gpuAdapter) { $census.gpu_adapter = $gpuAdapter }
    if ($gpuDriver) { $census.gpu_driver = $gpuDriver }
    if ($gpuSelection) { $census.gpu_selection = $gpuSelection }
    if ($swapchain) { $census.swapchain = $swapchain }
    if ($lastStage) { $census.last_stage = $lastStage }
    if ($fgRuntime) { $census.frame_gen_runtime = $fgRuntime }
    if ($errFirst.Count -gt 0) {
        $errs = New-Object 'System.Collections.Generic.List[string]'
        foreach ($e in $errFirst) { $errs.Add($e) }
        foreach ($e in $errLast.ToArray()) { $errs.Add($e) }
        $census.error_lines = @($errs)
    }
    # M11: first-chance host exceptions seen by the vectored handler (m2_faults.log). Thread naming (406D1388)
    # and the guest-raise transport (E0473458) are routine; any other code is listed, because fail-fast codes
    # such as C0000374 never reach the last-chance crash record. Symbolise with tools/m11_symbolize.py.
    $faults = [ordered]@{}
    $faultLog = Join-Path $Session 'm2_faults.log'
    if (Test-Path -LiteralPath $faultLog) {
        foreach ($line in [System.IO.File]::ReadLines($faultLog)) {
            if ($line -match '^M2 exception code=([0-9A-Fa-f]{8})') {
                $code = $Matches[1].ToUpperInvariant()
                if ($code -ne '406D1388' -and $code -ne 'E0473458') { $faults[$code] = 1 + [int]$faults[$code] }
            }
        }
    }
    $census.host_fault_codes = @($faults.Keys | ForEach-Object { "$_ x$($faults[$_])" })
    $census.last_lines = @($tail.ToArray())
    return $census
}

if ($Profile -notmatch '^[A-Za-z0-9_-]+$') { throw 'Profile must be a simple name' }
foreach ($extra in $ExtraArgs) {
    if ($extra -notmatch '^--[a-z0-9_]+=') { throw "Extra arguments look like --name=value: $extra" }
    if ($extra -match '^--(game_data_root|user_data_root|cache_root|log_file|gpu_plugin)=') { throw "Set by the launcher: $extra" }
    if ($extra -match '^--(resolution_scale|draw_resolution_scale_x|draw_resolution_scale_y)=') { throw 'The rendering resolution is chosen with -RenderScale auto|1|1.5|2|3, not through -ExtraArgs' }
    if ($extra -match '^--license_mask=') { throw 'The licence mode is chosen with -License full|trial, not through -ExtraArgs' }
    if ($extra -match '^--user_language=') { throw 'Choose the game language with -GameLanguage en|fr|es|it|de or Settings.' }
    if ($extra -match '^--cl=') { throw 'The guest command line (developer options such as -level:) is for hidden test runs only: tools\run_milestone6.ps1 -TestLevel' }
    if ($extra -match '^--bind_settings=') { throw 'The developer settings overlay (F4) is enabled with -DevOverlay, not through -ExtraArgs' }
    if ($extra -match '^--bind_debug_overlay=') { throw 'The developer debug overlay (F3) is enabled with -DevOverlay, not through -ExtraArgs' }
}

if ($Summarize) {
    if (-not (Test-Path -LiteralPath $Summarize -PathType Container)) { throw "Not a directory: $Summarize" }
    $census = Get-LogCensus (Resolve-Path -LiteralPath $Summarize).Path
    $census.Remove('last_lines')
    $census.crash_report = (Test-Path -LiteralPath (Join-Path $Summarize 'r3hd_crash.txt'))
    $census | ConvertTo-Json -Depth 4
    exit 0
}

if ($Collect) {
    $latest = Get-ChildItem -LiteralPath $sessions -Directory -ErrorAction SilentlyContinue | Sort-Object Name | Select-Object -Last 1
    if (-not $latest) { throw "No playtest session under $sessions" }
    $zip = Join-Path $latest.FullName 'diagnostics.zip'
    $items = @(Get-ChildItem -LiteralPath $latest.FullName -File | Where-Object { $_.Name -match '\.(log|txt|json|dmp)$' })
    if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip }
    # G6-P74 (D-323): Windows PowerShell 5.1's Compress-Archive (Archive 1.0.1) resolves the -DestinationPath folder as a
    # wildcard (Resolve-Path -Path), so a home with [ ] wrote the archive into another matching folder or failed.
    Compress-Archive -LiteralPath ($items | ForEach-Object { $_.FullName }) -DestinationPath ([Management.Automation.WildcardPattern]::Escape($zip))
    Write-Host "Diagnostics of session $($latest.Name): $zip"
    Write-Host 'The archive contains file names and addresses from the game; keep it private.'
    exit 0
}

# --- presets (M27, D-060) ----------------------------------------------------------------------
# tools\r3hd_settings.py is the one resolver; it decides every setting a parameter did not name explicitly.
# D-138: the legacy -Mouse switch is an explicit -MouseCamera on.
if ($Mouse) {
    if ($PSBoundParameters.ContainsKey('MouseCamera') -and $MouseCamera -ne 'on') { throw '-Mouse and -MouseCamera off contradict each other' }
    $MouseCamera = 'on'
    $PSBoundParameters['MouseCamera'] = 'on'
}
# M30: -Fullscreen is an explicit -Display fullscreen.
if ($Fullscreen) {
    if ($PSBoundParameters.ContainsKey('Display') -and $Display -ne 'fullscreen') { throw '-Fullscreen and -Display windowed contradict each other' }
    $Display = 'fullscreen'
    $PSBoundParameters['Display'] = 'fullscreen'
}
$presetLabel = 'vanilla (launcher defaults)'
$presetWarnings = @()
$keyboard = $null
$controller = $null
# M32 (D-069): the resolver runs for every launch, because it also gives the keyboard map; without -Preset or
# -SettingsFile its preset values are the parameter defaults above (m27_settings_regression.py keeps them equal).
if ($true) {
    $settingParams = [ordered]@{ Revisit = 'revisit'; Pacing = 'pacing'; Display = 'display'; Cursor = 'cursor'; SaveClock = 'save_clock'; GameLanguage = 'game_language';
        Ultrawide = 'ultrawide'; FieldOfView = 'field_of_view'; Msaa = 'msaa'; RenderScale = 'render_scale'; LayerCoords = 'layer_coords'; TextureOrient = 'texture_orient'; RedCorrection = 'red_correction'; SkyClear = 'sky_clear'; LitUvScroll = 'lit_uv_scroll'; PowerSwirl = 'power_swirl'; BeamColor = 'beam_color'; LockonColor = 'lockon_far_color'; CrownCutout = 'crown_cutout'; EnemyOutfits = 'enemy_outfits'; SeamlessLoops = 'seamless_loops'; TextureFilter = 'texture_filter'; EdgeSmoothing = 'edge_smoothing'; SavingBox = 'saving_box'; VSync = 'display_vsync'; FrameGen = 'frame_gen'; FrameRateLimit = 'frame_rate_limit'; WindowSize = 'window_size'; ComboClose = 'combo_close';
        Diagnostics = 'diagnostics'; GameplaySubtitles = 'gameplay_subtitles'; SubtitleBackground = 'subtitle_background'; SubtitleSize = 'subtitle_size'; HudToggle = 'hud_toggle'; DiscordPresence = 'discord_presence'; DualSenseLight = 'dualsense_light'; DualSenseTrigger = 'dualsense_trigger';
        DualSenseTriggerStrength = 'dualsense_trigger_strength'; DualSenseSpeaker = 'dualsense_speaker'; DualSenseSpeakerVolume = 'dualsense_speaker_volume'; MouseCamera = 'mouse_camera'; MouseSensitivity = 'mouse_sensitivity'; MouseButtons = 'mouse_buttons'; ButtonPrompts = 'controller_prompts';
        ControllerCameraSensitivity = 'controller_camera_sensitivity'; ControllerInvertCamera = 'controller_invert_camera'; ControllerLeftDeadzone = 'controller_left_deadzone'; ControllerRightDeadzone = 'controller_right_deadzone';
        ControllerVibration = 'controller_vibration'; Brightness = 'brightness'; PictureScaling = 'picture_scaling'; ScaleWhenSlow = 'scale_when_slow'; MonoSound = 'mono_sound'; BackgroundSound = 'background_sound' }
    $resolverArgs = @((Join-Path $PSScriptRoot 'r3hd_settings.py'), 'resolve')
    if ($Preset) { $resolverArgs += @('--preset', $Preset) }
    if ($SettingsFile) { $resolverArgs += @('--settings', $SettingsFile) }
    $explicit = @($settingParams.Keys | Where-Object { $PSBoundParameters.ContainsKey($_) } |
        ForEach-Object { "$($settingParams[$_])=$(Get-Variable -Name $_ -ValueOnly)" })
    if ($explicit.Count) { $resolverArgs += '--explicit'; $resolverArgs += $explicit }
    if ($KeyLayout) { $resolverArgs += @('--key-layout', $KeyLayout) }
    # G6-P281 (D-510): only an installation's own settings can fall back to basic graphics after two failed starts.
    if ($homeSettings -and $SettingsFile -eq $homeSettings) { $resolverArgs += @('--sessions', $sessions) }
    # M29 (D-066): an installed copy (HOME\app\tools\play.ps1) carries its own Python runtime in HOME\app\python; a
    # repository has none there and uses Python from PATH, as before.
    $bundledPython = Join-Path $repo 'python\python.exe'
    $python = if (Test-Path -LiteralPath $bundledPython -PathType Leaf) { $bundledPython } else { 'python' }
    try { $resolverOut = & $python @resolverArgs | Out-String } catch { throw "The settings resolver (presets and the keyboard map) needs Python 3.11 on PATH in a repository: $($_.Exception.Message)" }
    if (-not $resolverOut.Trim()) { throw "Settings resolver failed without a result (exit code $LASTEXITCODE): tools\r3hd_settings.py" }
    $resolved = $resolverOut | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or $resolved.result -ne 'resolved') { throw "Settings refused: $($resolved.code): $($resolved.detail)" }
    foreach ($name in $settingParams.Keys) { Set-Variable -Name $name -Value ([string]$resolved.values.($settingParams[$name])) }
    if ($Preset -or $SettingsFile) { $presetLabel = $resolved.label }
    $presetWarnings = @($resolved.warnings)
    $keyboard = $resolved.keyboard
    $controller = $resolved.controller
    $ratePlan = $resolved.frame_rate
}
$effectiveFrameGen = $FrameGen
# G6-P199 (D-421): the frame rate settings decide the rate variables unless a research or diagnostic launch asks to
# keep the inherited ones (-ExperimentalHybridFrameGen, -DiagnosticRateEnvironment): those keep the earlier behaviour.
$rateSource = $(if ($ExperimentalHybridFrameGen -or $DiagnosticRateEnvironment) { 'diagnostic_environment' } else { 'settings' })
$rateEnvNames = @('R3HD_EXP_FRAMEGEN', 'R3HD_EXP_FRAMEGEN_OUTPUT_FPS', 'R3HD_EXP_NATIVE_FPS', 'R3HD_EXP_NATIVE_120',
    'R3HD_EXP_NATIVE_120_SKEL')
# Research and A/B switches that change native or frame generation behaviour; cleared in a normal launch.
$rateDiagNames = @('R3HD_EXP_NATIVE_120_ALPHA', 'R3HD_EXP_NATIVE_120_SKEL_PROBE', 'R3HD_EXP_NATIVE_RAND_REPLAY',
    'R3HD_EXP_NATIVE_ZERO_CLOCK', 'R3HD_EXP_NATIVE_UNLIMITED_VBLANK_SPIN', 'R3HD_EXP_NATIVE_VBLANK_PULLIN',
    'R3HD_EXP_NATIVE_WRITE_CENSUS', 'R3HD_EXP_NATIVE_CENSUS_WRITEWATCH', 'R3HD_EXP_NATIVE_CENSUS_WATCH',
    'R3HD_EXP_NATIVE_CENSUS_DUMP', 'R3HD_EXP_FRAMEGEN_HIDDEN_TEST')
if (-not $ratePlan) { throw 'Settings resolver gave no frame rate plan (tools\r3hd_settings.py frame_rate_plan).' }
$rateMode = $(if ($rateSource -eq 'settings') { [string]$ratePlan.mode } else { 'diagnostic_environment' })
# G6-P199 (D-424): generalized Frame Generation (above 120 FPS) shows its generated frames only with V-Sync off, so a
# normal launch applies the resolver's effective V-Sync (the stored choice is kept in settings.json). A research or
# diagnostic launch keeps the V-Sync it was given, as before.
$storedVSync = $VSync
$vsyncForced = $false
if ($rateSource -eq 'settings' -and $resolved.forced -and $resolved.forced.PSObject.Properties['display_vsync']) {
    $VSync = [string]$resolved.effective.display_vsync
    $vsyncForced = $true
}
# The exact rate variables a normal launch gives the game (a $null value removes an inherited one). -DryRun prints this
# table and the launch applies the same table, so a dry run shows what the game receives.
$rateEnv = [ordered]@{}
if ($rateSource -eq 'settings') {
    foreach ($name in $rateDiagNames) { $rateEnv[$name] = $null }
    foreach ($name in $rateEnvNames) {
        $value = [string]$ratePlan.env.$name
        $rateEnv[$name] = $(if ($value) { $value } else { $null })
    }
}
if ($rateSource -eq 'settings' -and $ratePlan.mode -in @('fg', 'fg_legacy120')) { $effectiveFrameGen = 'on' }
if ($ExperimentalFrameGenOutputFps -ne 0 -and -not $ExperimentalHybridFrameGen) {
    throw '-ExperimentalFrameGenOutputFps requires -ExperimentalHybridFrameGen.'
}
if ($ExperimentalHybridFrameGen) {
    $hybridModeOk = -not $env:R3HD_EXP_NATIVE_120 -or $env:R3HD_EXP_NATIVE_120 -cin @('0', 'off', 'decoupled')
    if ($ExperimentalFrameGenOutputFps -ne 0) {
        $hybridNativeOk = -not $env:R3HD_EXP_NATIVE_FPS -or
            ($env:R3HD_EXP_NATIVE_FPS -match '^[0-9]+$' -and 2 * [int]$env:R3HD_EXP_NATIVE_FPS -eq $ExperimentalFrameGenOutputFps)
        if ($FrameGen -ne 'off' -or $ExperimentalFrameGenOutputFps -lt 121 -or -not $hybridNativeOk -or -not $hybridModeOk) {
            throw '-ExperimentalFrameGenOutputFps needs FrameGen off, 121..360, a matching or unset R3HD_EXP_NATIVE_FPS and the decoupled research mode.'
        }
    } elseif ($FrameGen -ne 'off' -or $env:R3HD_EXP_NATIVE_FPS -cne '120' -or -not $hybridModeOk) {
        throw '-ExperimentalHybridFrameGen requires FrameGen off and the decoupled Native120 research configuration.'
    }
    $effectiveFrameGen = 'hybrid'
}
# M32: the keyboard map's runtime arguments. A keybind_* setting named in -ExtraArgs replaces the map's for that input
# (explicit wins); a combination with a modifier there ("Shift+Up") needs the runtime's exact modifier matching.
$keyArgs = @()
$keyText = 'none (-NoKeyboard)'
if (-not $NoKeyboard) {
    $named = @($ExtraArgs | Where-Object { $_ -match '^--keybind_[a-z_]+=' } | ForEach-Object { ($_ -split '=', 2)[0] })
    $keyArgs = @($keyboard.args | Where-Object { $named -notcontains (($_ -split '=', 2)[0]) })
    if (@($ExtraArgs | Where-Object { $_ -match '^--keybind_[a-z_]+=.*\+' }).Count -or @($ExtraArgs | Where-Object { $_ -match '^--mnk_modifier_keys=' }).Count) {
        $keyArgs = @($keyArgs | Where-Object { $_ -notmatch '^--mnk_modifier_keys=' })
    }
    $keyText = "$($keyboard.layout_name) ($($keyboard.state)$(if ($named.Count) { "; -ExtraArgs name $($named.Count) input(s)" }))"
}
# D-115: the controller button map (guest=physical pairs of the buttons that differ; empty = the original controls),
# passed as R3HD_PAD_MAP. The runtime applies it to physical pads only; the keyboard map above never changes with it.
$padMap = [string]$controller.env
$padText = "$($controller.state)$(if ($padMap) { ": $padMap" })"

# --- preflight ---------------------------------------------------------------------------------
$problems = @()
# M30: an installed copy (HOME\installer.json) is repaired by its installer, a repository is rebuilt.
$installed = $homeRoot -and (Test-Path -LiteralPath (Join-Path $homeRoot 'installer.json') -PathType Leaf)
$binHint = if ($installed) { 'run the installer again and choose this folder to repair it' } else { 'build with: cmd /c tools\build_milestone8.bat' }
$dataHint = if ($installed) { 'run the installer again and choose this folder to repair it; it may ask for your game package' } else { 'see tools\r3hd_intake.py' }
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { $problems += "Executable missing: $exe ($binHint)" }
foreach ($dll in 'rexruntime.dll', 'rexgpu-xenos.dll', 'ffmpeg.dll', 'mspack.dll') {
    if (-not (Test-Path -LiteralPath (Join-Path $bin $dll) -PathType Leaf)) { $problems += "Runtime library missing next to the executable: $dll ($binHint)" }
}
$problems += @(Get-R3hdRuntimeProblems $homeRoot $bin $env:SystemRoot)
$xex = Join-Path $game 'Default.xex'
if (-not (Test-Path -LiteralPath $xex -PathType Leaf)) { $problems += "Extracted game content missing: $xex ($dataHint)" }
elseif ((Get-FileSha256 $xex) -ne $xexSha256) { $problems += "Default.xex does not match the hash this build was translated from ($dataHint)" }
if (Get-Process r3hd -ErrorAction SilentlyContinue) { $problems += 'Another r3hd.exe is already running (Rayman 3 HD is already open)' }
if ($problems.Count) { $problems | ForEach-Object { Write-Host "PREFLIGHT: $_" }; throw 'Preflight failed' }

$stamp = (Get-Date).ToString('yyyyMMdd-HHmmss')
$session = Join-Path $sessions $stamp
$user = Join-Path $play "profiles/$Profile/user"
$cache = Join-Path $play 'cache'
$arguments = @(
    "--game_data_root=$game", "--user_data_root=$user", "--cache_root=$cache",
    '--gpu_plugin=xenos', "--log_level=$LogLevel", '--log_flush_interval=1',
    "--log_file=$(Join-Path $session 'runtime.log')",
    "--mnk_mode=$((-not $NoKeyboard).ToString().ToLowerInvariant())",
    "--fullscreen=$(($Display -eq 'fullscreen').ToString().ToLowerInvariant())"
)
if ($MouseCamera -eq 'on') {
    $mouseScale = [math]::Round([math]::Pow(2, ($MouseSensitivity - 50) / 25), 4).ToString('0.####', [Globalization.CultureInfo]::InvariantCulture)
    $arguments += '--mnk_mouse=true'
    $arguments += "--mnk_sensitivity=$mouseScale"
}
if ($MouseButtons -eq 'on') { $arguments += '--mnk_mouse_buttons=true' }
# D-114: the SDK's developer settings overlay (F4) is off unless -DevOverlay; BIN\r3hd.toml is set aside likewise.
if (-not $DevOverlay) { $arguments += '--bind_settings=None' }
if (-not $DevOverlay) { $arguments += '--bind_debug_overlay=None' }
$devConfig = Get-DevConfigPlan $bin $play $stamp $DevOverlay.IsPresent
$devText = switch ($devConfig.state) {
    'none' { "$(if ($DevOverlay) { 'on' } else { 'off' }); no $($devConfig.source)" }
    'kept' { "on (-DevOverlay); $($devConfig.source) is loaded as is" }
    default { "off; $($devConfig.source) moved unchanged to $($devConfig.target)" }
}
# M31 (D-068): diagnostics. standard = two rotated logs at most (the runtime keeps 20 by default).
if ($Diagnostics -eq 'standard') { $arguments += '--log_max_files=2' }
# Window size (M31). -Width / -Height are logical pixels as before; -WindowSize is physical and converted here.
$window = $null
if ($Width -gt 0 -and $Height -gt 0) {
    $arguments += "--window_width=$Width"; $arguments += "--window_height=$Height"
    $window = [ordered]@{ requested = "-Width $Width -Height $Height (logical)"; width = $Width; height = $Height; logical_width = $Width; logical_height = $Height; dpi = 0; fitted = $false; note = 'explicit -Width / -Height' }
} elseif ($Display -ne 'fullscreen') {
    $window = Get-WindowPlan $WindowSize (Get-PrimaryWorkArea)
    if ($window.logical_width -gt 0) { $arguments += "--window_width=$($window.logical_width)"; $arguments += "--window_height=$($window.logical_height)" }
}
# Rendering resolution (D-042). The target is the display mode in fullscreen (physical pixels, read with
# EnumDisplaySettings so desktop scaling does not shrink it), otherwise the window's physical size (M31).
$target = [ordered]@{ width = 1280; height = 720; source = 'default window' }
if ($Display -eq 'fullscreen') {
    $mode = Get-PrimaryDisplayMode
    if ($mode) { $target = [ordered]@{ width = $mode[0]; height = $mode[1]; source = 'primary display mode' } }
    else { $target.source = 'display mode unavailable, assumed 1280x720' }
} elseif ($window) { $target = [ordered]@{ width = $window.width; height = $window.height; source = "window ($($window.note))" } }
$windowText = if ($window) { "$($window.width)x$($window.height) ($($window.note); -WindowSize $WindowSize)" } else { 'not used (fullscreen)' }
# M31 (D-068): an installed home keeps its 10 newest sessions (this one included); a repository keeps all.
$sessionLimit = 10
$prune = if ($installed) { @(Get-SessionsToPrune $sessions ($sessionLimit - 1)) } else { @() }
$scale32 = $false
if ($RenderScale -eq 'auto') { $scale = Get-AutoRenderScale $target.width $target.height } elseif ($RenderScale -eq '1.5') { $scale = 1; $scale32 = $true } else { $scale = [int]$RenderScale }
$arguments += "--resolution_scale=$scale"
$columns = if ($Ultrawide -eq 'on' -and -not $scale32) { Get-WideColumns $scale $target.width $target.height ($RenderScale -eq 'auto') } else { $scale }
if ($columns -ne $scale) { $arguments += "--draw_resolution_scale_x=$columns" }
$arguments += $keyArgs
$gameLanguageId = @{ en = 1; fr = 4; es = 5; it = 6; de = 3 }[$GameLanguage]
$arguments += "--user_language=$gameLanguageId"
$renderW = if ($scale32) { 1920 } else { 1280 * $columns }
$renderH = if ($scale32) { 1080 } else { 720 * $scale }
$scaleRecord = if ($scale32) { 1.5 } else { $scale }
$renderText = "${renderW}x${renderH} internal image (scale $scaleRecord, -RenderScale $RenderScale), shown in $($target.width)x$($target.height) ($($target.source))"
$arguments += $ExtraArgs
# The host sets licence bit 0 by default (D-032); trial mode is requested through R3HD_TRIAL. No mask is passed here.
$licenseMask = if ($License -eq 'full') { 1 } else { 0 }
$licenseText = if ($licenseMask -eq 1) { 'full version (build default: license_mask=1; a compatibility setting, not verified ownership)' }
               else { 'trial (R3HD_TRIAL: license_mask=0; no saving)' }

# M33 (D-070): data-only mods under PLAYROOT\mods (an installation: HOME\mods). tools\r3hd_mods.py validates them and
# compiles the enabled ones into a verified plan under the cache, named in R3HD_MODS_PLAN; the runtime overlays it on
# game-file reads and never writes a game file. A mod that does not apply is left out with a note; -Mods off, no
# enabled mod or an unreadable mod list launches the game's own data. Never part of Vanilla / HD+ / Custom.
$modsRoot = Join-Path $play 'mods'
$modsText = 'none installed'
$modsPlan = ''
$texReplace = ''   # G6-P202 (D-428): the larger-picture manifest; independent of the byte-range plan
$achText = ''
$modsNotes = @()
$structuralMarker = $null
if ($Mods -eq 'off') { $modsText = 'off (-Mods off)' }
elseif (Test-Path -LiteralPath (Join-Path $modsRoot 'state.json') -PathType Leaf) {
    # G5-P4b (D-248): the same call the hidden recovery test makes (Invoke-R3hdModsPlan above)
    $modsOut = Invoke-R3hdModsPlan $python $PSScriptRoot $modsRoot (Join-Path $cache 'mods') $game $homeRoot $stamp $DryRun.IsPresent
    if (-not $modsOut -or $modsOut.result -ne 'ok') {
        $modsText = 'none applied'
        $modsNotes += "the mod list could not be used ($(if ($modsOut) { "$($modsOut.code): $($modsOut.detail)" } else { 'no result' })); the game's own data is used"
    } else {
        foreach ($m in @($modsOut.mods)) {
            if ($m.enabled -and $m.state -ne 'active') { $modsNotes += "$($m.id) is not applied: $($m.code) $($m.detail)" }
            foreach ($s in @($m.shadowed)) { if ($s) { $modsNotes += "$($m.id): $s is covered by a mod of higher priority" } }
            foreach ($s in @($m.hires_notes)) { if ($s) { $modsNotes += "$($m.id): $s" } }   # G6-P203 (D-429)
        }
        $active = @($modsOut.active)
        $hiresText = if ($modsOut.hires) { ", $($modsOut.hires) larger textures" } else { '' }
        $modsText = if ($active.Count) { "$($active -join ', ') ($($modsOut.ranges) ranges$hiresText)" } else { 'none enabled' }
        if (-not $DryRun -and $active.Count -and $modsOut.plan) { $modsPlan = [string]$modsOut.plan }
        if (-not $DryRun -and $active.Count -and $modsOut.texture_replace) { $texReplace = [string]$modsOut.texture_replace }
        # G5-P2b (D-245): development-only structural transactions arm a recovery marker before the game starts
        if (-not $DryRun -and $modsPlan -and $modsOut.structural_marker) {
            $structuralMarker = $modsOut.structural_marker
            $modsNotes += "development structural session armed ($(@($structuralMarker.levels) -join ', '))"
        }
        if ($modsOut.structural_recovery -and $modsOut.structural_recovery -ne 'none') {
            $modsNotes += "structural mods are off: an earlier structural session did not end normally"
        }
        # D-101: display text for the Achievements overlay from the active mods (English where none or stale).
        if (-not $DryRun -and $active.Count -and $modsOut.achievement_text) { $achText = [string]$modsOut.achievement_text }
    }
}

# D-139: the in-game PC Settings panel (F4) shows this launch's values and saves through the engine of this home, only
# when the launch uses the home's own settings.json (no -Preset / other -SettingsFile); otherwise it is session-only.
$pcsetHome = ''; $pcsetPython = ''; $pcsetApp = ''
if ($installed -and $homeSettings -and $SettingsFile -eq $homeSettings) {
    $pcsetPython = if ($python -eq 'python') { [string](Get-Command python -ErrorAction SilentlyContinue).Source } else { $python }
    if ($pcsetPython) { $pcsetHome = $homeRoot }
    $candidate = Join-Path $repo 'r3hd_launcher.exe'
    if ($pcsetHome -and (Test-Path -LiteralPath $candidate -PathType Leaf)) { $pcsetApp = $candidate }
}
$pcsetText = if ($pcsetHome) { "F4; saves to $pcsetHome" } else { 'F4; this session only (no installation settings)' }
if ($DryRun) {
    Write-Host 'DRY RUN - nothing was started.'
    Write-Host "executable : $exe"
    Write-Host "sha256     : $(Get-FileSha256 $exe)"
    Write-Host "session    : $session"
    Write-Host "profile    : $user"
    Write-Host "game data  : $game"
    Write-Host "bin dir    : $bin"
    Write-Host "play root  : $play"
    Write-Host "settings   : $SettingsFile"
    Write-Host "licence    : $licenseText"
    Write-Host "preset     : $presetLabel"
    $presetWarnings | ForEach-Object { Write-Host "preset note: $_" }
    Write-Host "display    : $Display"
    Write-Host "window     : $windowText"
    Write-Host "rendering  : $renderText"
    if ($scale32) { Write-Host "scale 3:2  : R3HD_RENDER_SCALE_3_2=1" }
    Write-Host "diagnostics: $Diagnostics; sessions kept: $(if ($installed) { "$sessionLimit newest (would remove $($prune.Count))" } else { 'all (not an installed home)' })"
    Write-Host "revisit    : $Revisit"
    Write-Host "cursor     : $Cursor"
    Write-Host "save clock : $SaveClock"
    Write-Host "game lang  : $GameLanguage (text, subtitles, voices; translation mods may override text)"
    Write-Host "layer coord: $LayerCoords"
    Write-Host "combo close: $ComboClose"
    Write-Host "texture ori: $TextureOrient"
    Write-Host "red correct: $RedCorrection"
    Write-Host "sky clear  : $SkyClear"
    Write-Host "lit uv scrl: $LitUvScroll"
    Write-Host "power swirl: $PowerSwirl"
    Write-Host "beam color : $BeamColor"
    Write-Host "lockon far : $LockonColor"
    Write-Host "crown cut  : $CrownCutout"
    Write-Host "outfits    : $EnemyOutfits"
    Write-Host "loops      : $SeamlessLoops"
    Write-Host "picture    : filter=$TextureFilter edges=$EdgeSmoothing saving box=$SavingBox ultrawide=$Ultrawide view=$FieldOfView msaa=$Msaa scaling=$PictureScaling lower when slow=$ScaleWhenSlow"
    Write-Host ("v-sync     : $VSync" + $(if ($vsyncForced -and $storedVSync -ne $VSync) { " (stored $storedVSync; off while Frame Generation is above 120 FPS)" } else { '' }))
    Write-Host ("rate env   : " + $(if ($rateSource -eq 'settings') { (@($rateEnv.Keys | ForEach-Object { "$_=$(if ($null -eq $rateEnv[$_]) { '(unset)' } else { $rateEnv[$_] })" }) -join ' ') } else { 'inherited (-DiagnosticRateEnvironment / research switch)' }))
    Write-Host ("frame rate : limit=$FrameRateLimit mode=$rateMode" + $(if ($rateSource -eq 'settings') { " output=$($ratePlan.output_fps) source=$($ratePlan.source_fps)" } else { ' (inherited R3HD_EXP_* rate variables)' }))
    Write-Host ("frame gen  : $effectiveFrameGen" + $(if ($ExperimentalHybridFrameGen) { " output_fps=$(if ($ExperimentalFrameGenOutputFps) { $ExperimentalFrameGenOutputFps } else { 240 })" } else { '' }))
    Write-Host "gameplay sub: $GameplaySubtitles"
    Write-Host "hud toggle  : $HudToggle"
    Write-Host "dualsense  : light=$DualSenseLight trigger=$DualSenseTrigger strength=$DualSenseTriggerStrength speaker=$DualSenseSpeaker speaker_volume=$DualSenseSpeakerVolume"
    Write-Host "mouse      : camera=$MouseCamera sensitivity=$MouseSensitivity buttons=$MouseButtons"
    Write-Host "keyboard   : $keyText"
    Write-Host "controller : $padText"
    Write-Host "sticks     : left_deadzone=$ControllerLeftDeadzone right_deadzone=$ControllerRightDeadzone camera=$ControllerCameraSensitivity invert=$ControllerInvertCamera"
    Write-Host "comfort    : vibration=$ControllerVibration brightness=$Brightness mono_sound=$MonoSound background_sound=$BackgroundSound"
    Write-Host "button prompts: $ButtonPrompts (artwork preference; applies on next launch)"
    Write-Host "mods       : $modsText"
    Write-Host "pc settings: $pcsetText"
    $modsNotes | ForEach-Object { Write-Host "mods note  : $_" }
    Write-Host "dev overlay: $(if ($devConfig.state -eq 'set_aside') { $devText -replace ' moved unchanged ', ' would be moved unchanged ' } else { $devText })"
    $arguments | ForEach-Object { Write-Host "argument   : $_" }
    exit 0
}
$agent = $env:AI_AGENT -or $env:CLAUDECODE -or $env:CLAUDE_CODE_SESSION_ID
if ($agent -and -not $AllowFromAgent) {
    throw 'This shell belongs to an automated agent. The visible playtest window is started by a person (or with -AllowFromAgent after explicit approval).'
}

# --- launch ------------------------------------------------------------------------------------
# M31 (D-068): older session folders of an installed home; a folder that cannot be removed is left for next time.
$pruned = 0
foreach ($old in $prune) { try { Remove-Item -LiteralPath $old.FullName -Recurse -Force -ErrorAction Stop; $pruned++ } catch { } }
Move-DevConfig $devConfig
New-Item -ItemType Directory -Path $session, $user, $cache -Force | Out-Null
# Written before the launch so the selected licence mode is on record even if this script is interrupted.
# G6-P177 (D-393): supervisor_pid is this script's own process, so the RecompLauncher Settings relay can follow the
# exact session supervisor of this home (r3hd_portable.py recomplauncher_settings) instead of any r3hd.exe.
[ordered]@{ session = $stamp; supervisor_pid = $PID; profile = $Profile; preset = $presetLabel; settings_file = $SettingsFile; license_mode = $License; license_mask = $licenseMask; display = $Display; window = $window; render_scale = $scaleRecord; render_scale_option = $RenderScale; pacing = $Pacing; revisit = $Revisit; cursor = $Cursor; save_clock = $SaveClock; game_language = $GameLanguage; layer_coords = $LayerCoords; texture_orient = $TextureOrient; red_correction = $RedCorrection; sky_clear = $SkyClear; lit_uv_scroll = $LitUvScroll; power_swirl = $PowerSwirl; beam_color = $BeamColor; lockon_far_color = $LockonColor; crown_cutout = $CrownCutout; enemy_outfits = $EnemyOutfits; seamless_loops = $SeamlessLoops; texture_filter = $TextureFilter; edge_smoothing = $EdgeSmoothing; saving_box = $SavingBox; ultrawide = $Ultrawide; msaa = $Msaa; display_vsync = $VSync; display_vsync_preference = $storedVSync; frame_gen = $effectiveFrameGen; frame_rate_limit = $FrameRateLimit; frame_rate_mode = $rateMode; frame_rate_output_fps = $(if ($rateSource -eq 'settings') { [string]$ratePlan.output_fps } else { $null }); frame_rate_source_fps = $(if ($rateSource -eq 'settings') { [string]$ratePlan.source_fps } else { $null }); frame_gen_output_fps = $(if ($ExperimentalHybridFrameGen) { if ($ExperimentalFrameGenOutputFps) { $ExperimentalFrameGenOutputFps } else { 240 } } else { $null }); combo_close = $ComboClose; gameplay_subtitles = $GameplaySubtitles; hud_toggle = $HudToggle; diagnostics = $Diagnostics; dualsense_light = $DualSenseLight; dualsense_trigger = $DualSenseTrigger; dualsense_trigger_strength = $DualSenseTriggerStrength; dualsense_speaker = $DualSenseSpeaker; dualsense_speaker_volume = $DualSenseSpeakerVolume; mouse_camera = $MouseCamera; mouse_sensitivity = $MouseSensitivity; mouse_buttons = $MouseButtons; keyboard = $keyText; controller = $padText; controller_left_deadzone = $ControllerLeftDeadzone; controller_right_deadzone = $ControllerRightDeadzone; controller_camera_sensitivity = $ControllerCameraSensitivity; controller_vibration = $ControllerVibration; brightness = $Brightness; picture_scaling = $PictureScaling; scale_when_slow = $ScaleWhenSlow; mono_sound = $MonoSound; background_sound = $BackgroundSound; controller_prompts = $ButtonPrompts; mods = $modsText; mods_notes = $modsNotes; dev_overlay = $devText; sessions_removed = $pruned; render_target = $target; arguments = $arguments } |
    ConvertTo-Json -Depth 3 | Set-Content -LiteralPath (Join-Path $session 'launch.json') -Encoding UTF8
$testOnly = 'R3HD_NONINTRUSIVE', 'R3HD_TEST_SECONDS', 'R3HD_INPUT_SCHEDULE', 'R3HD_INPUT_FOLLOW', 'R3HD_M5_CAPTURE',
    'R3HD_FRAME_REQUEST', 'R3HD_AUDIO_CAPTURE', 'R3HD_AUDIO_AFTER', 'R3HD_M5_VB_RESIDENCY_CACHE', 'R3HD_PLAY', 'R3HD_TRIAL',
    'R3HD_FRAME_TRACE', 'R3HD_VBLANK_SPIN_US', 'R3HD_TEST_WORLD_END', 'R3HD_TEST_COMBO_CLOSE', 'R3HD_TEST_COMBO_PLAYTEST', 'R3HD_TEST_COMBO_CAPTURE', 'R3HD_TEST_SKY_CLEAR', 'R3HD_TEST_CROWN_BLEND', 'R3HD_TEST_G6P89_SCALE_3_2', 'R3HD_TEST_VK_NO_D24S8', 'R3HD_HUD_INPUT_TEST',
    'R3HD_SAVE_FAULT', 'R3HD_SAVE_COMMIT', 'R3HD_CURSOR', 'R3HD_TIMEZONE',
    'R3HD_M22_DRAW_TRACE', 'R3HD_M22_AUDIO', 'R3HD_AUDIO_AUDIBLE', 'R3HD_M24_EVENTS', 'R3HD_DIAGNOSTICS', 'R3HD_KEYMAP_TEST', 'R3HD_PADMAP_TEST', 'R3HD_PAD_MAP', 'R3HD_PADTUNE_TEST', 'R3HD_PADTUNE_TEST_DUTY', 'R3HD_PAD_LEFT_DEADZONE', 'R3HD_PAD_RIGHT_DEADZONE', 'R3HD_PAD_CAMERA', 'R3HD_PAD_INVERT', 'R3HD_VIBRATION', 'R3HD_BRIGHTNESS', 'R3HD_UPSCALE', 'R3HD_SCALE_WHEN_SLOW', 'R3HD_SOUND_MONO', 'R3HD_SOUND_BACKGROUND', 'R3HD_DISCORD', 'R3HD_DS_LIGHT', 'R3HD_DS_TRIGGER', 'R3HD_DS_TRIGGER_STRENGTH', 'R3HD_DS_SPEAKER', 'R3HD_DS_SPEAKER_VOLUME', 'R3HD_ACH_TEXT',
    'R3HD_DRAW_SCALE', 'R3HD_HUD_MASK', 'R3HD_TEST_RESCALE_FAIL', 'R3HD_TEST_AWAY', 'R3HD_LIVE_TEST', 'R3HD_PCSET_TEST', 'R3HD_PCSET_HOME', 'R3HD_PCSET_PYTHON', 'R3HD_PCSET_TOOLS', 'R3HD_PCSET_SESSION', 'R3HD_PCSET_SETTINGS_APP', 'R3HD_PCSET_REVISION', 'R3HD_BUTTON_PROMPTS', 'R3HD_BUTTON_PROMPTS_PLAN', 'R3HD_BUTTON_PROMPTS_TEST', 'R3HD_BUTTON_PROMPTS_EFFECTIVE',
    'R3HD_EXP_FRAMEGEN_CAPTURE_DIR', 'R3HD_EXP_FRAMEGEN_CAPTURE_MIDPOINT', 'R3HD_EXP_FRAMEGEN_MODE', 'R3HD_FG_SPIN_US',
    'R3HD_EXP_NATIVE_120_CAPTURE_DIR', 'R3HD_EXP_NATIVE_120_CAPTURE_START', 'R3HD_EXP_NATIVE_120_CAPTURE_COUNT',
    'R3HD_XMA_STREAM_END', 'R3HD_MUSIC_SPLICE'
$saved = @{}
foreach ($name in $testOnly) { $saved[$name] = [Environment]::GetEnvironmentVariable($name); [Environment]::SetEnvironmentVariable($name, $null) }
$env:R3HD_PLAY = '1'
$env:R3HD_DISCORD = $DiscordPresence
$env:R3HD_BUTTON_PROMPTS = $ButtonPrompts
$buttonPromptsPlan = ''
# G6-P272 (D-500): also with Xbox prompts, so that PC Settings can change to PlayStation while the game runs. Drawn once, then kept.
$promptArgs = @((Join-Path $PSScriptRoot 'r3hd_button_prompts.py'), '--game-dir', $game, '--cache', (Join-Path $cache 'button_prompts'))
if ($modsPlan) { $promptArgs += @('--mods-plan', $modsPlan) }
$promptOut = $null
try { $promptOut = (& $python @promptArgs | Out-String) | ConvertFrom-Json } catch { $promptOut = $null }
if ($LASTEXITCODE -eq 0 -and $promptOut -and $promptOut.result -eq 'ok' -and $promptOut.plan) {
    $buttonPromptsPlan = [string]$promptOut.plan
} elseif ($ButtonPrompts -ne 'xbox') {
    Write-Warning "Button prompts: existing artwork retained ($(if ($promptOut) { $promptOut.reason } else { 'artwork plan unavailable' }))."
}
$env:R3HD_BUTTON_PROMPTS_PLAN = $(if ($buttonPromptsPlan) { $buttonPromptsPlan } else { $null })
$env:R3HD_DS_LIGHT = $DualSenseLight
$env:R3HD_DS_TRIGGER = $DualSenseTrigger
$env:R3HD_DS_TRIGGER_STRENGTH = [string]$DualSenseTriggerStrength
$env:R3HD_DS_SPEAKER = $DualSenseSpeaker
$env:R3HD_DS_SPEAKER_VOLUME = [string]$DualSenseSpeakerVolume
$env:R3HD_PAD_MAP = $padMap  # D-115 (empty: the variable stays unset, the original controls)
$env:R3HD_PAD_LEFT_DEADZONE = [string]$ControllerLeftDeadzone  # G6-P205 (D-432)
$env:R3HD_PAD_RIGHT_DEADZONE = [string]$ControllerRightDeadzone
$env:R3HD_PAD_CAMERA = [string]$ControllerCameraSensitivity
$env:R3HD_PAD_INVERT = $ControllerInvertCamera
$env:R3HD_VIBRATION = [string]$ControllerVibration  # G6-P263 (D-490)
$env:R3HD_BRIGHTNESS = [string]$Brightness
$env:R3HD_UPSCALE = $PictureScaling  # G6-P272 (D-501)
$env:R3HD_SCALE_WHEN_SLOW = $ScaleWhenSlow
$env:R3HD_SOUND_MONO = $MonoSound  # G6-P269 (D-495)
$env:R3HD_SOUND_BACKGROUND = $BackgroundSound
# D-139: what the in-game PC Settings panel needs (decided above; empty values leave the variables unset).
$env:R3HD_PCSET_SESSION = (@($settingParams.Keys | ForEach-Object { "$($settingParams[$_])=$(Get-Variable -Name $_ -ValueOnly)" }) -join ';')
if ($pcsetHome) {
    $env:R3HD_PCSET_HOME = $pcsetHome
    $env:R3HD_PCSET_PYTHON = $pcsetPython
    $env:R3HD_PCSET_TOOLS = $PSScriptRoot
    if ($pcsetApp) { $env:R3HD_PCSET_SETTINGS_APP = $pcsetApp }
    # G6-P227 acceptance 3 (E-728): the settings.json this launch started from, as the engine names it (SHA-256 of its
    # bytes). The page offers the launcher's changes only when the file is another one, never after its own Apply.
    $env:R3HD_PCSET_REVISION = Get-FileSha256 $homeSettings
}
$savedVblank = $env:R3HD_VBLANK
$env:R3HD_VBLANK = $(if ($Pacing -eq 'precise') { 'deadline' } else { 'poll' })
$savedRevisit = $env:R3HD_REVISIT
$env:R3HD_REVISIT = $Revisit
$savedLayers = $env:R3HD_LAYER_COORDS
$savedWater = $env:R3HD_WATER_LAYERS
$env:R3HD_LAYER_COORDS = $LayerCoords
$env:R3HD_WATER_LAYERS = $null
$savedOrient = $env:R3HD_TEXTURE_ORIENT
$env:R3HD_TEXTURE_ORIENT = $TextureOrient
$savedRedCorrection = $env:R3HD_RED_CORRECTION
$env:R3HD_RED_CORRECTION = $RedCorrection
$savedSkyClear = $env:R3HD_SKY_CLEAR
$env:R3HD_SKY_CLEAR = $SkyClear
$savedLitUvScroll = $env:R3HD_LIT_UV_SCROLL
$env:R3HD_LIT_UV_SCROLL = $LitUvScroll
$savedPowerSwirl = $env:R3HD_POWER_SWIRL
$env:R3HD_POWER_SWIRL = $PowerSwirl
$savedBeamColor = $env:R3HD_BEAM_COLOR
$env:R3HD_BEAM_COLOR = $BeamColor
$savedLockonColor = $env:R3HD_LOCKON_COLOR
$env:R3HD_LOCKON_COLOR = $LockonColor
$savedCrownCutout = $env:R3HD_CROWN_CUTOUT
$env:R3HD_CROWN_CUTOUT = $CrownCutout
$savedEnemyOutfits = $env:R3HD_ENEMY_OUTFITS
$env:R3HD_ENEMY_OUTFITS = $EnemyOutfits
$savedSeamlessLoops = $env:R3HD_SEAMLESS_LOOPS
$env:R3HD_SEAMLESS_LOOPS = $SeamlessLoops
$savedTextureFilter = $env:R3HD_TEXTURE_FILTER
$env:R3HD_TEXTURE_FILTER = $TextureFilter
$savedEdgeSmoothing = $env:R3HD_EDGE_SMOOTHING
$env:R3HD_EDGE_SMOOTHING = $EdgeSmoothing
$savedSavingBox = $env:R3HD_SAVING_BOX
$env:R3HD_SAVING_BOX = $SavingBox
$savedUltrawide = $env:R3HD_ULTRAWIDE
$env:R3HD_ULTRAWIDE = $Ultrawide
$savedFieldOfView = $env:R3HD_FIELD_OF_VIEW
$env:R3HD_FIELD_OF_VIEW = $FieldOfView
$savedMsaa = $env:R3HD_MSAA
$env:R3HD_MSAA = $Msaa
$savedDisplayVSync = $env:R3HD_DISPLAY_VSYNC
$env:R3HD_DISPLAY_VSYNC = $VSync
# G6-P311 (D-540): Windows' records of the graphics card's work, for a week after a start that lost the card.
$savedGpuRecords = $env:R3HD_GPU_RECORDS
$env:R3HD_GPU_RECORDS = $(if ($resolved -and $resolved.gpu_records) { '1' } else { $savedGpuRecords })
$savedRateEnv = @{}
foreach ($name in $rateEnvNames + $rateDiagNames) { $savedRateEnv[$name] = [Environment]::GetEnvironmentVariable($name) }
if ($rateSource -eq 'settings') {
    # G6-P199 (D-421): every rate variable comes from the plan's table (see $rateEnv); research switches are cleared.
    foreach ($name in $rateEnv.Keys) { [Environment]::SetEnvironmentVariable($name, $rateEnv[$name]) }
} else {
    $env:R3HD_EXP_FRAMEGEN = $(if ($FrameGen -eq 'on') { '1' } else { $null })
    if ($ExperimentalHybridFrameGen) { $env:R3HD_EXP_FRAMEGEN = 'hybrid' }
    $env:R3HD_EXP_FRAMEGEN_OUTPUT_FPS = $(if ($ExperimentalHybridFrameGen -and $ExperimentalFrameGenOutputFps -ne 0) { [string]$ExperimentalFrameGenOutputFps } else { $null })
}
$savedComboClose = $env:R3HD_COMBO_CLOSE
$env:R3HD_COMBO_CLOSE = $ComboClose
$savedGameplaySubs = $env:R3HD_GAMEPLAY_SUBTITLES
$env:R3HD_GAMEPLAY_SUBTITLES = $GameplaySubtitles
$savedSubtitleBg = $env:R3HD_SUBTITLE_BACKGROUND
$env:R3HD_SUBTITLE_BACKGROUND = $SubtitleBackground
$savedSubtitleSize = $env:R3HD_SUBTITLE_SIZE
$env:R3HD_SUBTITLE_SIZE = $SubtitleSize
$savedHudToggle = $env:R3HD_HUD_TOGGLE
$env:R3HD_HUD_TOGGLE = $HudToggle
$savedRenderScale32 = $env:R3HD_RENDER_SCALE_3_2
$env:R3HD_RENDER_SCALE_3_2 = $(if ($scale32) { '1' } else { $null })
# M33: the verified mod plan, or none (a value from the caller's environment never reaches a playtest).
$savedModsPlan = $env:R3HD_MODS_PLAN
$env:R3HD_MODS_PLAN = $(if ($modsPlan) { $modsPlan } else { $null })
# G6-P202 (D-428): the same rule for the larger-picture manifest; the texture identification log (every DXT base level
# the game loads, once per identity) only with -Diagnostics detailed.
$savedTexReplace = $env:R3HD_TEXTURE_REPLACE
$savedTexReplaceLog = $env:R3HD_TEXTURE_REPLACE_LOG
$env:R3HD_TEXTURE_REPLACE = $(if ($texReplace) { $texReplace } else { $null })
$env:R3HD_TEXTURE_REPLACE_LOG = $(if ($Diagnostics -eq 'detailed') { '1' } else { $null })
if ($achText) { $env:R3HD_ACH_TEXT = $achText }
# M21: set after the test-only names were cleared above; the finally block restores the caller's values.
if ($Cursor -eq 'visible') { $env:R3HD_CURSOR = 'visible' }
if ($SaveClock -eq 'utc') { $env:R3HD_TIMEZONE = 'utc' }
# M31: the runtime samples its repetitive known lines in a playtest session unless detailed diagnostics are chosen.
if ($Diagnostics -eq 'detailed') { $env:R3HD_DIAGNOSTICS = 'detailed' }
if ($License -eq 'trial') { $env:R3HD_TRIAL = '1' }
$started = Get-Date
$exitCode = $null
$startError = $null
$structuralEnd = $null
try {
    $quoted = ($arguments | ForEach-Object { '"' + ($_ -replace '(\\+)$', '$1$1') + '"' }) -join ' '
    Write-Host "Licence mode: $licenseText"
    Write-Host "Preset: $presetLabel"
    $presetWarnings | ForEach-Object { Write-Host "Preset note: $_" }
    Write-Host "Rendering: $renderText"
    Write-Host "Frame pacing: $Pacing"
    Write-Host "Revisit mode: $Revisit"
    Write-Host "Mouse cursor: $Cursor; save clock: $SaveClock; layer coordinates: $LayerCoords; texture orientation: $TextureOrient; gameplay subtitles: $GameplaySubtitles"
    Write-Host "Mods: $modsText"
    Write-Host "In-game PC Settings: $pcsetText"
    $modsNotes | ForEach-Object { Write-Host "Mods note: $_" }
    if ($DevOverlay -or $devConfig.state -ne 'none') { Write-Host "Developer overlays (F3/F4): $devText" }
    Write-Host "Starting r3hd (session $stamp). Close the window or press Alt+F4 to quit."
    # M16 (D-045): keep a copy of the profile as it is now and after every change (one save entry per level
    # reached). Read-only on the profile; a keeper problem never stops or delays the session.
    # The copy is taken before the start: the game may change the profile as soon as its process exists.
    $keeper = $null
    $keeperCreated = $false
    try {
        . (Join-Path $PSScriptRoot 'play_savekeeper.ps1')
        $keeper = New-SaveKeeper $user (Join-Path $play "save_history/$stamp")
        $keeperCreated = -not (Test-Path -LiteralPath $keeper.HistoryRoot)
        [void](Update-SaveKeeper $keeper 'before the session' -Final)
    } catch { Write-Host "Save keeper unavailable: $($_.Exception.Message)"; $keeper = $null }
    # G6-P73 (D-322): a start that Windows refuses is recorded (session.json, support report) instead of ending here.
    $process = $null
    try { $process = Start-R3hdGameProcess $exe $quoted $session } catch { $startError = $_ }
    if (-not $process) {
        # Only a thrown start proves that no process exists; without one (no error, no object) the copy is kept.
        if ($startError) {
            try { if (Remove-R3hdUnstartedSnapshot $keeper $keeperCreated) { $keeper = $null } } catch { }
            # G6-P74 (D-323): the development structural marker this attempt armed is ended the same way (see above).
            if ($structuralMarker) {
                try { $structuralEnd = Clear-R3hdUnstartedStructuralSession $python $PSScriptRoot $modsRoot $stamp $structuralMarker }
                catch { $structuralEnd = [ordered]@{ cleared = $false; reason = $_.Exception.Message } }
            }
        }
        else { $startError = 'Start-Process returned no process object' }
    } else {
        $script:gameProcessStarted = $true
        while (-not $process.WaitForExit(2000)) {
            if ($keeper) { try { [void](Update-SaveKeeper $keeper 'changed during the session') } catch { $keeper.Pending = $null } }
        }
        $process.WaitForExit()
        $exitCode = $process.ExitCode
        # G5-P2b (D-245), G5-P4b (D-248): the marker of a development structural session is cleared only after an orderly
        # exit (exit code 0, no crash report and the runtime's orderly-shutdown line) for this session and plan; otherwise
        # it stays and the next launch refuses structural mods. Nothing here names a cause.
        if ($structuralMarker) {
            try { [void](Complete-R3hdStructuralSession $python $PSScriptRoot $modsRoot $stamp $structuralMarker $session $exitCode) } catch { }
        }
        if ($keeper) { try { [void](Update-SaveKeeper $keeper 'after the session' -Final) } catch { } }
        # M18 (D-047): a save that resumes in the end-of-game hub with the campaign unfinished cannot reach the Tower
        # of the Leptys. Read-only check; the profile is not changed.
        try {
            foreach ($slot in @(Get-StrandedSlots $user)) {
                Write-Host "WARNING: save '$slot' now resumes in the end-of-game hub although the campaign is not finished."
                Write-Host "         Earlier states of this profile are under $historyText (see reports\milestone18\REPORT.md)."
            }
        } catch { }
    }
} finally {
    foreach ($name in $testOnly) { [Environment]::SetEnvironmentVariable($name, $saved[$name]) }
    $env:R3HD_VBLANK = $savedVblank
    $env:R3HD_REVISIT = $savedRevisit
    $env:R3HD_LAYER_COORDS = $savedLayers
    $env:R3HD_WATER_LAYERS = $savedWater
    $env:R3HD_TEXTURE_ORIENT = $savedOrient
    $env:R3HD_RED_CORRECTION = $savedRedCorrection
    $env:R3HD_SKY_CLEAR = $savedSkyClear
    $env:R3HD_LIT_UV_SCROLL = $savedLitUvScroll
    $env:R3HD_POWER_SWIRL = $savedPowerSwirl
    $env:R3HD_BEAM_COLOR = $savedBeamColor
    $env:R3HD_LOCKON_COLOR = $savedLockonColor
    $env:R3HD_CROWN_CUTOUT = $savedCrownCutout
    $env:R3HD_ENEMY_OUTFITS = $savedEnemyOutfits
    $env:R3HD_SEAMLESS_LOOPS = $savedSeamlessLoops
    $env:R3HD_TEXTURE_FILTER = $savedTextureFilter
    $env:R3HD_EDGE_SMOOTHING = $savedEdgeSmoothing
    $env:R3HD_SAVING_BOX = $savedSavingBox
    $env:R3HD_ULTRAWIDE = $savedUltrawide
    $env:R3HD_FIELD_OF_VIEW = $savedFieldOfView
    $env:R3HD_MSAA = $savedMsaa
    $env:R3HD_DISPLAY_VSYNC = $savedDisplayVSync
    $env:R3HD_GPU_RECORDS = $savedGpuRecords
    foreach ($name in $savedRateEnv.Keys) { [Environment]::SetEnvironmentVariable($name, $savedRateEnv[$name]) }
    $env:R3HD_COMBO_CLOSE = $savedComboClose
    $env:R3HD_GAMEPLAY_SUBTITLES = $savedGameplaySubs
    $env:R3HD_SUBTITLE_BACKGROUND = $savedSubtitleBg
    $env:R3HD_SUBTITLE_SIZE = $savedSubtitleSize
    $env:R3HD_HUD_TOGGLE = $savedHudToggle
    $env:R3HD_RENDER_SCALE_3_2 = $savedRenderScale32
    $env:R3HD_MODS_PLAN = $savedModsPlan
    $env:R3HD_TEXTURE_REPLACE = $savedTexReplace
    $env:R3HD_TEXTURE_REPLACE_LOG = $savedTexReplaceLog
}
$ended = Get-Date

# --- summary -----------------------------------------------------------------------------------
if ($startError) {
    # G6-P73 (D-322): Windows did not create the game process. session.json is a launcher-only record of the attempt:
    # no PID, exit code, duration, log or crash fields, because no game ran (its settings are in launch.json).
    $startText = if ($startError -is [Management.Automation.ErrorRecord]) {
        "$($startError.Exception.GetType().FullName): $startError ($($startError.FullyQualifiedErrorId))" } else { [string]$startError }
    $result = [ordered]@{
        session = $stamp
        record = 'launcher_only'
        outcome = 'start_failed'
        game_started = $false
        game_pid = $null
        profile = $Profile
        preset = $presetLabel
        license_mode = $License
        license_mask = $licenseMask
        display = $Display
        window = $window
        render_scale = $scaleRecord
        render_scale_option = $RenderScale
        render_target = $target
        diagnostics = $Diagnostics
        controller_prompts = $ButtonPrompts
        pacing = $Pacing
        game_language = $GameLanguage
        display_vsync = $VSync
        frame_gen = $effectiveFrameGen
        frame_rate_limit = $FrameRateLimit
        frame_rate_mode = $rateMode
        mods = $modsText
        dev_overlay = $devText
        attempted = $started.ToString('o')
        start_error = $startText
        save_snapshots = $(if ($keeper) { $keeper.Index } else { 0 })
        save_history = $(if ($keeper -and $keeper.Index) { $(if ($legacyPlay) { "private/play/save_history/$stamp" } else { Join-Path $play "save_history/$stamp" }) } else { $null })
        executable_sha256 = $(if (Test-Path -LiteralPath $exe -PathType Leaf) { Get-FileSha256 $exe } else { $null })
        arguments = $arguments
    }
    # G6-P74 (D-323): only when this attempt armed a development structural marker.
    if ($structuralEnd) { $result.structural_session = $(if ($structuralEnd.cleared) { 'cleared (no game ran)' } else { "kept: $($structuralEnd.reason)" }) }
    # A folder that cannot take the record leaves the original error as the result.
    try { $result | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $session 'session.json') -Encoding UTF8 } catch { }
} else {
    $census = Get-LogCensus $session
    $crash = Join-Path $session 'r3hd_crash.txt'
    $result = [ordered]@{
        session = $stamp
        profile = $Profile
        preset = $presetLabel
        license_mode = $License
        license_mask = $licenseMask
        license_note = 'configured runtime setting; not an entitlement or ownership check'
        display = $Display
        window = $window
        render_scale = $scaleRecord
        render_scale_option = $RenderScale
        render_target = $target
        diagnostics = $Diagnostics
        keyboard = $keyText
        controller = $padText
        controller_prompts = $ButtonPrompts
        pacing = $Pacing
        cursor = $Cursor
        save_clock = $SaveClock
        game_language = $GameLanguage
        layer_coords = $LayerCoords
        texture_orient = $TextureOrient
        red_correction = $RedCorrection
        sky_clear = $SkyClear
        lit_uv_scroll = $LitUvScroll
        power_swirl = $PowerSwirl
        beam_color = $BeamColor
        lockon_far_color = $LockonColor
        crown_cutout = $CrownCutout
        enemy_outfits = $EnemyOutfits
        seamless_loops = $SeamlessLoops
        texture_filter = $TextureFilter
        edge_smoothing = $EdgeSmoothing
        saving_box = $SavingBox
        ultrawide = $Ultrawide
        field_of_view = $FieldOfView
        msaa = $Msaa
        display_vsync = $VSync
        frame_gen = $effectiveFrameGen
        frame_rate_limit = $FrameRateLimit
        frame_rate_mode = $rateMode
        combo_close = $ComboClose
        gameplay_subtitles = $GameplaySubtitles
        subtitle_background = $SubtitleBackground
        subtitle_size = $SubtitleSize
        hud_toggle = $HudToggle
        mods = $modsText
        dev_overlay = $devText
        started = $started.ToString('o')
        ended = $ended.ToString('o')
        seconds = [Math]::Round(($ended - $started).TotalSeconds, 1)
        exit_code = $exitCode
        exit_hex = ('{0:X8}' -f ([int64]$exitCode -band 0xFFFFFFFFL))
        clean_exit = ($exitCode -eq 0)
        crash_report = (Test-Path -LiteralPath $crash)
        save_snapshots = $(if ($keeper) { $keeper.Index } else { 0 })
        save_history = $(if ($keeper -and $keeper.Index) { $(if ($legacyPlay) { "private/play/save_history/$stamp" } else { Join-Path $play "save_history/$stamp" }) } else { $null })
        executable_sha256 = Get-FileSha256 $exe
        safe_graphics = $resolved.safe_graphics
        arguments = $arguments
        log = $census
    }
    $result | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $session 'session.json') -Encoding UTF8
}
# G6-P46 (D-302): a local, redacted support_report.txt beside the logs, safe to attach to a bug report after review.
# Best effort: it never changes the session result or the exit code; nothing is uploaded.
$supportReport = $null
# G6-P53: the engine prints its status line on stderr; under 'Stop' Windows PowerShell 5.1 turns that redirected
# line into a terminating error, so the written report's path was lost. Only this call continues past stderr.
$reportPreference = $ErrorActionPreference
try {
    $ErrorActionPreference = 'Continue'
    $reportPython = Join-Path $repo 'python\python.exe'
    if (-not (Test-Path -LiteralPath $reportPython -PathType Leaf)) { $reportPython = 'python' }
    $reportOut = & $reportPython -B (Join-Path $PSScriptRoot 'r3hd_installer.py') support-report --home $play --session $stamp --json 2>$null | Out-String
    if ($LASTEXITCODE -eq 0) { $supportReport = ($reportOut | ConvertFrom-Json).report }
} catch { $supportReport = $null } finally { $ErrorActionPreference = $reportPreference }

Write-Host ''
if ($startError) {
    # G6-P73 (D-322): then the original error, unchanged, so the launcher reports the failed start as before.
    Write-Host "The game was not started (session $stamp): $($result.start_error)"
    Write-Host "Diagnostics: $session"
    if ($supportReport) { Write-Host "Support report (redacted; review before sharing): $supportReport" }
    if ($structuralEnd -and $structuralEnd.cleared) { Write-Host 'Development structural session: its marker was cleared; no game ran with it.' }
    elseif ($structuralEnd) {
        Write-Host "Development structural session: its marker was kept ($($structuralEnd.reason)); structural mods stay off until"
        Write-Host "  r3hd_mods.py structural-recovery clear  (development only; check the mods folder first)."
    }
    Write-Host ''
    throw $startError
}
Write-Host "Session $stamp ended after $($result.seconds) s, exit code $exitCode (0x$($result.exit_hex))."
Write-Host "Licence mode: $License (configured mask $licenseMask; the title received: $(if ($census.guest_license_masks.Count) { $census.guest_license_masks -join ', ' } else { 'no query logged' }))."
Write-Host "Log: $($census.lines) lines, $($census.warning) warnings, $($census.error) errors, $($census.critical) critical, $($census.stub_imports) stubbed imports first reached."
if ($census.draw_scale -and $census.draw_scale.as_requested -eq $false) {
    Write-Host "Rendering resolution: graphics device did not support requested scale ${columns}x${scale} ($(1280 * $columns)x$(720 * $scale), -RenderScale $RenderScale); renderer used $($census.draw_scale.x)x$($census.draw_scale.y) ($(1280 * $census.draw_scale.x)x$(720 * $census.draw_scale.y))."
}
if ($result.crash_report) { Write-Host 'CRASH RECORD:'; Get-Content -LiteralPath $crash | ForEach-Object { Write-Host "  $_" } }
elseif ($exitCode -ne 0) { Write-Host 'Abnormal exit without a crash record; the last log lines are in session.json.' }
if ($census.host_fault_codes.Count) { Write-Host "Host exceptions recorded in m2_faults.log: $($census.host_fault_codes -join ', ')" }
if ($result.save_snapshots) { Write-Host "Profile snapshots kept: $($result.save_snapshots) under $($result.save_history) (private; one per save change)" }
Write-Host "Diagnostics: $session"
if ($supportReport) { Write-Host "Support report (redacted; review before sharing): $supportReport" }
Write-Host 'To bundle them: powershell -ExecutionPolicy Bypass -File tools\play.ps1 -Collect'
exit $(if ($exitCode -eq 0) { 0 } else { 1 })
