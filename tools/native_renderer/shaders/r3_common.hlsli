// Common definitions of the native renderer: constant block of one draw, reading of guest vertices, and the
// interpolants between vertex and pixel shader.
//
// A draw has two blocks, filled by guest_hooks.cpp: root CBV b0 (4352 bytes, below) and root CBV b1 (4096 bytes,
// c0-c255 of the title's pixel shader), both in space1 (r3_gpu.hlsli). Textures: t0-t3 with samplers s4-s7 (sampler sN of the title -> tN / s(N+4));
// vertices: r3Verts (t8, space1).
// Block b0:
//   c0-c255    constants of the title's vertex shader, as in the registers of the Xenos
//   c256-c259  r3Slots: 16 attributes (POSITION0, NORMAL0, COLOR0, COLOR1, TEXCOORD0-7, BLENDINDICES0,
//              BLENDWEIGHT0, TANGENT0, BINORMAL0); 0 = none, otherwise bits 0-15 offset in the vertex,
//              16-19 stream, 20-27 format code
//   c260-c263  r3Base / r3Stride: start (bytes in r3Verts) and vertex stride of the 8 streams
//   c264       r3Misc: x = alpha test threshold, y = color factor of the substitute pixel shader; in the
//              title's shaders bits 4 and 8 of y are HD+ corrections (FIXES in port_game_shaders.py),
//              z = y scale of 2D elements in 16:10, w = mask of point-sampled slots (R3Tex)
#pragma once

#define R3_HEADER \
    uint4 r3Slots[4] : packoffset(c256); \
    uint4 r3Base[2] : packoffset(c260); \
    uint4 r3Stride[2] : packoffset(c262); \
    float4 r3Misc : packoffset(c264);

#define R3_SLOT_POSITION0 0
#define R3_SLOT_NORMAL0 1
#define R3_SLOT_COLOR0 2
#define R3_SLOT_COLOR1 3
#define R3_SLOT_TEXCOORD(n) (4 + (n))
#define R3_SLOT_BLENDINDICES0 12
#define R3_SLOT_BLENDWEIGHT0 13
#define R3_SLOT_TANGENT0 14
#define R3_SLOT_BINORMAL0 15

// Exact clip space position. The board stage is far from the origin of the world (x about 2358, camera -2299). In float32
// the rounding of mul(pos, MVP) moved overlays by some 10 LSB (24-bit) against the geometry in the same plane, the LEQUAL
// test dropped them and the planks flickered. So the sum is made with pairs of floats (value and rounding error, about
// 48 bits). `double` would be shorter, but some graphics cards have none (Adreno, Intel), and others calculate with it at
// 1/16 to 1/64 of the speed. TwoProd is Dekker's product, TwoSum is Knuth's sum.
float2 R3TwoSum(float a, float b) {
    precise const float s = a + b;
    precise const float t = s - a;
    precise const float e = (a - (s - t)) + (b - t);
    return float2(s, e);
}
float2 R3TwoProd(float a, float b) {
    precise const float p = a * b;
    precise const float ca = 4097.0 * a, cb = 4097.0 * b;
    precise const float ah = ca - (ca - a), bh = cb - (cb - b);
    precise const float al = a - ah, bl = b - bh;
    precise const float e = ((ah * bh - p) + ah * bl + al * bh) + al * bl;
    return float2(p, e);
}
// No loops here: DXC forgets `precise` (NoContraction) in every copy but the first when it unrolls one. The driver then
// removes the error terms, because they are zero in exact arithmetic, and only float32 is left (seen in the code that
// Mesa's RADV makes for a Radeon RX 9070 XT).
float2 R3AddProd(float2 s, float a, float b) {
    const float2 q = R3TwoProd(a, b);
    const float2 t = R3TwoSum(s.x, q.x);
    precise const float low = s.y + (t.y + q.y);
    return float2(t.x, low);
}
float R3DotExact(float4 p, float4 c) {
    const float2 s = R3AddProd(R3AddProd(R3AddProd(R3TwoProd(p.x, c.x), p.y, c.y), p.z, c.z), p.w, c.w);
    precise const float sum = s.x + s.y;
    return sum;
}
float4 R3MulMVP(float4 p, float4x4 m) {
    return float4(R3DotExact(p, float4(m[0][0], m[1][0], m[2][0], m[3][0])),
                  R3DotExact(p, float4(m[0][1], m[1][1], m[2][1], m[3][1])),
                  R3DotExact(p, float4(m[0][2], m[1][2], m[2][2], m[3][2])),
                  R3DotExact(p, float4(m[0][3], m[1][3], m[2][3], m[3][3])));
}

// Texture of the title: hard pixels close up, anisotropic filter in the distance. The title asks for point sampling
// (mag = min = POINT). Along an axis where a texel is larger than a screen pixel, the coordinate snaps to the texel
// center with a transition one screen pixel wide. Where texels are smaller (distance, flat angle), it stays as it is
// and the normal filter with mipmaps works.
// mask = r3Misc.w: bit n = slot n has mag = POINT. With a point sampler (HUD, the title's filtering) the result is the
// same as without snapping.
// Bits 4+ of the mask (glowing overlays, additive blending): scene scale relative to 720p times 16. Then the mip level
// is chosen as on the Xbox 360 in 720p, from the longer axis of the pixel and without anisotropy: the cross bars of the
// rails on the board stage have to blend into an even pink in the distance.
float2 R3Snap(float2 uv, float2 size, float2 wpix) {
    const float2 p = uv * size;
    const float2 w = clamp(wpix * size, 1e-4, 1.0);  // screen pixel in texels
    const float2 q = floor(p - 0.5) + 0.5;
    return (q + saturate((p - q - 0.5) / w + 0.5)) / size;
}

// Depth of the scene behind this pixel, for soft particles (port_game_shaders.py). At most 0xFFFF00 of 24 bits: with an empty
// background (depth 1.0) the inverse projection of the title divides by zero, or gives a negative view depth, and clip()
// drops the particle (waves and smoke in front of the sky). 0xFFFF00 is about 16000 units away. No depth (a 1x1 texture):
// far away as well.
static float2 r3Pixel;
float4 R3SceneDepth(Texture2D<float4> t) {
    const float farthest = 16776960.0 / 16777215.0;
    uint w, h;
    t.GetDimensions(w, h);
    return w > 1 ? min(t.Load(int3(int2(r3Pixel), 0)).rrrr, farthest) : farthest;
}

float4 R3Tex(float mask, uint slot, Texture2D<float4> t, SamplerState s, float2 uv) {
    const float2 dx = ddx(uv), dy = ddy(uv);
    const uint m = uint(mask + 0.5);
    if ((m >> slot) & 1u) {
        uint tw, th, levels;
        t.GetDimensions(0, tw, th, levels);
        const float2 size = float2(tw, th);
        const float2 wpix = sqrt(dx * dx + dy * dy);
        const float scale = float(m >> 4) / 16.0;
        if (scale > 0.0) {
            const float side = max(length(dx * size), length(dy * size)) * scale;
            const float lod = clamp(log2(max(side, 1e-6)), 0.0, float(levels - 1));
            const float l0 = floor(lod), l1 = min(l0 + 1.0, float(levels - 1));
            const float4 a = t.SampleLevel(s, R3Snap(uv, max(floor(size / exp2(l0)), 1.0), wpix), l0);
            const float4 b = t.SampleLevel(s, R3Snap(uv, max(floor(size / exp2(l1)), 1.0), wpix), l1);
            return lerp(a, b, lod - l0);
        }
        uv = R3Snap(uv, size, wpix);
    }
    return t.SampleGrad(s, uv, dx, dy);
}

struct R3V2P {
    float4 pos : SV_Position;
    float4 t0 : TEXCOORD0;
    float4 t1 : TEXCOORD1;
    float4 t2 : TEXCOORD2;
    float4 t3 : TEXCOORD3;
    float4 t4 : TEXCOORD4;
    float4 t5 : TEXCOORD5;  // diffuse color: all vertex shaders of the title send it here
    float4 t6 : TEXCOORD6;
    float4 t7 : TEXCOORD7;
};
