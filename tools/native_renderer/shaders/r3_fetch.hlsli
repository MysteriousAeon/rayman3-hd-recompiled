// Reads one attribute of a guest vertex (include it after a cbuffer with R3_HEADER). guest_hooks.cpp has swapped the
// dwords to little-endian, so in the 16-bit and 8-bit formats the first component is in the upper bits of the dword.
#pragma once

ByteAddressBuffer r3Verts : register(t8, space1);  // root SRV; t0-t3 are the textures of the title

int R3Hi16(uint v) { return int(v) >> 16; }
int R3Lo16(uint v) { return int(v << 16) >> 16; }

float4 R3Fetch(uint vid, uint slot, float4 def) {
    uint d = r3Slots[slot >> 2][slot & 3];
    if (d == 0) return def;
    uint s = (d >> 16) & 15, fmt = (d >> 20) & 255;
    uint a = r3Base[s >> 2][s & 3] + vid * r3Stride[s >> 2][s & 3] + (d & 0xFFFF);
    float4 r = float4(0, 0, 0, 1);
    uint v = r3Verts.Load(a);
    uint v2 = (fmt == 9 || fmt == 11 || fmt == 13 || fmt == 15) ? r3Verts.Load(a + 4) : 0;
    switch (fmt) {
        case 1: r.x = asfloat(v); break;                                   // FLOAT1
        case 2: r.xy = asfloat(r3Verts.Load2(a)); break;                   // FLOAT2
        case 3: r.xyz = asfloat(r3Verts.Load3(a)); break;                  // FLOAT3
        case 4: r = asfloat(r3Verts.Load4(a)); break;                      // FLOAT4
        case 5: r = float4((v >> 16) & 255, (v >> 8) & 255, v & 255, v >> 24) / 255.0; break;  // D3DCOLOR (ARGB)
        case 6: r = float4(v >> 24, (v >> 16) & 255, (v >> 8) & 255, v & 255); break;          // UBYTE4
        case 7: r = float4(v >> 24, (v >> 16) & 255, (v >> 8) & 255, v & 255) / 255.0; break;  // UBYTE4N
        case 8: r.xy = float2(R3Hi16(v), R3Lo16(v)); break;                                   // SHORT2
        case 9: r = float4(R3Hi16(v), R3Lo16(v), R3Hi16(v2), R3Lo16(v2)); break;               // SHORT4
        case 10: r.xy = max(float2(R3Hi16(v), R3Lo16(v)) / 32767.0, -1.0); break;              // SHORT2N
        case 11: r = max(float4(R3Hi16(v), R3Lo16(v), R3Hi16(v2), R3Lo16(v2)) / 32767.0, -1.0); break;  // SHORT4N
        case 12: r.xy = float2(v >> 16, v & 0xFFFF) / 65535.0; break;                          // USHORT2N
        case 13: r = float4(v >> 16, v & 0xFFFF, v2 >> 16, v2 & 0xFFFF) / 65535.0; break;      // USHORT4N
        case 14: r.xy = float2(f16tof32(v >> 16), f16tof32(v)); break;                         // FLOAT16_2
        case 15: r = float4(f16tof32(v >> 16), f16tof32(v), f16tof32(v2 >> 16), f16tof32(v2)); break;  // FLOAT16_4
    }
    return r;
}
