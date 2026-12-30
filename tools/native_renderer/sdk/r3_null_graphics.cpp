// Null GPU backend: consumes the title's commands (ring buffer, interrupts, fences, vblank) but draws nothing and
// creates neither a window nor a D3D12 / Vulkan device. The picture then comes from a renderer in the application
// (rex::ReXApp::OnCreateImmediateDrawer). Backend "null" of the rexgpu-xenos plugin.
#include <memory>
#include <string>

#include <rex/graphics/command_processor.h>
#include <rex/graphics/graphics_system.h>
#include <rex/graphics/r3_null_graphics.h>

namespace rex::graphics {
namespace {

class NullCommandProcessor final : public CommandProcessor {
 public:
  using CommandProcessor::CommandProcessor;
  void IssueSwap(uint32_t, uint32_t, uint32_t) override {}

 protected:
  bool SetupContext() override { return true; }
  void ShutdownContext() override {}
  Shader* LoadShader(xenos::ShaderType, uint32_t, const uint32_t*, uint32_t) override { return nullptr; }
  bool IssueDraw(xenos::PrimitiveType, uint32_t, IndexBufferInfo*, bool) override { return true; }
  bool IssueCopy() override { return true; }
};

class NullGraphicsSystem final : public GraphicsSystem {
 public:
  std::string name() const override { return "null"; }
  // The application presents; presenter() stays nullptr.
  X_STATUS SetupPresentation(::rex::ui::WindowedAppContext*) override { return X_STATUS_SUCCESS; }
  bool has_presentation() const override { return true; }
  void InitializeShaderStorage(const std::filesystem::path&, uint32_t, bool) override {}

 protected:
  void CreateProvider(bool) override {}
  std::unique_ptr<CommandProcessor> CreateCommandProcessor() override {
    return std::make_unique<NullCommandProcessor>(this, kernel_state_);
  }
};

}  // namespace

GraphicsSystem* CreateNullGraphicsSystem() { return new NullGraphicsSystem(); }

}  // namespace rex::graphics
