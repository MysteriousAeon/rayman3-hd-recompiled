// Compile check only: names Vulkan headers use for a Linux window; a port uses the console's own surface instead.
#pragma once
#include <stdint.h>
typedef uint32_t xcb_window_t, xcb_visualid_t;
struct xcb_connection_t;
