"""G6-P218: an XMA stream plays to its end, and ends once (ReXGlue XmaContext).

Replays after g6p215_renderdoc_noload_patch.py at the same pinned ReXGlue SDK. Three defects of the SDK's decoder around
the end and start of a buffer, measured on the title's own waves (reports/post_release/G6P218_MUSIC_LOOPS.md):

1. Lost tail. The start-padding realignment holds the last 320 samples of every decoded frame (carry_frame_) until the
   next frame arrives. After the last frame none does, so the final block of every one-shot sound and every music segment
   was never written. The input buffer was also reported as finished before the decoded block had reached the output
   ring, while the title's XAudio2 (0x8249B208) takes what the ring holds at that moment as the last data.
   Now the buffer stays valid until the held block has been written. Its last 192 samples come out of the decoder with
   the following frame only, so the last frame is decoded once more: its overlap half is already in the decoder. The
   title's own XAudio2 does the same for a buffer with a PlayLength (0x8249A8B8 loops once onto the last frame).
2. Stale replay. Work() cleared output_buffer_valid whenever read == write, also when it had written nothing. The title
   (0x8249E860) reads "not valid" as "the whole ring is ready" and took old samples again. Now the bit is cleared only
   after a write that filled the ring.

3. Start position. The title's XAudio2 (0x8249EF98) writes the first subframe of PlayBegin into bits 24-26 of dword 1.
   The SDK calls the field output_buffer_padding and kept that many ring blocks free instead of skipping them. The
   original submission has PlayBegin 0, so the field was always 0; the seamless-music correction (0x82173500) uses it.

4. G6-P228 (D-457): a stream may be shifted by less than a subframe and gets silence outside its content, when the host
   asked for it before the buffer was submitted (tools/r3hd_xma_splice.h). Without a request nothing changes.

R3HD_XMA_STREAM_END=legacy restores the SDK's behaviour. A stream that loops for ever never reaches the end.
"""
from __future__ import annotations

from m16_runtime_patch import install
from m8_runtime_patch import patch_once

TAG = 'G6-P218'

EDITS: dict[str, list[tuple[str, str]]] = {
    'include/rex/audio/xma/context.h': [
        (
            '  static void SwapInputBuffer(XMA_CONTEXT_DATA* data);\n',
            '  static void SwapInputBuffer(XMA_CONTEXT_DATA* data);\n'
            '  // G6-P218: end of the stream (no buffer follows): write the held block before the input is given back.\n'
            '  bool BeginStreamEnd(const XMA_CONTEXT_DATA* data);\n'
            '  bool ContinueStreamEnd(XMA_CONTEXT_DATA* data);\n',
        ),
        (
            '  uint8_t pending_output_limit_ = 0;\n'
            '  uint8_t pending_start_skip_ = 0;\n',
            '  uint8_t pending_output_limit_ = 0;\n'
            '  uint8_t pending_start_skip_ = 0;\n'
            '\n'
            '  // G6-P218 stream end: kTail = last frame decoded, its tail still in carry_frame_; kWrite = tail in raw_frame_.\n'
            '  enum class StreamEnd : uint8_t { kNone, kTail, kWrite };\n'
            '  StreamEnd stream_end_ = StreamEnd::kNone;\n'
            '  uint32_t stream_end_buffer_ = 0;       // the buffer and position it belongs to: a guest that re-uses the\n'
            '  uint32_t stream_end_read_offset_ = 0;  // context without a clear starts a new stream\n'
            '  uint32_t blocks_written_ = 0;          // output blocks written by the current Work()\n'
            '  bool stream_start_ = true;             // the next decoded frame is the first of a stream\n'
            '  r3hd_splice::Splice splice_{};         // G6-P228: buffer == 0: none\n'
            '  uint64_t splice_position_ = 0;         // samples of the stream written so far\n',
        ),
        (
            '#include <rex/memory.h>\n'
            '#include <rex/thread.h>\n',
            '#include <rex/memory.h>\n'
            '#include <rex/r3hd_xma_splice.h>\n'
            '#include <rex/thread.h>\n',
        ),
    ],
    'src/audio/xma_context.cpp': [
        (
            'bool XmaContext::Work() {\n',
            'static r3hd_splice::Pending r3hd_splices;\n'
            'extern "C" void R3HDXmaSplice(uint32_t buffer, uint32_t skip, uint32_t head, uint32_t length) {\n'
            '  r3hd_splices.Put({buffer, skip, head, length});\n'
            '}\n'
            '\n'
            '// G6-P218: R3HD_XMA_STREAM_END=legacy restores the SDK behaviour (A/B switch).\n'
            'static bool StreamEndFixed() {\n'
            '  static const bool fixed = [] {\n'
            '    const char* v = std::getenv("R3HD_XMA_STREAM_END");\n'
            '    const bool on = !(v && std::strcmp(v, "legacy") == 0);\n'
            '    REXAPU_INFO("G6P218 xma_stream_end={}", on ? "fixed" : "legacy");\n'
            '    return on;\n'
            '  }();\n'
            '  return fixed;\n'
            '}\n'
            '\n'
            'bool XmaContext::BeginStreamEnd(const XMA_CONTEXT_DATA* data) {\n'
            '  if (!StreamEndFixed() || !carry_valid_ || data->IsInputBufferValid(data->current_buffer ^ 1)) {\n'
            '    return false;\n'
            '  }\n'
            '  // The head of the next decoder output finishes the held block; the last frame again brings it out.\n'
            '  decoded_frame_.fill(0);\n'
            '  if (DecodePacket(av_context_, av_packet_, av_frame_)) {\n'
            '    ConvertFrame(reinterpret_cast<const uint8_t**>(&av_frame_->data), bool(data->is_stereo),\n'
            '                 decoded_frame_.data());\n'
            '  }\n'
            '  stream_end_ = StreamEnd::kTail;\n'
            '  stream_end_buffer_ = data->GetCurrentInputBufferAddress();\n'
            '  stream_end_read_offset_ = data->input_buffer_read_offset;\n'
            '  return true;\n'
            '}\n'
            '\n'
            '// Called with no decoded subframe left to write. True: handled, decode nothing this time.\n'
            'bool XmaContext::ContinueStreamEnd(XMA_CONTEXT_DATA* data) {\n'
            '  if (stream_end_ == StreamEnd::kNone) {\n'
            '    return false;\n'
            '  }\n'
            '  if (stream_end_buffer_ != data->GetCurrentInputBufferAddress() ||\n'
            '      stream_end_read_offset_ != data->input_buffer_read_offset) {\n'
            '    stream_end_ = StreamEnd::kNone;\n'
            '    return false;\n'
            '  }\n'
            '  if (stream_end_ == StreamEnd::kTail && !data->IsInputBufferValid(data->current_buffer ^ 1)) {\n'
            '    const size_t pad_bytes = kDecoderStartPadding * kBytesPerSample << data->is_stereo;\n'
            '    const size_t carry_bytes = (kBytesPerFrameChannel << data->is_stereo) - pad_bytes;\n'
            '    std::memcpy(raw_frame_.data(), carry_frame_.data(), carry_bytes);\n'
            '    std::memcpy(raw_frame_.data() + carry_bytes, decoded_frame_.data(), pad_bytes);\n'
            '    current_frame_remaining_subframes_ = 4 << data->is_stereo;\n'
            '    loop_frame_output_limit_ = pending_output_limit_;\n'
            '    current_frame_remaining_subframes_ -=\n'
            '        std::min(pending_start_skip_, current_frame_remaining_subframes_);\n'
            '    pending_output_limit_ = 0;\n'
            '    pending_start_skip_ = 0;\n'
            '    carry_valid_ = false;\n'
            '    stream_end_ = StreamEnd::kWrite;\n'
            '    return true;\n'
            '  }\n'
            '  // Written, or the guest queued a continuation in the meantime: hand the buffer back.\n'
            '  stream_end_ = StreamEnd::kNone;\n'
            '  stream_start_ = !carry_valid_;\n'
            '  SwapInputBuffer(data);\n'
            '  return true;\n'
            '}\n'
            '\n'
            'bool XmaContext::Work() {\n',
        ),
        (
            '      static_cast<int32_t>(effective_sdc) + data.output_buffer_padding;\n',
            '      static_cast<int32_t>(effective_sdc) + (StreamEndFixed() ? 0 : data.output_buffer_padding);\n',
        ),
        (
            '      remaining_subframe_blocks_in_output_buffer_ -= data->output_buffer_padding;\n',
            '      remaining_subframe_blocks_in_output_buffer_ -= StreamEndFixed() ? 0 : data->output_buffer_padding;\n',
        ),
        (
            '  const int8_t headroom = (current_frame_remaining_subframes_ - subframes_to_write == 0)\n',
            '  const int8_t headroom = (!StreamEndFixed() && current_frame_remaining_subframes_ == subframes_to_write)\n',
        ),
        (
            '    const uint8_t decoded_start_skip =\n'
            '        loop_start_skip_pending_ ? static_cast<uint8_t>(data->loop_subframe_skip << data->is_stereo)\n'
            '                                 : 0;\n'
            '    loop_start_skip_pending_ = false;\n',
            '    // G6-P218: the first frame of a stream starts at the subframe the guest asked for (output_buffer_padding).\n'
            '    const uint8_t decoded_start_skip =\n'
            '        loop_start_skip_pending_ ? static_cast<uint8_t>(data->loop_subframe_skip << data->is_stereo)\n'
            '        : stream_start_ && StreamEndFixed()\n'
            '            ? static_cast<uint8_t>(data->output_buffer_padding << data->is_stereo)\n'
            '            : 0;\n'
            '    loop_start_skip_pending_ = false;\n'
            '    if (stream_start_) {\n'
            '      splice_position_ = 0;\n'
            '      if (!r3hd_splices.Take(data->GetCurrentInputBufferAddress(), &splice_)) splice_ = {};\n'
            '    }\n'
            '    stream_start_ = false;\n',
        ),
        (
            '  memory::RingBuffer output_rb = PrepareOutputRingBuffer(&data);\n',
            '  memory::RingBuffer output_rb = PrepareOutputRingBuffer(&data);\n'
            '  blocks_written_ = 0;\n'
            '  m22audio::XmaWork(id(), data.IsAnyInputBufferValid(), data.output_buffer_read_offset,\n'
            '                    data.output_buffer_write_offset, data.output_buffer_block_count,\n'
            '                    data.subframe_decode_count, data.output_buffer_padding, data.loop_count,\n'
            '                    data.loop_start, data.loop_end, data.loop_subframe_end, data.loop_subframe_skip);\n',
        ),
        (
            '    Decode(&data);\n'
            '    Consume(&output_rb, &data);\n'
            '\n',
            '    Decode(&data);\n'
            '    Consume(&output_rb, &data);\n'
            '    // G6-P218: everything of the stream is in the ring now; the guest may be told so.\n'
            '    if (stream_end_ == StreamEnd::kWrite && !current_frame_remaining_subframes_) {\n'
            '      ContinueStreamEnd(&data);\n'
            '    }\n'
            '\n',
        ),
        (
            '  if (output_rb.empty()) {\n'
            '    data.output_buffer_valid = 0;\n'
            '  }\n',
            '  // G6-P218: read == write means "full" only when something was written.\n'
            '  if (output_rb.empty() && (blocks_written_ || !StreamEndFixed())) {\n'
            '    data.output_buffer_valid = 0;\n'
            '  }\n'
            '  m22audio::XmaWrote(id(), blocks_written_, data.output_buffer_valid != 0);\n',
        ),
        (
            '  pending_start_skip_ = 0;\n'
            '  current_frame_remaining_subframes_ = 0;\n',
            '  pending_start_skip_ = 0;\n'
            '  stream_end_ = StreamEnd::kNone;\n'
            '  stream_start_ = true;\n'
            '  splice_ = {};\n'
            '  current_frame_remaining_subframes_ = 0;\n',
        ),
        (
            '  output_rb->Write(raw_frame_.data() + (kOutputBytesPerBlock * raw_frame_read_offset),\n'
            '                   subframes_to_write * kOutputBytesPerBlock);\n',
            '  const uint8_t* write_from = raw_frame_.data() + (kOutputBytesPerBlock * raw_frame_read_offset);\n'
            '  std::array<uint8_t, kBytesPerFrameChannel * 2> spliced;\n'
            '  if (splice_.buffer && subframes_to_write > 0) {\n'
            '    const size_t unit = kBytesPerSample << data->is_stereo;\n'
            '    const size_t bytes = size_t(subframes_to_write) * kOutputBytesPerBlock;\n'
            '    r3hd_splice::Shift(spliced.data(), bytes, raw_frame_.data(), size_t(raw_frame_read_offset) * kOutputBytesPerBlock,\n'
            '                       kBytesPerFrameChannel << data->is_stereo, carry_valid_ ? carry_frame_.data() : nullptr,\n'
            '                       (kBytesPerFrameChannel << data->is_stereo) - (kDecoderStartPadding * unit), splice_,\n'
            '                       splice_position_, unit);\n'
            '    splice_position_ += bytes / unit;\n'
            '    write_from = spliced.data();\n'
            '  }\n'
            '  output_rb->Write(write_from, subframes_to_write * kOutputBytesPerBlock);\n'
            '  blocks_written_ += subframes_to_write;\n',
        ),
        (
            '  if (current_frame_remaining_subframes_ > 0) {\n'
            '    return;\n'
            '  }\n'
            '\n'
            '  if (!data->IsCurrentInputBufferValid()) {\n',
            '  if (current_frame_remaining_subframes_ > 0) {\n'
            '    return;\n'
            '  }\n'
            '\n'
            '  if (ContinueStreamEnd(data)) {\n'
            '    return;\n'
            '  }\n'
            '\n'
            '  if (!data->IsCurrentInputBufferValid()) {\n',
        ),
        (
            '  if (next_input_offset == kBitsPerPacketHeader) {\n'
            '    SwapInputBuffer(data);\n'
            '    if (data->IsAnyInputBufferValid()) {\n',
            '  if (next_input_offset == kBitsPerPacketHeader) {\n'
            '    if (BeginStreamEnd(data)) {\n'
            '      return;\n'
            '    }\n'
            '    SwapInputBuffer(data);\n'
            '    if (data->IsAnyInputBufferValid()) {\n',
        ),
    ],
}


def main() -> int:
    install('r3hd_xma_splice.h')
    for rel, edits in EDITS.items():
        patch_once(rel, edits)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
