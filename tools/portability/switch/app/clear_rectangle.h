// G6-P316: see the edit that puts this here (switch_fixes.py). Every "not sure" is a no.
namespace {
class R3HDPositionSink : public ShaderInterpreter::ExportSink {
 public:
  void Export(ucode::ExportRegister export_register, const float* value, uint32_t value_mask) override {
    if (export_register == ucode::ExportRegister::kVSPosition) {
      for (uint32_t i = 0; i < 4; ++i) {
        if (value_mask & (1u << i)) position[i] = value[i];
      }
      mask |= value_mask;
    } else if (export_register == ucode::ExportRegister::kVSPointSizeEdgeFlagKillVertex) {
      other = true;
    }
  }
  float position[4] = {};
  uint32_t mask = 0;
  bool other = false;
};
}  // namespace

bool DrawExtentEstimator::R3HDRectangle(const Shader& vertex_shader, uint32_t (&covered)[4]) {
  const RegisterFile& regs = register_file_;
  const auto initiator = regs.Get<reg::VGT_DRAW_INITIATOR>();
  const auto mode = regs.Get<reg::PA_SU_SC_MODE_CNTL>();
  const auto vte = regs.Get<reg::PA_CL_VTE_CNTL>();
  if (initiator.num_indices != 3 || initiator.source_select != xenos::SourceSelect::kAutoIndex ||
      initiator.prim_type != xenos::PrimitiveType::kRectangleList || !regs.Get<reg::PA_CL_CLIP_CNTL>().clip_disable ||
      mode.poly_mode == xenos::PolygonModeEnable::kDualMode || (regs[XE_GPU_REG_PA_SC_AA_MASK] & 0xFFFF) != 0xFFFF ||
      !ShaderInterpreter::CanInterpretShader(vertex_shader)) {
    return false;
  }
  const uint32_t offset = regs.Get<reg::VGT_INDX_OFFSET>().indx_offset;
  const uint32_t lowest = regs.Get<reg::VGT_MIN_VTX_INDX>().min_indx, highest = regs.Get<reg::VGT_MAX_VTX_INDX>().max_indx;
  float add_x = vte.vport_x_offset_ena ? regs.Get<float>(XE_GPU_REG_PA_CL_VPORT_XOFFSET) : 0.0f;
  float add_y = vte.vport_y_offset_ena ? regs.Get<float>(XE_GPU_REG_PA_CL_VPORT_YOFFSET) : 0.0f;
  const float add_z = vte.vport_z_offset_ena ? regs.Get<float>(XE_GPU_REG_PA_CL_VPORT_ZOFFSET) : 0.0f;
  const float by_x = vte.vport_x_scale_ena ? regs.Get<float>(XE_GPU_REG_PA_CL_VPORT_XSCALE) : 1.0f;
  const float by_y = vte.vport_y_scale_ena ? regs.Get<float>(XE_GPU_REG_PA_CL_VPORT_YSCALE) : 1.0f;
  const float by_z = vte.vport_z_scale_ena ? regs.Get<float>(XE_GPU_REG_PA_CL_VPORT_ZSCALE) : 1.0f;
  if (regs.Get<reg::PA_SU_VTX_CNTL>().pix_center == xenos::PixelCenter::kD3DZero) add_x += 0.5f, add_y += 0.5f;
  if (mode.vtx_window_offset_enable) {
    const auto window = regs.Get<reg::PA_SC_WINDOW_OFFSET>();
    add_x += float(window.window_x_offset), add_y += float(window.window_y_offset);
  }
  float x[3], y[3];
  shader_interpreter_.SetShader(vertex_shader);
  bool sure = true;
  for (uint32_t i = 0; i < 3; ++i) {
    R3HDPositionSink sink;
    shader_interpreter_.SetExportSink(&sink);
    shader_interpreter_.temp_registers()[0] = float(std::min(highest, std::max(lowest, (i + offset) & 0xFFFFFF)));
    shader_interpreter_.Execute();
    float w = 1.0f;
    if (!vte.vtx_xy_fmt || !vte.vtx_z_fmt) w = (sink.mask & 8) ? sink.position[3] : 0.0f;
    const float z = sink.position[2] / (vte.vtx_z_fmt ? 1.0f : w) * by_z + add_z;
    // (clipping is off, so a depth outside 0 to 1 is clamped and the pixel is still drawn; the title clears with -0.0000000037)
    sure = sure && !sink.other && (sink.mask & 7) == 7 && w > 0.0f && std::isfinite(z);
    x[i] = sink.position[0] / (vte.vtx_xy_fmt ? 1.0f : w) * by_x + add_x;
    y[i] = sink.position[1] / (vte.vtx_xy_fmt ? 1.0f : w) * by_y + add_y;
  }
  shader_interpreter_.SetExportSink(nullptr);
  if (!sure) return false;
  // Three corners of an upright rectangle: every coordinate is one of the two extremes, and no two corners are the same.
  const float x0 = std::min({x[0], x[1], x[2]}), x1 = std::max({x[0], x[1], x[2]});
  const float y0 = std::min({y[0], y[1], y[2]}), y1 = std::max({y[0], y[1], y[2]});
  if (!(x0 > -8192.0f && y0 > -8192.0f && x1 < 16384.0f && y1 < 16384.0f)) return false;
  uint32_t corners = 0;
  for (uint32_t i = 0; i < 3; ++i) {
    if ((x[i] != x0 && x[i] != x1) || (y[i] != y0 && y[i] != y1)) return false;
    corners |= 1u << ((x[i] == x1 ? 1 : 0) + (y[i] == y1 ? 2 : 0));
  }
  if (x0 == x1 || y0 == y1 || rex::bit_count(corners) != 3) return false;
  draw_util::Scissor scissor;
  draw_util::GetScissor(regs, scissor);
  covered[0] = std::max(uint32_t(std::ceil(std::max(x0, 0.0f))), scissor.offset[0]);
  covered[1] = std::max(uint32_t(std::ceil(std::max(y0, 0.0f))), scissor.offset[1]);
  covered[2] = std::min(uint32_t(std::floor(std::max(x1, 0.0f))), scissor.offset[0] + scissor.extent[0]);
  covered[3] = std::min(uint32_t(std::floor(std::max(y1, 0.0f))), scissor.offset[1] + scissor.extent[1]);
  return covered[0] < covered[2] && covered[1] < covered[3];
}
