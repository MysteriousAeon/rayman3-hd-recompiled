// G6-P218 test: the SDK's own XmaContext on one whole XMA wave, driven by the rules of the title's XAudio2.
//
//   g6p218_xma_stream_test IN.xma OUT.pcm STEREO RATE_ID LOOP_COUNT LOOP_START LOOP_END SUBFRAME_END SUBFRAME_SKIP
//                          START_SUBFRAME SUBFRAMES_PER_DECODE RING_BLOCKS MAX_SAMPLES [SKIP HEAD LENGTH]
// SKIP HEAD LENGTH: a splice request for this wave (G6-P228, tools/r3hd_xma_splice.h).
//
// OUT.pcm: the samples the guest would take (big-endian int16, interleaved). The title's rules (VERIFIED): an invalid
// output buffer means the whole ring is ready, otherwise write - read (0x8249E860); once the input is no longer valid,
// what is ready then is the last data of the wave (0x8249B208). Blocks offered after that are "stale".
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include <rex/audio/xma/context.h>
#include <rex/r3hd_xma_splice.h>
#include <rex/system/xmemory.h>

using namespace rex::audio;

int main(int argc, char** argv) {
  if (argc != 14 && argc != 17) return 2;
  const auto arg = [&](int i) { return uint32_t(std::strtoul(argv[i], nullptr, 0)); };
  std::vector<uint8_t> in;
  if (FILE* f = std::fopen(argv[1], "rb")) {
    std::fseek(f, 0, SEEK_END);
    in.resize(size_t(std::ftell(f)));
    std::fseek(f, 0, SEEK_SET);
    const size_t got = std::fread(in.data(), 1, in.size(), f);
    std::fclose(f);
    if (got != in.size() || in.size() < 2048) return 2;
  } else {
    return 2;
  }
  const uint32_t stereo = arg(3), blocks = arg(12);
  rex::memory::Memory memory;
  if (!memory.Initialize()) return 3;
  const auto alloc = [&](uint32_t size, uint32_t align) {
    return memory.SystemHeapAlloc(size, align, rex::memory::kSystemHeapPhysical);
  };
  const uint32_t input = alloc(uint32_t(in.size()), 2048), ring = alloc(32 * 256, 256), guest = alloc(64, 256);
  std::memcpy(memory.TranslateVirtual(input), in.data(), in.size());
  XmaContext context;
  if (context.Setup(0, &memory, guest)) return 4;
  context.set_is_allocated(true);

  uint8_t zero[64] = {};
  XMA_CONTEXT_DATA d(zero);
  d.input_buffer_0_ptr = memory.GetPhysicalAddress(input);
  d.input_buffer_0_packet_count = uint32_t(in.size() / 2048);
  d.input_buffer_0_valid = 1;
  d.output_buffer_ptr = memory.GetPhysicalAddress(ring);
  d.output_buffer_block_count = blocks;
  d.output_buffer_valid = 1;
  d.is_stereo = stereo;
  d.sample_rate = arg(4);
  d.loop_count = arg(5);
  d.loop_start = arg(6);
  d.loop_end = arg(7);
  d.loop_subframe_end = arg(8);
  d.loop_subframe_skip = arg(9);
  d.output_buffer_padding = arg(10);
  d.subframe_decode_count = arg(11);
  d.input_buffer_read_offset = (((in[0] & 3) << 13) | (in[1] << 5) | (in[2] >> 3)) + 32;
  d.Store(memory.TranslateVirtual(guest));

  if (argc == 17) R3HDXmaSplice(memory.GetPhysicalAddress(input), arg(14), arg(15), arg(16));

  FILE* out = std::fopen(argv[2], "wb");
  if (!out) return 2;
  const uint64_t limit = (uint64_t(arg(13)) * 2) << stereo;
  uint64_t total = 0, stale = 0;
  for (int idle = 0, after = 0; total < limit && idle < 8 && after < 6;) {
    context.Enable();
    context.Work();
    XMA_CONTEXT_DATA now(memory.TranslateVirtual(guest));
    const uint32_t r = now.output_buffer_read_offset, w = now.output_buffer_write_offset;
    const uint32_t ready = !now.output_buffer_valid ? blocks : (w + blocks - r) % blocks;
    if (after) {
      stale += ready;
    } else {
      for (uint32_t i = 0; i < ready; ++i)
        std::fwrite(memory.TranslateVirtual(ring) + ((r + i) % blocks) * 256, 1, 256, out);
      total += ready * 256;
    }
    if (!now.IsAnyInputBufferValid()) ++after;
    idle = ready ? 0 : idle + 1;
    if (ready) {
      now.output_buffer_read_offset = (r + ready) % blocks;
      now.output_buffer_valid = 1;
      now.Store(memory.TranslateVirtual(guest));
    }
  }
  std::fclose(out);
  XMA_CONTEXT_DATA end(memory.TranslateVirtual(guest));
  std::printf("samples=%llu stale=%llu error=%u\n", (unsigned long long)(total / (2u << stereo)),
              (unsigned long long)stale, unsigned(end.error_status));
  std::fflush(stdout);
  std::_Exit(0);  // Memory teardown is not under test.
}
