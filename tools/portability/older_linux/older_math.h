/* Put before every C file (-include): fmod under its first version. glibc 2.38 gave it a new one, which older systems do not have. */
#if defined(__linux__) && defined(__x86_64__) && !defined(__ASSEMBLER__)
__asm__(".symver fmod,fmod@GLIBC_2.2.5\n.symver fmodf,fmodf@GLIBC_2.2.5");
#endif
