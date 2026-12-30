// What Direct3D 12 and Vulkan do differently. DXC defines __spirv__ for Vulkan.
//
// Root descriptors (constant blocks and vertices of a draw) are in space1: in Vulkan they become a descriptor set of
// their own, and a number may be used only once in a set, whatever its type. Textures and samplers stay in space0.
#pragma once

#ifdef __spirv__
#define R3_PUSH_CONSTANTS(type, name) [[vk::push_constant]] ConstantBuffer<type> name
#define R3_IMAGE_FORMAT(format) [[vk::image_format(format)]]
#else
#define R3_PUSH_CONSTANTS(type, name) ConstantBuffer<type> name : register(b0)
#define R3_IMAGE_FORMAT(format)
#endif
