// A card that does not answer (card_check.h). An error of the system stands for it here: a name that is too long gives one instead of "no" (E-842).
#include <cstdio>
#include <fstream>
#include "../app/card_check.h"
static int failed;
static void Is(bool ok, const char* what) { printf("%s %s\n", ok ? "ok  " : "FAIL", what); failed += !ok; }
int main(int, char** argv) {
  const std::filesystem::path home = argv[1], bad = home / std::string(300, 'x'), file = home / "file";
  std::ofstream(file) << "12345";
  bool threw = false;
  try { (void)std::filesystem::exists(bad); } catch (const std::filesystem::filesystem_error&) { threw = true; }
  Is(threw, "the plain question throws for an error: what ended the program on the console");
  Is(rex::R3hdThere(bad), "an error is not 'not there', and nothing is thrown");
  Is(rex::R3hdThere(file) && !rex::R3hdThere(home / "none"), "there and not there are told apart as before");
  Is(rex::R3hdFileSize(file) == 5 && rex::R3hdFileSize(bad) == 0 && rex::R3hdFileSize(home / "none") == 0, "a size, or 0 for an error");
  Is(rex::R3hdMakeFolders(home / "a/b") && !rex::R3hdMakeFolders(home / "a/b") && !rex::R3hdMakeFolders(bad), "folders: made, there already, an error");
  return failed != 0;
}
