"""G6-P215: Prevent unintended RenderDoc activation by probing only already-loaded modules.

Replays after g6p210_aspect_patch.py at the same pinned ReXGlue SDK.
Adds DynamicLibrary::LoadAlreadyLoaded() using:
  * POSIX: dlopen(path, RTLD_NOW | RTLD_NOLOAD)
  * Windows: GetModuleHandleExW(0, path, &mod)
and updates RenderDocAPI::CreateIfConnected() to call LoadAlreadyLoaded() instead of Load().

Why: RenderDocAPI::CreateIfConnected() runs in VulkanInstance::Create() BEFORE libvulkan.so.1
is loaded (and in src/graphics/flags.cpp). Calling dlopen("librenderdoc.so", RTLD_NOW) without
RTLD_NOLOAD actively loads librenderdoc.so whenever it is installed on the system library path
(e.g. SteamOS / Steam Deck), enabling RenderDoc capture instrumentation and its overlay during
ordinary user launches. With LoadAlreadyLoaded(), RenderDoc is detected only when it is already
injected into the process (intentional developer capture via renderdoccmd / RenderDoc UI).
"""
from __future__ import annotations

from m8_runtime_patch import patch_once

TAG = 'G6-P215'

EDITS: dict[str, list[tuple[str, str]]] = {
    'include/rex/platform/dynlib.h': [
        (
            '  bool Load(const std::filesystem::path& path, SymbolResolution mode = SymbolResolution::kLazy);\n'
            '  void Close();\n',
            '  bool Load(const std::filesystem::path& path, SymbolResolution mode = SymbolResolution::kLazy);\n'
            '  // G6-P215: attach only if already loaded in the current process (RTLD_NOLOAD / GetModuleHandleExW).\n'
            '  bool LoadAlreadyLoaded(const std::filesystem::path& path);\n'
            '  void Close();\n',
        ),
    ],
    'src/core/dynlib_posix.cpp': [
        (
            'bool DynamicLibrary::Load(const std::filesystem::path& path, SymbolResolution mode) {\n'
            '  Close();\n'
            '  int flags = (mode == SymbolResolution::kImmediate) ? RTLD_NOW : RTLD_LAZY;\n'
            '  handle_ = dlopen(path.c_str(), flags);\n'
            '  return handle_ != nullptr;\n'
            '}\n',
            'bool DynamicLibrary::Load(const std::filesystem::path& path, SymbolResolution mode) {\n'
            '  Close();\n'
            '  int flags = (mode == SymbolResolution::kImmediate) ? RTLD_NOW : RTLD_LAZY;\n'
            '  handle_ = dlopen(path.c_str(), flags);\n'
            '  return handle_ != nullptr;\n'
            '}\n'
            '\n'
            'bool DynamicLibrary::LoadAlreadyLoaded(const std::filesystem::path& path) {\n'
            '  // G6-P215: probe only; never load an unattached library into the process.\n'
            '  Close();\n'
            '  handle_ = dlopen(path.c_str(), RTLD_NOW | RTLD_NOLOAD);\n'
            '  return handle_ != nullptr;\n'
            '}\n',
        ),
    ],
    'src/core/dynlib_win.cpp': [
        (
            'bool DynamicLibrary::Load(const std::filesystem::path& path, SymbolResolution /*mode*/) {\n'
            '  // Windows resolves all imports at load time; mode is informational only.\n'
            '  Close();\n'
            '  handle_ = static_cast<void*>(LoadLibraryW(path.c_str()));\n'
            '  return handle_ != nullptr;\n'
            '}\n',
            'bool DynamicLibrary::Load(const std::filesystem::path& path, SymbolResolution /*mode*/) {\n'
            '  // Windows resolves all imports at load time; mode is informational only.\n'
            '  Close();\n'
            '  handle_ = static_cast<void*>(LoadLibraryW(path.c_str()));\n'
            '  return handle_ != nullptr;\n'
            '}\n'
            '\n'
            'bool DynamicLibrary::LoadAlreadyLoaded(const std::filesystem::path& path) {\n'
            '  // G6-P215: probe only (GetModuleHandleExW increments refcount when already loaded).\n'
            '  Close();\n'
            '  HMODULE mod = nullptr;\n'
            '  if (!GetModuleHandleExW(0, path.c_str(), &mod) || !mod) {\n'
            '    return false;\n'
            '  }\n'
            '  handle_ = static_cast<void*>(mod);\n'
            '  return true;\n'
            '}\n',
        ),
    ],
    'src/ui/renderdoc_api.cpp': [
        (
            '  if (!renderdoc_api->library_.Load(platform::lib_names::kRenderDoc)) {\n'
            '    return nullptr;\n'
            '  }\n',
            '  // G6-P215: use LoadAlreadyLoaded() so librenderdoc.so / renderdoc.dll is never loaded\n'
            '  // unless RenderDoc actually attached to / injected into this process.\n'
            '  if (!renderdoc_api->library_.LoadAlreadyLoaded(platform::lib_names::kRenderDoc)) {\n'
            '    return nullptr;\n'
            '  }\n',
        ),
    ],
}


def main() -> int:
    for rel, edits in EDITS.items():
        patch_once(rel, edits)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
