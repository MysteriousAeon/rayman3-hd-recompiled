// Intermediate frames: from two consecutive frames of the game (without the HUD) a picture halfway between them. The
// algorithm is that of tools/g6p184_framegen_shaders_src.py: luminance pyramid, block matching in both directions,
// smoothing of the vectors, composition with a consistency check. Here it runs as pixel shader passes, with the
// luminance of both frames in one RG texture. The HUD is drawn on top afterwards.
//
//   LumaPS     t0, t1 = previous and current frame     -> RG = luminance of both
//   DownPS     t0 = RG                                 -> RG at half the size
//   CutPS      t0 = RG                                 -> 16x9: mean difference, share of large differences
//   CutSumPS   t0 = 16x9                               -> 1x1
//   MatchPS    t0 = RG, t1 = vectors of the lower level -> motion vector (texels of t0)
//   SmoothPS   t0 = vectors                            -> 3x3 median
//   SynthPS    t0, t1 = frames, t2, t3 = vectors forward / backward, t4 = CutSum -> intermediate picture
#include "shaders/r3_gpu.hlsli"

Texture2D<float4> t0_ : register(t0);
Texture2D<float4> t1_ : register(t1);
Texture2D<float4> t2_ : register(t2);
Texture2D<float4> t3_ : register(t3);
Texture2D<float4> t4_ : register(t4);
SamplerState lin : register(s5);

struct R3FgConsts {
    float4 dstSize;  // width, height of the target, 1/width, 1/height
    float4 srcSize;  // width, height of the source, 1/width, 1/height
    // MatchPS: search radius, 1 = there are vectors of a lower level, 1 = backward
    // LumaPS: 1 = reduce by 4; SynthPS: frame pixels per vector unit
    float4 par;
};
R3_PUSH_CONSTANTS(R3FgConsts, r3c);
#define dstSize r3c.dstSize
#define srcSize r3c.srcSize
#define par r3c.par

struct V2P { float4 pos : SV_Position; };

V2P FullVS(uint vid : SV_VertexID) {
    V2P o;
    const float2 uv = float2((vid << 1) & 2, vid & 2);
    o.pos = float4(uv * float2(2, -2) + float2(-1, 1), 0, 1);
    return o;
}

float Luma(float3 c) { return dot(c, float3(0.299, 0.587, 0.114)); }

float4 LumaPS(V2P i) : SV_Target {
    const float2 uv = i.pos.xy * dstSize.zw;
    float2 l = 0;
    if (par.x > 0.5) {
        [unroll] for (int k = 0; k < 4; ++k) {
            const float2 o = float2((k & 1) ? 1 : -1, (k & 2) ? 1 : -1) * srcSize.zw;
            l += float2(Luma(t0_.SampleLevel(lin, uv + o, 0).rgb), Luma(t1_.SampleLevel(lin, uv + o, 0).rgb));
        }
        l *= 0.25;
    } else {
        l = float2(Luma(t0_.SampleLevel(lin, uv, 0).rgb), Luma(t1_.SampleLevel(lin, uv, 0).rgb));
    }
    return float4(l, 0, 1);
}

float4 DownPS(V2P i) : SV_Target { return float4(t0_.SampleLevel(lin, i.pos.xy * dstSize.zw, 0).rg, 0, 1); }

float4 CutPS(V2P i) : SV_Target {
    float2 s = 0;
    for (int y = 0; y < 8; ++y)
        for (int x = 0; x < 8; ++x) {
            const float2 uv = (floor(i.pos.xy) + (float2(x, y) + 0.5) / 8.0) * dstSize.zw;
            const float2 l = t0_.SampleLevel(lin, uv, 0).rg;
            const float d = abs(l.r - l.g);
            s += float2(d, d > 0.12 ? 1.0 : 0.0);
        }
    return float4(s / 64.0, 0, 1);
}

float4 CutSumPS(V2P i) : SV_Target {
    float2 s = 0;
    for (int y = 0; y < 9; ++y)
        for (int x = 0; x < 16; ++x) s += t0_.Load(int3(x, y, 0)).rg;
    return float4(s / 144.0, 0, 1);
}

// 5x5 pattern around the pixel in the frame the search starts from; the same for all offsets.
static float pat[25];

void Pattern(float2 a) {
    [unroll] for (int k = 0; k < 25; ++k) {
        const float2 l = t0_.SampleLevel(lin, (a + float2(k % 5 - 2, k / 5 - 2)) * srcSize.zw, 0).rg;
        pat[k] = par.z > 0.5 ? l.g : l.r;
    }
}

float Cost(float2 b) {
    float sad = 0;
    [unroll] for (int k = 0; k < 25; ++k) {
        const float2 l = t0_.SampleLevel(lin, (b + float2(k % 5 - 2, k / 5 - 2)) * srcSize.zw, 0).rg;
        sad += abs(pat[k] - (par.z > 0.5 ? l.r : l.g));
    }
    return sad;
}

float4 MatchPS(V2P i) : SV_Target {
    const float2 p = i.pos.xy * srcSize.xy * dstSize.zw;
    Pattern(p);
    const float zero = Cost(p);
    float best = zero;
    float2 mv = 0;
    if (par.y > 0.5) {
        const float2 prior = t1_.SampleLevel(lin, i.pos.xy * dstSize.zw, 0).rg * 2.0;
        const float c = Cost(p + prior);
        if (c + 0.002 < best) { best = c; mv = prior; }
    }
    const int r = int(par.x + 0.5);
    const float2 center = mv;
    [loop] for (int y = -r; y <= r; ++y)
        [loop] for (int x = -r; x <= r; ++x) {
            if (x == 0 && y == 0) continue;
            const float2 cand = center + float2(x, y);
            const float c = Cost(p + cand) + 0.0015 * length(cand);
            if (c < best) { best = c; mv = cand; }
        }
    const float c0 = Cost(p + mv);
    const float xm = Cost(p + mv + float2(-1, 0)), xp = Cost(p + mv + float2(1, 0));
    const float ym = Cost(p + mv + float2(0, -1)), yp = Cost(p + mv + float2(0, 1));
    const float dx = xm - 2.0 * c0 + xp, dy = ym - 2.0 * c0 + yp;
    mv += float2(abs(dx) > 1e-4 ? clamp(0.5 * (xm - xp) / dx, -0.5, 0.5) : 0.0,
                 abs(dy) > 1e-4 ? clamp(0.5 * (ym - yp) / dy, -0.5, 0.5) : 0.0);
    if (zero <= c0 + 0.015) mv = 0;
    return float4(mv, 0, 1);
}

float4 SmoothPS(V2P i) : SV_Target {
    float2 v[9];
    int k = 0;
    [unroll] for (int y = -1; y <= 1; ++y)
        [unroll] for (int x = -1; x <= 1; ++x)
            v[k++] = t0_.Load(int3(clamp(int2(i.pos.xy) + int2(x, y), int2(0, 0), int2(dstSize.xy) - 1), 0)).rg;
    float bestD = 1e9;
    float2 bestV = v[4];
    [unroll] for (int a = 0; a < 9; ++a) {
        float d = 0;
        [unroll] for (int b = 0; b < 9; ++b) { const float2 q = abs(v[a] - v[b]); d += q.x + q.y; }
        if (d < bestD) { bestD = d; bestV = v[a]; }
    }
    return float4(bestV, 0, 1);
}

float3 F0(float2 uv) { return t0_.SampleLevel(lin, uv, 0).rgb; }
float3 F1(float2 uv) { return t1_.SampleLevel(lin, uv, 0).rgb; }

float4 SynthPS(V2P i) : SV_Target {
    const float2 inv = dstSize.zw, uv = i.pos.xy * inv;
    const float2 lo = 0.5 * inv, hi = 1.0 - 0.5 * inv;
    const float3 s0 = F0(uv), s1 = F1(uv);
    const float2 cut = t4_.Load(int3(0, 0, 0)).rg;
    if (cut.x > 0.175 && cut.y > 0.65) return float4(s1, 1);  // another shot: nothing to average

    const float3 sd = abs(s0 - s1);
    if (max(sd.r, max(sd.g, sd.b)) < 0.015) {
        int still = 0;
        const float2 o[4] = {float2(2, 0), float2(-2, 0), float2(0, 2), float2(0, -2)};
        [unroll] for (int k = 0; k < 4; ++k)
            still += length(F0(uv + o[k] * inv) - F1(uv + o[k] * inv)) < 0.027 ? 1 : 0;
        if (still >= 3) return float4(s1, 1);
    }
    const float2 mf = t2_.SampleLevel(lin, uv, 0).rg * par.x, mb = t3_.SampleLevel(lin, uv, 0).rg * par.x;
    const float2 v = 0.5 * (mf - mb);
    const float2 a = clamp(uv - 0.5 * v * inv, lo, hi), b = clamp(uv + 0.5 * v * inv, lo, hi);
    const float fb = length((t2_.SampleLevel(lin, a, 0).rg + t3_.SampleLevel(lin, b, 0).rg) * par.x);
    const float3 w0 = F0(a), w1 = F1(b);
    const float err = length(w0 - w1);
    const float3 f0 = F0(clamp(uv - 0.5 * mf * inv, lo, hi)), f1 = F1(clamp(uv + 0.5 * mf * inv, lo, hi));
    const float errF = length(f0 - f1);
    const float3 b0 = F0(clamp(uv + 0.5 * mb * inv, lo, hi)), b1 = F1(clamp(uv - 0.5 * mb * inv, lo, hi));
    const float errB = length(b0 - b1);

    float3 c;
    if (fb < 2.5 && err <= errF + 0.02 && err <= errB + 0.02) c = 0.5 * (w0 + w1);
    else if (errF < errB) c = errF < 0.25 ? 0.5 * (f0 + f1) : f0;
    else c = errB < 0.25 ? 0.5 * (b0 + b1) : b1;
    const float e = min(err, min(errF, errB));
    if (e > 0.22 || (e > 0.12 && fb > 2.5)) c = s1;
    else if (fb > 1.8 && e > 0.10) c = lerp(c, s1, smoothstep(0.10, 0.22, e));
    return float4(saturate(c), 1);
}
