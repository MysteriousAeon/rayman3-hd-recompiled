// G6-P338: src/shader_pack.h alone. Prints "NAME VERDICT" for each file named, then the checks of the mark of a failed start.
#include "native_renderer/src/shader_pack.h"

using namespace r3plume;

int main(int argc, char** argv) {
  int failed = 0;
  const auto check = [&](const char* what, bool good) {
    if (!good) ++failed, std::printf("FAIL %s\n", what);
  };
  for (int i = 1; i < argc; ++i) {
    const ShaderPack p = ReadShaderPack(std::fopen(argv[i], "rb"));
    std::printf("PACK %s %s %zu\n", argv[i], p.problem.empty() ? "ok" : p.problem.c_str(), p.shaders.size());
    check("a pack has a name exactly when its content is whole", p.id.empty() == (p.problem != "" && p.problem != "recipe"));
  }
  const std::string mark = FailureMark("Vulkan: init\nfailed", "id1", "rev1");
  check("the mark is three lines", mark == "Vulkan: init failed\npack=id1\nbuild=rev1\n");
  check("the same pack and program: applies", FailureMarkApplies(mark, "id1", "rev1"));
  check("a new pack: a new try", !FailureMarkApplies(mark, "id2", "rev1"));
  check("a new program: a new try", !FailureMarkApplies(mark, "id1", "rev2"));
  check("a mark of the test programs before (one line): a new try", !FailureMarkApplies("init_in_progress\n", "id1", "rev1"));
  check("a mark that was cut off: applies", FailureMarkApplies("", "id1", "rev1"));
  check("no reason", FailureMark("", "a", "b") == "init_failed\npack=a\nbuild=b\n");
  check("a long reason stays readable", FailureMarkApplies(FailureMark(std::string(5000, 'x'), "a", "b"), "a", "b"));
  std::printf("MARK %s\n", failed ? "FAIL" : "PASS");
  return failed ? 1 : 0;
}
