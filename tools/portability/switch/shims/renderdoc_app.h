// Compile check only: RenderDoc's header knows Windows and Linux by name; the calling convention is the same here.
#pragma once
#define __linux__ 1
#include_next <renderdoc_app.h>
#undef __linux__
