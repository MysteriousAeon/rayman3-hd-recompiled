// PlayStation 4 only: takes the place of shaders/r3_fetch.hlsli there (make_shader_pack.py --target ps4, ports/ps4).
// The same formats and results without a `switch` and without leaving early: by the author of the port (SoftwareRat, pull
// request 34) the shader compiler of its Mesa (ACO, 26.0.8) makes wrong code of OpSwitch on this chip. It computes every
// format for every attribute, so it is not used elsewhere. tools/g6p363_ps4_integration_regression.py compares both.
#pragma once

ByteAddressBuffer r3Verts : register(t8, space1);  // root SRV; t0-t3 are the textures of the title

int R3Hi16(uint v) { return int(v) >> 16; }
int R3Lo16(uint v) { return int(v << 16) >> 16; }

float4 R3Fetch(uint vid, uint slot, float4 def) {
    uint d = r3Slots[slot >> 2][slot & 3];
    float4 r = def;
    if (d != 0) {
        uint s = (d >> 16) & 15, fmt = (d >> 20) & 255;
        uint a = r3Base[s >> 2][s & 3] + vid * r3Stride[s >> 2][s & 3] + (d & 0xFFFF);
        r = float4(0, 0, 0, 1);
        uint v = r3Verts.Load(a);
        uint v2 = (fmt == 2 || fmt == 3 || fmt == 4 || fmt == 9 || fmt == 11 || fmt == 13 || fmt == 15) ? r3Verts.Load(a + 4) : 0;
        uint v3 = (fmt == 3 || fmt == 4) ? r3Verts.Load(a + 8) : 0;
        uint v4 = (fmt == 4) ? r3Verts.Load(a + 12) : 0;
        r = (fmt == 1)  ? float4(asfloat(v), 0, 0, 1) : r;
        r = (fmt == 2)  ? float4(asfloat(v), asfloat(v2), 0, 1) : r;
        r = (fmt == 3)  ? float4(asfloat(v), asfloat(v2), asfloat(v3), 1) : r;
        r = (fmt == 4)  ? float4(asfloat(v), asfloat(v2), asfloat(v3), asfloat(v4)) : r;
        r = (fmt == 5)  ? float4((v >> 16) & 255, (v >> 8) & 255, v & 255, v >> 24) / 255.0 : r;
        r = (fmt == 6)  ? float4(v >> 24, (v >> 16) & 255, (v >> 8) & 255, v & 255) : r;
        r = (fmt == 7)  ? float4(v >> 24, (v >> 16) & 255, (v >> 8) & 255, v & 255) / 255.0 : r;
        r = (fmt == 8)  ? float4(R3Hi16(v), R3Lo16(v), 0, 1) : r;
        r = (fmt == 9)  ? float4(R3Hi16(v), R3Lo16(v), R3Hi16(v2), R3Lo16(v2)) : r;
        r = (fmt == 10) ? float4(max(float2(R3Hi16(v), R3Lo16(v)) / 32767.0, -1.0), 0, 1) : r;
        r = (fmt == 11) ? max(float4(R3Hi16(v), R3Lo16(v), R3Hi16(v2), R3Lo16(v2)) / 32767.0, -1.0) : r;
        r = (fmt == 12) ? float4(float2(v >> 16, v & 0xFFFF) / 65535.0, 0, 1) : r;
        r = (fmt == 13) ? float4(v >> 16, v & 0xFFFF, v2 >> 16, v2 & 0xFFFF) / 65535.0 : r;
        r = (fmt == 14) ? float4(f16tof32(v >> 16), f16tof32(v), 0, 1) : r;
        r = (fmt == 15) ? float4(f16tof32(v >> 16), f16tof32(v), f16tof32(v2 >> 16), f16tof32(v2)) : r;
    }
    return r;
}
