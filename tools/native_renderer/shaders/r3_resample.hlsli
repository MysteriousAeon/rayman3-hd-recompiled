// Reads a picture at another size. `center` = position in pixels of the source, `step` = source pixels per
// target pixel.

SamplerState r3Linear : register(s4);  // linear, clamp

float3 R3Bilinear(Texture2D<float4> tex, int2 size, float2 center) {
    return tex.SampleLevel(r3Linear, center / float2(size), 0).rgb;
}

// The average of everything under the target pixel, for step > 1.
float3 R3Average(Texture2D<float4> tex, int2 size, float2 center, float2 step) {
    const float2 lo = center - step * 0.5, hi = center + step * 0.5;
    float4 sum = 0;
    for (int y = int(floor(lo.y)); float(y) < hi.y; ++y) {
        for (int x = int(floor(lo.x)); float(x) < hi.x; ++x) {
            const float2 cover = min(hi, float2(x, y) + 1) - max(lo, float2(x, y));  // at the edges only a part of the pixel
            const float weight = saturate(cover.x) * saturate(cover.y);
            sum += float4(tex.Load(int3(clamp(int2(x, y), int2(0, 0), size - 1), 0)).rgb, 1) * weight;
        }
    }
    return sum.rgb / max(sum.a, 1e-6);
}
