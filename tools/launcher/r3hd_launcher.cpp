// M30 (D-067): the Settings launcher and the direct Play entry of an installation of Rayman 3 HD Recompiled.
//
// It holds no setting, default or rule of its own. What it shows comes from the installer engine
// (app\tools\r3hd_installer.py launcher-model: the preset registry, the resolver's view of settings.json and the
// installation state); what it saves goes through the engine's set-preset, where the resolver validates it and
// writes settings.json. Play runs app\tools\play.ps1 -UserHome HOME hidden (the same launcher, settings
// resolution and save keeper as every other entry) and this program exits as soon as the game has started, or
// reports why it could not. It never starts r3hd.exe itself, never writes a file of the installation and never
// touches saves.
// M31 (D-068): a setting may require another setting's value (model REQUIRES rows; shown disabled otherwise), the
// read-only Controls page lists the model's CONTROL rows (the runtime's key bindings), and the window icon is the
// project icon of the executable's resources.
// D-115: the Controls page also holds the controller button map (model PAD* rows); a button another input uses is
// swapped with it, so the map the engine validates is always complete.
// D-116: the Controls page has a Keyboard and a Controller tab. A controller assignment is made by pressing the button:
// the person picks an action, the window reads the connected controller (XInput for Xbox-compatible pads, the HID
// reports of a DualSense / DualShock 4 through Raw Input) only while that capture runs and the window has focus, and
// the first new press is the assignment. Nothing is ever sent to a controller and none is opened. Triggers take a
// trigger and sticks a stick (the runtime exchanges them whole). When a page is taller than the screen, only the page
// scrolls: the header and the Save / Play / Close row stay in view; the window's height can be changed.
//
// G6-P31 (D-287): the constrained intro_20 level editor (app\tools\r3hd_level_editor.py) is started by this program
// only: the Mods page's "Level editor..." button, the Start menu entry and the portable "Level Editor.cmd" all run
// r3hd_launcher.exe --level-editor, which starts app\python\pythonw.exe -B app\tools\r3hd_level_editor.py --home HOME
// (no console) and exits; the editor is a separate window of its own. G6-P39 (D-295): the Mods page's "3D Level Remix
// Editor..." button and --level-editor-3d start app\tools\r3hd_scene_view.py the same way; the existing shortcuts keep
// the classic editor, shown on the Mods page as "Classic / Advanced Editor...".
//
// usage:  r3hd_launcher.exe                 the Settings window
//         r3hd_launcher.exe --play          start the game with the saved settings, without a window
//         r3hd_launcher.exe --level-editor  start the level editor
//         r3hd_launcher.exe --level-editor-3d  start the 3D Level Remix Editor (G6-P39)
//         r3hd_launcher.exe --earlier-saves  start Earlier Saves (G6-P270, D-497: app\tools\r3hd_saves_window.py, the same way)
//         r3hd_launcher.exe --mod-workshop  start the Mod Workshop (G6-P262, D-489: app\tools\r3hd_workshop.py, the same way)
// test only (tools/m30_launcher_regression.py; synthetic homes):
//         --home H --python P --tools T [--releases F]   paths instead of the installation's own
//         --play --dry-run --no-ui          play.ps1 -DryRun; the result on stdout, never a message box
//         --level-editor --dry-run --no-ui  check the editor's files and print its command line; nothing starts
//         --ui-test SCRIPT --out DIR        the Settings window on a private desktop that no one sees (never the
//                                           user's desktop); Play is a dry run there, Open folder does nothing
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <commctrl.h>
#include <commdlg.h>
#include <shlobj.h>
#include <shellapi.h>
#include <tlhelp32.h>
#include <xinput.h>  // D-116: types only; xinput1_4.dll is loaded when a capture starts

#include <algorithm>
#include <array>
#include <climits>
#include <map>
#include <string>
#include <vector>

namespace {

const wchar_t kWindowClass[] = L"R3HDRecompSettings";
const wchar_t kHostClass[] = L"R3HDRecompSettingsPage";  // D-116: the page host
const wchar_t kAppMutex[] = L"Rayman3HDRecompLauncher";  // tools/installer/r3hd_setup.iss AppMutex
const wchar_t kPlayMutex[] = L"Local\\Rayman3HDRecompPlay";
const DWORD kEngineTimeoutMs = 60000;
const DWORD kModsTimeoutMs = 15 * 60000;  // M33: importing a large texture mod encodes it in pure Python
const DWORD kStartTimeoutMs = 120000;
const int kWidth = 840;  // client width in pixels at 96 DPI

// ---------------------------------------------------------------------------------------------------- text --

std::wstring Widen(const std::string& s, UINT cp = CP_UTF8) {
  if (s.empty()) return {};
  int n = MultiByteToWideChar(cp, 0, s.data(), (int)s.size(), nullptr, 0);
  std::wstring w(n, L'\0');
  MultiByteToWideChar(cp, 0, s.data(), (int)s.size(), &w[0], n);
  return w;
}

std::string Narrow(const std::wstring& w) {
  if (w.empty()) return {};
  int n = WideCharToMultiByte(CP_UTF8, 0, w.data(), (int)w.size(), nullptr, 0, nullptr, nullptr);
  std::string s(n, '\0');
  WideCharToMultiByte(CP_UTF8, 0, w.data(), (int)w.size(), &s[0], n, nullptr, nullptr);
  return s;
}

std::vector<std::wstring> Split(const std::wstring& s, wchar_t sep) {
  std::vector<std::wstring> out;
  size_t start = 0;
  for (;;) {
    size_t p = s.find(sep, start);
    out.push_back(s.substr(start, p == std::wstring::npos ? std::wstring::npos : p - start));
    if (p == std::wstring::npos) return out;
    start = p + 1;
  }
}

std::wstring Trim(const std::wstring& s) {
  size_t a = s.find_first_not_of(L" \t\r\n");
  if (a == std::wstring::npos) return {};
  size_t b = s.find_last_not_of(L" \t\r\n");
  return s.substr(a, b - a + 1);
}

// One argument, quoted by the rules CommandLineToArgvW and the C runtime read.
std::wstring Quote(const std::wstring& a) {
  if (!a.empty() && a.find_first_of(L" \t\"") == std::wstring::npos) return a;
  std::wstring q = L"\"";
  size_t slashes = 0;
  for (wchar_t c : a) {
    if (c == L'\\') { ++slashes; continue; }
    if (c == L'"') q.append(slashes * 2 + 1, L'\\');
    else q.append(slashes, L'\\');
    slashes = 0;
    q.push_back(c);
  }
  q.append(slashes * 2, L'\\');
  return q + L"\"";
}

std::wstring Join(const std::vector<std::wstring>& args) {
  std::wstring s;
  for (const auto& a : args) { if (!s.empty()) s += L' '; s += Quote(a); }
  return s;
}

std::wstring Parent(const std::wstring& p) {
  size_t i = p.find_last_of(L"\\/");
  return i == std::wstring::npos ? p : p.substr(0, i);
}

std::wstring FullPath(const std::wstring& p) {
  wchar_t buf[MAX_PATH * 4];
  DWORD n = GetFullPathNameW(p.c_str(), (DWORD)std::size(buf), buf, nullptr);
  return n && n < std::size(buf) ? std::wstring(buf, n) : p;
}

std::string ReadFileBytes(const std::wstring& p) {
  std::string s;
  HANDLE f = CreateFileW(p.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr,
                         OPEN_EXISTING, 0, nullptr);
  if (f == INVALID_HANDLE_VALUE) return s;
  char buf[4096];
  DWORD got = 0;
  while (ReadFile(f, buf, sizeof buf, &got, nullptr) && got) s.append(buf, got);
  CloseHandle(f);
  return s;
}

// ----------------------------------------------------------------------------------------------- processes --

struct Paths {
  std::wstring home, python, tools, releases;
};

void IdlePump();

// Runs a console program without any window and returns what it wrote (stdout and stderr) and its exit code.
// M33: `pump` keeps the (disabled) Settings window painting while a long mod action runs.
bool RunCapture(const std::wstring& exe, const std::vector<std::wstring>& args, std::string& out, DWORD& code,
                DWORD timeoutMs = kEngineTimeoutMs, bool pump = false) {
  SECURITY_ATTRIBUTES sa{sizeof sa, nullptr, TRUE};
  HANDLE rd = nullptr, wr = nullptr;
  if (!CreatePipe(&rd, &wr, &sa, 0)) return false;
  SetHandleInformation(rd, HANDLE_FLAG_INHERIT, 0);
  HANDLE nul = CreateFileW(L"NUL", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, OPEN_EXISTING, 0, nullptr);
  STARTUPINFOW si{sizeof si};
  si.dwFlags = STARTF_USESTDHANDLES;
  si.hStdInput = nul;
  si.hStdOutput = wr;
  si.hStdError = wr;
  PROCESS_INFORMATION pi{};
  std::wstring cmd = Join({exe}) + L" " + Join(args);
  BOOL ok = CreateProcessW(exe.c_str(), &cmd[0], nullptr, nullptr, TRUE, CREATE_NO_WINDOW, nullptr, nullptr, &si, &pi);
  CloseHandle(wr);
  if (nul != INVALID_HANDLE_VALUE) CloseHandle(nul);
  if (!ok) { CloseHandle(rd); return false; }
  ULONGLONG deadline = GetTickCount64() + timeoutMs;
  char buf[8192];
  for (;;) {
    DWORD avail = 0;
    if (!PeekNamedPipe(rd, nullptr, 0, nullptr, &avail, nullptr)) break;  // writer gone and pipe drained
    if (avail) {
      DWORD got = 0;
      if (!ReadFile(rd, buf, std::min<DWORD>(avail, sizeof buf), &got, nullptr) || !got) break;
      out.append(buf, got);
      continue;
    }
    if (GetTickCount64() > deadline) { TerminateProcess(pi.hProcess, 1); break; }
    if (pump) IdlePump();
    WaitForSingleObject(pi.hProcess, 20);
  }
  WaitForSingleObject(pi.hProcess, 5000);
  GetExitCodeProcess(pi.hProcess, &code);
  CloseHandle(pi.hProcess);
  CloseHandle(pi.hThread);
  CloseHandle(rd);
  return true;
}

// G6-P31 (D-287): the level editor, a separate pythonw.exe process (no console) on this installation's home. A dry run
// checks that the files exist and returns the command line without starting anything. G6-P39 (D-295): threeD starts
// the 3D Level Remix Editor (app\tools\r3hd_scene_view.py) instead, which also needs its scene modules and the narrow
// OpenGL bridge beside the bundled Python (app\python\_r3hd_scene_gl.pyd); the same home lock and the same project
// and mod formats as the classic editor.
// G6-P262 (D-489): workshop starts the Mod Workshop instead, the window for the mod kit. G6-P270 (D-497): saves the window
// that brings an earlier save back.
bool StartLevelEditor(const Paths& p, bool dryRun, std::wstring& detail, bool threeD = false, bool workshop = false, bool saves = false) {
  std::wstring pyw = Parent(p.python) + L"\\pythonw.exe";
  std::wstring script = p.tools + (workshop ? L"\\r3hd_workshop.py" : threeD ? L"\\r3hd_scene_view.py" : L"\\r3hd_level_editor.py");
  if (saves) script = p.tools + L"\\r3hd_saves_window.py";
  std::vector<std::wstring> need{pyw, script, p.tools + L"\\r3hd_level_editor.py",
                                 p.tools + L"\\r3hd_level_editor_core.py", p.tools + L"\\r3hd_mods.py"};
  if (threeD)
    for (const wchar_t* f : {L"\\r3hd_scene_gl.py", L"\\r3hd_level_scene.py"}) need.push_back(p.tools + f);
  if (threeD) need.push_back(Parent(p.python) + L"\\_r3hd_scene_gl.pyd");
  if (workshop) need.push_back(p.tools + L"\\r3hd_modkit.py");
  if (saves) need.push_back(p.tools + L"\\r3hd_saves.py");
  for (const std::wstring& f : need) {
    DWORD at = GetFileAttributesW(f.c_str());
    if (at == INVALID_FILE_ATTRIBUTES || (at & FILE_ATTRIBUTE_DIRECTORY)) {
      detail = L"missing " + f;
      return false;
    }
  }
  std::wstring cmd = Join({pyw}) + L" " + Join({L"-B", script, L"--home", p.home});
  detail = cmd;
  if (dryRun) return true;
  STARTUPINFOW si{sizeof si};
  PROCESS_INFORMATION pi{};
  if (!CreateProcessW(pyw.c_str(), &cmd[0], nullptr, nullptr, FALSE, 0, nullptr, p.home.c_str(), &si, &pi)) {
    detail = L"could not start " + pyw + L" (error " + std::to_wstring(GetLastError()) + L")";
    return false;
  }
  AllowSetForegroundWindow(pi.dwProcessId);
  CloseHandle(pi.hThread);
  CloseHandle(pi.hProcess);
  return true;
}

std::vector<std::wstring> EngineArgs(const Paths& p, const std::wstring& cmd) {
  std::vector<std::wstring> a{L"-B", p.tools + L"\\r3hd_installer.py", cmd, L"--home", p.home};
  if (!p.releases.empty()) { a.push_back(L"--releases"); a.push_back(p.releases); }
  return a;
}

// pid -> parent pid of every running r3hd.exe.
std::vector<std::pair<DWORD, DWORD>> GameProcesses() {
  std::vector<std::pair<DWORD, DWORD>> out;
  HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
  if (snap == INVALID_HANDLE_VALUE) return out;
  PROCESSENTRY32W e{sizeof e};
  for (BOOL ok = Process32FirstW(snap, &e); ok; ok = Process32NextW(snap, &e))
    if (_wcsicmp(e.szExeFile, L"r3hd.exe") == 0) out.push_back({e.th32ProcessID, e.th32ParentProcessID});
  CloseHandle(snap);
  return out;
}

// English source keys are stable, independent of setting IDs and control positions.
std::wstring uiLanguage = L"en";
std::map<std::wstring, std::wstring> uiStrings;
std::wstring T(const std::wstring& key) {
  auto it = uiStrings.find(key);
  return it == uiStrings.end() ? key : it->second;
}
std::wstring F(const std::wstring& key,
               std::initializer_list<std::pair<std::wstring, std::wstring>> fields) {
  std::wstring result = T(key);
  for (const auto& field : fields) {
    std::wstring token = L"{" + field.first + L"}";
    size_t at = 0;
    while ((at = result.find(token, at)) != std::wstring::npos) {
      result.replace(at, token.size(), field.second);
      at += field.second.size();
    }
  }
  return result;
}

// -------------------------------------------------------------------------------------------------- model --

struct Value { std::wstring value, label; };
struct Setting {
  std::wstring key, group, scope, category, label, help, note, vanilla, hdplus, current;
  std::wstring requiresKey, requiresValue;  // M31: shown disabled unless that setting has that value
  std::vector<Value> values;
  bool slider = false;  // D-108: model SLIDER row: a trackbar over the values (min ... max), its value beside it
  bool profileRadios = false;
  bool leftColumn = false;  // G6-P49 (D-303): model LEFT_COLUMN: a check box at the end of the left column
  // G6-P199 (D-421): model NARROW: while narrowKey has narrowValue only values[narrowFrom .. narrowTo] are offered;
  // a stored value outside them is kept (shown as the first offered value until the person picks one).
  std::wstring narrowKey, narrowValue;
  size_t narrowFrom = 0, narrowTo = 0;
  std::vector<size_t> listed;  // the values[] indices the drop-down (or value slider) offers now, in order
  // G6-P199 (D-421): model VALUE_SLIDER: a trackbar over the offered values (the frame rate limit: 60 ... 360, then
  // Unlimited as the last position), an entry box beside it for an exact value, and the unit after it.
  bool valueSlider = false;
  HWND entry = nullptr;
  // G6-P199 (D-424): model FORCED: while forcedWhenKey has forcedWhenValue and forcedWithinKey's value is one of
  // forcedFrom .. forcedTo, this check box shows forcedValue, disabled, with forcedNote (V-Sync while Frame Generation
  // is above 120 FPS). g.chosen keeps the person's own value; it shows again when the rule stops applying.
  std::wstring forcedValue, forcedWhenKey, forcedWhenValue, forcedWithinKey, forcedFrom, forcedTo, forcedNote;
  bool wasForced = false;
  bool Prompts() const { return profileRadios; }
  bool Toggle() const { return !slider && values.size() == 2 && (scope == L"preset" || group == L"corrections" ||
      (values[0].value == L"off" && values[1].value == L"on")); }
  const std::wstring& Column(const std::wstring& preset) const { return preset == L"hdplus" ? hdplus : vanilla; }
  // D-151 / D-438: any preference-scoped setting in `corrections` (gameplay subtitles, subtitle background) applies to
  // every profile; it is shown at the end of the right column's first group, so Corrections holds only the profile's
  // corrections. Its group, key and saving are unchanged. shown = that group (set when the page is made).
  bool Moved() const { return group == L"corrections" && scope == L"preference"; }
  int LeftPlace() const { return Toggle() ? (Moved() ? 0 : 3) : valueSlider ? 2 : 1; }  // G6-P295: the order in the left column
  // G6-P205 (D-432): a controller setting (stick deadzones, camera sensitivity, inverted camera) is drawn on the Controls page's
  // Controller tab under the actions' table, not on the Settings page. shown = "pad" (set when the page is made).
  bool OnPadTab() const { return group == L"controller" && !profileRadios; }
  std::wstring shown;
  const std::wstring& Shown() const { return shown.empty() ? group : shown; }
  HWND title = nullptr, control = nullptr, helpText = nullptr, valueText = nullptr;
};
struct Preset { std::wstring key, name, text; };
// M32 (D-069): the keyboard map, all from the model's KEY* rows (config/controls/keymap.json and the saved keys).
using Slots = std::array<std::wstring, 2>;
struct KeyName { std::wstring name, label, reserved; std::vector<std::wstring> scans; bool mouse = false; };  // D-138: a mouse button has no scans
struct KeyInput {
  std::wstring id, group, pad, action;
  bool hidden = false, required = false;
  Slots saved;
  HWND text = nullptr, button[2] = {};
};
struct KeyLayout { std::wstring key, name, text; std::map<std::wstring, Slots> keys; };
// D-115 / D-116: the controller map, all from the model's PAD* rows (config/controls/padmap.json and the saved map).
struct PadInput { std::wstring id, label, kind; };  // kind: button | trigger | stick
struct PadAction { std::wstring id, group, name; HWND text = nullptr, button = nullptr; };
struct Model {
  std::wstring home, product, version, install, files, filesFirst, data, dataDetail;
  std::wstring languageKey, language = L"en";
  std::wstring settingsState, preset, base, presetLabel, settingsDetail, lastStamp, lastExit;
  std::wstring revision;  // D-139: settings.json as read; a save names it so it never replaces a newer file
  int filesMissing = 0;
  bool running = false, lastFailed = false, safeGraphics = false;
  std::vector<std::pair<std::wstring, std::wstring>> slower;  // SLOWERPC (G6-P284)
  std::vector<Preset> presets;
  std::vector<std::pair<std::wstring, std::wstring>> groups;
  std::vector<Setting> settings;
  std::wstring keyboardState, keyboardLayout, keyboardWarning, keyNote;
  std::vector<KeyLayout> layouts;
  std::vector<std::pair<std::wstring, std::wstring>> keyGroups;
  std::vector<KeyInput> keyInputs;
  std::vector<KeyName> keyNames;
  std::vector<std::pair<std::wstring, std::wstring>> fallbacks;  // key -> input
  std::vector<std::array<std::wstring, 3>> sharedKeys;  // key, input, input; explicit collision exceptions
  std::wstring padState, padWarning;
  std::vector<PadInput> padButtons;                                // every input, in the padmap's order (18)
  std::vector<std::pair<std::wstring, std::wstring>> padGroups;   // D-116: key -> name
  std::vector<PadAction> padActions;                              // the actions the page lists
  std::map<std::wstring, std::wstring> padSaved;                  // input -> physical input, all of them
};

bool LoadModel(const Paths& p, Model& m, std::wstring& error) {
  std::string out;
  DWORD code = 1;
  if (!RunCapture(p.python, EngineArgs(p, L"launcher-model"), out, code)) {
    error = L"the settings component could not be started (" + p.python + L")";
    return false;
  }
  std::wstring text = Widen(out);
  std::vector<std::wstring> lines = Split(text, L'\n');
  while (!lines.empty() && Trim(lines.back()).empty()) lines.pop_back();
  if (code != 0 || lines.empty() || lines.front() != L"R3HD_LAUNCHER_MODEL\t5" || lines.back() != L"END") {
    std::wstring tail = Trim(text);
    if (tail.size() > 600) tail = L"..." + tail.substr(tail.size() - 600);
    error = L"the installation could not be read (exit code " + std::to_wstring(code) + L"): " + tail;
    return false;
  }
  m = Model{};
  uiStrings.clear();
  for (const auto& line : lines) {
    auto f = Split(line, L'\t');
    auto at = [&](size_t i) { return i < f.size() ? f[i] : std::wstring(); };
    const std::wstring& k = f[0];
    if (k == L"LANG") { m.languageKey = at(1); m.language = at(2); }
    else if (k == L"UISTRING") uiStrings[at(1)] = at(2);
    else if (k == L"HOME") m.home = at(1);
    else if (k == L"PRODUCT") m.product = at(1);
    else if (k == L"VERSION") m.version = at(1);
    else if (k == L"INSTALL") m.install = at(1);
    else if (k == L"FILES") { m.files = at(1); m.filesMissing = _wtoi(at(2).c_str()); m.filesFirst = at(3); }
    else if (k == L"DATA") { m.data = at(1); m.dataDetail = at(2); }
    else if (k == L"RUNNING") m.running = at(1) == L"1";
    else if (k == L"SAFEGRAPHICS") m.safeGraphics = at(1) == L"1";
    else if (k == L"SLOWERPC") m.slower.emplace_back(at(1), at(2));
    else if (k == L"LASTRUN") { m.lastStamp = at(1); m.lastExit = at(2); m.lastFailed = at(3) == L"1"; }
    else if (k == L"SETTINGS") {
      m.settingsState = at(1); m.preset = at(2); m.base = at(3); m.presetLabel = at(4); m.settingsDetail = at(5);
    } else if (k == L"REVISION") m.revision = at(1);
    else if (k == L"PRESET") m.presets.push_back({at(1), at(2), at(3)});
    else if (k == L"GROUP") m.groups.push_back({at(1), at(2)});
    else if (k == L"SETTING") {
      Setting s;
      s.key = at(1); s.group = at(2); s.scope = at(3); s.category = at(4); s.label = at(5); s.help = at(6);
      s.note = at(7); s.vanilla = at(8); s.hdplus = at(9); s.current = at(10);
      m.settings.push_back(s);
    } else if (k == L"VALUE") {
      for (auto& s : m.settings)
        if (s.key == at(1)) s.values.push_back({at(2), at(3)});
    } else if (k == L"REQUIRES") {
      for (auto& s : m.settings)
        if (s.key == at(1)) { s.requiresKey = at(2); s.requiresValue = at(3); }
    } else if (k == L"PROFILE_RADIOS") {
      for (auto& s : m.settings) if (s.key == at(1)) s.profileRadios = true;
    } else if (k == L"LEFT_COLUMN") {
      for (auto& s : m.settings) if (s.key == at(1)) s.leftColumn = true;
    } else if (k == L"SLIDER") {
      for (auto& s : m.settings)
        if (s.key == at(1)) s.slider = true;
    } else if (k == L"VALUE_SLIDER") {  // G6-P199 (D-421)
      for (auto& s : m.settings)
        if (s.key == at(1) && s.values.size() >= 3) s.valueSlider = true;
    } else if (k == L"NARROW") {  // G6-P199 (D-421): key other value from to
      for (auto& s : m.settings)
        if (s.key == at(1)) {
          size_t from = s.values.size(), to = s.values.size();
          for (size_t j = 0; j < s.values.size(); ++j) {
            if (s.values[j].value == at(4)) from = j;
            if (s.values[j].value == at(5)) to = j;
          }
          if (from <= to && to < s.values.size()) {
            s.narrowKey = at(2); s.narrowValue = at(3); s.narrowFrom = from; s.narrowTo = to;
          }
        }
    } else if (k == L"FORCED") {  // G6-P199 (D-424): key value other other_value other2 from to note
      for (auto& s : m.settings)
        if (s.key == at(1) && s.values.size() == 2) {
          s.forcedValue = at(2); s.forcedWhenKey = at(3); s.forcedWhenValue = at(4); s.forcedWithinKey = at(5);
          s.forcedFrom = at(6); s.forcedTo = at(7); s.forcedNote = at(8);
        }
    } else if (k == L"KEYBOARD") { m.keyboardState = at(1); m.keyboardLayout = at(2); m.keyboardWarning = at(3); }
    else if (k == L"KEYLAYOUT") m.layouts.push_back({at(1), at(2), at(3), {}});
    else if (k == L"KEYGROUP") m.keyGroups.push_back({at(1), at(2)});
    else if (k == L"KEYSHARE") m.sharedKeys.push_back({at(1), at(2), at(3)});
    else if (k == L"KEYINPUT") {
      KeyInput i;
      i.id = at(1); i.group = at(2); i.hidden = at(3) == L"1"; i.required = at(4) == L"1"; i.pad = at(5); i.action = at(6);
      m.keyInputs.push_back(i);
    } else if (k == L"KEYDEFAULT") {
      for (auto& l : m.layouts)
        if (l.key == at(1)) l.keys[at(2)] = {at(3), at(4)};
    } else if (k == L"KEYBIND") {
      for (auto& i : m.keyInputs)
        if (i.id == at(1)) i.saved = {at(2), at(3)};
    } else if (k == L"KEYNAME") m.keyNames.push_back({at(1), at(2), at(4), Split(at(3), L','), at(5) == L"1"});
    else if (k == L"KEYFALLBACK") m.fallbacks.push_back({at(1), at(2)});
    else if (k == L"KEYNOTE") m.keyNote = at(1);
    else if (k == L"PADSTATE") { m.padState = at(1); m.padWarning = at(2); }
    else if (k == L"PADBUTTON") m.padButtons.push_back({at(1), at(2), at(3)});
    else if (k == L"PADGROUP") m.padGroups.push_back({at(1), at(2)});
    else if (k == L"PADACTION") m.padActions.push_back({at(1), at(2), at(3)});
    else if (k == L"PADBIND") m.padSaved[at(1)] = at(2);
  }
  uiLanguage = m.language;
  if (m.languageKey.empty() || uiStrings.empty()) {
    error = L"The Settings components do not match. Run setup to repair this installation.";
    return false;
  }
  if (m.presets.size() != 3 || m.settings.empty()) { error = L"the settings description is incomplete"; return false; }
  if (m.layouts.empty() || m.keyInputs.empty() || m.keyNames.empty()) { error = L"the keyboard description is incomplete"; return false; }
  if (m.padButtons.empty() || m.padActions.empty() || m.padSaved.size() != m.padButtons.size()) {
    error = L"the controller description is incomplete";
    return false;
  }
  return true;
}

// The engine's set-preset: the resolver validates the choice and writes settings.json.
bool SaveSettings(const Paths& p, const std::wstring& preset, const std::wstring& base,
                  const std::vector<std::wstring>& pairs, const std::vector<std::wstring>& keyboard,
                  const std::vector<std::wstring>& controller, const std::wstring& revision, std::wstring& message) {
  wchar_t dir[MAX_PATH], file[MAX_PATH];
  GetTempPathW(MAX_PATH, dir);
  GetTempFileNameW(dir, L"r3h", 0, file);
  std::vector<std::wstring> a = EngineArgs(p, L"set-preset");
  a.insert(a.end(), {L"--preset", preset});
  if (!base.empty()) a.insert(a.end(), {L"--base", base});
  if (!pairs.empty()) { a.push_back(L"--set"); a.insert(a.end(), pairs.begin(), pairs.end()); }
  a.insert(a.end(), keyboard.begin(), keyboard.end());  // M32: --keyboard LAYOUT [--key INPUT=KEYS ...]
  a.insert(a.end(), controller.begin(), controller.end());  // D-115: --pad [INPUT=BUTTON ...]
  if (!revision.empty()) a.insert(a.end(), {L"--expect-revision", revision});  // D-139
  a.insert(a.end(), {L"--result-file", file});
  std::string out;
  DWORD code = 1;
  bool ran = RunCapture(p.python, a, out, code);
  std::wstring result = Widen(ReadFileBytes(file));
  DeleteFileW(file);
  if (!result.empty() && result[0] == 0xFEFF) result.erase(0, 1);
  message.clear();
  bool stale = false;
  for (const auto& line : Split(result, L'\n')) {
    if (line.rfind(L"MESSAGE=", 0) == 0) message = Trim(line.substr(8));
    if (Trim(line) == L"CODE=STALE") stale = true;
  }
  if (code != 0) message = T(L"Settings could not be saved. Check folder access and try again.");
  // D-139: the in-game PC Settings (or another Settings window) saved first; never replace its newer file.
  if (code != 0 && stale)
    message = T(L"The settings were changed elsewhere (for example in the game) after this window opened. Close Settings and open it again.");
  if (!ran) message = T(L"The settings component could not be started.");
  return ran && code == 0;
}

// ------------------------------------------------------------------------------------------------- mods --
std::wstring ModError(const std::wstring& code) {
  if (code == L"BAD_MANIFEST" || code == L"NOT_A_MOD" || code == L"BAD_IMAGE" || code == L"UNSAFE_PACKAGE" ||
      code == L"TOO_LARGE" || code == L"UNSUPPORTED")
    return T(L"The mod package is invalid. Choose a valid mod ZIP or folder.");
  if (code == L"TARGET_CHANGED" || code == L"TARGET_MISSING" || code == L"INCOMPATIBLE")
    return T(L"This mod does not match your game files or port version.");
  if (code == L"MISSING_DEPENDENCY" || code == L"TEXT_GLYPH_MISSING")
    return T(L"This mod needs another mod. Check its requirements and load order.");
  if (code == L"CONFLICT") return T(L"This mod conflicts with another enabled mod.");
  if (code == L"DAMAGED" || code == L"STATE_DAMAGED")
    return T(L"The mod is damaged. Reinstall it from its original package.");
  if (code == L"UNREADABLE") return T(L"Mod data could not be read or written. Check folder access and try again.");
  if (code == L"NO_GAME_DATA") return T(L"Game data is unavailable. Run setup to repair it.");
  if (code == L"TEXT_TOO_LONG" || code == L"TEXT_OVERLAP")
    return T(L"The translation does not fit the game files. Use a compatible mod package.");
  return T(L"The mod action could not be completed. Check the package and folder access.");
}
// M33 (D-070): the Mods page shows app\tools\r3hd_mods.py list and runs its import / enable / disable / move /
// remove. The launcher validates nothing itself: the mod tool refuses unsafe or invalid packages and says why.

struct ModRow {
  std::wstring id, state, name, version, code, detail, description;
  bool enabled = false;
  bool gameplay = false;  // D-224: the mod tool reports that it changes game logic (script constants)
  int ranges = 0, shadowed = 0;
  int hires = 0;              // G6-P203 (D-429): larger textures the mod draws
  std::wstring hiresNotes;    // and the mod tool's notes about them (" | " separated)
  std::wstring covered;       // G6-P254: the parts a mod above it replaces, each with that mod's name (" | " separated)
};

// Runs r3hd_mods.py CMD ARGS --home HOME --rows. `message` is the refusal's text (or the problem running it).
struct ModList { std::wstring number, on; int missing = 0; bool current = false; };  // G6-P282: a kept list

bool RunMods(const Paths& p, const std::vector<std::wstring>& args, std::vector<ModRow>* rows, std::wstring& message,
             std::vector<ModList>* lists = nullptr) {
  std::vector<std::wstring> a{L"-B", p.tools + L"\\r3hd_mods.py"};
  a.insert(a.end(), args.begin(), args.end());
  a.insert(a.end(), {L"--home", p.home, L"--rows"});
  std::string out;
  DWORD code = 1;
  message.clear();
  if (!RunCapture(p.python, a, out, code, kModsTimeoutMs, true)) {
    message = T(L"The mod component could not be started.");
    return false;
  }
  std::vector<std::wstring> lines = Split(Widen(out), L'\n');
  while (!lines.empty() && Trim(lines.back()).empty()) lines.pop_back();
  if (lines.empty() || Trim(lines.front()) != L"R3HD_MODS_ROWS\t1" || Trim(lines.back()) != L"END") {
    std::wstring tail = Trim(Widen(out));
    if (tail.size() > 400) tail = L"..." + tail.substr(tail.size() - 400);
    message = T(L"Mod data could not be read or written. Check folder access and try again.");
    return false;
  }
  bool ok = false;
  if (rows) rows->clear();
  for (auto& line : lines) {
    if (!line.empty() && line.back() == L'\r') line.pop_back();
    auto f = Split(line, L'\t');
    auto at = [&](size_t i) { return i < f.size() ? f[i] : std::wstring(); };
    if (f[0] == L"RESULT") {
      ok = at(1) == L"ok";
      if (!ok) { message = ModError(at(2)); }
    } else if (f[0] == L"MOD" && rows) {
      ModRow r;
      r.id = at(1); r.enabled = at(2) == L"1"; r.state = at(3); r.name = at(4); r.version = at(5); r.code = at(6);
      r.detail = at(7); r.description = at(8); r.ranges = _wtoi(at(9).c_str()); r.shadowed = _wtoi(at(10).c_str());
      r.gameplay = at(11) == L"1";  // D-224; an older tool has no column 11
      r.hires = _wtoi(at(12).c_str());  // G6-P203 (D-429); an older tool has no columns 12 and 13
      r.hiresNotes = at(13);
      r.covered = at(14);  // G6-P254; an older tool has no column 14
      rows->push_back(r);
    } else if (f[0] == L"SET" && lists) {
      lists->push_back({at(1), at(2), _wtoi(at(3).c_str()), at(4) == L"1"});
    }
  }
  return ok && code == 0;
}

// ---------------------------------------------------------------------------------------------- launching --

// Slow: play.ps1 is still running but no game appeared within the timeout (never reported as a start; M30 review).
enum class Launch { Started, Ended, Failed, AlreadyRunning, Busy, Slow };

// While a start is awaited the Settings window is disabled but keeps painting (M30 review: no "Not responding").
void IdlePump() {
  MSG msg;
  while (PeekMessageW(&msg, nullptr, 0, 0, PM_REMOVE)) {
    if (msg.message == WM_QUIT) { PostQuitMessage((int)msg.wParam); return; }
    TranslateMessage(&msg);
    DispatchMessageW(&msg);
  }
}

// The message of a failed play.ps1 run, from its redirected output.
std::wstring PlayFailure(const std::string& raw) {
  std::vector<std::wstring> lines = Split(Widen(raw, CP_OEMCP), L'\n');
  std::wstring preflight, thrown;
  for (size_t i = 0; i < lines.size(); ++i) {
    std::wstring l = Trim(lines[i]);
    if (l.rfind(L"PREFLIGHT: ", 0) == 0) preflight += L"\n" + l.substr(11);
    if (thrown.empty() && l.rfind(L"At ", 0) == 0 && l.find(L"play.ps1:") != std::wstring::npos) {
      // The thrown text is the block of non-empty lines just above (PowerShell may wrap a long message).
      size_t j = i;
      while (j > 0 && Trim(lines[j - 1]).empty()) --j;
      size_t end = j;
      while (j > 0 && !Trim(lines[j - 1]).empty() && Trim(lines[j - 1]).rfind(L"PREFLIGHT: ", 0) != 0) --j;
      for (size_t k = j; k < end; ++k) thrown += (thrown.empty() ? L"" : L" ") + Trim(lines[k]);
    }
  }
  if (!preflight.empty()) return preflight.substr(1);
  if (!thrown.empty()) {
    size_t refused = thrown.find(L"Settings refused");
    if (refused != std::wstring::npos)  // the resolver's own stderr line may precede play.ps1's message
      thrown = thrown.substr(refused) + L"\n\nOpen Rayman 3 HD Settings and choose your settings again.";
    return thrown;
  }
  std::wstring tail = Trim(Widen(raw, CP_OEMCP));
  if (tail.size() > 800) tail = L"..." + tail.substr(tail.size() - 800);
  return tail.empty() ? L"The launcher stopped without a message." : tail;
}

// play.ps1 -UserHome HOME, hidden. Returns when the game has started, play.ps1 has ended, or after a timeout.
Launch StartGame(const Paths& p, bool dryRun, std::wstring& detail, void (*idle)() = nullptr) {
  HANDLE busy = CreateMutexW(nullptr, TRUE, kPlayMutex);
  if (busy && GetLastError() == ERROR_ALREADY_EXISTS) { CloseHandle(busy); return Launch::Busy; }
  struct Release { HANDLE h; ~Release() { if (h) { ReleaseMutex(h); CloseHandle(h); } } } release{busy};
  if (!dryRun && !GameProcesses().empty()) return Launch::AlreadyRunning;
  wchar_t sys[MAX_PATH];
  GetSystemDirectoryW(sys, MAX_PATH);
  std::wstring ps = std::wstring(sys) + L"\\WindowsPowerShell\\v1.0\\powershell.exe";
  std::wstring cacheDir = p.home + L"\\cache";
  CreateDirectoryW(cacheDir.c_str(), nullptr);
  std::wstring logPath = cacheDir + L"\\launcher_play.log";
  SECURITY_ATTRIBUTES sa{sizeof sa, nullptr, TRUE};
  HANDLE log = CreateFileW(logPath.c_str(), GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, &sa,
                           CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
  if (log == INVALID_HANDLE_VALUE) { detail = T(L"The launch log could not be written. Check folder access."); return Launch::Failed; }
  HANDLE nul = CreateFileW(L"NUL", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, OPEN_EXISTING, 0, nullptr);
  std::vector<std::wstring> args{L"-NoProfile", L"-NonInteractive", L"-ExecutionPolicy", L"Bypass", L"-File",
                                 p.tools + L"\\play.ps1", L"-UserHome", p.home};
  if (dryRun) args.push_back(L"-DryRun");
  std::wstring cmd = Quote(ps) + L" " + Join(args);
  STARTUPINFOW si{sizeof si};
  si.dwFlags = STARTF_USESTDHANDLES;
  si.hStdInput = nul;
  si.hStdOutput = log;
  si.hStdError = log;
  PROCESS_INFORMATION pi{};
  // The person started this launch: the game window may take the foreground when it opens.
  if (!dryRun) AllowSetForegroundWindow(ASFW_ANY);
  BOOL ok = CreateProcessW(ps.c_str(), &cmd[0], nullptr, nullptr, TRUE, CREATE_NO_WINDOW, nullptr, p.home.c_str(),
                           &si, &pi);
  CloseHandle(log);
  if (nul != INVALID_HANDLE_VALUE) CloseHandle(nul);
  if (!ok) { detail = T(L"Windows PowerShell could not be started. Run setup to repair this installation."); return Launch::Failed; }
  Launch result = Launch::Started;
  ULONGLONG deadline = GetTickCount64() + kStartTimeoutMs;
  for (;;) {
    if (idle) idle();
    if (WaitForSingleObject(pi.hProcess, 200) == WAIT_OBJECT_0) {
      DWORD code = 1;
      GetExitCodeProcess(pi.hProcess, &code);
      std::string out = ReadFileBytes(logPath);
      if (code == 0) { result = Launch::Ended; detail = Widen(out, CP_OEMCP); }
      else { result = Launch::Failed; detail = PlayFailure(out); }
      break;
    }
    bool started = false;
    for (auto& g : GameProcesses()) started |= g.second == pi.dwProcessId;
    if (started) break;  // play.ps1 keeps running beside the game as its supervisor
    if (GetTickCount64() > deadline) {
      result = Launch::Slow;
      detail = T(L"The game is taking longer to start. Check cache/launcher_play.log.");
      break;
    }
  }
  CloseHandle(pi.hProcess);
  CloseHandle(pi.hThread);
  return result;
}

// ----------------------------------------------------------------------------------------------------- UI --

enum : int { kIdSave = 10, kIdPlay = 11, kIdFolder = 12, kIdControls = 13, kIdPageSettings = 14, kIdAdvanced = 15,
              kIdLayout = 16, kIdRestoreKeys = 17, kIdLanguage = 18, kIdMods = 19, kIdModList = 20, kIdModZip = 21,
              kIdModFolder = 22, kIdLevelEditor = 90, kIdLevelEditor3D = 91, kIdModWorkshop = 92, kIdEarlierSaves = 93, kIdSettingsFile = 94, kIdModLists = 95, kIdSlower = 96, kIdModToggle = 23, kIdModUp = 24, kIdModDown = 25, kIdModRemove = 26,
              kIdRestorePad = 27, kIdKeyTab = 28, kIdPadTab = 29, kIdCorrections = 30, kIdPrompt = 31, kIdRadio = 100, kIdSetting = 200, kIdKey = 400,
              kIdPad = 600, kIdValueEntry = 80 };
enum : UINT_PTR { kTimerPadPoll = 1, kTimerPadStatus = 2 };  // D-116
enum class Page { Settings, Controls, Advanced, Mods, Corrections };  // D-161: Corrections, its own page

// D-116: one reading of a controller, in the Xbox 360 pad's terms (buttons = X_INPUT_GAMEPAD_* bits).
struct PadSample {
  uint16_t buttons = 0;
  uint8_t lt = 0, rt = 0;
  int lx = 0, ly = 0, rx = 0, ry = 0;  // -32768 .. 32767
  bool guide = false, touchpad = false;
};

struct PadPrevious {
  PadSample sample;
  bool leftArmed = false, rightArmed = false;
};

struct Ui {
  Paths paths;
  Model model;
  HWND hwnd = nullptr;
  int dpi = 96, forcedDpi = 0, scrollY = 0, contentHeight = 0;
  int settingsLeft = 0, settingsRight = 0;  // G6-P49: the Settings page's column bottoms (content pixels; the dump)
  HFONT body = nullptr, bold = nullptr, title = nullptr;
  HBRUSH background = nullptr;
  HICON icon = nullptr;
  HWND titleText = nullptr, versionText = nullptr, homeText = nullptr, banner = nullptr, rule1 = nullptr,
       rule2 = nullptr, status = nullptr, saveButton = nullptr, playButton = nullptr, folderButton = nullptr, savesButton = nullptr, settingsFileButton = nullptr, slowerButton = nullptr,
       closeButton = nullptr, profileHint = nullptr;
  HWND radios[3] = {}, radioText[3] = {}, lastFocus = nullptr;
  // M32 (D-069): three pages in one window: settings, the keyboard (Controls) and Advanced (troubleshooting).
  HWND controlsButton = nullptr, settingsButton = nullptr, advancedButton = nullptr;
  // D-161: the Corrections page: its selector and the line naming the profile that sets the corrections.
  HWND correctionsButton = nullptr, correctionsProfile = nullptr;
  HWND layoutTitle = nullptr, layoutBox = nullptr, restoreKeys = nullptr, controlsNote = nullptr, keyHead[6] = {},
       controlsRule = nullptr;
  HWND padTitle = nullptr, padRestore = nullptr;  // D-115
  // D-116: the Controls page's tabs, the controller tab's status line and help.
  HWND keyTab = nullptr, padTab = nullptr, padStatus = nullptr, padHint = nullptr;
  // D-116: every page's controls are children of this window, which covers the band between the header and the button
  // row: a scrolled page is cut off at its edges by the window manager itself.
  HWND host = nullptr, makeParent = nullptr;
  // G6-P199 (D-421): hover help for a setting whose help is not drawn under it (a check box preference, the
  // left-column drop-down); key -> the text, for the UI test's dump.
  HWND tooltip = nullptr;
  std::vector<std::pair<std::wstring, std::wstring>> tips;
  std::map<std::wstring, HWND> padGroupTitles;
  std::vector<HWND> keyPage, padPage;  // the two tabs' controls (both also in controlsPage)
  HWND padTuneTitle = nullptr;          // G6-P205 (D-432): "Sticks and camera" on the Controller tab, or none
  HWND advancedTitle = nullptr, advancedText = nullptr, languageTitle = nullptr, languageBox = nullptr;

  std::vector<HWND> settingsPage, controlsPage, advancedPage, modsPage, correctionsPage;
  // M33 (D-070): the Mods page (rows of r3hd_mods.py list, read when the page is first shown).
  HWND modsButton = nullptr, modsTitle = nullptr, modsText = nullptr, modList = nullptr, modDetail = nullptr,
       modZip = nullptr, modFolder = nullptr, modWorkshop = nullptr, levelEditor = nullptr, levelEditor3D = nullptr, modToggle = nullptr, modLists = nullptr, modUp = nullptr, modDown = nullptr, modRemove = nullptr,
       modsNote = nullptr;
  std::vector<ModRow> mods;
  bool modsLoaded = false;
  std::wstring modsError;
  std::map<std::wstring, HWND> keyGroupTitles;
  Page page = Page::Settings;
  // The keys the Controls page shows (input id -> slots) and the layout they start from.
  std::map<std::wstring, Slots> keys;
  std::wstring keyLayout;
  std::map<std::wstring, std::wstring> pad;  // D-115: input -> the button the page shows (every input of the map)
  bool padTabShown = false;                   // D-116: the Controls page shows the Controller tab
  int padCapture = -1;                        // D-116: the action waiting for a press (-1: none)
  ULONGLONG padCaptureEnd = 0, padCheckAt = 0, testClock = 0;
  std::map<std::wstring, PadPrevious> padPrev;  // sample and stick re-arm state per capture/source
  bool rawRegistered = false;
  std::wstring padConnected;                  // what the status line names ("" = no controller)
  std::wstring simPads;                       // --ui-test: the controllers the test says are connected (never read)
  int viewTop = 0, viewBottom = 0;            // D-116: the page's visible band (client pixels) when it scrolls
  int userHeight = 0;                         // D-116: a height the person gave the window (0 = fit the page)
  int naturalHeight = 0;                      // D-116: the window height that shows the whole page
  bool tight = false;  // G6-P235: Settings closes its gaps, Advanced puts its explanations beside the settings, Corrections takes two columns; only when they would scroll or pass 670 px (at 96 DPI)
  bool fitting = false;                       // D-116: inside Fit (its own WM_SIZE is not a person's resize)
  // M43 (D-080): the point the window keeps as its centre when a page of another height is shown: the work area's
  // centre at start, the window's own centre once a person has moved it, the system's rectangle after a DPI change.
  POINT anchor{};
  bool userPlaced = false;
  RECT placed{};      // where Fit last put the window: a move loop that ends there (a click on the title bar) is no move
  RECT forcedWork{};  // --ui-test `workarea`: a smaller screen's work area (empty: the monitor's)
  int captureInput = -1, captureSlot = 0;  // -1: no key capture
  std::map<std::wstring, HWND> groupTitle;
  std::vector<HWND> secondary;  // grey help text
  bool bannerError = false, statusError = false, dirty = false, testMode = false;
  int profile = 0;           // 0 vanilla, 1 hdplus, 2 custom
  int shownFixed = 0;        // the fixed preset the corrections showed before Custom was chosen
  bool haveCustom = false;   // custom choices exist (saved, or made in this session)
  std::wstring customBase = L"vanilla";
  std::map<std::wstring, std::wstring> chosen;  // what the controls show
  std::map<std::wstring, std::wstring> customValues;
  std::vector<std::wstring> log;  // --ui-test journal
};

Ui g;
std::vector<HWND> promptRadios;  // registry-ordered choices; first is the setting control

int S(int v) { return MulDiv(v, g.dpi, 96); }

const wchar_t* PresetKey(int i) { return i == 0 ? L"vanilla" : i == 1 ? L"hdplus" : L"custom"; }

void Note(const std::wstring& s) { if (g.testMode) g.log.push_back(s); }

int Ask(const std::wstring& text, UINT flags, int testAnswer) {
  if (g.testMode) { Note(L"dialog: " + text); return testAnswer; }  // never a modal box on the private desktop
  return MessageBoxW(g.hwnd, text.c_str(), T(L"Rayman 3 HD Settings").c_str(), flags);
}

void CreateFonts() {
  for (HFONT* f : {&g.body, &g.bold, &g.title}) if (*f) { DeleteObject(*f); *f = nullptr; }
  NONCLIENTMETRICSW ncm{sizeof ncm};
  using Fn = BOOL(WINAPI*)(UINT, UINT, PVOID, UINT, UINT);
  auto forDpi = (Fn)GetProcAddress(GetModuleHandleW(L"user32.dll"), "SystemParametersInfoForDpi");
  if (!(forDpi && forDpi(SPI_GETNONCLIENTMETRICS, sizeof ncm, &ncm, 0, g.dpi))) {
    SystemParametersInfoW(SPI_GETNONCLIENTMETRICS, sizeof ncm, &ncm, 0);
    HDC dc = GetDC(nullptr);
    ncm.lfMessageFont.lfHeight = MulDiv(ncm.lfMessageFont.lfHeight, g.dpi, GetDeviceCaps(dc, LOGPIXELSY));
    ReleaseDC(nullptr, dc);
  }
  LOGFONTW lf = ncm.lfMessageFont;
  g.body = CreateFontIndirectW(&lf);
  lf.lfWeight = FW_SEMIBOLD;
  g.bold = CreateFontIndirectW(&lf);
  lf.lfHeight = lf.lfHeight * 3 / 2;
  g.title = CreateFontIndirectW(&lf);
}

// Settings uses resource 2, matching its shortcuts (MIT Fluent gear).
HICON LoadAppIcon(HINSTANCE inst, int metric) {
  int size = GetSystemMetrics(metric);
  return (HICON)LoadImageW(inst, MAKEINTRESOURCEW(2), IMAGE_ICON, size, size, LR_DEFAULTCOLOR | LR_SHARED);
}

HWND Make(const wchar_t* cls, const std::wstring& text, DWORD style, int id = 0) {
  HWND h = CreateWindowExW(0, cls, T(text).c_str(), WS_CHILD | WS_VISIBLE | style, 0, 0, 10, 10,
                           g.makeParent ? g.makeParent : g.hwnd,
                           (HMENU)(INT_PTR)id, GetModuleHandleW(nullptr), nullptr);
  return h;
}

HWND Text(const std::wstring& text, bool grey = false) {
  HWND h = Make(L"STATIC", text, SS_LEFT | SS_NOPREFIX);
  if (grey) g.secondary.push_back(h);
  return h;
}

Setting* Find(int id) {
  int i = id - kIdSetting;
  return i >= 0 && i < (int)g.model.settings.size() ? &g.model.settings[i] : nullptr;
}

std::wstring SettingLabel(const Setting& s) {
  return s.note.empty() ? T(s.label) : T(s.label) + L" (" + T(s.note) + L")";
}

// D-116: an action's name as a table row shows it: the text before its first ';', '.' or ':' (translated first).
std::wstring ShortAction(const std::wstring& action) {
  std::wstring a = T(action);
  size_t cut = a.find_first_of(L";.:");
  return cut == std::wstring::npos ? a : a.substr(0, cut);
}

// ------------------------------------------------------------------------------------------- value slider --
// G6-P199 (D-421): the value slider (the frame rate limit). Its trackbar's positions are the offered values in order
// (60 ... 360, then Unlimited; frame generation on: 120 ... 360); the entry box beside it shows the chosen value
// ("237", "Unlimited") and takes an exact one. The bar, the box and the saved choice always agree: a stored value
// that is not offered now (60 or Unlimited with frame generation) is shown as the first offered value (120: what the
// game runs, frame_rate_plan) and kept until the person changes it.
void Show();
void Changed();
void PlaceForcedTips();  // G6-P199 (D-424)
void SetStatus(const std::wstring& s, bool error);

bool Numeric(const std::wstring& v) { return !v.empty() && std::all_of(v.begin(), v.end(), [](wchar_t c) { return c >= L'0' && c <= L'9'; }); }
// The box's text for values[j]: its number, or its label when it has none (Unlimited).
std::wstring EntryText(const Setting& s, size_t j) { return Numeric(s.values[j].value) ? s.values[j].value : T(s.values[j].label); }
// The unit after the box: the label after its number, without a note in brackets ("60 FPS (Original)" -> "FPS").
std::wstring UnitText(const Setting& s, size_t j) {
  const std::wstring& v = s.values[j].value;
  std::wstring l = T(s.values[j].label);
  if (!Numeric(v) || l.compare(0, v.size(), v) != 0) return L"";
  l = l.substr(v.size());
  size_t a = l.find_first_not_of(L' '), b = l.find(L" (");
  return a == std::wstring::npos ? L"" : l.substr(a, b == std::wstring::npos ? std::wstring::npos : b - a);
}
// The listed position shown for the chosen value (0, the first offered value, when it is not offered now).
size_t ShownPosition(const Setting& s) {
  const std::wstring& v = g.chosen[s.key];
  for (size_t k = 0; k < s.listed.size(); ++k) if (s.values[s.listed[k]].value == v) return k;
  return 0;
}
void ChooseListed(Setting& s, size_t k) {
  if (k >= s.listed.size()) return;
  if (g.chosen[s.key] != s.values[s.listed[k]].value) { g.chosen[s.key] = s.values[s.listed[k]].value; Changed(); }
  else Show();
}
std::wstring Lower(std::wstring t) { for (auto& c : t) c = (wchar_t)towlower(c); return t; }
// The entry box's text chosen (Enter, the focus leaving it after an edit): a whole number becomes that value, or the
// nearest end of the offered numbers when it is outside them; a value's label or key (Unlimited) where it is offered;
// "237 FPS" is read as 237. Anything else is refused: the status line says what the box takes, the box shows the
// value again. The box never keeps text that is not the chosen value.
void CommitEntry(size_t i) {
  Setting& s = g.model.settings[i];
  if (!s.entry || !IsWindowEnabled(s.entry)) return;
  wchar_t buf[64] = {};
  GetWindowTextW(s.entry, buf, 64);
  std::wstring t = buf;
  t.erase(0, std::min(t.size(), t.find_first_not_of(L" \t")));
  while (!t.empty() && (t.back() == L' ' || t.back() == L'\t')) t.pop_back();
  SendMessageW(s.entry, EM_SETMODIFY, FALSE, 0);
  long first = -1, last = -1;  // the offered numbers' ends
  for (size_t k = 0; k < s.listed.size(); ++k)
    if (Numeric(s.values[s.listed[k]].value)) { if (first < 0) first = (long)k; last = (long)k; }
  std::wstring number = t;
  for (size_t k = 0; k < s.listed.size(); ++k) {  // "237 FPS": the number before the unit
    std::wstring unit = Lower(UnitText(s, s.listed[k]));
    std::wstring low = Lower(number);
    if (!unit.empty() && low.size() > unit.size() && low.compare(low.size() - unit.size(), unit.size(), unit) == 0) {
      number = number.substr(0, number.size() - unit.size());
      while (!number.empty() && number.back() == L' ') number.pop_back();
      break;
    }
  }
  if (Numeric(number) && number.size() <= 6 && first >= 0) {
    long n = wcstol(number.c_str(), nullptr, 10);
    long lo = wcstol(s.values[s.listed[first]].value.c_str(), nullptr, 10);
    long hi = wcstol(s.values[s.listed[last]].value.c_str(), nullptr, 10);
    n = std::clamp(n, lo, hi);
    for (size_t k = 0; k < s.listed.size(); ++k)
      if (s.values[s.listed[k]].value == std::to_wstring(n)) { ChooseListed(s, k); return; }
  }
  for (size_t k = 0; k < s.listed.size() && !t.empty(); ++k)
    if (!Numeric(s.values[s.listed[k]].value) &&
        (Lower(t) == Lower(s.values[s.listed[k]].value) || Lower(t) == Lower(T(s.values[s.listed[k]].label)))) {
      ChooseListed(s, k);
      return;
    }
  Show();
  if (first < 0) return;
  std::wstring other;
  for (size_t k = 0; k < s.listed.size(); ++k) if (!Numeric(s.values[s.listed[k]].value)) other = T(s.values[s.listed[k]].label);
  SetStatus(other.empty() ? F(L"Enter a whole number from {from} to {to}.",
                              {{L"from", s.values[s.listed[first]].value}, {L"to", s.values[s.listed[last]].value}})
                          : F(L"Enter a whole number from {from} to {to}, or {other}.",
                              {{L"from", s.values[s.listed[first]].value}, {L"to", s.values[s.listed[last]].value},
                               {L"other", other}}), true);
}
// The entry box: Enter chooses its text (not the window's default button), Escape shows the value again, Up / Down
// step one value like the bar's arrow keys; the focus leaving it after an edit chooses its text.
LRESULT CALLBACK ValueEntryProc(HWND h, UINT msg, WPARAM wp, LPARAM lp, UINT_PTR, DWORD_PTR ref) {
  switch (msg) {
    case WM_GETDLGCODE:
      if (wp == VK_RETURN || wp == VK_ESCAPE) return DefSubclassProc(h, msg, wp, lp) | DLGC_WANTALLKEYS;
      break;
    case WM_KEYDOWN:
      if (wp == VK_RETURN) { CommitEntry((size_t)ref); SendMessageW(h, EM_SETSEL, 0, -1); return 0; }
      if (wp == VK_ESCAPE) { SendMessageW(h, EM_SETMODIFY, FALSE, 0); Show(); SendMessageW(h, EM_SETSEL, 0, -1); return 0; }
      if (wp == VK_UP || wp == VK_DOWN) {
        Setting& s = g.model.settings[(size_t)ref];
        if (SendMessageW(h, EM_GETMODIFY, 0, 0)) CommitEntry((size_t)ref);
        size_t k = ShownPosition(s);
        if (wp == VK_UP && k + 1 < s.listed.size()) ++k;
        else if (wp == VK_DOWN && k > 0) --k;
        ChooseListed(s, k);
        SendMessageW(h, EM_SETSEL, 0, -1);
        return 0;
      }
      break;
    case WM_CHAR:
      if (wp == L'\r' || wp == 27) return 0;  // no beep: handled at the key-down
      break;
    case WM_KILLFOCUS:
      if (SendMessageW(h, EM_GETMODIFY, 0, 0)) CommitEntry((size_t)ref);
      break;
    case WM_NCDESTROY:
      RemoveWindowSubclass(h, ValueEntryProc, 1);
      break;
  }
  return DefSubclassProc(h, msg, wp, lp);
}

void BuildControls() {
  g.titleText = Make(L"STATIC", L"Rayman 3 HD Recompiled", SS_LEFT | SS_NOPREFIX);
  g.versionText = Make(L"STATIC", L"", SS_RIGHT | SS_NOPREFIX);
  g.secondary.push_back(g.versionText);
  g.homeText = Make(L"STATIC", L"", SS_LEFT | SS_NOPREFIX | SS_PATHELLIPSIS);
  g.secondary.push_back(g.homeText);
  g.banner = Text(L"");
  g.rule1 = Make(L"STATIC", L"", SS_ETCHEDHORZ);
  // D-116: the page host (here in the window's order, so Tab goes header, page, button row), then the pages in it.
  g.host = CreateWindowExW(WS_EX_CONTROLPARENT, kHostClass, L"", WS_CHILD | WS_VISIBLE | WS_CLIPCHILDREN, 0, 0, 10, 10,
                           g.hwnd, nullptr, GetModuleHandleW(nullptr), nullptr);
  g.makeParent = g.host;
  g.groupTitle[L"profile"] = Make(L"STATIC", T(L"Game profile"), SS_LEFT | SS_NOPREFIX);
  for (int i = 0; i < 3; ++i) {
    const Preset& p = g.model.presets[i];
    g.radios[i] = Make(L"BUTTON", p.name, BS_AUTORADIOBUTTON | WS_TABSTOP | (i == 0 ? WS_GROUP : 0), kIdRadio + i);
    g.radioText[i] = Text(p.text, true);
  }
  g.profileHint = Text(T(L"Saving Vanilla or HD+ drops Custom choices. Display settings and gameplay "
                       L"subtitles apply to every profile."), true);
  g.settingsPage.push_back(g.groupTitle[L"profile"]);
  for (int i = 0; i < 3; ++i) { g.settingsPage.push_back(g.radios[i]); g.settingsPage.push_back(g.radioText[i]); }
  g.settingsPage.push_back(g.profileHint);
  // D-203: an independent artwork preference below Game profile in the left column.
  promptRadios.clear();
  for (auto& setting : g.model.settings) if (setting.Prompts()) {
    setting.title = g.groupTitle[L"prompts"] = Make(L"STATIC", setting.label, SS_LEFT | SS_NOPREFIX);
    setting.helpText = Text(setting.help, true);
    for (size_t i = 0; i < setting.values.size(); ++i) {
      HWND h = Make(L"BUTTON", setting.values[i].label,
                    BS_AUTORADIOBUTTON | WS_TABSTOP | (i == 0 ? WS_GROUP : 0), kIdPrompt + (int)i);
      promptRadios.push_back(h);
    }
    setting.control = promptRadios.front();
    for (HWND h : {setting.title, setting.helpText}) g.settingsPage.push_back(h);
    for (HWND h : promptRadios) g.settingsPage.push_back(h);
  }
  bool firstInGroup = true;
  for (const auto& gr : g.model.groups)
    if (gr.first != L"corrections" && gr.first != L"advanced") {
      for (auto& s : g.model.settings) if (s.Moved()) s.shown = gr.first;
      break;
    }
  for (auto& s : g.model.settings) if (s.OnPadTab()) s.shown = L"pad";  // G6-P205 (D-432): made with the Controls page
  // G6-P49 (D-303): a LEFT_COLUMN check box (the score HUD key) is drawn at the end of the left column, under the button prompts: the
  // right column has no room left at 150 % on a 1080p screen (G6-P45), the left one has. Made here, so Tab reaches it
  // in reading order (the left column, then the right). Its group, key and saving are unchanged; its help is shown.
  // G6-P199 (D-421): then a LEFT_COLUMN value (the frame rate limit) as a slider row like the mouse sensitivity's:
  // label, bar, an entry box for an exact value and its unit; then a LEFT_COLUMN check box of another group (frame
  // generation, which sets the limit's range) under it. There is no room for their help under them at 150 % on a
  // 1080p screen (D-161): theirs is the hover help.
  for (int pass = 0; pass < 4; ++pass)  // the score HUD key, a drop-down, the value, its check box: Tab follows the reading order
  for (size_t i = 0; i < g.model.settings.size(); ++i) {
    Setting& s = g.model.settings[i];
    if (!s.leftColumn || s.slider || s.LeftPlace() != pass) continue;
    s.shown = L"left_column";
    if (s.Toggle()) {
      s.control = Make(L"BUTTON", SettingLabel(s), BS_AUTOCHECKBOX | WS_TABSTOP | WS_GROUP, kIdSetting + (int)i);
      // G6-P199 (D-421): its help is the hover help too (its label names the key): the column now also holds the
      // frame rate limit and frame generation, and Turkish must still fit 1920 x 1032 at 144 DPI (D-161).
    } else if (s.valueSlider) {
      s.title = Make(L"STATIC", SettingLabel(s), SS_LEFT | SS_NOPREFIX);  // before the bar: its accessible name
      s.control = Make(TRACKBAR_CLASSW, L"", TBS_HORZ | TBS_NOTICKS | TBS_DOWNISLEFT | WS_TABSTOP | WS_GROUP,
                       kIdSetting + (int)i);
      SendMessageW(s.control, TBM_SETLINESIZE, 0, 1);    // arrow keys: exactly one value (1 FPS)
      SendMessageW(s.control, TBM_SETPAGESIZE, 0, 10);   // Page Up / Page Down: ten
      s.entry = CreateWindowExW(WS_EX_CLIENTEDGE, L"EDIT", L"", WS_CHILD | WS_VISIBLE | WS_TABSTOP | WS_GROUP |
                                ES_AUTOHSCROLL | ES_CENTER, 0, 0, 10, 10, g.makeParent ? g.makeParent : g.hwnd,
                                (HMENU)(INT_PTR)kIdValueEntry, GetModuleHandleW(nullptr), nullptr);
      SendMessageW(s.entry, EM_SETLIMITTEXT, 24, 0);
      SetWindowSubclass(s.entry, ValueEntryProc, 1, (DWORD_PTR)i);
      s.valueText = Make(L"STATIC", L"", SS_LEFT | SS_NOPREFIX);  // the unit ("FPS")
      s.listed.clear();
      for (size_t j = 0; j < s.values.size(); ++j) s.listed.push_back(j);
      SendMessageW(s.control, TBM_SETRANGE, TRUE, MAKELPARAM(0, (int)s.values.size() - 1));
    } else {
      s.title = Make(L"STATIC", SettingLabel(s), SS_LEFT | SS_NOPREFIX);  // before its box: the box's accessible name
      s.control = Make(WC_COMBOBOXW, L"", CBS_DROPDOWNLIST | WS_VSCROLL | WS_TABSTOP | WS_GROUP, kIdSetting + (int)i);
      for (const auto& v : s.values) SendMessageW(s.control, CB_ADDSTRING, 0, (LPARAM)T(v.label).c_str());
      s.listed.clear();
      for (size_t j = 0; j < s.values.size(); ++j) s.listed.push_back(j);
    }
    for (HWND h : {s.title, s.control, s.entry, s.valueText, s.helpText}) if (h) g.settingsPage.push_back(h);
  }
  // D-151: controls are made, and so tabbed, in reading order: the corrections (D-161: their own page, which shows
  // the profile that sets them), then the Settings page's groups.
  auto groups = g.model.groups;
  std::stable_partition(groups.begin(), groups.end(), [](const auto& gr) { return gr.first == L"corrections"; });
  for (const auto& gr : groups) {
    // D-220: a Settings-page group none of whose settings is drawn in it (Controller: its button prompts are drawn
    // under the profile) gets no heading of its own, so no empty title takes room in the right column.
    if (gr.first != L"corrections" && gr.first != L"advanced" &&
        std::none_of(g.model.settings.begin(), g.model.settings.end(),
                     [&](const Setting& s) { return s.Shown() == gr.first && !s.Prompts(); }))
      continue;
    if (!g.groupTitle.count(gr.first)) g.groupTitle[gr.first] = Make(L"STATIC", gr.second, SS_LEFT | SS_NOPREFIX);
    // M32: the troubleshooting group lives on the Advanced page, out of the everyday settings.
    std::vector<HWND>& pageList = gr.first == L"advanced" ? g.advancedPage
                                : gr.first == L"corrections" ? g.correctionsPage : g.settingsPage;
    pageList.push_back(g.groupTitle[gr.first]);
    if (gr.first == L"corrections") {
      g.correctionsProfile = Text(L"");  // its text is the profile shown now (Show)
      pageList.push_back(g.correctionsProfile);
    }
    for (size_t i = 0; i < g.model.settings.size(); ++i) {
      Setting& s = g.model.settings[i];
      if (s.Shown() != gr.first || s.Prompts()) continue;
      int id = kIdSetting + (int)i;
      if (s.slider) {
        s.title = Make(L"STATIC", SettingLabel(s), SS_LEFT | SS_NOPREFIX);  // before the bar: its accessible name
        s.control = Make(TRACKBAR_CLASSW, L"", TBS_HORZ | TBS_NOTICKS | TBS_DOWNISLEFT | WS_TABSTOP | WS_GROUP, id);
        SendMessageW(s.control, TBM_SETRANGE, TRUE, MAKELPARAM(0, (int)s.values.size() - 1));
        SendMessageW(s.control, TBM_SETLINESIZE, 0, 1);
        SendMessageW(s.control, TBM_SETPAGESIZE, 0, 10);
        s.valueText = Make(L"STATIC", L"", SS_RIGHT | SS_NOPREFIX);
      } else if (s.Toggle()) {
        s.control = Make(L"BUTTON", SettingLabel(s), BS_AUTOCHECKBOX | WS_TABSTOP | (firstInGroup || s.Moved() ? WS_GROUP : 0),
                         id);
      } else {
        s.title = Make(L"STATIC", SettingLabel(s), SS_LEFT | SS_NOPREFIX);  // before its box: the box's accessible name
        s.control = Make(WC_COMBOBOXW, L"", CBS_DROPDOWNLIST | WS_VSCROLL | WS_TABSTOP | WS_GROUP, id);
        for (const auto& v : s.values) SendMessageW(s.control, CB_ADDSTRING, 0, (LPARAM)T(v.label).c_str());
        s.listed.clear();
        for (size_t j = 0; j < s.values.size(); ++j) s.listed.push_back(j);
      }
      firstInGroup = false;
      // D-090 / D-438: preference-scoped subtitle settings moved under Display use hover help to stay compact
      if (!s.help.empty() && !((s.Toggle() || s.Moved()) && s.scope == L"preference")) s.helpText = Text(s.help, true);
      for (HWND h : {s.title, s.control, s.valueText, s.helpText}) if (h) pageList.push_back(h);
    }
  }
  // M32 (D-069): the Controls page. D-116: two tabs (push-like radio buttons). Keyboard: a layout, then one row per
  // pad input with two key buttons, in two columns of groups. M43 (D-080): inputs not yet characterised are not shown
  // at all; their keys stay in the map (saved, restored with a layout, part of the conflict check).
  g.keyTab = Make(L"BUTTON", T(L"&Keyboard"), BS_AUTORADIOBUTTON | BS_PUSHLIKE | WS_TABSTOP | WS_GROUP, kIdKeyTab);
  g.padTab = Make(L"BUTTON", T(L"C&ontroller"), BS_AUTORADIOBUTTON | BS_PUSHLIKE, kIdPadTab);
  g.layoutTitle = Make(L"STATIC", T(L"Layout"), SS_LEFT | SS_NOPREFIX);
  g.layoutBox = Make(WC_COMBOBOXW, L"", CBS_DROPDOWNLIST | WS_VSCROLL | WS_TABSTOP | WS_GROUP, kIdLayout);
  for (const auto& l : g.model.layouts) SendMessageW(g.layoutBox, CB_ADDSTRING, 0, (LPARAM)T(l.name).c_str());
  g.restoreKeys = Make(L"BUTTON", T(L"&Restore defaults"), BS_PUSHBUTTON | WS_TABSTOP | WS_GROUP, kIdRestoreKeys);
  const std::wstring heads[3] = {T(L"Action"), T(L"Key"), T(L"Second key")};
  for (int c = 0; c < 6; ++c) {
    g.keyHead[c] = Make(L"STATIC", heads[c % 3], SS_LEFT | SS_NOPREFIX);
    g.groupTitle[L"controls.head" + std::to_wstring(c)] = g.keyHead[c];  // bold, like a group title
  }
  g.controlsRule = Make(L"STATIC", L"", SS_ETCHEDHORZ);
  g.keyPage = {g.layoutTitle, g.layoutBox, g.restoreKeys, g.controlsRule};
  g.keyPage.insert(g.keyPage.end(), std::begin(g.keyHead), std::end(g.keyHead));
  for (const auto& kg : g.model.keyGroups) {
    HWND t = Make(L"STATIC", kg.second, SS_LEFT | SS_NOPREFIX);
    g.keyGroupTitles[kg.first] = t;
    g.groupTitle[L"keys." + kg.first] = t;
    g.keyPage.push_back(t);
    for (size_t i = 0; i < g.model.keyInputs.size(); ++i) {
      KeyInput& in = g.model.keyInputs[i];
      if (in.group != kg.first) continue;
      in.text = Text(ShortAction(in.action));  // before its buttons: their accessible name
      for (int s = 0; s < 2; ++s)
        in.button[s] = Make(L"BUTTON", L"", BS_PUSHBUTTON | WS_TABSTOP | (i == 0 && s == 0 ? WS_GROUP : 0),
                            kIdKey + (int)i * 2 + s);
      for (HWND h : {in.text, in.button[0], in.button[1]}) g.keyPage.push_back(h);
    }
  }
  g.controlsNote = Text(T(L"Click a key to change it, then press the new key (Esc cancels). Right-click a key or press "
                        L"Delete to remove it. ") + T(g.model.keyNote), true);
  g.keyPage.push_back(g.controlsNote);
  // D-116: the Controller tab: the connected controller and Restore, the help, then one row per listed action with a
  // button that starts a capture (its caption: the physical input the action uses now).
  g.padStatus = Text(L"");
  g.padRestore = Make(L"BUTTON", T(L"Restore controller d&efaults"), BS_PUSHBUTTON | WS_TABSTOP | WS_GROUP, kIdRestorePad);
  g.padHint = Text(T(L"Click an action, then press the controller button you want. Assigned buttons swap; Esc cancels."), true);
  g.padPage = {g.padStatus, g.padRestore, g.padHint};
  for (const auto& pg : g.model.padGroups) {
    HWND t = Make(L"STATIC", pg.second, SS_LEFT | SS_NOPREFIX);
    g.padGroupTitles[pg.first] = t;
    g.groupTitle[L"pad." + pg.first] = t;
    g.padPage.push_back(t);
    for (size_t i = 0; i < g.model.padActions.size(); ++i) {
      PadAction& pa = g.model.padActions[i];
      if (pa.group != pg.first) continue;
      pa.text = Text(pa.name);  // before its button: the button's accessible name
      pa.button = Make(L"BUTTON", L"", BS_PUSHBUTTON | WS_TABSTOP | (i == 0 ? WS_GROUP : 0), kIdPad + (int)i);
      g.padPage.insert(g.padPage.end(), {pa.text, pa.button});
    }
  }
  // G6-P205 (D-432): the controller's stick deadzones and camera sensitivity (registry group "controller", sliders),
  // under the actions' table; their help is the hover help (the tab has no room for it at 150 % on a 1080p screen).
  g.padTuneTitle = nullptr;
  for (size_t i = 0; i < g.model.settings.size(); ++i) {
    Setting& s = g.model.settings[i];
    if (s.Shown() != L"pad") continue;
    if (!g.padTuneTitle) {
      g.padTuneTitle = Make(L"STATIC", T(L"Sticks and camera"), SS_LEFT | SS_NOPREFIX);
      g.groupTitle[L"pad.tune"] = g.padTuneTitle;  // bold, like a group title
      g.padPage.push_back(g.padTuneTitle);
    }
    s.title = Make(L"STATIC", SettingLabel(s), SS_LEFT | SS_NOPREFIX);  // before the bar: its accessible name
    if (!s.slider) {  // G6-P258 (D-479): a list of values
      s.control = Make(WC_COMBOBOXW, L"", CBS_DROPDOWNLIST | WS_VSCROLL | WS_TABSTOP | WS_GROUP, kIdSetting + (int)i);
      for (const auto& v : s.values) SendMessageW(s.control, CB_ADDSTRING, 0, (LPARAM)T(v.label).c_str());
      s.listed.clear();
      for (size_t j = 0; j < s.values.size(); ++j) s.listed.push_back(j);
      for (HWND h : {s.title, s.control}) g.padPage.push_back(h);
      continue;
    }
    s.control = Make(TRACKBAR_CLASSW, L"", TBS_HORZ | TBS_NOTICKS | TBS_DOWNISLEFT | WS_TABSTOP | WS_GROUP,
                     kIdSetting + (int)i);
    SendMessageW(s.control, TBM_SETRANGE, TRUE, MAKELPARAM(0, (int)s.values.size() - 1));
    SendMessageW(s.control, TBM_SETLINESIZE, 0, 1);   // arrow keys: exactly one percent
    SendMessageW(s.control, TBM_SETPAGESIZE, 0, 10);  // Page Up / Page Down: ten
    s.valueText = Make(L"STATIC", L"", SS_RIGHT | SS_NOPREFIX);
    for (HWND h : {s.title, s.control, s.valueText}) g.padPage.push_back(h);
  }
  g.controlsPage = {g.keyTab, g.padTab};
  g.controlsPage.insert(g.controlsPage.end(), g.keyPage.begin(), g.keyPage.end());
  g.controlsPage.insert(g.controlsPage.end(), g.padPage.begin(), g.padPage.end());
  // G6-P199 (D-421): hover help for every setting whose help is not drawn under it. The tool tip is a pop-up owned by
  // the window (not one of its children), so it is made again with the controls.
  if (g.tooltip) DestroyWindow(g.tooltip);
  g.tips.clear();
  g.tips.reserve(2 * g.model.settings.size());  // never reallocated: the tool tip holds the texts' pointers
  g.tooltip = CreateWindowExW(0, TOOLTIPS_CLASSW, nullptr, WS_POPUP | TTS_ALWAYSTIP | TTS_NOPREFIX, CW_USEDEFAULT,
                              CW_USEDEFAULT, CW_USEDEFAULT, CW_USEDEFAULT, g.hwnd, nullptr, GetModuleHandleW(nullptr), nullptr);
  if (g.tooltip) {
    SendMessageW(g.tooltip, TTM_SETMAXTIPWIDTH, 0, S(360));
    SendMessageW(g.tooltip, TTM_SETDELAYTIME, TTDT_AUTOPOP, 30000);
    for (auto& s : g.model.settings) {
      if (s.help.empty() || s.helpText || !s.control || s.Prompts()) continue;
      g.tips.emplace_back(s.key, T(s.help));
      for (HWND h : {s.control, s.title, s.entry}) {
        if (!h) continue;
        TTTOOLINFOW ti{sizeof ti};
        ti.uFlags = TTF_IDISHWND | TTF_SUBCLASS;
        ti.hwnd = g.hwnd;
        ti.uId = (UINT_PTR)h;
        ti.lpszText = (LPWSTR)g.tips.back().second.c_str();
        SendMessageW(g.tooltip, TTM_ADDTOOLW, 0, (LPARAM)&ti);
      }
    }
    for (auto& s : g.model.settings) {  // G6-P199 (D-424): the forced note over a disabled check box
      if (s.forcedValue.empty() || !s.control) continue;
      g.tips.emplace_back(s.key + L".forced", T(s.forcedNote));
      TTTOOLINFOW ti{sizeof ti};
      ti.uFlags = TTF_SUBCLASS;
      ti.hwnd = GetParent(s.control);
      ti.uId = (UINT_PTR)s.control ^ 0x5A5A;
      ti.lpszText = (LPWSTR)g.tips.back().second.c_str();
      SendMessageW(g.tooltip, TTM_ADDTOOLW, 0, (LPARAM)&ti);
    }
  }
  // M32: Advanced holds the troubleshooting settings (registry group "advanced") and the installation folder.
  g.advancedTitle = Make(L"STATIC", T(L"Advanced"), SS_LEFT | SS_NOPREFIX);
  g.groupTitle[L"advanced.page"] = g.advancedTitle;
  g.advancedText = Text(T(L"For troubleshooting. You do not need to change anything here to play."), true);
  g.folderButton = Make(L"BUTTON", T(L"Open the installation &folder"), BS_PUSHBUTTON | WS_TABSTOP | WS_GROUP, kIdFolder);
  g.makeParent = nullptr;  // the language choice is in the header
  g.languageTitle = Make(L"STATIC", T(L"Interface language"), SS_RIGHT | SS_NOPREFIX);
  g.languageBox = Make(WC_COMBOBOXW, L"", CBS_DROPDOWNLIST | WS_TABSTOP, kIdLanguage);
  g.makeParent = g.host;
  SendMessageW(g.languageBox, CB_ADDSTRING, 0, (LPARAM)L"English");
  SendMessageW(g.languageBox, CB_ADDSTRING, 0, (LPARAM)L"Türkçe");
  SendMessageW(g.languageBox, CB_SETCURSEL, uiLanguage == L"tr" ? 1 : 0, 0);
  g.advancedPage.insert(g.advancedPage.begin(), {g.advancedTitle, g.advancedText});
  g.advancedPage.push_back(g.folderButton);
  g.savesButton = Make(L"BUTTON", T(L"&Earlier saves..."), BS_PUSHBUTTON | WS_TABSTOP, kIdEarlierSaves);  // G6-P270 (D-497)
  g.advancedPage.push_back(g.savesButton);
  g.slowerButton = Make(L"BUTTON", T(L"For a slo&wer computer..."), BS_PUSHBUTTON | WS_TABSTOP, kIdSlower);  // G6-P284 (D-513)
  g.settingsFileButton = Make(L"BUTTON", T(L"Settings as a f&ile..."), BS_PUSHBUTTON | WS_TABSTOP, kIdSettingsFile);  // G6-P276 (D-505)
  g.advancedPage.push_back(g.slowerButton);
  g.advancedPage.push_back(g.settingsFileButton);
  // M33 (D-070): Mods: the installed data mods, in priority order (the first wins where two change the same thing).
  g.modsTitle = Make(L"STATIC", T(L"Mods"), SS_LEFT | SS_NOPREFIX);
  g.groupTitle[L"mods.page"] = g.modsTitle;
  g.modsText = Text(T(L"Community mods that replace textures or text. They never change your game files or saves, and "
                    L"Vanilla, HD+ and Custom stay as they are. Only data mods are accepted: no programs or scripts."), true);
  g.modList = Make(WC_LISTBOXW, L"", LBS_NOTIFY | LBS_NOINTEGRALHEIGHT | WS_VSCROLL | WS_HSCROLL | WS_BORDER | WS_TABSTOP |
                   WS_GROUP, kIdModList);
  // M43 (D-080): the selected mod's details in a read-only box of a fixed height that scrolls, so a long description
  // (or a long name, or a long reason it is not applied) is never cut off and the page never changes height.
  g.modDetail = Make(L"EDIT", L"", ES_MULTILINE | ES_READONLY | ES_AUTOVSCROLL | WS_VSCROLL | WS_BORDER | WS_TABSTOP);
  g.modZip = Make(L"BUTTON", T(L"&Install .zip..."), BS_PUSHBUTTON | WS_TABSTOP | WS_GROUP, kIdModZip);
  g.modFolder = Make(L"BUTTON", T(L"Install &folder..."), BS_PUSHBUTTON | WS_TABSTOP, kIdModFolder);
  g.modWorkshop = Make(L"BUTTON", T(L"Mod &Workshop..."), BS_PUSHBUTTON | WS_TABSTOP, kIdModWorkshop);  // G6-P262 (D-489)
  // G6-P31 (D-287): the constrained intro_20 level editor (its own window); its exported mods are installed here.
  // G6-P39 (D-295): the 3D Level Remix Editor first; the 2D editor stays as the classic / advanced editor.
  g.levelEditor3D = Make(L"BUTTON", T(L"Experimental &3D Level Viewer..."), BS_PUSHBUTTON | WS_TABSTOP, kIdLevelEditor3D);
  g.levelEditor = Make(L"BUTTON", T(L"C&lassic / Advanced Editor..."), BS_PUSHBUTTON | WS_TABSTOP, kIdLevelEditor);
  g.modToggle = Make(L"BUTTON", T(L"&Enable"), BS_PUSHBUTTON | WS_TABSTOP, kIdModToggle);
  g.modLists = Make(L"BUTTON", T(L"My &lists..."), BS_PUSHBUTTON | WS_TABSTOP, kIdModLists);  // G6-P282 (D-511)
  g.modUp = Make(L"BUTTON", T(L"&Up"), BS_PUSHBUTTON | WS_TABSTOP, kIdModUp);
  g.modDown = Make(L"BUTTON", T(L"&Down"), BS_PUSHBUTTON | WS_TABSTOP, kIdModDown);
  g.modRemove = Make(L"BUTTON", T(L"&Remove"), BS_PUSHBUTTON | WS_TABSTOP, kIdModRemove);
  g.modsNote = Text(T(L"Turkish and PT-BR translation mods need Game language set to English. Settings language only changes this app.") + L" " +
                    T(L"Changes apply the next time the game starts. A mod that does not fit this game version is not "
                    L"applied and the reason is shown here."), true);
  g.modsPage = {g.modsTitle, g.modsText, g.modList, g.modDetail, g.modZip, g.modFolder, g.modWorkshop, g.levelEditor3D, g.levelEditor, g.modToggle,
                g.modLists, g.modUp, g.modDown, g.modRemove, g.modsNote};
  g.makeParent = nullptr;  // the button row
  g.rule2 = Make(L"STATIC", L"", SS_ETCHEDHORZ);
  g.status = Text(L"");
  // The page selector: push-like radio buttons, the shown page's one pressed.
  g.settingsButton = Make(L"BUTTON", T(L"Se&ttings"), BS_AUTORADIOBUTTON | BS_PUSHLIKE | WS_TABSTOP | WS_GROUP, kIdPageSettings);
  g.correctionsButton = Make(L"BUTTON", T(L"Correctio&ns"), BS_AUTORADIOBUTTON | BS_PUSHLIKE, kIdCorrections);
  g.controlsButton = Make(L"BUTTON", T(L"&Controls"), BS_AUTORADIOBUTTON | BS_PUSHLIKE, kIdControls);
  g.advancedButton = Make(L"BUTTON", T(L"&Advanced"), BS_AUTORADIOBUTTON | BS_PUSHLIKE, kIdAdvanced);
  g.modsButton = Make(L"BUTTON", T(L"&Mods"), BS_AUTORADIOBUTTON | BS_PUSHLIKE, kIdMods);
  g.saveButton = Make(L"BUTTON", T(L"&Save"), BS_PUSHBUTTON | WS_TABSTOP | WS_GROUP, kIdSave);
  g.playButton = Make(L"BUTTON", T(L"&Play"), BS_DEFPUSHBUTTON | WS_TABSTOP | WS_GROUP, kIdPlay);
  g.closeButton = Make(L"BUTTON", T(L"Close"), BS_PUSHBUTTON | WS_TABSTOP | WS_GROUP, IDCANCEL);
}

void ApplyFonts() {
  EnumChildWindows(g.hwnd, [](HWND h, LPARAM) -> BOOL { SendMessageW(h, WM_SETFONT, (WPARAM)g.body, TRUE); return TRUE; }, 0);
  SendMessageW(g.titleText, WM_SETFONT, (WPARAM)g.title, TRUE);
  for (auto& t : g.groupTitle) SendMessageW(t.second, WM_SETFONT, (WPARAM)g.bold, TRUE);
}

int Measure(HWND h, HFONT font, int width) {
  wchar_t buf[2048];
  GetWindowTextW(h, buf, (int)std::size(buf));
  HDC dc = GetDC(g.hwnd);
  HGDIOBJ old = SelectObject(dc, font);
  RECT r{0, 0, width, 0};
  DrawTextW(dc, buf[0] ? buf : L" ", -1, &r, DT_CALCRECT | DT_WORDBREAK | DT_NOPREFIX | DT_EDITCONTROL);
  SelectObject(dc, old);
  ReleaseDC(g.hwnd, dc);
  return r.bottom;
}

int ButtonColumnWidth(std::initializer_list<HWND> buttons, int minimum) {
  HDC dc = GetDC(g.hwnd);
  HGDIOBJ old = SelectObject(dc, g.body);
  int width = minimum;
  for (HWND button : buttons) {
    wchar_t text[128] = {};
    GetWindowTextW(button, text, (int)std::size(text));
    RECT measured{};
    DrawTextW(dc, text, -1, &measured, DT_CALCRECT | DT_SINGLELINE);
    width = std::max<int>(width, measured.right + S(20));
  }
  SelectObject(dc, old);
  ReleaseDC(g.hwnd, dc);
  return width;
}

int LineHeight(HFONT font) {
  HDC dc = GetDC(g.hwnd);
  HGDIOBJ old = SelectObject(dc, font);
  TEXTMETRICW tm{};
  GetTextMetricsW(dc, &tm);
  SelectObject(dc, old);
  ReleaseDC(g.hwnd, dc);
  return tm.tmHeight;
}

/// The shown page's name in notes and test dumps.
const wchar_t* PageName() {
  return g.page == Page::Controls ? L"controls" : g.page == Page::Advanced ? L"advanced" : g.page == Page::Mods ? L"mods"
         : g.page == Page::Corrections ? L"corrections" : L"settings";
}

/// D-116: the list of the page shown now (its controls scroll; everything else is the header and the button row).
const std::vector<HWND>& PageList() {
  return g.page == Page::Controls ? g.controlsPage : g.page == Page::Advanced ? g.advancedPage
         : g.page == Page::Mods ? g.modsPage : g.page == Page::Corrections ? g.correctionsPage : g.settingsPage;
}

// Places every control for the current DPI and scroll position; returns the content height (pixels). D-116: the
// header and the button row are never scrolled: when the window is shorter than the content, the row sits at the
// bottom of the client area and the page scrolls between the two (g.viewTop / g.viewBottom: the visible band), inside
// the page host, which cuts off what is scrolled out of it.
int Layout() {
  const int margin = S(20), gap = S(28), width = S(kWidth);
  const int col = (width - 2 * margin - gap) / 2;
  const int line = LineHeight(g.body);
  const int rowH = std::max(line + S(6), S(24));
  RECT client;
  GetClientRect(g.hwnd, &client);
  const bool scrolling = (GetWindowLongPtrW(g.hwnd, GWL_STYLE) & WS_VSCROLL) != 0;
  // One position structure per parent (DeferWindowPos needs siblings): the window's own controls, the page host's.
  HDWP dwp = BeginDeferWindowPos(24), pdwp = BeginDeferWindowPos(160);
  auto place = [&](HWND h, int x, int y, int w, int hgt) {
    // SWP_NOCOPYBITS: a moved control repaints instead of carrying its old pixels (M31: the list's header left a copy).
    if (h) dwp = DeferWindowPos(dwp, h, nullptr, x, y, w, hgt, SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOCOPYBITS);
  };
  int hostTop = 0;  // the page host's top in the window (set once the header is placed)
  auto put = [&](HWND h, int x, int y, int w, int hgt) {  // the page: in the host, scrolled
    if (h) pdwp = DeferWindowPos(pdwp, h, nullptr, x, y - g.scrollY - hostTop, w, hgt,
                                 SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOCOPYBITS);
  };
  int y = S(16);
  int th = Measure(g.titleText, g.title, width);
  place(g.titleText, margin, y, col + gap, th);
  place(g.versionText, margin + col + gap, y + th - line - S(2), col, line);
  y += th + S(2);
  // Persistent header: locale is explicitly an interface choice, separate from game settings.
  int languageX = width - margin - S(150);
  place(g.homeText, margin, y + (rowH - line) / 2, col, line);
  place(g.languageTitle, languageX - S(148), y + (rowH - line) / 2, S(140), line);
  place(g.languageBox, languageX, y, S(150), rowH + S(80));
  y += rowH + S(1);
  int bh = Measure(g.banner, g.body, width - 2 * margin);
  place(g.banner, margin, y, width - 2 * margin, bh);
  y += bh + S(12);
  place(g.rule1, margin, y, width - 2 * margin, S(2));
  const int headBottom = y + S(6);
  const int top = y + S(14);
  hostTop = headBottom;
  int bottom = top;
  std::vector<HWND> hidden;  // controls of the shown page that stay hidden (inputs not shown, the other tab)
  if (g.page == Page::Controls) {
    const int full = width - 2 * margin;
    // D-116: two columns of groups, each group kept whole; the split that makes the taller column shortest.
    struct TRow { HWND text; HWND b[2]; };
    struct TGroup { HWND title; std::vector<TRow> rows; };
    // G6-P205 (D-432): extraH > 0 reserves a block of that height under one column (the one that keeps the table
    // shortest); its column's x and top come back in *ex / *ey.
    auto table = [&](const std::vector<TGroup>& groups, int y0, int nb, int bw, int extraH = 0, int* ex = nullptr,
                     int* ey = nullptr) -> int {
      const int colGap = S(24), colW = (full - colGap) / 2, cg = S(6), tw = colW - nb * (bw + cg);
      auto rowHeight = [&](const TRow& r) { return std::max(Measure(r.text, g.body, tw), rowH); };
      std::vector<int> hs;
      for (const auto& gr : groups) {
        int h = Measure(gr.title, g.bold, colW) + S(4);
        for (const auto& r : gr.rows) h += rowHeight(r) + S(3);
        hs.push_back(h + S(8));
      }
      size_t split = 0;
      int best = INT_MAX, extraCol = 1;
      for (size_t k = 0; k <= groups.size(); ++k) {
        int left = 0, right = 0;
        for (size_t i = 0; i < groups.size(); ++i) (i < k ? left : right) += hs[i];
        for (int c = 0; c < (extraH > 0 ? 2 : 1); ++c) {
          const int h = extraH > 0 ? std::max(left + (c == 0 ? extraH : 0), right + (c == 1 ? extraH : 0))
                                   : std::max(left, right);
          if (h < best) { best = h; split = k; extraCol = c; }
        }
      }
      int yc[2] = {y0, y0};
      for (size_t i = 0; i < groups.size(); ++i) {
        const int c = i < split ? 0 : 1, x = margin + c * (colW + colGap);
        int& cy = yc[c];
        int gh = Measure(groups[i].title, g.bold, colW);
        put(groups[i].title, x, cy, colW, gh);
        cy += gh + S(4);
        for (const auto& r : groups[i].rows) {
          int rh = rowHeight(r), t2 = Measure(r.text, g.body, tw);
          put(r.text, x, cy + std::max(0, (rh - t2) / 2), tw, t2);
          for (int b = 0; b < nb; ++b) put(r.b[b], x + tw + cg + b * (bw + cg), cy + (rh - rowH) / 2, bw, rowH);
          cy += rh + S(3);
        }
        cy += S(8);
      }
      if (extraH > 0) {
        if (ex) *ex = margin + extraCol * (colW + colGap);
        if (ey) *ey = yc[extraCol];
        yc[extraCol] += extraH;
      }
      return std::max(yc[0], yc[1]);
    };
    const int tabW = S(130), tabH = S(28);
    put(g.keyTab, margin, top, tabW, tabH);
    put(g.padTab, margin + tabW + S(6), top, tabW, tabH);
    int ly2 = top + tabH + S(12);
    const int rbw = S(200);
    if (!g.padTabShown) {
      hidden.insert(hidden.end(), g.padPage.begin(), g.padPage.end());
      // M32: layout row, then the table: action and two key buttons per row, one group title per keymap group.
      const int lw = S(70), cbw = S(240);
      int lh = Measure(g.layoutTitle, g.body, lw);
      put(g.layoutTitle, margin, ly2 + std::max(0, (rowH - lh) / 2), lw, lh);
      put(g.layoutBox, margin + lw + S(8), ly2, cbw, rowH + S(120));
      put(g.restoreKeys, margin + full - rbw, ly2 - S(1), rbw, rowH + S(2));
      ly2 += rowH + S(12);
      const int kw = S(96), colGap = S(24), colW = (full - colGap) / 2, cg = S(6), tw = colW - 2 * (kw + cg);
      int hh2 = 0;
      for (int c = 0; c < 6; ++c) hh2 = std::max(hh2, Measure(g.keyHead[c], g.bold, c % 3 ? kw : tw));
      for (int c = 0; c < 6; ++c) {
        int x = margin + (c / 3) * (colW + colGap) + (c % 3 ? tw + cg + (c % 3 - 1) * (kw + cg) : 0);
        put(g.keyHead[c], x, ly2, c % 3 ? kw : tw, hh2);
      }
      ly2 += hh2 + S(4);
      put(g.controlsRule, margin, ly2, full, S(2));
      ly2 += S(8);
      std::vector<TGroup> groups;
      for (const auto& kg : g.model.keyGroups) {
        TGroup gr{g.keyGroupTitles[kg.first], {}};
        for (auto& in : g.model.keyInputs) {
          if (in.group != kg.first) continue;
          if (in.hidden) { for (HWND h : {in.text, in.button[0], in.button[1]}) hidden.push_back(h); continue; }
          gr.rows.push_back({in.text, {in.button[0], in.button[1]}});
        }
        if (gr.rows.empty()) hidden.push_back(gr.title);
        else groups.push_back(gr);
      }
      ly2 = table(groups, ly2, 2, kw);
      int nh = Measure(g.controlsNote, g.body, full);
      put(g.controlsNote, margin, ly2, full, nh);
      ly2 += nh;
    } else {
      hidden.insert(hidden.end(), g.keyPage.begin(), g.keyPage.end());
      // D-116: the connected controller and Restore, the help, the actions' table, the note.
      int sh2 = Measure(g.padStatus, g.body, full - rbw - S(12));
      put(g.padStatus, margin, ly2 + std::max(0, (rowH - sh2) / 2), full - rbw - S(12), sh2);
      put(g.padRestore, margin + full - rbw, ly2 - S(1), rbw, rowH + S(2));
      ly2 += std::max(rowH, sh2) + S(8);
      int hh3 = Measure(g.padHint, g.body, full);
      put(g.padHint, margin, ly2, full, hh3);
      ly2 += hh3 + S(12);
      std::vector<TGroup> groups;
      for (const auto& pg : g.model.padGroups) {
        TGroup gr{g.padGroupTitles[pg.first], {}};
        for (auto& pa : g.model.padActions) if (pa.group == pg.first) gr.rows.push_back({pa.text, {pa.button, nullptr}});
        if (gr.rows.empty()) hidden.push_back(gr.title);
        else groups.push_back(gr);
      }
      // G6-P205 (D-432): "Sticks and camera" (label, bar, value "30%" per row, as the mouse sensitivity's) is a block
      // under the shorter column of the actions' table, so the tab keeps its height.
      const int tColW = (full - S(24)) / 2, tlw = S(170), tvw = S(48), tbw = tColW - tlw - S(8) - tvw - S(6);
      int tuneH = 0;
      if (g.padTuneTitle) {
        tuneH = Measure(g.padTuneTitle, g.bold, tColW) + S(4);
        for (auto& s : g.model.settings)
          if (s.Shown() == L"pad" && s.control) tuneH += std::max(rowH, Measure(s.title, g.body, tlw)) + S(4);
      }
      int tx = margin, ty = ly2;
      ly2 = table(groups, ly2, 1, S(190), tuneH, &tx, &ty);
      if (g.padTuneTitle) {
        int th = Measure(g.padTuneTitle, g.bold, tColW);
        put(g.padTuneTitle, tx, ty, tColW, th);
        ty += th + S(4);
        for (auto& s : g.model.settings) {
          if (s.Shown() != L"pad" || !s.control) continue;
          int lh = Measure(s.title, g.body, tlw);
          put(s.title, tx, ty + std::max(0, (rowH - lh) / 2), tlw, lh);
          if (s.slider) {
            put(s.control, tx + tlw + S(8), ty, tbw, rowH);
            int vh = Measure(s.valueText, g.body, tvw);
            put(s.valueText, tx + tlw + S(8) + tbw + S(6), ty + std::max(0, (rowH - vh) / 2), tvw, vh);
          } else {
            put(s.control, tx + tlw + S(8), ty, tColW - tlw - S(8), rowH + S(200));  // the height includes the list
          }
          ty += std::max(rowH, lh) + S(4);
        }
      }
    }
    bottom = ly2;
  } else if (g.page == Page::Advanced) {
    // M32: the troubleshooting settings and the folder, in one column.
    // G6-P273: where the page would scroll, the two buttons stand at the right of these lines, not in a row at the end.
    int full = width - 2 * margin, ay = top, words = g.tight ? full - S(434) : full;
    if (g.tight) {
      put(g.folderButton, margin + words + S(6), top, S(240), S(30));
      put(g.savesButton, margin + words + S(254), top, S(180), S(30));
      put(g.slowerButton, margin + words + S(6), top + S(34), S(240), S(30));
      put(g.settingsFileButton, margin + words + S(254), top + S(34), S(180), S(30));
    }
    int ah = Measure(g.advancedTitle, g.bold, words);
    put(g.advancedTitle, margin, ay, words, ah);
    ay += ah + S(4);
    int atx = Measure(g.advancedText, g.body, words);
    put(g.advancedText, margin, ay, words, atx);
    ay += atx + (g.tight ? S(6) : S(14));
    if (g.tight) ay = std::max(ay, top + S(68));  // below the buttons
    for (const auto& gr : g.model.groups) {
      if (gr.first != L"advanced") continue;
      HWND ht = g.groupTitle[gr.first];
      int gh = Measure(ht, g.bold, col);
      put(ht, margin, ay, col, gh);
      ay += gh + S(8);
      int boxBefore = -1;  // the row of a check box that still has room at its right
      for (auto& s : g.model.settings) {
        if (s.group != gr.first) continue;
        if (s.Toggle()) {
          int ch2 = std::max(Measure(s.control, g.body, col - S(22)), rowH - S(4));
          // G6-P273: where the page would scroll, the second of two check boxes in a row stands beside the first.
          const bool beside = g.tight && boxBefore >= 0;
          put(s.control, beside ? margin + col + gap : margin, beside ? boxBefore : ay, beside ? full - col - gap : col, ch2);
          const int row = beside ? boxBefore : ay;
          boxBefore = beside ? -1 : ay;
          ay = std::max(ay, row + ch2 + S(10));
          continue;
        }
        boxBefore = -1;
        int lw2 = S(150), lh2 = Measure(s.title, g.body, lw2);
        put(s.title, margin, ay + std::max(0, (rowH - lh2) / 2), lw2, lh2);
        if (s.slider) {  // D-108: label, bar, value ("30%") in one row
          int vw = S(48), bw2 = col - lw2 - S(8) - vw - S(6);
          put(s.control, margin + lw2 + S(8), ay, bw2, rowH);
          int vh = Measure(s.valueText, g.body, vw);
          put(s.valueText, margin + lw2 + S(8) + bw2 + S(6), ay + std::max(0, (rowH - vh) / 2), vw, vh);
        } else {
          put(s.control, margin + lw2 + S(8), ay, col - lw2 - S(8), rowH + S(200));
        }
        // G6-P263: where the page would scroll (1080p at 150 %), the explanation stands beside its setting, not under it.
        if (s.helpText && g.tight) {
          const int hw = full - col - gap, hh3 = Measure(s.helpText, g.body, hw), h = std::max({rowH, lh2, hh3});
          put(s.helpText, margin + col + gap, ay + std::max(0, (rowH - hh3) / 2), hw, hh3);
          ay += h + S(3);  // G6-P269: two more rows still fit
          continue;
        }
        ay += std::max(rowH, lh2) + S(4);
        if (s.helpText) { int hh3 = Measure(s.helpText, g.body, full); put(s.helpText, margin, ay, full, hh3); ay += hh3; }
        ay += S(10);
      }
    }
    if (!g.tight) {
      put(g.folderButton, margin, ay + S(6), S(240), S(30));
      put(g.savesButton, margin + S(248), ay + S(6), S(180), S(30));
      put(g.settingsFileButton, margin + S(436), ay + S(6), S(180), S(30));
      put(g.slowerButton, margin, ay + S(42), S(240), S(30));
      ay += S(72);
    }
    bottom = ay;
  } else if (g.page == Page::Mods) {
    // M33: title, text, the list with its buttons on the right, the selected mod's details, the note.
    int full = width - 2 * margin, my = top;
    int mh = Measure(g.modsTitle, g.bold, full);
    put(g.modsTitle, margin, my, full, mh);
    my += mh + S(4);
    int mt = Measure(g.modsText, g.body, full);
    put(g.modsText, margin, my, full, mt);
    my += mt + S(12);
    const int zipW = ButtonColumnWidth({g.modZip}, S(60)), folderW = ButtonColumnWidth({g.modFolder}, S(60));
    const int toggleW = ButtonColumnWidth({g.modToggle}, S(60)), listsW = ButtonColumnWidth({g.modLists}, S(60));
    const int bw2 = std::max({zipW + S(6) + folderW, toggleW + S(6) + listsW, ButtonColumnWidth({g.modWorkshop, g.levelEditor3D, g.levelEditor,
                                                                       g.modToggle, g.modUp, g.modDown, g.modRemove}, S(150))});
    const int listW = full - bw2 - S(12), listH = S(190);
    put(g.modList, margin, my, listW, listH);
    {  // M43: a list line longer than the list scrolls sideways instead of being cut off (widths at this DPI)
      int widest = 0, n = (int)SendMessageW(g.modList, LB_GETCOUNT, 0, 0);
      HDC dc = GetDC(g.hwnd);
      HGDIOBJ old = SelectObject(dc, g.body);
      for (int i = 0; i < n; ++i) {
        std::wstring item((size_t)std::max(0, (int)SendMessageW(g.modList, LB_GETTEXTLEN, i, 0)) + 1, L'\0');
        int len = (int)SendMessageW(g.modList, LB_GETTEXT, i, (LPARAM)item.data());
        SIZE sz{};
        if (len > 0 && GetTextExtentPoint32W(dc, item.c_str(), len, &sz)) widest = std::max(widest, (int)sz.cx);
      }
      SelectObject(dc, old);
      ReleaseDC(g.hwnd, dc);
      SendMessageW(g.modList, LB_SETHORIZONTALEXTENT, widest + S(8), 0);
    }
    int by = my;
    // G6-P36 (D-292): the Level editor button (G6-P31) made this column the page's tallest part; all seven buttons
    // now share one size and the details box shows five lines, so the page fits 1920 x 1032 at 144 DPI (M43, D-120).
    // G6-P262 (D-489): the two ways to install share a row, so the Mod Workshop's button makes the column no taller.
    const int zipAll = zipW + (bw2 - S(6) - zipW - folderW) / 2;
    put(g.modZip, margin + listW + S(12), by, zipAll, S(28));
    put(g.modFolder, margin + listW + S(12) + zipAll + S(6), by, bw2 - zipAll - S(6), S(28)); by += S(32);
    for (HWND b : {g.modWorkshop, g.levelEditor3D, g.levelEditor}) { put(b, margin + listW + S(12), by, bw2, S(28)); by += S(32); }
    by += S(8);
    // G6-P50 (D-304): the eighth button (G6-P39) made this column the tallest part again; Up and Down share one row
    // (half width each, same order), so the column is back to the seven rows that fit 1920 x 1032 at 144 DPI.
    const int bx = margin + listW + S(12), half = (bw2 - S(6)) / 2;
    const int toggleAll = toggleW + (bw2 - S(6) - toggleW - listsW) / 2;  // G6-P282: no row more
    put(g.modToggle, bx, by, toggleAll, S(28));
    put(g.modLists, bx + toggleAll + S(6), by, bw2 - toggleAll - S(6), S(28)); by += S(32);
    put(g.modUp, bx, by, half, S(28));
    put(g.modDown, bx + bw2 - half, by, half, S(28)); by += S(32);
    put(g.modRemove, bx, by, bw2, S(28)); by += S(32);
    my += std::max(listH, by - my) + S(10);
    const int dh = line * 5 + S(8);  // five lines; more scroll inside the box
    put(g.modDetail, margin, my, full, dh);
    my += dh + S(8);
    int nh2 = Measure(g.modsNote, g.body, full);
    put(g.modsNote, margin, my, full, nh2);
    bottom = my + nh2;
  } else if (g.page == Page::Corrections) {
    // D-161: the corrections in one column, under the line naming the profile that sets them; each help text under
    // its check box, as the Settings page showed them.
    int full = width - 2 * margin, cy = top;
    HWND ht = g.groupTitle[L"corrections"];
    int gh = Measure(ht, g.bold, full);
    put(ht, margin, cy, full, gh);
    cy += gh + S(4);
    int pl = Measure(g.correctionsProfile, g.body, full);
    put(g.correctionsProfile, margin, cy, full, pl);
    cy += pl + S(8);
    // G6-P235: with the lists for the picture the page no longer fits 1080p at 150 %. Only where it would scroll, the
    // corrections stand in two columns, in the same order: down the left one, then down the right one.
    const int fw = g.tight ? col : full, first = cy;
    auto entry = [&](auto& s, int x, int y0, bool show) -> int {
      int h = std::max(Measure(s.control, g.body, fw - S(22)), rowH - S(6));
      if (s.title) {  // a correction with several values: its name, then the list, in line with the check boxes
        const int lw = std::min(fw / 2, S(230)), lh = Measure(s.title, g.body, lw);
        h = std::max(rowH, lh);
        if (show) {
          put(s.title, x + S(22), y0 + std::max(0, (rowH - lh) / 2), lw, lh);
          put(s.control, x + S(22) + lw + S(8), y0, std::min(S(220), fw - lw - S(30)), rowH + S(200));  // with the list
        }
      } else if (show) {
        put(s.control, x, y0, fw, h);
      }
      if (s.helpText) {
        const int hh2 = Measure(s.helpText, g.body, fw - S(22));
        if (show) put(s.helpText, x + S(22), y0 + h, fw - S(22), hh2);
        h += hh2;
      }
      return h + S(g.tight ? 2 : 1);  // D-221, D-363, D-447: tighter, so eleven corrections still fit at 150 % on a 1080p screen (D-161)
    };
    int total = 0, x = margin;
    bottom = first;
    for (auto& s : g.model.settings) if (s.Shown() == L"corrections") total += entry(s, 0, 0, false);
    for (auto& s : g.model.settings) {
      if (s.Shown() != L"corrections") continue;
      const int h = entry(s, x, 0, false);
      if (g.tight && x == margin && cy - first + h / 2 > total / 2) { x += col + gap; cy = first; }
      cy += entry(s, x, cy, true);
      bottom = std::max(bottom, cy);
    }
  } else {
    // Left column: the profile (D-161: the corrections it sets are on their own page).
    int x = margin, ly = top, hh = Measure(g.groupTitle[L"profile"], g.bold, col);
    put(g.groupTitle[L"profile"], x, ly, col, hh);
    ly += hh + S(8);
    for (int i = 0; i < 3; ++i) {
      put(g.radios[i], x, ly, col, rowH - S(4));
      ly += rowH - S(4);
      int dh = Measure(g.radioText[i], g.body, col - S(22));
      put(g.radioText[i], x + S(22), ly, col - S(22), dh);
      ly += dh + S(3);  // D-151, D-156: tighter, so the five corrections fit at 150 % on a 1080p screen
    }
    int ph = Measure(g.profileHint, g.body, col);
    put(g.profileHint, x, ly, col, ph);
    ly += ph;
    for (auto& setting : g.model.settings) if (setting.Prompts()) {
      ly += S(8);  // G6-P199 (D-421): tighter (was 18), so the left column's frame rate limit still fits 150 % on a 1080p screen
      int h = Measure(setting.title, g.bold, col);
      put(setting.title, x, ly, col, h); ly += h + S(8);
      h = Measure(setting.helpText, g.body, col);
      put(setting.helpText, x, ly, col, h); ly += h + S(6);
      for (HWND h : promptRadios) { put(h, x, ly, col, rowH); ly += rowH; }
    }
    for (int pass = 0; pass < 4; ++pass)  // the score HUD key, a drop-down, the value, its check box (as they were made)
    for (auto& s : g.model.settings)
      if (s.Shown() == L"left_column" && s.control && s.LeftPlace() == pass) {
      if (s.valueSlider) {  // G6-P199 (D-421): label, bar, entry box, unit in one row, as the mouse sensitivity's
        ly += S(6);
        int lw = S(150), lh = Measure(s.title, g.body, lw);
        int ew = S(64), uw = S(30), bw = col - lw - S(8) - S(6) - ew - S(4) - uw;
        put(s.title, x, ly + std::max(0, (rowH - lh) / 2), lw, lh);
        put(s.control, x + lw + S(8), ly, bw, rowH);
        put(s.entry, x + lw + S(8) + bw + S(6), ly + S(1), ew, rowH - S(2));
        int uh = Measure(s.valueText, g.body, uw);
        put(s.valueText, x + lw + S(8) + bw + S(6) + ew + S(4), ly + std::max(0, (rowH - uh) / 2), uw, uh);
        ly += std::max(rowH, lh);
        continue;
      }
      if (s.title) {  // G6-P199 (D-421): a drop-down, as in the right column (its help is the hover help)
        ly += S(4);
        int lw = S(150), lh = Measure(s.title, g.body, lw);
        put(s.title, x, ly + std::max(0, (rowH - lh) / 2), lw, lh);
        put(s.control, x + lw + S(8), ly, col - lw - S(8), rowH + S(200));  // the height includes the list
        ly += std::max(rowH, lh);
        continue;
      }
      ly += pass == 3 ? S(2) : S(12);  // G6-P49 (D-303); G6-P199: the value's check box sits close under it
      int ch = std::max(Measure(s.control, g.body, col - S(22)), rowH - S(8));
      put(s.control, x, ly, col, ch);
      ly += ch;
      if (s.helpText) {
        int hh2 = Measure(s.helpText, g.body, col - S(22));
        put(s.helpText, x + S(22), ly, col - S(22), hh2);
        ly += hh2;
      }
    }
    // The other groups fill the right column.
    int rx = margin + col + gap, ry = top;
    for (const auto& gr : g.model.groups) {
      if (gr.first == L"advanced" || gr.first == L"corrections") continue;  // M32, D-161: on their own pages
      if (!g.groupTitle.count(gr.first)) continue;  // D-220: no row of its own on this page (see the controls)
      bool left = gr.first == L"corrections";
      int& cy = left ? ly : ry;
      int cx = left ? x : rx;
      if (left) cy += S(4);
      else if (cy != top) cy += S(g.tight ? 6 : 12);
      HWND ht = g.groupTitle[gr.first];
      int gh = Measure(ht, g.bold, col);
      put(ht, cx, cy, col, gh);
      cy += gh + S(g.tight ? 5 : 8);
      for (auto& s : g.model.settings) {
        if (s.Shown() != gr.first || s.Prompts()) continue;
        if (s.Toggle()) {
          // D-156: a check box row is at least rowH - 8 (still taller than its text) and rows are 4 apart, so the five
          // corrections fit at 150 % on a 1080p screen with room to spare.
          int ch = std::max(Measure(s.control, g.body, col - S(22)), rowH - S(8));
          put(s.control, cx, cy, col, ch);
          cy += ch;
          if (s.helpText) {
            int hh2 = Measure(s.helpText, g.body, col - S(22));
            put(s.helpText, cx + S(22), cy, col - S(22), hh2);
            cy += hh2;
          }
          cy += S(4);
        } else {
          int lw = S(150);
          int lh = Measure(s.title, g.body, lw);
          put(s.title, cx, cy + std::max(0, (rowH - lh) / 2), lw, lh);
          if (s.slider) {  // D-138: label, bar, value ("50%") in one row, as on the Advanced page
            int vw = S(48), bw2 = col - lw - S(8) - vw - S(6);
            put(s.control, cx + lw + S(8), cy, bw2, rowH);
            int vh = Measure(s.valueText, g.body, vw);
            put(s.valueText, cx + lw + S(8) + bw2 + S(6), cy + std::max(0, (rowH - vh) / 2), vw, vh);
          } else {
            put(s.control, cx + lw + S(8), cy, col - lw - S(8), rowH + S(200));  // the height includes the list
          }
          cy += std::max(rowH, lh) + S(g.tight ? 1 : 2);
          if (s.helpText) {
            int hh2 = Measure(s.helpText, g.body, col);
            put(s.helpText, cx, cy, col, hh2);
            cy += hh2 + S(g.tight ? 2 : 5);
          } else {
            cy += S(g.tight ? 0 : 2);
          }
        }
      }
    }
    g.settingsLeft = ly; g.settingsRight = ry;
    bottom = std::max(ly, ry);
  }
  // The button row: under the page, or (D-116) at the bottom of a window shorter than the content.
  const int sh = std::max(Measure(g.status, g.body, width - 2 * margin), line);
  const int bw = S(100), bhgt = S(30), bgap = S(8);
  // D-161: five page buttons of one width, wide enough for the longest caption; when they do not fit beside the
  // action buttons, they take a line of their own above them.
  const std::initializer_list<HWND> pageButtons = {g.settingsButton, g.correctionsButton, g.controlsButton,
                                                   g.advancedButton, g.modsButton};
  const int pbw = ButtonColumnWidth(pageButtons, S(84));
  const int barW = 5 * pbw + 4 * bgap, actionsX = width - margin - 3 * bw - 2 * bgap;
  const bool barLine = margin + barW + S(16) > actionsX;
  const int footH = S(8) + S(12) + sh + S(10) + (barLine ? bhgt + bgap : 0) + bhgt + S(16);
  const int content = bottom + footH;
  y = scrolling ? std::max<int>(client.bottom - footH, headBottom) + S(8) : bottom + S(8);
  const int footTop = y - S(8);
  // D-161: exactly the two pixel rows the etched line paints; a third row (S(2) above 96 DPI) is never painted and kept
  // the previous page's text when a shorter page (Corrections) put the rule over it.
  place(g.rule2, margin, y, width - 2 * margin, 2);
  y += S(12);
  place(g.status, margin, y, width - 2 * margin, sh);
  y += sh + S(10);
  int pageX = margin;
  for (HWND button : pageButtons) {
    place(button, pageX, y, pbw, bhgt);
    pageX += pbw + bgap;
  }
  if (barLine) y += bhgt + bgap;
  place(g.closeButton, width - margin - bw, y, bw, bhgt);
  place(g.playButton, width - margin - 2 * bw - bgap, y, bw, bhgt);
  place(g.saveButton, width - margin - 3 * bw - 2 * bgap, y, bw, bhgt);
  place(g.host, 0, headBottom, width, footTop - headBottom);
  EndDeferWindowPos(pdwp);
  EndDeferWindowPos(dwp);
  g.viewTop = headBottom;
  g.viewBottom = footTop;
  auto show = [&](const std::vector<HWND>& list, bool on) {
    for (HWND h : list)
      ShowWindow(h, on && std::find(hidden.begin(), hidden.end(), h) == hidden.end() ? SW_SHOWNA : SW_HIDE);
  };
  show(g.settingsPage, g.page == Page::Settings);
  show(g.controlsPage, g.page == Page::Controls);
  show(g.advancedPage, g.page == Page::Advanced);
  show(g.modsPage, g.page == Page::Mods);
  show(g.correctionsPage, g.page == Page::Corrections);
  SendMessageW(g.settingsButton, BM_SETCHECK, g.page == Page::Settings ? BST_CHECKED : BST_UNCHECKED, 0);
  SendMessageW(g.controlsButton, BM_SETCHECK, g.page == Page::Controls ? BST_CHECKED : BST_UNCHECKED, 0);
  SendMessageW(g.advancedButton, BM_SETCHECK, g.page == Page::Advanced ? BST_CHECKED : BST_UNCHECKED, 0);
  SendMessageW(g.modsButton, BM_SETCHECK, g.page == Page::Mods ? BST_CHECKED : BST_UNCHECKED, 0);
  SendMessageW(g.correctionsButton, BM_SETCHECK, g.page == Page::Corrections ? BST_CHECKED : BST_UNCHECKED, 0);
  SendMessageW(g.keyTab, BM_SETCHECK, g.padTabShown ? BST_UNCHECKED : BST_CHECKED, 0);
  SendMessageW(g.padTab, BM_SETCHECK, g.padTabShown ? BST_CHECKED : BST_UNCHECKED, 0);
  return content;
}

void SetScroll(int y);

// D-116: a control that takes the focus (Tab, an accelerator) while it is outside the visible band is scrolled into it.
void EnsureVisible(HWND h) {
  if (!h || !(GetWindowLongPtrW(g.hwnd, GWL_STYLE) & WS_VSCROLL)) return;
  while (h && GetParent(h) != g.host) h = GetParent(h);  // a combo box's edit part: the box
  const auto& list = PageList();
  if (std::find(list.begin(), list.end(), h) == list.end()) return;
  RECT r;
  GetWindowRect(h, &r);
  MapWindowPoints(nullptr, g.hwnd, (POINT*)&r, 2);
  if (r.top < g.viewTop + S(4)) SetScroll(g.scrollY - (g.viewTop + S(4) - r.top));
  else if (r.bottom > g.viewBottom - S(4)) SetScroll(g.scrollY + (r.bottom - (g.viewBottom - S(4))));
}

void SetText(HWND h, const std::wstring& s) { SetWindowTextW(h, T(s).c_str()); }

// The work area the window must stay inside: the monitor's (taskbar excluded), or the UI test's smaller screen.
RECT WorkArea() {
  if (!IsRectEmpty(&g.forcedWork)) return g.forcedWork;
  MONITORINFO mi{sizeof mi};
  GetMonitorInfoW(MonitorFromWindow(g.hwnd, MONITOR_DEFAULTTONEAREST), &mi);
  return mi.rcWork;
}

void CentreAnchor() {
  RECT wa = WorkArea();
  g.anchor = {(wa.left + wa.right) / 2, (wa.top + wa.bottom) / 2};
}

/// Sizes the window to the shown page. M43 (D-080): `recentre` (a page change, a DPI change, the first show) puts the
// window's centre on g.anchor, so pages of different heights share one centre and switching back returns the window
// to where it was; any other call (a status line, a key capture, a mod list update) keeps the top-left corner. Either
// way the window stays inside the work area; a page taller than the work area scrolls. D-116: a height the person gave
// the window (g.userHeight) is kept as the most it may take; only the page scrolls (Layout keeps the button row in view).
void Fit(bool recentre = false) {
  g.fitting = true;
  g.tight = false;
  g.contentHeight = Layout();
  RECT want{0, 0, S(kWidth), g.contentHeight};
  DWORD style = (DWORD)GetWindowLongPtrW(g.hwnd, GWL_STYLE) & ~WS_VSCROLL;
  using Fn = BOOL(WINAPI*)(LPRECT, DWORD, BOOL, DWORD, UINT);
  auto adjust = (Fn)GetProcAddress(GetModuleHandleW(L"user32.dll"), "AdjustWindowRectExForDpi");
  RECT frame = want;
  if (adjust) adjust(&frame, style, FALSE, 0, g.dpi); else AdjustWindowRectEx(&frame, style, FALSE, 0);
  RECT wa = WorkArea();
  int maxH = wa.bottom - wa.top;
  if (g.userHeight > 0) maxH = std::min(maxH, g.userHeight);
  int w = frame.right - frame.left, h = frame.bottom - frame.top;
  if ((h > wa.bottom - wa.top || g.contentHeight > S(670)) && (g.page == Page::Settings || g.page == Page::Corrections || g.page == Page::Advanced)) {
    g.tight = true;
    const int content = Layout();
    h += content - g.contentHeight;
    g.contentHeight = content;
  }
  g.naturalHeight = h;
  // A UI test takes the same path (M43 follow-up, D-082): the M33 exception that kept the whole page in test mode
  // left a page taller than a real 1032 px work area outside it; the dump checks the layout against the whole page.
  bool scroll = h > maxH;
  if (scroll) { w += GetSystemMetrics(SM_CXVSCROLL); h = maxH; }
  SetWindowLongPtrW(g.hwnd, GWL_STYLE, style | (scroll ? WS_VSCROLL : 0));
  RECT cur;
  GetWindowRect(g.hwnd, &cur);
  int x = recentre ? g.anchor.x - w / 2 : cur.left, y = recentre ? g.anchor.y - h / 2 : cur.top;
  x = std::max<int>(wa.left, std::min<int>(x, wa.right - w));  // left / top win when the window is wider / taller
  int y0 = std::max<int>(wa.top, std::min<int>(y, wa.bottom - h));
  // SWP_NOCOPYBITS: a recentred window repaints instead of carrying its old client pixels to the new place.
  SetWindowPos(g.hwnd, nullptr, x, y0, w, h, SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED | SWP_NOCOPYBITS);
  GetWindowRect(g.hwnd, &g.placed);
  RECT client;
  GetClientRect(g.hwnd, &client);
  g.scrollY = scroll ? std::max(0, std::min(g.scrollY, g.contentHeight - (int)client.bottom)) : 0;
  if (scroll) {
    SCROLLINFO si{sizeof si, SIF_RANGE | SIF_PAGE | SIF_POS, 0, g.contentHeight - 1, (UINT)client.bottom, g.scrollY};
    SetScrollInfo(g.hwnd, SB_VERT, &si, TRUE);
  }
  Layout();  // again: the button row's place depends on the client height just set
  PlaceForcedTips();
  g.fitting = false;
}

// D-116: scrolls the page to `y` (clamped); the header and the button row stay.
void SetScroll(int y) {
  RECT client;
  GetClientRect(g.hwnd, &client);
  y = std::max(0, std::min(y, std::max(0, g.contentHeight - (int)client.bottom)));
  if (y == g.scrollY || !(GetWindowLongPtrW(g.hwnd, GWL_STYLE) & WS_VSCROLL)) return;
  g.scrollY = y;
  SetScrollPos(g.hwnd, SB_VERT, y, TRUE);
  Layout();
  PlaceForcedTips();
  InvalidateRect(g.hwnd, nullptr, TRUE);
}

// G6-P199 (D-424): whether a FORCED row applies to the choices now (the same rule as r3hd_settings.forced).
bool Forced(const Setting& s) {
  if (s.forcedValue.empty() || g.chosen[s.forcedWhenKey] != s.forcedWhenValue) return false;
  for (const auto& o : g.model.settings) {
    if (o.key != s.forcedWithinKey) continue;
    size_t from = o.values.size(), to = o.values.size(), at = o.values.size();
    for (size_t j = 0; j < o.values.size(); ++j) {
      if (o.values[j].value == s.forcedFrom) from = j;
      if (o.values[j].value == s.forcedTo) to = j;
      if (o.values[j].value == g.chosen[o.key]) at = j;
    }
    return from <= at && at <= to && to < o.values.size();
  }
  return false;
}

// G6-P199 (D-424): a disabled check box gets no mouse messages (its parent does), so the forced note is a second
// tool on the parent over the check box's rectangle; it shows only while the box is disabled.
void PlaceForcedTips() {
  if (!g.tooltip) return;
  for (auto& s : g.model.settings) {
    if (s.forcedValue.empty() || !s.control) continue;
    HWND parent = GetParent(s.control);
    RECT r{};
    if (IsWindowVisible(s.control)) {
      GetWindowRect(s.control, &r);
      MapWindowPoints(nullptr, parent, (POINT*)&r, 2);
    }
    TTTOOLINFOW ti{sizeof ti};
    ti.hwnd = parent;
    ti.uId = (UINT_PTR)s.control ^ 0x5A5A;  // distinct from the check box's own TTF_IDISHWND tool
    ti.rect = r;
    SendMessageW(g.tooltip, TTM_NEWTOOLRECTW, 0, (LPARAM)&ti);
  }
}

// G6-P199 (D-421): the values a drop-down offers now (all of them, or a NARROW row's range while its other setting
// has its value). Refills the drop-down only when that changes.
void FillList(Setting& s) {
  std::vector<size_t> want;
  const bool narrowed = !s.narrowKey.empty() && g.chosen[s.narrowKey] == s.narrowValue;
  for (size_t j = narrowed ? s.narrowFrom : 0; j <= (narrowed ? s.narrowTo : s.values.size() - 1) && j < s.values.size(); ++j)
    want.push_back(j);
  if (want == s.listed) return;
  if (s.valueSlider) {
    SendMessageW(s.control, TBM_SETRANGE, TRUE, MAKELPARAM(0, (int)want.size() - 1));
  } else {
    SendMessageW(s.control, CB_RESETCONTENT, 0, 0);
    for (size_t j : want) SendMessageW(s.control, CB_ADDSTRING, 0, (LPARAM)T(s.values[j].label).c_str());
  }
  s.listed = want;
}

// Shows g.chosen in the controls; corrections are editable only in Custom.
void Show() {
  for (int i = 0; i < 3; ++i) SendMessageW(g.radios[i], BM_SETCHECK, i == g.profile ? BST_CHECKED : BST_UNCHECKED, 0);
  for (auto& s : g.model.settings) {
    const std::wstring& v = g.chosen[s.key];
    if (s.Prompts()) {
      for (size_t i = 0; i < promptRadios.size(); ++i) {
        SendMessageW(promptRadios[i], BM_SETCHECK, v == s.values[i].value ? BST_CHECKED : BST_UNCHECKED, 0);
        EnableWindow(promptRadios[i], TRUE);
      }
    } else if (s.slider) {
      bool applies = s.requiresKey.empty() || g.chosen[s.requiresKey] == s.requiresValue;
      EnableWindow(s.control, (s.scope == L"preference" || g.profile == 2) && applies);
      EnableWindow(s.valueText, IsWindowEnabled(s.control));
      int idx = 0;
      for (size_t j = 0; j < s.values.size(); ++j) if (s.values[j].value == v) idx = (int)j;
      if ((int)SendMessageW(s.control, TBM_GETPOS, 0, 0) != idx) SendMessageW(s.control, TBM_SETPOS, TRUE, idx);
      SetWindowTextW(s.valueText, F(L"{n}%", {{L"n", v}}).c_str());
    } else if (s.valueSlider) {  // G6-P199 (D-421)
      bool applies = s.requiresKey.empty() || g.chosen[s.requiresKey] == s.requiresValue;
      BOOL on = (s.scope == L"preference" || g.profile == 2) && applies;
      for (HWND h : {s.control, s.entry, s.valueText}) EnableWindow(h, on);
      FillList(s);
      size_t k = ShownPosition(s);
      if ((size_t)SendMessageW(s.control, TBM_GETPOS, 0, 0) != k) SendMessageW(s.control, TBM_SETPOS, TRUE, (LPARAM)k);
      std::wstring text = EntryText(s, s.listed[k]), unit = UnitText(s, s.listed[k]);
      wchar_t now[64] = {};
      GetWindowTextW(s.entry, now, 64);
      // Not while the person is typing in the box (an edit not yet chosen).
      if (text != now && !(GetFocus() == s.entry && SendMessageW(s.entry, EM_GETMODIFY, 0, 0)))
        SetWindowTextW(s.entry, text.c_str());
      GetWindowTextW(s.valueText, now, 64);
      if (unit != now) SetWindowTextW(s.valueText, unit.c_str());
    } else if (s.Toggle()) {
      const bool forced = Forced(s);  // G6-P199 (D-424): shown as the forced value, disabled; g.chosen is kept
      s.wasForced = forced;
      const std::wstring& shown = forced ? s.forcedValue : v;
      SendMessageW(s.control, BM_SETCHECK, shown == s.values[1].value ? BST_CHECKED : BST_UNCHECKED, 0);
      EnableWindow(s.control, !forced && (g.profile == 2 || s.scope == L"preference"));  // D-090: a preference in any profile
    } else {
      // A preset setting changes only in Custom; M31: a setting that requires another one's value (the window size
      // needs the window mode) is shown disabled otherwise and keeps its value.
      bool applies = s.requiresKey.empty() || g.chosen[s.requiresKey] == s.requiresValue;
      EnableWindow(s.control, (s.scope == L"preference" || g.profile == 2) && applies);
      FillList(s);  // G6-P199 (D-421): the offered values follow a NARROW row
      int idx = 0;
      for (size_t j = 0; j < s.listed.size(); ++j) if (s.values[s.listed[j]].value == v) idx = (int)j;
      SendMessageW(s.control, CB_SETCURSEL, idx, 0);
    }
  }
  EnableWindow(g.saveButton, g.dirty && g.model.install == L"ok");
  // D-161: the Corrections page names the profile that sets its check boxes (they change only in Custom).
  std::wstring profileLine = g.profile == 2
      ? F(L"Active profile: Custom, starting from {base}. Your choices here are saved as Custom.",
          {{L"base", g.customBase == L"hdplus" ? L"HD+" : L"Vanilla"}})
      : F(L"Active profile: {profile}. Its corrections are shown here; to change them, choose Custom on the Settings page.",
          {{L"profile", g.profile == 1 ? L"HD+" : L"Vanilla"}});
  wchar_t shown[512] = {};
  if (g.correctionsProfile) GetWindowTextW(g.correctionsProfile, shown, 512);
  if (g.correctionsProfile && profileLine != shown) {
    SetWindowTextW(g.correctionsProfile, profileLine.c_str());
    if (g.page == Page::Corrections && IsWindowVisible(g.hwnd)) Fit();  // a line of another length
  }
}

void SetStatus(const std::wstring& s, bool error = false) {
  g.statusError = error;
  SetText(g.status, s);
  Note(L"status: " + s);
  Fit();
  InvalidateRect(g.status, nullptr, TRUE);
}

// ------------------------------------------------------------------------------------------------- keyboard --
// M32 (D-069). Everything here works on the model's rows: which keys exist (with their scan codes), which are
// reserved and why, which inputs need a key, and every layout's keys. The engine validates again when saving.

const KeyName* FindKeyName(const std::wstring& name) {
  for (const auto& k : g.model.keyNames) if (k.name == name) return &k;
  return nullptr;
}

// The key a WM_KEYDOWN means, by its physical position (the runtime reads scan codes too, so a key keeps its place on
// every keyboard layout). Empty when the game cannot read it.
const KeyName* KeyFromMessage(WPARAM vk, LPARAM lp) {
  if (vk == VK_PAUSE) return nullptr;  // Pause shares scan code 45 with Num Lock and is not in the keymap
  UINT scan = (UINT)(lp >> 16) & 0xFF;
  bool ext = ((lp >> 24) & 1) != 0;
  if (scan == 0) {  // a synthesized key without a scan code
    UINT sc = MapVirtualKeyW((UINT)vk, MAPVK_VK_TO_VSC_EX);
    scan = sc & 0xFF;
    ext = (sc & 0xFF00) == 0xE000;
  }
  wchar_t code[8];
  swprintf(code, 8, ext ? L"E0%02X" : L"%02X", scan);
  for (const auto& k : g.model.keyNames)
    for (const auto& s : k.scans) if (_wcsicmp(s.c_str(), code) == 0) return &k;
  return nullptr;
}

// What the key is called on this keyboard (Windows' own name for that position), else the model's label.
std::wstring KeyLabel(const std::wstring& name) {
  if (name.empty()) return L"-";
  const KeyName* k = FindKeyName(name);
  if (!k) return name;
  if (!k->scans.empty()) {
    const std::wstring& s = k->scans.front();
    bool ext = s.size() == 4;
    UINT scan = (UINT)wcstoul(s.substr(ext ? 2 : 0).c_str(), nullptr, 16);
    wchar_t buf[64] = {};
    LONG lp = (LONG)((scan << 16) | (ext ? (1u << 24) : 0));
    // Letters, digits and punctuation take the keyboard layout's name; the others keep the model's short label.
    if (k->name.size() == 1 || k->label.size() == 1) {
      if (GetKeyNameTextW(lp, buf, (int)std::size(buf)) > 0) return buf;
    }
  }
  return T(k->label);
}

std::wstring InputName(const KeyInput& in) {
  std::wstring a = T(in.action);
  size_t cut = a.find_first_of(L";.");
  if (cut != std::wstring::npos) a = a.substr(0, cut);
  return a + L" (" + T(in.pad) + L")";
}

const KeyLayout* LayoutByKey(const std::wstring& key) {
  for (const auto& l : g.model.layouts) if (l.key == key) return &l;
  return nullptr;
}

// Empties last, so the first button always holds a key when the input has one.
void Compact(Slots& s) { if (s[0].empty() && !s[1].empty()) { s[0] = s[1]; s[1].clear(); } }

void ShowKeys() {
  for (size_t i = 0; i < g.model.keyInputs.size(); ++i) {
    KeyInput& in = g.model.keyInputs[i];
    for (int s = 0; s < 2; ++s) {
      std::wstring t = (int)i == g.captureInput && s == g.captureSlot ? T(L"Press a key or mouse button...") : KeyLabel(g.keys[in.id][s]);
      SetText(in.button[s], t);
    }
  }
  for (size_t i = 0; i < g.model.layouts.size(); ++i)
    if (g.model.layouts[i].key == g.keyLayout) {
      SendMessageW(g.layoutBox, CB_SETCURSEL, i, 0);
    }
}

/// ----------------------------------------------------------------------------------------------- controller --
// D-115 / D-116. The page shows, for every listed action, the physical input it uses now; a capture assigns the next
// new press. Every rule (which inputs exist, their kinds and names, the listed actions) comes from the model's PAD*
// rows; the engine validates the map again when saving.

const PadInput* FindPadInput(const std::wstring& id) {
  for (const auto& b : g.model.padButtons) if (b.id == id) return &b;
  return nullptr;
}

std::wstring PadLabel(const std::wstring& id) {
  const PadInput* b = FindPadInput(id);
  return b ? T(b->label) : id;
}

std::wstring PadKind(const std::wstring& id) {
  const PadInput* b = FindPadInput(id);
  return b ? b->kind : L"";
}

// The listed action that uses this guest input, else "".
std::wstring PadActionName(const std::wstring& input) {
  for (const auto& pa : g.model.padActions) if (pa.id == input) return T(pa.name);
  return L"";
}

void ShowPad() {
  for (size_t i = 0; i < g.model.padActions.size(); ++i) {
    PadAction& pa = g.model.padActions[i];
    std::wstring caption = PadLabel(g.pad[pa.id]);
    if ((int)i == g.padCapture) {
      const std::wstring kind = PadKind(pa.id);
      caption = kind == L"trigger" ? T(L"Pull a trigger...") : kind == L"stick" ? T(L"Move a stick...") : T(L"Press a button...");
    }
    SetWindowTextW(pa.button, caption.c_str());
  }
}

bool PadIsOriginal() {
  for (const auto& b : g.model.padButtons) if (g.pad[b.id] != b.id) return false;
  return true;
}

// G6-P205 (D-432): the Controller tab's sticks and camera are at their defaults (Restore puts them back too).
bool PadTuneIsDefault() {
  for (const auto& s : g.model.settings) if (s.Shown() == L"pad" && g.chosen[s.key] != s.vanilla) return false;
  return true;
}

void PadChanged(const std::wstring& message) {
  g.dirty = true;
  EnableWindow(g.saveButton, g.model.install == L"ok");
  ShowPad();
  SetStatus(message + T(L" Unsaved changes."));
}

// Gives an action a physical input of its kind. The input that had it gets this action's old one (a swap), so every
// game input keeps exactly one, whether the page lists it or not; the status line names what moved.
void AssignPad(int action, const std::wstring& physical) {
  if (action < 0 || action >= (int)g.model.padActions.size() || !FindPadInput(physical)) return;
  const std::wstring& input = g.model.padActions[action].id;
  const std::wstring name = T(g.model.padActions[action].name);
  if (PadKind(physical) != PadKind(input)) return;  // the capture never offers another kind
  std::wstring old = g.pad[input];
  if (old == physical) { SetStatus(F(L"{key} is already assigned to {action}.", {{L"key", PadLabel(physical)}, {L"action", name}})); return; }
  std::wstring other;
  for (auto& o : g.pad)
    if (o.first != input && o.second == physical) { o.second = old; other = o.first; }
  g.pad[input] = physical;
  std::wstring otherName = PadActionName(other);
  if (!otherName.empty())
    PadChanged(F(L"{key} assigned to {action}. {other} moved to {old}.",
                 {{L"key", PadLabel(physical)}, {L"action", name}, {L"other", otherName}, {L"old", PadLabel(old)}}));
  else
    PadChanged(F(L"{key} assigned to {action}. {old} now does what {key} did.",
                 {{L"key", PadLabel(physical)}, {L"action", name}, {L"old", PadLabel(old)}}));
}

// --- reading a controller (only during a capture, only with the window in front; never written to) ---

using XInputGetStateFn = DWORD(WINAPI*)(DWORD, XINPUT_STATE*);
XInputGetStateFn XInputState() {
  static XInputGetStateFn fn = [] {
    HMODULE m = LoadLibraryExW(L"xinput1_4.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!m) m = LoadLibraryExW(L"xinput9_1_0.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
    return m ? (XInputGetStateFn)GetProcAddress(m, "XInputGetState") : nullptr;
  }();
  return fn;
}

// Sony controllers by USB product id (vendor 054C): DualSense, DualSense Edge, DualShock 4 (two models, the dongle).
enum class Sony { None, DualSense, DualShock4 };
Sony SonyModel(DWORD vendor, DWORD product) {
  if (vendor != 0x054C) return Sony::None;
  if (product == 0x0CE6 || product == 0x0DF2) return Sony::DualSense;
  if (product == 0x05C4 || product == 0x09CC || product == 0x0BA0) return Sony::DualShock4;
  return Sony::None;
}

// One HID input report of a DualSense / DualShock 4 (report id first) in the Xbox pad's terms, by position as SDL names
// them (Cross = A, Circle = B, Square = X, Triangle = Y, Create / Share = Back, Options = Start). False: not a report
// with the controls (a short or other report).
bool ParseSony(Sony model, const uint8_t* r, size_t n, PadSample& s) {
  size_t st, face, l2, r2;  // offsets: the four stick bytes, the three button bytes, the two trigger bytes
  if (n < 10) return false;
  // SDL at the pinned SDK: ID 01 + 10 OR 78 bytes is DualSense BT simple
  // (Windows pads the simple report). ID 01 + 64 is USB full. Length is part
  // of the format: n>=32 misread simple L2/R2 as face/shoulder button bits.
  if (model == Sony::DualSense && r[0] == 0x01 && (n == 10 || n == 78)) st = 1, face = 5, l2 = 8, r2 = 9;
  else if (model == Sony::DualSense && r[0] == 0x01 && n == 64) st = 1, l2 = 5, r2 = 6, face = 8;
  else if (model == Sony::DualSense && r[0] == 0x31 && n == 78) st = 2, l2 = 6, r2 = 7, face = 9;
  else if (model == Sony::DualShock4 && r[0] == 0x01 && (n == 10 || n == 64 || n == 78)) st = 1, face = 5, l2 = 8, r2 = 9;
  else if (model == Sony::DualShock4 && r[0] == 0x11 && n == 78) st = 3, face = 7, l2 = 10, r2 = 11;
  else return false;
  auto axis = [&](size_t i) { return ((int)r[i] - 128) * 256; };
  s = PadSample{};
  s.lx = axis(st), s.ly = -axis(st + 1), s.rx = axis(st + 2), s.ry = -axis(st + 3);
  s.lt = r[l2], s.rt = r[r2];
  const uint8_t b0 = r[face], b1 = r[face + 1], b2 = r[face + 2];
  static const uint16_t hat[8] = {0x0001, 0x0009, 0x0008, 0x000A, 0x0002, 0x0006, 0x0004, 0x0005};  // N NE E SE S SW W NW
  if ((b0 & 0x0F) < 8) s.buttons |= hat[b0 & 0x0F];
  if (b0 & 0x10) s.buttons |= 0x4000;  // Square -> X
  if (b0 & 0x20) s.buttons |= 0x1000;  // Cross -> A
  if (b0 & 0x40) s.buttons |= 0x2000;  // Circle -> B
  if (b0 & 0x80) s.buttons |= 0x8000;  // Triangle -> Y
  if (b1 & 0x01) s.buttons |= 0x0100;  // L1
  if (b1 & 0x02) s.buttons |= 0x0200;  // R1
  if (b1 & 0x10) s.buttons |= 0x0020;  // Create / Share -> Back
  if (b1 & 0x20) s.buttons |= 0x0010;  // Options -> Start
  if (b1 & 0x40) s.buttons |= 0x0040;  // L3
  if (b1 & 0x80) s.buttons |= 0x0080;  // R3
  s.guide = (b2 & 0x01) != 0;
  s.touchpad = (b2 & 0x02) != 0;
  return true;
}

// The controllers connected now, for the status line: XInput slots answered and Sony HID gamepads listed by Raw Input
// (a list of devices, nothing read). In a UI test, the test's own list; no device is ever looked at there.
std::wstring ConnectedPads() {
  if (g.testMode) return g.simPads;
  int xbox = 0, ds = 0, ds4 = 0;
  if (auto get = XInputState()) {
    for (DWORD i = 0; i < 4; ++i) { XINPUT_STATE x{}; if (get(i, &x) == ERROR_SUCCESS) ++xbox; }
  }
  UINT count = 0;
  GetRawInputDeviceList(nullptr, &count, sizeof(RAWINPUTDEVICELIST));
  std::vector<RAWINPUTDEVICELIST> list(count);
  if (count && GetRawInputDeviceList(list.data(), &count, sizeof(RAWINPUTDEVICELIST)) != (UINT)-1) {
    for (UINT i = 0; i < count; ++i) {
      if (list[i].dwType != RIM_TYPEHID) continue;
      RID_DEVICE_INFO info{sizeof info};
      UINT size = sizeof info;
      if (GetRawInputDeviceInfoW(list[i].hDevice, RIDI_DEVICEINFO, &info, &size) == (UINT)-1) continue;
      if (info.hid.usUsagePage != 1 || (info.hid.usUsage != 5 && info.hid.usUsage != 4)) continue;
      Sony m = SonyModel(info.hid.dwVendorId, info.hid.dwProductId);
      ds += m == Sony::DualSense, ds4 += m == Sony::DualShock4;
    }
  }
  std::vector<std::wstring> parts;
  if (xbox) parts.push_back(T(L"Xbox-compatible controller"));
  if (ds) parts.push_back(L"DualSense");
  if (ds4) parts.push_back(L"DualShock 4");
  std::wstring out;
  for (const auto& p : parts) out += (out.empty() ? L"" : L", ") + p;
  return out;
}

void UpdatePadStatus() {
  g.padConnected = ConnectedPads();
  std::wstring text = g.padConnected.empty()
      ? T(L"No controller found. Connect one to change its buttons.")
      : F(L"Connected: {pads}", {{L"pads", g.padConnected}});
  wchar_t now[512] = {};
  GetWindowTextW(g.padStatus, now, 512);
  if (text != now) SetWindowTextW(g.padStatus, text.c_str());
}

ULONGLONG Clock() { return g.testMode ? g.testClock : GetTickCount64(); }
const ULONGLONG kPadCaptureMs = 10000;

void RegisterRaw(bool on) {
  if (g.testMode || on == g.rawRegistered) return;
  // Gamepads and joysticks of the generic desktop page, delivered to this window only while it is in front (no
  // RIDEV_INPUTSINK): nothing is read for other applications or in the background.
  RAWINPUTDEVICE d[2] = {{1, 5, on ? 0u : (DWORD)RIDEV_REMOVE, on ? g.hwnd : nullptr},
                         {1, 4, on ? 0u : (DWORD)RIDEV_REMOVE, on ? g.hwnd : nullptr}};
  RegisterRawInputDevices(d, 2, sizeof d[0]);
  g.rawRegistered = on;
}

void PadTimers() {
  // The status line is read again once a second while the Controller tab is in front; a capture reads every 16 ms.
  bool status = !g.testMode && g.page == Page::Controls && g.padTabShown && GetForegroundWindow() == g.hwnd;
  if (g.padCapture >= 0 && !g.testMode) SetTimer(g.hwnd, kTimerPadPoll, 16, nullptr);
  else KillTimer(g.hwnd, kTimerPadPoll);
  if (status) SetTimer(g.hwnd, kTimerPadStatus, 1000, nullptr);
  else KillTimer(g.hwnd, kTimerPadStatus);
}

void EndPadCapture(const std::wstring& message = L"", bool error = false) {
  if (g.padCapture < 0) return;
  g.padCapture = -1;
  g.padPrev.clear();
  RegisterRaw(false);
  PadTimers();
  ShowPad();
  Note(L"pad capture end");
  if (!message.empty()) SetStatus(message, error);
}

void StartPadCapture(int action) {
  UpdatePadStatus();
  if (g.padConnected.empty()) {
    SetStatus(T(L"No controller found. Connect a controller, then choose the action again."), true);
    return;
  }
  g.padCapture = action;
  g.padCaptureEnd = Clock() + kPadCaptureMs;
  g.padCheckAt = Clock() + 250;
  g.padPrev.clear();
  RegisterRaw(true);
  PadTimers();
  ShowPad();
  SetFocus(g.model.padActions[action].button);
  const PadAction& pa = g.model.padActions[action];
  const std::wstring kind = PadKind(pa.id), name = T(pa.name);
  SetStatus(kind == L"trigger" ? F(L"Pull the trigger to use for {action}. Esc cancels.", {{L"action", name}})
            : kind == L"stick" ? F(L"Move the stick to use for {action}. Esc cancels.", {{L"action", name}})
            : F(L"Press the controller button to use for {action}. Esc cancels.", {{L"action", name}}));
}

// A new press during a capture: `physical` is a padmap input, or "guide" / "touchpad".
void PadPressed(const std::wstring& physical) {
  if (g.padCapture < 0) return;
  const PadAction& pa = g.model.padActions[g.padCapture];
  const std::wstring want = PadKind(pa.id), got = PadKind(physical), name = T(pa.name);
  Note(L"pad press " + physical);
  if (got.empty()) {
    SetStatus(T(L"The game does not use that button. Press another, or Esc to cancel."), true);
    return;
  }
  if (got == want) {
    int action = g.padCapture;
    EndPadCapture();
    AssignPad(action, physical);
    return;
  }
  if (got == L"stick" && want == L"button") return;  // a stick moved while a button was wanted: not a choice
  if (want == L"trigger")
    SetStatus(F(L"{action} needs a trigger: pull LT / L2 or RT / R2, or press Esc to cancel.", {{L"action", name}}), true);
  else if (want == L"stick")
    SetStatus(F(L"{action} needs a stick: move the left or the right stick, or press Esc to cancel.", {{L"action", name}}), true);
  else
    SetStatus(T(L"Triggers keep their analog actions (Lock on, Photo mode). Press a button, or Esc to cancel."), true);
}

// One reading from one source ("x0".."x3" XInput slots, "h…" a HID device, "t…" a UI test's). The first reading of a
// source during a capture is its baseline: what is already held when the capture starts is never a choice.
void PadSampleIn(const std::wstring& source, const PadSample& s) {
  if (g.padCapture < 0) return;
  auto beyond = [](int x, int y, double f) { return (double)x * x + (double)y * y >= f * f * 32767.0 * 32767.0; };
  auto it = g.padPrev.find(source);
  if (it == g.padPrev.end()) {
    g.padPrev[source] = {s, !beyond(s.lx, s.ly, 0.25), !beyond(s.rx, s.ry, 0.25)};
    return;
  }
  PadPrevious& prev = it->second;
  const PadSample p = prev.sample;
  prev.sample = s;
  // Latch the centered state across intermediate samples. Comparing only the
  // immediately previous sample loses a gradual push through the deadzone.
  if (!beyond(s.lx, s.ly, 0.25)) prev.leftArmed = true;
  if (!beyond(s.rx, s.ry, 0.25)) prev.rightArmed = true;
  bool left = prev.leftArmed && beyond(s.lx, s.ly, 0.5);
  bool right = prev.rightArmed && beyond(s.rx, s.ry, 0.5);
  if (left) prev.leftArmed = false;
  if (right) prev.rightArmed = false;
  const uint16_t pressed = s.buttons & ~p.buttons;
  for (const auto& b : g.model.padButtons) {
    if (b.kind != L"button") continue;
    static const std::map<std::wstring, uint16_t> bits = {
        {L"a", 0x1000}, {L"b", 0x2000}, {L"x", 0x4000}, {L"y", 0x8000}, {L"left_shoulder", 0x0100},
        {L"right_shoulder", 0x0200}, {L"back", 0x0020}, {L"start", 0x0010}, {L"lstick_press", 0x0040},
        {L"rstick_press", 0x0080}, {L"dpad_up", 0x0001}, {L"dpad_down", 0x0002}, {L"dpad_left", 0x0004},
        {L"dpad_right", 0x0008}};
    auto bit = bits.find(b.id);
    if (bit != bits.end() && (pressed & bit->second)) { PadPressed(b.id); return; }
  }
  if (s.guide && !p.guide) { PadPressed(L"guide"); return; }
  if (s.touchpad && !p.touchpad) { PadPressed(L"touchpad"); return; }
  // Triggers cross half way; sticks cross half travel after centering below 25 %.
  if (s.lt >= 128 && p.lt < 128) { PadPressed(L"left_trigger"); return; }
  if (s.rt >= 128 && p.rt < 128) { PadPressed(L"right_trigger"); return; }
  if (left) { PadPressed(L"left_stick"); return; }
  if (right) { PadPressed(L"right_stick"); return; }
}

// Every 16 ms of a capture (WM_TIMER), or a UI test's `padtick`: XInput slots, the time limit, a disconnect.
void PadTick() {
  if (g.padCapture < 0) return;
  if (!g.testMode && GetForegroundWindow() != g.hwnd) {
    EndPadCapture(T(L"Controller not changed: the window lost focus."));
    return;
  }
  if (Clock() >= g.padCaptureEnd) {
    EndPadCapture(T(L"No controller button was pressed. Nothing changed."));
    return;
  }
  if (!g.testMode)
    if (auto get = XInputState())
      for (DWORD i = 0; i < 4; ++i) {
        XINPUT_STATE x{};
        if (get(i, &x) != ERROR_SUCCESS) continue;
        PadSample s;
        s.buttons = x.Gamepad.wButtons & 0xF3FF;
        s.lt = x.Gamepad.bLeftTrigger, s.rt = x.Gamepad.bRightTrigger;
        s.lx = x.Gamepad.sThumbLX, s.ly = x.Gamepad.sThumbLY, s.rx = x.Gamepad.sThumbRX, s.ry = x.Gamepad.sThumbRY;
        PadSampleIn(L"x" + std::to_wstring(i), s);
        if (g.padCapture < 0) return;
      }
  if (Clock() >= g.padCheckAt) {
    g.padCheckAt = Clock() + 250;
    UpdatePadStatus();
    if (g.padConnected.empty()) EndPadCapture(T(L"The controller was disconnected. Nothing changed."), true);
  }
}

// WM_INPUT during a capture: a DualSense / DualShock 4 report (other HID devices, Xbox pads included, are ignored here;
// XInput reads those).
void PadRawInput(HRAWINPUT handle) {
  if (g.padCapture < 0) return;
  if (GetForegroundWindow() != g.hwnd) {
    EndPadCapture(T(L"Controller not changed: the window lost focus."));
    return;
  }
  UINT size = 0;
  if (GetRawInputData(handle, RID_INPUT, nullptr, &size, sizeof(RAWINPUTHEADER)) != 0 || size == 0) return;
  std::vector<uint8_t> buf(size);
  if (GetRawInputData(handle, RID_INPUT, buf.data(), &size, sizeof(RAWINPUTHEADER)) == (UINT)-1) return;
  const RAWINPUT* ri = (const RAWINPUT*)buf.data();
  const size_t offset = offsetof(RAWINPUT, data.hid.bRawData);
  if (size < offset || ri->header.dwType != RIM_TYPEHID || ri->data.hid.dwSizeHid == 0 ||
      ri->data.hid.dwCount > (size - offset) / ri->data.hid.dwSizeHid) return;
  RID_DEVICE_INFO info{sizeof info};
  UINT isize = sizeof info;
  if (GetRawInputDeviceInfoW(ri->header.hDevice, RIDI_DEVICEINFO, &info, &isize) == (UINT)-1) return;
  Sony model = SonyModel(info.hid.dwVendorId, info.hid.dwProductId);
  if (model == Sony::None || info.hid.usUsagePage != 1 || (info.hid.usUsage != 5 && info.hid.usUsage != 4)) return;
  const std::wstring source = L"h" + std::to_wstring((uintptr_t)ri->header.hDevice);
  for (DWORD i = 0; i < ri->data.hid.dwCount && g.padCapture >= 0; ++i) {
    PadSample s;
    if (ParseSony(model, ri->data.hid.bRawData + (size_t)i * ri->data.hid.dwSizeHid, ri->data.hid.dwSizeHid, s))
      PadSampleIn(source, s);
  }
}

void EndCapture() {
  if (g.captureInput < 0) return;
  g.captureInput = -1;
  ShowKeys();
}

void StartCapture(int input, int slot) {
  g.captureInput = input;
  g.captureSlot = slot;
  ShowKeys();
  SetFocus(g.model.keyInputs[input].button[slot]);
  SetStatus(F(L"Press a key for {action}. Esc cancels.", {{L"action", InputName(g.model.keyInputs[input])}}));
}

void KeysChanged(const std::wstring& message, bool error = false) {
  g.dirty = true;
  EnableWindow(g.saveButton, g.model.install == L"ok");
  ShowKeys();
  SetStatus(message + (error ? L"" : T(L" Unsaved changes.")), error);
}

bool SharedKey(const std::wstring& key, const std::wstring& a, const std::wstring& b) {
  for (const auto& s : g.model.sharedKeys)
    if (s[0] == key && ((s[1] == a && s[2] == b) || (s[1] == b && s[2] == a))) return true;
  return false;
}

// Validate the whole proposed swap before changing either input: moving a shared key must never leave an
// unrelated third action on it. The documented pair may share only the documented physical key.
bool KeyCollisions(const std::map<std::wstring, Slots>& keys) {
  for (auto a = keys.begin(); a != keys.end(); ++a)
    for (auto b = std::next(a); b != keys.end(); ++b)
      for (const auto& key : a->second)
        if (!key.empty() && (b->second[0] == key || b->second[1] == key) && !SharedKey(key, a->first, b->first))
          return true;
  return false;
}

// A taken key swaps, except for the documented shared pair. Refuse an ambiguous shared-key swap as a whole.
void AssignKey(int input, int slot, const KeyName& key) {
  KeyInput& in = g.model.keyInputs[input];
  Slots& mine = g.keys[in.id];
  if (!key.reserved.empty()) {
    SetStatus(F(L"{key} cannot be used: {reason}. Press another key or Esc.", {{L"key", T(key.label)}, {L"reason", T(key.reserved)}}), true);
    return;  // capture continues
  }
  EndCapture();
  if (mine[slot] == key.name) { SetStatus(F(L"{key} is already assigned here.", {{L"key", T(key.label)}})); return; }
  if (mine[1 - slot] == key.name) {
    std::swap(mine[0], mine[1]);
    Compact(mine);
    KeysChanged(F(L"{key} assigned to {action}.", {{L"key", KeyLabel(key.name)}, {L"action", InputName(in)}}));
    return;
  }
  for (auto& other : g.model.keyInputs) {
    if (other.id == in.id || SharedKey(key.name, in.id, other.id)) continue;
    Slots& theirs = g.keys[other.id];
    for (int s = 0; s < 2; ++s) {
      if (theirs[s] != key.name) continue;
      std::wstring old = mine[slot];
      Slots after = theirs;
      after[s] = old;
      Compact(after);
      if (other.required && after[0].empty()) {
        SetStatus(F(L"{action} needs a key. Assign another key before moving {key}.", {{L"action", InputName(other)}, {L"key", KeyLabel(key.name)}}), true);
        return;
      }
      auto proposed = g.keys;
      proposed[other.id] = after;
      proposed[in.id][slot] = key.name;
      if (KeyCollisions(proposed)) {
        SetStatus(T(L"This key is shared. Remove one assignment before swapping it."), true);
        return;
      }
      theirs = after;
      mine[slot] = key.name;
      Compact(mine);
      KeysChanged(F(L"Keys swapped: {from} / {to}.", {{L"from", InputName(other)}, {L"to", InputName(in)}}));
      return;
    }
  }
  mine[slot] = key.name;
  Compact(mine);
  KeysChanged(F(L"{key} assigned to {action}.", {{L"key", KeyLabel(key.name)}, {L"action", InputName(in)}}));
}

void ClearKey(int input, int slot) {
  KeyInput& in = g.model.keyInputs[input];
  Slots& mine = g.keys[in.id];
  if (mine[slot].empty()) return;
  Slots after = mine;
  after[slot].clear();
  Compact(after);
  if (in.required && after[0].empty()) {
    SetStatus(F(L"{action} needs at least one key.", {{L"action", InputName(in)}}), true);
    return;
  }
  std::wstring old = mine[slot];
  mine = after;
  KeysChanged(F(L"{key} removed from {action}.", {{L"key", KeyLabel(old)}, {L"action", InputName(in)}}));
}

void UseLayout(const std::wstring& key, const std::wstring& message) {
  const KeyLayout* l = LayoutByKey(key);
  if (!l) return;
  EndCapture();
  g.keyLayout = key;
  for (const auto& in : g.model.keyInputs) g.keys[in.id] = l->keys.count(in.id) ? l->keys.at(in.id) : Slots{};
  KeysChanged(message);
}

bool KeysDifferFromLayout() {
  const KeyLayout* l = LayoutByKey(g.keyLayout);
  for (const auto& in : g.model.keyInputs)
    if (!l || !l->keys.count(in.id) || l->keys.at(in.id) != g.keys[in.id]) return true;
  return false;
}

// The key message of the capture: true when it was used (the dialog manager must not see it).
bool CaptureFilter(const MSG& msg) {
  if (!IsWindow(g.hwnd)) return false;
  bool ours = msg.hwnd == g.hwnd || IsChild(g.hwnd, msg.hwnd);
  // The release of the key that ended a capture (F10 or Alt would otherwise start menu mode).
  static WPARAM swallowUp = 0;
  if (swallowUp && ours && (msg.message == WM_KEYUP || msg.message == WM_SYSKEYUP) && msg.wParam == swallowUp) {
    swallowUp = 0;
    return true;
  }
  // D-138: the release of the mouse button that ended a capture.
  static UINT swallowMouseUp = 0;
  if (swallowMouseUp && ours && msg.message == swallowMouseUp) {
    swallowMouseUp = 0;
    return true;
  }
  if (g.padCapture >= 0) {  // D-116: a controller capture: Esc cancels; the keyboard does nothing else meanwhile
    if (!ours) return false;
    if (msg.message == WM_KEYDOWN || msg.message == WM_SYSKEYDOWN) {
      swallowUp = msg.wParam;
      if (msg.wParam == VK_ESCAPE) EndPadCapture(T(L"Controller not changed."));
      return true;
    }
    if (msg.message == WM_KEYUP || msg.message == WM_SYSKEYUP || msg.message == WM_CHAR || msg.message == WM_SYSCHAR)
      return true;
    if (msg.message == WM_LBUTTONDOWN || msg.message == WM_RBUTTONDOWN || msg.message == WM_NCLBUTTONDOWN) {
      bool same = msg.hwnd == g.model.padActions[g.padCapture].button;
      EndPadCapture(T(L"Controller not changed."));
      return same;  // a click on the waiting button only cancels; elsewhere it still goes where it was aimed
    }
    return false;
  }
  if (g.captureInput >= 0) {
    if (!ours) return false;
    if (msg.message == WM_KEYDOWN || msg.message == WM_SYSKEYDOWN) {
      swallowUp = msg.wParam;
      if (msg.wParam == VK_ESCAPE) { EndCapture(); SetStatus(T(L"Key not changed.")); return true; }
      if ((msg.lParam >> 30) & 1) return true;  // auto-repeat of a held key
      const KeyName* k = KeyFromMessage(msg.wParam, msg.lParam);
      if (!k) { SetStatus(T(L"The game cannot read that key. Press another key, or Esc to cancel."), true); return true; }
      AssignKey(g.captureInput, g.captureSlot, *k);
      return true;
    }
    if (msg.message == WM_KEYUP || msg.message == WM_SYSKEYUP || msg.message == WM_CHAR || msg.message == WM_SYSCHAR)
      return true;
    // D-138: a mouse button pressed on the waiting key button is the choice (the click that started the capture is
    // already over: it started on its release). Its release is swallowed, so no BN_CLICKED restarts a capture.
    const wchar_t* mouseName = nullptr;
    UINT mouseUp = 0;
    switch (msg.message) {
      case WM_LBUTTONDOWN: case WM_LBUTTONDBLCLK: mouseName = L"LMB"; mouseUp = WM_LBUTTONUP; break;
      case WM_RBUTTONDOWN: case WM_RBUTTONDBLCLK: mouseName = L"RMB"; mouseUp = WM_RBUTTONUP; break;
      case WM_MBUTTONDOWN: case WM_MBUTTONDBLCLK: mouseName = L"MMB"; mouseUp = WM_MBUTTONUP; break;
      case WM_XBUTTONDOWN: case WM_XBUTTONDBLCLK:
        mouseName = GET_XBUTTON_WPARAM(msg.wParam) == XBUTTON1 ? L"MB4" : GET_XBUTTON_WPARAM(msg.wParam) == XBUTTON2 ? L"MB5" : L"";
        mouseUp = WM_XBUTTONUP;
        break;
      default: break;
    }
    if (mouseName && msg.hwnd == g.model.keyInputs[g.captureInput].button[g.captureSlot]) {
      const KeyName* k = *mouseName ? FindKeyName(mouseName) : nullptr;
      if (!k) return true;  // a button the game cannot read: ignored, the capture continues
      swallowMouseUp = mouseUp;
      AssignKey(g.captureInput, g.captureSlot, *k);
      return true;
    }
    if (mouseName || msg.message == WM_LBUTTONDOWN || msg.message == WM_RBUTTONDOWN || msg.message == WM_NCLBUTTONDOWN) {
      bool same = msg.hwnd == g.model.keyInputs[g.captureInput].button[g.captureSlot];
      EndCapture();
      if (same) { SetStatus(T(L"Key not changed.")); return true; }  // a click on the capturing button cancels it
      SetStatus(T(L"Key not changed."));
      return false;  // the click itself still goes where it was aimed (another key button starts its capture)
    }
    return false;
  }
  // Delete on a focused key button removes that key.
  if (ours && msg.message == WM_KEYDOWN && msg.wParam == VK_DELETE) {
    int id = GetDlgCtrlID(msg.hwnd);
    if (id >= kIdKey && id < kIdKey + 2 * (int)g.model.keyInputs.size()) { ClearKey((id - kIdKey) / 2, (id - kIdKey) % 2); return true; }
  }
  return false;
}

bool Playable(std::wstring* why) {
  const Model& m = g.model;
  std::wstring w;
  if (m.install != L"ok")
    w = T(L"This installation needs repair. Run setup again and choose this folder.");
  else if (m.files != L"ok")
    w = F(L"Program files are missing ({file}). Run setup again to repair them.", {{L"file", m.filesFirst}});
  else if (m.data != L"ok")
    w = T(L"Game data needs repair. Run setup again; your game package may be needed.");
  else if (m.running)
    w = T(L"Rayman 3 HD is running. Saved changes apply next time it starts.");
  if (why) *why = w;
  return w.empty();
}

void UpdateBanner() {
  const Model& m = g.model;
  SetText(g.versionText, F(L"Version {version}", {{L"version", m.version}}) + L"  |  " + T(L"PC Settings") + L": F4");
  SetText(g.homeText, F(L"Installed in {folder}", {{L"folder", m.home}}));
  std::wstring why;
  bool ok = Playable(&why);
  std::wstring banner = ok ? T(L"Ready to play. Settings apply the next time the game starts.") : why;
  if (m.settingsState == L"invalid")
    banner += L"\n" + T(L"Saved settings could not be read. Save replaces them and keeps a backup.");
  // G6-P74 (D-323): a launcher-only record of a start Windows refused (the model's LASTRUN exit field) has its own
  // wording; without its support_report.txt the report is not mentioned. Everything else keeps D-306's text.
  if (m.lastFailed && m.lastExit == L"start_failed")
    banner += L"\n" + T(L"The game couldn't be started. Check the latest support report for details.");
  else if (m.lastFailed && m.lastExit == L"start_failed_no_report")
    banner += L"\n" + T(L"The game couldn't be started.");
  else if (m.lastFailed)
    banner += L"\n" + F(L"The last session ended unexpectedly. Logs and support_report.txt: sessions\\{session}", {{L"session", m.lastStamp}});
  if (m.safeGraphics)  // G6-P281 (D-510)
    banner += L"\n" + T(L"The game failed twice with your graphics settings. It starts with basic graphics until you change them.");
  if (m.keyboardState == L"invalid")
    banner += L"\n" + T(L"Saved keys could not be used. Save replaces them and keeps a backup.");
  if (m.padState == L"invalid")
    banner += L"\n" + T(L"Saved controller buttons could not be used. Save replaces them and keeps a backup.");
  g.bannerError = !ok || m.settingsState == L"invalid" || m.keyboardState == L"invalid" || m.padState == L"invalid" ||
                  m.lastFailed;
  SetText(g.banner, banner);
  EnableWindow(g.playButton, ok);
}

void Populate() {
  const Model& m = g.model;
  UpdateBanner();
  g.profile = m.preset == L"hdplus" ? 1 : m.preset == L"custom" ? 2 : 0;
  g.haveCustom = m.preset == L"custom";
  g.customBase = m.preset == L"custom" ? m.base : L"vanilla";
  g.shownFixed = m.base == L"hdplus" ? 1 : 0;
  g.chosen.clear();
  g.customValues.clear();
  for (const auto& s : m.settings) {
    g.chosen[s.key] = s.current;
    if (s.scope == L"preset" && g.haveCustom) g.customValues[s.key] = s.current;
  }
  // M32: the saved keyboard map (or the layout the resolver fell back to).
  g.keyLayout = m.keyboardLayout;
  for (const auto& in : m.keyInputs) g.keys[in.id] = in.saved;
  g.captureInput = -1;
  ShowKeys();
  g.pad = m.padSaved;  // D-115: the saved map (or the original controls the resolver fell back to)
  g.padCapture = -1;
  ShowPad();
  // Save can replace an unreadable file
  g.dirty = m.settingsState == L"invalid" || m.keyboardState == L"invalid" || m.padState == L"invalid";
  Show();
}

void Changed() {
  g.dirty = true;
  std::vector<bool> before;
  for (const auto& s : g.model.settings) before.push_back(s.wasForced);
  Show();
  // G6-P199 (D-424): say why V-Sync just became unavailable when the person's own choice differs from the forced one.
  for (size_t i = 0; i < g.model.settings.size(); ++i) {
    const Setting& s = g.model.settings[i];
    if (s.wasForced && !before[i] && g.chosen[s.key] != s.forcedValue) {
      SetStatus(T(L"Unsaved changes.") + L" " + T(s.forcedNote));
      return;
    }
  }
  SetStatus(T(L"Unsaved changes."));
}

void ChooseProfile(int i) {
  if (i == g.profile) return;
  if (g.profile == 2) { for (auto& s : g.model.settings) if (s.scope == L"preset") g.customValues[s.key] = g.chosen[s.key]; }
  else g.shownFixed = g.profile;
  const std::wstring before = g.profile == 2 ? g.customBase : std::wstring(PresetKey(g.profile));
  g.profile = i;
  if (i == 2 && !g.haveCustom) {
    // Custom starts from what the previous profile showed: nothing changes until the person changes it.
    g.customBase = PresetKey(g.shownFixed);
    for (auto& s : g.model.settings) if (s.scope == L"preset") g.customValues[s.key] = s.Column(g.customBase);
    g.haveCustom = true;
  }
  const std::wstring after = i == 2 ? g.customBase : std::wstring(PresetKey(i));
  for (auto& s : g.model.settings) {
    // D-549: a preference whose default differs between the profiles (gameplay subtitles) moves with them, unless the
    // person chose something else than the profile's own value.
    if (s.scope == L"preference" && g.chosen[s.key] == s.Column(before)) g.chosen[s.key] = s.Column(after);
    if (s.scope == L"preset") g.chosen[s.key] = i == 2 ? g.customValues[s.key] : s.Column(PresetKey(i));
  }
  Changed();
}

// G6-P284 (D-513): the choices that cost a weak graphics card the most, at their lightest, in one step. Preferences only:
// the profile and its corrections stay. Saved by Save, like any other choice.
void ForSlowerComputer() {
  std::wstring list;
  for (const auto& [key, value] : g.model.slower)
    for (const Setting& s : g.model.settings)
      if (s.key == key)
        for (const Value& v : s.values)
          if (v.value == value) list += L"- " + T(s.label) + L": " + T(v.label) + L"\n";
  if (Ask(T(L"These options will be chosen:") + L"\n\n" + list + L"\n" +
              T(L"Nothing else changes, and nothing is kept until you press Save."),
          MB_OKCANCEL | MB_ICONQUESTION, IDOK) != IDOK) return;
  for (const auto& [key, value] : g.model.slower)
    if (g.chosen.count(key)) g.chosen[key] = value;
  Changed();
}

// What the engine has just written becomes what the window shows.
void TakeSaved() {
  std::wstring error;
  Model fresh;
  if (LoadModel(g.paths, fresh, error)) {
    g.model.settingsState = fresh.settingsState;
    g.model.revision = fresh.revision;
    g.model.preset = fresh.preset;
    g.model.base = fresh.base;
    g.model.running = fresh.running;
    for (size_t i = 0; i < g.model.settings.size() && i < fresh.settings.size(); ++i)
      g.model.settings[i].current = fresh.settings[i].current;
    g.model.keyboardState = fresh.keyboardState;
    g.model.keyboardLayout = fresh.keyboardLayout;
    g.model.keyboardWarning = fresh.keyboardWarning;
    for (size_t i = 0; i < g.model.keyInputs.size() && i < fresh.keyInputs.size(); ++i)
      g.model.keyInputs[i].saved = fresh.keyInputs[i].saved;
    g.model.padState = fresh.padState;
    g.model.padWarning = fresh.padWarning;
    g.model.padSaved = fresh.padSaved;
    Populate();
  }
}

bool Save() {
  std::wstring preset = PresetKey(g.profile), base;
  std::vector<std::wstring> pairs;
  if (g.profile == 2) base = g.customBase;
  pairs.push_back(g.model.languageKey + L"=" + uiLanguage);
  for (const auto& s : g.model.settings) {
    const std::wstring& v = g.chosen[s.key];
    if (s.scope == L"preference") pairs.push_back(s.key + L"=" + v);  // stored only when not the default
    else if (g.profile == 2 && v != s.Column(g.customBase)) pairs.push_back(s.key + L"=" + v);
  }
  // M32: the keyboard map as shown: its layout and every input that differs from it.
  std::vector<std::wstring> keyboard{L"--keyboard", g.keyLayout};
  std::vector<std::wstring> changed;
  if (const KeyLayout* l = LayoutByKey(g.keyLayout))
    for (const auto& in : g.model.keyInputs) {
      const Slots& k = g.keys[in.id];
      if (!l->keys.count(in.id) || l->keys.at(in.id) != k)
        changed.push_back(in.id + L"=" + k[0] + (k[1].empty() ? L"" : L"," + k[1]));
    }
  if (!changed.empty()) { keyboard.push_back(L"--key"); keyboard.insert(keyboard.end(), changed.begin(), changed.end()); }
  // D-115: the controller map as shown: every input on another one than its own (none = the original controls).
  std::vector<std::wstring> controller{L"--pad"};
  for (const auto& b : g.model.padButtons)
    if (g.pad[b.id] != b.id) controller.push_back(b.id + L"=" + g.pad[b.id]);
  std::wstring msg;
  if (!SaveSettings(g.paths, preset, base, pairs, keyboard, controller, g.model.revision, msg)) {
    SetStatus(T(L"Not saved: ") + msg, true);
    return false;
  }
  TakeSaved();
  SetStatus(T(L"Saved. The settings apply the next time the game starts."));
  return true;
}

void Play() {
  if (g.dirty && !Save()) return;
  bool dryRun = g.testMode;
  SetStatus(dryRun ? T(L"Checking the launch (test mode: dry run)...") : T(L"Starting Rayman 3 HD..."));
  EnableWindow(g.playButton, FALSE);
  EnableWindow(g.hwnd, FALSE);
  std::wstring detail;
  Launch r = StartGame(g.paths, dryRun, detail, IdlePump);
  EnableWindow(g.hwnd, TRUE);
  EnableWindow(g.playButton, TRUE);
  switch (r) {
    case Launch::Started: DestroyWindow(g.hwnd); return;  // the game is running; nothing of the launcher stays
    case Launch::Ended:
      SetStatus(dryRun ? T(L"Dry run passed: the game would start with these settings.") : T(L"The game has ended."));
      Note(L"play-output: " + Trim(detail));
      return;
    case Launch::AlreadyRunning: SetStatus(T(L"Rayman 3 HD is already running."), true); return;
    case Launch::Busy: SetStatus(T(L"The game is already being started."), true); return;
    case Launch::Failed: SetStatus(g.testMode ? T(L"The game could not be started: ") + detail : T(L"The game could not start. Check cache/launcher_play.log or run setup to repair it."), true); return;
    case Launch::Slow: SetStatus(detail, true); return;
  }
}

bool ConfirmClose() {
  if (!g.dirty) return true;
  int r = Ask(T(L"Save your changes before closing?"), MB_YESNOCANCEL | MB_ICONQUESTION, IDNO);
  if (r == IDCANCEL) return false;
  return r == IDNO || Save();
}

// ------------------------------------------------------------------------------------------- Mods page --

// D-224: a mod the tool reports as changing game logic is marked in the list and warned about in its details.
std::wstring GameplayTag() { return T(L"  [changes game logic]"); }
std::wstring GameplayWarning() {
  return T(L"Warning: this mod changes game logic. While it is active the game awards no new achievements, and progress "
           L"saved with it may depend on it. Back up your saves first.");
}

std::wstring ModState(const ModRow& m) {
  if (m.state == L"active")
    return m.shadowed ? T(L"Active (partly covered by a mod above it)") : T(L"Active");
  if (m.state == L"disabled") return T(L"Off");
  if (m.state == L"disabled_invalid") return T(L"Off; it cannot be applied: ") + ModError(m.code);
  return T(L"Not applied: ") + ModError(m.code);
}

// Parts separated by " | ", one line each.
std::wstring Lines(const std::wstring& n) {
  std::wstring t;
  for (size_t at = 0; !n.empty();) {
    size_t bar = n.find(L" | ", at);
    t += L"\r\n  " + n.substr(at, bar == std::wstring::npos ? std::wstring::npos : bar - at);
    if (bar == std::wstring::npos) break;
    at = bar + 3;
  }
  return t;
}

int SelectedMod() {
  int i = (int)SendMessageW(g.modList, LB_GETCURSEL, 0, 0);
  return i >= 0 && i < (int)g.mods.size() ? i : -1;
}

void ShowModDetail() {
  int i = SelectedMod();
  bool any = i >= 0;
  std::wstring t;
  if (!g.modsError.empty()) t = T(L"The mod list cannot be read: ") + g.modsError;
  else if (g.mods.empty()) t = T(L"No mods are installed. Install a mod from a .zip file or a folder.");
  else if (!any) t = T(L"Select a mod to see its details.");
  else {
    const ModRow& m = g.mods[i];
    t = m.name + L"  " + m.version + L"   (" + m.id + L")\r\n" + T(L"State: ") + ModState(m);
    if (!m.description.empty()) {
      std::wstring d;  // the edit box breaks lines only at CR LF
      for (wchar_t c : m.description) { if (c == L'\n') d += L"\r\n"; else if (c != L'\r') d += c; }
      t += L"\r\n" + d;
    }
    if (m.gameplay) t += L"\r\n" + GameplayWarning();
    if (m.hires > 0) {  // G6-P203 (D-429)
      t += L"\r\n" + F(L"Larger textures: {count}", {{L"count", std::to_wstring(m.hires)}});
      t += Lines(m.hiresNotes);
    }
    if (m.state == L"active" && !m.covered.empty())  // G6-P254
      t += L"\r\n" + F(L"Covered by a mod above it: {count}", {{L"count", std::to_wstring(m.shadowed)}}) + Lines(m.covered);
  }
  SetText(g.modDetail, t);
  SendMessageW(g.modDetail, EM_SETSEL, 0, 0);
  SendMessageW(g.modDetail, EM_SCROLLCARET, 0, 0);  // a new selection starts at its first line
  EnableWindow(g.modToggle, any);
  EnableWindow(g.modRemove, any);
  EnableWindow(g.modUp, any && i > 0);
  EnableWindow(g.modDown, any && i + 1 < (int)g.mods.size());
  SetText(g.modToggle, any && g.mods[i].enabled ? T(L"&Disable") : T(L"&Enable"));
}

// Reads the list again and selects `select` (an id) if it is still there.
void ShowMods(const std::wstring& select) {
  std::wstring message;
  g.modsError.clear();
  if (!RunMods(g.paths, {L"list"}, &g.mods, message)) { g.mods.clear(); g.modsError = message; }
  g.modsLoaded = true;
  SendMessageW(g.modList, LB_RESETCONTENT, 0, 0);
  int sel = -1;
  for (size_t i = 0; i < g.mods.size(); ++i) {
    const ModRow& m = g.mods[i];
    std::wstring item = std::to_wstring(i + 1) + L".  " + (m.enabled ? T(L"[on]   ") : T(L"[off]  ")) + m.name + L"  " + m.version +
                        L"  -  " + (m.state == L"active" ? T(L"active") : m.enabled ? T(L"not applied") : T(L"off")) +
                        (m.gameplay ? GameplayTag() : std::wstring());
    SendMessageW(g.modList, LB_ADDSTRING, 0, (LPARAM)item.c_str());
    if (m.id == select) sel = (int)i;
  }
  SendMessageW(g.modList, LB_SETCURSEL, sel, 0);
  ShowModDetail();
  Note(L"mods: " + std::to_wstring(g.mods.size()) + L" listed" + (g.modsError.empty() ? L"" : L"; error " + g.modsError));
}

std::wstring RestartNote() {
  return g.model.running ? T(L" The game is running: restart it to apply the change.") : T(L" It applies the next time the game starts.");
}

void ModAction(const std::vector<std::wstring>& args, const std::wstring& select, const std::wstring& done) {
  std::wstring message;
  SetCursor(LoadCursorW(nullptr, IDC_WAIT));
  // M33 review: the window keeps painting during a long import but takes no input until the tool has finished.
  EnableWindow(g.hwnd, FALSE);
  bool ok = RunMods(g.paths, args, nullptr, message);
  EnableWindow(g.hwnd, TRUE);
  ShowMods(select);
  if (ok) SetStatus(done + RestartNote());
  else SetStatus(T(L"Not done: ") + message, true);
  Note(std::wstring(L"mod action ") + args[0] + (ok ? L": ok" : L": refused " + message));
}

// G6-P282 (D-511): which mods are on, and their order, kept in four places to come back to.
void KeepModList(const std::wstring& number) {
  ModAction({L"set", L"save", number}, L"", F(L"These mods are kept as list {number}.", {{L"number", number}}));
}
void UseModList(const std::wstring& number) {
  ModAction({L"set", L"use", number}, L"", F(L"List {number} is in use.", {{L"number", number}}));
}
void ModListMenu() {
  std::vector<ModList> lists;
  std::wstring message;
  if (!RunMods(g.paths, {L"set"}, nullptr, message, &lists)) SetStatus(message, true);  // keeping a list makes the file anew
  auto shortened = [](const ModList& l) {
    std::wstring t = l.on.empty() ? T(L"all mods off") : l.on.size() > 70 ? l.on.substr(0, 67) + L"..." : l.on, e;
    for (wchar_t c : t) { e += c; if (c == L'&') e += c; }
    if (l.missing) e += F(L" ({count} no longer installed)", {{L"count", std::to_wstring(l.missing)}});
    return e;
  };
  HMENU menu = CreatePopupMenu(), keep = CreatePopupMenu();
  for (int n = 1; n <= 4; ++n) {
    std::wstring number = std::to_wstring(n), now;
    for (const auto& l : lists) if (l.number == number) {
      now = shortened(l);
      AppendMenuW(menu, MF_STRING | (l.current ? MF_CHECKED : 0), n, F(L"Use list &{number}: {mods}", {{L"number", number}, {L"mods", now}}).c_str());
    }
    AppendMenuW(keep, MF_STRING, 10 + n, (now.empty() ? F(L"List &{number}", {{L"number", number}})
                                          : F(L"List &{number}, instead of: {mods}", {{L"number", number}, {L"mods", now}})).c_str());
  }
  if (GetMenuItemCount(menu)) AppendMenuW(menu, MF_SEPARATOR, 0, nullptr);
  AppendMenuW(menu, MF_POPUP | (g.mods.empty() ? MF_GRAYED : 0), (UINT_PTR)keep, T(L"&Keep the present mods and their order as").c_str());
  RECT r;
  GetWindowRect(g.modLists, &r);
  const int choice = TrackPopupMenu(menu, TPM_RETURNCMD | TPM_NONOTIFY, r.left, r.bottom, 0, g.hwnd, nullptr);
  DestroyMenu(menu);
  if (choice > 10) KeepModList(std::to_wstring(choice - 10));
  else if (choice) UseModList(std::to_wstring(choice));
}

void ImportMod(const std::wstring& source) {
  if (source.empty()) return;
  SetStatus(T(L"Checking the mod..."));
  UpdateWindow(g.hwnd);
  std::vector<ModRow> before = g.mods;
  ModAction({L"import", source}, L"", T(L"The mod was installed. Enable it to use it."));
  // Select the new or replaced mod (the one whose id was not listed before, else keep the selection).
  for (size_t i = 0; i < g.mods.size(); ++i) {
    bool known = false;
    for (const auto& b : before) known |= b.id == g.mods[i].id;
    if (!known) { SendMessageW(g.modList, LB_SETCURSEL, i, 0); ShowModDetail(); }
  }
}

std::wstring PickZip() {
  wchar_t file[MAX_PATH * 2] = L"";
  OPENFILENAMEW ofn{sizeof ofn};
  ofn.hwndOwner = g.hwnd;
  std::wstring filter = T(L"Mod archive (*.zip)") + std::wstring(L"\0*.zip\0", 7);
  ofn.lpstrFilter = filter.c_str();
  ofn.lpstrFile = file;
  ofn.nMaxFile = (DWORD)std::size(file);
  std::wstring dialogTitle = T(L"Install a mod");
  ofn.lpstrTitle = dialogTitle.c_str();
  // M49 (D-088): start in the installation's extras folder (the Turkish translation's .zip) when there is one.
  std::wstring extras = g.model.home + L"\\extras";
  DWORD attr = GetFileAttributesW(extras.c_str());
  if (attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_DIRECTORY)) ofn.lpstrInitialDir = extras.c_str();
  ofn.Flags = OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR | OFN_DONTADDTORECENT;
  return GetOpenFileNameW(&ofn) ? std::wstring(file) : std::wstring();
}

// G6-P276 (D-505): the saved settings as a file, to keep or to take to another installation. The engine reads and
// checks a file; what this version does not know is named, the rest is taken, the present settings are kept beside it.
std::wstring PickSettingsFile(bool save) {
  wchar_t file[MAX_PATH * 2] = L"";
  if (save) wcscpy_s(file, L"Rayman 3 HD settings.json");
  OPENFILENAMEW ofn{sizeof ofn};
  ofn.hwndOwner = g.hwnd;
  std::wstring filter = T(L"Settings file (*.json)") + std::wstring(L"\0*.json\0", 8);
  ofn.lpstrFilter = filter.c_str();
  ofn.lpstrFile = file;
  ofn.nMaxFile = (DWORD)std::size(file);
  ofn.lpstrDefExt = L"json";
  std::wstring dialogTitle = save ? T(L"Save my settings to a file") : T(L"Use settings from a file");
  ofn.lpstrTitle = dialogTitle.c_str();
  ofn.Flags = OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR | OFN_DONTADDTORECENT | (save ? OFN_OVERWRITEPROMPT | OFN_HIDEREADONLY : OFN_FILEMUSTEXIST);
  return (save ? GetSaveFileNameW(&ofn) : GetOpenFileNameW(&ofn)) ? std::wstring(file) : std::wstring();
}

void SettingsFile(bool save, const std::wstring& file) {
  if (file.empty()) return;
  if (save && g.dirty && !Save()) return;  // the file holds what the window shows
  if (!save && Ask(T(L"Use the settings in this file? Your present settings are kept as settings.json.before-import in the installation folder."),
                   MB_OKCANCEL | MB_ICONQUESTION, IDOK) != IDOK) return;
  wchar_t dir[MAX_PATH], result[MAX_PATH];
  GetTempPathW(MAX_PATH, dir);
  GetTempFileNameW(dir, L"r3h", 0, result);
  std::vector<std::wstring> a = EngineArgs(g.paths, save ? L"export-settings" : L"import-settings");
  a.insert(a.end(), {L"--file", file, L"--result-file", result});
  if (!save && !g.model.revision.empty()) a.insert(a.end(), {L"--expect-revision", g.model.revision});
  std::string out;
  DWORD code = 1;
  const bool ran = RunCapture(g.paths.python, a, out, code);
  std::wstring text = Widen(ReadFileBytes(result)), why, left;
  DeleteFileW(result);
  for (const auto& line : Split(text, L'\n')) {
    if (line.rfind(L"CODE=", 0) == 0) why = Trim(line.substr(5));
    if (line.rfind(L"LEFT_OUT=", 0) == 0) left = Trim(line.substr(9));
  }
  if (!ran || code != 0) {
    SetStatus(why == L"STALE" ? T(L"The settings were changed elsewhere (for example in the game) after this window opened. Close Settings and open it again.")
              : why == L"SETTINGS_NEWER" ? T(L"This file was written by a newer version of the game's port. Update first.")
              : save ? T(L"The settings file could not be written. Choose another name or folder.")
                     : T(L"This is not a settings file of Rayman 3 HD Recompiled. Nothing was changed."), true);
    return;
  }
  if (!save) TakeSaved();
  SetStatus(save ? T(L"Your settings were saved to the file.")
            : left.empty() ? T(L"The settings of the file are used from the next start of the game.")
                           : F(L"The settings of the file are used. Left out, unknown to this version: {names}", {{L"names", left}}));
}

std::wstring PickFolder() {
  // The new-style folder dialog needs COM on this thread (M33 review).
  HRESULT com = CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE);
  struct Uninit { HRESULT hr; ~Uninit() { if (SUCCEEDED(hr)) CoUninitialize(); } } uninit{com};
  BROWSEINFOW bi{};
  bi.hwndOwner = g.hwnd;
  std::wstring dialogTitle = T(L"Choose the mod folder containing mod.json.");
  bi.lpszTitle = dialogTitle.c_str();
  bi.ulFlags = BIF_RETURNONLYFSDIRS | BIF_NEWDIALOGSTYLE | BIF_NONEWFOLDERBUTTON;
  PIDLIST_ABSOLUTE pidl = SHBrowseForFolderW(&bi);
  if (!pidl) return {};
  wchar_t path[MAX_PATH * 2] = L"";
  bool ok = SHGetPathFromIDListEx(pidl, path, (DWORD)std::size(path), GPFIDL_DEFAULT) != FALSE;
  CoTaskMemFree(pidl);
  return ok ? std::wstring(path) : std::wstring();
}

void OnModsCommand(int id, int code) {
  int i = SelectedMod();
  std::wstring sel = i >= 0 ? g.mods[i].id : L"";
  switch (id) {
    case kIdModList: if (code == LBN_SELCHANGE) ShowModDetail(); break;
    case kIdModZip:
      if (g.testMode) { Note(L"mods: the file dialog is not opened in test mode"); break; }
      ImportMod(PickZip());
      break;
    case kIdModFolder:
      if (g.testMode) { Note(L"mods: the folder dialog is not opened in test mode"); break; }
      ImportMod(PickFolder());
      break;
    case kIdLevelEditor: {  // G6-P31 (D-287); a dry run in test mode (no window is ever started there)
      std::wstring detail;
      bool ok = StartLevelEditor(g.paths, g.testMode, detail);
      if (g.testMode) Note(std::wstring(L"level editor: ") + (ok ? L"dry run " : L"failed ") + detail);
      SetStatus(ok ? T(L"The level editor is opening in its own window. Install its exported mod here, then play.")
                   : T(L"The level editor could not start: ") + detail, !ok);
      break;
    }
    case kIdModWorkshop: {  // G6-P262 (D-489); a dry run in test mode
      std::wstring detail;
      bool ok = StartLevelEditor(g.paths, g.testMode, detail, false, true);
      if (g.testMode) Note(std::wstring(L"mod workshop: ") + (ok ? L"dry run " : L"failed ") + detail);
      SetStatus(ok ? T(L"The Mod Workshop is opening in its own window. \"Use in the game\" there puts your mod into this list.")
                   : T(L"The Mod Workshop could not start: ") + detail, !ok);
      break;
    }
    case kIdLevelEditor3D: {  // G6-P39 (D-295); a dry run in test mode
      std::wstring detail;
      bool ok = StartLevelEditor(g.paths, g.testMode, detail, true);
      if (g.testMode) Note(std::wstring(L"3d level editor: ") + (ok ? L"dry run " : L"failed ") + detail);
      SetStatus(ok ? T(L"The Experimental 3D Level Viewer is opening in its own window. Install its exported mod here, then play.")
                   : T(L"The Experimental 3D Level Viewer could not start: ") + detail, !ok);
      break;
    }
    case kIdModToggle:
      if (i < 0) break;
      ModAction({g.mods[i].enabled ? L"disable" : L"enable", sel}, sel,
                F(g.mods[i].enabled ? T(L"{mod} is now off.") : T(L"{mod} is now on."), {{L"mod", g.mods[i].name}}));
      break;
    case kIdModLists: if (!g.testMode) ModListMenu(); break;  // the test script calls KeepModList and UseModList
    case kIdModUp:
    case kIdModDown:
      if (i < 0) break;
      ModAction({L"move", sel, id == kIdModUp ? L"up" : L"down"}, sel, T(L"The order was changed."));
      break;
    case kIdModRemove:
      if (i < 0) break;
      if (Ask(F(L"Remove {mod}? Game files and saves are kept.", {{L"mod", g.mods[i].name}}), MB_OKCANCEL | MB_ICONQUESTION, IDOK) != IDOK) break;
      ModAction({L"remove", sel}, L"", F(L"{mod} was removed.", {{L"mod", g.mods[i].name}}));
      break;
  }
}

bool ChangeLanguage(const std::wstring& language) {
  if (language == uiLanguage || (language != L"en" && language != L"tr")) return true;
  auto args = EngineArgs(g.paths, L"set-option");
  args.insert(args.end(), {L"--set", g.model.languageKey + L"=" + language});
  if (!g.model.revision.empty()) args.insert(args.end(), {L"--expect-revision", g.model.revision});  // D-139
  std::string output;
  DWORD code = 1;
  if (!RunCapture(g.paths.python, args, output, code) || code != 0) {
    SetStatus(output.find("REFUSED STALE") != std::string::npos
                  ? T(L"The settings were changed elsewhere (for example in the game) after this window opened. Close Settings and open it again.")
                  : T(L"Settings could not be saved. Check folder access and try again."),
              true);
    SendMessageW(g.languageBox, CB_SETCURSEL, uiLanguage == L"tr" ? 1 : 0, 0);
    return false;
  }
  Model fresh;
  std::wstring error;
  if (!LoadModel(g.paths, fresh, error)) {
    SetStatus(T(L"The settings component could not be started."), true);
    return false;
  }
  g.model.language = language;
  g.model.revision = fresh.revision;  // D-139: this window's own write; later saves name it
  // Preserve the form state. Only child controls are rebuilt; no Populate(), save or mod operation.
  int selected = SelectedMod();
  std::wstring selectedId = selected >= 0 ? g.mods[selected].id : L"";
  EndCapture();
  EndPadCapture();
  while (HWND child = GetWindow(g.hwnd, GW_CHILD)) DestroyWindow(child);  // the page host with its controls
  g.host = nullptr;
  g.settingsPage.clear(); g.controlsPage.clear(); g.advancedPage.clear(); g.modsPage.clear(); g.correctionsPage.clear();
  g.correctionsProfile = nullptr;
  g.keyPage.clear(); g.padPage.clear(); g.padGroupTitles.clear();
  g.groupTitle.clear(); g.keyGroupTitles.clear(); g.secondary.clear();
  for (auto& setting : g.model.settings) setting.title = setting.control = setting.helpText = nullptr;
  for (auto& pa : g.model.padActions) pa.text = pa.button = nullptr;
  BuildControls();
  ApplyFonts();
  SetWindowTextW(g.hwnd, T(L"Rayman 3 HD Settings").c_str());
  UpdateBanner();
  ShowKeys();
  ShowPad();
  UpdatePadStatus();
  Show();
  if (g.modsLoaded) ShowMods(selectedId);  // read only; never applies a mod action
  SetStatus(T(L"UI language changed. Unsaved edits are kept."));
  Fit(true);
  SetFocus(g.languageBox);
  InvalidateRect(g.hwnd, nullptr, TRUE);
  return true;
}

void OnCommand(int id, int code) {
  if ((id >= kIdModList && id <= kIdModRemove) || id == kIdLevelEditor || id == kIdLevelEditor3D || id == kIdModWorkshop || id == kIdModLists) { OnModsCommand(id, code); return; }
  if (id >= kIdPrompt && id < kIdPrompt + (int)promptRadios.size() && code == BN_CLICKED) {
    for (const auto& setting : g.model.settings) if (setting.Prompts())
      g.chosen[setting.key] = setting.values[id - kIdPrompt].value;
    Changed(); return;
  }
  if (id >= kIdRadio && id < kIdRadio + 3 && code == BN_CLICKED) { ChooseProfile(id - kIdRadio); return; }
  if (Setting* s = Find(id)) {
    if (s->Toggle() && code == BN_CLICKED) {
      bool on = SendMessageW(s->control, BM_GETCHECK, 0, 0) == BST_CHECKED;
      g.chosen[s->key] = s->values[on ? 1 : 0].value;
      Changed();
    } else if (!s->Toggle() && code == CBN_SELCHANGE) {
      int idx = (int)SendMessageW(s->control, CB_GETCURSEL, 0, 0);
      if (idx >= 0 && idx < (int)s->listed.size()) { g.chosen[s->key] = s->values[s->listed[idx]].value; Changed(); }
    }
    return;
  }
  if (id >= kIdPad && id < kIdPad + (int)g.model.padActions.size()) {  // D-116: a row's button starts its capture
    if (code != BN_CLICKED) return;
    EndCapture();
    if (g.padCapture == id - kIdPad) EndPadCapture(T(L"Controller not changed."));
    else { EndPadCapture(); StartPadCapture(id - kIdPad); }
    return;
  }
  if (id >= kIdKey && id < kIdKey + 2 * (int)g.model.keyInputs.size() && code == BN_CLICKED) {
    EndPadCapture();
    int input = (id - kIdKey) / 2, slot = (id - kIdKey) % 2;
    if (g.captureInput == input && g.captureSlot == slot) { EndCapture(); SetStatus(T(L"Key not changed.")); }
    else StartCapture(input, slot);
    return;
  }
  switch (id) {
    case kIdLanguage:
      if (code == CBN_SELCHANGE) ChangeLanguage(SendMessageW(g.languageBox, CB_GETCURSEL, 0, 0) == 1 ? L"tr" : L"en");
      break;
    case kIdSave: Save(); break;
    case kIdPlay: Play(); break;
    case kIdKeyTab:
    case kIdPadTab:  // D-116: the Controls page's two tabs
      if (code != BN_CLICKED || g.padTabShown == (id == kIdPadTab)) break;
      EndCapture();
      EndPadCapture();
      g.padTabShown = id == kIdPadTab;
      if (g.padTabShown) UpdatePadStatus();
      g.scrollY = 0;
      Fit();
      PadTimers();
      SetFocus(g.padTabShown ? g.padTab : g.keyTab);
      Note(std::wstring(L"tab: ") + (g.padTabShown ? L"controller" : L"keyboard"));
      InvalidateRect(g.hwnd, nullptr, TRUE);
      break;
    case kIdPageSettings:
    case kIdControls:
    case kIdAdvanced:
    case kIdMods:
    case kIdCorrections: {
      if (code != BN_CLICKED) break;
      EndCapture();
      EndPadCapture();
      g.page = id == kIdControls ? Page::Controls : id == kIdAdvanced ? Page::Advanced : id == kIdMods ? Page::Mods
             : id == kIdCorrections ? Page::Corrections : Page::Settings;
      if (g.page == Page::Mods && !g.modsLoaded) ShowMods(L"");
      if (g.page == Page::Controls && g.padTabShown) UpdatePadStatus();
      g.scrollY = 0;
      Fit(true);  // M43: the new page's height around the same centre
      PadTimers();
      {
        // D-161: Corrections: its first check box that can change (Custom), otherwise its own page button.
        HWND corrections = g.correctionsButton;
        for (const auto& s : g.model.settings)
          if (s.Shown() == L"corrections" && IsWindowEnabled(s.control)) { corrections = s.control; break; }
        SetFocus(g.page == Page::Controls ? (g.padTabShown ? g.padTab : g.layoutBox) : g.page == Page::Advanced ? g.folderButton
                 : g.page == Page::Mods ? g.modList : g.page == Page::Corrections ? corrections : g.radios[g.profile]);
      }
      Note(std::wstring(L"page: ") + PageName());
      InvalidateRect(g.hwnd, nullptr, TRUE);
      break;
    }
    case kIdLayout:
      if (code == CBN_SELCHANGE) {
        int idx = (int)SendMessageW(g.layoutBox, CB_GETCURSEL, 0, 0);
        if (idx < 0 || idx >= (int)g.model.layouts.size() || g.model.layouts[idx].key == g.keyLayout) break;
        const KeyLayout& l = g.model.layouts[idx];
        if (KeysDifferFromLayout() && Ask(F(L"Use {layout}? Your changed keys will be replaced.", {{L"layout", T(l.name)}}),
                                          MB_OKCANCEL | MB_ICONQUESTION, IDOK) != IDOK) { ShowKeys(); break; }
        UseLayout(l.key, F(L"{layout} keys are shown.", {{L"layout", T(l.name)}}));
      }
      break;
    case kIdRestoreKeys:
      if (const KeyLayout* l = LayoutByKey(g.keyLayout)) {
        if (!KeysDifferFromLayout()) { SetStatus(F(L"Already using {layout} defaults.", {{L"layout", T(l->name)}})); break; }
        if (Ask(F(L"Restore {layout} keys?", {{L"layout", T(l->name)}}), MB_OKCANCEL | MB_ICONQUESTION, IDOK) == IDOK)
          UseLayout(l->key, F(L"{layout} keys restored.", {{L"layout", T(l->name)}}));
      }
      break;
    case kIdRestorePad:  // D-115
      EndPadCapture();
      if (PadIsOriginal() && PadTuneIsDefault()) { SetStatus(T(L"The controller already uses its default buttons.")); break; }
      if (Ask(T(L"Restore the controller's default buttons, triggers and sticks?"), MB_OKCANCEL | MB_ICONQUESTION, IDOK) == IDOK) {
        for (const auto& b : g.model.padButtons) g.pad[b.id] = b.id;
        for (const auto& s : g.model.settings) if (s.Shown() == L"pad") g.chosen[s.key] = s.vanilla;  // G6-P205
        Show();
        PadChanged(T(L"Controller defaults restored."));
      }
      break;
    case kIdEarlierSaves: {  // G6-P270 (D-497); a dry run in test mode
      std::wstring detail;
      bool ok = StartLevelEditor(g.paths, g.testMode, detail, false, false, true);
      if (g.testMode) Note(std::wstring(L"earlier saves: ") + (ok ? L"dry run " : L"failed ") + detail);
      SetStatus(ok ? T(L"Earlier Saves is opening in its own window.") : T(L"Earlier Saves could not start: ") + detail, !ok);
      break;
    }
    case kIdSlower: ForSlowerComputer(); break;
    case kIdSettingsFile: {  // G6-P276; the test script calls SettingsFile itself
      if (g.testMode) break;
      HMENU menu = CreatePopupMenu();
      AppendMenuW(menu, MF_STRING, 1, T(L"&Save my settings to a file...").c_str());
      AppendMenuW(menu, MF_STRING, 2, T(L"&Use settings from a file...").c_str());
      RECT r;
      GetWindowRect(g.settingsFileButton, &r);
      const int choice = TrackPopupMenu(menu, TPM_RETURNCMD | TPM_NONOTIFY, r.left, r.bottom, 0, g.hwnd, nullptr);
      DestroyMenu(menu);
      if (choice) SettingsFile(choice == 1, PickSettingsFile(choice == 1));
      break;
    }
    case kIdFolder:
      if (g.testMode) Note(L"folder: not opened in test mode");
      else ShellExecuteW(g.hwnd, L"open", g.model.home.c_str(), nullptr, nullptr, SW_SHOWNORMAL);
      break;
    case IDCANCEL: if (ConfirmClose()) DestroyWindow(g.hwnd); break;
  }
}

LRESULT CALLBACK WndProc(HWND h, UINT msg, WPARAM wp, LPARAM lp) {
  switch (msg) {
    case WM_COMMAND: OnCommand(LOWORD(wp), HIWORD(wp)); return 0;
    case WM_HSCROLL:  // D-108: a slider moved (keyboard, mouse or the UI test's set)
      if (lp) if (Setting* s = Find(GetDlgCtrlID((HWND)lp))) if (s->valueSlider) {  // G6-P199 (D-421)
        int idx = (int)SendMessageW(s->control, TBM_GETPOS, 0, 0);
        if (idx >= 0 && idx < (int)s->listed.size() && g.chosen[s->key] != s->values[s->listed[idx]].value) {
          g.chosen[s->key] = s->values[s->listed[idx]].value;
          Changed();
        }
        return 0;
      }
      if (lp) if (Setting* s = Find(GetDlgCtrlID((HWND)lp))) if (s->slider) {
        int idx = (int)SendMessageW(s->control, TBM_GETPOS, 0, 0);
        if (idx >= 0 && idx < (int)s->values.size() && g.chosen[s->key] != s->values[idx].value) {
          g.chosen[s->key] = s->values[idx].value;
          Changed();
        }
        return 0;
      }
      break;
    case DM_GETDEFID: return MAKELONG(kIdPlay, DC_HASDEFID);
    case WM_CTLCOLORSTATIC:
    case WM_CTLCOLORBTN: {
      HDC dc = (HDC)wp;
      HWND c = (HWND)lp;
      SetBkMode(dc, TRANSPARENT);
      COLORREF text = GetSysColor(COLOR_WINDOWTEXT);
      HIGHCONTRASTW hc{sizeof hc};
      bool contrast = SystemParametersInfoW(SPI_GETHIGHCONTRAST, sizeof hc, &hc, 0) && (hc.dwFlags & HCF_HIGHCONTRASTON);
      if (std::find(g.secondary.begin(), g.secondary.end(), c) != g.secondary.end()) text = GetSysColor(COLOR_GRAYTEXT);
      if (!contrast && ((c == g.banner && g.bannerError) || (c == g.status && g.statusError))) text = RGB(168, 0, 0);
      if (!IsWindowEnabled(c)) text = GetSysColor(COLOR_GRAYTEXT);
      SetTextColor(dc, text);
      if (c == g.modDetail) { SetBkMode(dc, OPAQUE); SetBkColor(dc, GetSysColor(COLOR_WINDOW)); }  // M43: it scrolls
      return (LRESULT)g.background;
    }
    case WM_DPICHANGED: {
      if (g.forcedDpi) return 0;
      g.dpi = HIWORD(wp);
      CreateFonts();
      ApplyFonts();
      const RECT* r = (const RECT*)lp;
      g.fitting = true;  // D-116: the system's size for the new DPI is not a person's resize
      SetWindowPos(h, nullptr, r->left, r->top, r->right - r->left, r->bottom - r->top, SWP_NOZORDER | SWP_NOACTIVATE);
      g.fitting = false;
      g.anchor = {(r->left + r->right) / 2, (r->top + r->bottom) / 2};  // M43: the system's place for the new DPI
      Fit(true);
      RedrawWindow(h, nullptr, nullptr, RDW_INVALIDATE | RDW_ERASE | RDW_ALLCHILDREN);  // M42: no stale strip
      return 0;
    }
    case WM_EXITSIZEMOVE: {  // M43: a person moved the window: page changes keep it centred where they put it
      RECT wr;
      GetWindowRect(h, &wr);
      if (EqualRect(&wr, &g.placed)) return 0;  // not moved: a clamped page must not shift the anchor
      g.placed = wr;
      g.anchor = {(wr.left + wr.right) / 2, (wr.top + wr.bottom) / 2};
      g.userPlaced = true;
      Note(L"moved: anchor " + std::to_wstring(g.anchor.x) + L"," + std::to_wstring(g.anchor.y));
      return 0;
    }
    case WM_VSCROLL:
    case WM_MOUSEWHEEL: {
      RECT client;
      GetClientRect(h, &client);
      int y = g.scrollY, page = client.bottom, maxY = std::max(0, g.contentHeight - page);
      if (msg == WM_MOUSEWHEEL) y -= GET_WHEEL_DELTA_WPARAM(wp) * S(40) / WHEEL_DELTA;
      else switch (LOWORD(wp)) {
        case SB_LINEUP: y -= S(30); break;
        case SB_LINEDOWN: y += S(30); break;
        case SB_PAGEUP: y -= page; break;
        case SB_PAGEDOWN: y += page; break;
        case SB_THUMBTRACK: case SB_THUMBPOSITION: y = HIWORD(wp); break;
      }
      SetScroll(std::max(0, std::min(y, maxY)));
      return 0;
    }
    case WM_SIZING: {  // D-116: only the height changes; the width is the page's
      RECT* r = (RECT*)lp;
      RECT cur;
      GetWindowRect(h, &cur);
      r->left = cur.left, r->right = cur.right;
      if (r->bottom - r->top < S(360)) {
        if (wp == WMSZ_TOP || wp == WMSZ_TOPLEFT || wp == WMSZ_TOPRIGHT) r->top = r->bottom - S(360);
        else r->bottom = r->top + S(360);
      }
      return TRUE;
    }
    case WM_SIZE:  // D-116: a height the person chose stays the most the window takes (0: the whole page again)
      if (!g.fitting && g.hwnd && wp == SIZE_RESTORED) {
        RECT wr;
        GetWindowRect(h, &wr);
        g.userHeight = wr.bottom - wr.top >= g.naturalHeight ? 0 : wr.bottom - wr.top;
        Fit();
      }
      return 0;
    case WM_INPUT:  // D-116: a controller report, only while a capture has registered for it
      PadRawInput((HRAWINPUT)lp);
      break;
    case WM_TIMER:
      if (wp == kTimerPadPoll) PadTick();
      else if (wp == kTimerPadStatus) {
        if (GetForegroundWindow() == g.hwnd) UpdatePadStatus();
        else PadTimers();  // not in front: no reading at all (the timer stops until the window is activated again)
      }
      return 0;
    case WM_ACTIVATE:
      if (LOWORD(wp) == WA_INACTIVE) {
        HWND f = GetFocus();
        if (f && IsChild(h, f)) g.lastFocus = f;
        if (g.captureInput >= 0) { EndCapture(); SetStatus(T(L"Key not changed.")); }  // M32: no capture without focus
        EndPadCapture(T(L"Controller not changed: the window lost focus."));  // D-116: likewise
      } else if (g.page == Page::Controls && g.padTabShown) {
        UpdatePadStatus();
      }
      PadTimers();
      return 0;
    case WM_CONTEXTMENU: {  // M32: right-click on a key button removes that key
      int id = GetDlgCtrlID((HWND)wp);
      if (id >= kIdKey && id < kIdKey + 2 * (int)g.model.keyInputs.size()) { EndCapture(); ClearKey((id - kIdKey) / 2, (id - kIdKey) % 2); return 0; }
      break;
    }
    case WM_SETFOCUS: SetFocus(g.lastFocus && IsWindow(g.lastFocus) ? g.lastFocus : g.radios[g.profile]); return 0;
    case WM_CLOSE: if (ConfirmClose()) DestroyWindow(h); return 0;
    case WM_DESTROY: if (!g.testMode) PostQuitMessage(0); return 0;  // the UI test drives its own pump
  }
  return DefWindowProcW(h, msg, wp, lp);
}

// D-116: the page host passes on what its controls send their parent (commands, colours, the slider, the context
// menu) and the wheel, so the window handles them as when the controls were its own.
LRESULT CALLBACK HostProc(HWND h, UINT msg, WPARAM wp, LPARAM lp) {
  switch (msg) {
    case WM_COMMAND: case WM_NOTIFY: case WM_HSCROLL: case WM_CONTEXTMENU: case WM_MOUSEWHEEL:
    case WM_CTLCOLORSTATIC: case WM_CTLCOLORBTN: case WM_CTLCOLOREDIT: case WM_CTLCOLORLISTBOX:
      return g.hwnd ? SendMessageW(g.hwnd, msg, wp, lp) : 0;
  }
  return DefWindowProcW(h, msg, wp, lp);
}

bool CreateUi(HINSTANCE inst) {
  INITCOMMONCONTROLSEX icc{sizeof icc, ICC_STANDARD_CLASSES | ICC_WIN95_CLASSES};
  InitCommonControlsEx(&icc);
  g.background = GetSysColorBrush(COLOR_WINDOW);
  g.icon = LoadAppIcon(inst, SM_CXICON);
  WNDCLASSEXW wc{sizeof wc};
  wc.lpfnWndProc = WndProc;
  wc.hInstance = inst;
  wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
  wc.hbrBackground = g.background;
  wc.lpszClassName = kWindowClass;
  wc.hIcon = g.icon;
  wc.hIconSm = LoadAppIcon(inst, SM_CXSMICON);
  RegisterClassExW(&wc);
  WNDCLASSEXW hc{sizeof hc};  // D-116: the page host: its controls' notifications go to the window as before
  hc.lpfnWndProc = HostProc;
  hc.hInstance = inst;
  hc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
  hc.hbrBackground = g.background;
  hc.lpszClassName = kHostClass;
  RegisterClassExW(&hc);
  g.hwnd = CreateWindowExW(WS_EX_CONTROLPARENT, kWindowClass, T(L"Rayman 3 HD Settings").c_str(),
                           WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX | WS_THICKFRAME | WS_CLIPCHILDREN,
                           CW_USEDEFAULT, CW_USEDEFAULT, 800, 600, nullptr, nullptr, inst, nullptr);
  if (!g.hwnd) return false;
  using Fn = UINT(WINAPI*)(HWND);
  auto dpiFor = (Fn)GetProcAddress(GetModuleHandleW(L"user32.dll"), "GetDpiForWindow");
  g.dpi = g.forcedDpi ? g.forcedDpi : dpiFor ? dpiFor(g.hwnd) : 96;
  CreateFonts();
  BuildControls();
  ApplyFonts();
  Populate();
  // Centre on the work area of the monitor the window opened on (M43: the anchor every page change keeps).
  CentreAnchor();
  Fit(true);
  SetText(g.status, L"");
  return true;
}

// D-116: keyboard navigation onto a control of a scrolled page brings it into view.
void FollowFocus() {
  static HWND last = nullptr;
  HWND f = GetFocus();
  if (f != last) { last = f; if (f && IsChild(g.hwnd, f)) EnsureVisible(f); }
}

int RunUi(HINSTANCE inst) {
  if (!CreateUi(inst)) return 1;
  ShowWindow(g.hwnd, SW_SHOWNORMAL);
  SetFocus(g.radios[g.profile]);
  MSG msg;
  while (GetMessageW(&msg, nullptr, 0, 0) > 0) {
    if (CaptureFilter(msg)) continue;  // M32: the key capture sees keys before the dialog manager
    if (!IsDialogMessageW(g.hwnd, &msg)) {
      TranslateMessage(&msg);
      DispatchMessageW(&msg);
    }
    FollowFocus();
  }
  return 0;
}

// ------------------------------------------------------------------------------------------------ UI test --

void Pump() {
  MSG msg;
  while (PeekMessageW(&msg, nullptr, 0, 0, PM_REMOVE)) {
    if (msg.message == WM_QUIT) continue;
    if (CaptureFilter(msg)) continue;
    if (!IsWindow(g.hwnd) || !IsDialogMessageW(g.hwnd, &msg)) { TranslateMessage(&msg); DispatchMessageW(&msg); }
  }
  if (IsWindow(g.hwnd)) FollowFocus();
}

bool SaveBmp(const std::wstring& path) {
  RECT c;
  GetClientRect(g.hwnd, &c);
  int w = c.right, h = c.bottom;
  HDC wdc = GetDC(g.hwnd);
  HDC dc = CreateCompatibleDC(wdc);
  BITMAPINFO bi{};
  bi.bmiHeader = {sizeof(BITMAPINFOHEADER), w, h, 1, 24, BI_RGB};
  void* bits = nullptr;
  HBITMAP bmp = CreateDIBSection(wdc, &bi, DIB_RGB_COLORS, &bits, nullptr, 0);
  HGDIOBJ old = SelectObject(dc, bmp);
  PrintWindow(g.hwnd, dc, PW_CLIENTONLY);
  GdiFlush();
  SelectObject(dc, old);
  DWORD stride = ((DWORD)w * 3 + 3) & ~3u, size = stride * h;
  BITMAPFILEHEADER fh{0x4D42, (DWORD)(sizeof fh + sizeof bi.bmiHeader + size), 0, 0, (DWORD)(sizeof fh + sizeof bi.bmiHeader)};
  HANDLE f = CreateFileW(path.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_ALWAYS, 0, nullptr);
  bool ok = f != INVALID_HANDLE_VALUE;
  if (ok) {
    DWORD n;
    ok = WriteFile(f, &fh, sizeof fh, &n, nullptr) && WriteFile(f, &bi.bmiHeader, sizeof bi.bmiHeader, &n, nullptr)
         && WriteFile(f, bits, size, &n, nullptr);
    CloseHandle(f);
  }
  DeleteObject(bmp);
  DeleteDC(dc);
  ReleaseDC(g.hwnd, wdc);
  return ok;
}

std::wstring StateDump() {
  std::wstring s = L"profile=" + std::wstring(PresetKey(g.profile)) + L"\n";
  s += L"ui_language=" + uiLanguage + L"\n";
  for (const auto& setting : g.model.settings) if (setting.Prompts()) {
    for (size_t i = 0; i < promptRadios.size(); ++i)
      s += L"prompt_radio." + setting.values[i].value + L"=" +
           std::to_wstring(SendMessageW(promptRadios[i], BM_GETCHECK, 0, 0)) + L"\n";
    RECT a{}, b{}, c{};
    GetWindowRect(setting.title, &a); GetWindowRect(g.profileHint, &b); GetWindowRect(g.radios[0], &c);
    s += L"prompt_below_profile=" + std::to_wstring(a.top >= b.bottom && a.left == c.left) + L"\n";
  }
  ModRow sample; sample.state = L"active";
  s += L"mod_state.active=" + ModState(sample) + L"\n";
  sample.shadowed = 1;
  s += L"mod_state.partial=" + ModState(sample) + L"\n";
  sample.state = L"disabled";
  s += L"mod_state.off=" + ModState(sample) + L"\n";
  sample.state = L"invalid"; sample.code = L"BAD_MANIFEST";
  s += L"mod_state.invalid=" + ModState(sample) + L"\n";
  s += L"mod_gameplay.tag=" + GameplayTag() + L"\n";
  s += L"mod_gameplay.warning=" + GameplayWarning() + L"\n";

  wchar_t windowTitle[512]; GetWindowTextW(g.hwnd, windowTitle, 512);
  s += L"window_title=" + std::wstring(windowTitle) + L"\n";
  wchar_t languageLabel[128]; GetWindowTextW(g.languageTitle, languageLabel, 128);
  s += L"interface_language_label=" + std::wstring(languageLabel) + L"\n";
  s += L"interface_language_visible=" + std::to_wstring(IsWindowVisible(g.languageBox) != 0) + L"\n";
  s += L"version_visible=" + std::to_wstring(IsWindowVisible(g.versionText) != 0) + L"\n";
  s += L"interface_language_options=";
  int languageCount = (int)SendMessageW(g.languageBox, CB_GETCOUNT, 0, 0);
  for (int i = 0; i < languageCount; ++i) {
    wchar_t option[128] = {};
    SendMessageW(g.languageBox, CB_GETLBTEXT, i, (LPARAM)option);
    s += (i ? L"," : L"") + std::wstring(option);
  }
  s += L"\n";
  int headerClipped = 0;
  HDC headerDc = GetDC(g.hwnd);
  HGDIOBJ headerFont = SelectObject(headerDc, g.body);
  const wchar_t glyphs[] = L"ğĞşŞıİçÇöÖüÜ";
  WORD glyphIndices[12] = {};
  bool glyphsOk = GetGlyphIndicesW(headerDc, glyphs, 12, glyphIndices, GGI_MARK_NONEXISTING_GLYPHS) != GDI_ERROR;
  for (WORD glyph : glyphIndices) glyphsOk = glyphsOk && glyph != 0xFFFF;
  s += L"turkish_glyphs=" + std::to_wstring(glyphsOk) + L"\n";
  for (HWND label : {g.languageTitle, g.versionText}) {
    wchar_t text[512]; GetWindowTextW(label, text, 512);
    RECT area; GetClientRect(label, &area);
    SIZE measured; GetTextExtentPoint32W(headerDc, text, (int)wcslen(text), &measured);
    if (measured.cx > area.right || measured.cy > area.bottom) ++headerClipped;
  }
  SelectObject(headerDc, headerFont); ReleaseDC(g.hwnd, headerDc);
  s += L"header_clipped=" + std::to_wstring(headerClipped) + L"\n";
  EnumChildWindows(g.hwnd, [](HWND h, LPARAM value) -> BOOL {
    if (!IsWindowVisible(h)) return TRUE;
    wchar_t text[4096]; GetWindowTextW(h, text, 4096);
    auto* result = (std::wstring*)value;
    std::wstring caption(text);
    std::replace(caption.begin(), caption.end(), L'\n', L' ');
    std::replace(caption.begin(), caption.end(), L'\r', L' ');
    *result += L"visible." + std::to_wstring(GetDlgCtrlID(h)) + L"=" + caption + L"\n";
    return TRUE;
  }, (LPARAM)&s);

  s += L"custom_base=" + g.customBase + L"\n";
  s += L"dirty=" + std::to_wstring(g.dirty) + L"\n";
  s += L"save_enabled=" + std::to_wstring(IsWindowEnabled(g.saveButton) != 0) + L"\n";
  s += L"play_enabled=" + std::to_wstring(IsWindowEnabled(g.playButton) != 0) + L"\n";
  for (const auto& st : g.model.settings)
    s += L"setting." + st.key + L"=" + g.chosen[st.key] + L" enabled=" + std::to_wstring(IsWindowEnabled(st.control) != 0) + L"\n";
  for (const auto& st : g.model.settings) {  // G6-P199 (D-421): a drop-down as it shows: offered range and selection
    if (st.listed.empty() || (st.narrowKey.empty() && !st.OnPadTab())) continue;
    wchar_t shownText[256] = {};
    if (st.valueSlider) {  // the value at the bar's position
      size_t pos = (size_t)SendMessageW(st.control, TBM_GETPOS, 0, 0);
      if (pos < st.listed.size()) wcsncpy_s(shownText, T(st.values[st.listed[pos]].label).c_str(), _TRUNCATE);
    } else {
      int sel = (int)SendMessageW(st.control, CB_GETCURSEL, 0, 0);
      if (sel >= 0) SendMessageW(st.control, CB_GETLBTEXT, sel, (LPARAM)shownText);
    }
    s += L"list." + st.key + L"=first=" + st.values[st.listed.front()].value + L" last=" +
         st.values[st.listed.back()].value + L" count=" + std::to_wstring(st.listed.size()) + L" shown=" + shownText + L"\n";
  }
  for (const auto& st : g.model.settings) {  // G6-P199 (D-421): a value slider as it shows: bar, box, unit
    if (!st.valueSlider) continue;
    wchar_t box[64] = {}, unit[64] = {};
    GetWindowTextW(st.entry, box, 64);
    GetWindowTextW(st.valueText, unit, 64);
    s += L"valueslider." + st.key + L"=pos=" + std::to_wstring(SendMessageW(st.control, TBM_GETPOS, 0, 0)) + L" min=" +
         std::to_wstring(SendMessageW(st.control, TBM_GETRANGEMIN, 0, 0)) + L" max=" +
         std::to_wstring(SendMessageW(st.control, TBM_GETRANGEMAX, 0, 0)) + L" enabled=" +
         std::to_wstring(IsWindowEnabled(st.control) != 0) + L"," + std::to_wstring(IsWindowEnabled(st.entry) != 0) +
         L" focus=" + (GetFocus() == st.entry ? L"entry" : GetFocus() == st.control ? L"bar" : L"other") +
         L" box=" + box + L" unit=" + unit + L"\n";
  }
  for (const auto& st : g.model.settings) {  // G6-P199 (D-424): a forced check box as it shows
    if (st.forcedValue.empty()) continue;
    TTTOOLINFOW ti{sizeof ti};
    ti.hwnd = GetParent(st.control);
    ti.uId = (UINT_PTR)st.control ^ 0x5A5A;
    bool tool = g.tooltip && SendMessageW(g.tooltip, TTM_GETTOOLINFOW, 0, (LPARAM)&ti);
    RECT box{};
    GetWindowRect(st.control, &box);
    MapWindowPoints(nullptr, ti.hwnd, (POINT*)&box, 2);
    s += L"forced." + st.key + L"=forced=" + std::to_wstring(Forced(st)) + L" chosen=" + g.chosen[st.key] +
         L" checked=" + std::to_wstring(SendMessageW(st.control, BM_GETCHECK, 0, 0) == BST_CHECKED) + L" enabled=" +
         std::to_wstring(IsWindowEnabled(st.control) != 0) + L" tip_rect=" +
         std::to_wstring(tool && EqualRect(&ti.rect, &box)) + L"\n";
  }
  for (const auto& [key, text] : g.tips) {  // G6-P199 (D-421): the hover help registered, per setting
    int tools = g.tooltip ? (int)SendMessageW(g.tooltip, TTM_GETTOOLCOUNT, 0, 0) : 0;
    s += L"tooltip." + key + L"=tools=" + std::to_wstring(tools) + L" " + text + L"\n";
  }
  wchar_t buf[4096];
  for (const auto& st : g.model.settings) {  // D-108: a slider as it shows: bar position, label and value text
    if (!st.slider) continue;
    wchar_t label[256] = {}, value[64] = {};
    GetWindowTextW(st.title, label, 256);
    GetWindowTextW(st.valueText, value, 64);
    s += L"slider." + st.key + L"=pos=" + std::to_wstring(SendMessageW(st.control, TBM_GETPOS, 0, 0)) + L" max=" +
         std::to_wstring(SendMessageW(st.control, TBM_GETRANGEMAX, 0, 0)) + L" visible=" +
         std::to_wstring(IsWindowVisible(st.control) != 0) + L" value=" + value + L" label=" + label + L"\n";
  }
  // M32: the Controls page as its controls show it (button captions read back from the window, not the model).
  s += std::wstring(L"page=") + PageName() + L"\n";
  // M33: the Mods page as its controls show it.
  s += L"mods_visible=" + std::to_wstring(IsWindowVisible(g.modList) != 0) + L" mods_count=" +
       std::to_wstring(SendMessageW(g.modList, LB_GETCOUNT, 0, 0)) + L" mods_selected=" +
       std::to_wstring(SendMessageW(g.modList, LB_GETCURSEL, 0, 0)) + L"\n";
  for (int i = 0; i < (int)SendMessageW(g.modList, LB_GETCOUNT, 0, 0); ++i) {
    SendMessageW(g.modList, LB_GETTEXT, i, (LPARAM)buf);
    s += L"mod_item." + std::to_wstring(i) + L"=" + buf + L"\n";
  }
  for (const auto& m : g.mods) s += L"mod." + m.id + L"=" + (m.enabled ? L"on " : L"off ") + m.state + L" " + m.code + L"\n";
  {
    std::wstring d((size_t)GetWindowTextLengthW(g.modDetail) + 1, L'\0');  // M43: a description may exceed buf
    d.resize((size_t)GetWindowTextW(g.modDetail, d.data(), (int)d.size()));
    d.erase(std::remove(d.begin(), d.end(), L'\r'), d.end());
    std::replace(d.begin(), d.end(), L'\n', L' ');
    s += L"mod_detail=" + d + L"\n";
    // M43: the box shows its text whole or scrolls to its end: its lines, the lines that fit, its scroll range
    RECT box;
    SendMessageW(g.modDetail, EM_GETRECT, 0, (LPARAM)&box);
    int lines = (int)SendMessageW(g.modDetail, EM_GETLINECOUNT, 0, 0);
    int fit = (box.bottom - box.top) / std::max(1, LineHeight(g.body));
    SCROLLINFO si{sizeof si, SIF_ALL};
    bool bar = GetScrollInfo(g.modDetail, SB_VERT, &si) != 0;
    s += L"mod_detail_box=lines=" + std::to_wstring(lines) + L" fit=" + std::to_wstring(fit) + L" scroll_max=" +
         std::to_wstring(bar ? si.nMax : -1) + L" scroll_page=" + std::to_wstring(bar ? (int)si.nPage : -1) + L"\n";
    GetWindowTextW(g.modToggle, buf, (int)std::size(buf));
    s += L"mod_toggle=" + std::wstring(buf) + L" enabled=" + std::to_wstring(IsWindowEnabled(g.modToggle) != 0) + L"\n";
  }
  s += L"settings_columns=" + std::to_wstring(g.settingsLeft) + L"," + std::to_wstring(g.settingsRight) + L"\n";
  // D-151: the Settings page's keyboard order as Tab walks it (enabled, visible controls): profile, then setting keys.
  // D-161: the same for the Corrections page.
  if (g.page == Page::Settings || g.page == Page::Corrections) {
    std::wstring order, last;
    HWND first = GetNextDlgTabItem(g.host, nullptr, FALSE), h = first;
    for (int n = 0; h && n < 200; ++n) {
      std::wstring name;
      for (int i = 0; i < 3; ++i) if (h == g.radios[i]) name = L"profile";
      for (const auto& st : g.model.settings) if (h == st.control) name = st.key;
      for (const auto& st : g.model.settings) if (st.entry && h == st.entry) name = st.key + L"_entry";
      if (!name.empty() && name != last) { order += (order.empty() ? L"" : L",") + name; last = name; }
      h = GetNextDlgTabItem(g.host, h, FALSE);
      if (h == first) break;
    }
    s += std::wstring(g.page == Page::Settings ? L"settings" : L"corrections") + L"_tab_order=" + order + L"\n";
  }
  {  // D-161: the Corrections page's profile line and the control holding the focus (a setting key, or its caption)
    wchar_t line[512] = {};
    if (g.correctionsProfile) GetWindowTextW(g.correctionsProfile, line, 512);
    s += std::wstring(L"corrections_profile=") + line + L"\n";
    HWND f = GetFocus();
    std::wstring name;
    for (const auto& st : g.model.settings) if (f && f == st.control) name = st.key;
    if (name.empty() && f) { wchar_t cap[256] = {}; GetWindowTextW(f, cap, 256); name = cap; }
    s += L"focus=" + name + L"\n";
  }
  s += L"key_layout=" + g.keyLayout + L"\n";
  s += L"key_capture=" + (g.captureInput >= 0 ? g.model.keyInputs[g.captureInput].id + L"." + std::to_wstring(g.captureSlot) : L"") + L"\n";
  s += L"key_rows=" + std::to_wstring(g.model.keyInputs.size()) + L"\n";
  int shownRows = 0;
  for (const auto& in : g.model.keyInputs) {
    std::wstring caps;
    for (int b = 0; b < 2; ++b) { GetWindowTextW(in.button[b], buf, (int)std::size(buf)); caps += (b ? L"|" : L"") + std::wstring(buf); }
    GetWindowTextW(in.text, buf, (int)std::size(buf));
    bool vis = IsWindowVisible(in.button[0]) != 0;
    shownRows += vis;
    s += L"key." + in.id + L"=" + g.keys[in.id][0] + L"," + g.keys[in.id][1] + L" caption=" + caps + L" visible=" +
         std::to_wstring(vis) + L" action=" + buf + L"\n";
  }
  s += L"key_rows_shown=" + std::to_wstring(shownRows) + L"\n";
  // D-115 / D-116: the controller tab as the page shows it (button captions read back from the window).
  s += L"pad_state=" + g.model.padState + L"\n";
  s += std::wstring(L"tab=") + (g.padTabShown ? L"controller" : L"keyboard") + L"\n";
  s += L"pad_capture=" + (g.padCapture >= 0 ? g.model.padActions[g.padCapture].id : L"") + L" raw_registered=" +
       std::to_wstring(g.rawRegistered) + L"\n";
  GetWindowTextW(g.padStatus, buf, (int)std::size(buf));
  s += L"pad_status=" + std::wstring(buf) + L"\n";
  int padShown = 0;
  for (const auto& pa : g.model.padActions) {
    GetWindowTextW(pa.button, buf, (int)std::size(buf));
    std::wstring caption = buf;
    GetWindowTextW(pa.text, buf, (int)std::size(buf));
    bool vis = IsWindowVisible(pa.button) != 0;
    padShown += vis;
    s += L"pad." + pa.id + L"=" + g.pad[pa.id] + L" caption=" + caption + L" visible=" + std::to_wstring(vis) +
         L" action=" + buf + L"\n";
  }
  for (const auto& b : g.model.padButtons) s += L"pad_map." + b.id + L"=" + g.pad[b.id] + L"\n";
  s += L"pad_rows_shown=" + std::to_wstring(padShown) + L"\n";
  s += L"layout_text=\n";  // Fixed layout summaries are no longer shown; current bindings are in the table.
  GetWindowTextW(g.controlsNote, buf, (int)std::size(buf));
  s += L"controls_note=" + std::wstring(buf) + L"\n";
  s += L"advanced_visible=" + std::to_wstring(IsWindowVisible(g.folderButton) != 0) + L"\n";
  s += L"page_buttons=" + std::to_wstring(SendMessageW(g.settingsButton, BM_GETCHECK, 0, 0) == BST_CHECKED) +
       std::to_wstring(SendMessageW(g.controlsButton, BM_GETCHECK, 0, 0) == BST_CHECKED) +
       std::to_wstring(SendMessageW(g.advancedButton, BM_GETCHECK, 0, 0) == BST_CHECKED) +
       std::to_wstring(SendMessageW(g.modsButton, BM_GETCHECK, 0, 0) == BST_CHECKED) +
       std::to_wstring(SendMessageW(g.correctionsButton, BM_GETCHECK, 0, 0) == BST_CHECKED) + L"\n";  // D-161: fifth
  s += L"tab_buttons=" + std::to_wstring(SendMessageW(g.keyTab, BM_GETCHECK, 0, 0) == BST_CHECKED) +
       std::to_wstring(SendMessageW(g.padTab, BM_GETCHECK, 0, 0) == BST_CHECKED) + L"\n";
  GetWindowTextW(g.banner, buf, (int)std::size(buf));
  std::wstring b = buf;
  std::replace(b.begin(), b.end(), L'\n', L' ');
  s += L"banner=" + b + L"\n";
  GetWindowTextW(g.status, buf, (int)std::size(buf));
  b = buf;
  std::replace(b.begin(), b.end(), L'\n', L' ');
  s += L"status=" + b + L"\n";
  RECT r;
  GetClientRect(g.hwnd, &r);
  s += L"client=" + std::to_wstring(r.right) + L"x" + std::to_wstring(r.bottom) + L" dpi=" + std::to_wstring(g.dpi) + L"\n";
  {  // M43 (D-080): the window against its work area (screen pixels)
    RECT wr, wa = WorkArea();
    GetWindowRect(g.hwnd, &wr);
    auto rc = [](const RECT& q) { return std::to_wstring(q.left) + L"," + std::to_wstring(q.top) + L"," +
                                         std::to_wstring(q.right) + L"," + std::to_wstring(q.bottom); };
    s += L"window=" + rc(wr) + L" work=" + rc(wa) + L" centre=" + std::to_wstring((wr.left + wr.right) / 2) + L"," +
         std::to_wstring((wr.top + wr.bottom) / 2) + L" anchor=" + std::to_wstring(g.anchor.x) + L"," +
         std::to_wstring(g.anchor.y) + L" user_placed=" + std::to_wstring(g.userPlaced) + L" scroll=" +
         std::to_wstring((GetWindowLongPtrW(g.hwnd, GWL_STYLE) & WS_VSCROLL) != 0) + L"\n";
  }
  // Every visible control inside the page and not overlapping a sibling of the same column.
  std::vector<RECT> rects;
  EnumChildWindows(g.hwnd, [](HWND c, LPARAM p) -> BOOL {
    auto* v = (std::vector<RECT>*)p;
    if (c == g.host || (GetParent(c) != g.hwnd && GetParent(c) != g.host)) return TRUE;  // a control's own parts
    RECT rc;
    GetWindowRect(c, &rc);
    MapWindowPoints(nullptr, g.hwnd, (POINT*)&rc, 2);
    wchar_t cls[32];
    GetClassNameW(c, cls, 32);
    if (_wcsicmp(cls, WC_COMBOBOXW) == 0) { COMBOBOXINFO ci{sizeof ci}; GetComboBoxInfo(c, &ci); rc.bottom = rc.top + (ci.rcItem.bottom + 3); }
    // D-116: a page control scrolled partly out of the page host counts only for the part that shows
    if (GetParent(c) == g.host && (GetWindowLongPtrW(g.hwnd, GWL_STYLE) & WS_VSCROLL)) {
      rc.top = std::max<LONG>(rc.top, g.viewTop);
      rc.bottom = std::min<LONG>(rc.bottom, g.viewBottom);
      if (rc.bottom <= rc.top) return TRUE;
    }
    if (IsWindowVisible(c)) v->push_back(rc);
    return TRUE;
  }, (LPARAM)&rects);
  int overlaps = 0, out = 0;
  for (size_t i = 0; i < rects.size(); ++i) {
    // Inside the page (the client width, the content height at the scroll position): a page that scrolls is
    // checked whole, on a 1080p screen as on a 1440p one (M33; D-082).
    if (rects[i].right > r.right || rects[i].bottom > std::max<LONG>(r.bottom, g.contentHeight - g.scrollY) ||
        rects[i].left < 0 || rects[i].top < -g.scrollY) ++out;
    for (size_t j = i + 1; j < rects.size(); ++j) {
      RECT x;
      if (IntersectRect(&x, &rects[i], &rects[j]) && (x.bottom - x.top) > 1 && (x.right - x.left) > 1) ++overlaps;
    }
  }
  s += L"controls=" + std::to_wstring(rects.size()) + L" overlaps=" + std::to_wstring(overlaps) + L" outside=" + std::to_wstring(out) + L"\n";
  {  // D-116: the button row and Restore in view (inside the client area, not cut); the visible band; clipped text
    auto inView = [&](HWND c) {
      RECT q;
      GetWindowRect(c, &q);
      MapWindowPoints(nullptr, g.hwnd, (POINT*)&q, 2);
      bool cut = GetParent(c) == g.host && (q.top < g.viewTop || q.bottom > g.viewBottom);
      return IsWindowVisible(c) && !cut && q.top >= 0 && q.bottom <= r.bottom ? 1 : 0;
    };
    HWND restore = g.page == Page::Controls ? (g.padTabShown ? g.padRestore : g.restoreKeys) : nullptr;
    s += L"in_view=save:" + std::to_wstring(inView(g.saveButton)) + L" play:" + std::to_wstring(inView(g.playButton)) +
         L" close:" + std::to_wstring(inView(g.closeButton)) + L" restore:" +
         (restore ? std::to_wstring(inView(restore)) : std::wstring(L"-")) + L" band=" + std::to_wstring(g.viewTop) +
         L"," + std::to_wstring(g.viewBottom) + L" content=" + std::to_wstring(g.contentHeight) + L" scroll_y=" +
         std::to_wstring(g.scrollY) + L"\n";
    // Text that does not fit its control: a push button's one line wider than it, a static's wrapped text taller.
    int textClipped = 0;
    std::wstring which;
    std::vector<HWND> checked = PageList();  // D-161: and the page buttons, whose captions grow with the language
    checked.insert(checked.end(), {g.settingsButton, g.correctionsButton, g.controlsButton, g.advancedButton, g.modsButton});
    for (HWND c : checked) {
      if (!IsWindowVisible(c)) continue;
      wchar_t cls[32];
      GetClassNameW(c, cls, 32);
      wchar_t text[1024] = {};
      GetWindowTextW(c, text, 1024);
      bool button = _wcsicmp(cls, L"BUTTON") == 0, label = _wcsicmp(cls, L"STATIC") == 0;
      if (!text[0] || !(button || label)) continue;
      LONG style = GetWindowLongW(c, GWL_STYLE);
      LONG type = style & BS_TYPEMASK;
      if (button && (type == BS_AUTOCHECKBOX || type == BS_AUTORADIOBUTTON) && !(style & BS_PUSHLIKE)) continue;
      RECT q;
      GetClientRect(c, &q);
      HFONT font = (HFONT)SendMessageW(c, WM_GETFONT, 0, 0);
      bool fits;
      if (button) {
        HDC dc = GetDC(c);
        HGDIOBJ old = SelectObject(dc, font);
        RECT m{0, 0, 0, 0};
        DrawTextW(dc, text, -1, &m, DT_CALCRECT | DT_SINGLELINE);
        SelectObject(dc, old);
        ReleaseDC(c, dc);
        fits = m.right <= q.right - S(8);
      } else {
        fits = Measure(c, font, q.right) <= q.bottom + 1;
      }
      if (!fits) { ++textClipped; which += std::wstring(which.empty() ? L"" : L"|") + text; }
    }
    s += L"text_clipped=" + std::to_wstring(textClipped) + (which.empty() ? L"" : L" " + which) + L"\n";
  }
  return s;
}

void WriteText(const std::wstring& path, const std::wstring& text) {
  HANDLE f = CreateFileW(path.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_ALWAYS, 0, nullptr);
  if (f == INVALID_HANDLE_VALUE) return;
  std::string u = Narrow(text);
  DWORD n;
  WriteFile(f, u.data(), (DWORD)u.size(), &n, nullptr);
  CloseHandle(f);
}

int RunUiTest(HINSTANCE inst, const std::wstring& script, const std::wstring& outDir) {
  // A desktop of its own in this window station: nothing here is visible on, or can take focus from, the
  // person's desktop. The thread must switch before it owns any window.
  std::wstring name = L"r3hd_ui_test_" + std::to_wstring(GetCurrentProcessId());
  HDESK desk = CreateDesktopW(name.c_str(), nullptr, nullptr, 0, GENERIC_ALL, nullptr);
  if (!desk || !SetThreadDesktop(desk)) return 3;
  g.testMode = true;
  if (!CreateUi(inst)) return 1;
  ShowWindow(g.hwnd, SW_SHOWNOACTIVATE);
  UpdateWindow(g.hwnd);
  Pump();
  int failures = 0;
  std::string scriptText = ReadFileBytes(script);
  if (scriptText.find_first_not_of(" \t\r\n") == std::string::npos) { g.log.push_back(L"empty or unreadable script"); ++failures; }
  for (const auto& raw : Split(Widen(scriptText), L'\n')) {
    std::wstring line = Trim(raw);
    if (line.empty() || line[0] == L'#') continue;
    if (!IsWindow(g.hwnd)) { g.log.push_back(L"window closed; stop"); break; }
    auto f = Split(line, L' ');
    const std::wstring& cmd = f[0];
    std::wstring a1 = f.size() > 1 ? f[1] : L"", a2 = f.size() > 2 ? f[2] : L"";
    g.log.push_back(L"> " + line);
    if (cmd == L"language") {
      if (!ChangeLanguage(a1)) ++failures;
    } else if (cmd == L"profile") {
      for (int i = 0; i < 3; ++i) if (a1 == PresetKey(i)) SendMessageW(g.radios[i], BM_CLICK, 0, 0);
    } else if (cmd == L"set") {
      bool found = false;
      for (size_t i = 0; i < g.model.settings.size(); ++i) {
        Setting& s = g.model.settings[i];
        if (s.key != a1) continue;
        found = true;
        if (!IsWindowEnabled(s.control)) { g.log.push_back(L"control disabled: " + a1); break; }
        if (s.Prompts()) {
          for (size_t j = 0; j < s.values.size(); ++j)
            if (s.values[j].value == a2) SendMessageW(promptRadios[j], BM_CLICK, 0, 0);
        } else if (s.slider) {
          for (size_t j = 0; j < s.values.size(); ++j)
            if (s.values[j].value == a2) {
              SendMessageW(s.control, TBM_SETPOS, TRUE, (LPARAM)j);
              SendMessageW(g.hwnd, WM_HSCROLL, MAKEWPARAM(TB_ENDTRACK, 0), (LPARAM)s.control);
            }
        } else if (s.valueSlider) {  // G6-P199 (D-421): the bar moved to that value, as a drag ends
          bool offered = false;
          for (size_t k = 0; k < s.listed.size(); ++k)
            if (s.values[s.listed[k]].value == a2) {
              offered = true;
              SendMessageW(s.control, TBM_SETPOS, TRUE, (LPARAM)k);
              SendMessageW(g.hwnd, WM_HSCROLL, MAKEWPARAM(TB_ENDTRACK, 0), (LPARAM)s.control);
            }
          if (!offered) { g.log.push_back(L"value not offered: " + a1 + L"=" + a2); ++failures; }
        } else if (s.Toggle()) {
          if (g.chosen[s.key] != a2) SendMessageW(s.control, BM_CLICK, 0, 0);
        } else {
          bool offered = false;  // G6-P199 (D-421): only what the drop-down offers now can be chosen
          for (size_t j = 0; j < s.listed.size(); ++j)
            if (s.values[s.listed[j]].value == a2) {
              offered = true;
              SendMessageW(s.control, CB_SETCURSEL, j, 0);
              SendMessageW(g.hwnd, WM_COMMAND, MAKEWPARAM(kIdSetting + i, CBN_SELCHANGE), (LPARAM)s.control);
            }
          if (!offered) { g.log.push_back(L"value not offered: " + a1 + L"=" + a2); ++failures; }
        }
      }
      if (!found) { g.log.push_back(L"no setting " + a1); ++failures; }
    } else if (cmd == L"click") {
      HWND b = a1 == L"save" ? g.saveButton : a1 == L"play" ? g.playButton : a1 == L"folder" ? g.folderButton : a1 == L"earliersaves" ? g.savesButton
             : a1 == L"close" ? g.closeButton : a1 == L"controls" ? g.controlsButton : a1 == L"restore" ? g.restoreKeys
             : a1 == L"restorepad" ? g.padRestore
             : a1 == L"advanced" ? g.advancedButton : a1 == L"settings" ? g.settingsButton : a1 == L"mods" ? g.modsButton
             : a1 == L"modzip" ? g.modZip : a1 == L"modfolder" ? g.modFolder : a1 == L"leveleditor" ? g.levelEditor
             : a1 == L"leveleditor3d" ? g.levelEditor3D : a1 == L"modworkshop" ? g.modWorkshop : a1 == L"slower" ? g.slowerButton
             : nullptr;
      if (!b) { g.log.push_back(L"no button " + a1); ++failures; }
      else if (!IsWindowEnabled(b)) g.log.push_back(L"button disabled: " + a1);
      else SendMessageW(b, BM_CLICK, 0, 0);
    } else if (cmd == L"page") {  // M31 / M32: settings | controls | advanced; M33: mods; D-116: keys | pad (a tab)
      HWND b = a1 == L"controls" || a1 == L"keys" || a1 == L"pad" ? g.controlsButton : a1 == L"advanced" ? g.advancedButton
             : a1 == L"mods" ? g.modsButton : a1 == L"corrections" ? g.correctionsButton : g.settingsButton;
      SendMessageW(b, BM_CLICK, 0, 0);
      if (a1 == L"keys" || a1 == L"pad") { Pump(); SendMessageW(a1 == L"pad" ? g.padTab : g.keyTab, BM_CLICK, 0, 0); }
    } else if (cmd == L"layout") {  // M32: choose a keyboard layout in the box
      bool found = false;
      for (size_t i = 0; i < g.model.layouts.size(); ++i)
        if (g.model.layouts[i].key == a1) {
          found = true;
          SendMessageW(g.layoutBox, CB_SETCURSEL, i, 0);
          SendMessageW(g.hwnd, WM_COMMAND, MAKEWPARAM(kIdLayout, CBN_SELCHANGE), (LPARAM)g.layoutBox);
        }
      if (!found) { g.log.push_back(L"no layout " + a1); ++failures; }
    } else if (cmd == L"key" || cmd == L"rclick") {  // M32: click (or right-click) a key button: INPUT SLOT(0|1)
      int found = -1;
      for (size_t i = 0; i < g.model.keyInputs.size(); ++i) if (g.model.keyInputs[i].id == a1) found = (int)i;
      int slot = _wtoi(a2.c_str());
      if (found < 0 || slot < 0 || slot > 1) { g.log.push_back(L"no key button " + a1 + L" " + a2); ++failures; }
      else if (!IsWindowVisible(g.model.keyInputs[found].button[slot])) g.log.push_back(L"key button hidden: " + a1);
      else if (cmd == L"key") SendMessageW(g.model.keyInputs[found].button[slot], BM_CLICK, 0, 0);
      else SendMessageW(g.hwnd, WM_CONTEXTMENU, (WPARAM)g.model.keyInputs[found].button[slot], 0);
    } else if (cmd == L"mouse") {  // D-138: INPUT SLOT BUTTON(left|right|middle|x1|x2): press and release it over that key button
      int found = -1;                // through the capture filter and then the control, as the message loop does; never real input
      for (size_t i = 0; i < g.model.keyInputs.size(); ++i) if (g.model.keyInputs[i].id == a1) found = (int)i;
      int slot = _wtoi(a2.c_str());
      std::wstring which = f.size() > 3 ? f[3] : L"";
      UINT down = which == L"left" ? WM_LBUTTONDOWN : which == L"right" ? WM_RBUTTONDOWN : which == L"middle" ? WM_MBUTTONDOWN
                : which == L"x1" || which == L"x2" ? WM_XBUTTONDOWN : 0;
      if (found < 0 || slot < 0 || slot > 1 || !down) { g.log.push_back(L"no mouse target " + a1 + L" " + a2 + L" " + which); ++failures; }
      else if (!IsWindowVisible(g.model.keyInputs[found].button[slot])) g.log.push_back(L"key button hidden: " + a1);
      else {
        WORD x = which == L"x1" ? XBUTTON1 : which == L"x2" ? XBUTTON2 : 0;
        for (int phase = 0; phase < 2; ++phase) {
          MSG m = {};
          m.hwnd = g.model.keyInputs[found].button[slot];
          m.message = phase == 0 ? down : down + 1;  // WM_*BUTTONUP follows WM_*BUTTONDOWN
          m.wParam = MAKEWPARAM(phase == 0 ? (down == WM_LBUTTONDOWN ? MK_LBUTTON : down == WM_RBUTTONDOWN ? MK_RBUTTON
                                                : down == WM_MBUTTONDOWN ? MK_MBUTTON : x == XBUTTON1 ? MK_XBUTTON1 : MK_XBUTTON2) : 0, x);
          m.lParam = MAKELPARAM(4, 4);
          if (!CaptureFilter(m)) SendMessageW(m.hwnd, m.message, m.wParam, m.lParam);
        }
      }
    } else if (cmd == L"pad") {  // D-116: click the button of the row of INPUT (starts its capture, or cancels it)
      int action = -1;
      for (size_t i = 0; i < g.model.padActions.size(); ++i) if (g.model.padActions[i].id == a1) action = (int)i;
      if (action < 0) { g.log.push_back(L"no pad row " + a1); ++failures; }
      else if (!IsWindowVisible(g.model.padActions[action].button)) g.log.push_back(L"pad row hidden: " + a1);
      else SendMessageW(g.model.padActions[action].button, BM_CLICK, 0, 0);
    } else if (cmd == L"padsim") {  // D-116: the controllers the test says are connected: none | xbox,dualsense,ds4
      std::wstring list;
      for (const auto& w : Split(a1 == L"none" ? L"" : a1, L',')) {
        std::wstring name = w == L"xbox" ? T(L"Xbox-compatible controller") : w == L"dualsense" ? L"DualSense"
                            : w == L"ds4" ? L"DualShock 4" : L"";
        if (!name.empty()) list += (list.empty() ? L"" : L", ") + name;
      }
      g.simPads = list;
      UpdatePadStatus();
    } else if (cmd == L"padin") {  // D-116: SOURCE BUTTONS(a+b | -) LT RT LX LY RX RY [guide] [touchpad]: one reading
      if (f.size() < 9) { g.log.push_back(L"padin needs SOURCE BUTTONS LT RT LX LY RX RY"); ++failures; continue; }
      static const std::map<std::wstring, uint16_t> bits = {
          {L"a", 0x1000}, {L"b", 0x2000}, {L"x", 0x4000}, {L"y", 0x8000}, {L"left_shoulder", 0x0100},
          {L"right_shoulder", 0x0200}, {L"back", 0x0020}, {L"start", 0x0010}, {L"lstick_press", 0x0040},
          {L"rstick_press", 0x0080}, {L"dpad_up", 0x0001}, {L"dpad_down", 0x0002}, {L"dpad_left", 0x0004},
          {L"dpad_right", 0x0008}};
      PadSample s;
      for (const auto& b : Split(a2 == L"-" ? L"" : a2, L'+')) {
        if (b.empty()) continue;
        auto it = bits.find(b);
        if (it == bits.end()) { g.log.push_back(L"no button " + b); ++failures; } else s.buttons |= it->second;
      }
      s.lt = (uint8_t)_wtoi(f[3].c_str()), s.rt = (uint8_t)_wtoi(f[4].c_str());
      s.lx = _wtoi(f[5].c_str()), s.ly = _wtoi(f[6].c_str()), s.rx = _wtoi(f[7].c_str()), s.ry = _wtoi(f[8].c_str());
      for (size_t i = 9; i < f.size(); ++i) { s.guide |= f[i] == L"guide"; s.touchpad |= f[i] == L"touchpad"; }
      PadSampleIn(L"t" + a1, s);
    } else if (cmd == L"hid") {  // D-116: SOURCE dualsense|ds4 HEX: one HID report through the Raw Input parser
      std::wstring hex = f.size() > 3 ? f[3] : L"";
      std::vector<uint8_t> report;
      for (size_t i = 0; i + 1 < hex.size(); i += 2) report.push_back((uint8_t)wcstoul(hex.substr(i, 2).c_str(), nullptr, 16));
      PadSample s;
      Sony model = a2 == L"dualsense" ? Sony::DualSense : a2 == L"ds4" ? Sony::DualShock4 : Sony::None;
      if (model == Sony::None || !ParseSony(model, report.data(), report.size(), s)) g.log.push_back(L"hid report not parsed");
      else PadSampleIn(L"h" + a1, s);
    } else if (cmd == L"padtick") {  // D-116: MS of capture time pass (the timeout and the disconnect check)
      g.testClock += (ULONGLONG)std::max(0, _wtoi(a1.c_str()));
      PadTick();
    } else if (cmd == L"deactivate") {  // D-116: the window loses focus (as Alt+Tab does)
      SendMessageW(g.hwnd, WM_ACTIVATE, MAKEWPARAM(WA_INACTIVE, 0), 0);
    } else if (cmd == L"resize") {  // D-116: a person drags the window to H pixels high
      RECT wr;
      GetWindowRect(g.hwnd, &wr);
      SetWindowPos(g.hwnd, nullptr, 0, 0, wr.right - wr.left, _wtoi(a1.c_str()), SWP_NOZORDER | SWP_NOMOVE | SWP_NOACTIVATE);
    } else if (cmd == L"wheel") {  // D-116: N notches down (negative: up)
      SendMessageW(g.hwnd, WM_MOUSEWHEEL, MAKEWPARAM(0, (WORD)(short)(-WHEEL_DELTA * _wtoi(a1.c_str()))), 0);
    } else if (cmd == L"focus") {  // D-116: pad:INPUT | key:INPUT | save: keyboard focus to that control
      HWND target = a1 == L"save" ? g.saveButton : nullptr;
      for (const auto& pa : g.model.padActions) if (a1 == L"pad:" + pa.id) target = pa.button;
      for (const auto& in : g.model.keyInputs) if (a1 == L"key:" + in.id) target = in.button[0];
      for (const auto& st : g.model.settings) {  // G6-P199 (D-421): setting:KEY (its control), entry:KEY (its box)
        if (a1 == L"setting:" + st.key) target = st.control;
        if (a1 == L"entry:" + st.key && st.entry) target = st.entry;
      }
      if (!target) { g.log.push_back(L"no control " + a1); ++failures; }
      else SetFocus(target);
    } else if (cmd == L"type") {  // G6-P199 (D-421): KEY TEXT: the setting's entry box takes the focus and this text, as
      bool found = false;         // typed (not yet chosen: a press of Enter or Tab follows)
      for (const auto& st : g.model.settings)
        if (st.key == a1 && st.entry) {
          found = true;
          SetFocus(st.entry);
          SetWindowTextW(st.entry, a2.c_str());
          SendMessageW(st.entry, EM_SETMODIFY, TRUE, 0);
        }
      if (!found) { g.log.push_back(L"no entry box " + a1); ++failures; }
    } else if (cmd == L"press") {  // M32: a key-down with this scan code (hex, E0xx = extended) to the focused control
      std::wstring code = a1;
      bool ext = code.size() == 4;
      UINT scan = (UINT)wcstoul(code.substr(ext ? 2 : 0).c_str(), nullptr, 16);
      UINT vk = MapVirtualKeyW(ext ? (0xE000 | scan) : scan, MAPVK_VSC_TO_VK_EX);
      if (a1 == L"01") vk = VK_ESCAPE;
      HWND target = GetFocus();
      if (!target || !IsChild(g.hwnd, target)) target = g.hwnd;
      LPARAM lp = (LPARAM)(1 | (scan << 16) | (ext ? (1u << 24) : 0));
      PostMessageW(target, vk == VK_MENU || vk == VK_F10 ? WM_SYSKEYDOWN : WM_KEYDOWN, vk, lp);
      Pump();
      PostMessageW(target, vk == VK_MENU || vk == VK_F10 ? WM_SYSKEYUP : WM_KEYUP, vk, lp | (LPARAM)(3u << 30));
    } else if (cmd == L"mod") {  // M33: mod select ID | toggle | up | down | remove | import PATH (no dialog)
      if (a1 == L"select") {
        int found = -1;
        for (size_t i = 0; i < g.mods.size(); ++i) if (g.mods[i].id == a2) found = (int)i;
        if (found < 0) { g.log.push_back(L"no mod " + a2); ++failures; }
        else {
          SendMessageW(g.modList, LB_SETCURSEL, found, 0);
          SendMessageW(g.hwnd, WM_COMMAND, MAKEWPARAM(kIdModList, LBN_SELCHANGE), (LPARAM)g.modList);
        }
      } else if (a1 == L"keep" || a1 == L"use") {  // G6-P282: mod keep N | mod use N
        a1 == L"keep" ? KeepModList(a2) : UseModList(a2);
      } else if (a1 == L"settingsfile") {  // G6-P276: settingsfile save|use PATH
        const bool save = line.find(L" save ") != std::wstring::npos;
        SettingsFile(save, FullPath(Trim(line.substr(line.find(save ? L" save " : L" use ") + (save ? 6 : 5)))));
      } else if (a1 == L"import") {
        ImportMod(FullPath(Trim(line.substr(line.find(L"import") + 6))));
      } else {
        HWND b = a1 == L"toggle" ? g.modToggle : a1 == L"up" ? g.modUp : a1 == L"down" ? g.modDown
               : a1 == L"remove" ? g.modRemove : nullptr;
        if (!b) { g.log.push_back(L"no mod command " + a1); ++failures; }
        else if (!IsWindowEnabled(b)) g.log.push_back(L"button disabled: mod " + a1);
        else SendMessageW(b, BM_CLICK, 0, 0);
      }
    } else if (cmd == L"dpi") {  // as WM_DPICHANGED: the window keeps its centre (M43)
      g.forcedDpi = g.dpi = _wtoi(a1.c_str());
      CreateFonts();
      ApplyFonts();
      RECT wr;
      GetWindowRect(g.hwnd, &wr);
      g.anchor = {(wr.left + wr.right) / 2, (wr.top + wr.bottom) / 2};
      Fit(true);
      RedrawWindow(g.hwnd, nullptr, nullptr, RDW_INVALIDATE | RDW_ERASE | RDW_ALLCHILDREN);
    } else if (cmd == L"move") {  // M43: X Y (the window's top-left), then the end of a move as a person's drag ends
      SetWindowPos(g.hwnd, nullptr, _wtoi(a1.c_str()), _wtoi(a2.c_str()), 0, 0, SWP_NOZORDER | SWP_NOSIZE | SWP_NOACTIVATE);
      SendMessageW(g.hwnd, WM_EXITSIZEMOVE, 0, 0);
    } else if (cmd == L"endmove") {  // M43: a move loop that ends where it began (a click on the title bar)
      SendMessageW(g.hwnd, WM_EXITSIZEMOVE, 0, 0);
    } else if (cmd == L"workarea") {  // M43: L T R B: a smaller screen's work area; the window reopens centred on it
      RECT wa{_wtoi(a1.c_str()), _wtoi(a2.c_str()), f.size() > 4 ? _wtoi(f[3].c_str()) : 0, f.size() > 4 ? _wtoi(f[4].c_str()) : 0};
      if (wa.right - wa.left < 320 || wa.bottom - wa.top < 240) { g.log.push_back(L"workarea needs L T R B"); ++failures; continue; }
      g.forcedWork = wa;
      CentreAnchor();
      g.userPlaced = false;
      g.scrollY = 0;
      Fit(true);
    } else if (cmd == L"reload") {
      // As if the window were closed and opened again: a new model from the engine, new controls.
      if (IsWindow(g.hwnd)) DestroyWindow(g.hwnd);
      Pump();
      Paths paths = g.paths;
      int forced = g.forcedDpi;
      std::vector<std::wstring> journal = std::move(g.log);
      for (HFONT f : {g.body, g.bold, g.title}) if (f) DeleteObject(f);
      g = Ui{};
      g.paths = paths;
      g.forcedDpi = forced;
      g.testMode = true;
      g.log = std::move(journal);
      std::wstring error;
      if (!LoadModel(g.paths, g.model, error) || !CreateUi(inst)) { g.log.push_back(L"reload failed: " + error); ++failures; break; }
      ShowWindow(g.hwnd, SW_SHOWNOACTIVATE);
    } else if (cmd == L"shot") {
      Pump();
      RedrawWindow(g.hwnd, nullptr, nullptr, RDW_INVALIDATE | RDW_ALLCHILDREN | RDW_UPDATENOW | RDW_ERASE);
      if (!SaveBmp(outDir + L"\\" + a1 + L".bmp")) { g.log.push_back(L"shot failed"); ++failures; }
    } else if (cmd == L"dump") {
      Pump();
      WriteText(outDir + L"\\" + a1 + L".txt", StateDump());
    } else if (cmd == L"wait") {  // keeps the launcher open, e.g. while a lifecycle test runs the installer
      ULONGLONG until = GetTickCount64() + (ULONGLONG)std::max(0, std::min(_wtoi(a1.c_str()), 600000));
      while (GetTickCount64() < until) { Pump(); Sleep(50); }
    } else {
      g.log.push_back(L"unknown command"); ++failures;
    }
    Pump();
  }
  if (IsWindow(g.hwnd)) DestroyWindow(g.hwnd);
  Pump();
  std::wstring journal;
  for (const auto& l : g.log) journal += l + L"\n";
  WriteText(outDir + L"\\ui_test.log", journal);
  CloseDesktop(desk);
  return failures ? 2 : 0;
}

// -------------------------------------------------------------------------------------------------- entry --

void Report(const std::wstring& s) {
  HANDLE out = GetStdHandle(STD_OUTPUT_HANDLE);
  if (out && out != INVALID_HANDLE_VALUE) {
    std::string u = Narrow(s + L"\n");
    DWORD n;
    WriteFile(out, u.data(), (DWORD)u.size(), &n, nullptr);
  }
}

}  // namespace

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE, PWSTR, int) {
  using Fn = BOOL(WINAPI*)(HANDLE);
  if (auto ctx = (Fn)GetProcAddress(GetModuleHandleW(L"user32.dll"), "SetProcessDpiAwarenessContext"))
    ctx((HANDLE)-4);  // per-monitor v2 (also in the manifest)
  int argc = 0;
  wchar_t** argv = CommandLineToArgvW(GetCommandLineW(), &argc);
  wchar_t self[MAX_PATH * 2];
  GetModuleFileNameW(nullptr, self, (DWORD)std::size(self));
  std::wstring appDir = Parent(self);
  Paths& p = g.paths;
  p.home = Parent(appDir);
  p.python = appDir + L"\\python\\python.exe";
  p.tools = appDir + L"\\tools";
  bool play = false, dryRun = false, noUi = false, editor = false, editor3d = false, workshop = false, saves = false;
  std::wstring uiScript, outDir;
  for (int i = 1; i < argc; ++i)  // the test modes never show a message box, whatever else is wrong
    noUi |= wcscmp(argv[i], L"--no-ui") == 0 || wcscmp(argv[i], L"--ui-test") == 0;
  bool quiet = noUi;
  for (int i = 1; i < argc; ++i) {
    std::wstring a = argv[i];
    auto next = [&]() { return i + 1 < argc ? FullPath(argv[++i]) : std::wstring(); };
    if (a == L"--play") play = true;
    else if (a == L"--level-editor") editor = true;
    else if (a == L"--level-editor-3d") editor = editor3d = true;  // G6-P39 (D-295)
    else if (a == L"--mod-workshop") editor = workshop = true;  // G6-P262 (D-489)
    else if (a == L"--earlier-saves") editor = saves = true;  // G6-P270 (D-497)
    else if (a == L"--dry-run") dryRun = true;
    else if (a == L"--no-ui") noUi = true;
    else if (a == L"--home") p.home = next();
    else if (a == L"--python") p.python = next();
    else if (a == L"--tools") p.tools = next();
    else if (a == L"--releases") p.releases = next();
    else if (a == L"--ui-test") { uiScript = next(); noUi = false; }
    else if (a == L"--out") outDir = next();
    else {
      Report(L"R3HD_LAUNCHER USAGE unknown argument " + a);
      if (!quiet) {
        Model initial; std::wstring error; LoadModel(p, initial, error);
        MessageBoxW(nullptr, F(L"Unknown argument: {argument}", {{L"argument", a}}).c_str(), L"Rayman 3 HD", MB_ICONERROR);
      }
      return 1;
    }
  }
  LocalFree(argv);
  SetCurrentProcessExplicitAppUserModelID(play ? L"Rayman3HDRecompiled.Game" : L"Rayman3HDRecompiled.Settings");
  // Inno Setup's AppMutex: setup and uninstall ask the person to close this program first.
  HANDLE appMutex = CreateMutexW(nullptr, FALSE, kAppMutex);

  if (editor) {  // G6-P31 (D-287): start the level editor and exit; G6-P39 (D-295): --level-editor-3d the 3D one
    std::wstring detail;
    bool ok = StartLevelEditor(p, dryRun, detail, editor3d, workshop, saves);
    Report(std::wstring(saves ? L"R3HD_LAUNCHER EARLIER_SAVES " : workshop ? L"R3HD_LAUNCHER MOD_WORKSHOP " : editor3d ? L"R3HD_LAUNCHER LEVEL_EDITOR_3D " : L"R3HD_LAUNCHER LEVEL_EDITOR ") +
           (ok ? (dryRun ? L"DRY_RUN " : L"STARTED ") : L"FAILED ") + detail);
    if (!ok && !quiet) {
      Model initial; std::wstring error; LoadModel(p, initial, error);
      MessageBoxW(nullptr, ((saves ? T(L"Earlier Saves could not start: ") : workshop ? T(L"The Mod Workshop could not start: ") : editor3d ? T(L"The Experimental 3D Level Viewer could not start: ")
                                      : T(L"The level editor could not start: ")) + detail).c_str(),
                  L"Rayman 3 HD", MB_ICONERROR);
    }
    if (appMutex) CloseHandle(appMutex);
    return ok ? 0 : 2;
  }

  if (play) {
    if (!quiet) { Model initial; std::wstring error; LoadModel(p, initial, error); }
    std::wstring detail;
    Launch r = StartGame(p, dryRun, detail);
    const wchar_t* name = r == Launch::Started ? L"STARTED" : r == Launch::Ended ? L"ENDED" : r == Launch::Failed ? L"FAILED"
                        : r == Launch::AlreadyRunning ? L"ALREADY_RUNNING" : r == Launch::Slow ? L"SLOW" : L"BUSY";
    Report(std::wstring(L"R3HD_LAUNCHER PLAY ") + name);
    if (!detail.empty()) Report(Trim(detail));
    int code = r == Launch::Started || r == Launch::Ended ? 0 : 2;
    if (code && !quiet) {
      std::wstring text = r == Launch::AlreadyRunning ? T(L"Rayman 3 HD is already running.")
                        : r == Launch::Busy ? T(L"Rayman 3 HD is already being started.")
                        : r == Launch::Slow ? detail
                        : T(L"The game could not start. Check cache/launcher_play.log. Open Settings now?");
      UINT flags = r == Launch::Failed ? MB_YESNO | MB_ICONERROR : MB_OK | MB_ICONINFORMATION;
      if (MessageBoxW(nullptr, text.c_str(), L"Rayman 3 HD", flags) == IDYES) play = false;  // continue to Settings
    }
    if (play) { if (appMutex) CloseHandle(appMutex); return code; }
  }

  if (uiScript.empty() && !noUi) {
    // One Settings window: a second start brings the first one forward.
    if (HWND other = FindWindowW(kWindowClass, nullptr)) {
      ShowWindow(other, SW_RESTORE);
      SetForegroundWindow(other);
      return 0;
    }
  }
  std::wstring error;
  if (!LoadModel(p, g.model, error)) {
    Report(L"R3HD_LAUNCHER MODEL_FAILED " + error);
    if (!quiet)
      MessageBoxW(nullptr, (L"Rayman 3 HD Settings cannot read this installation: " + error +
                            L"\n\nRun the installer again and choose this folder to repair it.").c_str(),
                  T(L"Rayman 3 HD Settings").c_str(), MB_ICONERROR);
    return 2;
  }
  int code;
  if (!uiScript.empty()) code = RunUiTest(inst, uiScript, outDir.empty() ? Parent(uiScript) : outDir);
  else if (noUi) { Report(L"R3HD_LAUNCHER MODEL_OK " + g.model.preset); code = 0; }
  else code = RunUi(inst);
  if (appMutex) CloseHandle(appMutex);
  return code;
}
